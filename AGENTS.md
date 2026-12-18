# HoodBridge

GABP bridge mod for HOOD plus tooling. See README.md for the architecture, setup and tool list.

## Facts that bite

- The game's source is the spec. Extract it with `python tools/extract_reference.py` in the HOOD mods workspace (`C:\Users\Steven\Desktop\projects\HOOD`) and read `reference/game/scripts/`. Never commit game source here.
- HOOD's Mod Guard flags this mod for `network` (TCPServer), `files` (OS.get_environment) and `hidden_code` (Expression). These are declared in `mod.json`. The player's consent is keyed to a SHA-256 of all mod files, so `tools/install.py` must run after every mod edit.
- Mod code must not name protected files (`mods.cfg`, `settings.cfg`, `override.cfg`, `scripts/modding/`...) in a mod that writes files, or Mod Guard blocks it. Keep that logic in `tools/`, outside the mod.
- Scripts in the mod load each other via `res://mods/hood_bridge/...`. No `class_name`.
- GABS sends tool args as `params.parameters`. The GABP docs say `arguments`. The server accepts both.
- GABS names tools `hood_<name>`. Don't prefix tool names in the mod.
- GABS stop signals the Python launcher, which can't close. The `lifecycle` hooks in the generated config run `taskkill` on HOOD.exe instead.

## Checks

`python tools/smoke.py` is the test: it launches the real game hidden and calls every tool. Run it after any change to the mod or tools. Expect about 1 to 2 minutes.
