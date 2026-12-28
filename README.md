<p align="center"><img src="assets/banner.svg" alt="HoodBridge" width="100%"></p>

# HoodBridge

An MCP server for [HOOD](https://store.steampowered.com/app/5165390/HOOD/). Your AI agent can start the game, look at it, and drive it: read the player, give items, teleport, press keys, click UI, take screenshots, record GIFs, run game scripts, and run a co-op pair. Handy for testing your own HOOD mods.

```
AI agent ← MCP (stdio) → hood_mcp.py ← local TCP, token → hood_bridge mod → HOOD
```

No extra installs beyond Python: the server uses only the standard library, plus one small bundled program (`native/hoodgif.exe`) that makes GIFs fast. If that can't run, Python does the same job, slower.

## Requirements

- Windows, with HOOD installed through Steam. Start it once so its data folder exists.
- Python 3.10 or newer.

## Install

```
git clone https://github.com/Steve524/HoodBridge
cd HoodBridge
python tools/install.py
```

`install.py` does three things:

1. Copies the `hood_bridge` mod into HOOD's mods folder (`%APPDATA%\Godot\app_userdata\HOOD\mods`).
2. Turns the mod on and approves it. HOOD asks once before it runs a mod that uses the network. The script records that approval for the mod's current files.
3. Prints the MCP config for your client.

Re-run it after updating HoodBridge: any change to the mod's files needs a fresh approval.

HOOD is found through Steam. If that fails, set `HOOD_EXE` to the full path of `HOOD.exe`.

## Add it to your MCP client

Claude Code:

```
claude mcp add hood -- python C:\path\to\HoodBridge\hood_mcp.py
```

Any client that takes a JSON config (Claude Desktop, Cursor, ...):

```json
{ "mcpServers": { "hood": { "command": "python", "args": ["C:\\path\\to\\HoodBridge\\hood_mcp.py"] } } }
```

Codex (`~/.codex/config.toml` or a project's `.codex/config.toml`):

```toml
[mcp_servers.hood]
command = "python"
args = ['C:\path\to\HoodBridge\hood_mcp.py']
```

## Use

1. `start_game`: launches HOOD in a hidden window, straight into a solo world that never saves, and returns once the world is up (about 30 s). Options:
   - `mods`: absolute paths of your mod folders. Each is copied in, enabled and approved first.
   - `visible: true` shows the window. `menu: true` stays on the title screen. `workshop: true` keeps Steam Workshop on (to publish).
   - `coop: true` hosts a co-op world and starts a second HOOD that joins it (about 2 minutes). Every game tool takes `instance: 2` to drive that client.
2. Any game tool. After you edit your mod, `restart_game` reinstalls it and starts again with the same options. There is no in-place mod reload: HOOD can't take a mounted mod's files back out, and its loader runs a changed mod only after a restart.
3. `stop_game` when done.

For agents: [`skills/hood-mods/SKILL.md`](skills/hood-mods/SKILL.md) is a playbook for testing and publishing mods with these tools. Copy it into your harness's skills folder, or point your mod project's `AGENTS.md` at it. The game also closes when your client disconnects.

The default solo session never saves. With `menu: true` the game runs normally, so anything you load or start from the menu can read and write your real saves. HOOD's saved fullscreen setting overrides the windowed flag, so the launcher turns `fullscreen` off in `settings.cfg` while the game boots and restores it right after.

## Tools

| Tool | Does |
|---|---|
| `start_game` / `restart_game` / `stop_game` / `game_status` | Start (and install your mods), restart after an edit, stop, check the game |
| `status` | Game version, in a world or not, FPS, day, clock, money |
| `wait_for_world` | Waits until the world and local player are up |
| `screenshot` | Saves a PNG of the game view or a SubViewport. Returns its path plus a small JPEG preview (`image: false` for the path only). With `seconds` or `frames`: records a GIF (or `format: frames` for PNGs, `format: workshop` for a good-looking GIF under 1 MB) at a steady `fps`, optionally with a per-physics-tick `trace` CSV |
| `player` | Position, facing, health, hunger, money, inventory |
| `teleport` | Moves the player, reports where they landed |
| `items` | Item ids and names, with a filter |
| `give_item` | Gives the player an item |
| `toast` | Shows a message in game |
| `scene_tree` | Compact tree under a path (name, class, script), or `find` nodes by name/class/script |
| `eval` | One GDScript expression. Names: `hood`, `tree`, `root`, `player`, plus `autoload(name)` and `node(path)` |
| `run_script` | Real GDScript with `await`, lambdas and class names. Adds `wait(s)`, `frames(n)`, `echo(v)`. Script errors come back from the log |
| `press_action` | Holds an input action, e.g. `interact`, `toggle_phone` |
| `click` | Clicks or hovers a Control by `path` or visible `text` (phone apps too), with real mouse events |
| `logs` | Tail of `godot.log` and `mods_log.txt`, with `filter` and `source` |
| `mods` | Every mod the loader found, with status |

## Safety

- The mod does nothing unless HoodBridge starts the game. It reads a port and a one-time token from its environment.
- It listens only on 127.0.0.1 and refuses any client without that token.
- `eval` and `run_script` run code inside the game, so only connect agents you trust.

## Using GABS instead

The mod speaks [GABP](https://github.com/pardeike/GABP), so [GABS](https://github.com/pardeike/GABS) works too. `python tools/install.py --gabs` writes a GABS config dir to `gabs/`. Then run `gabs server --configDir <repo>\gabs` and use `games_start` / `games_connect` / `games_call_tool` with `hood.<tool>`. Through GABS, record only with `format: frames` (hood_mcp.py does the GIF encoding), and `coop` isn't available.

## Development

- `mod/hood_bridge/`: the mod. `tools.json` lists the tools (shared with `hood_mcp.py`), `tools.gd` holds the handlers, `gabp_server.gd` the transport, and `main.gd` is the entry script.
- `hood_mcp.py`: the MCP server. `tools/launch.py` starts the game. `tools/install.py` installs the mod.
- `native/`: the GIF encoder, written in [Blood](https://github.com/anomalyco/blood). After changing it, rebuild `hoodgif.exe` in PowerShell from `native/`: `$env:BLOOD_CPU = "generic"; blood build -o hoodgif.exe`. `python -m unittest tests.test_gif` checks that it still matches the Python encoder byte for byte, and that Workshop GIFs decode and fit.
- `python tools/smoke.py`: an end-to-end test against the real game, about 4 to 5 minutes.
- `python tools/extract_reference.py`: copies HOOD's own scripts out of `HOOD.pck` into `reference/` (git-ignored) so you can read how the game works. Don't commit or share them.
