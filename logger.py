import datetime
import os
import sys


def _log_dir():
    if getattr(sys, "frozen", False):
        app_dir = os.path.dirname(sys.executable)
        if os.path.exists(os.path.join(app_dir, "installed.flag")) or os.path.exists(os.path.join(app_dir, "unins000.exe")):
            d = os.path.join(os.environ.get("APPDATA", app_dir), "CloudExplorer")
            os.makedirs(d, exist_ok=True)
            return d
        return app_dir
    return os.path.dirname(os.path.abspath(__file__))


LOG_FILE = os.path.join(_log_dir(), "debug.log")
MAX_LOG_BYTES = 2 * 1024 * 1024  # 2 MB


def _rotate_if_needed():
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) >= MAX_LOG_BYTES:
            backup = LOG_FILE + ".1"
            if os.path.exists(backup):
                os.remove(backup)
            os.replace(LOG_FILE, backup)
    except Exception:
        pass


def log(msg):
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        _rotate_if_needed()
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] {msg}\n")
    except Exception:
        pass


def log_command(cmd, stdout, stderr, code):
    log("--- RUNNING COMMAND ---")
    log(f"COMMAND: {' '.join(cmd)}")
    log(f"EXIT CODE: {code}")
    if stdout:
        log(f"STDOUT: {stdout.strip()}")
    if stderr:
        log(f"STDERR: {stderr.strip()}")
    log("-----------------------")
