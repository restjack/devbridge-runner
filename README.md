# devbridge-runner

Scripted in-game testing for Minecraft mods. One command starts your mod's dev client, loads a known test world, plays through a JSON step script (commands, key presses, clicks, right-clicks, screenshots), closes the game and writes a pass/fail report. A run also fails on missing-texture pixels in screenshots and on new errors in the game log.

Built on [devbridge](https://github.com/Flatts3000/devbridge) by Flatts3000 (MIT), the mod + Python CLI that lets a program drive a running client. This repo adds the runner around it.

```
python mctest.py run minecolonies
```

```
| Script                  | Passed | Report   |
| minecolonies-smoke.json | 63/63  | [report] |
| log scan                | ok     | 0 new error/warning lines |
```

## What a run does

1. **Prep** the dev run folder: game muted, tutorial toasts off, fixed 1280x720 window at GUI scale 2 (so click coordinates stay valid), devbridge jar installed into `mods`.
2. **World**: replaces `saves` with a fresh copy of the project's world template (if one exists).
3. **Launch** `gradlew runClient` with devbridge listening on the project's port, wait for the title screen, get into the world.
4. **Scripts**: run each step script, save screenshots, stop if the game dies (and name the crash report).
5. **Close** the game (kills the process tree if it hangs).
6. **Checks + report**: `results/<project>-<time>/summary.md` with one report per script, the screenshots and the game log. Exit code 0 = everything passed.

## Checks

- **Steps**: a command that errors, expected text that never shows, the wrong screen open, a missing button.
- **Crash**: the client stops answering mid-script.
- **Missing textures**: every screenshot is scanned for the missing-texture magenta (pure magenta with no green, which real magenta blocks don't have). 64+ pixels fails the step. Opt out per step with `"allowMagenta": true`.
- **Log scan**: after the game closes, `ERROR`/`FATAL` lines, exception lines and warnings about missing models/textures/resources in `latest.log` are compared to `baselines/<project>-log.txt` (timestamps dropped, numbers normalized). New lines fail the run. The first run whose scripts all pass creates the baseline; `--accept-log` adds a run's lines to it. Only a log written during this run is scanned (a run that dies before the game starts fails instead of scanning an old log). Self-check: `python test_mctest.py`.

## Setup

Needs Windows (the launcher uses `gradlew.bat` and `taskkill`; the step runner itself is cross-platform), Python 3.10+, Pillow, and a mod repo whose dev client runs with `gradlew runClient`.

1. **devbridge**: clone and build it for your Minecraft version, then install its CLI:
   ```
   git clone https://github.com/Flatts3000/devbridge.git
   git -C devbridge apply ../devbridge-runner/patches/devbridge-cli-null-screen.patch
   pip install -e devbridge/gamebridge pillow
   ```
   The patch fixes a CLI crash when a click closes the screen (tested against devbridge `6d91f1a`).
2. **Project config**: copy `projects/minecolonies.example.json` to `projects/<name>.json` and set:

   | Key | Meaning |
   |---|---|
   | `repo` | The mod repo (where `gradlew.bat` is) |
   | `runDir` | The dev run folder inside it (`run/client` for ModDevGradle, `runs/client` for some others) |
   | `gradleTask` | Usually `runClient` |
   | `javaHome` | JDK for the build |
   | `port` | devbridge port, one per project so two clients never collide |
   | `devbridgeJar` | The built devbridge jar |
   | `scripts` | Script files from `scripts/` to run |
   | `logNormalize` | Optional `[[regex, replacement], ...]` applied to log lines before comparing, for noise that changes every run (the MineColonies example folds its random style pack) |

   `projects/*.json` (except examples), `baselines/`, `templates/` and `results/` are git-ignored: they are per machine.
3. **World template** (once per project): `python mctest.py run <name> --scripts <setup script> --make-template`. Starts from a brand-new world, runs the setup script (game mode, time, a flat test area...), and keeps the closed world in `templates/<name>/`. Every later run starts from a copy. Worlds the runner didn't make are moved to `saves-archived-<time>`, never deleted.

## Step scripts

```json
{"steps": [
  {"waitWorld": 180, "stopOnFail": true},
  {"cmd": "setblock 0 151 0 minecraft:crafting_table"},
  {"cmd": "give @s minecraft:stick"},
  {"key": "1"},
  {"cmd": "tp @s 0 151 3 180 24"},
  {"use": true},
  {"screen": "CraftingScreen"},
  {"shot": "crafting_table"},
  {"key": "escape"}
]}
```

| Step | Does |
|---|---|
| `{"cmd": "give @s x", "expect": "Gave"}` | Server command as the player. Fails if it errors or the text is missing. `"retry": 90` re-runs it for up to 90 s until it passes (wait for a condition) |
| `{"shot": "name"}` | Screenshot → `NN-name.png`; missing-texture check |
| `{"click": "Label"}` / `{"click": [x, y]}` | Click a vanilla widget by label, or GUI coordinates (screenshot pixel / 2) |
| `{"hover": [x, y]}` | Move the pointer to GUI coordinates and wait (`"settle"`, default 1.5 s) so a tooltip shows; follow with a `shot` |
| `{"key": "e"}` | Real key press (`"settle": s` = wait after) |
| `{"use": true}` | Right-click with the held item (select it first, e.g. `{"key": "1"}`) |
| `{"screen": "Inventory"}` | The open screen's class contains this (`"none"` = no screen) |
| `{"wait": 2}` / `{"waitWorld": 180}` | Sleep / wait for a loaded world with no screen |
| `{"look": true}` / `{"hud": false}` | Log what the crosshair hits / hide the HUD |

Any step: `"optional": true` (a failure is a SKIP), `"stopOnFail": true` (end the script), `"ifScreen": "none"` (run it only when that screen is open, e.g. reopen an inventory a mod sometimes closes), `"note": "..."`.

`scripts/minecolonies-setup.json` + `scripts/minecolonies-smoke.json` are a full example: hut block models, creative inventory with JEI, founding a colony through its GUI, citizens spawning, the build tool preview.

## Other commands

```
python mctest.py SCRIPT.json --port 8611        # one script against a client you started yourself
python mctest.py --prep RUN_DIR                  # only the run-folder prep (game closed)
python mctest.py scanlog LOG BASELINE [--accept] [--project NAME]  # the log scan on any latest.log
```

## Limits

- Modded GUIs that aren't vanilla widgets (e.g. BlockUI in MineColonies/Structurize) can only be clicked by coordinates, measured from a screenshot at the fixed window size.
- The client needs a desktop session and a GPU; it can't run headless.
- It checks what the scripts do. Whether something is fun or looks good is still a person's call.

## Licence

MIT (see `LICENSE`). devbridge is a separate project with its own MIT licence; this repo only contains a patch for it, not its code or jar.
