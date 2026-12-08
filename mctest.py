"""Run a JSON step script against a Minecraft dev client that has the devbridge mod loaded.

Usage:
    python mctest.py run PROJECT [--scripts a.json b.json] [--keep-open] [--accept-log] [--make-template]
                                           (everything: prep, world from template, launch, scripts,
                                            close, log scan, summary; config in projects/PROJECT.json)
    python mctest.py scanlog LOG BASELINE [--accept]   (log scan on any latest.log)
    python mctest.py --prep RUN_DIR        (game closed: mute, no tutorial, fixed 1280x720 window)
    python mctest.py SCRIPT.json --port 8611 [--out DIR]   (one script, game already running)

Each step is one object with one verb key (plus optional "note", "optional", "stopOnFail",
"ifScreen": run the step only when that screen is open, else it passes as not needed):
    {"cmd": "give @s minecraft:stone", "expect": "Gave"}  server command as the player
                                                         ("expectFail": true = must fail)
    {"shot": "name"}                                     screenshot, copied into the report folder;
                                                         fails on missing-texture magenta
                                                         unless "allowMagenta": true
    {"click": "Button label"} / {"click": [x, y]}        GUI click (label = vanilla widgets only;
                                                         x,y = GUI coords = screenshot px / 2 after
                                                         --prep; the only way into BlockUI windows)
                                                         "fromSlot": n = x,y relative to that slot;
                                                         "button": 1 right, "shift": true
    {"key": "escape"}                                    real keypress
    {"use": true}                                        right-click with the held item ("holdKey": "left.shift" = Shift-right-click)
    {"screen": "CreateWorldScreen"}                      assert open screen class contains this
                                                         ("none" = no screen open)
    {"wait": 2}                                          seconds
    {"waitWorld": 180}                                   wait until a world is loaded, no screen open
    {"look": true}                                       log what the crosshair hits
    {"hud": false}                                       hide/show HUD
    {"mine": true}                                       break the block under the crosshair
    {"aim": [x, y, z, "north"], "px": [8, 8]}            stand in front of that block face and look
                                                         at a point on it (face pixels from the
                                                         viewer's left / from the bottom); checked
                                                         with look
    {"slot": 36}                                         click slot 36 of the open container screen
                                                         ("button": 1 right, "shift": true,
                                                         "swap": 1 = hover + number key 1, "f" offhand)
    {"slotCheck": 36, "item": "minecraft:stone", "count": [">=", 1]}
                                                         check a slot ("carried" = the cursor item)
    {"type": "text"}                                     type into the focused text box
    {"restart": true}                                    save + quit, relaunch, same world (run mode)
    cmd + "expectNum": ["([\\d,]+) items", ">=", 64]     number from the output (or "result", the
                                                         command's return value) compared; a list
                                                         of these checks them all
    shot + "holdKey": "left.shift"                       hold a key while the screenshot is taken

Every step runs through the `gamebridge` CLI (pip install -e <devbridge>/gamebridge), so all its
checks (unique label match, screen-open guards) apply. Writes report.md + report.json into --out.
Exit code 1 if any non-optional step failed.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


def gb(port, *args, timeout=120):
    """One gamebridge call. Returns (ok, parsed-json-or-text)."""
    try:
        p = subprocess.run([sys.executable, "-m", "gamebridge.cli", "--devbridge", str(port), "--json",
                            *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"no answer within {timeout}s"
    out = p.stdout.strip()
    try:
        data = json.loads(out.splitlines()[-1]) if out else {}
    except json.JSONDecodeError:
        data = {"raw": out}
    if p.returncode != 0 or data.get("ok") is False:
        return False, (p.stderr.strip() or out or f"exit {p.returncode}")
    return True, data


def wait_world(port, seconds):
    end = time.time() + seconds
    while time.time() < end:
        ok, ping = gb(port, "ping", timeout=15)
        if ok and ping.get("world"):
            ok, scr = gb(port, "screen", timeout=15)
            if ok and scr.get("screen") in (None, "None", ""):
                return True, ping.get("worldName", "")
        time.sleep(2)
    return False, f"no world with a free screen after {seconds}s"


def run_cmd(port, step):
    ok, r = gb(port, "--player", step.get("player", "@s"), "cmd", step["cmd"])
    if not ok:
        return False, r
    text = r.get("output", "")
    if step.get("expectFail"):
        # the check is that it fails, e.g. `execute if items ...` with nothing there (a count of 0)
        return (False, f"expected a failure, it worked: {text}") if r.get("success") else (True, f"failed as expected: {text}")
    if not r.get("success"):
        return False, f"command failed: {text}"
    if "expect" in step and step["expect"] not in text:
        return False, f"expected {step['expect']!r} in: {text}"
    if "expectNum" in step:
        good, why = check_numbers(step["expectNum"], text, r.get("result"))
        if not good:
            return False, why
        return True, f"{why} | {text}"
    return True, text


OPS = {"=": lambda a, b: a == b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
       ">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, "<": lambda a, b: a < b}


def compare(got, want):
    """want: a number (equal) or [op, number]. Returns (ok, 'got OP want')."""
    op, n = want if isinstance(want, list) else ("=", want)
    if op not in OPS:
        raise ValueError(f"unknown compare {op!r}; use one of {' '.join(OPS)}")
    return OPS[op](got, n), f"{got} {op} {n}"


def check_numbers(spec, text, result=None):
    """expectNum: [pattern, op, value] or a list of them. pattern = a regex whose first group is a
    number (thousands commas allowed), or "result" for the command's return value."""
    checks = spec if spec and isinstance(spec[0], list) else [spec]
    said = []
    for pattern, op, want in checks:
        if pattern == "result":
            got = result
        else:
            m = re.search(pattern, text)
            got = float(m.group(1).replace(",", "").replace("_", "")) if m else None
            got = int(got) if got is not None and got.is_integer() else got
        if got is None:
            return False, f"no number for {pattern!r} in: {text}"
        good, what = compare(got, [op, want])
        if not good:
            return False, f"expected {what.split(' ', 1)[1]}, got {got} ({pattern!r})"
        said.append(what)
    return True, ", ".join(said)


# Face normals and, for side faces, the viewer's left as they look at the face.
FACES = {"north": (0, 0, -1), "south": (0, 0, 1), "west": (-1, 0, 0), "east": (1, 0, 0),
         "up": (0, 1, 0), "down": (0, -1, 0)}
EYE = 1.62


def aim_pose(x, y, z, face, px=(8, 8), dist=2.5, feet=None):
    """Where to stand and how to look so the crosshair lands on block (x, y, z), on `face`, at face
    pixel px = (from the viewer's left edge, from the bottom edge), 0-16. Up/down faces: px is
    (west to east, south to north) as seen standing south of the block. Returns (feet, yaw, pitch, target)."""
    nx, ny, nz = FACES[face]
    u, v = px[0] / 16, px[1] / 16
    if ny == 0:
        lx, lz = -nz, nx                  # viewer looks along -n; their left is (d.z, -d.x) with d = -n
        tx = x + 0.5 + nx * 0.499 + lx * (0.5 - u)
        tz = z + 0.5 + nz * 0.499 + lz * (0.5 - u)
        ty = y + v
        stand = feet or (x + 0.5 + nx * dist, y, z + 0.5 + nz * dist)
    else:
        tx, tz = x + u, z + 1 - v
        ty = y + 0.5 + ny * 0.499
        stand = feet or (x + 0.5, y + 1 if ny > 0 else y - 2, z + 0.5 + dist)
    dx, dy, dz = tx - stand[0], ty - (stand[1] + EYE), tz - stand[2]
    yaw = math.degrees(math.atan2(-dx, dz))
    pitch = -math.degrees(math.atan2(dy, math.hypot(dx, dz)))
    return stand, round(yaw, 2), round(pitch, 2), (tx, ty, tz)


def run_aim(port, step):
    x, y, z, face = step["aim"]
    stand, yaw, pitch, _ = aim_pose(x, y, z, face, step.get("px", (8, 8)), step.get("dist", 2.5), step.get("from"))
    good, detail = run_cmd(port, {"cmd": f"tp @s {stand[0]} {stand[1]} {stand[2]} {yaw} {pitch}"})
    if not good:
        return False, detail
    time.sleep(step.get("settle", 0.5))
    ok, r = gb(port, "look")
    if not ok:
        return False, r
    hit = r.get("hit") or {}
    at = hit.get("pos")
    if at != [x, y, z] or str(hit.get("face", "")).lower() != face:
        return False, f"crosshair on {hit.get('block')} {at} face {hit.get('face')}, wanted {[x, y, z]} {face}"
    return True, f"on {hit.get('block')} {at} {face}"


def screen_slots(port):
    ok, r = gb(port, "screen", "--slots")
    if not ok:
        raise RuntimeError(r)
    if "slots" not in r:
        raise RuntimeError(f"no container screen open (screen is {r.get('screen')})")
    return r


def find_slot(scr, index):
    for s in scr["slots"]:
        if s["index"] == index:
            return s
    raise RuntimeError(f"no slot {index}; the screen has {len(scr['slots'])}")


def point(port, x, y, settle=0.3, tries=3):
    """Move the pointer and check the game saw it land (devbridge replies pointerX/Y). A move that does not
    land (window without focus on an older devbridge) would make every later click miss, so retry, then fail."""
    for _ in range(tries):
        ok, r = gb(port, "cursor", str(x), str(y))
        if not ok:
            return False, r
        time.sleep(settle)   # modular GUIs and slot hover read the pointer on the next frame
        if "pointerX" not in r or (abs(r["pointerX"] - x) <= 1 and abs(r["pointerY"] - y) <= 1):
            return True, r
    return False, (f"pointer did not move to {x},{y} (game has {r['pointerX']:.0f},{r['pointerY']:.0f}, "
                   f"window focused: {r.get('focused')})")


def run_slot(port, step):
    s = find_slot(screen_slots(port), step["slot"])
    if not s.get("active"):
        return False, f"slot {step['slot']} is not active (hidden or scrolled away)"
    ok, r = point(port, s["x"], s["y"])   # pointer first: hovered slot is picked up on the next frame
    if "swap" in step:
        if ok:
            ok, r = gb(port, "key", str(step["swap"]))
    else:
        args = ["click", str(s["x"]), str(s["y"]), "--button", str(step.get("button", 0))]
        if ok:
            ok, r = gb(port, *args, *(["--shift"] if step.get("shift") else []))
    time.sleep(step.get("settle", 0.7))
    return ok, r if not ok else f"slot {s['index']} at {s['x']},{s['y']} ({s.get('item')} x{s.get('count')})"


def run_slot_check(port, step):
    scr = screen_slots(port)
    which = step["slotCheck"]
    s = scr["carried"] if which == "carried" else find_slot(scr, which)
    said = f"{which}: {s.get('item')} x{s.get('count')}"
    if "item" in step and s.get("item") != step["item"]:
        return False, f"{said}, wanted {step['item']}"
    if "count" in step:
        good, what = compare(s.get("count", 0), step["count"])
        if not good:
            return False, f"{said}, wanted count {what.split(' ', 1)[1]}"
    return True, said


# Missing-texture checkerboard = pure magenta (248,0,248) + black; lighting only scales it, green stays ~0.
# Real magenta things (wool, allium, shulkers) carry green, so they don't count. 64 px = one 8x8 block.
MAGENTA_MIN = 64


def magenta_pixels(png):
    """Returns (count, (x, y) centre of them) of missing-texture magenta pixels in a screenshot."""
    from PIL import Image
    img = Image.open(png).convert("RGB")
    w = img.width
    hits = [i for i, (r, g, b) in enumerate(img.getdata()) if g <= 12 and r >= 90 and b >= 90 and abs(r - b) <= 25]
    if not hits:
        return 0, None
    return len(hits), (sum(i % w for i in hits) // len(hits), sum(i // w for i in hits) // len(hits))


def screen_matches(cur, want):
    return cur in ("None", "") if want == "none" else want in cur


def run_step(port, step, out, n, ctx=None):
    if "ifScreen" in step:
        # run the step only when this screen is open (for GUIs that don't always end up in the same place)
        ok, r = gb(port, "screen")
        if not ok:
            return False, r
        if not screen_matches(str(r.get("screen")), step["ifScreen"]):
            return True, f"not needed: screen is {r.get('screen')}"
    if "cmd" in step:
        # "retry": N = keep re-running for up to N seconds until it passes (wait for a condition)
        end = time.time() + step.get("retry", 0)
        while True:
            good, detail = run_cmd(port, step)
            if good or time.time() >= end or "could not connect" in str(detail):
                return good, detail
            time.sleep(2)
    if "shot" in step:
        held = step.get("holdKey")
        if held:
            # key down, picture, key up (e.g. Shift for Jade's details). Not a timed hold: devbridge
            # answers one request at a time, so the shot would wait for the hold to end.
            ok, r = gb(port, "key", held, "--down")
            if not ok:
                return False, r
            time.sleep(step.get("holdSettle", 1))
        try:
            ok, r = gb(port, "shot", step["shot"])
        finally:
            if held:
                gb(port, "key", held, "--up")
        if not ok:
            return False, r
        dest = out / f"{n:02d}-{step['shot']}.png"
        shutil.copyfile(r["path"], dest)
        bad, where = magenta_pixels(dest)
        if bad >= MAGENTA_MIN and not step.get("allowMagenta"):
            return False, f"{dest.name}: missing texture? {bad} magenta px, centre {where}"
        return True, dest.name
    if "click" in step:
        c = step["click"]
        if isinstance(c, str):
            args = ["click", "--text", c]
        else:
            if "fromSlot" in step:
                # offset from a slot's centre: a modular GUI's buttons move with its grid (width per tier etc.)
                base = find_slot(screen_slots(port), step["fromSlot"])
                c = [base["x"] + c[0], base["y"] + c[1]]
            # pointer first: modular GUIs (Brandon's Core) take hover from the real pointer's last frame
            args = ["click", str(c[0]), str(c[1])]
        args += ["--button", str(step.get("button", 0))] + (["--shift"] if step.get("shift") else [])
        # "needRelease": true, for screens whose buttons act on release (Brandon's Core): a button that saw no
        # pointer over it on the last frame does nothing and answers onRelease false, so click again (up to 3),
        # then fail. Not the default: BlockUI (MineColonies) acts on press and always answers false.
        tries = 3 if step.get("needRelease") and not isinstance(c, str) else 1
        for n_try in range(1, tries + 1):
            if not isinstance(c, str):
                ok, r = point(port, c[0], c[1])
                if not ok:
                    return False, r
                focused = r.get("focused")
            ok, r = gb(port, *args)
            if not ok or r.get("onRelease") or r.get("changedScreen") or n_try == tries:
                break
            time.sleep(0.3)
        time.sleep(step.get("settle", 1))   # screens change a frame or more after the click
        if ok and tries > 1 and not (r.get("onRelease") or r.get("changedScreen")):
            return False, f"at {c[0]},{c[1]}: click not taken after {tries} tries (onRelease false)"
        if not isinstance(c, str):
            c = c + ([f"(try {n_try})"] if n_try > 1 else []) + (["(window not focused)"] if focused is False else [])
        return ok, r if not ok else ("at " + ",".join(map(str, c[:2])) + "".join(f" {x}" for x in c[2:]) + " " if not isinstance(c, str) else "") + json.dumps(r)[:200]
    if "hover" in step:
        # move the pointer onto a slot/widget (GUI coords = screenshot pixel / 2) and let the tooltip draw
        h = step["hover"]
        ok, r = point(port, h[0], h[1], settle=step.get("settle", 1.5))
        return ok, r if not ok else json.dumps(r)[:200]
    if "key" in step:
        ok, r = gb(port, "key", step["key"])
        time.sleep(step.get("settle", 1))
        return ok, r if not ok else json.dumps(r)[:200]
    if "use" in step:
        held = step.get("holdKey")   # e.g. "left.shift" = Shift-right-click (sneak-use)
        if held:
            gb(port, "key", held, "--down")
            time.sleep(step.get("holdSettle", 0.5))
        try:
            ok, r = gb(port, "use")
        finally:
            if held:
                gb(port, "key", held, "--up")
        time.sleep(step.get("settle", 1))
        return ok, r if not ok else json.dumps(r)[:200]
    if "screen" in step:
        ok, r = gb(port, "screen")
        if not ok:
            return False, r
        cur = str(r.get("screen"))
        return screen_matches(cur, step["screen"]), f"screen is {cur}"
    if "wait" in step:
        time.sleep(step["wait"])
        return True, f"waited {step['wait']}s"
    if "waitWorld" in step:
        return wait_world(port, step["waitWorld"])
    if "look" in step:
        ok, r = gb(port, "look")
        return ok, r if not ok else json.dumps(r)[:300]
    if "mine" in step:
        args = ["mine", "--expect-broken"]
        if step.get("timeoutMs"):
            args += ["--timeout-ms", str(step["timeoutMs"])]
        ok, r = gb(port, *args)
        time.sleep(step.get("settle", 0.5))
        return ok, r if not ok else f"broke {r.get('block')} at {r.get('x')} {r.get('y')} {r.get('z')} in {r.get('heldMs')} ms"
    if "aim" in step:
        return run_aim(port, step)
    if "slot" in step:
        return run_slot(port, step)
    if "slotCheck" in step:
        return run_slot_check(port, step)
    if "type" in step:
        ok, r = gb(port, "type", step["type"])
        time.sleep(step.get("settle", 0.5))
        if ok and r.get("handled", 0) < r.get("typed", 0):
            return False, f"only {r.get('handled')} of {r.get('typed')} characters taken (is the text box focused?)"
        return ok, r if not ok else f"typed {step['type']!r}"
    if "restart" in step:
        if not (ctx and ctx.get("restart")):
            return False, "restart needs `mctest.py run` (it relaunches the game)"
        return ctx["restart"]()
    if "hud" in step:
        ok, r = gb(port, "hud", "on" if step["hud"] else "off")
        return ok, r if not ok else "hud " + ("on" if step["hud"] else "off")
    return False, f"unknown step: {step}"


# Fixed window + GUI scale, so GUI coordinates in scripts stay valid: 1280x720 at scale 2 = 640x360.
TEST_OPTIONS = {"soundCategory_master": "0.0", "tutorialStep": "none", "overrideWidth": "1280",
                "overrideHeight": "720", "guiScale": "2", "fullscreen": "false"}


def prep(run_dir):
    """Mute the game and skip the tutorial toast. Run while the game is CLOSED: it rewrites
    options.txt on exit. A run folder without options.txt yet (never launched) gets a new one."""
    path = Path(run_dir) / "options.txt"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    todo = dict(TEST_OPTIONS)
    for i, line in enumerate(lines):
        key = line.split(":", 1)[0]
        if key in todo:
            lines[i] = f"{key}:{todo.pop(key)}"
    lines += [f"{k}:{v}" for k, v in todo.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"prepped {path}: " + ", ".join(f"{k}={v}" for k, v in TEST_OPTIONS.items()))

    # NeoForge's early loading window creates the real window, sized from fml.toml, before
    # options.txt is read: overrideWidth alone does nothing on NeoForge.
    fml = Path(run_dir) / "config" / "fml.toml"
    if fml.exists():
        s = fml.read_text(encoding="utf-8")
        s = re.sub(r"(?m)^earlyWindowWidth = \d+", "earlyWindowWidth = 1280", s)
        s = re.sub(r"(?m)^earlyWindowHeight = \d+", "earlyWindowHeight = 720", s)
        s = re.sub(r"(?m)^earlyWindowMaximized = \w+", "earlyWindowMaximized = false", s)
        fml.write_text(s, encoding="utf-8")
        print(f"prepped {fml}: early window 1280x720")
    else:
        print(f"note: {fml} not there yet (never launched); run --prep again after the first launch")


HERE = Path(__file__).parent


def stamp_now():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def main():
    for stream in (sys.stdout, sys.stderr):   # reports carry arrows etc.; a redirected cp1252 console can't print them
        stream.reconfigure(errors="replace")
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        return run_project(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "scanlog":
        sp = argparse.ArgumentParser(prog="mctest.py scanlog")
        sp.add_argument("log")
        sp.add_argument("baseline")
        sp.add_argument("--accept", action="store_true")
        sp.add_argument("--project", help="projects/<name>.json whose logNormalize rules to apply")
        s = sp.parse_args(sys.argv[2:])
        rules = load_config(s.project).get("logNormalize", []) if s.project else []
        new, note = scan_log(s.log, s.baseline, s.accept, rules=rules)
        print(note or f"{len(new)} new lines")
        for line in new:
            print("  " + line)
        sys.exit(1 if new else 0)
    ap = argparse.ArgumentParser()
    ap.add_argument("script", nargs="?")
    ap.add_argument("--port", type=int)
    ap.add_argument("--out", help="report folder (default: results/<script>-<time>)")
    ap.add_argument("--prep", metavar="RUN_DIR",
                    help="mute + no tutorial in RUN_DIR/options.txt (game closed), then exit")
    a = ap.parse_args()
    if a.prep:
        return prep(a.prep)
    if not (a.script and a.port):
        ap.error("script and --port are required")
    script = Path(a.script)
    out = Path(a.out or HERE / "results" / f"{script.stem}-{stamp_now()}")
    try:
        passed, total = run_script(script, a.port, out)
    except RuntimeError as e:
        sys.exit(str(e))
    sys.exit(0 if total and passed == total else 1)


# ---------------------------------------------------------------- one-command project run

def find_widget(node, type_part):
    """Depth-first search of devbridge's widget tree for a widget whose type contains type_part."""
    if isinstance(node, dict):
        if type_part in str(node.get("type", "")):
            return node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            hit = find_widget(child, type_part)
            if hit:
                return hit
    return None


def enter_world(port, run_dir, seconds=300):
    """From whatever screen the client is on, get into a loaded world with no screen open.
    Opens the first saved world; with none saved, makes one with the dev title screen's
    "Create Test World" button (creative, commands on)."""
    has_world = any((d / "level.dat").exists() for d in (Path(run_dir) / "saves").glob("*"))
    end = time.time() + seconds
    screen = "?"
    while time.time() < end:
        ok, ping = gb(port, "ping", timeout=15)
        ok2, scr = gb(port, "screen", timeout=15)
        if not (ok and ok2):
            time.sleep(3)
            continue
        screen = str(scr.get("screen"))
        if ping.get("world") and screen in ("None", ""):
            return True, ping.get("worldName", "")
        if "AccessibilityOnboarding" in screen:
            gb(port, "click", "--text", "Continue")
        elif screen.endswith(".TitleScreen"):
            gb(port, "click", "--text", "Singleplayer" if has_world else "Create Test World")
        elif "SelectWorldScreen" in screen:
            entry = find_widget(scr.get("widgets"), "WorldListEntry")
            if entry is None:
                return False, "world list is empty although saves/ has a world"
            gb(port, "click", str(entry["centerX"]), str(entry["centerY"]))
            time.sleep(1)
            gb(port, "click", "--text", "Play Selected World")
        elif "CreateWorldScreen" in screen:
            gb(port, "click", "--text", "Create New World")
        # anything else (loading, "Joining world", progress screens): just wait
        time.sleep(3)
    return False, f"no world after {seconds}s; stuck on screen {screen}"


def wait_for_bridge(port, proc, seconds, log):
    end = time.time() + seconds
    while time.time() < end:
        text = Path(log).read_text(encoding="utf-8", errors="replace")
        if proc.poll() is not None or "Failed to start FML" in text:
            # FML's error screen keeps the game open with no devbridge: don't wait out the boot timeout
            tail = text.splitlines()[-25:]
            return False, "game/gradle exited (or FML refused to load) before devbridge answered:\n" + "\n".join(tail)
        ok, _ = gb(port, "ping", timeout=10)
        if ok:
            return True, ""
        time.sleep(5)
    return False, f"devbridge did not answer within {seconds}s"


def stop_game(port, proc):
    gb(port, "stop", timeout=30)
    try:
        proc.wait(timeout=180)
    except subprocess.TimeoutExpired:
        # gradle + the client JVM: kill the whole tree
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            print(f"warning: game process {proc.pid} still running after taskkill")


# Lines worth failing a run over: ERROR/FATAL, bare exception lines, and WARNs that mean broken
# models/textures/resources. Each becomes a signature (no timestamp, digits -> #) compared to a
# per-project baseline, so only NEW problems fail the run.
BAD_WARN = re.compile(r"missing (block |item )?model|missing resource|missing texture|unable to (load|resolve)"
                      r"|exception loading|failed to load|couldn't load", re.I)
# NeoForge: "[time] [thread/LEVEL] [logger/]: msg"; vanilla/Fabric: "[time] [thread/LEVEL]: msg"
LOG_LINE = re.compile(r"^\[[^\]]*\] \[([^\]]*)/(\w+)\]:? (.*)$")
SIG_MAX = 300   # longer signatures keep 300 readable chars + a hash of the whole line


def log_signatures(text, rules=()):
    """rules: [[regex, replacement], ...] from the project config's "logNormalize" (run-to-run noise)."""
    sigs = []
    for line in text.splitlines():
        m = LOG_LINE.match(line)
        if m:
            thread, level, rest = m.groups()
            if not (level in ("ERROR", "FATAL") or (level == "WARN" and BAD_WARN.search(rest))):
                continue
            sig = f"{level} {thread}: {rest}"
        elif re.match(r"^[\w.$]+(Exception|Error)\b", line):
            sig = f"EXC {line}"
        else:
            continue
        sig = re.sub(r"@[0-9a-f]{4,}\b", "@#", sig.strip())  # object hashes (Type@1f3d5e)
        sig = re.sub(r"[0-9]+", "#", sig)
        for pattern, repl in rules:
            sig = re.sub(pattern, repl, sig)
        if len(sig) > SIG_MAX:
            sig = sig[:SIG_MAX] + " ~" + hashlib.sha1(sig.encode()).hexdigest()[:8]
        if sig not in sigs:
            sigs.append(sig)
    return sigs


def scan_log(log, baseline, accept=False, create=True, rules=()):
    """Returns (new_signatures, note). accept=True writes the log's lines into the baseline instead;
    with no baseline yet, create=True makes one (pass False when the run failed: its errors aren't 'known')."""
    log, baseline = Path(log), Path(baseline)
    if not log.is_file():
        return [f"no game log at {log}"], ""
    sigs = log_signatures(log.read_text(encoding="utf-8", errors="replace"), rules)
    if not baseline.is_file() and not accept and not create:
        return sigs, f"no baseline yet ({baseline}); not created from a failed run"
    if accept or not baseline.is_file():
        baseline.parent.mkdir(parents=True, exist_ok=True)
        old = set(baseline.read_text(encoding="utf-8").splitlines()) if baseline.is_file() else set()
        baseline.write_text("\n".join(sorted(old | set(sigs))) + "\n", encoding="utf-8")
        return [], f"baseline {'updated' if old else 'created'}: {baseline} ({len(old | set(sigs))} known lines)"
    known = set(baseline.read_text(encoding="utf-8").splitlines())
    return [s for s in sigs if s not in known], ""


COPY_MARK = ".mctest-copy"   # in a saves/ world = made by us from the template, safe to throw away


def clear_saves(run_dir):
    """Empty saves/: our template copies are deleted, anything else is moved to saves-archived-<time>/."""
    saves = run_dir / "saves"
    saves.mkdir(parents=True, exist_ok=True)
    archive = run_dir / f"saves-archived-{stamp_now()}"
    for w in [w for w in saves.iterdir() if w.is_dir()]:
        if (w / COPY_MARK).exists():
            shutil.rmtree(w)
        else:
            archive.mkdir(exist_ok=True)
            shutil.move(str(w), str(archive / w.name))
            print(f"archived world {w.name} to {archive}")


def restore_template(run_dir, tpl):
    clear_saves(run_dir)
    for t in tpl.iterdir():
        if t.is_dir():
            shutil.copytree(t, run_dir / "saves" / t.name)
            (run_dir / "saves" / t.name / COPY_MARK).write_text(f"copy of {t}\n")
            print(f"world reset from template {t}")


def save_template(run_dir, tpl):
    worlds = sorted((d for d in (run_dir / "saves").iterdir() if (d / "level.dat").exists()),
                    key=lambda d: (d / "level.dat").stat().st_mtime)
    if not worlds:
        return "no world in saves/ to keep as template"
    if tpl.exists():
        old = HERE / "templates" / "old" / f"{tpl.name}-{stamp_now()}"
        old.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tpl), str(old))
    shutil.copytree(worlds[-1], tpl / worlds[-1].name, ignore=shutil.ignore_patterns("session.lock", COPY_MARK))
    (worlds[-1] / COPY_MARK).write_text("kept as template; this copy is disposable\n")
    return f"world template saved: {tpl / worlds[-1].name}"


def config_path(project):
    return Path(project) if project.endswith(".json") else HERE / "projects" / f"{project}.json"


def load_config(project):
    p = config_path(project)
    if not p.is_file():
        sys.exit(f"no {p}: copy projects/<name>.example.json to it and set your paths")
    return json.loads(p.read_text(encoding="utf-8"))


def run_project(argv):
    """`mctest.py run <project>`: prep, launch the dev client, enter the world, run the project's
    scripts, close the game, write results/<project>-<time>/summary.md. Config: projects/<name>.json."""
    ap = argparse.ArgumentParser(prog="mctest.py run")
    ap.add_argument("project", help="name of projects/<name>.json, or a path to one")
    ap.add_argument("--scripts", nargs="*", help="override the config's script list")
    ap.add_argument("--keep-open", action="store_true", help="leave the game running afterwards")
    ap.add_argument("--accept-log", action="store_true",
                    help="add this run's log errors/warnings to the baseline instead of failing on them")
    ap.add_argument("--make-template", action="store_true",
                    help="start from a brand-new world, run the scripts (use the setup script), "
                         "then keep that world as templates/<project>/ for every later run")
    a = ap.parse_args(argv)
    cfg_path = config_path(a.project)
    cfg = load_config(a.project)
    repo, port = Path(cfg["repo"]), int(cfg["port"])
    run_dir = repo / cfg.get("runDir", "run/client")
    scripts = [Path(s) if Path(s).is_file() else HERE / "scripts" / s for s in (a.scripts or cfg["scripts"])]
    missing = [str(s) for s in scripts if not s.is_file()]
    if missing or not scripts:
        sys.exit(f"script not found: {', '.join(missing)}" if missing else "no scripts to run")

    if gb(port, "ping", timeout=10)[0]:
        sys.exit(f"something already answers on port {port}: close that game first")

    mods = run_dir / "mods"
    mods.mkdir(parents=True, exist_ok=True)
    jar = Path(cfg["devbridgeJar"])
    if not jar.is_file():
        sys.exit(f"devbridgeJar not found: {jar}")
    dest = mods / jar.name
    if not dest.exists() or (dest.stat().st_size, int(dest.stat().st_mtime)) != (jar.stat().st_size, int(jar.stat().st_mtime)):
        for old in mods.glob("devbridge-*.jar"):
            old.unlink()  # another devbridge version or an old build: two copies would crash on duplicate mod id
        shutil.copy2(jar, dest)
        print(f"installed {jar.name} into {mods}")
    prep(run_dir)
    tpl = HERE / "templates" / cfg_path.stem
    if a.make_template:
        clear_saves(run_dir)   # the title screen's "Create Test World" then makes a fresh one
    elif tpl.is_dir():
        restore_template(run_dir, tpl)
    else:
        print(f"no world template ({tpl}); using saves/ as is. Make one: "
              f"run {cfg_path.stem} --scripts <setup script> --make-template")

    out = HERE / "results" / f"{cfg_path.stem}-{stamp_now()}"
    out.mkdir(parents=True, exist_ok=True)
    log = out / "game.log"
    java_opts = " ".join(filter(None, [os.environ.get("JAVA_TOOL_OPTIONS"), f"-Ddevbridge.port={port}"]))
    env = dict(os.environ, JAVA_TOOL_OPTIONS=java_opts)
    if cfg.get("javaHome"):
        env["JAVA_HOME"] = cfg["javaHome"]
    task = cfg.get("gradleTask", "runClient")
    started = time.time()
    latest = run_dir / "logs" / "latest.log"
    game = {"proc": None, "logs": []}   # logs: game logs of sessions a restart ended

    def launch(mode):
        print(f"launching {task} in {repo} (log: {log})")
        with open(log, mode, encoding="utf-8") as lf:
            game["proc"] = subprocess.Popen(["cmd", "/c", str(repo / "gradlew.bat"), task, "--no-daemon",
                                             "--console=plain"], cwd=repo, env=env, stdout=lf, stderr=subprocess.STDOUT)
        ok, why = wait_for_bridge(port, game["proc"], cfg.get("bootSeconds", 900), log)
        if ok:
            print("client up; entering world")
            ok, why = enter_world(port, run_dir)
        return ok, why

    def restart():
        """Save + quit, relaunch the same world (saves/ is left alone), carry on. One client at a time:
        the old one is gone (killed if it hangs) before the new one starts."""
        stop_game(port, game["proc"])
        if latest.is_file() and latest.stat().st_mtime >= started:
            game["logs"].append(latest.read_text(encoding="utf-8", errors="replace"))
        return launch("a")

    results = []
    try:
        ok, why = launch("w")
        if not ok:
            results.append(("(launch)", 0, 1, why))
        else:
            print(f"in world {why!r}")
            for sp in scripts:
                try:
                    passed, total = run_script(sp, port, out / sp.stem, {"restart": restart})
                    results.append((sp.name, passed, total, ""))
                except Exception as e:  # bad JSON, client gone: record it, keep the summary
                    results.append((sp.name, 0, 1, f"{type(e).__name__}: {e}"))
                if not gb(port, "ping", timeout=10)[0]:
                    results.append(("(game died)", 0, 1, "client stopped answering; see the script report"))
                    break
    finally:
        proc = game["proc"]
        if a.keep_open and proc and proc.poll() is None:
            print("leaving the game open (--keep-open)")
        elif proc:
            stop_game(port, proc)

    scripts_ok = bool(results) and all(t and p == t for _, p, t, _ in results)
    if a.make_template:
        if scripts_ok and proc and proc.poll() is not None:
            note_tpl = save_template(run_dir, tpl)
        else:
            note_tpl = "template NOT saved: the run failed or the game is still open"
        print(note_tpl)

    if latest.is_file() and latest.stat().st_mtime >= started:   # an older run's log would lie
        # every session of this run (a restart step starts a new latest.log), in order
        text = "".join(game["logs"]) + latest.read_text(encoding="utf-8", errors="replace")
        (out / "latest.log").write_text(text, encoding="utf-8")
    new, note = scan_log(out / "latest.log", HERE / "baselines" / f"{cfg_path.stem}-log.txt", a.accept_log,
                         create=scripts_ok, rules=cfg.get("logNormalize", []))

    good = scripts_ok and not new
    md = [f"# {cfg_path.stem} run — {out.name}", "", f"**{'PASS' if good else 'FAIL'}**", "",
          "| Script | Passed | Report |", "|---|---|---|"]
    for name, p, t, why in results:
        link = f"[report]({Path(name).stem}/report.md)" if not why else why.replace("\n", " ")[:300]
        md.append(f"| {name} | {p}/{t} | {link} |")
    md.append(f"| log scan | {'FAIL' if new else 'ok'} | {len(new)} new error/warning lines |")
    if note:
        md.append(f"\n{note}")
    if a.make_template:
        md.append(f"\n{note_tpl}")
    if new:
        md += ["", "## New log lines (not in the baseline)", "",
               "Real problem → fix it. Known/harmless → rerun with `--accept-log`.", ""]
        md += [f"- `{s}`" for s in new]
    md.append(f"\nGame log: `latest.log` (gradle output: `game.log`)")
    (out / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md[2:]))
    print(f"-> {out}")
    sys.exit(0 if good else 1)


def run_script(script, port, out, ctx=None):
    """Run one step script against an already-running client. Returns (passed, total).
    Raises RuntimeError when no client answers."""
    script = Path(script)
    steps = json.loads(script.read_text(encoding="utf-8"))["steps"]
    stamp = stamp_now()
    started = time.time()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    ok, ping = gb(port, "ping", timeout=15)
    if not ok:
        raise RuntimeError(f"no devbridge on port {port}: {ping}")

    rows, failed = [], 0
    for n, step in enumerate(steps, 1):
        t = time.time()
        try:
            good, detail = run_step(port, step, out, n, ctx)
        except Exception as e:  # a crashed step is a failed step, the run goes on
            good, detail = False, f"{type(e).__name__}: {e}"
        hard_fail = not good and not step.get("optional")
        failed += hard_fail
        mark = "PASS" if good else ("SKIP" if step.get("optional") else "FAIL")
        rows.append({"n": n, "step": step, "result": mark, "detail": str(detail),
                     "seconds": round(time.time() - t, 1)})
        print(f"{n:3} {mark} {json.dumps(step)[:70]:70} {str(detail)[:90]}")
        if hard_fail and step.get("stopOnFail"):
            break
        if not good and "could not connect" in str(detail):
            # The game is gone (crashed or closed): every later step would fail the same way.
            crash = sorted((c for c in Path(ping.get("gameDir", ".")).glob("crash-reports/crash-*.txt")
                            if c.stat().st_mtime >= started), key=lambda c: c.stat().st_mtime)
            note = f"game stopped answering; crash report: {crash[-1]}" if crash else \
                "game stopped answering (no crash report from this script)"
            rows.append({"n": n + 1, "step": {"note": "ABORTED"}, "result": "FAIL", "detail": note,
                         "seconds": 0})
            failed += 1
            print(note)
            break

    (out / "report.json").write_text(json.dumps({"script": str(script), "ping": ping, "steps": rows},
                                                indent=2), encoding="utf-8")
    md = [f"# {script.name} — {stamp}", "",
          f"Client: {ping.get('mcVersion')}, {ping.get('mods')} mods, game dir `{ping.get('gameDir')}`",
          f"Result: **{len(rows) - failed}/{len(rows)} passed**", "",
          "| # | Result | Step | Detail |", "|---|---|---|---|"]
    for r in rows:
        step = json.dumps(r["step"]).replace("|", "\\|")
        detail = r["detail"].replace("|", "\\|").replace("\n", " ")[:160]
        if r["detail"].endswith(".png"):
            detail = f"![{r['detail']}]({r['detail']})"
        md.append(f"| {r['n']} | {r['result']} | {step} | {detail} |")
    (out / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\n{len(rows) - failed}/{len(rows)} passed -> {out}")
    return len(rows) - failed, len(rows)


if __name__ == "__main__":
    main()
