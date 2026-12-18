extends Node

## A GABP (gabp/1) server for GABS: listens on 127.0.0.1, one client at a
## time (a new one replaces the old), Content-Length framed JSON. The first request must be session/hello
## with the token GABS gave the game; anything else closes the connection.
## Polled from _process on the main thread, so tool handlers may touch the game.

const APP_NAME := "HoodBridge"
const APP_VERSION := "0.1.0"
const MAX_FRAME := 8 * 1024 * 1024
const HEADER_END := "\r\n\r\n"

var port := 0
var token := ""
## name -> {descriptor: Dictionary, handler: Callable}. Handlers may be coroutines.
var tools := {}
var log_fn: Callable = func(_msg: String) -> void: pass

var _server := TCPServer.new()
var _peer: StreamPeerTCP
var _buf := PackedByteArray()
var _authed := false


func _init() -> void:
	name = "GabpServer"
	process_mode = Node.PROCESS_MODE_ALWAYS


func start(listen_port: int, auth_token: String) -> bool:
	port = listen_port
	token = auth_token
	var err := _server.listen(port, "127.0.0.1")
	if err != OK:
		log_fn.call("could not listen on 127.0.0.1:%d (error %d)" % [port, err])
		return false
	log_fn.call("listening on 127.0.0.1:%d" % port)
	return true


func add_tool(descriptor: Dictionary, handler: Callable) -> void:
	tools[String(descriptor["name"])] = {"descriptor": descriptor, "handler": handler}


func _exit_tree() -> void:
	_drop()
	_server.stop()


func _process(_delta: float) -> void:
	if _server.is_connection_available():
		# One client at a time, the newest wins: GABS reconnects after giving up
		# on a connection we may not have seen close yet (e.g. during a load).
		_drop()
		_peer = _server.take_connection()
		log_fn.call("client connected")
	if _peer == null:
		return
	_peer.poll()
	var status := _peer.get_status()
	if status == StreamPeerTCP.STATUS_ERROR or status == StreamPeerTCP.STATUS_NONE:
		log_fn.call("client disconnected")
		_drop()
		return
	if status != StreamPeerTCP.STATUS_CONNECTED:
		return
	var n := _peer.get_available_bytes()
	if n > 0:
		var got: Array = _peer.get_data(n)
		if int(got[0]) == OK:
			_buf.append_array(got[1])
	_read_frames()


func _drop() -> void:
	if _peer != null:
		_peer.disconnect_from_host()
	_peer = null
	_buf.clear()
	_authed = false


func _read_frames() -> void:
	while _peer != null:
		var head_end := _find(_buf, HEADER_END.to_utf8_buffer())
		if head_end < 0:
			if _buf.size() > 4096:
				_protocol_error("header too long")
			return
		var length := -1
		for line: String in _buf.slice(0, head_end).get_string_from_utf8().split("\r\n"):
			if line.to_lower().begins_with("content-length:"):
				length = line.get_slice(":", 1).strip_edges().to_int()
		if length <= 0 or length > MAX_FRAME:
			_protocol_error("bad Content-Length")
			return
		var start := head_end + 4
		if _buf.size() < start + length:
			return
		var body := _buf.slice(start, start + length).get_string_from_utf8()
		_buf = _buf.slice(start + length)
		var msg: Variant = JSON.parse_string(body)
		if msg is Dictionary:
			_handle(msg)
		else:
			_protocol_error("frame is not a JSON object")


func _protocol_error(why: String) -> void:
	log_fn.call("protocol error: " + why)
	_drop()


static func _find(hay: PackedByteArray, needle: PackedByteArray) -> int:
	var last := hay.size() - needle.size()
	for i in range(0, last + 1):
		var ok := true
		for j in needle.size():
			if hay[i + j] != needle[j]:
				ok = false
				break
		if ok:
			return i
	return -1


func _handle(msg: Dictionary) -> void:
	if String(msg.get("type", "")) != "request":
		return
	var id := str(msg.get("id", ""))
	var method := String(msg.get("method", ""))
	var params: Dictionary = msg.get("params", {}) if msg.get("params") is Dictionary else {}
	if not _authed:
		if method != "session/hello" or str(params.get("token", "")) != token or token == "":
			_reply_error(id, -32001, "unauthorized")
			log_fn.call("refused a client: bad or missing token")
			_drop()
			return
		_authed = true
		_reply(id, _welcome())
		log_fn.call("GABS session started")
		return
	match method:
		"tools/list":
			var list: Array = []
			for t: Dictionary in tools.values():
				list.append(t["descriptor"])
			_reply(id, {"tools": list})
		"tools/call":
			_call_tool(id, params)
		"events/subscribe", "events/unsubscribe":
			_reply(id, {"channels": []})
		_:
			_reply_error(id, -32601, "method not found: " + method)


func _welcome() -> Dictionary:
	return {
		"agentId": "hood",
		"app": {"name": APP_NAME, "version": APP_VERSION},
		"capabilities": {"methods": ["tools/list", "tools/call"], "events": [], "resources": []},
		"schemaVersion": "1.0",
	}


func _call_tool(id: String, params: Dictionary) -> void:
	var tool_name := String(params.get("name", ""))
	# GABS sends "parameters"; the GABP docs say "arguments". Take either.
	var args: Variant = params.get("parameters", params.get("arguments", {}))
	if not args is Dictionary:
		args = {}
	if not tools.has(tool_name):
		_reply_error(id, -32602, "unknown tool: " + tool_name)
		return
	var peer := _peer
	var result: Variant = await (tools[tool_name]["handler"] as Callable).call(args)
	if peer != _peer:
		return  # the client went away while the tool ran
	if result is Dictionary and result.has("error") and result.size() == 1:
		_reply_error(id, -32000, str(result["error"]))
	else:
		_reply(id, result if result is Dictionary else {"value": result})


func _reply(id: String, result: Variant) -> void:
	_send({"v": "gabp/1", "id": id, "type": "response", "result": result})


func _reply_error(id: String, code: int, message: String) -> void:
	_send({"v": "gabp/1", "id": id, "type": "response", "error": {"code": code, "message": message}})


func _send(msg: Dictionary) -> void:
	if _peer == null:
		return
	var body := JSON.stringify(msg).to_utf8_buffer()
	var frame := ("Content-Length: %d\r\n\r\n" % body.size()).to_utf8_buffer()
	frame.append_array(body)
	_peer.put_data(frame)
