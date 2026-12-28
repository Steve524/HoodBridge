"""End-to-end check: run hood_mcp.py as an MCP client would, start HOOD (hidden,
solo, no save), call every tool, stop the game, then a co-op pair.

  python tools/smoke.py [--visible]

Run tools/install.py first. Takes 4 to 5 minutes. Exits non-zero on any failure.
"""
import json, socket, subprocess, sys, time, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
failures = []


class Mcp:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, str(ROOT / "hood_mcp.py")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.n = 0

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("hood_mcp.py exited")
            msg = json.loads(line)
            if msg.get("id") == self.n:
                return msg

    def call(self, name, **args):
        """Returns (data, is_error, content). data is the first text block, parsed if JSON."""
        r = self.rpc("tools/call", {"name": name, "arguments": args})["result"]
        text = r["content"][0]["text"]
        try:
            data = json.loads(text)
        except ValueError:
            data = text
        return data, r.get("isError", False), r["content"]

    def close(self):
        self.p.stdin.close()
        self.p.wait(60)


def check(label, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {label}  {detail}"[:400])
    if not ok:
        failures.append(label)


def hood_running():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq HOOD.exe", "/NH"], capture_output=True, text=True, check=True).stdout
    return "hood.exe" in out.casefold()


def wrong_token_refused(port):
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        body = json.dumps({"v": "gabp/1", "id": "1", "type": "request", "method": "session/hello", "params": {"token": "wrong"}}).encode()
        s.sendall(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        data = b""
        while b"unauthorized" not in data:
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        return b"unauthorized" in data


def main(argv):
    if hood_running():
        print("HOOD is already running. Close it first.")
        return 1
    m = Mcp()
    try:
        r = m.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "smoke", "version": "0"}})
        check("initialize", r["result"]["serverInfo"]["name"] == "hoodbridge", json.dumps(r["result"]["protocolVersion"]))
        r = m.rpc("server/discover")
        check("server/discover -> method not found (legacy fallback)", r.get("error", {}).get("code") == -32601)
        tools = {t["name"]: t for t in m.rpc("tools/list")["result"]["tools"]}
        names = list(tools)
        check("tools/list", len(names) == 19 and "run_script" in names and "start_game" in names and "click" in names, ", ".join(names))
        check("tools/list: coop on start_game, instance on game tools", "coop" in tools["start_game"]["inputSchema"]["properties"]
              and "instance" in tools["player"]["inputSchema"]["properties"] and "instance" not in tools["stop_game"]["inputSchema"]["properties"])
        data, err, _ = m.call("status")
        check("game tool before start -> error", err and "start_game" in data, data)
        t0 = time.time()
        data, err, _ = m.call("start_game", visible="--visible" in argv, mods=[str(ROOT / "mod" / "hood_bridge")])
        check("start_game installs the mod and waits for the world", not err and data.get("connected") is True
              and data.get("world") is True and data.get("installed") == ["hood_bridge"], f"{time.time() - t0:.0f}s {json.dumps(data)}")
        if err:
            return 1
        port = data["port"]
        data, err, _ = m.call("wait_for_world", timeout_s=180)
        check("wait_for_world", data.get("ready") is True, json.dumps(data))
        data, err, _ = m.call("status")
        check("status in_world", data.get("in_world") is True, json.dumps(data))
        data, err, _ = m.call("player")
        check("player", isinstance(data.get("position"), list), json.dumps(data))
        pos = data.get("position", [0, 0, 0])
        data, err, _ = m.call("teleport", x=pos[0] + 3, y=pos[1], z=pos[2])
        check("teleport", not err and abs(data["position"][0] - (pos[0] + 3)) < 0.5, json.dumps(data))
        data, err, _ = m.call("items", filter="water")
        items = data.get("items", []) if not err else []
        check("items filter", len(items) > 0, json.dumps(items[:3]))
        if items:
            data, err, _ = m.call("give_item", id=items[0]["id"], count=1)
            check("give_item", not err and data.get("given") == 1, json.dumps(data))
        data, err, _ = m.call("give_item", id="no_such_item")
        check("give_item unknown -> error", err and "unknown item" in data, data)
        data, err, _ = m.call("toast", text="HoodBridge smoke test", kind=1)
        check("toast", not err and data.get("ok") is True)
        data, err, _ = m.call("eval", expression='autoload("GameState").day + 0')
        check("eval", not err and isinstance(data.get("value"), (int, float)), json.dumps(data))
        data, err, _ = m.call("eval", expression="nope(")
        check("eval parse error -> error", err, data)
        data, err, _ = m.call("scene_tree", path="/root", depth=1)
        check("scene_tree", not err and len(data.get("tree", "").splitlines()) > 3, data.get("tree", data)[:200] if not err else data)
        data, err, _ = m.call("scene_tree", path="/root", find="hoodbridgetools")
        check("scene_tree find", not err and "/HoodBridgeTools" in data.get("tree", ""), json.dumps(data))
        data, err, _ = m.call("run_script", code="var a := [1, 2, 3].map(func(x): return x * 2)\nawait wait(0.2)\necho(\"hi\")\nreturn a if player else null")
        check("run_script: lambda, await, ternary, echo", not err and data.get("value") == [2, 4, 6] and data.get("output") == ["hi"], json.dumps(data))
        data, err, _ = m.call("run_script", code="func helper() -> int:\n\treturn JSON.parse_string(\"[7]\")[0]\n\nfunc run():\n\treturn helper()")
        check("run_script: members and class names", not err and data.get("value") == 7, json.dumps(data))
        data, err, _ = m.call("run_script", code="var s := 0\nfor i in 3:\n    if i > 0:\n        s += i\nreturn s")
        check("run_script: space indentation", not err and data.get("value") == 3, json.dumps(data))
        data, err, _ = m.call("run_script", code="return nope +")
        check("run_script compile error -> error with reason", err and "compile" in data, data)
        data, err, _ = m.call("run_script", code="var n = null\nreturn n.get_path()")
        check("run_script runtime error -> errors from the log", not err and "errors" in data, json.dumps(data))
        data, err, _ = m.call("eval", expression="node(\"/root/nope\").get_path()")
        check("eval error carries the log reason", err and "\n" in data, data)
        data, err, _ = m.call("press_action", action="no_such_action")
        check("press_action unknown lists actions", err and "Actions:" in data, data[:120] if isinstance(data, str) else data)
        phone = 'autoload("UIManager").find_window("phone").is_open'
        before = m.call("eval", expression=phone)[0].get("value")
        m.call("press_action", action="toggle_phone")
        time.sleep(1)
        after = m.call("eval", expression=phone)[0].get("value")
        check("press_action toggle_phone flips the phone", isinstance(before, bool) and after == (not before), f"{before} -> {after}")
        data, err, _ = m.call("player", instance=2)
        check("instance 2 without coop -> error", err and "coop" in data, data)
        page = 'autoload("UIManager").find_window("phone")._page'
        if not m.call("eval", expression='autoload("UIManager").find_window("phone").is_open')[0].get("value"):
            m.call("press_action", action="toggle_phone")
            time.sleep(1)
        # A new game opens the phone on a story call: hang up, go to the home page.
        m.call("run_script", code='var ph = autoload("UIManager").find_window("phone")\nph._hang_up_all()\nawait wait(0.5)\nph._show_home()')
        data, err, _ = m.call("click", text="menu")
        time.sleep(0.3)
        check("click text=menu opens the phone menu", not err and data.get("hit") == data.get("target")
              and m.call("eval", expression=page)[0].get("value") == "menu", json.dumps(data)[-120:])
        data, err, _ = m.call("click", text="bank", hover=True)
        label = m.call("eval", expression='autoload("UIManager").find_window("phone").app_label()')[0].get("value")
        check("click hover shows the app name", not err and label == "BANK", label)
        data, err, _ = m.call("click", path=data.get("target", ""))
        time.sleep(0.3)
        check("click path opens the bank app", not err and m.call("eval", expression=page)[0].get("value") == "bank", json.dumps(data)[-120:])
        data, err, _ = m.call("click", text="no such button text")
        check("click unknown text -> error", err and "no visible Control" in data, data)
        m.call("eval", expression='autoload("UIManager").close_all()')
        data, err, _ = m.call("screenshot", seconds=1, trace="player")
        gif_path = pathlib.Path(data.get("path", "")) if not err else pathlib.Path()
        check("record 1 s GIF with a physics trace", not err and data.get("frames") == 15 and gif_path.suffix == ".gif"
              and gif_path.read_bytes()[:6] == b"GIF89a" and abs(data.get("trace_ticks", 0) - 60) <= 6, json.dumps(data))
        data, err, _ = m.call("screenshot", seconds=2, format="workshop")
        gif_path = pathlib.Path(data.get("path", "")) if not err else pathlib.Path()
        check("record a Workshop GIF under 1 MB", not err and gif_path.read_bytes()[:6] == b"GIF89a"
              and gif_path.stat().st_size == data.get("bytes") <= 1_000_000 and data.get("width", 0) >= 400, json.dumps(data))
        data, err, _ = m.call("screenshot", frames=3, format="frames", fps=50, max_width=320)
        pngs = sorted(pathlib.Path(data.get("path", ".")).glob("frame_*.png")) if not err else []
        check("record PNG frames", len(pngs) == 3 and data.get("width") == 320, json.dumps(data))
        data, err, _ = m.call("screenshot", seconds=0.5, fps=50, trace="player")
        ticks = data.get("trace_ticks", 0)
        restored = m.call("run_script", code="return [Engine.time_scale, Engine.physics_ticks_per_second]")[0].get("value")
        check("record at 50 fps: physics keeps a fixed step, engine restored after", not err and data.get("frames") == 25
              and abs(ticks - 30) <= 4 and restored == [1.0, 60], f"{json.dumps(data)} restored={restored}")
        data, err, _ = m.call("logs", lines=500, source="game", filter="res://mods/hood_bridge/")
        ours = [l for l in data.get("godot_log", "").splitlines() if any(f in l for f in ("_click", "_find_text", "_record", "_grab", "_trace_row"))]
        check("click and record log no errors", not err and not ours, "\n".join(ours[:5]))
        data, err, _ = m.call("mods")
        ids = [x["id"] for x in data.get("mods", [])] if not err else []
        check("mods lists hood_bridge", "hood_bridge" in ids, json.dumps(ids))
        data, err, _ = m.call("logs", lines=5, filter="hood_bridge")
        check("logs filter", not err and data.get("mods_log", "") != "" and all("hood_bridge" in l.lower()
              for l in (data["godot_log"] + "\n" + data["mods_log"]).splitlines() if l), json.dumps(data)[:300])
        time.sleep(0.5)
        data, err, content = m.call("screenshot")
        images = [c for c in content if c.get("type") == "image"]
        check("screenshot returns path and a small JPEG", not err and pathlib.Path(data.get("path", "")).exists()
              and len(images) == 1 and images[0]["mimeType"] == "image/jpeg" and len(images[0]["data"]) < 200_000,
              f"{len(images[0]['data']) if images else 0} b64 chars")
        data, err, content = m.call("screenshot", image=False)
        check("screenshot image=false -> path only", not err and len(content) == 1 and pathlib.Path(data.get("path", "")).exists())
        data, err, _ = m.call("game_status")
        check("game_status", data.get("running") is True and data.get("connected") is True, json.dumps(data))
        check("wrong token refused", wrong_token_refused(port))
        data, err, _ = m.call("status")
        check("wrong token keeps the authenticated session", not err and data.get("in_world") is True, json.dumps(data))
        t0 = time.time()
        data, err, _ = m.call("restart_game")
        check("restart_game", not err and data.get("world") is True and data.get("port") != port, f"{time.time() - t0:.0f}s {json.dumps(data)}")
        data, err, _ = m.call("stop_game")
        check("stop_game", not err and data.get("stopped") is True, json.dumps(data))
        time.sleep(2)
        check("HOOD closed", not hood_running())
        data, err, _ = m.call("game_status")
        check("game_status after stop", data.get("running") is False, json.dumps(data))
        t0 = time.time()
        data, err, _ = m.call("start_game", coop=True)
        check("start_game coop: host and client in the world", not err and data.get("world") is True
              and data.get("client", {}).get("world") is True, f"{time.time() - t0:.0f}s {json.dumps(data)}")
        if not err:
            check("client is not the server", m.call("eval", expression="multiplayer.is_server()", instance=2)[0].get("value") is False)
            data, err, _ = m.call("eval", expression='autoload("Net").peers.size()')
            check("host sees two players", data.get("value") == 2, json.dumps(data))
            data, err, _ = m.call("player", instance=2)
            check("player instance=2", not err and isinstance(data.get("position"), list), json.dumps(data)[:200])
            data, err, _ = m.call("logs", lines=200, source="game", filter="[load] join", instance=2)
            check("client logs are its own", not err and "join" in data.get("godot_log", ""), json.dumps(data)[:200])
            data, err, _ = m.call("stop_game")
            time.sleep(2)
            check("stop_game closes both", not err and not hood_running(), json.dumps(data))
    finally:
        m.close()
        if hood_running():
            subprocess.run(["taskkill", "/IM", "HOOD.exe", "/F"], capture_output=True)
    print(f"\n{len(failures)} failure(s)" if failures else "\nall passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
