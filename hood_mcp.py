"""HoodBridge MCP server: drive HOOD from any MCP client. No GABS, no packages.

  python hood_mcp.py

An MCP stdio server (newline-delimited JSON-RPC). start_game launches HOOD
(hidden window, solo world that never saves) with a fresh port and token, then
connects to the hood_bridge mod over GABP. The game's tools (mod/hood_bridge/
tools.json) are forwarded as MCP tools. The game is closed when the client
disconnects. Needs Windows, HOOD on Steam, and `python tools/install.py` once.
"""
import base64, json, os, secrets, socket, subprocess, sys, time, pathlib

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
import launch, install  # noqa: E402

SERVER_INFO = {"name": "hoodbridge", "version": "0.3.0"}
PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
BRIDGE_TOOLS = json.loads((ROOT / "mod" / "hood_bridge" / "tools.json").read_text(encoding="utf-8"))
START_TIMEOUT = 180
GAME_FLAGS = ["--no-workshop", "--no-intro"]

START_SCHEMA = {"type": "object", "properties": {
    "visible": {"type": "boolean", "description": "Show the game window (default false)."},
    "menu": {"type": "boolean", "description": "Stay on the title screen instead of starting a solo world (default false)."},
    "workshop": {"type": "boolean", "description": "Keep Steam Workshop on, e.g. to publish (default false)."},
    "mods": {"type": "array", "items": {"type": "string"},
             "description": "Absolute paths of mod folders (with mod.json) to install, enable and approve before launch."}}}
GAME_TOOLS = [
    {"name": "start_game", "description": "Start HOOD and connect. Default: hidden window, solo world that never saves; returns once the world is up (about 30 s).",
     "inputSchema": START_SCHEMA},
    {"name": "restart_game", "description": "Stop HOOD, reinstall the mods given to start_game, start again with the same options. The edit-test loop in one call.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "stop_game", "description": "Close the HOOD this server started.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "game_status", "description": "Is HOOD running and connected? Process id and bridge port.", "inputSchema": {"type": "object", "properties": {}}},
]


def log(msg):
    print(f"[hoodbridge] {msg}", file=sys.stderr, flush=True)


class Bridge:
    """A GABP client for the hood_bridge mod."""

    def __init__(self, port, token, timeout):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.buf = b""
        self.n = 0
        welcome = self.request("session/hello", {"token": token, "clientInfo": SERVER_INFO}, timeout)
        if "result" not in welcome:
            raise ConnectionError(f"bridge refused the session: {welcome.get('error')}")

    def request(self, method, params, timeout):
        self.n += 1
        msg_id = str(self.n)
        body = json.dumps({"v": "gabp/1", "id": msg_id, "type": "request", "method": method, "params": params}).encode()
        self.sock.settimeout(timeout)
        self.sock.sendall(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        while True:
            msg = self._read()
            if msg.get("type") == "response" and msg.get("id") == msg_id:
                return msg

    def _read(self):
        while b"\r\n\r\n" not in self.buf:
            self._fill()
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        length = next(int(l.split(b":", 1)[1]) for l in head.split(b"\r\n") if l.lower().startswith(b"content-length:"))
        while len(self.buf) < length:
            self._fill()
        body, self.buf = self.buf[:length], self.buf[length:]
        return json.loads(body)

    def _fill(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            raise ConnectionError("the game closed the connection")
        self.buf += chunk

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class Game:
    def __init__(self):
        self.proc = None
        self.bridge = None
        self.port = 0
        self.token = ""
        self.options = {}

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def status(self):
        return {"running": self.running(), "connected": self.running() and self.bridge is not None,
                "pid": self.proc.pid if self.running() else None, "port": self.port if self.running() else None}

    def start(self, visible=False, menu=False, workshop=False, mods=()):
        if self.running():
            return {**self.status(), "note": "already running"}
        self.options = {"visible": visible, "menu": menu, "workshop": workshop, "mods": list(mods)}
        exe = launch.find_hood_exe()
        if not exe:
            raise RuntimeError("HOOD.exe not found in any Steam library. Set HOOD_EXE to its path.")
        installed = [install.install_mod(m) for m in mods]
        others = hood_pids()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.token = secrets.token_hex(16)
        env = dict(os.environ, GABP_SERVER_PORT=str(self.port), GABP_TOKEN=self.token, GABS_GAME_ID="hood")
        flags = [f for f in GAME_FLAGS if workshop is False or f != "--no-workshop"] + ([] if menu else ["--solo", "--no-save"])
        self.proc = launch.start(exe, flags, visible=visible, env=env)
        log(f"started HOOD pid {self.proc.pid}, bridge port {self.port}")
        deadline = time.time() + START_TIMEOUT
        last = None
        while time.time() < deadline and self.running():
            try:
                # The game's main thread stalls while it loads the world: a hello can
                # time out, and the mod takes the newest connection, so just retry.
                self.bridge = Bridge(self.port, self.token, timeout=10)
                break
            except (OSError, ConnectionError, ValueError) as e:
                last = e
                time.sleep(1)
        if self.bridge is None:
            err = "HOOD exited during startup" if not self.running() else f"no answer from the hood_bridge mod ({last})"
            self.stop()
            raise RuntimeError(err + ". Is the mod installed and enabled? Run `python tools/install.py`.")
        out = self.status()
        if not menu:
            out["world"] = self.call("wait_for_world", {"timeout_s": max(10, deadline - time.time())}).get("ready", False)
        if installed:
            out["installed"] = installed
        if others:
            out["warning"] = f"other HOOD.exe already running (pid {', '.join(map(str, others))}); they can hold the game's ports"
        return out

    def restart(self):
        if not self.options:
            raise RuntimeError("Nothing to restart. Call start_game first.")
        self.stop()
        return self.start(**self.options)

    def stop(self):
        if self.bridge:
            self.bridge.close()
            self.bridge = None
        if self.running():
            pid = self.proc.pid
            subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True)  # asks the window to close
            try:
                self.proc.wait(20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(10)
        if self.proc is not None:
            self.proc.settled.join(5)
            launch.restore_settings()
        stopped = self.proc is not None
        self.proc = None
        return {"stopped": stopped}

    def call(self, name, args):
        if not self.running():
            self.bridge = None
            raise RuntimeError("HOOD isn't running. Call start_game first.")
        if self.bridge is None:
            raise RuntimeError("Not connected to the game. Call stop_game, then start_game.")
        # Tools that wait in game (wait_for_world's timeout_s, default 120; press_action's
        # seconds) get that long plus a margin before the call counts as lost.
        waits = float(args.get("timeout_s", 120 if name == "wait_for_world" else 0) or 0) + float(args.get("seconds", 0) or 0)
        timeout = 60.0 + waits
        try:
            reply = self.bridge.request("tools/call", {"name": name, "parameters": args}, timeout)
        except (OSError, ConnectionError, ValueError) as e:
            self.bridge.close()
            self.bridge = None
            raise RuntimeError(f"lost the connection to the game ({e})")
        if "error" in reply:
            raise RuntimeError(reply["error"].get("message", "tool failed"))
        return reply.get("result", {})


def hood_pids():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq HOOD.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    return [int(row.split('","')[1]) for row in out.splitlines() if row.lower().startswith('"hood.exe"')]


def dumps(data):
    return json.dumps(data, separators=(",", ":"))


game = Game()


def tool_result(name, args):
    try:
        if name == "start_game":
            data = game.start(bool(args.get("visible", False)), bool(args.get("menu", False)),
                              bool(args.get("workshop", False)), args.get("mods") or [])
        elif name == "restart_game":
            data = game.restart()
        elif name == "stop_game":
            data = game.stop()
        elif name == "game_status":
            data = game.status()
        elif any(t["name"] == name for t in BRIDGE_TOOLS):
            data = game.call(name, args)
        else:
            return {"content": [{"type": "text", "text": f"unknown tool: {name}"}], "isError": True}
    except Exception as e:  # every failure goes back to the agent as a tool error
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    preview = pathlib.Path(data.pop("preview", "")) if name == "screenshot" and data.get("preview") else None
    content = [{"type": "text", "text": dumps(data)}]
    if preview and preview.is_file():
        content.append({"type": "image", "mimeType": "image/jpeg", "data": base64.b64encode(preview.read_bytes()).decode()})
        preview.unlink()
    return {"content": content, "isError": False}


def handle(msg):
    method, params = msg.get("method"), msg.get("params") or {}
    if method == "initialize":
        wanted = params.get("protocolVersion")
        return {"protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {}}, "serverInfo": SERVER_INFO,
                "instructions": "Call start_game first (about 30 s; pass mods to install yours), then any game tool. "
                                "After editing a mod, restart_game. Multi-step or async work: run_script. stop_game when done."}
    if method == "ping":
        return {}
    if method == "tools/list":
        tools = GAME_TOOLS + [{k: t[k] for k in ("name", "description", "inputSchema")} for t in BRIDGE_TOOLS]
        return {"tools": tools}
    if method == "tools/call":
        return tool_result(params.get("name", ""), params.get("arguments") or {})
    raise LookupError(method)


def main():
    out = sys.stdout
    try:
        for line in sys.stdin.buffer:  # bytes: MCP is UTF-8, not the console code page
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                out.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}) + "\n")
                out.flush()
                continue
            if "id" not in msg or "method" not in msg:
                continue  # notifications and stray responses
            try:
                reply = {"jsonrpc": "2.0", "id": msg["id"], "result": handle(msg)}
            except LookupError as e:
                # Includes server/discover: legacy-handshake servers answer it with an
                # error so newer clients fall back to initialize.
                reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": f"method not found: {e}"}}
            out.write(dumps(reply) + "\n")
            out.flush()
    finally:
        game.stop()


if __name__ == "__main__":
    main()
