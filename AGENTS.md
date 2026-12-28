# HoodBridge

MCP server for HOOD: `hood_mcp.py` (stdlib-only MCP stdio server) talks GABP to the `hood_bridge` mod inside the game. GABS also works with the same mod. See README.md for setup and the tool list.

## Facts that bite

- The game's source is the spec. Run `python tools/extract_reference.py` to pull HOOD's scripts out of `HOOD.pck` into `reference/game/` (git-ignored), then read `reference/game/scripts/`. Never commit game source here.
- HOOD's Mod Guard flags this mod for `network` (TCPServer), `files` (OS.get_environment) and `hidden_code` (Expression, and GDScript.new for run_script). These are declared in `mod.json`. The player's consent is keyed to a SHA-256 of all mod files, so `tools/install.py` must run after every mod edit.
- Mod code must not name protected files (`mods.cfg`, `settings.cfg`, `override.cfg`, `scripts/modding/`...) in a mod that writes files, or Mod Guard blocks it. Keep that logic in `tools/`, outside the mod.
- Scripts in the mod load each other via `res://mods/hood_bridge/...`. No `class_name`.
- Tools are declared once in `mod/hood_bridge/tools.json` (read by both the mod and `hood_mcp.py`). Add a tool: a descriptor there plus a `_<name>` handler in `tools.gd`.
- `skills/hood-mods/SKILL.md` teaches agents in mod projects how to use these tools. When a tool's behavior or workflow changes, update it in the same PR.
- `hood_mcp.py` answers the legacy `initialize` handshake and returns method-not-found for `server/discover`, which per the 2026-07-28 spec makes modern clients fall back. Never print to stdout outside MCP messages; log to stderr.
- The mod keeps one client and the newest connection wins: a hello can stall while the game loads the world, so clients reconnect.
- GABS sends tool args as `params.parameters`. The GABP docs say `arguments`. The server accepts both.
- GABS names tools `hood_<name>`. Don't prefix tool names in the mod.
- The co-op client (`start_game` `coop`) writes its own log (`--log-file`, passed to the mod as `HOODBRIDGE_LOG`) and plays as `--account-id=local:hoodbridge-client`. Both instances share `mods_log.txt` and `settings.cfg`.
- Recording slows game time when the window can't keep up by lowering `Engine.time_scale` and `physics_ticks_per_second` together, so each physics step stays 1/60 s. It must put both back.
- GIFs are encoded by `native/hoodgif.exe` (Blood), with `tools/gif.py` as the fallback. Both must make the same bytes, except `format: workshop` (`native/workshop.blood`), which has no Python version: change them together, and commit the rebuilt exe with its source. Build with `BLOOD_CPU=generic`, or it crashes on CPUs without AVX2.
- No in-place mod reload: `ProjectSettings.load_resource_pack` can't unmount, and HOOD's loader answers a changed running mod with `RESTART_UPDATED`. Don't fake one.
- GABS stop signals the Python launcher, which can't close. The `lifecycle` hooks in the generated config run `taskkill` on HOOD.exe instead.

## Checks

`python -m unittest tests.test_gif` after any change to `native/` or `tools/gif.py`.

`python tools/smoke.py` is the test: it launches the real game hidden, calls every tool, then starts a co-op pair. Run it after any change to the mod or tools. Expect about 4 to 5 minutes.
