<p align="center"><img src="assets/banner.svg" alt="HoodBridge" width="100%"></p>

# HoodBridge

An MCP server for [HOOD](https://store.steampowered.com/app/5165390/HOOD/). Your AI agent can start the game, look at it, and drive it: read the player, give items, teleport, press keys, take screenshots, and run game script expressions. Handy for testing your own HOOD mods.

```
AI agent ← MCP (stdio) → hood_mcp.py ← local TCP, token → hood_bridge mod → HOOD
```

No extra installs beyond Python: the server uses only the standard library.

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

1. `start_game`: launches HOOD in a hidden window, straight into a solo world that never saves. It takes about a minute. Pass `visible: true` to see the window, or `menu: true` to stay on the title screen.
2. `wait_for_world`, then any game tool.
3. `stop_game` when done. The game also closes when your client disconnects.

The default solo session never saves. With `menu: true` the game runs normally, so anything you load or start from the menu can read and write your real saves. HOOD's saved fullscreen setting overrides the windowed flag, so the launcher turns `fullscreen` off in `settings.cfg` while the game boots and restores it right after.

## Tools

| Tool | Does |
|---|---|
| `start_game` / `stop_game` / `game_status` | Start, stop, check the game |
| `status` | Game version, in a world or not, FPS, day, clock, money |
| `wait_for_world` | Waits until the world and local player are up |
| `screenshot` | PNG of the game view, as an image plus its file path |
| `player` | Position, facing, health, hunger, money, inventory |
| `teleport` | Moves the player |
| `items` | Item ids and names, with a filter |
| `give_item` | Gives the player an item |
| `toast` | Shows a message in game |
| `scene_tree` | Nodes under a path: class, script |
| `eval` | One GDScript expression. Names: `hood`, `tree`, `root`, `player`, plus `autoload(name)` and `node(path)` |
| `press_action` | Holds an input action, e.g. `interact`, `toggle_phone` |
| `logs` | Tail of `godot.log` plus `mods_log.txt` |
| `mods` | Every mod the loader found, with status |

## Safety

- The mod does nothing unless HoodBridge starts the game. It reads a port and a one-time token from its environment.
- It listens only on 127.0.0.1 and refuses any client without that token.
- `eval` runs code inside the game, so only connect agents you trust.

## Using GABS instead

The mod speaks [GABP](https://github.com/pardeike/GABP), so [GABS](https://github.com/pardeike/GABS) works too. `python tools/install.py --gabs` writes a GABS config dir to `gabs/`. Then run `gabs server --configDir <repo>\gabs` and use `games_start` / `games_connect` / `games_call_tool` with `hood.<tool>`.

## Development

- `mod/hood_bridge/`: the mod. `tools.json` lists the tools (shared with `hood_mcp.py`), `tools.gd` holds the handlers, `gabp_server.gd` the transport, and `main.gd` is the entry script.
- `hood_mcp.py`: the MCP server. `tools/launch.py` starts the game. `tools/install.py` installs the mod.
- `python tools/smoke.py`: an end-to-end test against the real game, about 1 to 2 minutes.
- `python tools/extract_reference.py`: copies HOOD's own scripts out of `HOOD.pck` into `reference/` (git-ignored) so you can read how the game works. Don't commit or share them.
