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
import gif, launch, install  # noqa: E402

SERVER_INFO = {"name": "hoodbridge", "version": "0.4.0"}
PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
BRIDGE_TOOLS = json.loads((ROOT / "mod" / "hood_bridge" / "tools.json").read_text(encoding="utf-8"))
START_TIMEOUT = 180
GAME_FLAGS = ["--no-workshop", "--no-intro"]
CLIENT_LOG = launch.USERDATA / "logs" / "hoodbridge_client.log"
WORKSHOP_BYTES = 1_000_000  # Steam refuses bigger preview images
CLIENT_ACCOUNT = "local:hoodbridge-client"  # its own player, not the host's Steam account

START_SCHEMA = {"type": "object", "properties": {
    "visible": {"type": "boolean", "description": "Show the game window (default false)."},
    "menu": {"type": "boolean", "description": "Stay on the title screen instead of starting a solo world (default false)."},
    "workshop": {"type": "boolean", "description": "Keep Steam Workshop on, e.g. to publish (default false)."},
    "mods": {"type": "array", "items": {"type": "string"},
             "description": "Absolute paths of mod folders (with mod.json) to install, enable and approve before launch."},
    "coop": {"type": "boolean", "description": "Host a co-op world and start a second HOOD that joins it. Game tools take instance: 2 to drive that client."}}}
GAME_TOOLS = [
    {"name": "start_game", "description": "Start HOOD and connect. Default: hidden window, solo world that never saves; returns once the world is up (about 30 s).",
     "inputSchema": START_SCHEMA},
    {"name": "restart_game", "description": "Stop HOOD, reinstall the mods given to start_game, start again with the same options. The edit-test loop in one call.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "stop_game", "description": "Close the HOOD this server started.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "game_status", "description": "Is HOOD running and connected? Process id and bridge port.", "inputSchema": {"type": "object", "properties": {}}},
]
INSTANCE_ARG = {"type": "number"}  # 2 = the co-op client, explained once under start_game coop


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


class Instance:
    """One HOOD process and its bridge connection."""

    def __init__(self):
        self.proc = None
        self.bridge = None
        self.port = 0
        self.token = ""

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def status(self):
        return {"running": self.running(), "connected": self.running() and self.bridge is not None,
                "pid": self.proc.pid if self.running() else None, "port": self.port if self.running() else None}

    def start(self, exe, flags, visible, deadline, log_file=launch.GODOT_LOG, env=None):
        self.port = free_port(socket.SOCK_STREAM)
        self.token = secrets.token_hex(16)
        env = dict(os.environ, **(env or {}), GABP_SERVER_PORT=str(self.port), GABP_TOKEN=self.token, GABS_GAME_ID="hood")
        self.proc = launch.start(exe, flags, visible=visible, env=env, log=log_file)
        log(f"started HOOD pid {self.proc.pid}, bridge port {self.port}")
        last = None
        while time.time() < deadline and self.running():
            try:
                # The game's main thread stalls while it loads the world: a hello can
                # time out, and the mod takes the newest connection, so just retry.
                self.bridge = Bridge(self.port, self.token, timeout=10)
                return
            except (OSError, ConnectionError, ValueError) as e:
                last = e
                time.sleep(1)
        err = "HOOD exited during startup" if not self.running() else f"no answer from the hood_bridge mod ({last})"
        self.stop()
        raise RuntimeError(err + ". Is the mod installed and enabled? Run `python tools/install.py`.")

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
            self.proc.release_settings()
        stopped = self.proc is not None
        self.proc = None
        return stopped

    def call(self, name, args, timeout):
        if not self.running():
            self.bridge = None
            raise RuntimeError("HOOD isn't running. Call start_game first.")
        if self.bridge is None:
            raise RuntimeError("Not connected to the game. Call stop_game, then start_game.")
        try:
            reply = self.bridge.request("tools/call", {"name": name, "parameters": args}, timeout)
        except (OSError, ConnectionError, ValueError) as e:
            self.bridge.close()
            self.bridge = None
            raise RuntimeError(f"lost the connection to the game ({e})")
        if "error" in reply:
            raise RuntimeError(reply["error"].get("message", "tool failed"))
        return reply.get("result", {})


class Game:
    """The HOOD this server started: a host, plus a client with coop."""

    def __init__(self):
        self.host = Instance()
        self.client = Instance()
        self.options = {}

    def status(self):
        out = self.host.status()
        if self.client.proc is not None:
            out["client"] = self.client.status()
        return out

    def start(self, visible=False, menu=False, workshop=False, mods=(), coop=False):
        if self.host.running():
            return {**self.status(), "note": "already running"}
        if coop and menu:
            raise RuntimeError("coop starts in a world: drop menu.")
        self.client.stop()  # a client left over from a host that died
        self.options = {"visible": visible, "menu": menu, "workshop": workshop, "mods": list(mods), "coop": coop}
        exe = launch.find_hood_exe()
        if not exe:
            raise RuntimeError("HOOD.exe not found in any Steam library. Set HOOD_EXE to its path.")
        installed = [install.install_mod(m) for m in mods]
        others = hood_pids()
        flags = [f for f in GAME_FLAGS if workshop is False or f != "--no-workshop"]
        net_port = free_port(socket.SOCK_DGRAM)  # ENet is UDP; any free one, not the game's 27015
        world = ["--host", f"--port={net_port}", "--no-save"] if coop else ["--solo", "--no-save"]
        deadline = time.time() + START_TIMEOUT
        self.host.start(exe, flags + ([] if menu else world), visible, deadline)
        out = self.status()
        if not menu:
            out["world"] = self.call("wait_for_world", {"timeout_s": max(10, deadline - time.time())}).get("ready", False)
        if coop:
            deadline = time.time() + START_TIMEOUT
            try:
                self.client.start(exe, flags + ["--join=127.0.0.1", f"--port={net_port}", "--no-save", f"--account-id={CLIENT_ACCOUNT}"],
                                  visible, deadline, log_file=CLIENT_LOG, env={"HOODBRIDGE_LOG": CLIENT_LOG.as_posix()})
                out["client"] = {**self.client.status(), "world": self.call(
                    "wait_for_world", {"timeout_s": max(10, deadline - time.time())}, instance=2).get("ready", False)}
            except RuntimeError:
                self.stop()
                raise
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
        client = self.client.stop()
        return {"stopped": self.host.stop() or client}

    def call(self, name, args, instance=1):
        if instance not in (1, 2):
            raise RuntimeError("instance is 1 (host) or 2 (co-op client).")
        if instance == 2 and self.client.proc is None:
            raise RuntimeError("No co-op client. Start with start_game {coop: true}.")
        # Tools that wait in game (wait_for_world's timeout_s, default 120; press_action's
        # seconds; a recording, which can run slower than game time) get that long
        # plus a margin before the call counts as lost.
        waits = float(args.get("timeout_s", 120 if name == "wait_for_world" else 0) or 0)
        if name == "screenshot":
            fps = min(max(float(args.get("fps", 15) or 15), 1), 50)
            waits += 25 * min(float(args.get("seconds", 0) or 0) + float(args.get("frames", 0) or 0) / fps, 60)
        else:
            waits += float(args.get("seconds", 0) or 0)
        return (self.client if instance == 2 else self.host).call(name, args, 60.0 + waits)


def free_port(kind):
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_gif(data, workshop=False):
    """A recording comes back as raw RGB frames: encode recording.gif beside them."""
    raw = pathlib.Path(data.pop("raw"))
    delays = data.pop("delays_cs")
    out = raw.parent / "recording.gif"
    try:
        if workshop:
            data["width"], data["height"], data["frames"] = gif.write_workshop(
                raw, out, data["width"], data["height"], delays, WORKSHOP_BYTES)
            data["bytes"] = out.stat().st_size
        else:
            gif.write_raw(raw, out, data["width"], data["height"], delays)
    finally:
        raw.unlink()
    data["path"] = str(out)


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
                              bool(args.get("workshop", False)), args.get("mods") or [], bool(args.get("coop", False)))
        elif name == "restart_game":
            data = game.restart()
        elif name == "stop_game":
            data = game.stop()
        elif name == "game_status":
            data = game.status()
        elif any(t["name"] == name for t in BRIDGE_TOOLS):
            args = dict(args)
            workshop = name == "screenshot" and args.get("format") == "workshop"
            if workshop:
                args.setdefault("max_width", 640)
            data = game.call(name, args, int(args.pop("instance", 1) or 1))
            if name == "screenshot" and "raw" in data:
                make_gif(data, workshop)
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
                                "After editing a mod, restart_game. Multi-step or async work: run_script. stop_game when done. "
                                "coop: true adds a second game that joins; game tools take instance: 2 for it."}
    if method == "ping":
        return {}
    if method == "tools/list":
        tools = GAME_TOOLS + [{"name": t["name"], "description": t["description"], "inputSchema": {
            **t["inputSchema"], "properties": {**t["inputSchema"]["properties"], "instance": INSTANCE_ARG}}} for t in BRIDGE_TOOLS]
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
