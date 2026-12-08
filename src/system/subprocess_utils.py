import os
import subprocess
import sys
from pathlib import Path

from src.system.bundle_paths import is_frozen

# Platform identification
IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")

# Two independent signals so neither a missing env var nor a stripped
# /.flatpak-info gives a false negative.
IS_FLATPAK = (
    os.environ.get("XXAR_FLATPAK") == "1"
    or Path("/.flatpak-info").exists()
)


if IS_WINDOWS:
    _si = subprocess.STARTUPINFO()
    _si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    SUBPROCESS_KWARGS = {"startupinfo": _si}
    # Drop PyInstaller's _MEIPASS from PATH, since Windows scans it when resolving child executables.
    if hasattr(sys, '_MEIPASS'):
        _clean_env = os.environ.copy()
        _meipass = sys._MEIPASS
        _clean_env["PATH"] = os.pathsep.join(
            p for p in _clean_env.get("PATH", "").split(os.pathsep)
            if not p.startswith(_meipass)
        )
        SUBPROCESS_KWARGS["env"] = _clean_env
else:
    SUBPROCESS_KWARGS = {}


# flatpak-spawn and every host binary it starts must not inherit PyInstaller's LD_LIBRARY_PATH.
# The bundled libraries win over the host ones and the process dies on a symbol error before it runs.
HOST_SPAWN_KWARGS = dict(SUBPROCESS_KWARGS)
if IS_LINUX:
    _host_env = os.environ.copy()
    _host_ld_path = _host_env.pop("LD_LIBRARY_PATH_ORIG", None)
    if _host_ld_path:
        _host_env["LD_LIBRARY_PATH"] = _host_ld_path
    else:
        _host_env.pop("LD_LIBRARY_PATH", None)
    HOST_SPAWN_KWARGS["env"] = _host_env


def clean_child_env() -> dict:
    # PyInstaller's LD_LIBRARY_PATH points at bundled libs and crashes system GTK apps.
    # Restore the original so zenity etc. find their own libs.
    env = os.environ.copy()
    orig_scale = os.environ.get('QT_SCALE_FACTOR_ORIG', False)
    if orig_scale:
        env['QT_SCALE_FACTOR'] = orig_scale
    else:
        env.pop('QT_SCALE_FACTOR', None)
    env.pop('QT_SCALE_FACTOR_ORIG', None)
    if is_frozen():
        orig = env.get('LD_LIBRARY_PATH_ORIG')
        if orig is not None:
            env['LD_LIBRARY_PATH'] = orig
        else:
            env.pop('LD_LIBRARY_PATH', None)
    return env


def open_folder(path):
    if IS_WINDOWS:
        subprocess.Popen(["explorer", str(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                         start_new_session=True, env=clean_child_env())
