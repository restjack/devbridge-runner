"""Generates scripts/da-vault.json (the Rift Vault bot script, job 22 part B). Scratch helper, not shipped."""
import json
import sys

S = []
NUM = r"([\d,]+)"
COLOURS = ["White", "Orange", "Magenta", "Light Blue", "Yellow", "Lime", "Pink", "Gray", "Light Gray", "Cyan", "Purple",
           "Blue", "Brown", "Green", "Red", "Black"]
COBBLE = "minecraft:cobblestone"


def add(*steps):
    S.extend(steps)


def note(text):
    S.append({"note": text, "wait": 0})


def cmd(c, **kw):
    add(dict({"cmd": c}, **kw))


def key_item(c):
    comp = "" if c == 0 else f"[draconicascension:rift_colour={c}]"
    return f"item replace entity @s hotbar.4 with draconicascension:rift_colour_key{comp}"


def use_key(x, y, z, face, inlay, colour):
    """Right-click an inlay (0-2, left to right as you face the vault) with a key of that colour."""
    cmd(key_item(colour))
    add({"key": "5"}, {"aim": [x, y, z, face], "px": [4 + 4 * inlay, 11]}, {"use": True, "settle": 1})


def chan(cols, tier, items=None, vaults=None, retry=0):
    """Check one channel's line in /rift vault list: 'A/B/C <Tier>, N items, M vaults'."""
    name = "/".join(cols)
    checks = []
    if items is not None:
        checks.append([f"{name} {tier}, {NUM} items", "=", items])
    if vaults is not None:
        checks.append([f"{name} {tier}, [\\d,]+ items, (\\d+) vaults", "=", vaults])
    step = {"cmd": "rift vault list", "expectNum": checks}
    if retry:
        step["retry"] = retry
    add(step)


def open_vault(x, z, face="south"):
    add({"key": "7", "note": "empty hand (hotbar 7 stays empty)"},
        {"aim": [x, 151, z, face], "px": [8, 4]},
        {"use": True, "settle": 1.5},
        {"screen": "VaultScreen", "stopOnFail": True})


def close():
    add({"key": "escape", "settle": 1}, {"key": "escape", "ifScreen": "VaultScreen", "settle": 1})


def btn(zw, i, **kw):
    """The column of buttons right of the channel box: 0 settings, 1 sort, 2 fill, 3 crafting, 4 memory, 5 no-sort."""
    add(dict({"click": [zw + 153, 18 * i], "fromSlot": 36, "needRelease": True}, **kw))


def rel(dx, dy, **kw):
    add(dict({"click": [dx, dy], "fromSlot": 36, "needRelease": True}, **kw))


# settings tab, relative to vault slot 36 (the tab covers the grid zone, anchored at its top left)
SIDE = {"U": 65, "D": 113, "N": 163, "S": 213, "W": 265, "E": 314}
EXPORT, SCOPE, WHITELIST, NAME, NAME_SET = (4, 37), (113, 36), (222, 36), (141, 57), (272, 56)

# (id, name, x on the tier row, key colour, columns at 640x360, stack size per slot)
TIERS = [("drake", "Drake", -6, 14, 15, 128), ("wyvern", "Wyvern", -2, 11, 15, 256),
         ("draconic", "Draconic", 2, 13, 15, 512), ("chaotic", "Chaotic", 6, 10, 18, 1024)]
ROW = -6

# ------------------------------------------------------------------ setup
add({"waitWorld": 180, "stopOnFail": True})
cmd("gamemode creative")
cmd("time set noon")
cmd("weather clear")
cmd("clear @s", optional=True)
cmd("fill -16 151 -16 16 158 16 minecraft:air", optional=True)
cmd("fill -16 150 -16 16 150 16 minecraft:smooth_stone", optional=True)
cmd("kill @e[type=item]", optional=True)
cmd("rift vault list", expectNum=["shown of (\\d+)", "=", 0], note="the template world has no vaults")

# ------------------------------------------------------------------ tiers: place, key, capacity
note("Place: one vault of each tier on the tier row (facing south), each keyed to its own channel")
for i, (tid, tname, x, col, cols, cap) in enumerate(TIERS):
    cmd(f"item replace entity @s hotbar.0 with draconicascension:{tid}_rift_vault")
    add({"key": "1"}, {"aim": [x, 150, ROW, "up"]}, {"use": True, "settle": 1})
    cmd(f"execute if block {x} 151 {ROW} draconicascension:{tid}_rift_vault[facing=south]", expectNum=["result", "=", 1])
    use_key(x, 151, ROW, "south", 0, col)
    chan([COLOURS[col], "White", "White"], tname, items=0, vaults=1)
cmd("rift vault list", expectNum=["shown of (\\d+)", "=", 4], note="the default White channel emptied and went away")

for tid, tname, x, col, cols, cap in TIERS:
    zw = cols * 18
    note(f"Capacity, {tname}: one slot holds {cap} cobblestone (stacks x{cap // 64})")
    cmd("clear @s", optional=True)
    open_vault(x, ROW)
    add({"shot": f"grid_{tid}", "note": "the whole grid fits: no scroll bar"})
    cmd(f"item replace entity @s hotbar.0 with {COBBLE} 64")
    for n in range(cap // 64):   # Fill only takes from the main inventory, not the hotbar
        cmd(f"item replace entity @s inventory.{n} with {COBBLE} 64")
    add({"slot": 27, "shift": True, "note": "Shift-click one stack in"})
    add({"slotCheck": 36, "item": COBBLE, "count": 64})
    btn(zw, 2, note="Fill: tops up existing stacks from the inventory")
    add({"slotCheck": 36, "item": COBBLE, "count": cap}, {"slotCheck": 37, "count": 0})
    chan([COLOURS[col], "White", "White"], tname, items=cap)
    cmd(f"clear @s {COBBLE} 0", expectNum=["Found (\\d+)", "=", 64], note="the rest stayed in the inventory")
    add({"shot": f"capacity_{tid}"})
    cmd("clear @s")
    if tid == "drake":
        note("Unstackable items stay 1 per slot")
        cmd("item replace entity @s hotbar.7 with minecraft:diamond_sword")
        cmd("item replace entity @s hotbar.8 with minecraft:diamond_sword")
        add({"slot": 34, "shift": True}, {"slot": 35, "shift": True})
        add({"slotCheck": 37, "item": "minecraft:diamond_sword", "count": 1},
            {"slotCheck": 38, "item": "minecraft:diamond_sword", "count": 1})
        chan(["Red", "White", "White"], "Drake", items=130)
    close()

# ------------------------------------------------------------------ screens (Drake)
DZ = 15 * 18
note("Screens on the Drake vault: search, sort, memory, no-sort, crafting, settings, name, whitelist")
open_vault(-6, ROW)
cmd("item replace entity @s hotbar.0 with minecraft:oak_log 16")
add({"slot": 27, "shift": True})
add({"slotCheck": 39, "item": "minecraft:oak_log", "count": 16})
chan(["Red", "White", "White"], "Drake", items=146)
for q, shot in (("@minecraft", "search_mod"), ("#logs", "search_tag"), ("sword", "search_name")):
    rel(DZ + 72, -19, note="search box", needRelease=False)
    add({"type": q}, {"shot": shot})
    close()
    open_vault(-6, ROW)
btn(DZ, 1, note="sort")
add({"shot": "sorted"})
btn(DZ, 4, note="memory tool")
add({"slot": 36}, {"shot": "memory_slot"})
btn(DZ, 4, note="memory tool off")
btn(DZ, 5, note="no-sort tool")
add({"slot": 37}, {"shot": "no_sort_slot"})
btn(DZ, 5, note="no-sort tool off")
chan(["Red", "White", "White"], "Drake", items=146)
btn(DZ, 3, note="crafting 3x3")
add({"shot": "crafting"})
btn(DZ, 3)
btn(DZ, 0, note="settings tab")
add({"shot": "settings"})
rel(*NAME, note="channel name box", needRelease=False)
add({"type": "vaultbot"})
rel(*NAME_SET)
add({"shot": "settings_named"})
rel(*WHITELIST)
add({"shot": "whitelist"})
close()
cmd("rift vault info vaultbot", expect="vaultbot")

# ------------------------------------------------------------------ pick-ups (Chaotic: 1,024 in slot 36)
CZ = 18 * 18
note("Pick-ups from a 1,024 slot: never more than 64 at once, no dupes")
cmd("clear @s", optional=True)
open_vault(6, ROW)
add({"slot": 36}, {"slotCheck": "carried", "item": COBBLE, "count": ["<=", 64]},
    {"slotCheck": "carried", "count": 64}, {"slotCheck": 36, "count": 960})
add({"slot": 36, "note": "put it back"}, {"slotCheck": 36, "count": 1024}, {"slotCheck": "carried", "count": 0})
add({"slot": 36, "button": 1, "note": "right-click"}, {"slotCheck": "carried", "count": ["<=", 64]})
add({"slot": 36}, {"slotCheck": 36, "count": 1024}, {"slotCheck": "carried", "count": 0})
add({"slot": 36, "shift": True, "note": "Shift-click out"}, {"slotCheck": 36, "count": 960})
cmd(f"clear @s {COBBLE} 0", expectNum=["Found (\\d+)", "=", 64])
cmd(f"clear @s {COBBLE}")
chan(["Purple", "White", "White"], "Chaotic", items=960)
add({"slot": 36, "swap": 1, "note": "number key 1"}, {"slotCheck": 27, "item": COBBLE, "count": 64},
    {"slotCheck": 36, "count": 896})
cmd(f"clear @s {COBBLE} 0", expectNum=["Found (\\d+)", "=", 64])
cmd(f"clear @s {COBBLE}")
chan(["Purple", "White", "White"], "Chaotic", items=896)
note("Bundle: right-click on a vault slot changes nothing; left-click")
cmd("item replace entity @s hotbar.8 with minecraft:bundle")
add({"slot": 35}, {"slotCheck": "carried", "item": "minecraft:bundle"})
add({"slot": 36, "button": 1, "note": "right-click with a bundle does nothing on a vault slot (dupe fix)"},
    {"shot": "bundle_right_click"},
    {"slotCheck": 36, "item": COBBLE, "count": 896},
    {"slotCheck": "carried", "item": "minecraft:bundle", "count": 1})
chan(["Purple", "White", "White"], "Chaotic", items=896)
add({"slot": 36, "note": "left-click with the bundle"}, {"shot": "bundle_left_click"},
    {"slot": 38, "button": 1, "optional": True}, {"slot": 39, "button": 1, "optional": True})
close()
cmd("clear @s minecraft:bundle", optional=True)
chan(["Purple", "White", "White"], "Chaotic", items=896)
cmd(f"execute if items entity @s container.* {COBBLE}", expectFail=True, note="nothing extra in the inventory")

# ------------------------------------------------------------------ confirm screen (Drake has items)
note("Colour key with items involved: confirm screen. No changes nothing, Yes moves the vault (not the items)")
use_key(-6, 151, ROW, "south", 1, 5)
add({"screen": "ConfirmScreen", "stopOnFail": True}, {"shot": "confirm"}, {"click": "No", "settle": 1.5})
chan(["Red", "White", "White"], "Drake", items=146, vaults=1)
add({"use": True, "settle": 1.5}, {"screen": "ConfirmScreen", "stopOnFail": True}, {"click": "Yes", "settle": 1.5})
chan(["Red", "Lime", "White"], "Drake", items=0, vaults=1)
chan(["Red", "White", "White"], "Drake", items=146, vaults=0)
cmd("rift vault orphans", expectNum=["no vault: (\\d+)", "=", 1])
use_key(-6, 151, ROW, "south", 1, 0)
add({"screen": "ConfirmScreen", "stopOnFail": True}, {"click": "Yes", "settle": 1.5})
chan(["Red", "White", "White"], "Drake", items=146, vaults=1)
cmd("rift vault orphans", expectNum=["no vault: (\\d+)", "=", 0])

# ------------------------------------------------------------------ all tiers in all facings
note("Every tier in every facing (these share the default White channel)")
ROWS = [("drake", 2), ("wyvern", 6), ("draconic", 10), ("chaotic", -12)]
FACINGS = [("north", -9, (0.5, -2.0)), ("east", -3, (3.0, 0.5)), ("south", 3, (0.5, 3.0)), ("west", 9, (-2.0, 0.5))]
for tid, z in ROWS:
    cmd(f"item replace entity @s hotbar.0 with draconicascension:{tid}_rift_vault")
    add({"key": "1"})
    for face, x, (dx, dz) in FACINGS:
        add({"aim": [x, 150, z, "up"], "from": [x + dx, 151, z + dz]}, {"use": True, "settle": 0.7})
        cmd(f"execute if block {x} 151 {z} draconicascension:{tid}_rift_vault[facing={face}]", expectNum=["result", "=", 1])
cmd("gamemode spectator", note="shots from the air")
for name, tp in (("facings_from_south", "0 157 17 180 32"), ("facings_from_north", "0 157 -17 0 32"),
                 ("facings_from_east", "17 157 0 90 32"), ("facings_from_west", "-17 157 0 -90 32")):
    cmd(f"tp @s {tp}")
    add({"wait": 1}, {"shot": name})
cmd("tp @s 0 153 -2.5 180 22")
add({"wait": 1}, {"shot": "tiers_day"})
cmd("time set midnight")
add({"wait": 2}, {"shot": "tiers_night"})
cmd("time set noon")
cmd("gamemode creative")

# ------------------------------------------------------------------ 16 inlay colours
note("A key on each inlay, left to right: every dye colour shows on an inlay")
# first colours avoid Red/Blue/Green/Purple/Yellow: X/White/White is a tier (or pipes) channel with items, and
# joining one asks first (that confirm is tested above)
PAINT = [("north", -9, 2, [1, 2, 3]), ("east", -3, 2, [5, 6, 4]), ("south", 3, 2, [7, 8, 9]),
         ("west", 9, 2, [12, 10, 11]), ("north", -9, 6, [15, 13, 14])]
for face, x, z, cols in PAINT:
    for inlay, c in enumerate(cols):
        if c == 0:
            continue   # white is every inlay's default
        use_key(x, 151, z, face, inlay, c)
    add({"cmd": "rift vault list", "expect": "/".join(COLOURS[c] for c in cols)})
cmd("gamemode spectator")
for name, tp in (("inlays_north_faces", "0 153.5 -1.5 0 18"), ("inlays_south_faces", "0 153.5 4.5 180 18"),
                 ("inlays_east_west", "0 153.5 4.5 0 18")):
    cmd(f"tp @s {tp}")
    add({"wait": 1}, {"shot": name})
cmd("gamemode creative")

# ------------------------------------------------------------------ pipes
note("Pipes: hopper in, Personal export off by default, export on, a side set to Off; comparator")
PX, PZ = -13, -2
cmd("item replace entity @s hotbar.0 with draconicascension:drake_rift_vault")
add({"key": "1"}, {"aim": [PX, 150, PZ, "up"]}, {"use": True, "settle": 1})
use_key(PX, 151, PZ, "south", 0, 4)
chan(["Yellow", "White", "White"], "Drake", items=0, vaults=1)
cmd(f"setblock {PX} 151 {PZ + 1} minecraft:comparator[facing=north]")
add({"wait": 1})
cmd(f"data get block {PX} 151 {PZ + 1} OutputSignal", expectNum=["data: (\\d+)", "=", 0], note="empty: comparator 0")
cmd(f"setblock {PX} 152 {PZ} minecraft:hopper[facing=down]")
cmd(f"item replace block {PX} 152 {PZ} container.0 with {COBBLE} 5")
chan(["Yellow", "White", "White"], "Drake", items=5, retry=10)
cmd(f"data get block {PX} 151 {PZ + 1} OutputSignal", expectNum=["data: (\\d+)", ">=", 1], retry=5)
cmd(f"setblock {PX} 150 {PZ} minecraft:hopper[facing=down]", note="hopper under the vault")
add({"wait": 4})
cmd(f"execute if items block {PX} 150 {PZ} container.* {COBBLE}", expectFail=True,
    note="export is off by default for Personal: the hopper below gets nothing")
chan(["Yellow", "White", "White"], "Drake", items=5)
open_vault(PX, PZ)
btn(DZ, 0)
rel(*EXPORT, note="export on")
add({"shot": "settings_export_on"})
close()
cmd(f"execute if items block {PX} 150 {PZ} container.* {COBBLE}", expectNum=["result", "=", 5], retry=15)
chan(["Yellow", "White", "White"], "Drake", items=0)
cmd(f"data get block {PX} 151 {PZ + 1} OutputSignal", expectNum=["data: (\\d+)", "=", 0], retry=5)
open_vault(PX, PZ)
btn(DZ, 0)
rel(SIDE["U"], 15, note="Up: Both -> Off")
add({"shot": "settings_up_off"})
close()
cmd(f"item replace block {PX} 152 {PZ} container.0 with {COBBLE} 3")
add({"wait": 4})
cmd(f"execute if items block {PX} 152 {PZ} container.* {COBBLE}", expectNum=["result", "=", 3],
    note="the top side is Off: nothing goes in")
chan(["Yellow", "White", "White"], "Drake", items=0)

note("Scope and gem: Public (left-click: Personal -> Public when the owner has no team)")
open_vault(PX, PZ)
btn(DZ, 0)
add({"wait": 0.5})
rel(*SCOPE)
add({"shot": "settings_public"})
close()
add({"cmd": "rift vault list", "expect": "Public"})
cmd("gamemode spectator")
cmd(f"tp @s {PX + 0.5} 153.2 {PZ + 2.2} 180 40")
add({"wait": 1}, {"shot": "gem_public"})
cmd("tp @s -5.5 153.2 -3.8 180 40")
add({"wait": 1}, {"shot": "gem_personal"})
cmd("gamemode creative")

# ------------------------------------------------------------------ Jade
note("Jade on the Chaotic vault, with and without Shift (details)")
add({"key": "7"}, {"aim": [6, 151, ROW, "south"], "px": [8, 4]}, {"wait": 1})
add({"shot": "jade"}, {"shot": "jade_shift", "holdKey": "left.shift"})

# ------------------------------------------------------------------ break and replace, orphans, recover
note("Break the Drake vault (survival): items stay in the channel; replace it; recover it by command")
cmd("clear @s")
cmd("gamemode survival")
cmd("item replace entity @s hotbar.1 with minecraft:netherite_pickaxe")
add({"key": "2"}, {"aim": [-6, 151, ROW, "south"], "px": [8, 4]}, {"mine": True, "timeoutMs": 15000})
cmd(f"tp @s -5.5 151 {ROW + 0.5}", note="stand where it dropped to pick it up")
cmd(f"execute if block -6 151 {ROW} minecraft:air", expectNum=["result", "=", 1])
add({"wait": 1.5})
chan(["Red", "White", "White"], "Drake", items=146, vaults=0)
cmd("rift vault orphans", expectNum=["no vault: (\\d+)", "=", 1])
cmd("execute if items entity @s hotbar.0 draconicascension:drake_rift_vault", expectNum=["result", "=", 1],
    note="the broken vault dropped and was picked up")
cmd("gamemode creative")
add({"key": "1"}, {"aim": [-6, 150, ROW, "up"]}, {"use": True, "settle": 1})
chan(["Red", "White", "White"], "Drake", items=146, vaults=1)
cmd("gamemode survival")
add({"key": "2"}, {"aim": [-6, 151, ROW, "south"], "px": [8, 4]}, {"mine": True, "timeoutMs": 15000})
cmd(f"tp @s -5.5 151 {ROW + 0.5}")
add({"wait": 1.5})
cmd("clear @s draconicascension:drake_rift_vault")
chan(["Red", "White", "White"], "Drake", items=146, vaults=0)
cmd("rift vault recover vaultbot")
cmd("execute if items entity @s hotbar.0 draconicascension:drake_rift_vault", expectNum=["result", "=", 1])
cmd("gamemode creative")
add({"key": "1"}, {"aim": [-6, 150, ROW, "up"]}, {"use": True, "settle": 1})
chan(["Red", "White", "White"], "Drake", items=146, vaults=1)
cmd("rift vault orphans", expectNum=["no vault: (\\d+)", "=", 0])

# ------------------------------------------------------------------ restart
note("Restart: everything persists")
cmd("rift vault list", expectNum=["shown of (\\d+)", ">=", 1])
add({"restart": True, "stopOnFail": True})
chan(["Red", "White", "White"], "Drake", items=146, vaults=1)
chan(["Blue", "White", "White"], "Wyvern", items=256, vaults=1)
chan(["Green", "White", "White"], "Draconic", items=512, vaults=1)
chan(["Purple", "White", "White"], "Chaotic", items=896, vaults=1)
add({"cmd": "rift vault list", "expect": "Orange/Magenta/Light Blue"})
cmd("rift vault info vaultbot", expect="vaultbot")
cmd(f"execute if items block {PX} 150 {PZ} container.* {COBBLE}", expectNum=["result", "=", 5])
cmd("execute if block 3 151 10 draconicascension:draconic_rift_vault[facing=south]", expectNum=["result", "=", 1])
open_vault(6, ROW)
add({"slotCheck": 36, "item": COBBLE, "count": [">=", 1]}, {"shot": "after_restart_chaotic"})
close()

json.dump({"about": "Rift Vault (job 19) single-player test list, job 22 part B. Needs the combined test build "
                    "(projects/draconic-ascension.json repo = the test/combined worktree) and the devbridge fork. "
                    "Generated layout: tier row z=-6, facing rows z=2/6/10/-12, pipes vault at -13 151 -2.",
           "steps": S}, open(sys.argv[1], "w", encoding="utf-8"), indent=1)
print(len(S), "steps")
