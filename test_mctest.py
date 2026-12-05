"""Self-check, no game needed: python test_mctest.py
Log scan, number checks, aim maths, and what each new step sends to gamebridge (gb is faked)."""
import math
import tempfile
from pathlib import Path

import mctest
from mctest import aim_pose, check_numbers, log_signatures, run_step, scan_log

NEO = "[02Dec2026 17:34:57.123] [Worker-Main-12/ERROR] [net.foo.Bar/]: Broken thing at Type@1f3d5e7a"
VANILLA = "[17:34:57] [Render thread/ERROR]: Broken vanilla thing 42"
WARN_OK = "[02Dec2026 17:34:57.123] [main/WARN] [x/]: some harmless warning"
WARN_BAD = "[02Dec2026 17:34:57.123] [main/WARN] [x/]: Missing model for foo:bar"
EXC = "java.lang.IllegalStateException: boom"


def main():
    sigs = log_signatures("\n".join([NEO, VANILLA, WARN_OK, WARN_BAD, EXC, "plain text"]))
    assert sigs == ["ERROR Worker-Main-#: [net.foo.Bar/]: Broken thing at Type@#",
                    "ERROR Render thread: Broken vanilla thing #",
                    "WARN main: [x/]: Missing model for foo:bar",
                    "EXC java.lang.IllegalStateException: boom"], sigs

    # project rules
    bp = "[t] [main/WARN] [x/]: Missing resource /blueprints/minecolonies/medieval/hut.blueprint"
    assert log_signatures(bp, [["/blueprints/([^/]+)/[^/]+/", r"/blueprints/\1/*/"]]) == \
        ["WARN main: [x/]: Missing resource /blueprints/minecolonies/*/hut.blueprint"]

    # long lines that differ only at the end stay apart
    a, b = "[t] [main/ERROR]: " + "x" * 400 + "a", "[t] [main/ERROR]: " + "x" * 400 + "b"
    sa, sb = log_signatures(a)[0], log_signatures(b)[0]
    assert sa != sb and sa[:300] == sb[:300], (sa, sb)

    with tempfile.TemporaryDirectory() as d:
        log, base = Path(d) / "latest.log", Path(d) / "base.txt"
        log.write_text(NEO + "\n" + VANILLA + "\n")
        # failed run, no baseline: lines count as new, no baseline made
        new, note = scan_log(log, base, create=False)
        assert len(new) == 2 and not base.exists(), (new, note)
        # passed run: baseline made, nothing new
        new, note = scan_log(log, base)
        assert new == [] and "created" in note and base.exists(), (new, note)
        assert scan_log(log, base)[0] == []
        log.write_text(NEO + "\n[t] [main/FATAL]: new one\n")
        assert scan_log(log, base)[0] == ["FATAL main: new one"]
        assert scan_log(Path(d) / "missing.log", base)[0][0].startswith("no game log")
    steps_selfcheck()
    print("ok")


def fake_gb(replies):
    """Replace mctest.gb: records each call's args, answers from replies[verb] (a dict or a function of args)."""
    calls = []

    def gb(port, *args, timeout=120):
        calls.append(list(args))
        verb = next(a for a in args if not a.startswith("-") and a != "@s")
        r = replies.get(verb, {})
        return True, (r(args) if callable(r) else r)
    mctest.gb = gb
    mctest.time.sleep = lambda s: None
    return calls


def steps_selfcheck():
    real_gb, real_sleep = mctest.gb, mctest.time.sleep
    try:
        # expectNum: regex with commas, compare ops, the command's result value, a list of checks
        info = "  [ab12] Red Public - red red red Drake, 1,024 items, 2 vaults"
        assert check_numbers(["([\\d,]+) items", "=", 1024], info)[0]
        assert check_numbers([["([\\d,]+) items", ">=", 1000], ["(\\d+) vaults", "<=", 2]], info)[0]
        good, why = check_numbers(["([\\d,]+) items", "<=", 64], info)
        assert not good and "1024" in why, why
        assert check_numbers(["result", "=", 3], "", 3)[0]
        assert not check_numbers(["(\\d+) bananas", "=", 1], info)[0]

        # aim: from the computed spot, the look direction passes through the asked point
        for face in mctest.FACES:
            for px in ((8, 8), (4, 11), (12, 2)):
                (fx, fy, fz), yaw, pitch, (tx, ty, tz) = aim_pose(10, 151, -4, face, px)
                ex, ey, ez = fx, fy + mctest.EYE, fz
                d = (tx - ex, ty - ey, tz - ez)
                n = math.dist((0, 0, 0), d)
                look = (-math.sin(math.radians(yaw)) * math.cos(math.radians(pitch)),
                        -math.sin(math.radians(pitch)),
                        math.cos(math.radians(yaw)) * math.cos(math.radians(pitch)))
                assert all(abs(a / n - b) < 1e-3 for a, b in zip(d, look)), (face, px)
                assert 10 <= tx <= 11 and 151 <= ty <= 152 and -4 <= tz <= -3, (face, px, tx, ty, tz)
        # north face, viewer stands north looking south: their left is east, so px 4 is the east part
        assert aim_pose(0, 151, 0, "north", (4, 11))[3][0] > 0.5
        assert aim_pose(0, 151, 0, "south", (4, 11))[3][0] < 0.5

        # aim step: tp then look must report the block + face
        calls = fake_gb({"cmd": {"success": True, "output": "Teleported"},
                         "look": {"hit": {"pos": [1, 151, 2], "face": "north", "block": "minecraft:stone"}}})
        assert run_step(0, {"aim": [1, 151, 2, "north"]}, None, 1)[0]
        assert calls[0][-2] == "cmd" and calls[0][-1].startswith("tp @s "), calls
        assert not run_step(0, {"aim": [1, 151, 2, "east"]}, None, 1)[0]

        # slot steps read the slot list, then click / shift-click / hover + number key
        scr = {"screen": "x", "slots": [{"index": 36, "x": 100, "y": 50, "active": True, "item": "minecraft:cobblestone",
                                         "count": 1024},
                                        {"index": 37, "x": 118, "y": 50, "active": False, "item": None, "count": 0}],
               "carried": {"item": "minecraft:cobblestone", "count": 64}}
        calls = fake_gb({"screen": scr, "click": {"onRelease": True}, "cursor": {}, "key": {}})
        assert run_step(0, {"slot": 36, "shift": True, "button": 1}, None, 1)[0]
        assert calls[-1] == ["click", "100", "50", "--button", "1", "--shift"], calls[-1]
        assert run_step(0, {"slot": 36, "swap": 2}, None, 1)[0]
        assert calls[-2] == ["cursor", "100", "50"] and calls[-1] == ["key", "2"], calls[-2:]
        assert not run_step(0, {"slot": 37}, None, 1)[0]          # inactive
        assert run_step(0, {"click": [10, -5], "fromSlot": 36, "shift": True}, None, 1)[0]
        assert calls[-1] == ["click", "110", "45", "--button", "0", "--shift"], calls[-1]
        assert run_step(0, {"slotCheck": "carried", "item": "minecraft:cobblestone", "count": ["<=", 64]}, None, 1)[0]
        assert not run_step(0, {"slotCheck": 36, "count": ["<=", 64]}, None, 1)[0]

        # pointer check: a move the game didn't see is retried, then the click fails instead of missing silently
        moves = iter([{"pointerX": 3, "pointerY": 3, "focused": False}, {"pointerX": 110, "pointerY": 45}])
        calls = fake_gb({"screen": scr, "click": {"onRelease": True}, "cursor": lambda a: next(moves)})
        assert run_step(0, {"click": [10, -5], "fromSlot": 36}, None, 1)[0]
        assert [c[0] for c in calls if c[0] != "screen"] == ["cursor", "cursor", "click"], calls
        calls = fake_gb({"screen": scr, "click": {}, "cursor": {"pointerX": 3, "pointerY": 3, "focused": False}})
        good, why = run_step(0, {"slot": 36}, None, 1)
        assert not good and "did not move" in why and "focused: False" in why, why
        assert [c[0] for c in calls if c[0] != "screen"] == ["cursor"] * 3, calls   # no click after 3 misses

        # release check: onRelease false = a modular-GUI button saw no hover, so re-point and click again
        rel = iter([{"onRelease": False}, {"onRelease": True}])
        calls = fake_gb({"screen": scr, "cursor": {}, "click": lambda a: next(rel)})
        good, why = run_step(0, {"click": [10, -5], "fromSlot": 36, "needRelease": True}, None, 1)
        assert good and "(try 2)" in why, why
        assert [c[0] for c in calls if c[0] != "screen"] == ["cursor", "click"] * 2, calls
        calls = fake_gb({"screen": scr, "cursor": {}, "click": {"onRelease": False}})
        good, why = run_step(0, {"click": [10, -5], "fromSlot": 36, "needRelease": True}, None, 1)
        assert not good and "not taken after 3 tries" in why, why
        assert run_step(0, {"click": [10, -5], "fromSlot": 36}, None, 1)[0]
        assert sum(c[0] == "click" for c in calls) == 4, calls                  # default (BlockUI acts on press): one click
        calls = fake_gb({"cursor": {}, "click": {"onRelease": False, "changedScreen": True}})
        assert run_step(0, {"click": [10, -5], "needRelease": True}, None, 1)[0]  # click closed the screen: fine
        assert sum(c[0] == "click" for c in calls) == 1, calls

        # mine, type, cmd + expectNum
        calls = fake_gb({"mine": {"broke": True, "block": "minecraft:stone", "x": 0, "y": 1, "z": 2},
                         "type": lambda a: {"typed": len(a[-1]), "handled": len(a[-1])},
                         "cmd": {"success": True, "output": "Found 128 matching items", "result": 128}})
        assert run_step(0, {"mine": True}, None, 1)[0] and calls[-1][:2] == ["mine", "--expect-broken"]
        assert run_step(0, {"type": "@minecraft"}, None, 1)[0] and calls[-1] == ["type", "@minecraft"]
        assert run_step(0, {"cmd": "clear @s stone 0", "expectNum": ["Found (\\d+)", ">=", 128]}, None, 1)[0]
        assert not run_step(0, {"cmd": "clear @s stone 0", "expectNum": ["result", "=", 64]}, None, 1)[0]

        fake_gb({"cmd": {"success": False, "output": "Test failed"}})
        assert run_step(0, {"cmd": "execute if items block 0 0 0 container.* stone", "expectFail": True}, None, 1)[0]
        assert not run_step(0, {"cmd": "execute if items block 0 0 0 container.* stone"}, None, 1)[0]

        # restart: needs the run context, and calls it
        assert not run_step(0, {"restart": True}, None, 1)[0]
        hit = []
        assert run_step(0, {"restart": True}, None, 1, {"restart": lambda: hit.append(1) or (True, "back")})[0] and hit
    finally:
        mctest.gb, mctest.time.sleep = real_gb, real_sleep


if __name__ == "__main__":
    main()
