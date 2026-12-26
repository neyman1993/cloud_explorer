import wx
import subprocess
import threading
import queue
import time
import os
import json
import configparser
import tempfile
import urllib.request
import webbrowser
import logger
import accessible_helper
from settings import (
    run_rclone,
    run_rclone_full,
    RCLONE_EXE,
    CONF_PATH,
    save_config_now,
    get_remote_type,
    validate_remote_name,
    build_auto_remote_name,
    apply_theme,
    append_remote_to_order,
    remove_remote_from_order,
    sync_remote_order_with_existing,
    save_remote_order,
    get_remote_order,
    get_google_oauth_creds,
    save_google_oauth_creds,
    _,
)


YANDEX_FORCE_AUTH_URL = "https://oauth.yandex.com/authorize?force_confirm=yes"
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/auth?prompt=select_account"
ONEDRIVE_AUTH_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize?prompt=select_account"
GOOGLE_OAUTH_PROVIDERS = ("drive", "google photos")
GOOGLE_CONSOLE_CREDENTIALS_URL = "https://console.cloud.google.com/apis/credentials"
RCLONE_DRIVE_CLIENT_ID_DOC_URL = "https://rclone.org/drive/#making-your-own-client-id"

POPULAR_PROVIDERS = [
    "mailru",
    "yandex",
    "drive",
    "mega",
    "onedrive",
    "dropbox",
    "pcloud",
    "box",
    "protondrive",
    "webdav",
    "sftp",
    "ftp",
    "s3",
    "google photos",
    "iclouddrive",
]

SIMPLE_OAUTH_PROVIDERS = {
    "yandex",
    "drive",
    "onedrive",
    "dropbox",
    "box",
    "pcloud",
    "google photos",
    "putio",
}


def load_rclone_providers():
    """Загружает список всех провайдеров из rclone config providers."""
    out, _, code = run_rclone_full(["config", "providers"], timeout=15)
    if code != 0 or not out:
        return []
    try:
        providers = json.loads(out)
    except Exception:
        return []

    popular_rank = {name: idx for idx, name in enumerate(POPULAR_PROVIDERS)}
    providers.sort(
        key=lambda p: (
            0 if p.get("Name", "") in popular_rank else 1,
            popular_rank.get(p.get("Name", ""), 9999),
            (p.get("Description") or p.get("Name") or "").lower(),
        )
    )
    return providers


def _extract_login_from_userinfo(tmp_conf, section_name, backend_type=""):
    """Пытается получить email/логин аккаунта из OAuth-токена или rclone после авторизации."""
    try:
        cfg = configparser.ConfigParser()
        cfg.optionxform = str
        cfg.read(tmp_conf, encoding="utf-8")
        raw_token = cfg.get(section_name, "token", fallback="").strip()
        access_token = ""
        if raw_token:
            tok = json.loads(raw_token)
            if isinstance(tok, dict):
                access_token = (tok.get("access_token") or "").strip()

        if access_token:
            btype = (backend_type or "").lower()
            if btype == "yandex":
                req = urllib.request.Request(
                    "https://login.yandex.ru/info?format=json",
                    headers={"Authorization": f"OAuth {access_token}"},
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    info = json.loads(resp.read().decode("utf-8"))
                    for k in ("login", "default_email", "display_name"):
                        if isinstance(info.get(k), str) and info[k].strip():
                            return info[k].strip()
            elif btype in ("drive", "google photos"):
                req = urllib.request.Request(
                    "https://www.googleapis.com/oauth2/v2/userinfo",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    info = json.loads(resp.read().decode("utf-8"))
                    for k in ("email", "name"):
                        if isinstance(info.get(k), str) and info[k].strip():
                            return info[k].strip()
            elif btype == "onedrive":
                req = urllib.request.Request(
                    "https://graph.microsoft.com/v1.0/me",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    info = json.loads(resp.read().decode("utf-8"))
                    for k in ("userPrincipalName", "mail", "displayName"):
                        if isinstance(info.get(k), str) and info[k].strip():
                            return info[k].strip()
            elif btype == "dropbox":
                req = urllib.request.Request(
                    "https://api.dropboxapi.com/2/users/get_current_account",
                    data=b"null",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": "application/json",
                    },
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    info = json.loads(resp.read().decode("utf-8"))
                    if isinstance(info.get("email"), str) and info["email"].strip():
                        return info["email"].strip()
    except Exception:
        pass

    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0

    for subcmd in (["backend", "userinfo", f"{section_name}:"], ["about", f"{section_name}:", "--json"]):
        try:
            res = subprocess.run(
                [RCLONE_EXE, "--config", tmp_conf] + subcmd,
                startupinfo=si,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=15,
            )
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout)
                if isinstance(data, dict):
                    for key in ("email", "Email", "login", "Login", "username", "Username", "user", "User", "displayName", "name", "Name"):
                        val = data.get(key)
                        if isinstance(val, str) and val.strip():
                            return val.strip()
        except Exception:
            pass
    return ""


class SelectProviderDlg(wx.Dialog):
    """Обычный список всех облачных сервисов с поиском."""

    def __init__(self, parent, providers):
        super().__init__(
            parent,
            title=_("Выберите облачный сервис"),
            size=(520, 480),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.all_providers = providers
        self.filtered_providers = list(providers)

        v = wx.BoxSizer(wx.VERTICAL)

        v.Add(wx.StaticText(self, label=_("Поиск сервиса:")), 0, wx.LEFT | wx.TOP, 10)
        self.search_ctrl = wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER)
        v.Add(self.search_ctrl, 0, wx.EXPAND | wx.ALL, 8)

        v.Add(wx.StaticText(self, label=_("Доступные сервисы:")), 0, wx.LEFT, 10)
        self.listbox = wx.ListBox(self, style=wx.LB_SINGLE)
        v.Add(self.listbox, 1, wx.EXPAND | wx.ALL, 8)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_ok = wx.Button(self, wx.ID_OK, _("Выбрать"))
        self.btn_cancel = wx.Button(self, wx.ID_CANCEL, _("Отмена"))
        btns.Add(self.btn_ok, 0, wx.RIGHT, 8)
        btns.Add(self.btn_cancel, 0)
        v.Add(btns, 0, wx.ALIGN_CENTER | wx.BOTTOM, 10)

        self.SetSizer(v)

        self.search_ctrl.Bind(wx.EVT_TEXT, self.on_filter)
        self.search_ctrl.Bind(wx.EVT_TEXT_ENTER, self.on_confirm)
        self.listbox.Bind(wx.EVT_LISTBOX_DCLICK, self.on_confirm)
        self.btn_ok.Bind(wx.EVT_BUTTON, self.on_confirm)
        self.btn_ok.SetDefault()
        self.SetAffirmativeId(wx.ID_OK)
        self.SetEscapeId(wx.ID_CANCEL)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)

        self._populate()
        apply_theme(self)
        self.listbox.SetFocus()

    def _format_label(self, p):
        name = p.get("Name", "")
        desc = p.get("Description", "") or name
        return f"{desc} ({name})"

    def _populate(self, query=""):
        q = query.strip().lower()
        if q:
            self.filtered_providers = [
                p for p in self.all_providers
                if q in p.get("Name", "").lower() or q in (p.get("Description") or "").lower()
            ]
        else:
            self.filtered_providers = list(self.all_providers)

        self.listbox.Set([self._format_label(p) for p in self.filtered_providers])
        if self.filtered_providers:
            self.listbox.SetSelection(0)

    def on_filter(self, e):
        self._populate(self.search_ctrl.GetValue())

    def on_confirm(self, e):
        if self.listbox.GetSelection() == wx.NOT_FOUND:
            if self.filtered_providers:
                self.listbox.SetSelection(0)
            else:
                return
        self.EndModal(wx.ID_OK)

    def on_char_hook(self, e):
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
            if self.FindFocus() is self.btn_cancel:
                self.EndModal(wx.ID_CANCEL)
            else:
                self.on_confirm(None)
            return
        e.Skip()

    def get_selected_provider(self):
        sel = self.listbox.GetSelection()
        if sel == wx.NOT_FOUND or sel >= len(self.filtered_providers):
            return None
        return self.filtered_providers[sel]


def _bind_dialog_validator(dlg, validator):
    """Проверяет поля диалога при нажатии ОК, не закрывая окно при ошибке."""
    ok_btn = dlg.FindWindowById(wx.ID_OK)
    if not ok_btn:
        return
    ok_btn.SetDefault()
    dlg.SetAffirmativeId(wx.ID_OK)
    dlg.SetEscapeId(wx.ID_CANCEL)

    def _on_ok(e):
        res = validator(dlg)
        if res:
            title, msg, focus_ctrl = res
            wx.MessageBox(msg, title, wx.OK | wx.ICON_WARNING, parent=dlg)
            if focus_ctrl:
                wx.CallAfter(focus_ctrl.SetFocus)
                if hasattr(focus_ctrl, "SelectAll"):
                    wx.CallAfter(focus_ctrl.SelectAll)
            return
        e.Skip()

    ok_btn.Bind(wx.EVT_BUTTON, _on_ok)


class MegaDlg(wx.Dialog):
    def __init__(self, parent, allow_name_edit=True, initial_name="", initial_user=""):
        title = _("Добавить Mega") if allow_name_edit else f"{_('Переавторизовать')}: {initial_name}"
        size = (450, 355) if allow_name_edit else (450, 295)
        super().__init__(parent, title=title, size=size)
        self.allow_name_edit = allow_name_edit

        v = wx.BoxSizer(wx.VERTICAL)

        if allow_name_edit:
            v.Add(wx.StaticText(self, label=_("Имя диска (оставьте пустым — подставится сервис и логин):")), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
            self.name = wx.TextCtrl(self, value=initial_name)
            v.Add(self.name, 0, wx.EXPAND | wx.ALL, 5)
        else:
            self.name = None

        v.Add(wx.StaticText(self, label=_("Логин (email):")), 0, wx.LEFT | wx.TOP, 10)
        self.user = wx.TextCtrl(self, value=initial_user)
        v.Add(self.user, 0, wx.EXPAND | wx.ALL, 5)

        v.Add(wx.StaticText(self, label=_("Пароль:")), 0, wx.LEFT, 10)
        self.password = wx.TextCtrl(self, style=wx.TE_PASSWORD)
        v.Add(self.password, 0, wx.EXPAND | wx.ALL, 5)

        v.Add(wx.StaticText(self, label=_("Код 2FA (необязательно, если включена двухфакторная аутентификация):")), 0, wx.LEFT | wx.RIGHT, 10)
        self.twofa = wx.TextCtrl(self, value="")
        v.Add(self.twofa, 0, wx.EXPAND | wx.ALL, 5)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        v.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 10)

        self.SetSizer(v)

        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("Войти"))
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))
        apply_theme(self)


def parse_google_client_secret_json(json_path):
    """Извлекает (client_id, client_secret) из файла client_secret_*.json от Google Cloud."""
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("Invalid JSON structure")
    section = data.get("installed") or data.get("web") or data
    if not isinstance(section, dict):
        raise ValueError("Missing OAuth client section")
    cid = str(section.get("client_id") or "").strip()
    csec = str(section.get("client_secret") or "").strip()
    if not cid or not csec:
        raise ValueError("client_id or client_secret not found")
    return cid, csec


class OAuthNameDlg(wx.Dialog):
    def __init__(
        self,
        parent,
        backend_label,
        backend_type="",
        allow_name_edit=True,
        initial_name="",
        initial_client_id="",
        initial_client_secret="",
    ):
        is_google = backend_type in GOOGLE_OAUTH_PROVIDERS
        title = f"{_('Добавить')}: {backend_label}" if allow_name_edit else f"{_('Переавторизовать')}: {initial_name}"
        size = (590, 560) if is_google else (440, 190)
        style = (wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) if is_google else wx.DEFAULT_DIALOG_STYLE
        super().__init__(parent, title=title, size=size, style=style)

        self.is_google = is_google
        self.allow_name_edit = allow_name_edit
        v = wx.BoxSizer(wx.VERTICAL)

        if allow_name_edit:
            v.Add(
                wx.StaticText(self, label=_("Имя диска (оставьте пустым — подставится сервис и логин):")),
                0,
                wx.LEFT | wx.RIGHT | wx.TOP,
                10,
            )
            self.name = wx.TextCtrl(self, value=initial_name)
            v.Add(self.name, 0, wx.EXPAND | wx.ALL, 8)
        else:
            self.name = None

        if is_google:
            if not initial_client_id and not initial_client_secret:
                saved_cid, saved_csec = get_google_oauth_creds()
                initial_client_id = saved_cid
                initial_client_secret = saved_csec

            api_name = "Google Drive API" if backend_type == "drive" else "Google Photos Library API"
            guide = (
                f"{_('ВАЖНО: выполняйте настройку в Google Cloud аккуратно и под свою ответственность — разработчик программы не несёт ответственности за настройки вашего аккаунта Google Cloud, лимиты или блокировки.')}\n\n"
                f"{_('Если при стандартном входе возникает ошибка «403: rate_limit_exceeded» (перегрузка общего клиента rclone), у вас есть три варианта:')}\n"
                f"• {_('Создать свой Client ID и Client Secret и добавить свои Gmail-адреса в Test users (тогда вход работает сразу; одним проектом можно подключить много аккаунтов).')}\n"
                f"• {_('Подождать несколько часов или до суток, пока Google временно сбросит лимит у общего клиента rclone.')}\n"
                f"• {_('Либо просто не добавлять Google-аккаунт и пользоваться другими облаками.')}\n\n"
                f"{_('Пошагово для своего Client ID (названия кнопок в Google Cloud):')}\n"
                f"1. {_('Нажмите кнопку «Получить Client ID (Google Cloud Console)». Выберите или создайте проект («No project selected» → «New Project»).')}\n"
                f"2. {_('В меню «APIs & Services» → «Library» найдите')} {api_name} {_('и нажмите «enable this API».')}\n"
                f"3. {_('Откройте «OAuth consent screen» → «Get started»: шаг 1 (App name, User support email → Next), шаг 2 (Audience → выберите «External» → Next), шаг 3 (Email addresses → Next), шаг 4 (флажок «I agree...» → Continue → Create).')}\n"
                f"4. {_('Нажмите «Create OAuth client» → «Application type: Desktop app» → «Create». Нажмите «Download JSON» (или скопируйте Client ID и Client secret) и «OK».')}\n"
                f"5. {_('Обязательно откройте слева «Audience» → «Test users» → «Add users», добавьте все ваши Gmail-адреса, которые будете подключать, и нажмите «Save». Если оставить статус Testing, токен нужно обновлять через «Переавторизовать» каждые 7 дней.')}\n"
                f"6. {_('Нажмите кнопку «Загрузить из client_secret.json...» или вставьте Client ID и Client Secret в поля ниже (либо оставьте оба поля пустыми для стандартного входа).')}"
            )
            self.guide_ctrl = wx.TextCtrl(self, value=guide, style=wx.TE_MULTILINE | wx.TE_READONLY)
            self.guide_ctrl.SetMinSize((-1, 210))
            v.Add(self.guide_ctrl, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 10)

            h_links = wx.BoxSizer(wx.HORIZONTAL)
            btn_console = wx.Button(self, label=_("Получить Client ID (Google Cloud Console)"))
            btn_console.Bind(wx.EVT_BUTTON, lambda e: webbrowser.open(GOOGLE_CONSOLE_CREDENTIALS_URL))
            btn_json = wx.Button(self, label=_("Загрузить из client_secret.json..."))
            btn_json.Bind(wx.EVT_BUTTON, self._on_load_json)
            btn_doc = wx.Button(self, label=_("Инструкция rclone"))
            btn_doc.Bind(wx.EVT_BUTTON, lambda e: webbrowser.open(RCLONE_DRIVE_CLIENT_ID_DOC_URL))
            h_links.Add(btn_console, 1, wx.RIGHT, 6)
            h_links.Add(btn_json, 1, wx.RIGHT, 6)
            h_links.Add(btn_doc, 0)
            v.Add(h_links, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 10)

            v.Add(
                wx.StaticText(self, label=_("Client ID (необязательно):")),
                0,
                wx.LEFT | wx.RIGHT | wx.TOP,
                10,
            )
            self.client_id = wx.TextCtrl(self, value=initial_client_id or "")
            v.Add(self.client_id, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)

            v.Add(
                wx.StaticText(self, label=_("Client Secret (необязательно):")),
                0,
                wx.LEFT | wx.RIGHT | wx.TOP,
                8,
            )
            self.client_secret = wx.TextCtrl(self, value=initial_client_secret or "")
            v.Add(self.client_secret, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)
        else:
            self.client_id = None
            self.client_secret = None

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        v.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 10)

        self.SetSizer(v)

        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("ОК") if allow_name_edit else _("Продолжить"))
            ok_btn.Bind(wx.EVT_BUTTON, self._on_ok)
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))
        apply_theme(self)

    def _on_load_json(self, e):
        dlg = wx.FileDialog(
            self,
            _("Выберите файл client_secret.json"),
            wildcard=_("JSON файлы (*.json)|*.json"),
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        if dlg.ShowModal() == wx.ID_OK:
            path = dlg.GetPath()
            try:
                cid, csec = parse_google_client_secret_json(path)
                if self.client_id:
                    self.client_id.SetValue(cid)
                if self.client_secret:
                    self.client_secret.SetValue(csec)
                msg = _("Client ID и Client Secret загружены из JSON")
                accessible_helper.speak(msg)
            except Exception as ex:
                wx.MessageBox(
                    f"{_('Не удалось прочитать ключи из JSON-файла')}:\n{ex}",
                    _("Ошибка"),
                    wx.OK | wx.ICON_ERROR,
                    parent=self,
                )
        dlg.Destroy()

    def _on_ok(self, e):
        if self.is_google:
            cid = self.get_client_id()
            csec = self.get_client_secret()
            if bool(cid) != bool(csec):
                wx.MessageBox(
                    _("Укажите оба поля (Client ID и Client Secret) или оставьте оба пустыми."),
                    _("Ошибка"),
                    wx.OK | wx.ICON_WARNING,
                    parent=self,
                )
                return
        if callable(getattr(self, "_extra_validator", None)):
            res = self._extra_validator(self)
            if res:
                title, msg, focus_ctrl = res
                wx.MessageBox(msg, title, wx.OK | wx.ICON_WARNING, parent=self)
                if focus_ctrl:
                    wx.CallAfter(focus_ctrl.SetFocus)
                    if hasattr(focus_ctrl, "SelectAll"):
                        wx.CallAfter(focus_ctrl.SelectAll)
                return
        e.Skip()

    def get_client_id(self):
        return self.client_id.GetValue().strip() if self.client_id else ""

    def get_client_secret(self):
        return self.client_secret.GetValue().strip() if self.client_secret else ""


class OAuthWaitDlg(wx.Dialog):
    """Окно ожидания завершения авторизации с кнопкой Отмена."""

    def __init__(self, parent, backend_label, on_cancel_callback, wait_text=None):
        super().__init__(parent, title=backend_label, size=(420, 160), style=wx.DEFAULT_DIALOG_STYLE)
        self.on_cancel_callback = on_cancel_callback
        self.cancelled = False

        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(
            wx.StaticText(self, label=wait_text or _("Завершите вход в открывшемся окне браузера...")),
            0,
            wx.ALL | wx.ALIGN_CENTER,
            18,
        )
        self.btn_cancel = wx.Button(self, wx.ID_CANCEL, _("Отмена"))
        v.Add(self.btn_cancel, 0, wx.ALIGN_CENTER | wx.BOTTOM, 14)
        self.SetSizer(v)

        self.btn_cancel.Bind(wx.EVT_BUTTON, self._on_cancel)
        self.Bind(wx.EVT_CLOSE, self._on_cancel)
        apply_theme(self)

    def _on_cancel(self, e):
        if self.cancelled:
            return
        self.cancelled = True
        if callable(self.on_cancel_callback):
            self.on_cancel_callback()
        if self.IsModal():
            self.EndModal(wx.ID_CANCEL)


def _localized_provider_option_label(backend_type, opt_name, help_text, required):
    """Возвращает переведённую подпись для частых полей GenericProviderDlg без изменения имени ключа rclone."""
    req_mark = "*" if required else ""
    if backend_type == "iclouddrive":
        icloud_map = {
            "service": _("Сервис iCloud (drive — iCloud Drive, photos — Фото iCloud)"),
            "apple_id": _("Apple ID (email)"),
            "password": _("Основной пароль Apple ID"),
        }
        if opt_name in icloud_map:
            return f"{icloud_map[opt_name]}{req_mark}"

    common_map = {
        "user": _("Логин / имя пользователя"),
        "username": _("Логин / имя пользователя"),
        "pass": _("Пароль"),
        "password": _("Пароль"),
        "2fa": _("Код 2FA (если включена двухфакторная аутентификация)"),
        "2fa_code": _("Код 2FA (если включена двухфакторная аутентификация)"),
        "otp_secret_key": _("Секретный ключ OTP (необязательно)"),
        "otp_secret": _("Секретный ключ OTP (необязательно)"),
        "host": _("Сервер / хост"),
        "port": _("Порт"),
        "url": _("URL / адрес подключения"),
        "vendor": _("Тип сервера / провайдер"),
        "token": _("Токен доступа"),
        "key_file": _("Файл ключа (необязательно)"),
        "passphrase": _("Кодовая фраза"),
        "endpoint": _("Конечная точка (Endpoint)"),
        "region": _("Регион"),
        "access_key_id": _("Ключ доступа (Access Key ID)"),
        "secret_access_key": _("Секретный ключ (Secret Access Key)"),
    }
    if opt_name in common_map:
        return f"{common_map[opt_name]}{req_mark}"

    label_str = f"{opt_name}{req_mark}"
    if help_text:
        label_str += f" — {help_text[:90]}"
    return label_str


class ICloud2FADlg(wx.Dialog):
    """Доступный диалог ввода кода 2FA для iCloud с отдельной кнопкой запроса кода по SMS."""

    def __init__(self, parent, sms_requested=False):
        super().__init__(
            parent,
            title=_("iCloud Drive: двухфакторная аутентификация"),
            size=(470, 260),
            style=wx.DEFAULT_DIALOG_STYLE,
        )
        self.result_value = None

        v = wx.BoxSizer(wx.VERTICAL)
        msg_text = (
            _("Запрос кода по SMS отправлен. Введите 6-значный код из СМС-сообщения:")
            if sms_requested
            else _(
                "Введите 6-значный код подтверждения с устройства Apple.\n"
                "Если уведомление не пришло или нет устройства Apple, нажмите кнопку «Получить код по SMS»."
            )
        )
        lbl = wx.StaticText(self, label=msg_text)
        lbl.Wrap(430)
        v.Add(lbl, 0, wx.ALL | wx.EXPAND, 12)

        self.code_ctrl = wx.TextCtrl(self, value="", style=wx.TE_PROCESS_ENTER)
        v.Add(self.code_ctrl, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_ok = wx.Button(self, wx.ID_OK, _("ОК"))
        self.btn_sms = wx.Button(self, label=_("Получить код по SMS"))
        self.btn_cancel = wx.Button(self, wx.ID_CANCEL, _("Отмена"))
        btns.Add(self.btn_ok, 0, wx.RIGHT, 8)
        btns.Add(self.btn_sms, 0, wx.RIGHT, 8)
        btns.Add(self.btn_cancel, 0)
        v.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 12)

        self.SetSizer(v)
        self.btn_ok.SetDefault()
        self.SetAffirmativeId(wx.ID_OK)
        self.SetEscapeId(wx.ID_CANCEL)

        self.btn_ok.Bind(wx.EVT_BUTTON, self._on_ok)
        self.code_ctrl.Bind(wx.EVT_TEXT_ENTER, self._on_ok)
        self.btn_sms.Bind(wx.EVT_BUTTON, self._on_sms)
        self.btn_cancel.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CANCEL))
        apply_theme(self)
        self.code_ctrl.SetFocus()

    def _on_ok(self, e):
        val = self.code_ctrl.GetValue().strip()
        if not val:
            wx.MessageBox(
                _("Введите 6-значный код подтверждения или нажмите «Получить код по SMS»."),
                _("Ошибка"),
                wx.OK | wx.ICON_WARNING,
                parent=self,
            )
            wx.CallAfter(self.code_ctrl.SetFocus)
            return
        self.result_value = val
        self.EndModal(wx.ID_OK)

    def _on_sms(self, e):
        self.result_value = "sms"
        accessible_helper.speak(_("Запрос кода по SMS отправлен..."))
        self.EndModal(wx.ID_OK)


class GenericProviderDlg(wx.Dialog):
    """Универсальный диалог настройки любого провайдера rclone."""

    def __init__(self, parent, provider, allow_name_edit=True, initial_name="", initial_params=None):
        desc = provider.get("Description") or provider.get("Name", "")
        btype = provider.get("Name", "")
        title = f"{_('Добавить')}: {desc}" if allow_name_edit else f"{_('Переавторизовать')}: {initial_name}"
        super().__init__(
            parent,
            title=title,
            size=(520, 520 if allow_name_edit else 440),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.provider = provider
        self.allow_name_edit = allow_name_edit
        self.field_controls = []
        init_map = initial_params or {}

        outer = wx.BoxSizer(wx.VERTICAL)
        scroll = wx.ScrolledWindow(self, style=wx.VSCROLL)
        scroll.SetScrollRate(0, 15)
        v = wx.BoxSizer(wx.VERTICAL)

        if btype == "iclouddrive":
            hint = wx.StaticText(
                scroll,
                label=_(
                    "Для iCloud используйте основной пароль Apple ID (пароль приложения не подходит) "
                    "и включите «Доступ к данным iCloud в интернете» в настройках Apple ID. "
                    "Код 2FA будет запрошен на следующем шаге."
                ),
            )
            hint.Wrap(460)
            v.Add(hint, 0, wx.EXPAND | wx.ALL, 8)

        if allow_name_edit:
            v.Add(wx.StaticText(scroll, label=_("Имя диска (оставьте пустым — подставится сервис и логин):")), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
            self.name_ctrl = wx.TextCtrl(scroll, value=initial_name)
            v.Add(self.name_ctrl, 0, wx.EXPAND | wx.ALL, 6)
        else:
            self.name_ctrl = None

        options = [
            opt for opt in (provider.get("Options") or [])
            if not opt.get("Advanced", False) and not opt.get("Hide", 0)
        ]

        for opt in options:
            opt_name = opt.get("Name", "")
            if not opt_name:
                continue
            help_text = (opt.get("Help") or "").splitlines()[0]
            required = bool(opt.get("Required", False))
            is_pwd = bool(opt.get("IsPassword", False))
            if opt_name in init_map and not is_pwd:
                default_val = str(init_map[opt_name])
            else:
                default_val = opt.get("DefaultStr")
                if default_val is None:
                    default_val = "" if opt.get("Default") is None else str(opt.get("Default"))

            label_str = _localized_provider_option_label(btype, opt_name, help_text, required)
            lbl = wx.StaticText(scroll, label=label_str)
            v.Add(lbl, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)

            examples = opt.get("Examples") or []
            if examples and not is_pwd:
                choices = [str(ex.get("Value", "")) for ex in examples if ex.get("Value") is not None]
                ctrl = wx.ComboBox(scroll, value=str(default_val), choices=choices, style=wx.CB_DROPDOWN)
            else:
                style = wx.TE_PASSWORD if is_pwd else 0
                ctrl = wx.TextCtrl(scroll, value=str(default_val), style=style)

            v.Add(ctrl, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
            self.field_controls.append((opt_name, ctrl, required))

        scroll.SetSizer(v)
        outer.Add(scroll, 1, wx.EXPAND | wx.ALL, 6)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        outer.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 10)
        self.SetSizer(outer)

        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("ОК"))
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))
        apply_theme(self)

    def get_values(self):
        name = self.name_ctrl.GetValue().strip() if self.name_ctrl else ""
        params = {}
        missing = []
        for opt_name, ctrl, required in self.field_controls:
            val = ctrl.GetValue().strip()
            if required and not val:
                missing.append(opt_name)
            if val != "":
                params[opt_name] = val
        return name, params, missing


class CryptSetupDlg(wx.Dialog):
    """Диалог создания зашифрованного диска rclone (crypt) поверх любого облака."""

    def __init__(self, parent, base_remotes):
        super().__init__(
            parent,
            title=_("Создать зашифрованный диск (crypt)"),
            size=(520, 490),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.base_remotes = list(base_remotes)
        v = wx.BoxSizer(wx.VERTICAL)

        info = wx.StaticText(
            self,
            label=_(
                "ВАЖНО: запомните или надёжно сохраните пароль и соль! "
                "Файлы шифруются локально перед отправкой в облако. "
                "Если забыть пароль или соль, расшифровать данные будет невозможно."
            ),
        )
        info.Wrap(480)
        v.Add(info, 0, wx.ALL, 10)

        v.Add(wx.StaticText(self, label=_("Базовое облако:")), 0, wx.LEFT | wx.RIGHT, 10)
        self.cmb_base = wx.ComboBox(self, choices=self.base_remotes, style=wx.CB_READONLY)
        if self.base_remotes:
            self.cmb_base.SetSelection(0)
        v.Add(self.cmb_base, 0, wx.EXPAND | wx.ALL, 6)

        v.Add(wx.StaticText(self, label=_("Папка в базовом облаке:")), 0, wx.LEFT | wx.RIGHT, 10)
        self.txt_folder = wx.TextCtrl(self, value="Encrypted")
        v.Add(self.txt_folder, 0, wx.EXPAND | wx.ALL, 6)

        v.Add(wx.StaticText(self, label=_("Имя зашифрованного диска:")), 0, wx.LEFT | wx.RIGHT, 10)
        default_name = f"{self.base_remotes[0]}_crypt" if self.base_remotes else "cloud_crypt"
        self.txt_name = wx.TextCtrl(self, value=default_name)
        v.Add(self.txt_name, 0, wx.EXPAND | wx.ALL, 6)

        v.Add(wx.StaticText(self, label=_("Пароль шифрования:")), 0, wx.LEFT | wx.RIGHT, 10)
        self.txt_pass = wx.TextCtrl(self, style=wx.TE_PASSWORD)
        v.Add(self.txt_pass, 0, wx.EXPAND | wx.ALL, 6)

        v.Add(wx.StaticText(self, label=_("Повторите пароль:")), 0, wx.LEFT | wx.RIGHT, 10)
        self.txt_pass_confirm = wx.TextCtrl(self, style=wx.TE_PASSWORD)
        v.Add(self.txt_pass_confirm, 0, wx.EXPAND | wx.ALL, 6)

        v.Add(wx.StaticText(self, label=_("Соль (второй пароль, необязательно):")), 0, wx.LEFT | wx.RIGHT, 10)
        self.txt_salt = wx.TextCtrl(self, style=wx.TE_PASSWORD)
        v.Add(self.txt_salt, 0, wx.EXPAND | wx.ALL, 6)

        v.Add(wx.StaticText(self, label=_("Шифрование имён файлов и папок:")), 0, wx.LEFT | wx.RIGHT, 10)
        self.enc_values = ["standard", "obfuscate", "off"]
        self.cmb_enc = wx.ComboBox(
            self,
            choices=[
                _("Полное (standard, рекомендуется)"),
                _("Обфускация (obfuscate)"),
                _("Не шифровать имена (off)"),
            ],
            style=wx.CB_READONLY,
        )
        self.cmb_enc.SetSelection(0)
        v.Add(self.cmb_enc, 0, wx.EXPAND | wx.ALL, 6)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        v.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 10)
        self.SetSizer(v)

        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("Создать"))
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))

        self.cmb_base.Bind(wx.EVT_COMBOBOX, self._on_base_changed)
        apply_theme(self)

    def _on_base_changed(self, e):
        sel = self.cmb_base.GetStringSelection()
        if sel:
            cur = self.txt_name.GetValue().strip()
            if not cur or cur.endswith("_crypt"):
                self.txt_name.SetValue(f"{sel}_crypt")

    def get_values(self):
        sel_idx = self.cmb_base.GetSelection()
        base = self.base_remotes[sel_idx] if sel_idx != wx.NOT_FOUND else ""
        folder = self.txt_folder.GetValue().strip().strip("/\\")
        name = self.txt_name.GetValue().strip().rstrip(":")
        pw = self.txt_pass.GetValue()
        pw2 = self.txt_pass_confirm.GetValue()
        salt = self.txt_salt.GetValue()
        enc_idx = self.cmb_enc.GetSelection()
        enc_mode = self.enc_values[enc_idx] if enc_idx != wx.NOT_FOUND else "standard"
        return {
            "base": base,
            "folder": folder,
            "name": name,
            "password": pw,
            "password_confirm": pw2,
            "salt": salt,
            "filename_encryption": enc_mode,
        }


class DiskManager(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=_("Управление аккаунтами"), size=(580, 520), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)

        p = wx.Panel(self)
        v = wx.BoxSizer(wx.VERTICAL)

        self.list = wx.ListBox(p, style=wx.LB_SINGLE)

        h1 = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_add = wx.Button(p, label=_("Добавить"))
        self.btn_del = wx.Button(p, label=_("Удалить"))
        self.btn_rename = wx.Button(p, label=_("Переименовать"))
        self.btn_mount = wx.Button(p, label=_("Подключить как локальный диск"))
        h1.Add(self.btn_add, 1, wx.ALL, 4)
        h1.Add(self.btn_rename, 1, wx.ALL, 4)
        h1.Add(self.btn_del, 1, wx.ALL, 4)
        h1.Add(self.btn_mount, 1, wx.ALL, 4)

        h2 = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_up = wx.Button(p, label=_("Поднять вверх"))
        self.btn_down = wx.Button(p, label=_("Опустить вниз"))
        self.btn_reauth = wx.Button(p, label=_("Переавторизовать"))
        self.btn_crypt = wx.Button(p, label=_("Зашифрованный диск (crypt)..."))
        h2.Add(self.btn_up, 1, wx.ALL, 4)
        h2.Add(self.btn_down, 1, wx.ALL, 4)
        h2.Add(self.btn_reauth, 1, wx.ALL, 4)
        h2.Add(self.btn_crypt, 1, wx.ALL, 4)

        self.btn_close = wx.Button(p, wx.ID_CLOSE, _("Закрыть"))

        v.Add(wx.StaticText(p, label=_("Ваши облака:")), 0, wx.LEFT | wx.TOP, 10)
        v.Add(self.list, 1, wx.EXPAND | wx.ALL, 10)
        v.Add(h1, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        v.Add(h2, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        v.Add(self.btn_close, 0, wx.ALIGN_CENTER | wx.ALL, 10)

        p.SetSizer(v)

        self.btn_add.Bind(wx.EVT_BUTTON, self.on_add_provider)
        self.btn_del.Bind(wx.EVT_BUTTON, self.on_delete)
        self.btn_rename.Bind(wx.EVT_BUTTON, self.on_rename)
        self.btn_mount.Bind(wx.EVT_BUTTON, self.on_mount_toggle)
        self.btn_up.Bind(wx.EVT_BUTTON, self.on_move_up)
        self.btn_down.Bind(wx.EVT_BUTTON, self.on_move_down)
        self.btn_reauth.Bind(wx.EVT_BUTTON, self.on_reconnect)
        self.btn_crypt.Bind(wx.EVT_BUTTON, self.on_add_crypt)
        self.btn_close.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CLOSE))
        self.list.Bind(wx.EVT_LISTBOX, lambda e: self._update_mount_button_label())
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)

        if not os.path.exists(CONF_PATH):
            try:
                open(CONF_PATH, "a", encoding="utf-8").close()
            except Exception:
                pass

        self._ordered_remotes = []
        self.refresh()
        apply_theme(self)

    def on_char_hook(self, e):
        if e.GetKeyCode() == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_CLOSE)
        else:
            e.Skip()

    def get_existing_remote_names(self):
        out = run_rclone(["listremotes"])
        return [x.strip().rstrip(":") for x in out.splitlines() if x.strip()]

    def remote_name_exists(self, name):
        return name.strip().rstrip(":") in self.get_existing_remote_names()

    def show_short_message(self, title, text, icon=wx.ICON_INFORMATION):
        wx.MessageBox(text, title, wx.OK | icon)

    def _get_selected_remote_name(self):
        sel = self.list.GetSelection()
        if sel == wx.NOT_FOUND or sel >= len(self._ordered_remotes):
            return None
        return self._ordered_remotes[sel]

    def _mounted_map(self):
        parent = self.GetParent()
        if parent and hasattr(parent, "mount_manager"):
            return parent.mount_manager.get_mounted_map()
        return {}

    def _format_list_items(self):
        mounted = self._mounted_map()
        labels = []
        for name in self._ordered_remotes:
            tgt = mounted.get(name)
            if tgt:
                if len(tgt) == 1 and tgt.isalpha():
                    labels.append(f"{name}: [{_('Локальный диск')} {tgt}:]")
                else:
                    labels.append(f"{name}: [{_('Папка')} {tgt}]")
            else:
                labels.append(f"{name}:")
        return labels

    def refresh(self):
        out = run_rclone(["listremotes"])
        rems = [l.strip() for l in out.splitlines() if l.strip()]
        ordered = sync_remote_order_with_existing(rems)
        self._ordered_remotes = [x.rstrip(":") for x in ordered]

        self.list.Set([])
        if self._ordered_remotes:
            self.list.Set(self._format_list_items())
            self.list.SetSelection(0)
        self._update_mount_button_label()
        self.Layout()

    def _update_mount_button_label(self):
        name = self._get_selected_remote_name()
        mounted = self._mounted_map()
        if name and name in mounted:
            self.btn_mount.SetLabel(_("Отключить локальный диск"))
        else:
            self.btn_mount.SetLabel(_("Подключить как локальный диск"))

    def save_current_list_order(self):
        save_remote_order(self._ordered_remotes)

    def on_mount_toggle(self, e):
        remote_name = self._get_selected_remote_name()
        if not remote_name:
            return
        parent = self.GetParent()
        if parent and hasattr(parent, "mount_or_unmount_remote"):
            parent.mount_or_unmount_remote(remote_name, parent_win=self, on_change=self.refresh)

    def on_add_crypt(self, e):
        base_remotes = [r for r in self._ordered_remotes if get_remote_type(r) != "crypt"]
        if not base_remotes:
            self.show_short_message(
                _("Шифрование (crypt)"),
                _("Сначала добавьте хотя бы одно обычное облако (например Яндекс.Диск или Google Drive)."),
                wx.ICON_WARNING,
            )
            return

        dlg = CryptSetupDlg(self, base_remotes)

        def _validate_crypt(win):
            vals = win.get_values()
            name = vals["name"]
            ok, err = validate_remote_name(name)
            if not ok:
                return (_("Ошибка"), err, win.txt_name)
            if self.remote_name_exists(name):
                return (_("Ошибка"), _("Диск с таким именем уже существует."), win.txt_name)
            if not vals["password"]:
                return (_("Ошибка"), _("Введите пароль шифрования."), win.txt_pass)
            if vals["password"] != vals["password_confirm"]:
                return (_("Ошибка"), _("Пароли не совпадают."), win.txt_pass_confirm)
            return None

        _bind_dialog_validator(dlg, _validate_crypt)
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        vals = dlg.get_values()
        name = vals["name"]
        dlg.Destroy()

        base = vals["base"]
        folder = vals["folder"]
        target_remote = f"{base}:{folder}" if folder else f"{base}:"
        if folder:
            run_rclone_full(["mkdir", target_remote], timeout=60)

        cmd = [
            "config", "create", name, "crypt", "--obscure",
            f"remote={target_remote}",
            f"password={vals['password']}",
            f"filename_encryption={vals['filename_encryption']}",
            "directory_name_encryption=" + ("true" if vals["filename_encryption"] != "off" else "false"),
        ]
        if vals["salt"]:
            cmd.append(f"password2={vals['salt']}")

        out_unused, stderr, code = run_rclone_full(cmd, timeout=30)
        if code != 0:
            self.show_short_message(
                _("Ошибка"),
                f"{_('Не удалось создать зашифрованный диск')}:\n{stderr or 'rclone error'}",
                wx.ICON_ERROR,
            )
            return

        save_config_now()
        append_remote_to_order(name)
        self.refresh()
        accessible_helper.speak(f"{_('Создан зашифрованный диск')}: {name}")
        self.show_short_message(
            _("Шифрование (crypt)"),
            f"{_('Зашифрованный диск создан')}: {name}:\n({target_remote})",
        )

    def on_move_up(self, e):
        sel = self.list.GetSelection()
        if sel in (wx.NOT_FOUND, 0):
            return

        self._ordered_remotes[sel - 1], self._ordered_remotes[sel] = (
            self._ordered_remotes[sel],
            self._ordered_remotes[sel - 1],
        )
        self.list.Set(self._format_list_items())
        self.list.SetSelection(sel - 1)
        self.save_current_list_order()

        if self.GetParent():
            self.GetParent().refresh_remotes()

    def on_move_down(self, e):
        sel = self.list.GetSelection()
        count = len(self._ordered_remotes)
        if sel == wx.NOT_FOUND or sel >= count - 1:
            return

        self._ordered_remotes[sel + 1], self._ordered_remotes[sel] = (
            self._ordered_remotes[sel],
            self._ordered_remotes[sel + 1],
        )
        self.list.Set(self._format_list_items())
        self.list.SetSelection(sel + 1)
        self.save_current_list_order()

        if self.GetParent():
            self.GetParent().refresh_remotes()

    def on_rename(self, e):
        old_name = self._get_selected_remote_name()
        if not old_name:
            return

        d = wx.TextEntryDialog(self, _("Новое имя диска:"), _("Переименовать"), old_name)
        apply_theme(d)
        if d.ShowModal() == wx.ID_OK:
            new_name = d.GetValue().strip()
            d.Destroy()
            if not new_name or new_name == old_name:
                return
            ok, err = validate_remote_name(new_name)
            if not ok:
                self.show_short_message(_("Ошибка"), err, wx.ICON_WARNING)
                return
            if self.remote_name_exists(new_name):
                self.show_short_message(_("Ошибка"), _("Диск с таким именем уже есть."), wx.ICON_WARNING)
                return

            cfg = configparser.ConfigParser()
            cfg.optionxform = str
            cfg.read(CONF_PATH, encoding="utf-8")
            if cfg.has_section(old_name):
                items = cfg.items(old_name)
                cfg.add_section(new_name)
                for k, v in items:
                    cfg.set(new_name, k, v)
                cfg.remove_section(old_name)
                with open(CONF_PATH, "w", encoding="utf-8") as f:
                    cfg.write(f)
                order = [new_name if x == old_name else x for x in get_remote_order()]
                save_remote_order(order)
                save_config_now()
                self.refresh()
                if self.GetParent():
                    self.GetParent().refresh_remotes()
        else:
            d.Destroy()

    def on_delete(self, e):
        remote_name = self._get_selected_remote_name()
        if not remote_name:
            return
        if wx.MessageBox(f"{_('Удалить диск')} '{remote_name}'?", _("Удаление"), wx.YES_NO) == wx.YES:
            parent = self.GetParent()
            if parent and hasattr(parent, "mount_manager"):
                parent.mount_manager.unmount_remote(remote_name)
            run_rclone(["config", "delete", remote_name])
            remove_remote_from_order(remote_name)
            save_config_now()
            self.refresh()
            if parent:
                parent.refresh_remotes()

    def on_reconnect(self, e):
        remote_name = self._get_selected_remote_name()
        if not remote_name:
            return
        rtype = get_remote_type(remote_name)
        if rtype in SIMPLE_OAUTH_PROVIDERS:
            client_id = ""
            client_secret = ""
            if rtype in GOOGLE_OAUTH_PROVIDERS:
                cfg = configparser.ConfigParser()
                cfg.optionxform = str
                try:
                    cfg.read(CONF_PATH, encoding="utf-8")
                    if cfg.has_section(remote_name):
                        client_id = cfg.get(remote_name, "client_id", fallback="").strip()
                        client_secret = cfg.get(remote_name, "client_secret", fallback="").strip()
                except Exception:
                    pass
                d = OAuthNameDlg(
                    self,
                    rtype,
                    backend_type=rtype,
                    allow_name_edit=False,
                    initial_name=remote_name,
                    initial_client_id=client_id,
                    initial_client_secret=client_secret,
                )
                res = d.ShowModal()
                client_id = d.get_client_id()
                client_secret = d.get_client_secret()
                d.Destroy()
                if res != wx.ID_OK:
                    return
            self.run_oauth_isolated(
                remote_name,
                rtype,
                rtype,
                overwrite=True,
                client_id=client_id,
                client_secret=client_secret,
            )
            return

        if rtype == "mega":
            cfg = configparser.ConfigParser()
            cfg.optionxform = str
            existing_user = ""
            try:
                cfg.read(CONF_PATH, encoding="utf-8")
                if cfg.has_section(remote_name):
                    existing_user = cfg.get(remote_name, "user", fallback="").strip()
            except Exception:
                pass
            d = MegaDlg(
                self,
                allow_name_edit=False,
                initial_name=remote_name,
                initial_user=existing_user,
            )

            def _validate_mega_reconnect(win):
                user = win.user.GetValue().strip()
                password = win.password.GetValue()
                if not user or not password:
                    return (_("Mega"), _("Заполните логин и пароль."), win.user if not user else win.password)
                return None

            _bind_dialog_validator(d, _validate_mega_reconnect)
            if d.ShowModal() != wx.ID_OK:
                d.Destroy()
                return
            user = d.user.GetValue().strip()
            password = d.password.GetValue()
            twofa = d.twofa.GetValue().strip()
            d.Destroy()
            ok, err_msg = self._connect_mega_remote(remote_name, user, password, twofa=twofa, overwrite=True)
            if ok:
                self.show_short_message(_("Готово"), f"{_('Авторизация обновлена')}: {remote_name}")
            elif err_msg:
                self.show_short_message(_("Mega"), err_msg, wx.ICON_ERROR)
            return

        if rtype == "mailru":
            from dialogs import MailruDlg

            cfg = configparser.ConfigParser()
            cfg.optionxform = str
            existing_user = ""
            try:
                cfg.read(CONF_PATH, encoding="utf-8")
                if cfg.has_section(remote_name):
                    existing_user = cfg.get(remote_name, "user", fallback="").strip()
            except Exception:
                pass
            d = MailruDlg(
                self,
                validator=lambda win: (
                    (_("Mail.ru"), _("Заполните логин и пароль."), win.e if not win.e.GetValue().strip() else win.p)
                    if (not win.e.GetValue().strip() or not win.p.GetValue())
                    else None
                ),
                allow_name_edit=False,
                initial_name=remote_name,
                initial_user=existing_user,
            )
            if d.ShowModal() != wx.ID_OK:
                d.Destroy()
                return
            user = d.e.GetValue().strip()
            password = d.p.GetValue()
            d.Destroy()
            ok, err_msg = self._connect_mailru_remote(remote_name, user, password, overwrite=True)
            if ok:
                self.show_short_message(_("Готово"), f"{_('Авторизация обновлена')}: {remote_name}")
            elif err_msg:
                self.show_short_message(_("Ошибка"), err_msg, wx.ICON_ERROR)
            return

        if rtype == "iclouddrive":
            providers = load_rclone_providers()
            prov = next((p for p in providers if p.get("Name") == "iclouddrive"), None)
            if not prov:
                prov = {
                    "Name": "iclouddrive",
                    "Description": "iCloud Drive and Photos",
                    "Options": [
                        {"Name": "service", "Help": "iCloud service to use.", "Required": True, "DefaultStr": "drive",
                         "Examples": [{"Value": "drive"}, {"Value": "photos"}]},
                        {"Name": "apple_id", "Help": "Apple ID.", "Required": True},
                        {"Name": "password", "Help": "Password.", "Required": True, "IsPassword": True},
                    ],
                }
            cfg = configparser.ConfigParser()
            cfg.optionxform = str
            init_params = {}
            try:
                cfg.read(CONF_PATH, encoding="utf-8")
                if cfg.has_section(remote_name):
                    for k in ("service", "apple_id"):
                        v = cfg.get(remote_name, k, fallback="").strip()
                        if v:
                            init_params[k] = v
            except Exception:
                pass
            d = GenericProviderDlg(
                self,
                prov,
                allow_name_edit=False,
                initial_name=remote_name,
                initial_params=init_params,
            )
            _bind_dialog_validator(d, lambda win: self._validate_generic_dlg(win, allow_existing=True))
            while True:
                if d.ShowModal() != wx.ID_OK:
                    d.Destroy()
                    return
                _n, params, _m = d.get_values()
                cmd = self._build_generic_create_cmd(remote_name, "iclouddrive", params)
                ok_cfg, err_cfg = self._execute_generic_or_icloud_config(
                    CONF_PATH, remote_name, "iclouddrive", cmd, params=params, overwrite=True
                )
                if not ok_cfg:
                    if not err_cfg:
                        continue
                    self._show_generic_setup_error("iclouddrive", remote_name, err_cfg, parent=d)
                    continue
                save_config_now()
                d.Destroy()
                self.show_short_message(_("Готово"), f"{_('Авторизация обновлена')}: {remote_name}")
                return

        accessible_helper.speak(_("Обновление авторизации..."))

        def work_reconnect(state, wait_dlg):
            return self._run_rclone_interactive_stdin(
                CONF_PATH,
                ["config", "reconnect", f"{remote_name}:"],
                remote_name,
                state=state,
                parent_win=wait_dlg,
            )

        res = self._run_with_wait_dialog(remote_name, _("Обновление авторизации..."), work_reconnect)
        save_config_now()
        if res.get("cancelled"):
            return
        if res.get("ok"):
            self.show_short_message(_("Готово"), f"{_('Авторизация обновлена')}: {remote_name}")
        else:
            err_txt = res.get("err") or ""
            self.show_short_message(
                _("Ошибка"),
                f"{_('Не удалось обновить авторизацию')}:\n{err_txt}",
                wx.ICON_ERROR,
            )

    def on_add_provider(self, e):
        providers = load_rclone_providers()
        if not providers:
            self.show_short_message(_("Ошибка"), _("Не удалось получить список сервисов из rclone."), wx.ICON_ERROR)
            return

        dlg = SelectProviderDlg(self, providers)
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return

        provider = dlg.get_selected_provider()
        dlg.Destroy()
        if not provider:
            return

        name = provider.get("Name", "")
        desc = provider.get("Description") or name

        if name == "mailru":
            self.add_mailru(None)
        elif name == "mega":
            self.add_mega(None)
        elif name in SIMPLE_OAUTH_PROVIDERS:
            self.add_oauth(name, desc)
        else:
            self.add_generic_provider(provider)

    def _snapshot_remote_section(self, name):
        try:
            cfg = configparser.ConfigParser()
            cfg.optionxform = str
            cfg.read(CONF_PATH, encoding="utf-8")
            if cfg.has_section(name):
                return list(cfg.items(name))
        except Exception:
            pass
        return None

    def _restore_or_delete_remote_section(self, name, backup_section=None, overwrite=False):
        try:
            if overwrite and backup_section is not None:
                cfg = configparser.ConfigParser()
                cfg.optionxform = str
                cfg.read(CONF_PATH, encoding="utf-8")
                if cfg.has_section(name):
                    cfg.remove_section(name)
                cfg.add_section(name)
                for k, v in backup_section:
                    cfg.set(name, k, v)
                with open(CONF_PATH, "w", encoding="utf-8") as f:
                    cfg.write(f)
                save_config_now()
            elif not overwrite:
                run_rclone(["config", "delete", name])
                remove_remote_from_order(name)
        except Exception:
            pass

    def _validate_generic_dlg(self, win, allow_existing=False):
        name, params, missing = win.get_values()
        if not allow_existing and name:
            ok, err = validate_remote_name(name)
            if not ok:
                return (_("Ошибка"), err, win.name_ctrl)
            if self.remote_name_exists(name):
                return (
                    _("Ошибка"),
                    _("Диск с таким именем уже есть.\nИзмените имя или нажмите Отмена."),
                    win.name_ctrl,
                )
        if missing:
            first_missing = next((c for opt_n, c, req in win.field_controls if req and not c.GetValue().strip()), win.name_ctrl)
            return (
                _("Ошибка"),
                f"{_('Заполните обязательные поля')}: {', '.join(missing)}",
                first_missing,
            )
        return None

    def _build_generic_create_cmd(self, name, backend_type, params):
        cmd = ["config", "create", name, backend_type, "--obscure"]
        for k, v in params.items():
            cmd += [k, v]
        return cmd

    def _format_generic_setup_error(self, backend_type, err_cfg):
        err_low = (err_cfg or "").lower()
        if backend_type == "iclouddrive":
            if "-900007" in err_low or "authsrpinit" in err_low or "http error 423" in err_low or "http error 429" in err_low:
                return _(
                    "Сервер Apple временно ограничил попытки входа (код -900007 / защита учётной записи).\n"
                    "Подождите 15–30 минут перед следующей попыткой (не нажимайте «ОК» много раз подряд), "
                    "войдите на icloud.com в браузере и при необходимости отключите VPN."
                )
            if "incorrect username or password" in err_low or "401" in err_low:
                return _(
                    "Неверный Apple ID или пароль (ошибка 401).\n"
                    "Для iCloud используйте основной пароль от Apple ID (пароль для приложений не подходит) "
                    "и убедитесь, что в настройках Apple ID включён «Доступ к данным iCloud в интернете»."
                )
            if "409" in err_low or "x-apple-edp" in err_low or "advanced data protection" in err_low:
                return _(
                    "Apple отклонил подтверждение 2FA (ошибка 409 / защита данных iCloud).\n"
                    "Проверьте, что в настройках Apple ID включён «Доступ к данным iCloud в интернете» и выключена «Расширенная защита данных». "
                    "При повторяющейся ошибке 409 переключите ветку rclone на «Бета» в Настройках."
                )
            if 'unknown state "authenticate"' in err_low or "2fa codes can't be blank" in err_low:
                return _(
                    "Вход в iCloud Drive не завершён (не передан код 2FA или сессия сброшена).\n"
                    "Если код не приходит на устройство Apple, введите «sms» в окне запроса 2FA или переключите ветку rclone на «Бета» в Настройках."
                )
            if "trust token" in err_low or "reauth" in err_low:
                return _(
                    "Сессия iCloud устарела или не завершена. Повторите вход или используйте «Переавторизовать»."
                )
        return err_cfg

    def _show_generic_setup_error(self, backend_type, name, err_cfg, parent=None):
        logger.log_error(f"Generic provider setup failed ({backend_type}/{name}): {err_cfg}")
        err_display = self._format_generic_setup_error(backend_type, err_cfg)
        wx.MessageBox(
            f"{_('Не удалось добавить диск')}:\n{err_display}",
            _("Ошибка"),
            wx.OK | wx.ICON_ERROR,
            parent=parent or self,
        )

    def add_generic_provider(self, provider):
        d = GenericProviderDlg(self, provider)
        backend_type = provider.get("Name", "")
        accessible_helper.speak(_("Оставьте имя диска пустым, чтобы подставились сервис и логин."))

        _bind_dialog_validator(d, lambda win: self._validate_generic_dlg(win, allow_existing=False))

        while True:
            if d.ShowModal() != wx.ID_OK:
                d.Destroy()
                return

            name, params, missing = d.get_values()
            if not name:
                login_hint = params.get("user") or params.get("username") or params.get("apple_id") or ""
                name = build_auto_remote_name(backend_type, login_hint, self.get_existing_remote_names())

            cmd = self._build_generic_create_cmd(name, backend_type, params)
            ok_cfg, err_cfg = self._execute_generic_or_icloud_config(
                CONF_PATH, name, backend_type, cmd, params=params, overwrite=False
            )
            if not ok_cfg:
                if not err_cfg:
                    continue
                self._show_generic_setup_error(backend_type, name, err_cfg, parent=d)
                continue

            append_remote_to_order(name)
            save_config_now()
            accessible_helper.speak(f"{_('Диск добавлен')}: {name}")
            self.refresh()
            if self.GetParent():
                self.GetParent().refresh_remotes()
            d.Destroy()
            return

    def _connect_mailru_remote(self, name, user, password, overwrite=False):
        backup_section = self._snapshot_remote_section(name) if overwrite else None
        try:
            stdout, stderr, code = run_rclone_full([
                "config", "create",
                name,
                "mailru",
                "--obscure",
                "user", user,
                "pass", password
            ])
            if code != 0:
                err_raw = stderr or stdout or "rclone error"
                if "401" in err_raw or "authsrpcomplete" in err_raw.lower():
                    raise RuntimeError(
                        _("Неверный логин или пароль приложения Mail.ru (ошибка 401). Используйте пароль для внешнего приложения Mail.ru.")
                    )
                raise RuntimeError(err_raw)

            if not overwrite:
                append_remote_to_order(name)
            save_config_now()
            return True, ""
        except Exception as ex:
            self._restore_or_delete_remote_section(name, backup_section, overwrite=overwrite)
            logger.log_error(f"Mail.ru auth failed ({name}): {ex}")
            return False, f"{_('Не удалось добавить Mail.ru')}:\n{ex}"

    def add_mailru(self, e):
        from dialogs import MailruDlg

        def _validate_mailru(win):
            name = win.n.GetValue().strip()
            user = win.e.GetValue().strip()
            password = win.p.GetValue()
            if not user or not password:
                return (_("Mail.ru"), _("Заполните логин и пароль."), win.e if not user else win.p)
            if name:
                ok, err = validate_remote_name(name)
                if not ok:
                    return (_("Mail.ru"), err, win.n)
                if self.remote_name_exists(name):
                    return (_("Ошибка"), _("Диск с таким именем уже есть.\nИзмените имя или нажмите Отмена."), win.n)
            return None

        d = MailruDlg(self, validator=_validate_mailru)
        accessible_helper.speak(_("Оставьте имя диска пустым, чтобы подставились сервис и логин."))

        if d.ShowModal() != wx.ID_OK:
            d.Destroy()
            return

        name = d.n.GetValue().strip()
        user = d.e.GetValue().strip()
        password = d.p.GetValue()
        d.Destroy()
        if not name:
            name = build_auto_remote_name("mailru", user, self.get_existing_remote_names())

        ok, err_msg = self._connect_mailru_remote(name, user, password, overwrite=False)
        if ok:
            accessible_helper.speak(f"{_('Диск добавлен')}: {name}")
            self.refresh()
            if self.GetParent():
                self.GetParent().refresh_remotes()
            self.show_short_message(_("Mail.ru"), _("Mail.ru успешно добавлен."))
        elif err_msg:
            self.show_short_message(_("Ошибка"), err_msg, wx.ICON_ERROR)

    def _prompt_mega_2fa(self, invalid_last=False):
        prompt = _(
            "На аккаунте Mega включена двухфакторная аутентификация (2FA).\n"
            "Введите актуальный одноразовый код из приложения-аутентификатора.\n\n"
            "Примечание: перед первым входом через программу нужно хотя бы раз войти в аккаунт Mega через браузер."
        )
        if invalid_last:
            prompt = f"{_('Код 2FA не подошёл или устарел. Введите новый код:')}\n\n{prompt}"
        dlg = wx.TextEntryDialog(self, prompt, _("Mega: двухфакторная аутентификация"), "")
        apply_theme(dlg)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return None
            return dlg.GetValue().strip()
        finally:
            dlg.Destroy()

    def _cleanup_mega_one_time_2fa(self, name):
        try:
            cfg = configparser.ConfigParser()
            cfg.optionxform = str
            cfg.read(CONF_PATH, encoding="utf-8")
            if cfg.has_section(name) and cfg.has_option(name, "session_id") and cfg.has_option(name, "2fa"):
                cfg.remove_option(name, "2fa")
                with open(CONF_PATH, "w", encoding="utf-8") as f:
                    cfg.write(f)
        except Exception:
            pass

    def _connect_mega_remote(self, name, user, password, twofa="", overwrite=False):
        backup_section = None
        if overwrite:
            try:
                cfg = configparser.ConfigParser()
                cfg.optionxform = str
                cfg.read(CONF_PATH, encoding="utf-8")
                if cfg.has_section(name):
                    backup_section = list(cfg.items(name))
            except Exception:
                backup_section = None

        def _restore_or_cleanup():
            try:
                if overwrite and backup_section is not None:
                    cfg = configparser.ConfigParser()
                    cfg.optionxform = str
                    cfg.read(CONF_PATH, encoding="utf-8")
                    if cfg.has_section(name):
                        cfg.remove_section(name)
                    cfg.add_section(name)
                    for k, v in backup_section:
                        cfg.set(name, k, v)
                    with open(CONF_PATH, "w", encoding="utf-8") as f:
                        cfg.write(f)
                    save_config_now()
                elif not overwrite:
                    run_rclone(["config", "delete", name])
                    remove_remote_from_order(name)
            except Exception:
                pass

        try:
            logger.log(f"UI: Creating Mega remote: {name}")
            create_cmd = [
                "config", "create",
                name,
                "mega",
                "--obscure",
                "user", user,
                "pass", password,
            ]
            if twofa:
                create_cmd += ["2fa", twofa]

            stdout, stderr, code = run_rclone_full(create_cmd)
            if code != 0:
                raise RuntimeError(stderr or stdout or "rclone error")

            check_out, check_err, check_code = run_rclone_full(["lsd", f"{name}:", "--max-depth", "1"])
            invalid_2fa = False
            while check_code != 0:
                err_txt = (check_err or check_out or "").strip()
                err_low = err_txt.lower()
                is_mfa_err = (
                    "multi-factor authentication" in err_low
                    or "2fa" in err_low
                    or "two-factor" in err_low
                    or "totp" in err_low
                )
                if not is_mfa_err:
                    raise RuntimeError(err_txt or "validation failed")

                new_code = self._prompt_mega_2fa(invalid_last=invalid_2fa or bool(twofa))
                if new_code is None:
                    _restore_or_cleanup()
                    return False, ""
                if not new_code:
                    invalid_2fa = True
                    continue

                twofa = new_code
                u_out, u_err, u_code = run_rclone_full(["config", "update", name, "2fa", twofa])
                if u_code != 0:
                    raise RuntimeError(u_err or u_out or "config update failed")
                check_out, check_err, check_code = run_rclone_full(["lsd", f"{name}:", "--max-depth", "1"])
                invalid_2fa = True

            self._cleanup_mega_one_time_2fa(name)
            if not overwrite:
                append_remote_to_order(name)
            save_config_now()
            return True, ""
        except Exception as ex:
            _restore_or_cleanup()
            logger.log_error(f"Mega auth failed ({name}): {ex}")
            logger.log(f"UI: Mega auth failed: {ex}")
            ex_low = str(ex).lower()
            if "multi-factor authentication" in ex_low:
                return False, _(
                    "Аккаунт Mega требует двухфакторную аутентификацию (2FA).\n"
                    "Введите актуальный одноразовый код 2FA (предварительно хотя бы раз войдите в Mega через браузер)."
                )
            return False, _("Не удалось войти в Mega.\nПроверьте логин, пароль и код 2FA.")

    def add_mega(self, e):
        d = MegaDlg(self)

        def _validate_mega(win):
            name = win.name.GetValue().strip()
            user = win.user.GetValue().strip()
            password = win.password.GetValue()
            if not user or not password:
                return (_("Mega"), _("Заполните логин и пароль."), win.user if not user else win.password)
            if name:
                ok, err = validate_remote_name(name)
                if not ok:
                    return (_("Mega"), err, win.name)
                if self.remote_name_exists(name):
                    return (_("Ошибка"), _("Диск с таким именем уже есть.\nИзмените имя или нажмите Отмена."), win.name)
            return None

        _bind_dialog_validator(d, _validate_mega)
        accessible_helper.speak(_("Оставьте имя диска пустым, чтобы подставились сервис и логин."))

        if d.ShowModal() != wx.ID_OK:
            d.Destroy()
            return

        name = d.name.GetValue().strip()
        user = d.user.GetValue().strip()
        password = d.password.GetValue()
        twofa = d.twofa.GetValue().strip()
        d.Destroy()
        if not name:
            name = build_auto_remote_name("mega", user, self.get_existing_remote_names())

        ok, err_msg = self._connect_mega_remote(name, user, password, twofa=twofa, overwrite=False)
        if ok:
            accessible_helper.speak(f"{_('Диск добавлен')}: {name}")
            self.refresh()
            if self.GetParent():
                self.GetParent().refresh_remotes()
            self.show_short_message(_("Mega"), _("Mega успешно добавлен."))
        elif err_msg:
            self.show_short_message(_("Mega"), err_msg, wx.ICON_ERROR)

    def add_oauth(self, backend_type, backend_label):
        d = OAuthNameDlg(self, backend_label, backend_type=backend_type)

        def _validate_oauth(win):
            user_name = win.name.GetValue().strip() if win.name else ""
            if user_name:
                ok, err = validate_remote_name(user_name)
                if not ok:
                    return (_("Добавить"), err, win.name)
                if self.remote_name_exists(user_name):
                    return (_("Ошибка"), _("Диск с таким именем уже есть.\nИзмените имя или нажмите Отмена."), win.name)
            return None

        d._extra_validator = _validate_oauth
        accessible_helper.speak(_("Оставьте имя диска пустым, чтобы подставились сервис и логин."))

        if d.ShowModal() != wx.ID_OK:
            d.Destroy()
            return

        user_name = d.name.GetValue().strip()
        client_id = d.get_client_id()
        client_secret = d.get_client_secret()
        d.Destroy()
        self.run_oauth_isolated(
            user_name,
            backend_type,
            backend_label,
            client_id=client_id,
            client_secret=client_secret,
        )
        return

    def build_oauth_command(self, tmp_conf, tmp_section, backend_type, client_id="", client_secret=""):
        cmd = [RCLONE_EXE, "--config", tmp_conf, "config", "create", tmp_section, backend_type]

        if client_id:
            cmd += ["client_id", client_id]
        if client_secret:
            cmd += ["client_secret", client_secret]

        if backend_type == "yandex":
            cmd += ["auth_url", YANDEX_FORCE_AUTH_URL]
        elif backend_type == "drive":
            cmd += ["auth_url", GOOGLE_AUTH_URL]
        elif backend_type == "onedrive":
            cmd += ["auth_url", ONEDRIVE_AUTH_URL]

        return cmd

    def _run_ui_dialog(self, ask_fn, fallback_val, parent_win=None):
        holder = {"val": fallback_val}
        win = parent_win or self
        if wx.IsMainThread():
            ask_fn(win, holder)
            return holder["val"]
        ev = threading.Event()

        def _wrapped():
            try:
                ask_fn(win, holder)
            finally:
                ev.set()

        wx.CallAfter(_wrapped)
        ev.wait(timeout=300)
        return holder["val"]

    def _terminate_proc_tree(self, state):
        state["cancelled"] = True
        proc = state.get("proc")
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                si = subprocess.STARTUPINFO()
                si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = 0
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], startupinfo=si)
            except Exception:
                pass

    def _run_with_wait_dialog(self, backend_label, wait_text, work_fn):
        state = {"proc": None, "cancelled": False}
        wait_dlg = OAuthWaitDlg(self, backend_label, lambda: self._terminate_proc_tree(state), wait_text=wait_text)
        result = {"ok": False, "err": "", "cancelled": False}

        def worker():
            try:
                ok, err = work_fn(state, wait_dlg)
                result["ok"] = bool(ok)
                result["err"] = err or ""
            except Exception as ex:
                result["ok"] = False
                result["err"] = str(ex)
            finally:
                result["cancelled"] = bool(state.get("cancelled"))
                wx.CallAfter(lambda: wait_dlg.IsModal() and wait_dlg.EndModal(wx.ID_OK))

        threading.Thread(target=worker, daemon=True).start()
        wait_dlg.ShowModal()
        wait_dlg.Destroy()
        if state.get("cancelled"):
            result["cancelled"] = True
        return result

    def _prompt_interactive_stdin_line(self, buf_text, backend_label, parent_win=None):
        low = buf_text.lower()
        lines = [ln.strip() for ln in buf_text.splitlines() if ln.strip()]
        if not lines:
            return None, False
        last = lines[-1].lower()

        is_prompt = (
            last.endswith((">", "?", ":", ")"))
            or any(
                k in low
                for k in (
                    "enter a value",
                    "enter a string",
                    "enter your",
                    "choose an alternative",
                    "choose a number",
                    "edit advanced config",
                    "keep this",
                    "already have a token",
                    "2fa",
                    "sms",
                    "verification code",
                    "password",
                )
            )
        )
        if not is_prompt:
            return None, False

        if last.startswith(("notice:", "info :", "debug :", "error :")) and not any(
            k in low for k in ("enter ", "2fa", "sms", "verification code", "y/n", ">")
        ):
            return None, False

        if "edit advanced config?" in low:
            return "n", True
        if (
            "keep this" in low
            or "already have a token" in low
            or "type in my own password" in low
            or "use auto config" in low
        ):
            return "y", True

        if "iclouddrive" in backend_label.lower() or "icloud" in backend_label.lower() or any(
            k in low for k in ("2fa", "sms", "verification code", "trusted device", "hsa2")
        ):
            is_pwd = "password" in low and not any(k in low for k in ("2fa", "sms", "verification code", "code"))
            if is_pwd:
                prompt = f"{backend_label}: {_('Введите пароль от аккаунта:')}"
            elif "icloud" in backend_label.lower() or "2fa" in low or "sms" in low or "verification code" in low:
                prompt = _(
                    "Введите одноразовый код подтверждения (2FA).\n"
                    "Для iCloud введите 6-значный код с устройства Apple или «sms», чтобы запросить код по SMS:"
                )
            else:
                prompt = "\n".join(lines[-4:])
        else:
            is_pwd = "password" in low
            prompt = "\n".join(lines[-4:])

        title = f"{backend_label}: {_('Ввод параметра')}"

        def ask_fn(win, holder):
            if win and not win.IsBeingDeleted():
                if is_pwd:
                    dlg = wx.PasswordEntryDialog(win, prompt, title, "")
                else:
                    dlg = wx.TextEntryDialog(win, prompt, title, "")
                apply_theme(dlg)
                if dlg.ShowModal() == wx.ID_OK:
                    holder["val"] = dlg.GetValue().strip()
                else:
                    holder["val"] = None
                dlg.Destroy()

        ans = self._run_ui_dialog(ask_fn, None, parent_win=parent_win)
        return ans, True

    def _run_rclone_interactive_stdin(self, conf_path, cmd_args, backend_label, state=None, parent_win=None):
        """
        Запускает `rclone` в одном непрерывном интерактивном процессе (без `--non-interactive`),
        обрабатывая 2FA/SMS/подтверждения через stdin без потери сессии в памяти (критично для iCloud).
        """
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0

        full_cmd = [RCLONE_EXE, "--config", conf_path, *cmd_args]
        try:
            proc = subprocess.Popen(
                full_cmd,
                startupinfo=si,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
            )
        except Exception as ex:
            return False, str(ex)

        if state is not None:
            state["proc"] = proc

        q = queue.Queue()

        def reader():
            fd = proc.stdout.fileno()
            try:
                while True:
                    chunk = os.read(fd, 512)
                    if not chunk:
                        break
                    q.put(chunk.decode("utf-8", errors="ignore"))
            except Exception:
                pass
            finally:
                q.put(None)

        threading.Thread(target=reader, daemon=True).start()

        all_chunks = []
        prompt_buf = ""
        eof = False
        last_rx = time.monotonic()

        while not eof:
            if state and state.get("cancelled"):
                return False, ""
            try:
                item = q.get(timeout=0.15)
                if item is None:
                    eof = True
                else:
                    all_chunks.append(item)
                    prompt_buf += item
                    last_rx = time.monotonic()
            except queue.Empty:
                if proc.poll() is not None and q.empty():
                    break
                if prompt_buf.strip() and (time.monotonic() - last_rx) >= 0.30:
                    ans, handled = self._prompt_interactive_stdin_line(
                        prompt_buf, backend_label, parent_win=parent_win
                    )
                    if handled:
                        if ans is None:
                            self._terminate_proc_tree(state if state is not None else {"proc": proc, "cancelled": False})
                            return False, ""
                        try:
                            proc.stdin.write((ans + "\n").encode("utf-8"))
                            proc.stdin.flush()
                        except Exception:
                            break
                        prompt_buf = ""
                        last_rx = time.monotonic()

        try:
            rc = proc.wait(timeout=15)
        except Exception:
            rc = proc.poll()
        full_out = "".join(all_chunks).strip()
        if state and state.get("cancelled"):
            return False, ""
        if rc == 0:
            return True, ""
        err_lines = [
            ln.strip() for ln in full_out.splitlines()
            if ln.strip() and not ln.strip().startswith(("Usage:", "Flags:", "Use ", "--", "-h,"))
        ]
        detail = "\n".join(err_lines[-6:]) if err_lines else (full_out or _("Авторизация не завершена."))
        logger.log_error(f"rclone interactive step failed ({backend_label}): {detail}")
        return False, detail

    def _copy_remote_section(self, src_conf, src_section, dst_conf, dst_section):
        tmp_cfg = configparser.ConfigParser()
        tmp_cfg.optionxform = str
        tmp_cfg.read(src_conf, encoding="utf-8")
        if not tmp_cfg.has_section(src_section):
            return False

        main_cfg = configparser.ConfigParser()
        main_cfg.optionxform = str
        main_cfg.read(dst_conf, encoding="utf-8")
        if main_cfg.has_section(dst_section):
            main_cfg.remove_section(dst_section)
        main_cfg.add_section(dst_section)
        for k, v in tmp_cfg.items(src_section):
            main_cfg.set(dst_section, k, v)
        with open(dst_conf, "w", encoding="utf-8") as f:
            main_cfg.write(f)
        return True

    def _prompt_nonempty_icloud_2fa(self, parent_win=None, sms_requested=False):
        def ask_fn(win, holder):
            if not win or win.IsBeingDeleted():
                return
            dlg = ICloud2FADlg(win, sms_requested=sms_requested)
            try:
                if dlg.ShowModal() == wx.ID_OK:
                    holder["val"] = dlg.result_value
                else:
                    holder["val"] = None
            finally:
                dlg.Destroy()

        return self._run_ui_dialog(ask_fn, None, parent_win=parent_win)

    def _run_icloud_wizard(self, final_section, params, state=None, parent_win=None):
        """
        Создаёт/переавторизует iCloud в изолированном временном конфиге через интерактивный
        `rclone config` (без терминала и без `--non-interactive`), так как только `rclone config`
        корректно ждёт код 2FA/SMS через stdin в одном процессе.
        """
        fd, tmp_conf = tempfile.mkstemp(prefix="ce_icloud_", suffix=".conf")
        os.close(fd)
        tmp_section = "_icloud_tmp"
        password = params.get("password") or ""
        apple_id = (params.get("apple_id") or "").strip()
        service = (params.get("service") or "drive").strip()

        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0

        try:
            proc = subprocess.Popen(
                [RCLONE_EXE, "--config", tmp_conf, "config"],
                startupinfo=si,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
            )
            if state is not None:
                state["proc"] = proc

            q = queue.Queue()

            def reader():
                fd_out = proc.stdout.fileno()
                try:
                    while True:
                        chunk = os.read(fd_out, 512)
                        if not chunk:
                            break
                        q.put(chunk.decode("utf-8", errors="ignore"))
                except Exception:
                    pass
                finally:
                    q.put(None)

            threading.Thread(target=reader, daemon=True).start()

            stage = 0
            # Stages before Apple SRP auth:
            # 0: New remote ("n")
            # 1: Remote name
            # 2: Storage type ("iclouddrive")
            # 3: service ("drive" / "photos")
            # 4: apple_id
            # 5: password choice ("y")
            # 6: enter password
            # 7: confirm password
            # 8: edit advanced config ("n")
            # 9: post-auth (2FA/SMS prompts, "Keep this" -> "y", "q) Quit" -> "q")
            kept = False
            sms_requested = False
            all_chunks = []
            buf = ""
            eof = False
            last_rx = time.monotonic()

            def _send(val):
                nonlocal buf, last_rx
                proc.stdin.write((val + "\n").encode("utf-8"))
                proc.stdin.flush()
                buf = ""
                last_rx = time.monotonic()

            while not eof:
                if state and state.get("cancelled"):
                    return False, ""
                try:
                    item = q.get(timeout=0.15)
                    if item is None:
                        eof = True
                    else:
                        all_chunks.append(item)
                        buf += item
                        last_rx = time.monotonic()
                except queue.Empty:
                    if proc.poll() is not None and q.empty():
                        break
                    if not buf.strip():
                        continue
                    idle = time.monotonic() - last_rx
                    low = buf.lower()

                    if stage == 0 and "n) new remote" in low and idle >= 0.15:
                        _send("n")
                        stage = 1
                    elif stage == 1 and "enter name for new remote" in low and idle >= 0.15:
                        _send(tmp_section)
                        stage = 2
                    elif stage == 2 and ("type of storage to configure" in low or "(iclouddrive)" in low) and idle >= 0.35:
                        _send("iclouddrive")
                        stage = 3
                    elif stage == 3 and "option service." in low and idle >= 0.15:
                        _send(service)
                        stage = 4
                    elif stage == 4 and "option apple_id." in low and idle >= 0.15:
                        _send(apple_id)
                        stage = 5
                    elif stage == 5 and "option password." in low and "y) yes" in low and idle >= 0.15:
                        _send("y")
                        stage = 6
                    elif stage == 6 and "enter the password:" in low and idle >= 0.15:
                        _send(password)
                        stage = 7
                    elif stage == 7 and "confirm the password:" in low and idle >= 0.15:
                        _send(password)
                        stage = 8
                    elif stage == 8 and "edit advanced config?" in low and idle >= 0.15:
                        _send("n")
                        stage = 9
                    elif stage >= 9 and idle >= 0.30:
                        if "keep this" in low and ("y) yes" in low or "y/e/d" in low):
                            _send("y")
                            kept = True
                        elif kept and "q) quit config" in low:
                            _send("q")
                        elif "edit advanced config?" in low:
                            _send("n")
                        elif "already have a token" in low or "use auto config" in low:
                            _send("y")
                        else:
                            lines = [ln.strip() for ln in buf.splitlines() if ln.strip()]
                            last = lines[-1].lower() if lines else ""
                            is_waiting_for_2fa = (
                                "enter a value" in low
                                or "enter a string" in low
                                or "option " in low
                                or "verification code" in low
                                or last.endswith((">", "?"))
                                or ("2fa" in low and not last.startswith("202"))
                            )
                            if is_waiting_for_2fa:
                                code_val = self._prompt_nonempty_icloud_2fa(
                                    parent_win=parent_win,
                                    sms_requested=sms_requested,
                                )
                                if code_val is None:
                                    self._terminate_proc_tree(state if state is not None else {"proc": proc, "cancelled": False})
                                    return False, ""
                                if code_val.lower() == "sms":
                                    sms_requested = True
                                _send(code_val)

            try:
                rc = proc.wait(timeout=15)
            except Exception:
                rc = proc.poll()

            if state and state.get("cancelled"):
                return False, ""

            full_out = "".join(all_chunks)
            if password:
                full_out = full_out.replace(password, "<redacted>")

            if rc == 0:
                val_res = subprocess.run(
                    [RCLONE_EXE, "--config", tmp_conf, "lsd", f"{tmp_section}:", "--max-depth", "1"],
                    startupinfo=si,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                    timeout=25,
                )
                if val_res.returncode != 0:
                    err_lsd = (val_res.stderr or val_res.stdout or "iCloud validation failed").strip()
                    return False, err_lsd
                if self._copy_remote_section(tmp_conf, tmp_section, CONF_PATH, final_section):
                    save_config_now()
                    return True, ""
                return False, _("Не удалось сохранить данные авторизации.")

            err_lines = [
                ln.strip() for ln in full_out.splitlines()
                if ln.strip() and not ln.strip().startswith(("Usage:", "Flags:", "Use ", "--", "-h,"))
            ]
            detail = "\n".join(err_lines[-8:]) if err_lines else _("Авторизация не завершена.")
            logger.log_error(f"iCloud wizard failed ({final_section}): {detail}")
            return False, detail
        except Exception as ex:
            if state and state.get("cancelled"):
                return False, ""
            return False, str(ex)
        finally:
            try:
                if os.path.exists(tmp_conf):
                    os.remove(tmp_conf)
            except Exception:
                pass

    def _execute_generic_or_icloud_config(self, conf_path, name, backend_type, cmd, params=None, overwrite=False):
        backup_section = self._snapshot_remote_section(name) if overwrite else None

        def worker(state, wait_dlg):
            if backend_type == "iclouddrive":
                return self._run_icloud_wizard(
                    final_section=name,
                    params=params or {},
                    state=state,
                    parent_win=wait_dlg,
                )
            return self._execute_rclone_config_steps(
                conf_path=conf_path,
                section_name=name,
                backend_type=backend_type,
                initial_args=cmd,
                backend_label=backend_type,
                state=state,
                parent_win=wait_dlg,
            )

        label = "iCloud Drive" if backend_type == "iclouddrive" else backend_type
        wait_msg = _("Выполняется авторизация... Следуйте запросам на экране.")
        res = self._run_with_wait_dialog(label, wait_msg, worker)
        if not res.get("ok"):
            if backend_type != "iclouddrive":
                self._restore_or_delete_remote_section(name, backup_section, overwrite=overwrite)
            if res.get("cancelled"):
                return False, ""
            return False, res.get("err") or _("Авторизация не завершена.")
        return True, ""

    def _choose_config_option_sync(self, opt, backend_label, parent_win=None):
        """
        Выбирает ответ для шага rclone `--non-interactive`.
        Поддерживает выбор из списка (например, OneDrive) и ввод кода 2FA / пароля,
        безопасно работая как из фонового потока, так и из главного UI-потока.
        """
        opt_name = (opt.get("Name") or "").strip()
        examples = opt.get("Examples") or []
        default_val = opt.get("Default")
        help_txt = (opt.get("Help") or opt_name).strip()

        if opt_name in ("config_shared_client_id", "config_is_local", "config_refresh_token"):
            return "true"

        def _run_ui_ask(ask_fn, fallback_val):
            return self._run_ui_dialog(ask_fn, fallback_val, parent_win=parent_win)

        if isinstance(examples, list) and len(examples) > 1:
            labels = []
            values = []
            default_idx = 0
            for idx, ex in enumerate(examples):
                val = "" if ex.get("Value") is None else str(ex.get("Value"))
                hlp = (ex.get("Help") or "").strip()
                lbl = f"{hlp} ({val})" if hlp and hlp != val else (hlp or val)
                labels.append(lbl)
                values.append(val)
                if default_val is not None and val == str(default_val):
                    default_idx = idx

            title = f"{backend_label}: {_('Выбор параметра')}"
            prompt = help_txt.splitlines()[0]

            def ask_choice(win, holder):
                if win and not win.IsBeingDeleted():
                    dlg = wx.SingleChoiceDialog(win, prompt, title, labels)
                    apply_theme(dlg)
                    dlg.SetSelection(default_idx)
                    if dlg.ShowModal() == wx.ID_OK:
                        sel = dlg.GetSelection()
                        if 0 <= sel < len(values):
                            holder["val"] = values[sel]
                    else:
                        holder["val"] = None
                    dlg.Destroy()

            return _run_ui_ask(ask_choice, values[default_idx] if values else "")

        if isinstance(examples, list) and len(examples) == 1:
            val = examples[0].get("Value")
            return "" if val is None else str(val)

        if isinstance(default_val, bool):
            return "true" if default_val else "false"

        opt_low = opt_name.lower()
        help_low = help_txt.lower()
        needs_prompt = (
            bool(opt.get("IsPassword"))
            or any(k in opt_low or k in help_low for k in ("2fa", "two-factor", "two factor", "otp", "totp", "code", "token", "pin"))
            or (default_val is None or str(default_val) == "")
        )
        if needs_prompt and opt_name and not opt_name.startswith("config_confirm"):
            title = f"{backend_label}: {_('Ввод параметра')}"
            prompt = help_txt.splitlines()[0] if help_txt else opt_name
            init_val = "" if default_val is None else str(default_val)
            is_pwd = bool(opt.get("IsPassword"))

            def ask_text(win, holder):
                if win and not win.IsBeingDeleted():
                    if is_pwd:
                        dlg = wx.PasswordEntryDialog(win, prompt, title, init_val)
                    else:
                        dlg = wx.TextEntryDialog(win, prompt, title, init_val)
                    apply_theme(dlg)
                    if dlg.ShowModal() == wx.ID_OK:
                        holder["val"] = dlg.GetValue().strip()
                    else:
                        holder["val"] = None
                    dlg.Destroy()

            return _run_ui_ask(ask_text, init_val)

        if default_val is not None:
            return str(default_val)
        return ""

    def _execute_rclone_config_steps(
        self,
        conf_path,
        section_name,
        backend_type,
        initial_args,
        backend_label,
        state=None,
        parent_win=None,
    ):
        """
        Выполняет `rclone config create` в режиме `--non-interactive --continue`,
        корректно проходя многошаговую авторизацию (OneDrive, Google Drive, Zoho и др.).
        """
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0

        cmd = [RCLONE_EXE, "--config", conf_path, *initial_args, "--non-interactive"]
        for _step in range(25):
            if state and state.get("cancelled"):
                return False, ""
            proc = subprocess.Popen(
                cmd,
                startupinfo=si,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="ignore",
            )
            if state is not None:
                state["proc"] = proc
            stdout_txt, stderr_txt = proc.communicate()

            if state and state.get("cancelled"):
                return False, ""
            if proc.returncode != 0:
                detail = (stderr_txt or stdout_txt or _("Авторизация не завершена.")).strip()
                logger.log_error(f"rclone config step failed ({backend_type}): {detail}")
                return False, detail

            raw = (stdout_txt or "").strip()
            if not raw:
                return True, ""

            try:
                resp = json.loads(raw)
            except Exception:
                return True, ""

            rstate = (resp.get("State") or "").strip()
            if not rstate:
                return True, ""

            opt = resp.get("Option") or {}
            ans = self._choose_config_option_sync(opt, backend_label, parent_win=parent_win)
            if ans is None:
                return False, _("Авторизация отменена")

            cmd = [
                RCLONE_EXE,
                "--config", conf_path,
                "config", "create",
                section_name, backend_type,
                "--non-interactive",
                "--continue",
                "--state", rstate,
                "--result", str(ans),
            ]

        return False, _("Превышено число шагов настройки rclone.")

    def _run_generic_config_flow(self, conf_path, section_name, backend_type, config_args):
        return self._execute_rclone_config_steps(
            conf_path=conf_path,
            section_name=section_name,
            backend_type=backend_type,
            initial_args=config_args,
            backend_label=backend_type,
            state=None,
            parent_win=self,
        )

    def run_oauth_isolated(self, user_name, backend_type, backend_label, overwrite=False, client_id="", client_secret=""):
        fd, tmp_conf = tempfile.mkstemp(prefix="ce_oauth_", suffix=".conf")
        os.close(fd)
        tmp_section = "_oauth_tmp"

        state = {"proc": None, "cancelled": False}
        wait_dlg = OAuthWaitDlg(self, backend_label, lambda: self._terminate_proc_tree(state))
        accessible_helper.speak(_("Открыт браузер для авторизации..."))
        outcome = {"ok": False, "err": "", "name": user_name}

        def worker():
            cmd = self.build_oauth_command(
                tmp_conf,
                tmp_section,
                backend_type,
                client_id=client_id,
                client_secret=client_secret,
            )
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0

            safe_log_cmd = []
            hide_next = False
            for part in cmd:
                if hide_next:
                    safe_log_cmd.append("<redacted>")
                    hide_next = False
                elif part == "client_secret":
                    safe_log_cmd.append(part)
                    hide_next = True
                else:
                    safe_log_cmd.append(part)
            logger.log(f"UI: Launching isolated OAuth: {' '.join(safe_log_cmd)}")
            ok = False
            err_msg = ""
            final_name = user_name

            try:
                initial_args = cmd[3:]  # strip RCLONE_EXE, --config, tmp_conf
                ok_steps, step_err = self._execute_rclone_config_steps(
                    conf_path=tmp_conf,
                    section_name=tmp_section,
                    backend_type=backend_type,
                    initial_args=initial_args,
                    backend_label=backend_label,
                    state=state,
                    parent_win=wait_dlg,
                )

                if state["cancelled"]:
                    err_msg = ""
                elif not ok_steps:
                    err_msg = (step_err or _("Авторизация не завершена.")).strip()
                else:
                    # Проверяем доступ на временном конфиге
                    val_res = subprocess.run(
                        [RCLONE_EXE, "--config", tmp_conf, "lsd", f"{tmp_section}:", "--max-depth", "1"],
                        startupinfo=si,
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="ignore",
                        timeout=25,
                    )
                    if val_res.returncode != 0:
                        err_msg = (val_res.stderr or _("Не удалось проверить доступ к диску после авторизации.")).strip()
                        logger.log_error(f"OAuth validation lsd failed ({backend_type}): {err_msg}")
                    else:
                        if not final_name:
                            login = _extract_login_from_userinfo(tmp_conf, tmp_section, backend_type)
                            final_name = build_auto_remote_name(backend_type, login, self.get_existing_remote_names())

                        # Переносим готовую секцию из временного конфига в основной CONF_PATH
                        if self._copy_remote_section(tmp_conf, tmp_section, CONF_PATH, final_name):
                            append_remote_to_order(final_name)
                            save_config_now()
                            ok = True
                        else:
                            err_msg = _("Не удалось сохранить данные авторизации.")
            except Exception as ex:
                if not state["cancelled"]:
                    err_msg = str(ex)
                    logger.log_error(f"OAuth exception ({backend_type}): {ex}")
            finally:
                try:
                    if os.path.exists(tmp_conf):
                        os.remove(tmp_conf)
                except Exception:
                    pass

            def finish():
                outcome["ok"] = ok
                outcome["err"] = err_msg
                outcome["name"] = final_name
                if wait_dlg and not wait_dlg.IsBeingDeleted() and wait_dlg.IsModal():
                    wait_dlg.EndModal(wx.ID_OK if ok else wx.ID_CANCEL)

            wx.CallAfter(finish)

        threading.Thread(target=worker, daemon=True).start()
        modal_res = wait_dlg.ShowModal()
        wait_dlg.Destroy()

        if state["cancelled"]:
            accessible_helper.speak(_("Авторизация отменена"))
        elif modal_res == wx.ID_OK:
            if backend_type in GOOGLE_OAUTH_PROVIDERS and client_id and client_secret:
                save_google_oauth_creds(client_id, client_secret)
            added_name = outcome.get("name") or ""
            self.refresh()
            if added_name:
                for i, rname in enumerate(self._ordered_remotes):
                    if rname == added_name:
                        self.list.SetSelection(i)
                        break
                self._update_mount_button_label()
            if self.GetParent():
                self.GetParent().refresh_remotes()
            msg = f"{_('Авторизация обновлена')}: {added_name}" if overwrite else f"{_('Диск добавлен')}: {added_name}"
            accessible_helper.speak(msg)
            if overwrite:
                self.show_short_message(_("Готово"), msg)
        else:
            err_txt = outcome.get("err") or _("Авторизация не завершена.")
            if backend_type in GOOGLE_OAUTH_PROVIDERS and "rate_limit_exceeded" in err_txt.lower():
                err_txt += "\n\n" + _(
                    "Совет: общий клиент rclone временно ограничен Google. Вы можете указать свой Client ID / client_secret.json (не забудьте добавить свой адрес в Test users), подождать сброса лимита или пока не добавлять Google-аккаунт."
                )
            self.show_short_message(_("Ошибка"), err_txt, wx.ICON_ERROR)
