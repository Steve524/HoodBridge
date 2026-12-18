"""End-to-end check of the bridge without GABS: start HOOD (hidden, solo, no save)
with a port and token, speak GABP to it, call every tool, close the game.

  python tools/smoke.py [--visible]

Run tools/install.py first. Exits non-zero on any failure.
"""
import json, os, secrets, socket, subprocess, sys, time, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
failures = []


class Gabp:
    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.sock.settimeout(180)
        self.buf = b""
        self.n = 0

    def request(self, method, params=None):
        self.n += 1
        msg = {"v": "gabp/1", "id": str(self.n), "type": "request", "method": method, "params": params or {}}
        body = json.dumps(msg).encode()
        self.sock.sendall(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        while True:
            reply = self._read()
            if reply is None:
                return None
            if reply.get("type") == "response" and reply.get("id") == str(self.n):
                return reply

    def _read(self):
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                return None
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        length = int(head.decode().split(":", 1)[1])
        while len(self.buf) < length:
            chunk = self.sock.recv(65536)
            if not chunk:
                return None
            self.buf += chunk
        body, self.buf = self.buf[:length], self.buf[length:]
        return json.loads(body)

    def call(self, name, **args):
        return self.request("tools/call", {"name": name, "parameters": args})


def check(label, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {label}  {detail}"[:400])
    if not ok:
        failures.append(label)


def connect(port, seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        try:
            return Gabp(port)
        except OSError:
            time.sleep(0.5)
    return None


def hood_running():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq HOOD.exe", "/NH"], capture_output=True, text=True, check=True).stdout
    return "hood.exe" in out.casefold()


def main(argv):
    if hood_running():
        print("HOOD is already running. Close it first (this test closes HOOD.exe when done).")
        return 1
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    token = secrets.token_hex(16)
    env = dict(os.environ, GABP_SERVER_PORT=str(port), GABP_TOKEN=token, GABS_GAME_ID="hood")
    cmd = [sys.executable, str(ROOT / "tools" / "launch.py"), *argv, "--no-workshop", "--no-intro", "--solo", "--no-save"]
    launcher = subprocess.Popen(cmd, env=env)
    try:
        bad = connect(port)
        check("bridge listens", bad is not None, f"port {port}")
        if bad is None:
            return 1
        r = bad.request("session/hello", {"token": "wrong"})
        check("wrong token refused", r is not None and "error" in r, json.dumps(r))
        g = connect(port, 10)
        r = g.request("session/hello", {"token": token, "clientInfo": {"name": "smoke"}})
        check("hello", r and r.get("result", {}).get("app", {}).get("name") == "HoodBridge", json.dumps(r))
        r = g.request("tools/list")
        names = [t["name"] for t in r["result"]["tools"]]
        check("tools/list", len(names) >= 10, ", ".join(names))
        r = g.call("wait_for_world", timeout_s=180)
        check("wait_for_world", r.get("result", {}).get("ready") is True, json.dumps(r))
        r = g.call("status")
        check("status in_world", r.get("result", {}).get("in_world") is True, json.dumps(r))
        r = g.call("player")
        res = r.get("result", {})
        check("player", isinstance(res.get("position"), list), json.dumps(r))
        pos = res.get("position", [0, 0, 0])
        r = g.call("teleport", x=pos[0] + 3, y=pos[1], z=pos[2])
        moved = r.get("result", {}).get("position", [0])[0]
        check("teleport", abs(moved - (pos[0] + 3)) < 0.5, json.dumps(r))
        r = g.call("items", filter="water")
        items = r.get("result", {}).get("items", [])
        check("items filter", len(items) > 0, json.dumps(items[:3]))
        if items:
            r = g.call("give_item", id=items[0]["id"], count=1)
            check("give_item", r.get("result", {}).get("given") == 1, json.dumps(r))
        r = g.call("give_item", id="no_such_item")
        check("give_item unknown -> error", "error" in r, json.dumps(r))
        r = g.call("toast", text="HoodBridge smoke test", kind=1)
        check("toast", r.get("result", {}).get("ok") is True)
        r = g.call("eval", expression="autoload(\"GameState\").day + 0")
        check("eval", isinstance(r.get("result", {}).get("value"), (int, float)), json.dumps(r))
        r = g.call("eval", expression="nope(")
        check("eval parse error -> error", "error" in r, json.dumps(r))
        r = g.call("scene_tree", path="/root", depth=1)
        check("scene_tree", len(r.get("result", {}).get("nodes", [])) > 3)
        r = g.call("press_action", action="no_such_action")
        check("press_action unknown lists actions", "Actions:" in r.get("error", {}).get("message", ""), json.dumps(r)[:200])
        phone = 'autoload("UIManager").find_window("phone").is_open'
        before = g.call("eval", expression=phone).get("result", {}).get("value")
        g.call("press_action", action="toggle_phone")
        time.sleep(1)
        after = g.call("eval", expression=phone).get("result", {}).get("value")
        check("press_action toggle_phone flips the phone", isinstance(before, bool) and after == (not before), f"{before} -> {after}")
        r = g.call("mods")
        ids = [m["id"] for m in r.get("result", {}).get("mods", [])]
        check("mods lists hood_bridge", "hood_bridge" in ids, json.dumps(ids))
        r = g.call("logs", lines=5)
        check("logs", "HoodBridge" in json.dumps(r) or "hood_bridge" in json.dumps(r))
        time.sleep(0.5)
        r = g.call("screenshot")
        path = r.get("result", {}).get("path", "")
        check("screenshot", path and pathlib.Path(path).exists(), path)
        r = g.request("no/such_method")
        check("unknown method -> error", "error" in r)
    finally:
        subprocess.run(["taskkill", "/IM", "HOOD.exe", "/F"], capture_output=True)
        launcher.wait(30)
    print(f"\n{len(failures)} failure(s)" if failures else "\nall passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
