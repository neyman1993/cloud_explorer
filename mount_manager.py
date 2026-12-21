import base64
import ctypes
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
import wx

import accessible_helper
import logger
from settings import (
    APP_DIR,
    CONF_PATH,
    RCLONE_EXE,
    apply_theme,
    get_effective_temp_dir,
    get_mount_rclone_flags,
    get_remote_type,
    run_rclone_full,
    _,
)


WINFSP_LATEST_API = "https://api.github.com/repos/winfsp/winfsp/releases/latest"
MOUNTS_STATE_FILE = os.path.join(tempfile.gettempdir(), "CloudExplorerMounts.json")

_SHELL_KEY_PATHS = (
    r"Software\Classes\*\shell\CloudExplorerLink",
    r"Software\Classes\Directory\shell\CloudExplorerLink",
)


def _link_cli_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --link "%1"'
    script = os.path.join(APP_DIR, "cloud_explorer.py")
    return f'"{sys.executable}" "{script}" --link "%1"'


def register_explorer_link_menu():
    """Добавляет пункт 'Копировать публичную ссылку' в контекстное меню Проводника (HKCU)."""
    if os.name != "nt":
        return
    try:
        import winreg
        label = _("Cloud Explorer: Копировать публичную ссылку")
        cmd = _link_cli_command()
        for base_path in _SHELL_KEY_PATHS:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_path) as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, label)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_path + r"\command") as ck:
                winreg.SetValueEx(ck, "", 0, winreg.REG_SZ, cmd)
    except Exception as ex:
        logger.log(f"Failed to register Explorer link menu: {ex}")


def unregister_explorer_link_menu():
    """Полностью удаляет пункты контекстного меню Cloud Explorer из реестра (HKCU)."""
    if os.name != "nt":
        return
    try:
        import winreg
        for base_path in _SHELL_KEY_PATHS:
            for sub in (base_path + r"\command", base_path):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
                except FileNotFoundError:
                    pass
                except OSError:
                    pass
    except Exception:
        pass


def _is_pid_running(pid):
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == 259  # STILL_ACTIVE
            return True
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    return True


def _write_mounts_state(mounts_dict):
    try:
        if not mounts_dict:
            if os.path.exists(MOUNTS_STATE_FILE):
                os.remove(MOUNTS_STATE_FILE)
            unregister_explorer_link_menu()
            return

        letters = {}
        folders = {}
        for rem, info in mounts_dict.items():
            entry = {"remote": rem, "subpath": info.get("subpath", "")}
            tgt = info.get("target") or info.get("letter", "")
            if len(tgt) == 1 and tgt.isalpha():
                letters[tgt.upper()] = entry
            elif tgt:
                folders[os.path.abspath(tgt)] = entry

        payload = {
            "pid": os.getpid(),
            "letters": letters,
            "folders": folders,
        }
        with open(MOUNTS_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        register_explorer_link_menu()
    except Exception as ex:
        logger.log(f"Failed to write mounts state: {ex}")


def cleanup_stale_explorer_integration():
    """Удаляет устаревшие записи реестра и файл состояния, если программа не запущена."""
    try:
        if os.path.exists(MOUNTS_STATE_FILE):
            with open(MOUNTS_STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if _is_pid_running(data.get("pid")):
                return
            os.remove(MOUNTS_STATE_FILE)
    except Exception:
        pass
    unregister_explorer_link_menu()


def handle_cli_link(target_path):
    """
    Обработчик вызова `CloudExplorer.exe --link <путь>`.
    Работает только если основная программа запущена и диск смонтирован.
    """
    try:
        if not os.path.exists(MOUNTS_STATE_FILE):
            unregister_explorer_link_menu()
            return
        with open(MOUNTS_STATE_FILE, "r", encoding="utf-8") as f:
            state = json.load(f)
        if not _is_pid_running(state.get("pid")):
            os.remove(MOUNTS_STATE_FILE)
            unregister_explorer_link_menu()
            return

        abs_target = os.path.abspath(target_path)
        drive, rest = os.path.splitdrive(abs_target)
        letter = drive.rstrip(":").upper()
        entry = (state.get("letters") or {}).get(letter)
        rel_path = rest.lstrip("\\/").replace("\\", "/")

        if not entry:
            abs_norm = os.path.normcase(abs_target)
            for fpath, finfo in (state.get("folders") or {}).items():
                fnorm = os.path.normcase(os.path.abspath(fpath).rstrip("\\/"))
                if abs_norm == fnorm or abs_norm.startswith(fnorm + os.sep):
                    entry = finfo
                    suffix = abs_target[len(fpath.rstrip("\\/")):].lstrip("\\/").replace("\\", "/")
                    rel_path = suffix
                    break

        if not entry:
            return

        if isinstance(entry, dict):
            remote = entry.get("remote", "")
            subpath = (entry.get("subpath") or "").strip("/")
        else:
            remote = str(entry)
            subpath = ""
        if not remote:
            return

        full_rel = "/".join(x for x in (subpath, rel_path) if x)
        remote_target = f"{remote}:{full_rel}" if full_rel else f"{remote}:"

        from settings import decrypt_config
        decrypt_config()
        stdout, stderr, code = run_rclone_full(["link", remote_target], timeout=30)
        link = ""
        for line in (stdout or "").splitlines():
            s = line.strip()
            if s.startswith(("http://", "https://")):
                link = s
                break

        app = wx.App(False)
        if code == 0 and link:
            copied = False
            if wx.TheClipboard.Open():
                try:
                    wx.TheClipboard.SetData(wx.TextDataObject(link))
                    wx.TheClipboard.Flush()
                    copied = True
                finally:
                    wx.TheClipboard.Close()
            if copied:
                accessible_helper.speak(_("Ссылка скопирована в буфер обмена"))
            else:
                wx.MessageBox(f"{_('Ссылка получена, но не удалось скопировать в буфер')}\n\n{link}", _("Ошибка"), wx.OK | wx.ICON_WARNING)
            time.sleep(0.5)
        else:
            detail = (stderr or stdout or _("не поддерживается")).strip()
            accessible_helper.speak(_("Не удалось получить публичную ссылку"))
            wx.MessageBox(f"{_('Не удалось получить публичную ссылку')}:\n{detail}", _("Ошибка"), wx.OK | wx.ICON_ERROR)
        app.Destroy()
    except Exception as ex:
        logger.log(f"CLI link error: {ex}")


def is_winfsp_installed():
    """Проверяет, установлен ли драйвер WinFsp в Windows."""
    if os.name != "nt":
        return False

    candidates = []
    for env_var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(env_var)
        if base:
            candidates.append(os.path.join(base, "WinFsp", "bin", "winfsp-x64.dll"))
            candidates.append(os.path.join(base, "WinFsp", "bin", "winfsp-x86.dll"))

    if any(os.path.exists(p) for p in candidates):
        return True

    try:
        import winreg
        for reg_path in (r"SOFTWARE\WinFsp", r"SOFTWARE\WOW6432Node\WinFsp"):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path):
                    return True
            except OSError:
                pass
    except Exception:
        pass

    return False


def get_free_drive_letters():
    """Возвращает список свободных букв дисков (от D до Z сверху вниз)."""
    if os.name != "nt":
        return []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    free = []
    for i in range(3, 26):  # D (3) .. Z (25)
        if not (mask & (1 << i)):
            free.append(chr(ord("A") + i))
    return free


def _find_winfsp_uninstall_info():
    """Ищет установленный WinFsp в реестре Uninstall (возвращает dict или None)."""
    if os.name != "nt":
        return None
    import winreg
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey_root in roots:
        try:
            with winreg.OpenKey(hive, subkey_root) as root:
                count = winreg.QueryInfoKey(root)[0]
                for idx in range(count):
                    try:
                        sub_name = winreg.EnumKey(root, idx)
                        with winreg.OpenKey(root, sub_name) as sk:
                            disp, _ = winreg.QueryValueEx(sk, "DisplayName")
                            if "winfsp" in str(disp).lower():
                                try:
                                    ver, _ = winreg.QueryValueEx(sk, "DisplayVersion")
                                except OSError:
                                    ver = ""
                                try:
                                    uninst, _ = winreg.QueryValueEx(sk, "UninstallString")
                                except OSError:
                                    uninst = ""
                                return {
                                    "name": str(disp),
                                    "version": str(ver).strip(),
                                    "product_code": sub_name if sub_name.startswith("{") else "",
                                    "uninstall_string": str(uninst).strip(),
                                }
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def get_winfsp_version():
    info = _find_winfsp_uninstall_info()
    if info and info.get("version"):
        return info["version"]
    return ""


def _parse_ver(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


def check_winfsp_update():
    """Проверяет обновление WinFsp на GitHub. Возвращает dict {installed, has_update, current, latest, msi_url, msi_name, error}."""
    if not is_winfsp_installed():
        return {"installed": False, "has_update": False, "current": "", "latest": "", "error": ""}

    current = get_winfsp_version()
    try:
        req = urllib.request.Request(WINFSP_LATEST_API, headers={"User-Agent": "CloudExplorer"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            release = json.loads(resp.read().decode("utf-8"))

        tag = (release.get("tag_name") or "").lstrip("v")
        msi_url = ""
        msi_name = "winfsp-installer.msi"
        for asset in release.get("assets", []):
            name = asset.get("name", "")
            if name.lower().endswith(".msi"):
                msi_url = asset.get("browser_download_url", "")
                msi_name = name
                break

        latest = tag
        # WinFsp DisplayVersion often looks like 2.0.23075, tag_name is 2.0 or 2.1
        cur_tuple = _parse_ver(current)[:2]
        lat_tuple = _parse_ver(latest)[:2]
        has_update = bool(lat_tuple and cur_tuple and lat_tuple > cur_tuple)
        return {
            "installed": True,
            "has_update": has_update,
            "current": current or _("неизвестно"),
            "latest": latest,
            "msi_url": msi_url,
            "msi_name": msi_name,
            "error": "",
        }
    except Exception as ex:
        return {
            "installed": True,
            "has_update": False,
            "current": current or _("неизвестно"),
            "latest": "",
            "error": str(ex),
        }


def uninstall_winfsp(parent_window, mount_manager=None):
    """Отключает смонтированные диски и запускает удаление WinFsp."""
    if not is_winfsp_installed():
        wx.MessageBox(_("Драйвер WinFsp не установлен."), _("WinFsp"), wx.OK | wx.ICON_INFORMATION, parent=parent_window)
        return

    res = wx.MessageBox(
        _("Отключить все смонтированные диски и удалить драйвер WinFsp из Windows?"),
        _("Удаление WinFsp"),
        wx.YES_NO | wx.ICON_QUESTION,
        parent=parent_window,
    )
    if res != wx.YES:
        return

    if mount_manager:
        mount_manager.unmount_all()

    info = _find_winfsp_uninstall_info()
    if info and info.get("product_code"):
        subprocess.Popen(["msiexec", "/x", info["product_code"]])
        return
    if info and info.get("uninstall_string"):
        subprocess.Popen(info["uninstall_string"], shell=True)
        return

    wx.MessageBox(
        _("Не удалось найти запись удаления WinFsp. Удалите WinFsp через «Параметры Windows → Приложения»."),
        _("WinFsp"),
        wx.OK | wx.ICON_WARNING,
        parent=parent_window,
    )


class WinFspDlg(wx.Dialog):
    """Диалог управления драйвером WinFsp (установка, обновление, удаление)."""

    def __init__(self, parent, mount_manager):
        super().__init__(parent, title=_("Драйвер WinFsp"), size=(460, 230))
        self.mount_manager = mount_manager

        v = wx.BoxSizer(wx.VERTICAL)
        self.status_lbl = wx.StaticText(self, label="")
        v.Add(self.status_lbl, 0, wx.ALL | wx.EXPAND, 15)

        h = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_install_update = wx.Button(self, label=_("Проверить обновление"))
        self.btn_uninstall = wx.Button(self, label=_("Удалить WinFsp"))
        self.btn_close = wx.Button(self, wx.ID_CLOSE, _("Закрыть"))
        h.Add(self.btn_install_update, 1, wx.ALL, 5)
        h.Add(self.btn_uninstall, 1, wx.ALL, 5)
        h.Add(self.btn_close, 1, wx.ALL, 5)
        v.Add(h, 0, wx.EXPAND | wx.ALL, 10)

        self.SetSizer(v)

        self.btn_install_update.Bind(wx.EVT_BUTTON, self.on_install_or_update)
        self.btn_uninstall.Bind(wx.EVT_BUTTON, self.on_uninstall)
        self.btn_close.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)

        self.refresh_state()
        apply_theme(self)

    def on_char_hook(self, e):
        if e.GetKeyCode() == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_CLOSE)
        else:
            e.Skip()

    def refresh_state(self):
        if is_winfsp_installed():
            ver = get_winfsp_version() or _("неизвестно")
            self.status_lbl.SetLabel(f"{_('Драйвер WinFsp установлен')}.\n{_('Текущая версия')}: {ver}")
            self.btn_install_update.SetLabel(_("Проверить обновление"))
            self.btn_uninstall.Enable(True)
        else:
            self.status_lbl.SetLabel(_("Драйвер WinFsp не установлен.\nОн нужен только для подключения облаков как локальных дисков."))
            self.btn_install_update.SetLabel(_("Установить WinFsp"))
            self.btn_uninstall.Enable(False)
        self.Layout()

    def on_install_or_update(self, e):
        if not is_winfsp_installed():
            prompt_and_install_winfsp(self, status_callback=self.status_lbl.SetLabel)
            return

        self.status_lbl.SetLabel(_("Проверка обновления WinFsp..."))
        accessible_helper.speak(_("Проверка обновления WinFsp..."))

        def worker():
            res = check_winfsp_update()

            def done():
                if self.IsBeingDeleted():
                    return
                if res.get("error"):
                    self.status_lbl.SetLabel(res["error"])
                    wx.MessageBox(res["error"], _("Ошибка"), wx.OK | wx.ICON_WARNING, parent=self)
                elif res.get("has_update"):
                    prompt = (
                        f"{_('Доступна новая версия WinFsp')}: {res.get('latest')}\n"
                        f"{_('Текущая версия')}: {res.get('current')}\n\n"
                        f"{_('Скачать и запустить обновление сейчас?')}"
                    )
                    if wx.MessageBox(prompt, _("Обновление WinFsp"), wx.YES_NO | wx.ICON_QUESTION, parent=self) == wx.YES:
                        download_and_run_winfsp_msi(self, res.get("msi_url"), res.get("msi_name"), status_callback=self.status_lbl.SetLabel)
                    else:
                        self.refresh_state()
                else:
                    msg = f"{_('Установлена актуальная версия WinFsp')}: {res.get('current')}"
                    self.status_lbl.SetLabel(msg)
                    accessible_helper.speak(msg)
                    wx.MessageBox(msg, _("WinFsp"), wx.OK | wx.ICON_INFORMATION, parent=self)

            wx.CallAfter(done)

        threading.Thread(target=worker, daemon=True).start()

    def on_uninstall(self, e):
        uninstall_winfsp(self, self.mount_manager)
        self.refresh_state()


class MountManager:
    """Управляет монтированием облаков как дисков Windows через rclone mount."""

    def __init__(self):
        self._mounts = {}  # remote_name -> {"letter": str, "proc": Popen}
        self._lock = threading.Lock()
        cleanup_stale_explorer_integration()

    def _prune_dead(self):
        changed = False
        with self._lock:
            dead = [
                rem for rem, info in self._mounts.items()
                if info["proc"].poll() is not None
            ]
            for rem in dead:
                del self._mounts[rem]
                changed = True
            snapshot = dict(self._mounts)
        if changed:
            _write_mounts_state(snapshot)

    def get_mounted_map(self):
        self._prune_dead()
        with self._lock:
            return {rem: info["letter"] for rem, info in self._mounts.items()}

    def get_mount_letter(self, remote_name):
        self._prune_dead()
        with self._lock:
            info = self._mounts.get(remote_name)
            return info["letter"] if info else None

    def mount_remote(self, remote_name, target_spec, cloud_subpath=""):
        remote_name = remote_name.strip().rstrip(":")
        raw_target = str(target_spec or "").strip()
        subpath = str(cloud_subpath or "").strip().strip("/\\").replace("\\", "/")

        if self.get_mount_letter(remote_name):
            return False, _("Этот диск уже подключён.")

        if not raw_target:
            return False, _("Не указана буква диска или папка для монтирования.")

        clean_ltr = raw_target.rstrip(":")
        is_letter = len(clean_ltr) == 1 and clean_ltr.isalpha()

        if is_letter:
            target_id = clean_ltr.upper()
            mount_point = f"{target_id}:"
            check_dir = f"{target_id}:\\"
            if os.path.exists(check_dir):
                err_msg = f"{_('Буква диска уже занята')}: {target_id}:"
                logger.log_error(f"Mount aborted ({remote_name} -> {mount_point}): drive letter in use")
                return False, err_msg
        else:
            folder_path = os.path.abspath(raw_target.rstrip("\\/"))
            target_id = folder_path
            mount_point = folder_path
            check_dir = folder_path
            parent_dir = os.path.dirname(folder_path)
            if not parent_dir:
                err_msg = _("Укажите вложенную папку (например C:\\Clouds\\MyDisk), а не корень диска.")
                logger.log_error(f"Mount aborted ({remote_name} -> {mount_point}): root path")
                return False, err_msg
            try:
                os.makedirs(parent_dir, exist_ok=True)
                if os.path.exists(folder_path):
                    if os.path.isdir(folder_path) and not os.listdir(folder_path):
                        os.rmdir(folder_path)
                    else:
                        err_msg = _("Папка монтирования уже существует и не пуста. Выберите пустую или новую папку.")
                        logger.log_error(f"Mount aborted ({remote_name} -> {mount_point}): folder exists and not empty")
                        return False, err_msg
            except Exception as ex:
                logger.log_error(f"Mount folder prep error ({remote_name} -> {mount_point}): {ex}")
                return False, str(ex)

        if not is_winfsp_installed():
            err_msg = _("Драйвер WinFsp не установлен.")
            logger.log_error(f"Mount aborted ({remote_name} -> {mount_point}): WinFsp not installed")
            return False, err_msg

        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0

        safe_log_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", target_id)[:24]
        mount_log = os.path.join(get_effective_temp_dir(), f"ce_mount_{safe_log_tag}.log")
        try:
            if os.path.exists(mount_log):
                os.remove(mount_log)
        except Exception:
            pass

        rc_port = self._pick_free_port()
        rc_user = "ce"
        rc_pass = uuid.uuid4().hex
        log_lvl = "INFO" if logger.is_logging_enabled() else "NOTICE"
        source_spec = f"{remote_name}:{subpath}" if subpath else f"{remote_name}:"
        safe_volname = re.sub(r'[\\/:*?"<>|]+', "_", remote_name).strip()[:32] or "Cloud"

        cmd = [
            RCLONE_EXE,
            "--config", CONF_PATH,
            "mount",
            source_spec,
            mount_point,
            *get_mount_rclone_flags(get_remote_type(remote_name)),
            "--dir-cache-time", "10s",
            "--volname", safe_volname,
            "--rc",
            "--rc-addr", f"127.0.0.1:{rc_port}",
            "--rc-user", rc_user,
            "--rc-pass", rc_pass,
            "--log-level", log_lvl,
            "--log-file", mount_log,
        ]
        logger.log(f"Mounting {source_spec} on {mount_point} (log_level={log_lvl})")

        def _read_mount_log():
            try:
                if os.path.exists(mount_log):
                    with open(mount_log, "r", encoding="utf-8", errors="ignore") as lf:
                        return lf.read().strip()
            except Exception:
                pass
            return ""

        try:
            proc = subprocess.Popen(
                cmd,
                startupinfo=si,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as ex:
            logger.log_error(f"Mount Popen error ({source_spec} -> {mount_point}): {ex}")
            return False, str(ex)

        mount_entry = {
            "letter": target_id,
            "target": target_id,
            "subpath": subpath,
            "proc": proc,
            "rc_port": rc_port,
            "rc_user": rc_user,
            "rc_pass": rc_pass,
        }

        for _i in range(120):
            if proc.poll() is not None:
                err_txt = _read_mount_log()
                logger.log_error(f"Mount process exited ({source_spec} -> {mount_point} code={proc.returncode}): {err_txt}")
                return False, (err_txt or _("Не удалось подключить диск."))
            if os.path.isdir(check_dir):
                mlog = _read_mount_log()
                if mlog:
                    logger.log(f"Mount log ({source_spec} -> {mount_point}):\n{mlog}")
                with self._lock:
                    self._mounts[remote_name] = mount_entry
                    snapshot = dict(self._mounts)
                _write_mounts_state(snapshot)
                return True, f"{source_spec} -> {mount_point}"
            time.sleep(0.2)

        # Timed out waiting for the drive/folder mount point to appear in Windows
        err_txt = _read_mount_log()
        self._stop_proc(proc)
        logger.log_error(f"Mount timeout ({source_spec} -> {mount_point}: did not appear): {err_txt}")
        detail = _("Диск не появился в системе (истекло время ожидания). Проверьте драйвер WinFsp и подключение.")
        if err_txt:
            detail = f"{detail}\n\n{err_txt[-600:]}"
        return False, detail

    @staticmethod
    def _pick_free_port():
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])
        finally:
            s.close()

    @staticmethod
    def _rc_post(port, user, password, endpoint, payload):
        auth = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/{endpoint}",
            data=json.dumps(payload or {}).encode("utf-8"),
            headers={
                "Authorization": f"Basic {auth}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.read()

    @staticmethod
    def _notify_explorer(win_path):
        if os.name != "nt" or not win_path:
            return
        try:
            SHCNE_UPDATEDIR = 0x00001000
            SHCNF_PATHW = 0x0005
            ctypes.windll.shell32.SHChangeNotify(SHCNE_UPDATEDIR, SHCNF_PATHW, win_path, None)
        except Exception:
            pass

    def invalidate_cache(self, remote_name, rel_dir=""):
        remote_name = (remote_name or "").strip().rstrip(":")
        if not remote_name:
            return False
        with self._lock:
            info = self._mounts.get(remote_name)
        if not info or info["proc"].poll() is not None:
            return False

        clean_dir = (rel_dir or "").replace("\\", "/").strip("/")
        port = info.get("rc_port")
        user = info.get("rc_user", "")
        pw = info.get("rc_pass", "")
        letter = info.get("letter", "")
        if not port:
            return False

        ok = False
        try:
            if clean_dir:
                self._rc_post(port, user, pw, "vfs/forget", {"dir": clean_dir})
            self._rc_post(port, user, pw, "vfs/forget", {})
            refresh_payload = {"dir": clean_dir, "recursive": "false"} if clean_dir else {"recursive": "false"}
            self._rc_post(port, user, pw, "vfs/refresh", refresh_payload)
            ok = True
        except Exception as ex:
            logger.log(f"VFS cache refresh skipped ({remote_name}): {ex}")

        if letter:
            win_sub = clean_dir.replace("/", "\\")
            win_path = f"{letter}:\\{win_sub}" if win_sub else f"{letter}:\\"
            self._notify_explorer(win_path)
            if win_sub:
                self._notify_explorer(f"{letter}:\\")
        return ok

    def invalidate_cache_async(self, remote_name, rel_dir=""):
        remote_name = (remote_name or "").strip().rstrip(":")
        if not remote_name:
            return
        with self._lock:
            mounted = remote_name in self._mounts
        if not mounted:
            return
        threading.Thread(target=self.invalidate_cache, args=(remote_name, rel_dir), daemon=True).start()

    def unmount_remote(self, remote_name):
        remote_name = remote_name.strip().rstrip(":")
        with self._lock:
            info = self._mounts.pop(remote_name, None)
            snapshot = dict(self._mounts)

        if not info:
            return False
        self._stop_proc(info["proc"])
        _write_mounts_state(snapshot)
        return True

    def unmount_all(self):
        with self._lock:
            items = list(self._mounts.values())
            self._mounts.clear()

        for info in items:
            self._stop_proc(info["proc"])
        _write_mounts_state({})

    def _stop_proc(self, proc):
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    si = subprocess.STARTUPINFO()
                    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    si.wShowWindow = 0
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        startupinfo=si,
                    )
                except Exception:
                    pass


def download_and_run_winfsp_msi(parent_window, msi_url=None, msi_name="winfsp-installer.msi", status_callback=None):
    """Скачивает MSI-установщик WinFsp и запускает его."""
    if callable(status_callback):
        status_callback(_("Поиск установщика WinFsp..."))
    accessible_helper.speak(_("Скачивание установщика WinFsp..."))

    def worker():
        try:
            url = msi_url
            name = msi_name or "winfsp-installer.msi"
            if not url:
                req = urllib.request.Request(
                    WINFSP_LATEST_API,
                    headers={"User-Agent": "CloudExplorer"},
                )
                with urllib.request.urlopen(req, timeout=20) as resp:
                    release = json.loads(resp.read().decode("utf-8"))

                for asset in release.get("assets", []):
                    aname = asset.get("name", "")
                    if aname.lower().endswith(".msi"):
                        url = asset.get("browser_download_url")
                        name = aname
                        break

            if not url:
                raise RuntimeError(_("Не найден MSI-установщик WinFsp в последнем релизе."))

            if callable(status_callback):
                wx.CallAfter(status_callback, f"{_('Скачивание')} {name}...")

            dest_path = os.path.join(tempfile.gettempdir(), name)
            dl_req = urllib.request.Request(url, headers={"User-Agent": "CloudExplorer"})
            with urllib.request.urlopen(dl_req, timeout=120) as r, open(dest_path, "wb") as out:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)

            def launch_installer():
                try:
                    subprocess.Popen(["msiexec", "/i", dest_path])
                    msg = _("Установщик WinFsp запущен. Завершите установку и повторите подключение диска.")
                    if callable(status_callback):
                        status_callback(msg)
                    accessible_helper.speak(msg)
                    wx.MessageBox(msg, _("WinFsp"), wx.OK | wx.ICON_INFORMATION, parent=parent_window)
                except Exception as ex:
                    wx.MessageBox(
                        f"{_('Не удалось запустить установщик WinFsp')}:\n{ex}",
                        _("Ошибка"),
                        wx.OK | wx.ICON_ERROR,
                        parent=parent_window,
                    )

            wx.CallAfter(launch_installer)

        except Exception as ex:
            def on_err():
                msg = f"{_('Не удалось скачать WinFsp')}:\n{ex}"
                if callable(status_callback):
                    status_callback(_("Ошибка скачивания WinFsp"))
                accessible_helper.speak(_("Ошибка скачивания WinFsp"))
                wx.MessageBox(msg, _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=parent_window)

            wx.CallAfter(on_err)

    threading.Thread(target=worker, daemon=True).start()


def prompt_and_install_winfsp(parent_window, status_callback=None):
    """
    Предлагает скачать и запустить установщик WinFsp.
    Возвращает True, если запуск скачивания начат.
    """
    res = wx.MessageBox(
        _(
            "Для отображения облаков как дисков в «Этот компьютер» требуется драйвер WinFsp.\n\n"
            "Скачать и запустить установку WinFsp сейчас?"
        ),
        _("Требуется WinFsp"),
        wx.YES_NO | wx.ICON_QUESTION,
        parent=parent_window,
    )
    if res != wx.YES:
        return False

    download_and_run_winfsp_msi(parent_window, status_callback=status_callback)
    return True
