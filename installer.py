import ctypes
import json
import locale
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import winreg
import zipfile
import wx
import accessible_helper

APP_NAME = "Cloud Explorer"
APP_VERSION = "1.1.11"
PUBLISHER = "Neyman Agayev"
WINFSP_LATEST_API = "https://api.github.com/repos/winfsp/winfsp/releases/latest"
UNINSTALL_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\CloudExplorer"

LANG_STRINGS = {
    "ru": {
        "title": f"Установка {APP_NAME} {APP_VERSION}",
        "header": f"Мастер установки {APP_NAME} {APP_VERSION}\nРазработчик: {PUBLISHER}",
        "lang_label": "Язык / Language / Dil:",
        "dir_label": "Папка установки:",
        "browse": "Обзор...",
        "browse_title": "Выберите папку установки",
        "desktop_chk": "Создать ярлык на рабочем столе",
        "winfsp_chk": "Установить драйвер WinFsp",
        "winfsp_desc": "Драйвер WinFsp нужен для подключения облачных хранилищ как локальных дисков в «Этот компьютер». Без него программа работает через свой интерфейс, но диски в Проводнике не отображаются.",
        "launch_chk": "Запустить Cloud Explorer",
        "install": "Установить",
        "finish": "Завершить",
        "cancel": "Отмена",
        "copying": "Копирование файлов...",
        "winfsp_dl": "Скачивание и запуск установщика WinFsp...",
        "err_dir": "Укажите папку установки.",
        "error": "Ошибка",
        "done_title": "Установка завершена",
        "done_msg": "Cloud Explorer успешно установлен!",
        "err_status": "Ошибка установки",
        "err_msg": "Ошибка установки",
        "uninst_q": "Удалить Cloud Explorer с компьютера?",
        "uninst_title": "Удаление Cloud Explorer",
        "uninst_done": "Cloud Explorer удалён.",
        "uninst_done_title": "Удаление",
    },
    "en": {
        "title": f"{APP_NAME} {APP_VERSION} Setup",
        "header": f"{APP_NAME} {APP_VERSION} Setup Wizard\nDeveloper: {PUBLISHER}",
        "lang_label": "Language / Язык / Dil:",
        "dir_label": "Installation folder:",
        "browse": "Browse...",
        "browse_title": "Select installation folder",
        "desktop_chk": "Create desktop shortcut",
        "winfsp_chk": "Install WinFsp driver",
        "winfsp_desc": "The WinFsp driver is required to mount cloud storage as local drives in 'This PC'. Without it, the app works through its own interface, but drives will not appear in Windows Explorer.",
        "launch_chk": "Launch Cloud Explorer",
        "install": "Install",
        "finish": "Finish",
        "cancel": "Cancel",
        "copying": "Copying files...",
        "winfsp_dl": "Downloading and launching WinFsp installer...",
        "err_dir": "Please specify an installation folder.",
        "error": "Error",
        "done_title": "Installation Complete",
        "done_msg": "Cloud Explorer has been installed successfully!",
        "err_status": "Installation error",
        "err_msg": "Installation error",
        "uninst_q": "Uninstall Cloud Explorer from your computer?",
        "uninst_title": "Uninstall Cloud Explorer",
        "uninst_done": "Cloud Explorer has been uninstalled.",
        "uninst_done_title": "Uninstall",
    },
    "tr": {
        "title": f"{APP_NAME} {APP_VERSION} Kurulumu",
        "header": f"{APP_NAME} {APP_VERSION} Kurulum Sihirbazı\nGeliştirici: {PUBLISHER}",
        "lang_label": "Dil / Language / Язык:",
        "dir_label": "Kurulum klasörü:",
        "browse": "Gözat...",
        "browse_title": "Kurulum klasörünü seçin",
        "desktop_chk": "Masaüstü kısayolu oluştur",
        "winfsp_chk": "WinFsp sürücüsünü yükle",
        "winfsp_desc": "WinFsp sürücüsü, bulut depolama alanlarını 'Bu Bilgisayar' içinde yerel disk olarak bağlamak için gereklidir. Onsuz program kendi arayüzünden çalışır, ancak diskler Dosya Gezgini'nde görünmez.",
        "launch_chk": "Cloud Explorer'ı başlat",
        "install": "Yükle",
        "finish": "Bitir",
        "cancel": "İptal",
        "copying": "Dosyalar kopyalanıyor...",
        "winfsp_dl": "WinFsp yükleyicisi indiriliyor ve başlatılıyor...",
        "err_dir": "Lütfen kurulum klasörünü belirtin.",
        "error": "Hata",
        "done_title": "Kurulum Tamamlandı",
        "done_msg": "Cloud Explorer başarıyla yüklendi!",
        "err_status": "Kurulum hatası",
        "err_msg": "Kurulum hatası",
        "uninst_q": "Cloud Explorer bilgisayarınızdan kaldırılsın mı?",
        "uninst_title": "Cloud Explorer'ı Kaldır",
        "uninst_done": "Cloud Explorer kaldırıldı.",
        "uninst_done_title": "Kaldırma",
    },
}


def detect_system_lang():
    try:
        lang = (locale.getdefaultlocale()[0] or "").lower()
    except Exception:
        lang = ""
    if lang.startswith("ru"):
        return "ru"
    if lang.startswith("tr"):
        return "tr"
    return "en"


def _resource_zip():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    candidates = [
        os.path.join(base, "CloudExplorer_Portable.zip"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist", "CloudExplorer_Portable.zip"),
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    return candidates[0]


def is_winfsp_installed():
    for env_var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(env_var)
        if base:
            if os.path.exists(os.path.join(base, "WinFsp", "bin", "winfsp-x64.dll")):
                return True
            if os.path.exists(os.path.join(base, "WinFsp", "bin", "winfsp-x86.dll")):
                return True
    for reg_path in (r"SOFTWARE\WinFsp", r"SOFTWARE\WOW6432Node\WinFsp"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path):
                return True
        except OSError:
            pass
    return False


def _create_shortcut(lnk_path, target_exe, work_dir):
    try:
        import win32com.client
        shell = win32com.client.Dispatch("WScript.Shell")
        shortcut = shell.CreateShortCut(lnk_path)
        shortcut.Targetpath = target_exe
        shortcut.WorkingDirectory = work_dir
        shortcut.IconLocation = target_exe
        shortcut.save()
    except Exception:
        pass


def _desktop_shortcut_path():
    return os.path.join(os.path.expanduser("~"), "Desktop", "Cloud Explorer.lnk")


def _startmenu_shortcut_path():
    return os.path.join(
        os.environ.get("APPDATA", ""),
        "Microsoft",
        "Windows",
        "Start Menu",
        "Programs",
        "Cloud Explorer.lnk",
    )


def _register_uninstall(install_dir):
    unins_exe = os.path.join(install_dir, "unins000.exe")
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.CreateKey(hive, UNINSTALL_REG_PATH) as key:
                winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
                winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
                winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, PUBLISHER)
                winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, install_dir)
                winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, f'"{unins_exe}" --uninstall')
                winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
                winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
            return
        except OSError:
            continue


def _launch_unelevated(exe_path):
    """Запускает CloudExplorer.exe от имени обычного пользователя (через explorer.exe), чтобы диски были видны в Проводнике."""
    try:
        subprocess.Popen(["explorer.exe", exe_path])
    except Exception:
        subprocess.Popen([exe_path])


def _wait_pid_exit(pid, timeout_sec=30):
    if not pid or pid <= 0:
        return
    import ctypes
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    for _ in range(int(timeout_sec * 2)):
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return
        try:
            exit_code = ctypes.c_ulong()
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) and exit_code.value != 259:
                return
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
        time.sleep(0.5)


def _stop_running_app():
    """Завершает запущенные CloudExplorer.exe и rclone.exe перед обновлением файлов."""
    for proc_name in ("CloudExplorer.exe", "rclone.exe"):
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", proc_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception:
            pass
    time.sleep(0.8)


def _perform_install(install_dir, create_desktop_shortcut, install_winfsp, lang="en", status_cb=None, progress_cb=None):
    tr = LANG_STRINGS.get(lang, LANG_STRINGS["en"])
    zip_path = _resource_zip()
    if not os.path.exists(zip_path):
        raise FileNotFoundError(f"Archive not found: {zip_path}")

    if callable(status_cb):
        status_cb(tr["copying"])
    if callable(progress_cb):
        progress_cb(5)

    _stop_running_app()
    os.makedirs(install_dir, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        members = zf.infolist()
        total = max(len(members), 1)
        for idx, member in enumerate(members, 1):
            for attempt in range(5):
                try:
                    zf.extract(member, install_dir)
                    break
                except PermissionError:
                    if attempt >= 4:
                        raise
                    _stop_running_app()
                    time.sleep(0.4)
            if callable(progress_cb) and (idx % 10 == 0 or idx == total):
                pct = 5 + int((idx / total) * (65 if install_winfsp else 90))
                progress_cb(pct)

    with open(os.path.join(install_dir, "installed.flag"), "w", encoding="utf-8") as f:
        f.write(APP_VERSION)

    if getattr(sys, "frozen", False):
        try:
            shutil.copy2(sys.executable, os.path.join(install_dir, "unins000.exe"))
        except Exception:
            pass

    exe_path = os.path.join(install_dir, "CloudExplorer.exe")
    sm_path = _startmenu_shortcut_path()
    os.makedirs(os.path.dirname(sm_path), exist_ok=True)
    _create_shortcut(sm_path, exe_path, install_dir)

    if create_desktop_shortcut:
        _create_shortcut(_desktop_shortcut_path(), exe_path, install_dir)

    _register_uninstall(install_dir)
    if callable(progress_cb):
        progress_cb(75 if install_winfsp else 100)

    if install_winfsp and not is_winfsp_installed():
        if callable(status_cb):
            status_cb(tr["winfsp_dl"])
        try:
            req = urllib.request.Request(WINFSP_LATEST_API, headers={"User-Agent": "CloudExplorerSetup"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                release = json.loads(resp.read().decode("utf-8"))
            msi_url = ""
            msi_name = "winfsp-installer.msi"
            for asset in release.get("assets", []):
                name = asset.get("name", "")
                if name.lower().endswith(".msi"):
                    msi_url = asset.get("browser_download_url", "")
                    msi_name = name
                    break
            if msi_url:
                dest = os.path.join(tempfile.gettempdir(), msi_name)
                dl_req = urllib.request.Request(msi_url, headers={"User-Agent": "CloudExplorerSetup"})
                with urllib.request.urlopen(dl_req, timeout=120) as r, open(dest, "wb") as out:
                    while True:
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        out.write(chunk)
                if callable(progress_cb):
                    progress_cb(90)
                p = subprocess.Popen(["msiexec", "/i", dest])
                p.wait()
        except Exception:
            pass

    if callable(progress_cb):
        progress_cb(100)


def _perform_uninstall():
    lang = detect_system_lang()
    tr = LANG_STRINGS.get(lang, LANG_STRINGS["en"])
    app = wx.App(False)
    if wx.MessageBox(tr["uninst_q"], tr["uninst_title"], wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
        return

    install_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.getcwd()
    for p in (_desktop_shortcut_path(), _startmenu_shortcut_path()):
        try:
            if os.path.exists(p):
                os.remove(p)
        except Exception:
            pass

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            winreg.DeleteKey(hive, UNINSTALL_REG_PATH)
        except Exception:
            pass

    bat = os.path.join(tempfile.gettempdir(), "ce_uninstall.bat")
    with open(bat, "w", encoding="utf-8") as bf:
        bf.write("@echo off\r\n")
        bf.write("timeout /t 2 /nobreak >nul\r\n")
        bf.write(f'rmdir /s /q "{install_dir}" >nul 2>&1\r\n')
        bf.write('del "%~f0"\r\n')
    subprocess.Popen(["cmd", "/c", bat], creationflags=subprocess.CREATE_NO_WINDOW)
    wx.MessageBox(tr["uninst_done"], tr["uninst_done_title"], wx.OK | wx.ICON_INFORMATION)
    app.Destroy()


class InstallerFrame(wx.Frame):
    def __init__(self):
        self.lang = detect_system_lang()
        super().__init__(
            None,
            title=LANG_STRINGS[self.lang]["title"],
            size=(580, 500),
            style=wx.DEFAULT_FRAME_STYLE & ~(wx.RESIZE_BORDER | wx.MAXIMIZE_BOX),
        )
        self.panel = wx.Panel(self)
        p = self.panel
        v = wx.BoxSizer(wx.VERTICAL)

        h_lang = wx.BoxSizer(wx.HORIZONTAL)
        self.lbl_lang = wx.StaticText(p, label="")
        self.lang_codes = ["ru", "en", "tr"]
        self.lang_combo = wx.ComboBox(
            p,
            choices=["Русский", "English", "Türkçe"],
            style=wx.CB_READONLY,
        )
        self.lang_combo.SetSelection(self.lang_codes.index(self.lang))
        h_lang.Add(self.lbl_lang, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        h_lang.Add(self.lang_combo, 0)
        v.Add(h_lang, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 12)

        self.lbl_header = wx.StaticText(p, label="")
        v.Add(self.lbl_header, 0, wx.ALL, 12)

        self.lbl_dir = wx.StaticText(p, label="")
        v.Add(self.lbl_dir, 0, wx.LEFT | wx.RIGHT, 12)
        h_dir = wx.BoxSizer(wx.HORIZONTAL)
        default_dir = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "CloudExplorer")
        self.dir_ctrl = wx.TextCtrl(p, value=default_dir)
        self.btn_browse = wx.Button(p, label="")
        h_dir.Add(self.dir_ctrl, 1, wx.RIGHT, 8)
        h_dir.Add(self.btn_browse, 0)
        v.Add(h_dir, 0, wx.EXPAND | wx.ALL, 12)

        self.chk_desktop = wx.CheckBox(p, label="")
        self.chk_desktop.SetValue(True)
        v.Add(self.chk_desktop, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)

        self.chk_winfsp = wx.CheckBox(p, label="")
        self.chk_winfsp.SetValue(True)
        v.Add(self.chk_winfsp, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)

        self.winfsp_desc = wx.StaticText(p, label="")
        v.Add(self.winfsp_desc, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)

        self.chk_launch = wx.CheckBox(p, label="")
        self.chk_launch.SetValue(True)
        self.chk_launch.Hide()
        v.Add(self.chk_launch, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)

        self.status_lbl = wx.StaticText(p, label="")
        v.Add(self.status_lbl, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)

        self.gauge = wx.Gauge(p, range=100, style=wx.GA_HORIZONTAL)
        v.Add(self.gauge, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 12)

        h_btns = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_install = wx.Button(p, label="")
        self.btn_finish = wx.Button(p, label="")
        self.btn_finish.Hide()
        self.btn_cancel = wx.Button(p, label="")
        h_btns.Add(self.btn_install, 0, wx.RIGHT, 10)
        h_btns.Add(self.btn_finish, 0, wx.RIGHT, 10)
        h_btns.Add(self.btn_cancel, 0)
        v.Add(h_btns, 0, wx.ALIGN_RIGHT | wx.ALL, 15)

        p.SetSizer(v)

        self.lang_combo.Bind(wx.EVT_COMBOBOX, self.on_lang_change)
        self.btn_browse.Bind(wx.EVT_BUTTON, self.on_browse)
        self.btn_install.Bind(wx.EVT_BUTTON, self.on_install)
        self.btn_finish.Bind(wx.EVT_BUTTON, self.on_finish)
        self.btn_cancel.Bind(wx.EVT_BUTTON, lambda e: self.Close())

        self.apply_texts()
        self.Center()

    def t(self, key):
        return LANG_STRINGS[self.lang][key]

    def apply_texts(self):
        self.SetTitle(self.t("title"))
        self.lbl_lang.SetLabel(self.t("lang_label"))
        self.lbl_header.SetLabel(self.t("header"))
        self.lbl_dir.SetLabel(self.t("dir_label"))
        self.btn_browse.SetLabel(self.t("browse"))
        self.chk_desktop.SetLabel(self.t("desktop_chk"))
        self.chk_winfsp.SetLabel(self.t("winfsp_chk"))
        self.winfsp_desc.SetLabel(self.t("winfsp_desc"))
        self.winfsp_desc.Wrap(530)
        self.chk_launch.SetLabel(self.t("launch_chk"))
        self.btn_install.SetLabel(self.t("install"))
        self.btn_finish.SetLabel(self.t("finish"))
        self.btn_cancel.SetLabel(self.t("cancel"))
        self.panel.Layout()

    def on_lang_change(self, e):
        sel = self.lang_combo.GetSelection()
        if sel != wx.NOT_FOUND and sel < len(self.lang_codes):
            self.lang = self.lang_codes[sel]
            self.apply_texts()

    def on_browse(self, e):
        d = wx.DirDialog(self, self.t("browse_title"), self.dir_ctrl.GetValue())
        if d.ShowModal() == wx.ID_OK:
            self.dir_ctrl.SetValue(os.path.join(d.GetPath(), "CloudExplorer"))
        d.Destroy()

    def on_install(self, e):
        install_dir = self.dir_ctrl.GetValue().strip()
        if not install_dir:
            wx.MessageBox(self.t("err_dir"), self.t("error"), wx.OK | wx.ICON_WARNING, parent=self)
            return

        self.btn_install.Disable()
        self.btn_browse.Disable()
        self.lang_combo.Disable()
        create_desktop = self.chk_desktop.GetValue()
        want_winfsp = self.chk_winfsp.GetValue()
        launch_after = self.chk_launch.GetValue()
        cur_lang = self.lang

        def worker():
            try:
                _perform_install(
                    install_dir,
                    create_desktop,
                    want_winfsp,
                    lang=cur_lang,
                    status_cb=lambda msg: wx.CallAfter(self._update_status, msg),
                    progress_cb=lambda val: wx.CallAfter(self.gauge.SetValue, val),
                )

                def done():
                    self._update_status(self.t("done_msg"))
                    self.btn_install.Hide()
                    self.btn_cancel.Hide()
                    self.chk_desktop.Disable()
                    self.chk_winfsp.Disable()
                    self.dir_ctrl.Disable()
                    self.chk_launch.Show()
                    self.btn_finish.Show()
                    self.panel.Layout()
                    self.btn_finish.SetFocus()

                wx.CallAfter(done)
            except Exception as ex:
                def err():
                    self.btn_install.Enable()
                    self.btn_browse.Enable()
                    self.lang_combo.Enable()
                    self.status_lbl.SetLabel(self.t("err_status"))
                    wx.MessageBox(f"{self.t('err_msg')}:\n{ex}", self.t("error"), wx.OK | wx.ICON_ERROR, parent=self)

                wx.CallAfter(err)

        threading.Thread(target=worker, daemon=True).start()

    def _update_status(self, msg):
        self.status_lbl.SetLabel(msg)
        accessible_helper.speak(msg)

    def on_finish(self, e):
        install_dir = self.dir_ctrl.GetValue().strip()
        if self.chk_launch.GetValue() and install_dir:
            exe = os.path.join(install_dir, "CloudExplorer.exe")
            if os.path.exists(exe):
                _launch_unelevated(exe)
        self.Close()


def _is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _relaunch_elevated():
    args = [a for a in sys.argv[1:] if a != "--elevated"] + ["--elevated"]
    exe = sys.executable
    if getattr(sys, "frozen", False):
        params = subprocess.list2cmdline(args)
    else:
        params = subprocess.list2cmdline([os.path.abspath(__file__)] + args)
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, os.path.dirname(exe), 1)
    return int(rc) > 32


if __name__ == "__main__":
    if not _is_admin() and "--elevated" not in sys.argv:
        if _relaunch_elevated():
            sys.exit(0)
        sys.exit(1)

    if "--uninstall" in sys.argv:
        _perform_uninstall()
    elif "--silent" in sys.argv:
        target_dir = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "CloudExplorer")
        wait_pid = 0
        for arg in sys.argv[1:]:
            if arg.startswith("--dir="):
                target_dir = arg.split("=", 1)[1].strip('"')
            elif arg.startswith("--pid="):
                try:
                    wait_pid = int(arg.split("=", 1)[1].strip())
                except Exception:
                    pass
        if wait_pid:
            _wait_pid_exit(wait_pid)
        else:
            time.sleep(2)
        _perform_install(target_dir, create_desktop_shortcut=False, install_winfsp=False)
        exe = os.path.join(target_dir, "CloudExplorer.exe")
        if os.path.exists(exe):
            _launch_unelevated(exe)
    else:
        app = wx.App()
        InstallerFrame().Show()
        app.MainLoop()
