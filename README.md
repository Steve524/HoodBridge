<p align="center"><img src="assets/banner.svg" alt="HoodBridge" width="100%"></p>

# HoodBridge

An MCP bridge for [HOOD](https://store.steampowered.com/app/5165390/HOOD/), built the same way as RimBridgeServer: a HOOD mod runs a [GABP](https://github.com/pardeike/GABP) server inside the game, and [GABS](https://github.com/pardeike/GABS) turns it into MCP tools.

```
AI agent ← MCP → gabs server --configDir gabs/ ← GABP → hood_bridge mod ← hood API → HOOD
```

The mod is idle unless GABS starts the game (it reads `GABP_SERVER_PORT` and `GABP_TOKEN`). It only listens on 127.0.0.1 and refuses clients without the token.

## Setup

Needs HOOD (Steam), Python 3.10+, and `gabs` 1.1+ on PATH.

```
python tools/install.py      # copy the mod into HOOD, enable + approve it, write gabs/config.json
python tools/smoke.py        # start HOOD hidden, call every tool, close it
```

Re-run `install.py` after any change to the mod. HOOD asks for consent again whenever a code mod's files change, and the script records that consent for you.

Then point an MCP client at GABS with this config dir (project-scoped, not global):

```json
{ "mcpServers": { "hood": { "command": "gabs", "args": ["server", "--configDir", "C:\\Users\\Steven\\Desktop\\projects\\HoodBridge\\gabs"] } } }
```

## Using it from an agent

1. `games_start` with `gameId: "hood"` (profile `solo` by default).
2. `games_connect` once the bridge is up. HOOD loads the world first, so `games_start` often reports "GABP not ready" at 20 s. That's expected.
3. `games_call_tool` with `tool: "hood.<name>"`.
4. `games_stop` when done.

| Profile | What it does |
|---|---|
| `solo` (default) | Window hidden off screen, straight into a solo world that never saves |
| `solo-visible` | Same, window on screen |
| `menu` | Hidden, stays on the title screen |

`tools/launch.py` handles the window. HOOD's saved fullscreen setting beats `--windowed`, so the launcher turns `fullscreen` off in `settings.cfg` for the boot only and restores it right after.

## Tools

| Tool | Does |
|---|---|
| `status` | Game version, in a world or not, FPS, day, clock, money |
| `wait_for_world` | Waits until the world and local player are up |
| `screenshot` | Saves a PNG of the game view, returns its path |
| `player` | Position, facing, health, hunger, money, inventory |
| `teleport` | Moves the player (host only) |
| `items` | Item ids and names, with a filter |
| `give_item` | Gives the player an item (host only) |
| `toast` | Shows a message in game |
| `scene_tree` | Nodes under a path: class, script |
| `eval` | One GDScript expression. `hood`, `tree`, `root`, `player`, plus `autoload(name)` and `node(path)` |
| `press_action` | Holds an input action, e.g. `interact`, `toggle_phone` |
| `logs` | Tail of `godot.log` plus `mods_log.txt` |
| `mods` | Every mod the loader found, with status |

## Layout

- `mod/hood_bridge/`: the HOOD mod. `gabp_server.gd` (transport), `tools.gd` (tools), `main.gd` (entry).
- `tools/install.py`, `tools/launch.py`, `tools/smoke.py`: install, GABS launcher, end-to-end test.
- `gabs/`: generated GABS config dir. Git-ignored: it holds machine paths and GABS runtime state.
