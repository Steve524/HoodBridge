"""Start HOOD in a window (hidden off screen unless --visible).

  python tools/launch.py [--visible] [--exe PATH] [game args ...]

Used by hood_mcp.py (start()) and as GABS's launch target (main(), exits with
the game). HOOD's saved fullscreen setting beats --windowed, so settings.cfg
has fullscreen turned off for the boot only and is put back as soon as the
game has read it (and again on exit). The GABP_* environment is passed through.
The game is found through Steam unless --exe or HOOD_EXE names it.
"""
import ctypes, os, re, shutil, subprocess, sys, threading, time, pathlib, winreg
from ctypes import wintypes as W

# Some MCP clients start servers with a trimmed environment (no APPDATA,
# LOCALAPPDATA or USERPROFILE). Ask Windows for those folders instead, and
# hand them to the game: Godot finds user:// (saves, mods) through APPDATA.
_FOLDERS = {"APPDATA": 26, "LOCALAPPDATA": 28, "USERPROFILE": 40}  # CSIDL ids


def _folder(name):
    if os.environ.get(name):
        return os.environ[name]
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, _FOLDERS[name], None, 0, buf)
    return buf.value


USERDATA = pathlib.Path(_folder("APPDATA")) / "Godot" / "app_userdata" / "HOOD"
SETTINGS = USERDATA / "settings.cfg"
BACKUP = USERDATA / "settings.cfg.hoodbridge-backup"
GODOT_LOG = USERDATA / "logs" / "godot.log"
WIN_W, WIN_H = 1280, 720
_settings_lock = threading.RLock()
_windowed_users = 0

user32 = ctypes.WinDLL("user32")
EnumProc = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)


def restore_settings():
    global _windowed_users
    with _settings_lock:
        if _windowed_users:
            _windowed_users -= 1
        if _windowed_users == 0 and BACKUP.exists():
            shutil.copy2(BACKUP, SETTINGS)
            BACKUP.unlink()


def force_windowed():
    global _windowed_users
    with _settings_lock:
        if _windowed_users == 0:
            # A backup left by a crashed run is the player's real file.
            if BACKUP.exists():
                shutil.copy2(BACKUP, SETTINGS)
                BACKUP.unlink()
            if SETTINGS.exists():
                shutil.copy2(SETTINGS, BACKUP)
                text = SETTINGS.read_text(encoding="utf-8")
                SETTINGS.write_text(re.sub(r"(?m)^fullscreen=true$", "fullscreen=false", text), encoding="utf-8")
        _windowed_users += 1


def find_hood_exe():
    """HOOD.exe from HOOD_EXE, else from any Steam library folder; None if not found."""
    if os.environ.get("HOOD_EXE"):
        return os.environ["HOOD_EXE"]
    libraries = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = pathlib.Path(winreg.QueryValueEx(key, "SteamPath")[0])
        libraries.append(steam)
        vdf = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        libraries += [pathlib.Path(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', vdf)]
    except OSError:
        pass
    for lib in libraries:
        exe = lib / "steamapps" / "common" / "HOOD" / "HOOD.exe"
        if exe.exists():
            return str(exe)
    return None


def find_window(pid):
    found = []

    def cb(hwnd, _):
        p = W.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd):
            found.append(hwnd)
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    return found[0] if found else None


def wait_for(check, seconds):
    end = time.time() + seconds
    while time.time() < end:
        v = check()
        if v:
            return v
        time.sleep(0.25)
    return None


def start(exe, game_args, visible=False, env=None, log=GODOT_LOG):
    """Starts HOOD windowed and returns its Popen. A background thread hides the
    window and puts the player's settings back once the game has read them.
    log: where the game writes its log (a second instance needs its own)."""
    log = pathlib.Path(log)
    log_mtime = log.stat().st_mtime if log.exists() else 0
    env = dict(os.environ if env is None else env)
    for name in _FOLDERS:
        env.setdefault(name, _folder(name))
    force_windowed()
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags, si.wShowWindow = subprocess.STARTF_USESHOWWINDOW, 4  # SW_SHOWNOACTIVATE
        # Game flags after "--" (user args): HOOD then defaults to windowed even with no
        # saved choice, and still reads its flags there.
        own_log = ["--log-file", str(log)] if log != GODOT_LOG else []
        proc = subprocess.Popen([exe, "--resolution", f"{WIN_W}x{WIN_H}", *own_log, "--", *game_args],
                                cwd=os.path.dirname(exe), startupinfo=si, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except BaseException:
        restore_settings()
        raise

    released = False
    release_lock = threading.Lock()

    def release_settings_once():
        nonlocal released
        with release_lock:
            if released:
                return
            released = True
            restore_settings()

    proc.release_settings = release_settings_once

    def settle():
        try:
            hwnd = wait_for(lambda: find_window(proc.pid) or proc.poll() is not None, 60)
            if hwnd and hwnd is not True and not visible:
                user32.SetWindowPos(hwnd, 0, -WIN_W - 4000, 0, 0, 0, 0x1 | 0x4 | 0x10)  # NOSIZE|NOZORDER|NOACTIVATE
            # The game reads settings.cfg at boot; the mod loader's log line comes after.
            wait_for(lambda: proc.poll() is not None or (log.exists() and log.stat().st_mtime != log_mtime
                     and "[Mods]" in log.read_text(encoding="utf-8", errors="replace")), 60)
            time.sleep(2)
        finally:
            proc.release_settings()

    proc.settled = threading.Thread(target=settle, daemon=True)
    proc.settled.start()
    return proc


def main(argv):
    visible, exe, game_args = False, None, []
    it = iter(argv)
    for a in it:
        if a == "--visible": visible = True
        elif a == "--exe": exe = next(it)
        else: game_args.append(a)
    exe = exe or find_hood_exe()
    if not exe:
        sys.exit("HOOD.exe not found. Pass --exe or set HOOD_EXE.")
    proc = start(exe, game_args, visible)
    try:
        return proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.settled.join(5)
        proc.release_settings()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
