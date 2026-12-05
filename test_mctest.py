"""Self-check for the log scan (no game needed): python test_mctest.py"""
import tempfile
from pathlib import Path

from mctest import log_signatures, scan_log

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
    print("ok")


if __name__ == "__main__":
    main()
