---
name: hood-mods
description: Use when building, testing or publishing a HOOD game mod, or driving HOOD through the HoodBridge `hood` MCP tools.
---

# HOOD mods with HoodBridge

HoodBridge is an MCP server that launches HOOD and drives it. Its tool descriptions are the reference for arguments. This skill is the playbook: the loop, the token-cheap habits, and the gotchas earlier sessions paid for.

## The loop

1. `start_game` with `mods: ["<absolute path to your mod folder>"]`. It copies the mod in, enables it, writes Mod Guard consent, and returns once the world is up (~30 s). Deploy and approve scripts are not needed.
2. Test with tools (below).
3. Edit the mod, then `restart_game`. It reinstalls the same mods and starts again with the same options. Every file change needs fresh consent, and restart_game handles that.
4. `stop_game` when done.

Close the game with `stop_game` every time. A forced kill (`taskkill /F`) trips HOOD's crash guard, which turns off every mod on the next boot. If mods come up disabled, start again with `mods` (it re-enables them) and check with the `mods` tool.

One agent drives the game at a time. The solo world never saves, so save/load paths are proven with unit tests, not the live game.

## Run scripts, not eval chains

`run_script` is the workhorse: real GDScript with `await`, lambdas, class names, signals and engine singletons (`Steam`). Put a whole test in one call: setup, act, wait, assert, return the evidence.

- Wait inside the script (`while not cond: await wait(0.5)`) instead of polling with repeated `eval` calls.
- Bind long node paths to a variable once: `var me = node("/root/HoodModLoader/Entry_<mod_id>")`. Every mod's entry node is named `Entry_<id>`.
- `echo(x)` collects progress notes. Script errors come back under `errors`, so read them before guessing.
- `eval` is for one quick read (`autoload("GameState").money`).

Handy game hooks: `autoload("GameState").add_money(n)`, `.time_of_day` (0..1), `autoload("UIManager").close_all()` (clears the phone or a story call that pops over your UI), `autoload("HoodModLoader").list()` (each row has `guard`, the Mod Guard verdict).

## Spend few tokens

- `screenshot` inlines a small JPEG. Pass `image: false` when you only need the saved PNG as proof (the path comes back).
- `scene_tree` with `find` (name, class or script) beats dumping a big subtree.
- `logs` with `filter: "<mod_id>"` or `"ERROR"`, never the full tail.
- `teleport` returns where the player landed. Aim at floor height: a target in the air drops the player, and one under the map sends them back to spawn.

## Publish to the Steam Workshop

Publishing is public: ask the user before you publish or update an item. Start with `start_game {menu: true, workshop: true, mods: [...]}` (Workshop is off by default). Then one `run_script` uses the game's own publisher:

```gdscript
var l = autoload("HoodModLoader")
while l.workshop == null or not l.workshop.available():
	await wait(1)
var row = l.list().filter(func(r): return r.id == "<mod_id>")[0]
var done = []
l.workshop.publish_done.connect(func(ok, text, id, legal): done.append([ok, text, id, legal]))
l.workshop.publish(row, "<Title>", "<description>", row.path.path_join("preview.png"), "public", "<change note>")
while done.is_empty():
	await wait(1)
return done[0]
```

- The preview image must sit inside the mod folder and be 1 MB at most.
- On first publish the game writes `workshop_id` into the installed copy's `mod.json`. Copy it back into your source `mod.json`, or the next publish creates a second item.
- `legal: true` means the author must accept Steam's Workshop agreement before the item shows.
- Steam's description is BBCode and won't show images hosted on GitHub. Gallery images go up through `Steam.addItemPreviewFile` in a later item update; keep GIFs under ~1 MB.

## When the game's API is unclear

The game's scripts are the spec. HoodBridge's `python tools/extract_reference.py` pulls them into `reference/game/scripts/` (git-ignored; never commit or share them). Read those before guessing at a method.
