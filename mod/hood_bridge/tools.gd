extends Node

## HoodBridge's tools. Each one is {descriptor, handler}; handlers take the
## call's arguments and return a Dictionary ({"error": "..."} alone = a GABP
## error). Some await (frames, timers), which the server supports.

const TOOLS_JSON := "res://mods/hood_bridge/tools.json"
const SHOTS_DIR := "user://hood_bridge/shots"
const MAX_FRAMES := 600
## run_script wraps the agent's code in this. Helpers and names in scope.
const SCRIPT_HEAD := """extends RefCounted
var hood
var tree: SceneTree
var root: Window
var player
var output: Array = []
func autoload(n: String) -> Node:
	return hood.autoload(n)
func node(p: String) -> Node:
	return root.get_node_or_null(NodePath(p))
func wait(s: float) -> void:
	await tree.create_timer(s, true, false, true).timeout
func frames(n: int = 1) -> void:
	for i in n:
		await tree.process_frame
func echo(v: Variant) -> void:
	output.append(v)
"""

var hood  # the game's modding API (HoodApi)
## This game's log. A second instance (co-op client) is started with its own.
var godot_log := "user://logs/godot.log"


func _init(api) -> void:
	name = "HoodBridgeTools"
	process_mode = Node.PROCESS_MODE_ALWAYS
	hood = api
	if OS.get_environment("HOODBRIDGE_LOG") != "":
		godot_log = OS.get_environment("HOODBRIDGE_LOG")


## Tool descriptors live in tools.json, shared with the standalone MCP server
## (hood_mcp.py); each name maps to the handler `_<name>` below.
func register(server: Node) -> void:
	var list: Variant = JSON.parse_string(FileAccess.get_file_as_string(TOOLS_JSON))
	if not list is Array:
		push_error("HoodBridge: %s is missing or not a list" % TOOLS_JSON)
		return
	for descriptor: Dictionary in list:
		var handler := "_" + String(descriptor["name"])
		if has_method(handler):
			server.add_tool(descriptor, Callable(self, handler))
		else:
			push_error("HoodBridge: no handler %s for %s" % [handler, descriptor["name"]])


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


func _screenshot(args: Dictionary) -> Dictionary:
	var vp: Viewport = get_viewport()
	if str(args.get("node", "")) != "":
		vp = get_node_or_null(NodePath(str(args["node"]))) as Viewport
		if vp == null:
			return {"error": "no Viewport at %s" % args["node"]}
	if float(args.get("seconds", 0)) > 0 or int(args.get("frames", 0)) > 0:
		return await _record(vp, args)
	await RenderingServer.frame_post_draw
	var img := vp.get_texture().get_image()
	DirAccess.make_dir_recursive_absolute(SHOTS_DIR)
	var base := SHOTS_DIR.path_join("shot_%d" % int(Time.get_unix_time_from_system() * 1000.0))
	var err := img.save_png(base + ".png")
	if err != OK:
		return {"error": "save failed (%d)" % err}
	var out := {"path": ProjectSettings.globalize_path(base + ".png"), "width": img.get_width(), "height": img.get_height()}
	if args.get("image", true):
		# A small JPEG for the agent to look at: a full PNG costs ~300 KB of tokens.
		var w := mini(int(args.get("max_width", 800)), img.get_width())
		img.resize(w, maxi(1, roundi(float(img.get_height()) * w / img.get_width())), Image.INTERPOLATE_BILINEAR)
		if img.save_jpg(base + ".jpg", 0.8) == OK:
			out["preview"] = ProjectSettings.globalize_path(base + ".jpg")
	return out


## Records frames of [param vp] at a steady rate of game time. When the window
## renders slower than fps, game time slows (time_scale and physics ticks
## together, so each physics step stays the normal length) and is put back
## after. Frames are kept in memory, then written as PNGs, or as raw RGB that
## hood_mcp.py turns into a GIF.
func _record(vp: Viewport, args: Dictionary) -> Dictionary:
	var fps := clampf(float(args.get("fps", 15)), 1.0, 50.0)
	var step := 1.0 / fps
	var want := int(args.get("frames", 0))
	if want <= 0:
		want = ceili(minf(float(args.get("seconds", 0)), 30.0) * fps)
	want = clampi(want, 1, MAX_FRAMES)
	var width := int(args.get("max_width", 480))
	var gif := str(args.get("format", "gif")) != "frames"
	var traced: Node = null
	if str(args.get("trace", "")) != "":
		traced = hood.player() if str(args["trace"]) == "player" else get_node_or_null(NodePath(str(args["trace"])))
		if traced == null:
			return {"error": "nothing to trace at %s" % args["trace"]}
	var dir := SHOTS_DIR.path_join("rec_%d" % int(Time.get_unix_time_from_system() * 1000.0))
	DirAccess.make_dir_recursive_absolute(dir)

	# How fast does the window render while we grab frames?
	var shots: Array[Image] = []
	await RenderingServer.frame_post_draw
	var t0 := Time.get_ticks_usec()
	for i in 5:
		await RenderingServer.frame_post_draw
		if not is_instance_valid(vp):
			return {"error": "the viewport went away"}
		shots.append(_grab(vp, width))
	var render_fps := 5.0e6 / maxf(1.0, float(Time.get_ticks_usec() - t0))
	shots.clear()
	var base_scale := Engine.time_scale
	var base_ticks := Engine.physics_ticks_per_second
	var ticks := base_ticks
	if render_fps < fps:
		ticks = clampi(floori(base_ticks * render_fps / fps), ceili(base_ticks / 10.0), base_ticks)
	var slow := float(ticks) / base_ticks
	Engine.physics_ticks_per_second = ticks
	Engine.time_scale = base_scale * slow

	# An Array, not a PackedStringArray: a lambda would append to its own copy.
	var rows: Array[String] = ["t,x,y,z,vx,vy,vz,on_floor,on_wall"]
	var tick := [0]
	var on_tick := func() -> void:
		if is_instance_valid(traced):
			rows.append(_trace_row(traced, float(tick[0]) / base_ticks))
		tick[0] += 1
	if traced != null:
		get_tree().physics_frame.connect(on_tick)
	var stamps: Array[float] = []
	var game_t := 0.0
	var give_up := Time.get_ticks_msec() + int(want * step / slow * 2000.0) + 30000
	while shots.size() < want and Time.get_ticks_msec() < give_up:
		await RenderingServer.frame_post_draw
		if not is_instance_valid(vp):
			break
		# On a fixed grid of game time: frame k is due at k * step.
		if game_t >= shots.size() * step - 0.001:
			stamps.append(game_t)
			shots.append(_grab(vp, width))
		game_t += get_process_delta_time()
	if traced != null:
		get_tree().physics_frame.disconnect(on_tick)
	Engine.physics_ticks_per_second = base_ticks
	Engine.time_scale = base_scale
	if shots.is_empty():
		return {"error": "no frames recorded"}

	var out := {"frames": shots.size(), "width": shots[0].get_width(), "height": shots[0].get_height(),
		"seconds": snappedf(stamps[-1] + step, 0.01), "slowed_to": snappedf(slow, 0.01)}
	# When each frame shows, in centiseconds of game time (GIF's unit).
	var delays: Array = []
	for i in stamps.size():
		var next := stamps[i + 1] if i + 1 < stamps.size() else stamps[i] + step
		delays.append(roundi(next * 100.0) - roundi(stamps[i] * 100.0))
	if gif:
		var raw := FileAccess.open(dir.path_join("frames.rgb"), FileAccess.WRITE)
		for img in shots:
			raw.store_buffer(img.get_data())
		raw.close()
		out["raw"] = ProjectSettings.globalize_path(dir.path_join("frames.rgb"))
		out["delays_cs"] = delays
	else:
		for i in shots.size():
			shots[i].save_png(dir.path_join("frame_%03d.png" % i))
	out["path"] = ProjectSettings.globalize_path(dir)
	if traced != null:
		var f := FileAccess.open(dir.path_join("trace.csv"), FileAccess.WRITE)
		f.store_string("\n".join(PackedStringArray(rows)) + "\n")
		f.close()
		out["trace"] = ProjectSettings.globalize_path(dir.path_join("trace.csv"))
		out["trace_ticks"] = rows.size() - 1
	return out


## One frame of [param vp], at most [param width] wide, as RGB8.
static func _grab(vp: Viewport, width: int) -> Image:
	var img := vp.get_texture().get_image()
	if img.get_width() > width:
		img.resize(width, maxi(1, roundi(float(img.get_height()) * width / img.get_width())), Image.INTERPOLATE_BILINEAR)
	img.convert(Image.FORMAT_RGB8)
	return img


static func _trace_row(n: Node, t: float) -> String:
	var pos: Vector3 = n.get("global_position") if n.get("global_position") is Vector3 else Vector3.ZERO
	var vel: Variant = n.get("velocity") if n.get("velocity") != null else n.get("linear_velocity")
	var v: Vector3 = vel if vel is Vector3 else Vector3.ZERO
	var on_floor := int(n.call("is_on_floor")) if n.has_method("is_on_floor") else -1
	var on_wall := int(n.call("is_on_wall")) if n.has_method("is_on_wall") else -1
	return "%.4f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%d,%d" % [t, pos.x, pos.y, pos.z, v.x, v.y, v.z, on_floor, on_wall]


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
	# Report where the player ends up, not where we asked: they may fall, or
	# the void guard may send them back to spawn.
	for i in 3:
		await get_tree().physics_frame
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
	var find := str(args.get("find", "")).to_lower()
	var cap := int(args.get("max_nodes", 150))
	var out := PackedStringArray()
	var truncated := _walk(root, 0, int(args.get("depth", 12 if find != "" else 2)), cap, find, out)
	return {"root": str(root.get_path()), "tree": "\n".join(out), "truncated": truncated}


## One line per node, indented by level (or, with find, full paths of matches).
## Returns true when the cap cut the walk short.
func _walk(n: Node, level: int, depth: int, cap: int, find: String, out: PackedStringArray) -> bool:
	if out.size() >= cap:
		return true
	var script: Script = n.get_script()
	var script_path := script.resource_path if script != null else ""
	var line := "%s %s" % [n.name, n.get_class()]
	if script_path != "":
		line += " " + script_path.trim_prefix("res://")
	if find == "":
		var hidden := n.get_child_count() if level >= depth else 0
		out.append("  ".repeat(level) + line + (" [+%d]" % hidden if hidden > 0 else ""))
	elif find in String(n.name).to_lower() or find in n.get_class().to_lower() or find in script_path.to_lower():
		out.append(str(n.get_path()) + " " + n.get_class() + (" " + script_path.trim_prefix("res://") if script_path != "" else ""))
	if level < depth:
		for c in n.get_children():
			if _walk(c, level + 1, depth, cap, find, out):
				return true
	return false


func _eval(args: Dictionary) -> Dictionary:
	var e := Expression.new()
	var names := PackedStringArray(["hood", "tree", "root", "player"])
	if e.parse(str(args.get("expression", "")), names) != OK:
		return {"error": "parse: " + e.get_error_text()}
	var mark := _log_size()
	var value: Variant = e.execute([hood, get_tree(), get_tree().root, hood.player()], self)
	if e.has_execute_failed():
		return {"error": _with_log_errors("execute: " + e.get_error_text(), mark)}
	return {"value": safe(value)}


func _run_script(args: Dictionary) -> Dictionary:
	var code := _tabs(str(args.get("code", "")).replace("\r\n", "\n"))
	var src := SCRIPT_HEAD
	if code.begins_with("func ") or code.contains("\nfunc "):
		src += code  # whole members; must define func run()
	else:
		src += "func run():\n\t" + code.replace("\n", "\n\t") + "\n\treturn null\n"
	var mark := _log_size()
	var script := GDScript.new()
	script.source_code = src
	if script.reload() != OK:
		return {"error": _with_log_errors("script did not compile", mark)}
	var obj: Object = script.new()
	if not obj.has_method("run"):
		return {"error": "no func run()"}
	obj.set("hood", hood)
	obj.set("tree", get_tree())
	obj.set("root", get_tree().root)
	obj.set("player", hood.player())
	var value: Variant = await obj.call("run")
	var out := {"value": safe(value)}
	if not (obj.get("output") as Array).is_empty():
		out["output"] = safe(obj.get("output"))
	var errors := _log_errors(mark)
	if errors != "":
		out["errors"] = errors
	return out


## Space indentation as tabs: SCRIPT_HEAD indents with tabs and GDScript
## refuses a file that mixes the two. The smallest space indent is one level.
static func _tabs(code: String) -> String:
	var lines := code.split("\n")
	var unit := 0
	for line in lines:
		var n := line.length() - line.lstrip(" ").length()
		if n > 0 and line.strip_edges() != "" and (unit == 0 or n < unit):
			unit = n
	if unit == 0:
		return code
	for i in lines.size():
		var n := lines[i].length() - lines[i].lstrip(" ").length()
		lines[i] = "\t".repeat(n / unit) + lines[i].substr(n)
	return "\n".join(lines)


## godot.log's size now, to read what gets logged after.
func _log_size() -> int:
	var f := FileAccess.open(godot_log, FileAccess.READ)
	return f.get_length() if f != null else 0


## Error lines (and their "at:" lines) logged since [param mark]. Godot flushes
## the log on errors, so a failed call's reason is already there.
func _log_errors(mark: int) -> String:
	var f := FileAccess.open(godot_log, FileAccess.READ)
	if f == null or f.get_length() <= mark:
		return ""
	f.seek(mark)
	var keep := PackedStringArray()
	var take_next := false
	for line: String in f.get_buffer(f.get_length() - mark).get_string_from_utf8().split("\n"):
		var is_err := line.begins_with("ERROR") or line.begins_with("SCRIPT ERROR") or line.begins_with("USER ERROR") \
				or line.begins_with("USER SCRIPT ERROR") or line.contains("Parse Error")
		if is_err or (take_next and line.strip_edges().begins_with("at:")):
			keep.append(line.strip_edges())
		take_next = is_err
	return "\n".join(keep.slice(maxi(0, keep.size() - 20)))


func _with_log_errors(msg: String, mark: int) -> String:
	var errors := _log_errors(mark)
	return msg + ("\n" + errors if errors != "" else "")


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


## Real mouse events at the Control's center, pushed into the viewport it
## lives in (how the phone forwards clicks into its screen's SubViewport).
func _click(args: Dictionary) -> Dictionary:
	var target: Control
	if str(args.get("path", "")) != "":
		target = get_node_or_null(NodePath(str(args["path"]))) as Control
		if target == null:
			return {"error": "no Control at %s" % args["path"]}
	elif str(args.get("text", "")).strip_edges() != "":
		var want := str(args["text"]).strip_edges().to_lower()
		var exact: Array[Control] = []
		var partial: Array[Control] = []
		_find_text(get_tree().root, want, exact, partial)
		var hits: Array = exact if not exact.is_empty() else partial
		var buttons := hits.filter(func(c: Control) -> bool: return c is BaseButton)
		if not buttons.is_empty():
			hits = buttons
		if hits.is_empty():
			return {"error": "no visible Control shows \"%s\"" % args["text"]}
		if hits.size() > 1:
			var paths := PackedStringArray()
			for c in hits.slice(0, 10):
				paths.append(str(c.get_path()))
			return {"error": "%d Controls show \"%s\"; pass path:\n%s" % [hits.size(), args["text"], "\n".join(paths)]}
		target = hits[0]
	else:
		return {"error": "pass path or text"}
	if not target.is_visible_in_tree():
		return {"error": "%s is hidden" % target.get_path()}
	var vp := target.get_viewport()
	var at: Vector2 = target.get_global_transform_with_canvas() * (target.size / 2.0)
	var move := InputEventMouseMotion.new()
	move.position = at
	move.global_position = at
	vp.push_input(move, true)
	await get_tree().process_frame
	if not is_instance_valid(target):
		return {"error": "the Control went away"}
	# Read paths now: a click can free the button (rows that rebuild).
	var hit := vp.gui_get_hovered_control()
	var out := {"target": str(target.get_path()), "hit": str(hit.get_path()) if hit != null else ""}
	if hit != target and (hit == null or not target.is_ancestor_of(hit)) and (hit == null or not hit.is_ancestor_of(target)):
		out["warning"] = "the pointer landed on another Control (covered, or mouse_filter)"
	if not args.get("hover", false):
		for down in [true, false]:
			if not is_instance_valid(vp):
				break
			var ev := InputEventMouseButton.new()
			ev.button_index = MOUSE_BUTTON_LEFT
			ev.button_mask = MOUSE_BUTTON_MASK_LEFT if down else 0
			ev.pressed = down
			ev.position = at
			ev.global_position = at
			vp.push_input(ev, true)
			await get_tree().process_frame
	return out


## Visible Controls whose text, tooltip or "label" meta (phone apps) matches.
func _find_text(n: Node, want: String, exact: Array[Control], partial: Array[Control]) -> void:
	if n is CanvasItem and not (n as CanvasItem).visible:
		return
	if n is CanvasLayer and not (n as CanvasLayer).visible:
		return
	if n is Window and not (n as Window).visible:
		return
	if n is Control:
		# get_meta with a null default still logs an error when the key is missing.
		for value: Variant in [n.get("text"), n.get("tooltip_text"), n.get_meta(&"label") if n.has_meta(&"label") else null]:
			if value is String or value is StringName:
				var have := String(value).strip_edges().to_lower()
				if have == "":
					continue
				if have == want:
					exact.append(n)
					break
				if want in have:
					partial.append(n)
					break
	for c in n.get_children():
		_find_text(c, want, exact, partial)


static func _send_action(action: StringName, pressed: bool) -> void:
	var ev := InputEventAction.new()
	ev.action = action
	ev.pressed = pressed
	ev.strength = 1.0 if pressed else 0.0
	Input.parse_input_event(ev)


func _logs(args: Dictionary) -> Dictionary:
	var n := int(args.get("lines", 40))
	var f := str(args.get("filter", "")).to_lower()
	var source := str(args.get("source", "both"))
	var out := {}
	if source != "mods":
		out["godot_log"] = _tail(godot_log, n, f)
	if source != "game":
		out["mods_log"] = _tail("user://mods_log.txt", n, f)
	return out


static func _tail(path: String, n: int, f: String) -> String:
	var keep := PackedStringArray()
	for line: String in FileAccess.get_file_as_string(path).split("\n"):
		if line.strip_edges() != "" and (f == "" or f in line.to_lower()):
			keep.append(line)
	return "\n".join(keep.slice(maxi(0, keep.size() - n)))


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
