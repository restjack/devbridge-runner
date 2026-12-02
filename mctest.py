"""Run a JSON step script against a Minecraft dev client that has the devbridge mod loaded.

Usage:
    python mctest.py --prep RUN_DIR        (game closed: mute + no tutorial toast)
    python mctest.py SCRIPT.json --port 8611 [--out DIR]

Each step is one object with one verb key (plus optional "note", "optional"):
    {"cmd": "give @s minecraft:stone", "expect": "Gave"}  server command as the player
    {"shot": "name"}                                     screenshot, copied into the report folder
    {"click": "Button label"} / {"click": [x, y]}        GUI click (label = vanilla widgets only;
                                                         x,y = GUI coords = screenshot px / 2 after
                                                         --prep; the only way into BlockUI windows)
    {"key": "escape"}                                    real keypress
    {"use": true}                                        right-click with the held item
    {"screen": "CreateWorldScreen"}                      assert open screen class contains this
                                                         ("none" = no screen open)
    {"wait": 2}                                          seconds
    {"waitWorld": 180}                                   wait until a world is loaded, no screen open
    {"look": true}                                       log what the crosshair hits
    {"hud": false}                                       hide/show HUD

Every step runs through the `gamebridge` CLI (pip install -e <devbridge>/gamebridge), so all its
checks (unique label match, screen-open guards) apply. Writes report.md + report.json into --out.
Exit code 1 if any non-optional step failed.
"""
import argparse
import datetime
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


def gb(port, *args, timeout=120):
    """One gamebridge call. Returns (ok, parsed-json-or-text)."""
    p = subprocess.run([sys.executable, "-m", "gamebridge.cli", "--devbridge", str(port), "--json",
                        *args], capture_output=True, text=True, timeout=timeout)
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
    if not r.get("success"):
        return False, f"command failed: {text}"
    if "expect" in step and step["expect"] not in text:
        return False, f"expected {step['expect']!r} in: {text}"
    return True, text


def run_step(port, step, out, n):
    if "cmd" in step:
        # "retry": N = keep re-running for up to N seconds until it passes (wait for a condition)
        end = time.time() + step.get("retry", 0)
        while True:
            good, detail = run_cmd(port, step)
            if good or time.time() >= end or "could not connect" in str(detail):
                return good, detail
            time.sleep(2)
    if "shot" in step:
        ok, r = gb(port, "shot", step["shot"])
        if not ok:
            return False, r
        dest = out / f"{n:02d}-{step['shot']}.png"
        shutil.copyfile(r["path"], dest)
        return True, dest.name
    if "click" in step:
        c = step["click"]
        args = ["click", "--text", c] if isinstance(c, str) else ["click", str(c[0]), str(c[1])]
        ok, r = gb(port, *args)
        time.sleep(step.get("settle", 1))   # screens change a frame or more after the click
        return ok, r if not ok else json.dumps(r)[:200]
    if "key" in step:
        ok, r = gb(port, "key", step["key"])
        time.sleep(step.get("settle", 1))
        return ok, r if not ok else json.dumps(r)[:200]
    if "use" in step:
        ok, r = gb(port, "use")
        time.sleep(step.get("settle", 1))
        return ok, r if not ok else json.dumps(r)[:200]
    if "screen" in step:
        ok, r = gb(port, "screen")
        if not ok:
            return False, r
        cur = str(r.get("screen"))
        want = step["screen"]
        hit = cur in ("None", "") if want == "none" else want in cur
        return hit, f"screen is {cur}"
    if "wait" in step:
        time.sleep(step["wait"])
        return True, f"waited {step['wait']}s"
    if "waitWorld" in step:
        return wait_world(port, step["waitWorld"])
    if "look" in step:
        ok, r = gb(port, "look")
        return ok, r if not ok else json.dumps(r)[:300]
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


def main():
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
    steps = json.loads(script.read_text(encoding="utf-8"))["steps"]
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = Path(a.out or Path(__file__).parent / "results" / f"{script.stem}-{stamp}")
    out.mkdir(parents=True, exist_ok=True)

    ok, ping = gb(a.port, "ping", timeout=15)
    if not ok:
        sys.exit(f"no devbridge on port {a.port}: {ping}")

    rows, failed = [], 0
    for n, step in enumerate(steps, 1):
        t = time.time()
        try:
            good, detail = run_step(a.port, step, out, n)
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
            crash = sorted(Path(ping.get("gameDir", ".")).glob("crash-reports/crash-*.txt"))
            note = f"game stopped answering; newest crash report: {crash[-1]}" if crash else \
                "game stopped answering (no crash report)"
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
        step = r["step"].get("note") or json.dumps(r["step"])
        detail = r["detail"].replace("|", "\\|").replace("\n", " ")[:160]
        if r["detail"].endswith(".png"):
            detail = f"![{r['detail']}]({r['detail']})"
        md.append(f"| {r['n']} | {r['result']} | {step} | {detail} |")
    (out / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\n{len(rows) - failed}/{len(rows)} passed -> {out}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
