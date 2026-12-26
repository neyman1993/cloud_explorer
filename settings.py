import ast
import base64
import configparser
import ctypes
from ctypes import wintypes
import gettext
import json
import locale
import os
import re
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
import wx
from cryptography.fernet import Fernet

APP_VERSION = "1.1.11"
GITHUB_REPO = "neyman1993/cloud_explorer"


def _app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def _resource_dir():
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", _app_dir())
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = _app_dir()
RESOURCE_DIR = _resource_dir()

_locale_candidates = [
    os.path.join(APP_DIR, "locale"),
    os.path.join(RESOURCE_DIR, "locale"),
]
LOCALE_DIR = next((p for p in _locale_candidates if os.path.isdir(p)), _locale_candidates[0])

APP_SECTION = "cloud_explorer"
ORDER_KEY = "remote_order"
LANG_KEY = "language"
THEME_KEY = "theme"
AUTO_UPDATE_KEY = "auto_update_check"
MINIMIZE_TO_TRAY_KEY = "minimize_to_tray"
HOTKEYS_KEY = "hotkeys"
LICENSE_ACCEPTED_KEY = "license_accepted"
MOUNTED_DRIVES_KEY = "mounted_drives"
SORT_COL_KEY = "sort_col"
SORT_REV_KEY = "sort_reverse"
GOOGLE_CLIENT_ID_KEY = "google_client_id"
GOOGLE_CLIENT_SECRET_KEY = "google_client_secret"
LOGGING_KEY = "enable_logging"
RCLONE_CHANNEL_KEY = "rclone_channel"
BWLIMIT_KEY = "bwlimit"
TRANSFERS_KEY = "transfers"
VFS_CACHE_MODE_KEY = "vfs_cache_mode"
VFS_CACHE_MAX_SIZE_KEY = "vfs_cache_max_size"
YANDEX_UPLOAD_WAIT_KEY = "yandex_upload_wait"
DRIVE_EXPORT_FORMATS_KEY = "drive_export_formats"
TEMP_DIR_KEY = "temp_dir"
DOMAIN = "cloud_explorer"


def _find_rclone():
    candidates = [
        os.path.join(APP_DIR, "lib", "rclone.exe"),
        os.path.join(APP_DIR, "rclone.exe"),
        os.path.join(RESOURCE_DIR, "lib", "rclone.exe"),
        os.path.join(RESOURCE_DIR, "rclone.exe"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return candidates[0]


def is_installed_version():
    """Возвращает True, если программа установлена через инсталлятор (а не портативная)."""
    return (
        os.path.exists(os.path.join(APP_DIR, "installed.flag"))
        or os.path.exists(os.path.join(APP_DIR, "unins000.exe"))
    )


def _data_dir():
    if is_installed_version():
        d = os.path.join(os.environ.get("APPDATA", APP_DIR), "CloudExplorer")
        os.makedirs(d, exist_ok=True)
        return d
    return APP_DIR


DATA_DIR = _data_dir()
RCLONE_EXE = _find_rclone()
CONF_CRYPT = os.path.join(DATA_DIR, "rclone.dat")
CONF_PATH = os.path.join(DATA_DIR, "rclone.tmp")

_DPAPI_PREFIX = b"DPAPI1:"
_legacy_key_str = "SafeCloudKeyForNeyman93_12345678"
_LEGACY_FERNET = Fernet(base64.urlsafe_b64encode(_legacy_key_str.encode()))


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _dpapi_protect(raw_bytes):
    if os.name != "nt":
        return _LEGACY_FERNET.encrypt(raw_bytes)
    in_blob = _DATA_BLOB(
        len(raw_bytes),
        ctypes.cast(ctypes.create_string_buffer(raw_bytes, len(raw_bytes)), ctypes.POINTER(ctypes.c_byte)),
    )
    out_blob = _DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "CloudExplorerConfig",
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("CryptProtectData failed")
    try:
        protected = ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    return _DPAPI_PREFIX + protected


def _dpapi_unprotect(enc_bytes):
    if os.name != "nt":
        return _LEGACY_FERNET.decrypt(enc_bytes)
    payload = enc_bytes[len(_DPAPI_PREFIX):]
    in_blob = _DATA_BLOB(
        len(payload),
        ctypes.cast(ctypes.create_string_buffer(payload, len(payload)), ctypes.POINTER(ctypes.c_byte)),
    )
    out_blob = _DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def decrypt_config():
    if os.path.exists(CONF_CRYPT):
        try:
            with open(CONF_CRYPT, "rb") as f:
                data = f.read()
            if data.startswith(_DPAPI_PREFIX):
                dec_data = _dpapi_unprotect(data)
            else:
                # Migrate legacy Fernet-encrypted config to DPAPI
                dec_data = _LEGACY_FERNET.decrypt(data)
            with open(CONF_PATH, "wb") as f:
                f.write(dec_data)
            return
        except Exception:
            pass
    with open(CONF_PATH, "w", encoding="utf-8"):
        pass


def save_config_now():
    """Шифрует текущий rclone.tmp в rclone.dat без удаления rclone.tmp."""
    if os.path.exists(CONF_PATH):
        try:
            with open(CONF_PATH, "rb") as f:
                data = f.read()
            enc_data = _dpapi_protect(data)
            with open(CONF_CRYPT, "wb") as f:
                f.write(enc_data)
        except Exception:
            pass


def encrypt_config():
    if os.path.exists(CONF_PATH):
        try:
            save_config_now()
            os.remove(CONF_PATH)
        except Exception:
            pass


def run_rclone_full(args, timeout=None):
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0

    cmd = [RCLONE_EXE, "--config", CONF_PATH] + args
    eff_timeout = 300 if timeout is None else timeout
    try:
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            startupinfo=si,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=eff_timeout,
        )
        out = (res.stdout or "").strip()
        err = (res.stderr or "").strip()
        if res.returncode != 0:
            try:
                from logger import log_command
                safe_cmd = cmd if "config" not in cmd else cmd[:4] + ["<redacted>"]
                log_command(safe_cmd, out, err, res.returncode)
            except Exception:
                pass
        return out, err, res.returncode
    except Exception as ex:
        try:
            from logger import log
            log(f"rclone execution error ({args[:2]}): {ex}")
        except Exception:
            pass
        return "", str(ex), -1


def run_rclone(args):
    stdout, _, _ = run_rclone_full(args)
    return stdout


def validate_remote_name(name):
    """Проверяет допустимость имени диска для rclone."""
    clean = (name or "").strip()
    if not clean:
        return False, _("Введите имя диска.")
    if clean in (".", "..") or clean.startswith("-"):
        return False, _("Недопустимое имя диска.")
    if any(ch in clean for ch in ':/\\*?"<>|'):
        return False, _("Имя диска не должно содержать символы : / \\ * ? \" < > |")
    if any(ch.isspace() for ch in clean):
        return False, _("Имя диска не должно содержать пробелы.")
    return True, ""


def _parse_version_tuple(ver_str):
    nums = [int(x) for x in re.findall(r"\d+", ver_str or "")]
    return tuple(nums)


def _get_rclone_channel_raw():
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return "stable"
    val = cfg.get(APP_SECTION, RCLONE_CHANNEL_KEY, fallback="stable").strip().lower()
    return val if val in ("stable", "beta") else "stable"


def check_rclone_update(channel=None):
    """
    Проверяет наличие новой версии (или переключения ветки) rclone
    через `rclone selfupdate --check --stable/--beta`.
    Возвращает dict: {has_update, current, latest, channel, is_switch, error}.
    """
    channel = (channel or _get_rclone_channel_raw()).strip().lower()
    if channel not in ("stable", "beta"):
        channel = "stable"
    branch_flag = "--beta" if channel == "beta" else "--stable"

    stdout, stderr, code = run_rclone_full(["selfupdate", "--check", branch_flag], timeout=25)
    combined = "\n".join(x for x in (stdout, stderr) if x)
    if code != 0 and not combined.strip():
        return {
            "has_update": False,
            "current": "",
            "latest": "",
            "channel": channel,
            "is_switch": False,
            "error": stderr or _("Не удалось проверить обновление rclone."),
        }

    current = ""
    latest = ""
    for line in combined.splitlines():
        low = line.strip().lower()
        if low.startswith("yours:"):
            parts = line.split(":", 1)[1].strip().split()
            if parts:
                current = parts[0].lstrip("v")
        elif low.startswith("latest:"):
            parts = line.split(":", 1)[1].strip().split()
            if parts:
                latest = parts[0].lstrip("v")

    if not current:
        ver_str = get_rclone_version()
        m_cur = re.search(r"rclone\s+v?([^\s]+)", ver_str or "", re.IGNORECASE)
        if m_cur:
            current = m_cur.group(1).lstrip("v")

    m_would = re.search(r"would install rclone version\s+v?([^\s]+)", combined, re.IGNORECASE)
    if not latest and m_would:
        latest = m_would.group(1).lstrip("v")

    up_to_date = "is up to date" in combined.lower()
    if up_to_date and current and not latest:
        latest = current

    if not current or not latest:
        return {
            "has_update": False,
            "current": current,
            "latest": latest,
            "channel": channel,
            "is_switch": False,
            "error": stderr or _("Не удалось определить версию rclone."),
        }

    cur_is_beta = "beta" in current.lower()
    want_beta = (channel == "beta")
    is_switch = (cur_is_beta != want_beta) and (latest != current)

    if up_to_date and not is_switch:
        has_update = False
    elif m_would and latest != current:
        has_update = True
    elif is_switch:
        has_update = True
    else:
        has_update = _parse_version_tuple(latest) > _parse_version_tuple(current)

    return {
        "has_update": has_update,
        "current": current,
        "latest": latest,
        "channel": channel,
        "is_switch": is_switch,
        "error": "",
    }


def cleanup_rclone_old():
    """Удаляет rclone.old.exe, остающийся после rclone selfupdate."""
    try:
        old_exe = os.path.join(os.path.dirname(RCLONE_EXE), "rclone.old.exe")
        if os.path.exists(old_exe):
            os.remove(old_exe)
    except Exception:
        pass


def _is_dir_writable(dir_path):
    try:
        test_file = os.path.join(dir_path, f".ce_write_test_{os.getpid()}")
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("1")
        os.remove(test_file)
        return True
    except Exception:
        return False


def _run_elevated_shell(exe_path, params, timeout_ms=180000):
    """Запускает процесс с правами администратора (UAC) и ждёт завершения."""
    class _SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", ctypes.c_ulong),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    SEE_MASK_NOCLOSEPROCESS = 0x00000040
    SW_HIDE = 0
    sei = _SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = exe_path
    sei.lpParameters = params
    sei.nShow = SW_HIDE

    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
        raise OSError("UAC cancelled or ShellExecuteExW failed")

    hproc = sei.hProcess
    if not hproc:
        return -1
    try:
        ctypes.windll.kernel32.WaitForSingleObject(hproc, timeout_ms)
        exit_code = wintypes.DWORD()
        ctypes.windll.kernel32.GetExitCodeProcess(hproc, ctypes.byref(exit_code))
        return int(exit_code.value)
    finally:
        ctypes.windll.kernel32.CloseHandle(hproc)


def run_rclone_selfupdate(channel=None):
    """Запускает `rclone selfupdate --stable/--beta` (при необходимости с UAC) и удаляет rclone.old.exe."""
    channel = (channel or _get_rclone_channel_raw()).strip().lower()
    branch_flag = "--beta" if channel == "beta" else "--stable"

    rclone_dir = os.path.dirname(RCLONE_EXE)
    if _is_dir_writable(rclone_dir):
        stdout, stderr, code = run_rclone_full(["selfupdate", branch_flag], timeout=180)
        cleanup_rclone_old()
        return code == 0, stdout, stderr

    log_path = os.path.join(tempfile.gettempdir(), "ce_rclone_selfupdate.log")
    old_exe = os.path.join(rclone_dir, "rclone.old.exe")
    try:
        if os.path.exists(log_path):
            os.remove(log_path)
    except Exception:
        pass

    cmd_str = f'/c ""{RCLONE_EXE}" selfupdate {branch_flag} --log-file "{log_path}" --log-level NOTICE && del /f /q "{old_exe}" 2>nul"'
    try:
        code = _run_elevated_shell("cmd.exe", cmd_str)
        log_txt = ""
        if os.path.exists(log_path):
            with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
                log_txt = f.read().strip()
        return code == 0, log_txt, "" if code == 0 else (log_txt or _("Не удалось обновить rclone"))
    except Exception as ex:
        return False, "", str(ex)


def get_rclone_version():
    out, _, code = run_rclone_full(["version"], timeout=10)
    if code == 0 and out:
        first = out.splitlines()[0].strip()
        return first
    return ""


def extract_localized_notes(body, lang=None):
    if not body:
        return ""
    lang = (lang or get_current_language() or "en").lower()
    pattern = re.compile(r"\[lang:([a-z]{2})\](.*?)(?=\[lang:[a-z]{2}\]|\Z)", re.DOTALL | re.IGNORECASE)
    sections = {m.group(1).lower(): m.group(2).strip() for m in pattern.finditer(body)}
    if not sections:
        return body.strip()
    return sections.get(lang) or sections.get("en") or next(iter(sections.values()), body.strip())


def _pick_release_asset(assets, installed):
    target_ext = ".exe" if installed else ".zip"
    for asset in assets or []:
        name = str(asset.get("name") or "")
        if name.lower().endswith(target_ext):
            return str(asset.get("browser_download_url") or ""), name
    return "", ""


def _check_app_update_web_fallback(installed):
    """Запасная проверка обновлений через web-страницы GitHub (без лимита 60/час у api.github.com)."""
    try:
        req = urllib.request.Request(
            f"https://github.com/{GITHUB_REPO}/releases/latest",
            headers={"User-Agent": f"CloudExplorer/{APP_VERSION}"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            final_url = resp.geturl()
        if "/releases/tag/" not in final_url:
            return {"has_update": False, "current": APP_VERSION, "latest": "", "asset_url": "", "asset_name": "", "error": ""}

        tag = final_url.rstrip("/").split("/")[-1]
        latest = tag.lstrip("vV").strip()
        asset_url = ""
        asset_name = ""
        target_ext = ".exe" if installed else ".zip"

        req_assets = urllib.request.Request(
            f"https://github.com/{GITHUB_REPO}/releases/expanded_assets/{tag}",
            headers={"User-Agent": f"CloudExplorer/{APP_VERSION}"},
        )
        with urllib.request.urlopen(req_assets, timeout=15) as r2:
            html = r2.read().decode("utf-8", errors="ignore")
        for m in re.finditer(r'href="([^"]+/releases/download/[^"]+)"', html):
            href = m.group(1)
            if href.lower().endswith(target_ext):
                asset_url = href if href.startswith("http") else f"https://github.com{href}"
                asset_name = href.rstrip("/").split("/")[-1]
                break

        if not asset_url:
            fallback_name = "CloudExplorer_Setup.exe" if installed else "CloudExplorer_Portable.zip"
            asset_url = f"https://github.com/{GITHUB_REPO}/releases/download/{tag}/{fallback_name}"
            asset_name = fallback_name

        raw_notes = ""
        try:
            r_notes = urllib.request.Request(
                f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/RELEASE_NOTES.md",
                headers={"User-Agent": f"CloudExplorer/{APP_VERSION}"},
            )
            with urllib.request.urlopen(r_notes, timeout=10) as rn:
                raw_notes = rn.read().decode("utf-8", errors="ignore")
        except Exception:
            pass

        has_update = _parse_version_tuple(latest) > _parse_version_tuple(APP_VERSION)
        return {
            "has_update": has_update,
            "current": APP_VERSION,
            "latest": latest,
            "asset_url": asset_url,
            "asset_name": asset_name,
            "notes": extract_localized_notes(raw_notes),
            "error": "",
        }
    except Exception as ex:
        return {
            "has_update": False,
            "current": APP_VERSION,
            "latest": "",
            "asset_url": "",
            "asset_name": "",
            "notes": "",
            "error": str(ex),
        }


def check_app_update():
    """Проверяет обновление Cloud Explorer на GitHub Releases (учитывает установочную/портативную версию)."""
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    installed = is_installed_version()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": f"CloudExplorer/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            release = json.loads(resp.read().decode("utf-8"))

        latest = (release.get("tag_name") or "").lstrip("vV").strip()
        if not latest:
            return {"has_update": False, "current": APP_VERSION, "latest": "", "asset_url": "", "asset_name": "", "notes": "", "error": ""}

        asset_url, asset_name = _pick_release_asset(release.get("assets", []), installed)
        notes = extract_localized_notes(str(release.get("body") or ""))
        has_update = _parse_version_tuple(latest) > _parse_version_tuple(APP_VERSION)
        return {
            "has_update": has_update,
            "current": APP_VERSION,
            "latest": latest,
            "asset_url": asset_url,
            "asset_name": asset_name,
            "notes": notes,
            "error": "",
        }
    except Exception:
        return _check_app_update_web_fallback(installed)


def download_app_update(asset_url, asset_name, progress_cb=None, cancel_check=None):
    """Скачивает и подготавливает обновление Cloud Explorer (.zip для портативной или Setup.exe для установленной)."""
    import shutil

    dl_path = os.path.join(get_effective_temp_dir(), asset_name or "CloudExplorer_update.zip")
    req = urllib.request.Request(asset_url, headers={"User-Agent": f"CloudExplorer/{APP_VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r, open(dl_path, "wb") as out:
            total_hdr = r.headers.get("Content-Length")
            total_bytes = int(total_hdr) if total_hdr and total_hdr.isdigit() else 0
            downloaded = 0
            while True:
                if callable(cancel_check) and cancel_check():
                    raise InterruptedError("Cancelled")
                chunk = r.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if callable(progress_cb):
                    pct = int((downloaded * 100) / total_bytes) if total_bytes > 0 else -1
                    progress_cb(downloaded, total_bytes, pct, "download")
    except Exception:
        try:
            if os.path.exists(dl_path):
                os.remove(dl_path)
        except Exception:
            pass
        raise

    pid = os.getpid()
    if dl_path.lower().endswith(".zip"):
        if callable(progress_cb):
            progress_cb(1, 1, 100, "extract")

        tmp_root = os.path.join(APP_DIR, "_update_tmp")
        if not _is_dir_writable(APP_DIR):
            tmp_root = os.path.join(get_effective_temp_dir(), f"ce_update_tmp_{pid}")
        if os.path.isdir(tmp_root):
            shutil.rmtree(tmp_root, ignore_errors=True)
        extract_dir = os.path.join(tmp_root, "extracted")
        os.makedirs(extract_dir, exist_ok=True)
        with zipfile.ZipFile(dl_path, "r") as zf:
            zf.extractall(extract_dir)

        src_dir = extract_dir
        if not os.path.isfile(os.path.join(src_dir, "CloudExplorer.exe")):
            for child in os.listdir(extract_dir):
                cand = os.path.join(extract_dir, child)
                if os.path.isdir(cand) and os.path.isfile(os.path.join(cand, "CloudExplorer.exe")):
                    src_dir = cand
                    break

        bat_path = os.path.join(tempfile.gettempdir(), f"ce_selfupdate_{pid}.cmd")
        exe_target = sys.executable if getattr(sys, "frozen", False) else os.path.join(APP_DIR, "CloudExplorer.exe")
        lines = [
            "@echo off",
            "chcp 65001 >nul",
            "setlocal",
            f'set "PID={pid}"',
            f'set "SRC={src_dir}"',
            f'set "DST={APP_DIR}"',
            f'set "EXE={exe_target}"',
            f'set "TMPDIR={tmp_root}"',
            f'set "DLZIP={dl_path}"',
            "set /a TRIES=0",
            ":waitloop",
            'tasklist /FI "PID eq %PID%" 2>nul | find /I "%PID%" >nul',
            "if not errorlevel 1 (",
            "  set /a TRIES+=1",
            "  if %TRIES% GEQ 30 goto do_copy",
            "  timeout /t 1 /nobreak >nul",
            "  goto waitloop",
            ")",
            ":do_copy",
            'if exist "%SRC%\\_internal" robocopy "%SRC%\\_internal" "%DST%\\_internal" /MIR /R:5 /W:1 >nul',
            'robocopy "%SRC%" "%DST%" /E /XD _internal _update_tmp /XF rclone.dat rclone.tmp debug.log /R:5 /W:1 >nul',
            'if exist "%TMPDIR%" rmdir /S /Q "%TMPDIR%" >nul 2>&1',
            'if exist "%DLZIP%" del /f /q "%DLZIP%" >nul 2>&1',
            "timeout /t 1 /nobreak >nul",
            'start "" "%EXE%"',
            '(goto) 2>nul & del "%~f0"',
            "",
        ]
        with open(bat_path, "w", encoding="utf-8") as bf:
            bf.write("\r\n".join(lines))
        return {"kind": "portable", "dl_path": dl_path, "bat_path": bat_path, "tmp_root": tmp_root}

    return {"kind": "setup", "dl_path": dl_path}


def cleanup_prepared_update(prepared):
    import shutil
    if not prepared:
        return
    for key in ("bat_path", "dl_path"):
        p = prepared.get(key)
        if p and os.path.isfile(p):
            try:
                os.remove(p)
            except Exception:
                pass
    tmp_root = prepared.get("tmp_root")
    if tmp_root and os.path.isdir(tmp_root):
        shutil.rmtree(tmp_root, ignore_errors=True)


def launch_app_update(prepared):
    """Запускает подготовленное обновление (UAC runas для установщика, .cmd для портативной)."""
    if not prepared:
        raise ValueError("No update prepared")
    kind = prepared.get("kind")
    if kind == "portable":
        bat_path = prepared["bat_path"]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        subprocess.Popen(["cmd.exe", "/c", bat_path], close_fds=True, creationflags=flags)
        return

    dl_path = prepared["dl_path"]
    pid = os.getpid()
    params = subprocess.list2cmdline(["--silent", f"--dir={APP_DIR}", f"--pid={pid}"])
    rc = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        dl_path,
        params,
        os.path.dirname(dl_path),
        1,
    )
    if int(rc) <= 32:
        raise OSError(f"{_('Требуются права администратора для установки обновления')} (код: {int(rc)})")


def download_and_launch_app_update(asset_url, asset_name):
    """Скачивает и сразу запускает обновление Cloud Explorer."""
    prepared = download_app_update(asset_url, asset_name)
    launch_app_update(prepared)


def _load_cfg():
    cfg = configparser.ConfigParser()
    cfg.optionxform = str

    if not os.path.exists(CONF_PATH):
        with open(CONF_PATH, "w", encoding="utf-8"):
            pass

    try:
        cfg.read(CONF_PATH, encoding="utf-8")
    except Exception:
        pass
    return cfg


def _save_cfg(cfg):
    with open(CONF_PATH, "w", encoding="utf-8") as f:
        cfg.write(f)
    save_config_now()


def get_remote_order():
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return []

    raw = cfg.get(APP_SECTION, ORDER_KEY, fallback="").strip()
    if not raw:
        return []

    return [x.strip() for x in raw.split(",") if x.strip()]


def save_remote_order(order):
    cfg = _load_cfg()

    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)

    clean = []
    for item in order:
        name = item.strip().rstrip(":")
        if name and name not in clean:
            clean.append(name)

    cfg.set(APP_SECTION, ORDER_KEY, ",".join(clean))
    _save_cfg(cfg)


def append_remote_to_order(name):
    order = get_remote_order()
    clean_name = name.strip().rstrip(":")
    if clean_name and clean_name not in order:
        order.append(clean_name)
        save_remote_order(order)


def remove_remote_from_order(name):
    clean_name = name.strip().rstrip(":")
    order = [x for x in get_remote_order() if x != clean_name]
    save_remote_order(order)


def sync_remote_order_with_existing(remotes):
    current = [r.strip().rstrip(":") for r in remotes if r.strip()]
    saved = get_remote_order()

    new_order = [x for x in saved if x in current]
    for name in current:
        if name not in new_order:
            new_order.append(name)

    save_remote_order(new_order)
    return [f"{x}:" for x in new_order]


def get_remote_type(remote_name):
    cfg = _load_cfg()
    section = remote_name.strip().rstrip(":")
    if cfg.has_section(section):
        return cfg.get(section, "type", fallback="").strip().lower()
    return ""


def get_system_language():
    try:
        lang = locale.getdefaultlocale()[0] or ""
    except Exception:
        lang = ""

    lang = (lang or "").lower()
    if lang.startswith("ru"):
        return "ru"
    if lang.startswith("tr"):
        return "tr"
    return "en"


def get_language_setting():
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return "system"

    value = cfg.get(APP_SECTION, LANG_KEY, fallback="system").strip().lower()
    if value not in ("system", "ru", "en", "tr"):
        return "system"
    return value


def save_language_setting(value):
    cfg = _load_cfg()

    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)

    if value not in ("system", "ru", "en", "tr"):
        value = "system"

    cfg.set(APP_SECTION, LANG_KEY, value)
    _save_cfg(cfg)


def get_current_language():
    setting = get_language_setting()
    if setting == "system":
        return get_system_language()
    return setting


def get_theme_setting():
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return "system"
    value = cfg.get(APP_SECTION, THEME_KEY, fallback="system").strip().lower()
    if value not in ("system", "light", "dark"):
        return "system"
    return value


def save_theme_setting(value):
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    if value not in ("system", "light", "dark"):
        value = "system"
    cfg.set(APP_SECTION, THEME_KEY, value)
    _save_cfg(cfg)


def get_auto_update_enabled():
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return True
    val = cfg.get(APP_SECTION, AUTO_UPDATE_KEY, fallback="1").strip().lower()
    return val not in ("0", "false", "no")


def save_auto_update_enabled(enabled):
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    cfg.set(APP_SECTION, AUTO_UPDATE_KEY, "1" if enabled else "0")
    _save_cfg(cfg)


def get_minimize_to_tray():
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return False
    val = cfg.get(APP_SECTION, MINIMIZE_TO_TRAY_KEY, fallback="0").strip().lower()
    return val in ("1", "true", "yes")


def save_minimize_to_tray(enabled):
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    cfg.set(APP_SECTION, MINIMIZE_TO_TRAY_KEY, "1" if enabled else "0")
    _save_cfg(cfg)


def get_license_accepted():
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return False
    val = cfg.get(APP_SECTION, LICENSE_ACCEPTED_KEY, fallback="0").strip().lower()
    return val in ("1", "true", "yes")


def save_license_accepted(accepted=True):
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    cfg.set(APP_SECTION, LICENSE_ACCEPTED_KEY, "1" if accepted else "0")
    _save_cfg(cfg)


def get_saved_mounts():
    """
    Возвращает сохранённые смонтированные точки:
    {remote_name: {"target": "G" | "C:\\Path", "subpath": ""}}.
    Поддерживает старый строковый формат {"rem": "G"}.
    """
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return {}
    raw = cfg.get(APP_SECTION, MOUNTED_DRIVES_KEY, fallback="").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            result = {}
            for k, v in data.items():
                key = str(k).strip().rstrip(":")
                if not key or not v:
                    continue
                if isinstance(v, dict):
                    tgt = str(v.get("target") or "").strip()
                    sub = str(v.get("subpath") or "").strip().strip("/\\")
                    if tgt:
                        if len(tgt.rstrip(":")) == 1 and tgt.rstrip(":").isalpha():
                            tgt = tgt.rstrip(":").upper()
                        result[key] = {"target": tgt, "subpath": sub}
                else:
                    tgt = str(v).strip()
                    if len(tgt.rstrip(":")) == 1 and tgt.rstrip(":").isalpha():
                        tgt = tgt.rstrip(":").upper()
                    result[key] = {"target": tgt, "subpath": ""}
            return result
    except Exception:
        pass
    return {}


def save_mount_entry(remote_name, target, subpath=""):
    mounts = get_saved_mounts()
    key = remote_name.strip().rstrip(":")
    tgt = str(target).strip()
    if len(tgt.rstrip(":")) == 1 and tgt.rstrip(":").isalpha():
        tgt = tgt.rstrip(":").upper()
    sub = str(subpath or "").strip().strip("/\\")
    mounts[key] = {"target": tgt, "subpath": sub}
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    cfg.set(APP_SECTION, MOUNTED_DRIVES_KEY, json.dumps(mounts, ensure_ascii=False))
    _save_cfg(cfg)


def remove_mount_entry(remote_name):
    mounts = get_saved_mounts()
    key = remote_name.strip().rstrip(":")
    if key in mounts:
        del mounts[key]
        cfg = _load_cfg()
        if not cfg.has_section(APP_SECTION):
            cfg.add_section(APP_SECTION)
        cfg.set(APP_SECTION, MOUNTED_DRIVES_KEY, json.dumps(mounts, ensure_ascii=False))
        _save_cfg(cfg)


def get_sort_settings():
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return 0, False
    try:
        col = int(cfg.get(APP_SECTION, SORT_COL_KEY, fallback="0").strip())
    except Exception:
        col = 0
    if col not in (0, 1, 2, 3):
        col = 0
    rev_raw = cfg.get(APP_SECTION, SORT_REV_KEY, fallback="0").strip().lower()
    return col, rev_raw in ("1", "true", "yes")


def save_sort_settings(col, reverse):
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    safe_col = int(col) if col in (0, 1, 2, 3) else 0
    cfg.set(APP_SECTION, SORT_COL_KEY, str(safe_col))
    cfg.set(APP_SECTION, SORT_REV_KEY, "1" if reverse else "0")
    _save_cfg(cfg)


def get_google_oauth_creds():
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return "", ""
    cid = cfg.get(APP_SECTION, GOOGLE_CLIENT_ID_KEY, fallback="").strip()
    csec = cfg.get(APP_SECTION, GOOGLE_CLIENT_SECRET_KEY, fallback="").strip()
    return cid, csec


def save_google_oauth_creds(client_id, client_secret):
    cid = (client_id or "").strip()
    csec = (client_secret or "").strip()
    if not cid or not csec:
        return
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    cfg.set(APP_SECTION, GOOGLE_CLIENT_ID_KEY, cid)
    cfg.set(APP_SECTION, GOOGLE_CLIENT_SECRET_KEY, csec)
    _save_cfg(cfg)


def get_logging_enabled():
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return False
    val = cfg.get(APP_SECTION, LOGGING_KEY, fallback="0").strip().lower()
    return val in ("1", "true", "yes")


def save_logging_enabled(enabled):
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    cfg.set(APP_SECTION, LOGGING_KEY, "1" if enabled else "0")
    _save_cfg(cfg)
    try:
        import logger
        logger.set_logging_enabled(bool(enabled))
    except Exception:
        pass


def get_rclone_channel():
    return _get_rclone_channel_raw()


def save_rclone_channel(channel):
    value = (channel or "stable").strip().lower()
    if value not in ("stable", "beta"):
        value = "stable"
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    cfg.set(APP_SECTION, RCLONE_CHANNEL_KEY, value)
    _save_cfg(cfg)


def get_rclone_channel_display_items():
    return [_("Релизная (стабильная)"), _("Бета (тестовая)")]


def get_transfer_settings():
    """Возвращает настройки передачи файлов, VFS-кэша и специфических параметров облаков."""
    cfg = _load_cfg()
    defaults = {
        "bwlimit": "",
        "transfers": 4,
        "vfs_cache_mode": "full",
        "vfs_cache_max_size": "off",
        "yandex_upload_wait": "5s",
        "drive_export_formats": "docx,xlsx,pptx,svg",
    }
    if not cfg.has_section(APP_SECTION):
        return defaults
    bw = cfg.get(APP_SECTION, BWLIMIT_KEY, fallback="").strip()
    if bw.lower() in ("off", "0", "none"):
        bw = ""
    try:
        tr_cnt = int(cfg.get(APP_SECTION, TRANSFERS_KEY, fallback="4").strip())
    except Exception:
        tr_cnt = 4
    tr_cnt = max(1, min(16, tr_cnt))
    vfs_mode = cfg.get(APP_SECTION, VFS_CACHE_MODE_KEY, fallback="full").strip().lower()
    if vfs_mode not in ("off", "minimal", "writes", "full"):
        vfs_mode = "full"
    vfs_max = cfg.get(APP_SECTION, VFS_CACHE_MAX_SIZE_KEY, fallback="off").strip() or "off"
    y_wait = cfg.get(APP_SECTION, YANDEX_UPLOAD_WAIT_KEY, fallback="5s").strip() or "5s"
    exp_fmt = cfg.get(APP_SECTION, DRIVE_EXPORT_FORMATS_KEY, fallback="docx,xlsx,pptx,svg").strip() or "docx,xlsx,pptx,svg"
    return {
        "bwlimit": bw,
        "transfers": tr_cnt,
        "vfs_cache_mode": vfs_mode,
        "vfs_cache_max_size": vfs_max,
        "yandex_upload_wait": y_wait,
        "drive_export_formats": exp_fmt,
    }


def save_transfer_settings(data):
    """Сохраняет настройки передачи файлов, VFS-кэша и экспорта Google Документов."""
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    bw = (data.get("bwlimit") or "").strip()
    if bw.lower() in ("off", "0", "none"):
        bw = ""
    try:
        tr_cnt = max(1, min(16, int(data.get("transfers", 4))))
    except Exception:
        tr_cnt = 4
    vfs_mode = (data.get("vfs_cache_mode") or "full").strip().lower()
    if vfs_mode not in ("off", "minimal", "writes", "full"):
        vfs_mode = "full"
    vfs_max = (data.get("vfs_cache_max_size") or "off").strip() or "off"
    y_wait = (data.get("yandex_upload_wait") or "5s").strip() or "5s"
    exp_fmt = (data.get("drive_export_formats") or "docx,xlsx,pptx,svg").strip() or "docx,xlsx,pptx,svg"

    cfg.set(APP_SECTION, BWLIMIT_KEY, bw)
    cfg.set(APP_SECTION, TRANSFERS_KEY, str(tr_cnt))
    cfg.set(APP_SECTION, VFS_CACHE_MODE_KEY, vfs_mode)
    cfg.set(APP_SECTION, VFS_CACHE_MAX_SIZE_KEY, vfs_max)
    cfg.set(APP_SECTION, YANDEX_UPLOAD_WAIT_KEY, y_wait)
    cfg.set(APP_SECTION, DRIVE_EXPORT_FORMATS_KEY, exp_fmt)
    _save_cfg(cfg)


def get_global_transfer_flags(remote_types=None):
    """Формирует общие флаги rclone для операций передачи (потоки, скорость, Яндекс/Google)."""
    st = get_transfer_settings()
    flags = ["--transfers", str(st["transfers"])]
    if st["bwlimit"]:
        flags.extend(["--bwlimit", st["bwlimit"]])
    rtypes = {str(x).strip().lower() for x in (remote_types or []) if x}
    if "yandex" in rtypes:
        if st["yandex_upload_wait"] and st["yandex_upload_wait"] != "0s":
            flags.extend(["--yandex-upload-wait", st["yandex_upload_wait"]])
        flags.extend(["--timeout", "30m"])
    if "drive" in rtypes and st["drive_export_formats"]:
        flags.extend(["--drive-export-formats", st["drive_export_formats"]])
    return flags


def get_custom_temp_dir():
    """Возвращает заданную пользователем папку для временных файлов (или пустую строку для системной)."""
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        return ""
    return cfg.get(APP_SECTION, TEMP_DIR_KEY, fallback="").strip()


def save_custom_temp_dir(path):
    """Сохраняет путь к папке временных файлов (пустая строка — использовать системную %TEMP%)."""
    clean = (path or "").strip()
    if clean:
        clean = os.path.abspath(clean)
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    cfg.set(APP_SECTION, TEMP_DIR_KEY, clean)
    _save_cfg(cfg)


def get_effective_temp_dir():
    """Возвращает рабочую папку для временных файлов: пользовательскую (если задана и доступна) или системную."""
    custom = get_custom_temp_dir()
    if custom:
        try:
            os.makedirs(custom, exist_ok=True)
            if os.path.isdir(custom) and _is_dir_writable(custom):
                return custom
        except Exception:
            pass
    return tempfile.gettempdir()


def get_mount_rclone_flags(remote_type=None):
    """Формирует флаги VFS-кэша, скорости и бэкенда для команды rclone mount."""
    st = get_transfer_settings()
    flags = ["--vfs-cache-mode", st["vfs_cache_mode"]]
    if st["vfs_cache_mode"] != "off":
        custom_temp = get_custom_temp_dir()
        if custom_temp:
            vfs_dir = os.path.join(get_effective_temp_dir(), "rclone_vfs_cache")
            try:
                os.makedirs(vfs_dir, exist_ok=True)
                flags.extend(["--cache-dir", vfs_dir])
            except Exception:
                pass
        if st["vfs_cache_max_size"] and st["vfs_cache_max_size"].lower() != "off":
            flags.extend(["--vfs-cache-max-size", st["vfs_cache_max_size"]])
    if st["bwlimit"]:
        flags.extend(["--bwlimit", st["bwlimit"]])
    rtype = (remote_type or "").strip().lower()
    if rtype == "yandex":
        if st["yandex_upload_wait"] and st["yandex_upload_wait"] != "0s":
            flags.extend(["--yandex-upload-wait", st["yandex_upload_wait"]])
        flags.extend(["--timeout", "30m"])
    if rtype == "drive" and st["drive_export_formats"]:
        flags.extend(["--drive-export-formats", st["drive_export_formats"]])
    return flags


DEFAULT_HOTKEYS = {
    "minimize_tray": "Ctrl+M",
    "refresh": "F5",
    "search": "Ctrl+F",
    "mkdir": "Ctrl+Shift+N",
    "download": "Ctrl+D",
    "copy": "Ctrl+C",
    "cut": "Ctrl+X",
    "paste": "Ctrl+V",
    "rename": "F2",
    "delete": "Delete",
    "delete_permanent": "Shift+Delete",
    "link": "Ctrl+L",
    "props": "Alt+Enter",
    "sort_name": "Ctrl+Shift+1",
    "sort_size": "Ctrl+Shift+2",
    "sort_type": "Ctrl+Shift+3",
    "sort_date": "Ctrl+Shift+4",
    "sort_order": "Ctrl+Shift+5",
    "q_total": "Ctrl+1",
    "q_used": "Ctrl+2",
    "q_free": "Ctrl+3",
    "transfers": "Ctrl+4",
    "help": "F1",
}


def get_hotkey_actions_meta():
    return [
        ("minimize_tray", _("Свернуть или показать окно (трей)")),
        ("refresh", _("Обновить")),
        ("search", _("Поиск")),
        ("mkdir", _("Создать папку")),
        ("download", _("Скачать")),
        ("copy", _("Копировать")),
        ("cut", _("Вырезать")),
        ("paste", _("Вставить")),
        ("rename", _("Переименовать")),
        ("delete", _("Удалить")),
        ("delete_permanent", _("Удалить навсегда (мимо корзины)")),
        ("link", _("Копировать публичную ссылку")),
        ("props", _("Свойства")),
        ("sort_name", _("Сортировка по имени")),
        ("sort_size", _("Сортировка по размеру")),
        ("sort_type", _("Сортировка по типу")),
        ("sort_date", _("Сортировка по дате изменения")),
        ("sort_order", _("Изменить порядок сортировки")),
        ("q_total", _("Озвучить общий объём")),
        ("q_used", _("Озвучить занятое место")),
        ("q_free", _("Озвучить свободное место")),
        ("transfers", _("Показать окна передач")),
        ("help", _("Справка")),
    ]


def get_hotkeys():
    cfg = _load_cfg()
    result = dict(DEFAULT_HOTKEYS)
    if cfg.has_section(APP_SECTION):
        raw = cfg.get(APP_SECTION, HOTKEYS_KEY, fallback="").strip()
        if raw:
            try:
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    for k, v in loaded.items():
                        if k in result and isinstance(v, str):
                            result[k] = v.strip()
            except Exception:
                pass
    return result


def save_hotkeys(mapping):
    cfg = _load_cfg()
    if not cfg.has_section(APP_SECTION):
        cfg.add_section(APP_SECTION)
    clean = {k: str(mapping.get(k, DEFAULT_HOTKEYS[k])).strip() for k in DEFAULT_HOTKEYS}
    cfg.set(APP_SECTION, HOTKEYS_KEY, json.dumps(clean, ensure_ascii=False))
    _save_cfg(cfg)


_KEY_NAME_TO_WX = {
    "ENTER": wx.WXK_RETURN,
    "RETURN": wx.WXK_RETURN,
    "DELETE": wx.WXK_DELETE,
    "DEL": wx.WXK_DELETE,
    "BACKSPACE": wx.WXK_BACK,
    "TAB": wx.WXK_TAB,
    "SPACE": wx.WXK_SPACE,
    "ESC": wx.WXK_ESCAPE,
    "ESCAPE": wx.WXK_ESCAPE,
    "INSERT": wx.WXK_INSERT,
    "HOME": wx.WXK_HOME,
    "END": wx.WXK_END,
    "PAGEUP": wx.WXK_PAGEUP,
    "PAGEDOWN": wx.WXK_PAGEDOWN,
    "UP": wx.WXK_UP,
    "DOWN": wx.WXK_DOWN,
    "LEFT": wx.WXK_LEFT,
    "RIGHT": wx.WXK_RIGHT,
}
for _fn in range(1, 13):
    _KEY_NAME_TO_WX[f"F{_fn}"] = getattr(wx, f"WXK_F{_fn}")

_WX_TO_KEY_NAME = {v: k.title() if len(k) > 2 else k for k, v in _KEY_NAME_TO_WX.items()}
_WX_TO_KEY_NAME[wx.WXK_RETURN] = "Enter"
_WX_TO_KEY_NAME[wx.WXK_DELETE] = "Delete"
_WX_TO_KEY_NAME[wx.WXK_BACK] = "Backspace"
_WX_TO_KEY_NAME[wx.WXK_SPACE] = "Space"
for _fn in range(1, 13):
    _WX_TO_KEY_NAME[getattr(wx, f"WXK_F{_fn}")] = f"F{_fn}"


def parse_hotkey_str(hk_str):
    """Преобразует 'Ctrl+Shift+N' в (wx_flags, wx_keycode) или None."""
    text = (hk_str or "").strip()
    if not text:
        return None
    parts = [p.strip() for p in text.split("+") if p.strip()]
    if not parts:
        return None

    flags = 0
    key_token = parts[-1].upper()
    for mod in parts[:-1]:
        m = mod.upper()
        if m in ("CTRL", "CONTROL"):
            flags |= wx.ACCEL_CTRL
        elif m == "ALT":
            flags |= wx.ACCEL_ALT
        elif m == "SHIFT":
            flags |= wx.ACCEL_SHIFT

    if flags == 0:
        flags = wx.ACCEL_NORMAL

    if key_token in _KEY_NAME_TO_WX:
        return flags, _KEY_NAME_TO_WX[key_token]
    if len(key_token) == 1:
        return flags, ord(key_token)
    return None


_KEY_NAME_TO_VK = {
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "BACKSPACE": 0x08,
    "TAB": 0x09,
    "SPACE": 0x20,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "INSERT": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
}
for _fn in range(1, 13):
    _KEY_NAME_TO_VK[f"F{_fn}"] = 0x70 + (_fn - 1)


def parse_win_hotkey(hk_str):
    """Преобразует 'Ctrl+M' в (wx_mod_flags, win_vk) для RegisterHotKey или None."""
    text = (hk_str or "").strip()
    if not text:
        return None
    parts = [p.strip() for p in text.split("+") if p.strip()]
    if not parts:
        return None

    mods = 0
    key_token = parts[-1].upper()
    for mod in parts[:-1]:
        m = mod.upper()
        if m in ("CTRL", "CONTROL"):
            mods |= wx.MOD_CONTROL
        elif m == "ALT":
            mods |= wx.MOD_ALT
        elif m == "SHIFT":
            mods |= wx.MOD_SHIFT

    if key_token in _KEY_NAME_TO_VK:
        return mods, _KEY_NAME_TO_VK[key_token]
    if len(key_token) == 1:
        return mods, ord(key_token)
    return None


def format_key_event(e):
    """Форматирует wx.KeyEvent в строку вида 'Ctrl+Shift+H' или None для служебных клавиш."""
    key = e.GetKeyCode()
    if key in (wx.WXK_NONE, wx.WXK_SHIFT, wx.WXK_CONTROL, wx.WXK_ALT, wx.WXK_RAW_CONTROL, wx.WXK_WINDOWS_LEFT, wx.WXK_WINDOWS_RIGHT):
        return None

    parts = []
    if e.ControlDown():
        parts.append("Ctrl")
    if e.AltDown():
        parts.append("Alt")
    if e.ShiftDown():
        parts.append("Shift")

    if key in _WX_TO_KEY_NAME:
        parts.append(_WX_TO_KEY_NAME[key])
    elif 32 < key < 127:
        parts.append(chr(key).upper())
    else:
        return None

    return "+".join(parts)


def is_system_dark_mode():
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 0
    except Exception:
        return False


def get_effective_theme():
    setting = get_theme_setting()
    if setting == "system":
        return "dark" if is_system_dark_mode() else "light"
    return setting


def _set_windows_dark_titlebar(win, dark):
    if os.name != "nt":
        return
    try:
        hwnd = win.GetHandle()
        if not hwnd:
            return
        val = ctypes.c_int(1 if dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win11 / Win10 2004+), fallback 19
        for attr in (20, 19):
            res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
            )
            if res == 0:
                break
    except Exception:
        pass


def apply_theme(win, theme=None):
    if not win:
        return
    mode = theme or get_effective_theme()
    if mode == "dark":
        bg = wx.Colour(32, 32, 36)
        ctrl_bg = wx.Colour(44, 44, 50)
        fg = wx.Colour(240, 240, 244)
        _set_windows_dark_titlebar(win, True)
    else:
        bg = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)
        ctrl_bg = wx.SystemSettings.GetColour(wx.SYS_COLOUR_LISTBOX)
        fg = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT)
        _set_windows_dark_titlebar(win, False)

    def _walk(w):
        try:
            if isinstance(w, (wx.ListCtrl, wx.ListBox, wx.TextCtrl, wx.TreeCtrl)):
                w.SetBackgroundColour(ctrl_bg)
                w.SetForegroundColour(fg)
            elif isinstance(w, (wx.Choice, wx.ComboBox, wx.Button)):
                w.SetBackgroundColour(ctrl_bg if mode == "dark" else wx.NullColour)
                w.SetForegroundColour(fg if mode == "dark" else wx.NullColour)
            else:
                w.SetBackgroundColour(bg)
                w.SetForegroundColour(fg)
        except Exception:
            pass
        for child in w.GetChildren():
            _walk(child)

    _walk(win)
    try:
        win.Refresh()
    except Exception:
        pass


def _autostart_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    script = os.path.join(APP_DIR, "cloud_explorer.py")
    return f'"{sys.executable}" "{script}"'


def get_autostart_enabled():
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
        ) as key:
            winreg.QueryValueEx(key, "CloudExplorer")
            return True
    except OSError:
        return False


def set_autostart_enabled(enabled):
    if os.name != "nt":
        return
    import winreg
    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, "CloudExplorer", 0, winreg.REG_SZ, _autostart_command())
        else:
            try:
                winreg.DeleteValue(key, "CloudExplorer")
            except FileNotFoundError:
                pass


def sanitize_remote_name(raw):
    clean = re.sub(r'[:/\\*?"<>|\s]+', "_", (raw or "").strip())
    clean = clean.strip("_.")
    if not clean or clean.startswith("-"):
        clean = "cloud"
    return clean


def build_auto_remote_name(backend_type, login_or_email="", existing_names=None):
    existing = set(existing_names or [])
    base_backend = sanitize_remote_name(backend_type)
    login_part = (login_or_email or "").strip()
    if "@" in login_part:
        login_part = login_part.split("@", 1)[0]
    login_clean = sanitize_remote_name(login_part) if login_part else ""

    if login_clean and login_clean != "cloud":
        candidate = f"{base_backend}_{login_clean}"
    else:
        candidate = base_backend

    if candidate not in existing:
        return candidate
    idx = 2
    while f"{candidate}_{idx}" in existing:
        idx += 1
    return f"{candidate}_{idx}"


def _parse_po(po_path):
    messages = {}
    msgid = None
    msgstr = None
    section = None
    fuzzy = False

    def flush():
        nonlocal msgid, msgstr, section, fuzzy
        if msgid is not None and msgstr is not None and not fuzzy:
            messages[msgid] = msgstr
        msgid = None
        msgstr = None
        section = None
        fuzzy = False

    with open(po_path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\n")

            if line.startswith("#,") and "fuzzy" in line:
                fuzzy = True
                continue

            if line.startswith("#"):
                continue

            if not line.strip():
                flush()
                continue

            if line.startswith("msgid "):
                if msgid is not None:
                    flush()
                section = "msgid"
                msgid = ast.literal_eval(line[5:].strip())
                msgstr = ""
                continue

            if line.startswith("msgstr "):
                section = "msgstr"
                msgstr = ast.literal_eval(line[6:].strip())
                continue

            if line.startswith('"'):
                text = ast.literal_eval(line.strip())
                if section == "msgid":
                    msgid = (msgid or "") + text
                elif section == "msgstr":
                    msgstr = (msgstr or "") + text

    flush()
    return messages


def _compile_messages_to_mo(messages, mo_path):
    keys = sorted(messages.keys())

    ids = b""
    strs = b""
    offsets_ids = []
    offsets_strs = []

    for k in keys:
        kb = k.encode("utf-8")
        vb = messages[k].encode("utf-8")
        offsets_ids.append((len(kb), len(ids)))
        offsets_strs.append((len(vb), len(strs)))
        ids += kb + b"\0"
        strs += vb + b"\0"

    keystart = 7 * 4
    orig_table_offset = keystart
    trans_table_offset = orig_table_offset + len(keys) * 8
    ids_offset = trans_table_offset + len(keys) * 8
    strs_offset = ids_offset + len(ids)

    os.makedirs(os.path.dirname(mo_path), exist_ok=True)

    with open(mo_path, "wb") as f:
        f.write(struct.pack("Iiiiiii", 0x950412de, 0, len(keys), orig_table_offset, trans_table_offset, 0, 0))

        for length, offset in offsets_ids:
            f.write(struct.pack("ii", length, ids_offset + offset))

        for length, offset in offsets_strs:
            f.write(struct.pack("ii", length, strs_offset + offset))

        f.write(ids)
        f.write(strs)


def _ensure_mo_for_language(lang):
    po_path = os.path.join(LOCALE_DIR, lang, "LC_MESSAGES", f"{DOMAIN}.po")
    mo_path = os.path.join(LOCALE_DIR, lang, "LC_MESSAGES", f"{DOMAIN}.mo")

    if not os.path.exists(po_path):
        return

    need_compile = False
    if not os.path.exists(mo_path):
        need_compile = True
    else:
        try:
            need_compile = (os.path.getmtime(po_path) - os.path.getmtime(mo_path)) > 2.0
        except Exception:
            need_compile = False

    if need_compile and _is_dir_writable(os.path.dirname(mo_path)):
        messages = _parse_po(po_path)
        _compile_messages_to_mo(messages, mo_path)


_translator = None


def reload_translations():
    global _translator
    lang = get_current_language()

    try:
        _ensure_mo_for_language(lang)
    except Exception:
        pass

    try:
        _translator = gettext.translation(DOMAIN, LOCALE_DIR, languages=[lang], fallback=True)
    except Exception:
        _translator = gettext.NullTranslations()


def _(text):
    global _translator
    if _translator is None:
        reload_translations()
    try:
        return _translator.gettext(text)
    except Exception:
        return text


def get_language_display_items():
    return [
        _("Язык системы"),
        _("Русский"),
        _("English"),
        _("Türkçe"),
    ]


def get_theme_display_items():
    return [
        _("Системная"),
        _("Светлая"),
        _("Тёмная"),
    ]


class HotkeyCaptureDlg(wx.Dialog):
    """Диалог захвата новой комбинации клавиш."""

    def __init__(self, parent, action_label, current_hotkey):
        super().__init__(parent, title=_("Назначить клавишу"), size=(400, 200))
        self.hotkey_value = current_hotkey

        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(wx.StaticText(self, label=f"{action_label}\n{_('Нажмите нужную комбинацию клавиш:')}"), 0, wx.ALL, 12)

        self.display = wx.TextCtrl(self, value=current_hotkey, style=wx.TE_READONLY | wx.TE_CENTER)
        v.Add(self.display, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)

        h = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_ok = wx.Button(self, wx.ID_OK, _("ОК"))
        self.btn_clear = wx.Button(self, label=_("Очистить"))
        self.btn_cancel = wx.Button(self, wx.ID_CANCEL, _("Отмена"))
        h.Add(self.btn_ok, 1, wx.ALL, 5)
        h.Add(self.btn_clear, 1, wx.ALL, 5)
        h.Add(self.btn_cancel, 1, wx.ALL, 5)
        v.Add(h, 0, wx.ALIGN_CENTER | wx.ALL, 10)

        self.SetSizer(v)
        self.btn_clear.Bind(wx.EVT_BUTTON, self.on_clear)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)
        apply_theme(self)
        self.display.SetFocus()

    def on_clear(self, e):
        self.hotkey_value = ""
        self.display.SetValue("")

    def on_char_hook(self, e):
        key = e.GetKeyCode()
        if key == wx.WXK_ESCAPE and not e.ControlDown() and not e.AltDown() and not e.ShiftDown():
            self.EndModal(wx.ID_CANCEL)
            return
        if key == wx.WXK_RETURN and not e.ControlDown() and not e.AltDown() and not e.ShiftDown():
            self.EndModal(wx.ID_OK)
            return

        combo = format_key_event(e)
        if combo:
            self.hotkey_value = combo
            self.display.SetValue(combo)
            try:
                import accessible_helper
                accessible_helper.speak(combo)
            except Exception:
                pass


class LanguageSettingsDlg(wx.Dialog):
    def __init__(self, parent, winfsp_callback=None):
        super().__init__(parent, title=_("Настройки"), size=(560, 620), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)

        self.values = ["system", "ru", "en", "tr"]
        self.theme_values = ["system", "light", "dark"]
        self.rclone_channel_values = ["stable", "beta"]
        self.winfsp_callback = winfsp_callback
        self.hotkeys_map = get_hotkeys()
        self.hotkey_meta = get_hotkey_actions_meta()

        main_v = wx.BoxSizer(wx.VERTICAL)
        self.notebook = wx.Notebook(self)

        # --- Вкладка 1: Основные ---
        p_gen = wx.Panel(self.notebook)
        v = wx.BoxSizer(wx.VERTICAL)

        v.Add(wx.StaticText(p_gen, label=_("Язык:")), 0, wx.LEFT | wx.TOP, 10)
        self.combo = wx.ComboBox(
            p_gen,
            choices=get_language_display_items(),
            style=wx.CB_READONLY
        )
        current = get_language_setting()
        if current not in self.values:
            current = "system"
        self.combo.SetSelection(self.values.index(current))
        v.Add(self.combo, 0, wx.EXPAND | wx.ALL, 8)

        v.Add(wx.StaticText(p_gen, label=_("Тема:")), 0, wx.LEFT | wx.TOP, 6)
        self.theme_combo = wx.ComboBox(
            p_gen,
            choices=get_theme_display_items(),
            style=wx.CB_READONLY
        )
        cur_theme = get_theme_setting()
        if cur_theme not in self.theme_values:
            cur_theme = "system"
        self.theme_combo.SetSelection(self.theme_values.index(cur_theme))
        v.Add(self.theme_combo, 0, wx.EXPAND | wx.ALL, 8)

        v.Add(wx.StaticText(p_gen, label=_("Ветка обновлений rclone:")), 0, wx.LEFT | wx.TOP, 6)
        self.rclone_channel_combo = wx.ComboBox(
            p_gen,
            choices=get_rclone_channel_display_items(),
            style=wx.CB_READONLY
        )
        cur_channel = get_rclone_channel()
        if cur_channel not in self.rclone_channel_values:
            cur_channel = "stable"
        self.rclone_channel_combo.SetSelection(self.rclone_channel_values.index(cur_channel))
        v.Add(self.rclone_channel_combo, 0, wx.EXPAND | wx.ALL, 8)

        self.chk_autostart = wx.CheckBox(p_gen, label=_("Запускать вместе с Windows"))
        self.chk_autostart.SetValue(get_autostart_enabled())
        v.Add(self.chk_autostart, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)

        self.chk_tray = wx.CheckBox(p_gen, label=_("Сворачивать в системный трей"))
        self.chk_tray.SetValue(get_minimize_to_tray())
        v.Add(self.chk_tray, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)

        self.chk_auto_update = wx.CheckBox(p_gen, label=_("Автоматически проверять обновления"))
        self.chk_auto_update.SetValue(get_auto_update_enabled())
        v.Add(self.chk_auto_update, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)

        self.chk_logging = wx.CheckBox(p_gen, label=_("Вести журнал работы (debug.log)"))
        self.chk_logging.SetValue(get_logging_enabled())
        v.Add(self.chk_logging, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)

        h_tools = wx.BoxSizer(wx.HORIZONTAL)
        if callable(self.winfsp_callback):
            self.btn_winfsp = wx.Button(p_gen, label=_("Драйвер WinFsp (установить / удалить)..."))
            self.btn_winfsp.Bind(wx.EVT_BUTTON, lambda e: self.winfsp_callback())
            h_tools.Add(self.btn_winfsp, 1, wx.RIGHT, 6)
        self.btn_open_logs = wx.Button(p_gen, label=_("Открыть папку логов"))
        self.btn_open_logs.Bind(wx.EVT_BUTTON, self.on_open_logs)
        h_tools.Add(self.btn_open_logs, 0)
        v.Add(h_tools, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 12)

        p_gen.SetSizer(v)
        self.notebook.AddPage(p_gen, _("Основные"))

        # --- Вкладка 2: Горячие клавиши ---
        p_hk = wx.Panel(self.notebook)
        vh = wx.BoxSizer(wx.VERTICAL)

        self.hk_list = wx.ListCtrl(p_hk, style=wx.LC_REPORT | wx.SUNKEN_BORDER | wx.LC_SINGLE_SEL)
        self.hk_list.InsertColumn(0, _("Действие"), width=300)
        self.hk_list.InsertColumn(1, _("Клавиша"), width=160)
        vh.Add(self.hk_list, 1, wx.EXPAND | wx.ALL, 8)

        hh = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_hk_edit = wx.Button(p_hk, label=_("Изменить..."))
        self.btn_hk_reset = wx.Button(p_hk, label=_("Сбросить по умолчанию"))
        hh.Add(self.btn_hk_edit, 1, wx.ALL, 4)
        hh.Add(self.btn_hk_reset, 1, wx.ALL, 4)
        vh.Add(hh, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        p_hk.SetSizer(vh)
        self.notebook.AddPage(p_hk, _("Горячие клавиши"))

        self._populate_hotkeys()
        self.hk_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_edit_hotkey)
        self.btn_hk_edit.Bind(wx.EVT_BUTTON, self.on_edit_hotkey)
        self.btn_hk_reset.Bind(wx.EVT_BUTTON, self.on_reset_hotkeys)

        # --- Вкладка 3: Передача и диски ---
        p_xfer = wx.Panel(self.notebook)
        vx = wx.BoxSizer(wx.VERTICAL)
        xfer = get_transfer_settings()

        vx.Add(wx.StaticText(p_xfer, label=_("Ограничение скорости (например 5M или пусто — без ограничений):")), 0, wx.LEFT | wx.TOP, 10)
        self.bw_choices_values = ["", "1M", "2M", "5M", "10M", "25M", "50M"]
        bw_choices_labels = [_("Без ограничений"), "1M", "2M", "5M", "10M", "25M", "50M"]
        self.bw_combo = wx.ComboBox(p_xfer, choices=bw_choices_labels, style=wx.CB_DROPDOWN)
        if not xfer["bwlimit"]:
            self.bw_combo.SetSelection(0)
        elif xfer["bwlimit"] in self.bw_choices_values:
            self.bw_combo.SetSelection(self.bw_choices_values.index(xfer["bwlimit"]))
        else:
            self.bw_combo.SetValue(xfer["bwlimit"])
        vx.Add(self.bw_combo, 0, wx.EXPAND | wx.ALL, 8)

        vx.Add(wx.StaticText(p_xfer, label=_("Одновременных потоков передачи (1–16):")), 0, wx.LEFT | wx.TOP, 6)
        self.spin_transfers = wx.SpinCtrl(p_xfer, min=1, max=16, initial=xfer["transfers"])
        vx.Add(self.spin_transfers, 0, wx.EXPAND | wx.ALL, 8)

        vx.Add(wx.StaticText(p_xfer, label=_("Режим кэша VFS при монтировании:")), 0, wx.LEFT | wx.TOP, 6)
        self.vfs_mode_values = ["full", "writes", "minimal", "off"]
        vfs_mode_labels = [
            _("Полный кэш (full, рекомендуется)"),
            _("Кэш записи (writes)"),
            _("Минимальный (minimal)"),
            _("Отключён (off)"),
        ]
        self.vfs_mode_combo = wx.ComboBox(p_xfer, choices=vfs_mode_labels, style=wx.CB_READONLY)
        cur_vfs = xfer["vfs_cache_mode"] if xfer["vfs_cache_mode"] in self.vfs_mode_values else "full"
        self.vfs_mode_combo.SetSelection(self.vfs_mode_values.index(cur_vfs))
        vx.Add(self.vfs_mode_combo, 0, wx.EXPAND | wx.ALL, 8)

        vx.Add(wx.StaticText(p_xfer, label=_("Максимальный размер кэша VFS:")), 0, wx.LEFT | wx.TOP, 6)
        self.vfs_max_values = ["off", "1G", "2G", "5G", "10G", "20G"]
        vfs_max_labels = [_("Без ограничений"), "1G", "2G", "5G", "10G", "20G"]
        self.vfs_max_combo = wx.ComboBox(p_xfer, choices=vfs_max_labels, style=wx.CB_DROPDOWN)
        if xfer["vfs_cache_max_size"] == "off":
            self.vfs_max_combo.SetSelection(0)
        elif xfer["vfs_cache_max_size"] in self.vfs_max_values:
            self.vfs_max_combo.SetSelection(self.vfs_max_values.index(xfer["vfs_cache_max_size"]))
        else:
            self.vfs_max_combo.SetValue(xfer["vfs_cache_max_size"])
        vx.Add(self.vfs_max_combo, 0, wx.EXPAND | wx.ALL, 8)

        vx.Add(wx.StaticText(p_xfer, label=_("Пауза после загрузки на Яндекс.Диск (защита от 500):")), 0, wx.LEFT | wx.TOP, 6)
        self.yandex_wait_values = ["5s", "3s", "10s", "0s"]
        yandex_wait_labels = ["5s (" + _("Рекомендуется") + ")", "3s", "10s", "0s (" + _("Отключена") + ")"]
        self.yandex_wait_combo = wx.ComboBox(p_xfer, choices=yandex_wait_labels, style=wx.CB_READONLY)
        cur_yw = xfer["yandex_upload_wait"] if xfer["yandex_upload_wait"] in self.yandex_wait_values else "5s"
        self.yandex_wait_combo.SetSelection(self.yandex_wait_values.index(cur_yw))
        vx.Add(self.yandex_wait_combo, 0, wx.EXPAND | wx.ALL, 8)

        vx.Add(wx.StaticText(p_xfer, label=_("Формат экспорта Google Документов:")), 0, wx.LEFT | wx.TOP, 6)
        self.drive_fmt_values = ["docx,xlsx,pptx,svg", "pdf", "odt,ods,odp", "txt,html,csv"]
        drive_fmt_labels = [
            "Microsoft Office (docx,xlsx,pptx,svg)",
            "PDF (pdf)",
            "OpenDocument (odt,ods,odp)",
            "Text / HTML / CSV (txt,html,csv)",
        ]
        self.drive_fmt_combo = wx.ComboBox(p_xfer, choices=drive_fmt_labels, style=wx.CB_READONLY)
        cur_df = xfer["drive_export_formats"] if xfer["drive_export_formats"] in self.drive_fmt_values else self.drive_fmt_values[0]
        self.drive_fmt_combo.SetSelection(self.drive_fmt_values.index(cur_df))
        vx.Add(self.drive_fmt_combo, 0, wx.EXPAND | wx.ALL, 8)

        vx.Add(
            wx.StaticText(
                p_xfer,
                label=_("Папка для временных файлов и кэша дисков (пусто — системная):"),
            ),
            0,
            wx.LEFT | wx.TOP,
            6,
        )
        h_tmp = wx.BoxSizer(wx.HORIZONTAL)
        self.txt_temp_dir = wx.TextCtrl(p_xfer, value=get_custom_temp_dir())
        self.btn_temp_browse = wx.Button(p_xfer, label=_("Обзор..."))
        self.btn_temp_reset = wx.Button(p_xfer, label=_("Системная"))
        h_tmp.Add(self.txt_temp_dir, 1, wx.RIGHT, 6)
        h_tmp.Add(self.btn_temp_browse, 0, wx.RIGHT, 6)
        h_tmp.Add(self.btn_temp_reset, 0)
        vx.Add(h_tmp, 0, wx.EXPAND | wx.ALL, 8)

        self.btn_temp_browse.Bind(wx.EVT_BUTTON, self._on_browse_temp)
        self.btn_temp_reset.Bind(wx.EVT_BUTTON, lambda e: self.txt_temp_dir.SetValue(""))

        p_xfer.SetSizer(vx)
        self.notebook.AddPage(p_xfer, _("Передача и диски"))

        main_v.Add(self.notebook, 1, wx.EXPAND | wx.ALL, 6)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        main_v.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 10)

        self.SetSizer(main_v)

        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("ОК"))
            ok_btn.SetDefault()
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))

        self.SetAffirmativeId(wx.ID_OK)
        self.SetEscapeId(wx.ID_CANCEL)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)
        apply_theme(self)

    def on_char_hook(self, e):
        """Позволяет сохранять Настройки нажатием Enter из любого поля (кроме кнопок и списка клавиш)."""
        key = e.GetKeyCode()
        if key == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_CANCEL)
            return
        if (
            key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER)
            and not e.ControlDown()
            and not e.AltDown()
            and not e.ShiftDown()
        ):
            focused = self.FindFocus()
            if focused is self.hk_list:
                e.Skip()
                return
            if isinstance(focused, wx.Button) and focused.GetId() != wx.ID_OK:
                e.Skip()
                return
            self.EndModal(wx.ID_OK)
            return
        e.Skip()

    def _populate_hotkeys(self):
        self.hk_list.DeleteAllItems()
        for idx, (action_id, label) in enumerate(self.hotkey_meta):
            self.hk_list.InsertItem(idx, label)
            self.hk_list.SetItem(idx, 1, self.hotkeys_map.get(action_id, ""))

    def on_edit_hotkey(self, e):
        idx = self.hk_list.GetFirstSelected()
        if idx == wx.NOT_FOUND or idx >= len(self.hotkey_meta):
            return
        action_id, label = self.hotkey_meta[idx]
        cur = self.hotkeys_map.get(action_id, "")
        dlg = HotkeyCaptureDlg(self, label, cur)
        if dlg.ShowModal() == wx.ID_OK:
            new_val = dlg.hotkey_value.strip()
            if new_val:
                for other_id, other_label in self.hotkey_meta:
                    if other_id != action_id and self.hotkeys_map.get(other_id, "").upper() == new_val.upper():
                        wx.MessageBox(
                            f"{_('Эта клавиша уже назначена для')}: {other_label}",
                            _("Конфликт клавиш"),
                            wx.OK | wx.ICON_WARNING,
                            parent=self,
                        )
                        dlg.Destroy()
                        return
            self.hotkeys_map[action_id] = new_val
            self.hk_list.SetItem(idx, 1, new_val)
        dlg.Destroy()

    def on_reset_hotkeys(self, e):
        self.hotkeys_map = dict(DEFAULT_HOTKEYS)
        self._populate_hotkeys()

    def get_selected_value(self):
        sel = self.combo.GetSelection()
        if sel == wx.NOT_FOUND:
            return "system"
        return self.values[sel]

    def get_selected_theme(self):
        sel = self.theme_combo.GetSelection()
        if sel == wx.NOT_FOUND:
            return "system"
        return self.theme_values[sel]

    def get_autostart(self):
        return bool(self.chk_autostart.GetValue())

    def get_minimize_to_tray(self):
        return bool(self.chk_tray.GetValue())

    def get_auto_update(self):
        return bool(self.chk_auto_update.GetValue())

    def get_logging_enabled(self):
        return bool(self.chk_logging.GetValue())

    def get_rclone_channel(self):
        sel = self.rclone_channel_combo.GetSelection()
        if sel == wx.NOT_FOUND:
            return "stable"
        return self.rclone_channel_values[sel]

    def on_open_logs(self, e):
        try:
            import logger
            d = logger.get_log_dir()
            os.makedirs(d, exist_ok=True)
            os.startfile(d)
        except Exception as ex:
            wx.MessageBox(str(ex), _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=self)

    def _on_browse_temp(self, e):
        d = wx.DirDialog(self, _("Выберите папку для временных файлов и кэша дисков"))
        cur = self.txt_temp_dir.GetValue().strip()
        if cur and os.path.isdir(cur):
            d.SetPath(cur)
        if d.ShowModal() == wx.ID_OK:
            self.txt_temp_dir.SetValue(d.GetPath())
        d.Destroy()

    def get_temp_dir(self):
        return self.txt_temp_dir.GetValue().strip()

    def get_hotkeys_map(self):
        return dict(self.hotkeys_map)

    def get_transfer_settings_values(self):
        bw_raw = self.bw_combo.GetValue().strip()
        if bw_raw == _("Без ограничений") or self.bw_combo.GetSelection() == 0:
            bw = ""
        else:
            bw = bw_raw

        vfs_sel = self.vfs_mode_combo.GetSelection()
        vfs_mode = self.vfs_mode_values[vfs_sel] if vfs_sel != wx.NOT_FOUND else "full"

        vmax_raw = self.vfs_max_combo.GetValue().strip()
        if vmax_raw == _("Без ограничений") or self.vfs_max_combo.GetSelection() == 0 or not vmax_raw:
            vmax = "off"
        else:
            vmax = vmax_raw

        yw_sel = self.yandex_wait_combo.GetSelection()
        y_wait = self.yandex_wait_values[yw_sel] if yw_sel != wx.NOT_FOUND else "5s"

        df_sel = self.drive_fmt_combo.GetSelection()
        d_fmt = self.drive_fmt_values[df_sel] if df_sel != wx.NOT_FOUND else "docx,xlsx,pptx,svg"

        return {
            "bwlimit": bw,
            "transfers": int(self.spin_transfers.GetValue()),
            "vfs_cache_mode": vfs_mode,
            "vfs_cache_max_size": vmax,
            "yandex_upload_wait": y_wait,
            "drive_export_formats": d_fmt,
        }
