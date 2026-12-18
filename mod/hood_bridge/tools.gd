extends Node

## HoodBridge's tools. Each one is {descriptor, handler}; handlers take the
## call's arguments and return a Dictionary ({"error": "..."} alone = a GABP
## error). Some await (frames, timers), which the server supports.

const READ_ONLY: Array[String] = ["read-only", "observation"]
const SHOTS_DIR := "user://hood_bridge/shots"

var hood  # the game's modding API (HoodApi)


func _init(api) -> void:
	name = "HoodBridgeTools"
	process_mode = Node.PROCESS_MODE_ALWAYS
	hood = api


func register(server: Node) -> void:
	server.add_tool(_desc("status", "Game version, whether a world is loaded, FPS, day, clock and money.", {}, READ_ONLY), _status)
	server.add_tool(_desc("wait_for_world", "Wait until a play session's world and local player are up.",
		{"timeout_s": _num("Seconds to wait (default 120).")}, READ_ONLY), _wait_for_world)
	server.add_tool(_desc("screenshot", "Save a PNG of the game view. Returns its absolute path.", {}, READ_ONLY), _screenshot)
	server.add_tool(_desc("player", "Local player: position, facing, health, hunger, money, inventory slots.", {}, READ_ONLY), _player)
	server.add_tool(_desc("teleport", "Move the local player to x, y, z (host only).",
		{"x": _num("X"), "y": _num("Y"), "z": _num("Z")}, [], ["x", "y", "z"]), _teleport)
	server.add_tool(_desc("items", "List item ids and names. Optional substring filter.",
		{"filter": _str("Substring of the id or name.")}, READ_ONLY), _items)
	server.add_tool(_desc("give_item", "Give the local player an item (host only).",
		{"id": _str("Item id, see items."), "count": _num("How many (default 1).")}, [], ["id"]), _give_item)
	server.add_tool(_desc("toast", "Show a toast message in game.",
		{"text": _str("Message."), "kind": _num("0 info, 1 good, 2 warn, 3 error.")}, [], ["text"]), _toast)
	server.add_tool(_desc("scene_tree", "List nodes under a path: path, class, script.",
		{"path": _str("Node path (default /root)."), "depth": _num("Levels down (default 2)."),
		"max_nodes": _num("Cap on nodes listed (default 200).")}, READ_ONLY), _scene_tree)
	server.add_tool(_desc("eval", "Evaluate one GDScript expression. Names: hood, tree, root, player. Methods on self: autoload(name), node(path).",
		{"expression": _str("e.g. player.global_position or autoload(\"GameState\").money")}, [], ["expression"]), _eval)
	server.add_tool(_desc("press_action", "Hold an input action for some seconds. Unknown action lists the valid ones.",
		{"action": _str("Input action name."), "seconds": _num("Hold time (default 0.2).")}, [], ["action"]), _press_action)
	server.add_tool(_desc("logs", "Tail the game log and the mods log.",
		{"lines": _num("Lines of godot.log (default 60).")}, READ_ONLY), _logs)
	server.add_tool(_desc("mods", "Every mod the loader found: id, version, enabled, loaded, error.", {}, READ_ONLY), _mods)


# ------------------------------------------------------------------ handlers

func _status(_args: Dictionary) -> Dictionary:
	var out := {
		"game_version": str(ProjectSettings.get_setting("application/config/version", "")),
		"godot": Engine.get_version_info()["string"],
		"fps": Engine.get_frames_per_second(),
		"paused": get_tree().paused,
		"in_world": hood.player() != null,
		"scene": str(get_tree().current_scene.name) if get_tree().current_scene else "",
	}
	var gs: Node = hood.autoload("GameState")
	if gs != null:
		out["day"] = gs.get("day")
		out["clock"] = gs.call("clock_string")
		out["money"] = gs.get("money")
		out["bank"] = gs.get("bank")
	return out


func _wait_for_world(args: Dictionary) -> Dictionary:
	var deadline := Time.get_ticks_msec() + int(float(args.get("timeout_s", 120)) * 1000.0)
	while Time.get_ticks_msec() < deadline:
		var p: Node = hood.player()
		if p != null and p.is_inside_tree():
			return {"ready": true}
		await get_tree().process_frame
	return {"error": "no world after %s s" % args.get("timeout_s", 120)}


func _screenshot(_args: Dictionary) -> Dictionary:
	await RenderingServer.frame_post_draw
	var img := get_viewport().get_texture().get_image()
	DirAccess.make_dir_recursive_absolute(SHOTS_DIR)
	var path := SHOTS_DIR.path_join("shot_%d.png" % int(Time.get_unix_time_from_system() * 1000.0))
	var err := img.save_png(path)
	if err != OK:
		return {"error": "save failed (%d)" % err}
	return {"path": ProjectSettings.globalize_path(path), "width": img.get_width(), "height": img.get_height()}


func _player(_args: Dictionary) -> Dictionary:
	var p: Node = hood.player()
	if p == null:
		return {"error": "no local player (not in a world)"}
	var out := {
		"position": safe(p.global_position),
		"facing_y_deg": rad_to_deg(p.global_rotation.y),
		"health": p.get("health"),
		"max_health": p.get("max_health"),
		"hunger": p.get("hunger"),
		"dead": p.call("is_dead") if p.has_method("is_dead") else false,
	}
	var inv: Node = p.get("inventory")
	if inv != null:
		out["selected_slot"] = inv.get("selected_index")
		var slots: Array = []
		for i in (inv.get("slots") as Array).size():
			var s: Dictionary = inv.get("slots")[i]
			if not s.is_empty():
				slots.append({"slot": i, "id": str(s.get("id", "")), "count": int(s.get("count", 0))})
		out["inventory"] = slots
	var gs: Node = hood.autoload("GameState")
	if gs != null:
		out["money"] = gs.get("money")
	return out


func _teleport(args: Dictionary) -> Dictionary:
	var p: Node = hood.player()
	if p == null:
		return {"error": "no local player"}
	if not multiplayer.is_server():
		return {"error": "host only"}
	var to := Vector3(float(args.get("x", 0)), float(args.get("y", 0)), float(args.get("z", 0)))
	p.call("apply_owned_teleport", to)
	return {"position": safe(p.global_position)}


func _items(args: Dictionary) -> Dictionary:
	var f := str(args.get("filter", "")).to_lower()
	var out: Array = []
	for id: String in hood.items.all_ids():
		var item: Object = hood.items.get_item(StringName(id))
		var label := str(item.get("display_name")) if item != null else ""
		if f == "" or f in id.to_lower() or f in label.to_lower():
			out.append({"id": id, "name": label})
	return {"count": out.size(), "items": out}


func _give_item(args: Dictionary) -> Dictionary:
	var id := StringName(str(args.get("id", "")))
	var count := int(args.get("count", 1))
	if hood.items.get_item(id) == null:
		return {"error": "unknown item: %s" % id}
	if hood.player() == null:
		return {"error": "no local player"}
	if not multiplayer.is_server():
		return {"error": "host only"}
	var left: int = hood.items.give(id, count)
	return {"given": count - left, "not_given": left}


func _toast(args: Dictionary) -> Dictionary:
	hood.ui.toast(str(args.get("text", "")), int(args.get("kind", 0)))
	return {"ok": true}


func _scene_tree(args: Dictionary) -> Dictionary:
	var root := get_node_or_null(NodePath(str(args.get("path", "/root"))))
	if root == null:
		return {"error": "no node at %s" % args.get("path", "/root")}
	var cap := int(args.get("max_nodes", 200))
	var out: Array = []
	_walk(root, 0, int(args.get("depth", 2)), cap, out)
	return {"nodes": out, "truncated": out.size() >= cap}


func _walk(n: Node, level: int, depth: int, cap: int, out: Array) -> void:
	if out.size() >= cap:
		return
	var script: Script = n.get_script()
	out.append({"path": str(n.get_path()), "class": n.get_class(),
		"script": script.resource_path if script != null else "", "children": n.get_child_count()})
	if level < depth:
		for c in n.get_children():
			_walk(c, level + 1, depth, cap, out)


func _eval(args: Dictionary) -> Dictionary:
	var e := Expression.new()
	var names := PackedStringArray(["hood", "tree", "root", "player"])
	if e.parse(str(args.get("expression", "")), names) != OK:
		return {"error": "parse: " + e.get_error_text()}
	var value: Variant = e.execute([hood, get_tree(), get_tree().root, hood.player()], self)
	if e.has_execute_failed():
		return {"error": "execute: " + e.get_error_text()}
	return {"value": safe(value)}


## For eval: a game autoload by name.
func autoload(autoload_name: String) -> Node:
	return hood.autoload(autoload_name)


## For eval: any node by absolute path.
func node(path: String) -> Node:
	return get_node_or_null(NodePath(path))


func _press_action(args: Dictionary) -> Dictionary:
	var action := StringName(str(args.get("action", "")))
	if not InputMap.has_action(action):
		var names: Array = []
		for a in InputMap.get_actions():
			if not str(a).begins_with("ui_"):
				names.append(str(a))
		return {"error": "unknown action %s. Actions: %s" % [action, ", ".join(names)]}
	# Real input events: the game reads some actions in _unhandled_input, which
	# Input.action_press alone never reaches. These also set the polled state.
	_send_action(action, true)
	await get_tree().create_timer(float(args.get("seconds", 0.2)), true, false, true).timeout
	_send_action(action, false)
	return {"ok": true}


static func _send_action(action: StringName, pressed: bool) -> void:
	var ev := InputEventAction.new()
	ev.action = action
	ev.pressed = pressed
	ev.strength = 1.0 if pressed else 0.0
	Input.parse_input_event(ev)


func _logs(args: Dictionary) -> Dictionary:
	var lines := FileAccess.get_file_as_string("user://logs/godot.log").split("\n")
	var n := int(args.get("lines", 60))
	return {
		"godot_log": "\n".join(lines.slice(maxi(0, lines.size() - n))),
		"mods_log": FileAccess.get_file_as_string("user://mods_log.txt"),
	}


func _mods(_args: Dictionary) -> Dictionary:
	var loader: Node = hood.get_parent()
	if loader == null or not loader.has_method("list"):
		return {"error": "mod loader not reachable"}
	var out: Array = []
	for row: Dictionary in loader.call("list"):
		out.append({"id": row.get("id", ""), "version": row.get("version", ""), "enabled": row.get("enabled", false),
			"loaded": row.get("loaded", false), "error": row.get("error", "")})
	return {"mods": out}


# ------------------------------------------------------------------ helpers

static func _desc(tool_name: String, description: String, props: Dictionary, tags: Array = [], required: Array = []) -> Dictionary:
	var schema := {"type": "object", "properties": props}
	if not required.is_empty():
		schema["required"] = required
	return {"name": tool_name, "description": description, "inputSchema": schema, "tags": tags}


static func _num(description: String) -> Dictionary:
	return {"type": "number", "description": description}


static func _str(description: String) -> Dictionary:
	return {"type": "string", "description": description}


## Any Variant as JSON-safe data.
static func safe(v: Variant, level: int = 0) -> Variant:
	if level > 6:
		return str(v)
	match typeof(v):
		TYPE_NIL, TYPE_BOOL, TYPE_INT, TYPE_FLOAT, TYPE_STRING:
			return v
		TYPE_STRING_NAME, TYPE_NODE_PATH:
			return str(v)
		TYPE_VECTOR2, TYPE_VECTOR2I:
			return [v.x, v.y]
		TYPE_VECTOR3, TYPE_VECTOR3I:
			return [v.x, v.y, v.z]
		TYPE_DICTIONARY:
			var d := {}
			for k in v:
				d[str(k)] = safe(v[k], level + 1)
			return d
		TYPE_ARRAY, TYPE_PACKED_STRING_ARRAY, TYPE_PACKED_INT32_ARRAY, TYPE_PACKED_INT64_ARRAY, \
				TYPE_PACKED_FLOAT32_ARRAY, TYPE_PACKED_FLOAT64_ARRAY, TYPE_PACKED_VECTOR3_ARRAY:
			var a: Array = []
			for x in v:
				a.append(safe(x, level + 1))
			return a
		TYPE_OBJECT:
			if v == null or not is_instance_valid(v):
				return null
			if v is Node:
				return "%s (%s)" % [v.get_path() if v.is_inside_tree() else v.name, v.get_class()]
			return str(v)
	return str(v)
