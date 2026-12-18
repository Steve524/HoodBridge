"""Start HOOD for GABS in a window (hidden off screen unless --visible).

  python tools/launch.py [--visible] [--exe PATH] [game args ...]

HOOD's saved fullscreen setting beats --windowed, so settings.cfg has
fullscreen turned off for the boot only and is put back as soon as the game
has read it (and again on exit). The GABP_* environment GABS set is passed
through to the game. Exits with the game.
"""
import ctypes, os, re, shutil, subprocess, sys, time, pathlib
from ctypes import wintypes as W

DEFAULT_EXE = r"D:\SteamLibrary\steamapps\common\HOOD\HOOD.exe"
USERDATA = pathlib.Path(os.environ["APPDATA"]) / "Godot" / "app_userdata" / "HOOD"
SETTINGS = USERDATA / "settings.cfg"
BACKUP = USERDATA / "settings.cfg.hoodbridge-backup"
GODOT_LOG = USERDATA / "logs" / "godot.log"
WIN_W, WIN_H = 1280, 720

user32 = ctypes.WinDLL("user32")
EnumProc = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)


def restore_settings():
    if BACKUP.exists():
        shutil.copy2(BACKUP, SETTINGS)
        BACKUP.unlink()


def force_windowed():
    restore_settings()  # a backup left by a crashed run is the player's real file
    if not SETTINGS.exists():
        return
    shutil.copy2(SETTINGS, BACKUP)
    text = SETTINGS.read_text(encoding="utf-8")
    SETTINGS.write_text(re.sub(r"(?m)^fullscreen=true$", "fullscreen=false", text), encoding="utf-8")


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


def main(argv):
    visible, exe, game_args = False, DEFAULT_EXE, []
    it = iter(argv)
    for a in it:
        if a == "--visible": visible = True
        elif a == "--exe": exe = next(it)
        else: game_args.append(a)
    log_mtime = GODOT_LOG.stat().st_mtime if GODOT_LOG.exists() else 0
    force_windowed()
    proc = None
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags, si.wShowWindow = subprocess.STARTF_USESHOWWINDOW, 4  # SW_SHOWNOACTIVATE
        # Game flags after "--" (user args): HOOD then defaults to windowed even with no
        # saved choice, and still reads its flags there.
        proc = subprocess.Popen([exe, "--resolution", f"{WIN_W}x{WIN_H}", "--", *game_args],
                                cwd=os.path.dirname(exe), startupinfo=si)
        hwnd = wait_for(lambda: find_window(proc.pid) or proc.poll() is not None, 60)
        if hwnd and hwnd is not True and not visible:
            user32.SetWindowPos(hwnd, 0, -WIN_W - 4000, 0, 0, 0, 0x1 | 0x4 | 0x10)  # NOSIZE|NOZORDER|NOACTIVATE
        # The game reads settings.cfg at boot; the mod loader's log line comes after.
        wait_for(lambda: proc.poll() is not None or (GODOT_LOG.exists() and GODOT_LOG.stat().st_mtime != log_mtime
                 and "[Mods]" in GODOT_LOG.read_text(encoding="utf-8", errors="replace")), 60)
        time.sleep(2)
        restore_settings()
        return proc.wait()
    finally:
        if proc and proc.poll() is None:
            proc.kill()
        restore_settings()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
