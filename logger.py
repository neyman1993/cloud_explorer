import datetime
import os
import sys
import tempfile
import threading
import traceback


def _log_dir():
    if getattr(sys, "frozen", False):
        app_dir = os.path.dirname(sys.executable)
        if os.path.exists(os.path.join(app_dir, "installed.flag")) or os.path.exists(os.path.join(app_dir, "unins000.exe")):
            d = os.path.join(os.environ.get("APPDATA", app_dir), "CloudExplorer")
            try:
                os.makedirs(d, exist_ok=True)
                return d
            except Exception:
                return tempfile.gettempdir()
        return app_dir
    return os.path.dirname(os.path.abspath(__file__))


def get_log_dir():
    return _log_dir()


LOG_FILE = os.path.join(_log_dir(), "debug.log")
ERROR_LOG_FILE = os.path.join(_log_dir(), "error.log")
MAX_LOG_BYTES = 2 * 1024 * 1024  # 2 MB

_logging_enabled = False


def set_logging_enabled(enabled):
    global _logging_enabled
    _logging_enabled = bool(enabled)


def is_logging_enabled():
    return _logging_enabled


def _rotate_if_needed(path):
    try:
        if os.path.exists(path) and os.path.getsize(path) >= MAX_LOG_BYTES:
            backup = path + ".1"
            if os.path.exists(backup):
                os.remove(backup)
            os.replace(path, backup)
    except Exception:
        pass


def _write_line(path, text):
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        _rotate_if_needed(path)
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
        return True
    except Exception:
        return False


def log(msg):
    if not _logging_enabled:
        return
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _write_line(LOG_FILE, f"[{timestamp}] {msg}\n")


def log_error(msg, exc_info=None):
    """Всегда записывает критические ошибки и сбои запуска в error.log (даже при выключенном debug-логе)."""
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    parts = [f"[{timestamp}] ERROR: {msg}\n"]
    if exc_info is not None:
        try:
            tb = "".join(traceback.format_exception(*exc_info))
            if tb:
                parts.append(tb)
                if not tb.endswith("\n"):
                    parts.append("\n")
        except Exception:
            pass
    payload = "".join(parts)
    if not _write_line(ERROR_LOG_FILE, payload):
        fallback = os.path.join(tempfile.gettempdir(), "CloudExplorer_error.log")
        _write_line(fallback, payload)
    if _logging_enabled:
        _write_line(LOG_FILE, payload)


def log_command(cmd, stdout, stderr, code):
    if not _logging_enabled:
        return
    log("--- RUNNING COMMAND ---")
    log(f"COMMAND: {' '.join(cmd)}")
    log(f"EXIT CODE: {code}")
    if stdout:
        log(f"STDOUT: {stdout.strip()}")
    if stderr:
        log(f"STDERR: {stderr.strip()}")
    log("-----------------------")


def install_global_error_hooks():
    def _sys_hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            return
        log_error("Unhandled exception", (exc_type, exc_value, exc_tb))

    def _thread_hook(args):
        log_error(
            f"Unhandled thread exception in {getattr(args, 'thread', None)}",
            (args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _sys_hook
    if hasattr(threading, "excepthook"):
        threading.excepthook = _thread_hook
