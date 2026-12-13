"""Versioned configuration and named physical screen positions."""
import copy
import json
import os
import sys
import tempfile
import uuid

RIGHT_KEYS = ("a", "b", "y", "z", "plus")
# Zwift Click V1 (manufacturer byte 0x09): a single pod with + and − only.
CLICK_V1_KEYS = ("plus", "minus")
CONTROLLER_KEYS = RIGHT_KEYS + ("minus",)
MODELS = {"click_v2_right": RIGHT_KEYS, "click_v1": CLICK_V1_KEYS}
# Controller filter chosen in the Connections page; "auto" accepts either model.
PREFERRED_MODELS = ("auto",) + tuple(MODELS)
GESTURES = ("short", "double", "long", "hold")
JUNCTION_SIDES = ("left", "straight", "right")
INTENSITY_CLICKS_MAX = 10  # MyWhoosh changes ERG intensity by 1 % per click.
GESTURE_NAMES = {"short":"Simple", "double":"Double", "long":"Long", "hold":"Continuous hold"}
ACTIONS = {"none": (None,"None"), "shift_up": (1,"Gear up"), "shift_down": (2,"Gear down"),
           "volume_down": (None,"Volume down"), "volume_up": (None,"Volume up"),
           "media_previous": (None,"Previous track"), "media_next": (None,"Next track"),
           "media_play_pause": (None,"Play / pause"), "seek_back": (None,"Seek backward"),
           "volume_mute": (None,"Mute / unmute"),
           "seek_forward": (None,"Seek forward"), "mouse_click": (None,"Left click"),
           "mouse_position": (None,"Click saved position"),
           "whoosh_left": (None,"Move left — MyWhoosh"),
           "whoosh_right": (None,"Move right — MyWhoosh"),
           "junction_left": (None,"Junction left"), "junction_straight": (None,"Junction straight"),
           "junction_right": (None,"Junction right"),
           "intensity_down": (None,"ERG intensity −"), "intensity_up": (None,"ERG intensity +"),
           "switch_windows": (None,"Switch windows"), "routine": (None,"Run routine"),
           "key_shortcut": (None,"Keyboard shortcut"),
           "capture_screenshot": (None,"Screenshot"), "capture_record": (None,"Start / stop recording"),
           "capture_replay": (None,"Save last 30 seconds")}
ASSIGNABLE = tuple(ACTIONS)
REPEATABLE = ("volume_down","volume_up","seek_back","seek_forward","whoosh_left","whoosh_right","none")
CURRENT_SCHEMA = 6
# Screenshots and recordings: an empty folder means the default Videos/Swift Click folder.
CAPTURE_SOURCES = ("mywhoosh", "screen")
# folder_confirmed: the person has been asked where captures go (first Capture action).
CAPTURE_DEFAULTS = {"folder": "", "source": "mywhoosh", "folder_confirmed": False}
TIMING_DEFAULTS = {"double_ms":300,"long_ms":650,"hold_ms":1500,"volume_repeat_ms":150,"video_repeat_ms":400}
TIMING_LIMITS = {"double_ms":(100,600,25),"long_ms":(200,2000,50),"hold_ms":(500,5000,50),"volume_repeat_ms":(80,500,10),"video_repeat_ms":(150,2000,50)}
STEP_ACTIONS = {"open":"Open", "activate":"Activate", "minimize":"Minimize", "close":"Close window",
                "switch":"Switch between windows", "click":"Click position", "seek_back":"Seek backward",
                "seek_forward":"Seek forward", "wait":"Wait"}
DEFAULT = {"schema":CURRENT_SCHEMA,"address":"","model":"click_v2_right","preferred_model":"auto","idle_recovery_s":45,
           "buttons":{key:{kind:"none" for kind in GESTURES} for key in CONTROLLER_KEYS},
           "enabled":{key:{kind:kind == "short" for kind in GESTURES} for key in CONTROLLER_KEYS},
           "positions":{}, "windows":{}, "window_roles":{}, "routines":{},"timings":copy.deepcopy(TIMING_DEFAULTS),
           "navigation":{"press_ms":500,"route_via":"network","intensity_clicks":1},
           "capture":copy.deepcopy(CAPTURE_DEFAULTS)}


def model_keys(config):
    """Buttons physically present on the saved controller model."""
    return MODELS.get(config.get("model"), RIGHT_KEYS)


def role_ref(config, role):
    return config.get("window_roles",{}).get(role,role)


def routine_steps(routine, config):
    """Convert the previous guided format without changing its behaviour."""
    if "steps" in routine:
        return copy.deepcopy(routine["steps"])
    target = role_ref(config,routine["target"])
    action = routine["action"]
    steps = [{"action":"activate","window_id":target}]
    if action == "mouse_position":
        steps.append({"action":"click","window_id":target,"position_id":routine["position_id"]})
    elif action in ("seek_back","seek_forward"):
        steps.append({"action":action,"window_id":target})
    return steps


def routine_references(routine, config, *, window_id=None, position_id=None):
    return any((window_id is not None and window_id in (s.get("window_id"),s.get("other_window_id"))) or
               (position_id is not None and s.get("position_id") == position_id) for s in routine_steps(routine,config))


def step_problem(step, config):
    if step["action"] != "wait":
        if step.get("window_id") not in config["windows"]:
            return "Choose a window"
        target = config["windows"][step["window_id"]]
        from swift_click.core.destinations import protected_game
        if step["action"] in ("minimize", "close") and protected_game(target, config, step["window_id"]):
            return "Routines cannot close or minimize MyWhoosh"
        if target.get("needs_review"):
            return "Review this destination in Applications and media"
        if step["action"] in ("minimize", "close") and target.get("kind") == "website":
            return "Choose an entire window for this action"
        if step["action"] in ("minimize", "close") and config["windows"][step["window_id"]].get("tab_match"):
            return "Choose an entire window for this action"
        if step["action"] == "switch" and (step.get("other_window_id") not in config["windows"] or step["other_window_id"] == step["window_id"]):
            return "Choose two different windows"
        if step["action"] == "click" and step.get("position_id") not in config["positions"]:
            return "Choose a saved position"
    return ""


def enabled_gestures(config, key):
    """Legacy in-memory callers use the pre-1.1 inference; persisted data is explicit."""
    mapping = config["buttons"][key]
    return {kind: config.get("enabled",{}).get(key,{}).get(kind,
                kind == "short" or (kind != "double" and action_id(mapping.get(kind,"none")) != "none"))
            for kind in GESTURES}


def action_id(binding):
    return binding.get("action") if isinstance(binding,dict) else binding


def validate_position(point):
    if not isinstance(point,dict) or not isinstance(point.get("name"),str) or not point["name"].strip() or len(point["name"]) > 60:
        raise ValueError("Position name required (60 characters maximum)")
    screen = point.get("screen")
    if not isinstance(screen,dict) or any(not isinstance(screen.get(k),str) or not screen[k] for k in ("device","identity")):
        raise ValueError("Invalid display")
    for key in ("width","height","dpi_x","dpi_y"):
        if type(screen.get(key)) is not int or screen[key] <= 0:
            raise ValueError("Invalid display dimensions")
    for key,limit in (("x",screen["width"]),("y",screen["height"])):
        if type(point.get(key)) is not int or not 0 <= point[key] < limit:
            raise ValueError("Position outside the display")
    if "window" in point:
        window = point["window"]
        if (not isinstance(window, dict) or set(window) != {"path", "title"}
                or any(not isinstance(value, str) or not value for value in window.values())):
            raise ValueError("Invalid captured window")
    if "window_id" in point and not isinstance(point["window_id"], str):
        raise ValueError("Invalid captured window")
    if "preview" in point:
        preview = point["preview"]
        if not isinstance(preview, str) or not 0 < len(preview) <= 65536 or not preview.isascii():
            raise ValueError("Invalid position preview")


def validate(config):
    """Normalize supported saved data and expose malformed structures as ValueError."""
    try:
        return _validate(config)
    except (TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise ValueError("Invalid configuration structure") from exc


def _validate(config):
    if not isinstance(config,dict) or not isinstance(config.get("address"),str):
        raise ValueError("Bluetooth address missing")
    result = copy.deepcopy(config)
    timings = result.setdefault("timings",copy.deepcopy(TIMING_DEFAULTS))
    if not isinstance(timings,dict) or set(timings) != set(TIMING_DEFAULTS):
        raise ValueError("Invalid gesture timing settings")
    for key,value in timings.items():
        low,high,_ = TIMING_LIMITS[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError("Gesture timing outside the allowed range")
    if timings['hold_ms'] < timings['long_ms']+100:
        raise ValueError("Continuous hold must start at least 100 ms after Long")
    schema = result.get("schema",1)
    if type(schema) is not int or schema not in (1,2,3,4,5,6):
        raise ValueError("Unsupported configuration version")
    navigation = result.setdefault("navigation", {"press_ms":500})
    if not isinstance(navigation,dict):
        raise ValueError("Route key duration must be between 100 and 2000 ms")
    navigation.setdefault("press_ms", 500)
    navigation.setdefault("route_via", "network")
    navigation.setdefault("intensity_clicks", 1)
    junctions = navigation.get("junctions", {})
    if not isinstance(junctions, dict) or not set(junctions) <= set(JUNCTION_SIDES):
        raise ValueError("Invalid junction buttons")
    if "junctions" in navigation:
        # A deleted position simply leaves that junction button to capture again.
        navigation["junctions"] = {side: ref for side, ref in junctions.items()
                                   if isinstance(ref, str) and ref in result.get("positions", {})}
    if not set(navigation) - {"junctions"} == {"press_ms","route_via","intensity_clicks"} or type(navigation["press_ms"]) is not int or not 100 <= navigation["press_ms"] <= 2000:
        raise ValueError("Route key duration must be between 100 and 2000 ms")
    if type(navigation["intensity_clicks"]) is not int or not 1 <= navigation["intensity_clicks"] <= INTENSITY_CLICKS_MAX:
        raise ValueError("ERG intensity step must be between 1 and 10 %")
    if navigation["route_via"] not in ("network","keyboard"):
        raise ValueError("Choose how MyWhoosh directions are sent")
    capture = result.setdefault("capture", copy.deepcopy(CAPTURE_DEFAULTS))
    if not isinstance(capture, dict) or not set(capture) <= set(CAPTURE_DEFAULTS):
        raise ValueError("Invalid capture settings")
    for key, value in CAPTURE_DEFAULTS.items():
        capture.setdefault(key, value)
    if not isinstance(capture["folder"], str) or len(capture["folder"]) > 1024 or "\0" in capture["folder"]:
        raise ValueError("Invalid capture folder")
    if capture["source"] not in CAPTURE_SOURCES:
        raise ValueError("Choose what to capture")
    if type(capture["folder_confirmed"]) is not bool:
        raise ValueError("Invalid capture settings")
    if schema == 1:
        result["schema"] = 2
        result["buttons"] = copy.deepcopy(DEFAULT["buttons"])
        result["positions"] = {}
    if schema < 3:
        result["schema"] = 3
        result["enabled"] = {}
        if not isinstance(result.get("buttons"),dict) or set(result["buttons"]) - {"minus"} != set(RIGHT_KEYS):
            raise ValueError("All five buttons must be configured")
        for key, mapping in result["buttons"].items():
            if not isinstance(mapping,dict):
                raise ValueError("Invalid button assignments")
            mapping["double"] = "none"
            result["enabled"][key] = {kind:kind == "short" or
                (kind != "double" and action_id(mapping.get(kind,"none")) != "none") for kind in GESTURES}
        result.setdefault("windows",{})
        result.setdefault("routines",{})
    if schema < 6:
        # 3.6 adds the Click V1 minus button; existing assignments stay unchanged.
        if isinstance(result.get("buttons"),dict):
            result["buttons"].setdefault("minus",copy.deepcopy(DEFAULT["buttons"]["minus"]))
        if isinstance(result.get("enabled"),dict):
            result["enabled"].setdefault("minus",copy.deepcopy(DEFAULT["enabled"]["minus"]))
        result.setdefault("model","click_v2_right")
    if result.get("model") not in MODELS:
        raise ValueError("Unknown controller model")
    if result.setdefault("preferred_model","auto") not in PREFERRED_MODELS:
        raise ValueError("Unknown preferred controller model")
    result["schema"] = CURRENT_SCHEMA
    result.setdefault("window_roles",{})
    for obsolete in ("media_preset","target_gear","action_durations","long_ms"):
        result.pop(obsolete,None)
    idle = result.setdefault("idle_recovery_s",45)
    if type(idle) is not int or (idle != 0 and not 30 <= idle <= 55):
        raise ValueError("Invalid Bluetooth reconnection interval")
    points = result.get("positions")
    if not isinstance(points,dict):
        raise ValueError("Invalid positions")
    for ident, point in points.items():
        if str(uuid.UUID(ident)) != ident:
            raise ValueError("Invalid position ID")
        validate_position(point)
    if not isinstance(result.get("buttons"),dict) or set(result["buttons"]) != set(CONTROLLER_KEYS):
        raise ValueError("All buttons must be configured")
    windows = result.get("windows")
    if not isinstance(windows,dict):
        raise ValueError("Invalid window targets")
    for ident,target in windows.items():
        if ident not in ("mywhoosh","video") and (not isinstance(ident,str) or str(uuid.UUID(ident)) != ident):
            raise ValueError("Invalid window ID")
        if not isinstance(target,dict) or not {"path","title"} <= set(target) or not set(target) <= {"path","title","name","app_id","tab_match","kind","url","needs_review"} or any(not isinstance(target[k],str) or not target[k] for k in ("path","title")):
            raise ValueError("Select a window")
        from swift_click.core.destinations import migrate_target, website_url
        migrate_target(target)
        if target["kind"] not in ("application", "website", "legacy") or type(target.get("needs_review", False)) is not bool:
            raise ValueError("Invalid destination type")
        if target["kind"] == "website":
            from swift_click.system.browser_tabs import launch_supported
            if not launch_supported(target["path"]):
                if sys.platform == "linux":
                    raise ValueError("Select an installed supported browser window")
                from swift_click.system.browser_tabs import unsupported_message
                raise ValueError(unsupported_message())
            target["url"] = website_url(target.get("url", ""))
            target.pop("tab_match", None)
        target.setdefault("name",{"mywhoosh":"MyWhoosh","video":"Video"}.get(ident,target["title"][:60]))
        if not isinstance(target["name"],str) or not 1 <= len(target["name"].strip()) <= 60 or not isinstance(target.get("app_id",""),str):
            raise ValueError("Window name required (60 characters maximum)")
        if 'tab_match' in target:
            from swift_click.system.browser_tabs import supported
            if not supported(target['path']) or not isinstance(target['tab_match'],str) or not 1<=len(target['tab_match'].strip())<=300:
                raise ValueError('Select a browser tab')
    roles = result["window_roles"]
    if not isinstance(roles,dict) or not set(roles) <= {"mywhoosh","video"} or any(ref is not None and ref not in windows for ref in roles.values()):
        raise ValueError("Invalid default windows")
    for role in ("mywhoosh","video"):
        if role in windows:
            roles.setdefault(role,role)
    routines = result.get("routines")
    if not isinstance(routines,dict):
        raise ValueError("Invalid routines")
    for ident, routine in routines.items():
        if str(uuid.UUID(ident)) != ident or not isinstance(routine,dict):
            raise ValueError("Invalid routine")
        if not isinstance(routine["name"],str) or not 1 <= len(routine["name"].strip()) <= 60:
            raise ValueError("Routine name required (60 characters maximum)")
        if "steps" not in routine:
            if set(routine) != {"name","target","action","return","position_id"} or routine["target"] not in ("mywhoosh","video") or routine["action"] not in ("show","seek_back","seek_forward","mouse_position"):
                raise ValueError("Invalid routine fields")
            result["routines"][ident] = routine = {"name":routine["name"],"return":routine["return"],"steps":routine_steps(routine,result)}
        if set(routine) != {"name","steps","return"} or type(routine["return"]) is not bool:
            raise ValueError("Invalid routine fields")
        if not isinstance(routine["steps"],list) or not 1 <= len(routine["steps"]) <= 32:
            raise ValueError("A routine needs 1 to 32 steps")
        for step in routine["steps"]:
            if not isinstance(step,dict) or step.get("action") not in STEP_ACTIONS:
                raise ValueError("Invalid routine action")
            action = step["action"]
            fields = {"action","seconds"} if action == "wait" else {"action","window_id"}
            if action == "switch": fields.add("other_window_id")
            if action == "click": fields.add("position_id")
            if set(step) != fields:
                raise ValueError("Invalid step fields")
            if action == "wait":
                if type(step["seconds"]) not in (int,float) or not .1 <= step["seconds"] <= 10:
                    raise ValueError("Wait must be between 0.1 and 10 seconds")
            else:
                for field in fields - {"action"}:
                    ref = step[field]
                    valid = windows if "window" in field else points
                    if ref is not None and ref not in valid and not ("window" in field and ref in ("mywhoosh","video")):
                        raise ValueError("Invalid step reference")
        # A final switch is persistent: returning would immediately undo it.
        if routine["steps"][-1]["action"] == "switch":
            routine["return"] = False
    enabled = result.get("enabled")
    if not isinstance(enabled,dict) or set(enabled) != set(CONTROLLER_KEYS):
        raise ValueError("Missing enabled gestures")
    for flags in enabled.values():
        if not isinstance(flags,dict) or set(flags) != set(GESTURES) or any(type(v) is not bool for v in flags.values()):
            raise ValueError("Invalid enabled gestures")
    for gestures in result["buttons"].values():
        if not isinstance(gestures,dict) or set(gestures) != set(GESTURES):
            raise ValueError("Each button requires four gestures")
        for kind,binding in gestures.items():
            action = action_id(binding)
            if action not in (REPEATABLE if kind == "hold" else ASSIGNABLE):
                raise ValueError("Action not allowed for this gesture")
            if action == "mouse_position":
                if not isinstance(binding,dict) or set(binding) != {"action","position_id"} or binding["position_id"] not in points:
                    raise ValueError("Choose a saved position")
            elif action == "routine":
                if not isinstance(binding,dict) or set(binding) != {"action","routine_id"} or binding["routine_id"] not in routines:
                    raise ValueError("Choose a routine")
            elif action == "key_shortcut":
                from swift_click.system.keyboard_shortcuts import validate_shortcut
                validate_shortcut(binding)
            elif not isinstance(binding,str):
                raise ValueError("Invalid assignment")
    return result


def write_config(path, config):
    """Replace a file atomically after its complete contents reach the filesystem."""
    payload = json.dumps(config, ensure_ascii=False, indent=2, allow_nan=False)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as file:
            temporary = file.name
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and os.path.exists(temporary):
            os.unlink(temporary)
