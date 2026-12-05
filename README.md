# devbridge-runner

Scripted in-game testing for Minecraft mods. One command starts your mod's dev client, loads a known test world, plays through a JSON step script (commands, key presses, clicks, right-clicks, screenshots), closes the game and writes a pass/fail report. A run also fails on missing-texture pixels in screenshots and on new errors in the game log.

Built on [devbridge](https://github.com/Flatts3000/devbridge) by Flatts3000 (MIT), the mod + Python CLI that lets a program drive a running client. This repo adds the runner around it. It needs the fork [restjack/devbridge](https://github.com/restjack/devbridge), which adds Shift-clicks, slot lists, typing and key down/up.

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
- **Log scan**: after the game closes, `ERROR`/`FATAL` lines, exception lines and warnings about missing models/textures/resources in `latest.log` are compared to `baselines/<project>-log.txt` (timestamps dropped, numbers normalized). New lines fail the run. The first run whose scripts all pass creates the baseline; `--accept-log` adds a run's lines to it. Only a log written during this run is scanned (a run that dies before the game starts fails instead of scanning an old log).

Self-checks: `python test_mctest.py` (no game: log scan, number checks, aim maths, what each step sends) and `python mctest.py run <project> --scripts selftest.json` (every input step live, on vanilla blocks, in any project).

## Setup

Needs Windows (the launcher uses `gradlew.bat` and `taskkill`; the step runner itself is cross-platform), Python 3.10+, Pillow, and a mod repo whose dev client runs with `gradlew runClient`.

1. **devbridge** (the fork): clone and build it for your Minecraft version, then install its CLI:
   ```
   git clone https://github.com/restjack/devbridge.git
   pip install -e devbridge/gamebridge pillow
   ```
   The fork adds what the slot, Shift-click, `type` and `holdKey` steps need: `click --shift`, `screen --slots`, the `type` verb and `key --down/--up`.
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
| `{"cmd": "give @s x", "expect": "Gave"}` | Server command as the player. Fails if it errors or the text is missing. `"retry": 90` re-runs it for up to 90 s until it passes (wait for a condition). `"expectFail": true` = it must fail (e.g. `execute if items ...` finding nothing) |
| `{"shot": "name"}` | Screenshot → `NN-name.png`; missing-texture check |
| `{"click": "Label"}` / `{"click": [x, y]}` | Click a vanilla widget by label, or GUI coordinates (screenshot pixel / 2). `"fromSlot": 36` = coordinates relative to that slot's centre (a modular GUI's buttons move with its grid); `"button": 1` right-click, `"shift": true` |
| `{"hover": [x, y]}` | Move the pointer to GUI coordinates and wait (`"settle"`, default 1.5 s) so a tooltip shows; follow with a `shot` |
| `{"key": "e"}` | Real key press (`"settle": s` = wait after) |
| `{"use": true}` | Right-click with the held item (select it first, e.g. `{"key": "1"}`) |
| `{"screen": "Inventory"}` | The open screen's class contains this (`"none"` = no screen) |
| `{"wait": 2}` / `{"waitWorld": 180}` | Sleep / wait for a loaded world with no screen |
| `{"look": true}` / `{"hud": false}` | Log what the crosshair hits / hide the HUD |
| `{"cmd": "...", "expectNum": ["([\\d,]+) items", ">=", 64]}` | Number check on a command: the regex's first group (commas allowed) compared with `=` `!=` `>=` `<=` `>` `<`. `"result"` instead of a regex = the command's return value (e.g. `execute if items ...` gives the count). A list of these checks them all. Works with `retry` (wait until a count is reached) |
| `{"aim": [x, y, z, "north"], "px": [4, 11]}` | Teleport in front of that block face and look at a point on it; `px` = face pixels from the viewer's left and from the bottom (default centre `[8, 8]`). Up/down faces: west→east, south→north. Fails unless `look` then reports that block and face. `"from": [x, y, z]` = where to stand |
| `{"mine": true}` | Break the block under the crosshair (`"timeoutMs"`). Use survival: in creative the block goes on the first tick and the dig carries on into the block behind |
| `{"slot": 36}` | Click a slot of the open container screen by its menu index (`gamebridge screen --slots` lists them). `"button": 1` right-click, `"shift": true` Shift-click, `"swap": 4` = hover + number key 4 (`"f"` offhand). Fails on an inactive (hidden, scrolled-away) slot |
| `{"slotCheck": 36, "item": "minecraft:stone", "count": [">=", 1]}` | Check a slot's item and count; `"carried"` checks the item on the cursor |
| `{"type": "text"}` | Type into the focused text box (click it first; `{"key": "t"}` opens chat) |
| `{"restart": true}` | Save and quit, relaunch the same world (not a fresh template copy), carry on. Only under `mctest.py run`. Both sessions' logs are scanned |
| `{"shot": "x", "holdKey": "left.shift"}` | Screenshot with a key held down (Jade's details, sneaking) |

Any step: `"optional": true` (a failure is a SKIP), `"stopOnFail": true` (end the script), `"ifScreen": "none"` (run it only when that screen is open, e.g. reopen an inventory a mod sometimes closes), `"note": "..."`.

`scripts/minecolonies-setup.json` + `scripts/minecolonies-smoke.json` are a full example: hut block models, creative inventory with JEI, founding a colony through its GUI, citizens spawning, the build tool preview.

## Other commands

```
python mctest.py SCRIPT.json --port 8611        # one script against a client you started yourself
python mctest.py --prep RUN_DIR                  # only the run-folder prep (game closed)
python mctest.py scanlog LOG BASELINE [--accept] [--project NAME]  # the log scan on any latest.log
```

## Limits

- Modded GUIs that aren't vanilla widgets (e.g. BlockUI in MineColonies/Structurize, Brandon's Core) can only be clicked by coordinates, measured from a screenshot at the fixed window size. Slots are the exception: `slot` finds them by index on any container screen. Coordinate and slot clicks move the real pointer first, because modular GUIs take hover from it, and fail if the game doesn't see the pointer land (3 tries).
- The client needs a desktop session and a GPU; it can't run headless.
- It checks what the scripts do. Whether something is fun or looks good is still a person's call.

## Licence

MIT (see `LICENSE`). devbridge is a separate project with its own MIT licence; this repo contains none of its code or jar.
