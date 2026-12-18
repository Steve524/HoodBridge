extends Node

## HoodBridge entry. Starts a GABP server only when GABS launched the game
## (GABP_SERVER_PORT and GABP_TOKEN in the environment); otherwise does nothing.

const GabpServer := preload("res://mods/hood_bridge/gabp_server.gd")
const Tools := preload("res://mods/hood_bridge/tools.gd")

var hood
var mod_id := "hood_bridge"


func _mod_init(_hood, mod: Dictionary) -> void:
	hood = _hood
	mod_id = String(mod.get("id", mod_id))
	process_mode = Node.PROCESS_MODE_ALWAYS
	var port := OS.get_environment("GABP_SERVER_PORT").to_int()
	var token := OS.get_environment("GABP_TOKEN")
	if port <= 0 or token == "":
		hood.log_info("idle: not launched by GABS", mod_id)
		return
	var server := GabpServer.new()
	server.log_fn = func(msg: String) -> void: hood.log_info(msg, mod_id)
	var tools := Tools.new(hood)
	add_child(server)
	add_child(tools)
	tools.register(server)
	server.start(port, token)
