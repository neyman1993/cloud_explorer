import wx
import wx.adv
import ctypes
import json
import os
import shutil
import socket
import tempfile
import uuid
import webbrowser
import threading
import sys
import subprocess
import time
from settings import (
    run_rclone,
    run_rclone_full,
    decrypt_config,
    encrypt_config,
    CONF_PATH,
    RCLONE_EXE,
    APP_DIR,
    RESOURCE_DIR,
    sync_remote_order_with_existing,
    get_remote_type,
    LanguageSettingsDlg,
    save_language_setting,
    reload_translations,
    get_current_language,
    get_language_setting,
    get_system_language,
    get_theme_setting,
    save_theme_setting,
    get_auto_update_enabled,
    save_auto_update_enabled,
    get_minimize_to_tray,
    save_minimize_to_tray,
    get_hotkeys,
    save_hotkeys,
    get_sort_settings,
    save_sort_settings,
    get_logging_enabled,
    save_logging_enabled,
    get_rclone_channel,
    save_rclone_channel,
    get_transfer_settings,
    save_transfer_settings,
    get_global_transfer_flags,
    get_custom_temp_dir,
    save_custom_temp_dir,
    get_effective_temp_dir,
    parse_hotkey_str,
    parse_win_hotkey,
    format_key_event,
    APP_VERSION,
    cleanup_rclone_old,
    get_rclone_version,
    check_app_update,
    download_app_update,
    launch_app_update,
    cleanup_prepared_update,
    download_and_launch_app_update,
    get_license_accepted,
    save_license_accepted,
    get_saved_mounts,
    save_mount_entry,
    remove_mount_entry,
    apply_theme,
    set_autostart_enabled,
    check_rclone_update,
    run_rclone_selfupdate,
    _,
)
from dialogs import InputDlg, TransferProgressDlg
from disk_manager import DiskManager
from mount_manager import (
    MountManager,
    WinFspDlg,
    check_winfsp_update,
    download_and_run_winfsp_msi,
    get_free_drive_letters,
    handle_cli_link,
    is_winfsp_installed,
    prompt_and_install_winfsp,
)
from tree_dlg import TreeDialog
import accessible_helper
import logger


class PropertiesDlg(wx.Dialog):
    def __init__(self, parent, text, remote_path=None, extra_flags=None):
        super().__init__(parent, title=_("Свойства"), size=(540, 400), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._base_text = text

        v = wx.BoxSizer(wx.VERTICAL)

        display_text = text
        if remote_path:
            display_text = f"{text}\n\n{_('Контрольные суммы')}: {_('вычисление...')}"

        self.editor = wx.TextCtrl(
            self,
            value=display_text,
            style=wx.TE_MULTILINE | wx.TE_READONLY
        )
        v.Add(self.editor, 1, wx.EXPAND | wx.ALL, 10)

        self.btn_close = wx.Button(self, wx.ID_CLOSE, _("Закрыть"))
        self.btn_close.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        v.Add(self.btn_close, 0, wx.ALIGN_CENTER | wx.BOTTOM, 10)

        self.SetSizer(v)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)
        apply_theme(self)

        if remote_path:
            threading.Thread(
                target=self._fetch_hashes,
                args=(remote_path, list(extra_flags or [])),
                daemon=True,
            ).start()

    def _fetch_hashes(self, remote_path, extra_flags):
        args = ["lsjson", "--hash", "--stat", *extra_flags, remote_path]
        out, err_unused, code = run_rclone_full(args, timeout=45)
        hash_lines = []
        if code == 0 and out:
            try:
                info = json.loads(out)
                hashes = info.get("Hashes") if isinstance(info, dict) else None
                if isinstance(hashes, dict):
                    for k, val in hashes.items():
                        if val:
                            hash_lines.append(f"{k.upper()}: {val}")
            except Exception:
                pass
        if hash_lines:
            new_text = f"{self._base_text}\n\n{_('Контрольные суммы')}:\n" + "\n".join(hash_lines)
        else:
            new_text = f"{self._base_text}\n\n{_('Контрольные суммы')}: {_('не поддерживаются или недоступны')}"
        wx.CallAfter(self._update_editor_text, new_text)

    def _update_editor_text(self, new_text):
        if self and not self.IsBeingDeleted() and self.editor:
            pos = self.editor.GetInsertionPoint()
            self.editor.ChangeValue(new_text)
            self.editor.SetInsertionPoint(min(pos, len(new_text)))

    def on_char_hook(self, e):
        key = e.GetKeyCode()
        if key == wx.WXK_ESCAPE:
            self.Close()
        else:
            e.Skip()


class PublicLinkExpireDlg(wx.Dialog):
    """Диалог выбора срока действия публичной ссылки rclone."""

    def __init__(self, parent):
        super().__init__(parent, title=_("Публичная ссылка со сроком"), size=(400, 185), style=wx.DEFAULT_DIALOG_STYLE)
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(wx.StaticText(self, label=_("Срок действия ссылки (например 1h, 1d, 7d, 30d):")), 0, wx.ALL, 10)
        self._presets = ["1h", "1d", "7d", "30d"]
        labels = [
            f"1h ({_('1 час')})",
            f"1d ({_('1 день')})",
            f"7d ({_('7 дней')})",
            f"30d ({_('30 дней')})",
        ]
        self.combo = wx.ComboBox(self, value="7d", choices=labels, style=wx.CB_DROPDOWN)
        self.combo.SetSelection(2)
        v.Add(self.combo, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        v.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 12)
        self.SetSizer(v)
        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("ОК"))
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))
        apply_theme(self)

    def get_duration(self):
        sel = self.combo.GetSelection()
        if 0 <= sel < len(self._presets) and "(" in self.combo.GetValue():
            return self._presets[sel]
        return self.combo.GetValue().strip().split()[0] if self.combo.GetValue().strip() else "7d"


class DedupeDlg(wx.Dialog):
    """Диалог параметров поиска и обработки дубликатов (rclone dedupe)."""

    def __init__(self, parent, remote_name, cur_path):
        super().__init__(parent, title=_("Поиск и удаление дубликатов"), size=(480, 340), style=wx.DEFAULT_DIALOG_STYLE)
        v = wx.BoxSizer(wx.VERTICAL)

        scope_label = f"{remote_name}:/{cur_path}" if cur_path else f"{remote_name}:/"
        v.Add(wx.StaticText(self, label=_("Область проверки:")), 0, wx.LEFT | wx.TOP, 10)
        self.scope_combo = wx.ComboBox(
            self,
            choices=[
                f"{_('Текущая папка')} ({scope_label})",
                f"{_('Весь диск')} ({remote_name}:/)",
            ],
            style=wx.CB_READONLY,
        )
        self.scope_combo.SetSelection(0)
        v.Add(self.scope_combo, 0, wx.EXPAND | wx.ALL, 8)

        v.Add(wx.StaticText(self, label=_("Как искать дубликаты:")), 0, wx.LEFT | wx.TOP, 6)
        self.by_hash_combo = wx.ComboBox(
            self,
            choices=[
                _("По имени файла (актуально для Google Диска)"),
                _("По содержимому / хешу (--by-hash)"),
            ],
            style=wx.CB_READONLY,
        )
        self.by_hash_combo.SetSelection(0)
        v.Add(self.by_hash_combo, 0, wx.EXPAND | wx.ALL, 8)

        v.Add(wx.StaticText(self, label=_("Действие с дубликатами:")), 0, wx.LEFT | wx.TOP, 6)
        self.modes = ["list", "rename", "newest", "oldest", "largest", "smallest", "skip"]
        mode_labels = [
            _("Только показать список (безопасно, без удаления)"),
            _("Переименовать дубликаты (добавить суффикс)"),
            _("Оставить самый новый, остальные удалить"),
            _("Оставить самый старый, остальные удалить"),
            _("Оставить самый большой, остальные удалить"),
            _("Оставить самый маленький, остальные удалить"),
            _("Удалить только полностью одинаковые (skip)"),
        ]
        self.mode_combo = wx.ComboBox(self, choices=mode_labels, style=wx.CB_READONLY)
        self.mode_combo.SetSelection(0)
        v.Add(self.mode_combo, 0, wx.EXPAND | wx.ALL, 8)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        v.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 10)
        self.SetSizer(v)
        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("Выполнить"))
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))
        apply_theme(self)

    def get_options(self):
        full_disk = self.scope_combo.GetSelection() == 1
        by_hash = self.by_hash_combo.GetSelection() == 1
        idx = self.mode_combo.GetSelection()
        mode = self.modes[idx] if idx != wx.NOT_FOUND else "list"
        return full_disk, by_hash, mode


class SyncDlg(wx.Dialog):
    """Диалог синхронизации локальной папки и облака (rclone sync)."""

    def __init__(self, parent, remote_dir):
        super().__init__(parent, title=_("Синхронизация с папкой ПК"), size=(500, 320), style=wx.DEFAULT_DIALOG_STYLE)
        v = wx.BoxSizer(wx.VERTICAL)

        v.Add(wx.StaticText(self, label=f"{_('Папка в облаке')}: {remote_dir}"), 0, wx.ALL, 10)
        v.Add(wx.StaticText(self, label=_("Локальная папка на ПК:")), 0, wx.LEFT | wx.RIGHT, 10)
        h_dir = wx.BoxSizer(wx.HORIZONTAL)
        self.txt_dir = wx.TextCtrl(self)
        self.btn_browse = wx.Button(self, label=_("Обзор..."))
        h_dir.Add(self.txt_dir, 1, wx.RIGHT, 6)
        h_dir.Add(self.btn_browse, 0)
        v.Add(h_dir, 0, wx.EXPAND | wx.ALL, 8)

        v.Add(wx.StaticText(self, label=_("Направление синхронизации:")), 0, wx.LEFT | wx.TOP, 6)
        self.dir_combo = wx.ComboBox(
            self,
            choices=[
                _("ПК → Облако (облачная папка станет точной копией ПК)"),
                _("Облако → ПК (папка на ПК станет точной копией облака)"),
            ],
            style=wx.CB_READONLY,
        )
        self.dir_combo.SetSelection(0)
        v.Add(self.dir_combo, 0, wx.EXPAND | wx.ALL, 8)

        warn = wx.StaticText(
            self,
            label=_("Внимание: лишние файлы в папке-получателе, которых нет в источнике, будут удалены!"),
        )
        warn.Wrap(460)
        v.Add(warn, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        v.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 10)
        self.SetSizer(v)

        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("Синхронизировать"))
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))
        self.btn_browse.Bind(wx.EVT_BUTTON, self._on_browse)
        apply_theme(self)

    def _on_browse(self, e):
        d = wx.DirDialog(self, _("Выберите локальную папку"))
        if d.ShowModal() == wx.ID_OK:
            self.txt_dir.SetValue(d.GetPath())
        d.Destroy()

    def get_values(self):
        return self.txt_dir.GetValue().strip(), self.dir_combo.GetSelection() == 0


class CloudDropTarget(wx.FileDropTarget):
    def __init__(self, main_app):
        super().__init__()
        self.main_app = main_app

    def OnDropFiles(self, x, y, filenames):
        if filenames:
            wx.CallAfter(self.main_app.upload_local_paths, list(filenames))
        return True


class SearchResultsDlg(wx.Frame):
    def __init__(self, parent):
        super().__init__(parent, title=_("Поиск"), size=(950, 620))
        self.parent = parent
        self.current_items = []
        self._search_token = 0
        self._is_closing = False

        menubar = wx.MenuBar()
        self.file_menu = wx.Menu()
        self.m_search = self.file_menu.Append(wx.ID_ANY, _("Искать"))
        self.file_menu.AppendSeparator()
        self.m_open = self.file_menu.Append(wx.ID_ANY, _("Открыть") + "\tEnter")
        self.m_copy_win = self.file_menu.Append(wx.ID_ANY, _("Копировать") + "\tCtrl+C")
        self.m_rename = self.file_menu.Append(wx.ID_ANY, _("Переименовать") + "\tF2")
        self.m_link = self.file_menu.Append(wx.ID_ANY, _("Копировать публичную ссылку") + "\tCtrl+L")
        self.m_props = self.file_menu.Append(wx.ID_ANY, _("Свойства") + "\tAlt+Enter")
        self.file_menu.AppendSeparator()
        self.m_copy_to = self.file_menu.Append(wx.ID_ANY, _("Копировать в..."))
        self.m_move_to = self.file_menu.Append(wx.ID_ANY, _("Переместить в..."))
        self.m_download = self.file_menu.Append(wx.ID_ANY, _("Скачать") + "\tCtrl+D")
        self.m_delete = self.file_menu.Append(wx.ID_ANY, _("Удалить") + "\tDelete")
        self.file_menu.AppendSeparator()
        self.m_help = self.file_menu.Append(wx.ID_HELP, _("Справка") + "\tF1")
        self.m_close = self.file_menu.Append(wx.ID_CLOSE, _("Закрыть"))
        menubar.Append(self.file_menu, _("&Файл"))
        self.SetMenuBar(menubar)

        p = wx.Panel(self)
        v = wx.BoxSizer(wx.VERTICAL)

        h = wx.BoxSizer(wx.HORIZONTAL)
        h.Add(wx.StaticText(p, label=_("Где искать:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.scope = wx.Choice(p)
        h.Add(self.scope, 0, wx.RIGHT, 10)
        h.Add(wx.StaticText(p, label=_("Что искать:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.query = wx.TextCtrl(p, style=wx.TE_PROCESS_ENTER)
        h.Add(self.query, 1, wx.RIGHT, 10)
        self.btn_search = wx.Button(p, label=_("Искать"))
        h.Add(self.btn_search, 0, wx.RIGHT, 6)
        self.btn_stop = wx.Button(p, label=_("Стоп"))
        self.btn_stop.Disable()
        h.Add(self.btn_stop, 0)
        v.Add(h, 0, wx.EXPAND | wx.ALL, 8)

        self.list = wx.ListCtrl(p, style=wx.LC_REPORT | wx.SUNKEN_BORDER | wx.LC_SINGLE_SEL)
        self.list.InsertColumn(0, _("Имя"), width=300)
        self.list.InsertColumn(1, _("Размер"), width=110)
        self.list.InsertColumn(2, _("Тип"), width=90)
        self.list.InsertColumn(3, _("Облако"), width=140)
        self.list.InsertColumn(4, _("Путь"), width=430)
        v.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        p.SetSizer(v)
        self.CreateStatusBar(1)
        self.load_scopes()

        accel = wx.AcceleratorTable([
            (wx.ACCEL_NORMAL, wx.WXK_F1, 3200),
            (wx.ACCEL_CTRL, ord('C'), 3201),
            (wx.ACCEL_CTRL, ord('D'), 3202),
            (wx.ACCEL_CTRL, ord('L'), 3203),
            (wx.ACCEL_ALT, wx.WXK_RETURN, 3204),
            (wx.ACCEL_NORMAL, wx.WXK_DELETE, 3205),
            (wx.ACCEL_NORMAL, wx.WXK_F2, 3206),
        ])
        self.SetAcceleratorTable(accel)

        self.Bind(wx.EVT_MENU, self.parent.on_help, id=3200)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("copy_windows"), id=3201)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("download"), id=3202)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("link"), id=3203)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("props"), id=3204)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("delete"), id=3205)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("rename"), id=3206)

        self.Bind(wx.EVT_MENU, self.on_search, self.m_search)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("open"), self.m_open)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("copy_windows"), self.m_copy_win)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("rename"), self.m_rename)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("link"), self.m_link)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("props"), self.m_props)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("copy_to"), self.m_copy_to)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("move_to"), self.m_move_to)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("download"), self.m_download)
        self.Bind(wx.EVT_MENU, lambda e: self.handle_selected("delete"), self.m_delete)
        self.Bind(wx.EVT_MENU, self.parent.on_help, self.m_help)
        self.Bind(wx.EVT_MENU, lambda e: self.Close(), self.m_close)

        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.btn_search.Bind(wx.EVT_BUTTON, self.on_search)
        self.btn_stop.Bind(wx.EVT_BUTTON, self.on_stop)
        self.query.Bind(wx.EVT_TEXT_ENTER, self.on_search)
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self.handle_selected("open"))
        self.list.Bind(wx.EVT_CONTEXT_MENU, self.on_menu)
        self.list.Bind(wx.EVT_KEY_DOWN, self.on_key)
        apply_theme(self)
        self.query.SetFocus()

    def on_close(self, e):
        self._is_closing = True
        self._search_token += 1
        self.Destroy()

    def on_stop(self, e):
        self._search_token += 1
        self.btn_stop.Disable()
        self.SetStatusText(_("Поиск остановлен"))
        accessible_helper.speak(_("Поиск остановлен"))

    def load_scopes(self):
        self.scope.Clear()
        self.scope.Append(_("Все облака"))
        try:
            out = run_rclone(["listremotes"])
            rems = [x.strip().rstrip(":") for x in out.splitlines() if x.strip()]
        except Exception:
            rems = []
        for r in rems:
            self.scope.Append(r)
        if self.parent.cur_rem:
            idx = self.scope.FindString(self.parent.cur_rem)
            self.scope.SetSelection(idx if idx != wx.NOT_FOUND else 0)
        else:
            self.scope.SetSelection(0)

    def get_selected_item(self):
        idx = self.list.GetFirstSelected()
        if idx == -1 or idx >= len(self.current_items):
            return None
        return self.current_items[idx]

    def _safe_status(self, token, text):
        if self._is_closing or self.IsBeingDeleted() or token != self._search_token:
            return
        self.SetStatusText(text)

    def on_search(self, e):
        q = self.query.GetValue().strip()
        if not q:
            return

        sel = self.scope.GetStringSelection()
        if not sel or sel == _("Все облака"):
            remotes = [self.scope.GetString(i) for i in range(1, self.scope.GetCount())]
        else:
            remotes = [sel]

        self._search_token += 1
        token = self._search_token

        self.list.DeleteAllItems()
        self.current_items = []
        self.btn_stop.Enable()
        self.SetStatusText(_("Идет поиск..."))
        accessible_helper.speak(_("Идет поиск..."))

        def make_item(rem, rel_path, is_dir):
            rel_path = (rel_path or "").replace("\\", "/").strip().rstrip("/")
            if not rel_path:
                return None
            name = rel_path.split("/")[-1] or rel_path
            return {
                "Name": name,
                "Path": rel_path,
                "IsDir": bool(is_dir),
                "Size": 0,
                "__remote": rem,
                "__rel_path": rel_path,
            }

        def worker():
            results = []
            seen = set()
            qlow = q.lower()

            for rem in remotes:
                if self._is_closing or token != self._search_token:
                    return
                for is_dir, flag in ((False, "--files-only"), (True, "--dirs-only")):
                    if self._is_closing or token != self._search_token:
                        return
                    try:
                        pattern = f"*{q}*/" if is_dir else f"*{q}*"
                        out = run_rclone([
                            "lsf",
                            f"{rem}:",
                            "--recursive",
                            flag,
                            "--format",
                            "ps",
                            "--separator",
                            "\t",
                            "--ignore-case",
                            "--include",
                            pattern,
                        ])
                    except Exception:
                        out = ""

                    for raw in out.splitlines():
                        if self._is_closing or token != self._search_token:
                            return
                        raw = raw.rstrip("\r\n")
                        if not raw.strip():
                            continue
                        if "\t" in raw:
                            rel_path, size_text = raw.rsplit("\t", 1)
                        else:
                            rel_path, size_text = raw.strip(), "0"
                        if not rel_path:
                            continue
                        rel_clean = rel_path.rstrip("/")
                        name = rel_clean.split("/")[-1] if rel_clean else rel_path
                        if qlow not in name.lower() and qlow not in rel_clean.lower():
                            continue

                        key = (rem, rel_clean.lower(), bool(is_dir))
                        if key in seen:
                            continue
                        seen.add(key)

                        item = make_item(rem, rel_clean, is_dir)
                        if item:
                            try:
                                item["Size"] = int(size_text)
                            except Exception:
                                item["Size"] = 0
                            results.append(item)

                if not self._is_closing and not self.IsBeingDeleted():
                    wx.CallAfter(
                        self._safe_status,
                        token,
                        f"{_('Идет поиск...')} {rem}: {_('Найдено')}: {len(results)}",
                    )

            if not self._is_closing and not self.IsBeingDeleted() and token == self._search_token:
                wx.CallAfter(self.show_results, results, token)

        threading.Thread(target=worker, daemon=True).start()

    def show_results(self, results, token=None):
        if self._is_closing or self.IsBeingDeleted():
            return
        if token is not None and token != self._search_token:
            return

        self.btn_stop.Disable()
        self.current_items = results
        self.list.DeleteAllItems()

        for item in results:
            idx = self.list.GetItemCount()
            name = item.get("Name", "")
            is_dir = bool(item.get("IsDir", False))
            size_text = "" if is_dir else self.parent.format_size(item.get("Size", 0))
            type_text = _("Папка") if is_dir else _("Файл")
            remote = item.get("__remote", "")
            rel_path = item.get("__rel_path", item.get("Path", name))

            self.list.InsertItem(idx, name)
            self.list.SetItem(idx, 1, size_text)
            self.list.SetItem(idx, 2, type_text)
            self.list.SetItem(idx, 3, remote)
            self.list.SetItem(idx, 4, rel_path)

        msg = f"{_('Найдено')}: {len(results)}" if results else _("Ничего не найдено")
        self.SetStatusText(msg)
        accessible_helper.speak(msg)

    def handle_selected(self, action):
        item = self.get_selected_item()
        if not item:
            return
        if action == "open":
            self.parent.open_cloud_item(item)
        elif action == "copy_windows":
            self.parent.copy_cloud_items_to_windows_clipboard([item])
        elif action == "download":
            self.parent.do_download_items([item])
        elif action == "link":
            self.parent.do_public_link_item(item)
        elif action == "props":
            self.parent.show_properties_item(item)
        elif action == "delete":
            self.parent.do_delete_items([item], refresh_callback=self.on_search)
        elif action == "rename":
            self.parent.do_rename_item(item, refresh_callback=self.on_search)
        elif action == "copy_to":
            self.parent.copy_move_items_to_cloud([item], "copy")
        elif action == "move_to":
            self.parent.copy_move_items_to_cloud([item], "move", refresh_callback=self.on_search)

    def on_menu(self, e):
        sel_item = self.get_selected_item()
        if not sel_item:
            return
        caps = self.parent.get_remote_capabilities(self.parent.item_remote(sel_item))
        m = wx.Menu()
        actions = [
            (_("Открыть") + "\tEnter", "open"),
            (_("Копировать") + "\tCtrl+C", "copy_windows"),
            (_("Переименовать") + "\tF2", "rename"),
        ]
        if caps.get("public_link", True):
            actions.append((_("Копировать публичную ссылку") + "\tCtrl+L", "link"))
        actions.extend([
            (_("Свойства") + "\tAlt+Enter", "props"),
            (_("Копировать в..."), "copy_to"),
            (_("Переместить в..."), "move_to"),
            (_("Скачать") + "\tCtrl+D", "download"),
            (_("Удалить") + "\tDelete", "delete"),
        ])
        for text, action in actions:
            it = m.Append(wx.ID_ANY, text)
            self.Bind(wx.EVT_MENU, lambda evt, a=action: self.handle_selected(a), it)
        self.PopupMenu(m)
        m.Destroy()

    def on_key(self, e):
        key = e.GetKeyCode()
        if key == wx.WXK_RETURN and e.AltDown():
            self.handle_selected("props")
        elif key == wx.WXK_RETURN:
            self.handle_selected("open")
        elif key == wx.WXK_F1:
            self.parent.on_help(None)
        elif key == wx.WXK_F2:
            self.handle_selected("rename")
        elif key == wx.WXK_DELETE:
            self.handle_selected("delete")
        elif key in (ord("C"), ord("c")) and e.ControlDown():
            self.handle_selected("copy_windows")
        elif key in (ord("D"), ord("d")) and e.ControlDown():
            self.handle_selected("download")
        elif key in (ord("L"), ord("l")) and e.ControlDown():
            self.handle_selected("link")
        else:
            e.Skip()


class LicenseDlg(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=_("Лицензионное соглашение"), size=(540, 380))
        v = wx.BoxSizer(wx.VERTICAL)

        text = _(
            "Cloud Explorer — программа с открытым интерфейсом для работы с облачными хранилищами.\n\n"
            "1. Программа распространяется «как есть» (AS IS), без каких-либо гарантий. "
            "Разработчик (Neyman Agayev) не несёт ответственности за сбои облачных сервисов или потерю данных.\n\n"
            "2. Для подключения к облакам используется библиотека/утилита rclone (rclone.exe).\n\n"
            "3. Данные аккаунтов (токены OAuth и пароли приложений) обрабатываются локально через rclone "
            "и сохраняются в зашифрованном файле rclone.dat (защита Windows DPAPI для вашей учётной записи).\n\n"
            "4. Настройка сторонних API-ключей (включая собственный Google Cloud Client ID / Client Secret и список Test users) "
            "выполняется пользователем самостоятельно и на свой страх и риск. Разработчик не несёт ответственности "
            "за настройки аккаунтов разработчика, квоты или ограничения сторонних сервисов."
        )
        ctrl = wx.TextCtrl(self, value=text, style=wx.TE_MULTILINE | wx.TE_READONLY)
        v.Add(ctrl, 1, wx.EXPAND | wx.ALL, 12)

        h = wx.BoxSizer(wx.HORIZONTAL)
        btn_accept = wx.Button(self, wx.ID_OK, _("Принять"))
        btn_decline = wx.Button(self, wx.ID_CANCEL, _("Отклонить"))
        h.Add(btn_accept, 1, wx.ALL, 5)
        h.Add(btn_decline, 1, wx.ALL, 5)
        v.Add(h, 0, wx.ALIGN_CENTER | wx.BOTTOM, 10)

        self.SetSizer(v)
        apply_theme(self)


class AboutDlg(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=_("О программе"), size=(500, 320))
        v = wx.BoxSizer(wx.VERTICAL)

        rclone_ver = get_rclone_version() or "rclone"
        info = (
            f"Cloud Explorer {APP_VERSION}\n"
            f"{_('Разработчик')}: Neyman Agayev\n\n"
            f"{_('Доступный файловый менеджер для облачных хранилищ с поддержкой клавиатуры и экранных дикторов (NVDA).')}\n\n"
            f"{_('Используемые библиотеки и компоненты')}:\n"
            f"• rclone ({rclone_ver})\n"
            f"• wxPython\n"
            f"• accessible_output2\n"
            f"• cryptography\n"
            f"• WinFsp ({_('для подключения локальных дисков')})"
        )
        ctrl = wx.TextCtrl(self, value=info, style=wx.TE_MULTILINE | wx.TE_READONLY)
        v.Add(ctrl, 1, wx.EXPAND | wx.ALL, 12)

        btn_close = wx.Button(self, wx.ID_OK, _("Закрыть"))
        v.Add(btn_close, 0, wx.ALIGN_CENTER | wx.BOTTOM, 10)
        self.SetSizer(v)
        apply_theme(self)


class AppUpdateDlg(wx.Dialog):
    def __init__(self, parent, current_ver, latest_ver, notes):
        super().__init__(parent, title=_("Обновление программы"), size=(520, 360), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        v = wx.BoxSizer(wx.VERTICAL)

        header = (
            f"{_('Доступна новая версия Cloud Explorer')}: {latest_ver}\n"
            f"{_('Текущая версия')}: {current_ver}"
        )
        v.Add(wx.StaticText(self, label=header), 0, wx.ALL, 12)

        v.Add(wx.StaticText(self, label=_("Что нового:")), 0, wx.LEFT | wx.RIGHT, 12)
        notes_ctrl = wx.TextCtrl(
            self,
            value=notes or _("Улучшения стабильности и исправления ошибок."),
            style=wx.TE_MULTILINE | wx.TE_READONLY,
        )
        v.Add(notes_ctrl, 1, wx.EXPAND | wx.ALL, 12)

        h = wx.BoxSizer(wx.HORIZONTAL)
        btn_update = wx.Button(self, wx.ID_OK, _("Обновить сейчас"))
        btn_later = wx.Button(self, wx.ID_CANCEL, _("Позже"))
        h.Add(btn_update, 1, wx.ALL, 5)
        h.Add(btn_later, 1, wx.ALL, 5)
        v.Add(h, 0, wx.ALIGN_CENTER | wx.BOTTOM, 10)

        self.SetSizer(v)
        apply_theme(self)


class AppUpdateProgressDlg(wx.Dialog):
    def __init__(self, parent):
        super().__init__(
            parent,
            title=_("Обновление программы"),
            size=(460, 175),
            style=wx.DEFAULT_DIALOG_STYLE,
        )
        self.cancelled = False
        self._last_spoken_pct = -25

        v = wx.BoxSizer(wx.VERTICAL)
        self.status_lbl = wx.StaticText(self, label=_("Скачивание обновления программы..."))
        v.Add(self.status_lbl, 0, wx.EXPAND | wx.ALL, 12)

        self.gauge = wx.Gauge(self, range=100, style=wx.GA_HORIZONTAL)
        v.Add(self.gauge, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)

        self.btn_cancel = wx.Button(self, wx.ID_CANCEL, _("Отмена"))
        self.btn_cancel.Bind(wx.EVT_BUTTON, self.on_cancel)
        v.Add(self.btn_cancel, 0, wx.ALIGN_RIGHT | wx.ALL, 12)

        self.SetSizer(v)
        self.Bind(wx.EVT_CLOSE, self.on_cancel)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        apply_theme(self)
        self.CenterOnParent()

    def _on_char_hook(self, e):
        if e.GetKeyCode() == wx.WXK_ESCAPE:
            self.on_cancel(e)
        else:
            e.Skip()

    def on_cancel(self, e):
        self.cancelled = True
        self.btn_cancel.Disable()
        self.status_lbl.SetLabel(_("Отмена загрузки..."))
        accessible_helper.speak(_("Отмена загрузки..."))

    def update_progress(self, downloaded, total, percent, phase):
        if self.IsBeingDeleted() or self.cancelled:
            return
        if phase == "extract":
            self.gauge.Pulse()
            txt = _("Распаковка обновления...")
            self.status_lbl.SetLabel(txt)
            if self._last_spoken_pct != 999:
                self._last_spoken_pct = 999
                accessible_helper.speak(txt)
            return

        if total > 0 and percent >= 0:
            pct = max(0, min(100, int(percent)))
            self.gauge.SetValue(pct)
            dl_mb = downloaded / (1024 * 1024)
            tot_mb = total / (1024 * 1024)
            txt = f"{_('Скачивание обновления')}: {pct}% ({dl_mb:.1f} / {tot_mb:.1f} {_('МБ')})"
            self.status_lbl.SetLabel(txt)
            if pct - self._last_spoken_pct >= 25 or pct == 100:
                self._last_spoken_pct = pct
                accessible_helper.speak(f"{_('Скачивание обновления')}: {pct}%")
        else:
            self.gauge.Pulse()
            dl_mb = downloaded / (1024 * 1024)
            self.status_lbl.SetLabel(f"{_('Скачивание обновления')}: {dl_mb:.1f} {_('МБ')}")


class CloudExplorerTrayIcon(wx.adv.TaskBarIcon):
    def __init__(self, frame):
        super().__init__()
        self.frame = frame
        icon = wx.ArtProvider.GetIcon(wx.ART_HARDDISK, wx.ART_OTHER, (16, 16))
        if icon and icon.IsOk():
            self.SetIcon(icon, _("Cloud Explorer"))
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_DCLICK, lambda e: self.frame.restore_from_tray())

    def CreatePopupMenu(self):
        menu = wx.Menu()
        m_open = menu.Append(wx.ID_ANY, _("Открыть Cloud Explorer"))
        menu.AppendSeparator()
        m_exit = menu.Append(wx.ID_EXIT, _("Выход"))
        self.Bind(wx.EVT_MENU, lambda e: self.frame.restore_from_tray(), m_open)
        self.Bind(wx.EVT_MENU, lambda e: self.frame.force_exit(), m_exit)
        return menu


class MountTargetDlg(wx.Dialog):
    """Диалог подключения облака как буквы диска или локальной папки (включая подпапку облака)."""

    def __init__(self, parent, remote_name, free_letters):
        super().__init__(
            parent,
            title=f"{_('Подключить как диск')}: {remote_name}",
            size=(520, 355),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.remote_name = remote_name
        self.free_letters = list(free_letters)

        v = wx.BoxSizer(wx.VERTICAL)

        v.Add(wx.StaticText(self, label=_("Куда подключить:")), 0, wx.LEFT | wx.TOP, 10)
        mode_choices = []
        if self.free_letters:
            mode_choices.append(_("Буква локального диска (Этот компьютер)"))
        mode_choices.append(_("Локальная папка на диске"))
        self.mode_combo = wx.ComboBox(self, choices=mode_choices, style=wx.CB_READONLY)
        self.mode_combo.SetSelection(0)
        v.Add(self.mode_combo, 0, wx.EXPAND | wx.ALL, 8)

        self.lbl_letter = wx.StaticText(self, label=_("Буква диска:"))
        v.Add(self.lbl_letter, 0, wx.LEFT | wx.RIGHT, 10)
        self.letter_combo = wx.ComboBox(
            self,
            choices=[f"{ltr}:" for ltr in self.free_letters],
            style=wx.CB_READONLY,
        )
        if self.free_letters:
            self.letter_combo.SetSelection(0)
        v.Add(self.letter_combo, 0, wx.EXPAND | wx.ALL, 8)

        self.lbl_folder = wx.StaticText(self, label=_("Путь к папке монтирования (создаётся автоматически при подключении):"))
        v.Add(self.lbl_folder, 0, wx.LEFT | wx.RIGHT, 10)
        h_fld = wx.BoxSizer(wx.HORIZONTAL)
        default_mount_dir = os.path.join(os.path.expanduser("~"), "Clouds", remote_name)
        self.txt_folder = wx.TextCtrl(self, value=default_mount_dir)
        self.btn_browse = wx.Button(self, label=_("Обзор..."))
        h_fld.Add(self.txt_folder, 1, wx.RIGHT, 6)
        h_fld.Add(self.btn_browse, 0)
        v.Add(h_fld, 0, wx.EXPAND | wx.ALL, 8)

        v.Add(wx.StaticText(self, label=_("Папка внутри облака (необязательно, пусто — весь диск):")), 0, wx.LEFT | wx.TOP, 6)
        self.txt_subpath = wx.TextCtrl(self, value="")
        v.Add(self.txt_subpath, 0, wx.EXPAND | wx.ALL, 8)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        v.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 10)
        self.SetSizer(v)

        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("Подключить"))
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))

        self.mode_combo.Bind(wx.EVT_COMBOBOX, lambda e: self._sync_mode())
        self.btn_browse.Bind(wx.EVT_BUTTON, self._on_browse)
        self._sync_mode()
        apply_theme(self)

    def _is_letter_mode(self):
        return bool(self.free_letters) and self.mode_combo.GetSelection() == 0

    def _sync_mode(self):
        use_letter = self._is_letter_mode()
        self.lbl_letter.Show(use_letter)
        self.letter_combo.Show(use_letter)
        self.lbl_folder.Show(not use_letter)
        self.txt_folder.Show(not use_letter)
        self.btn_browse.Show(not use_letter)
        self.Layout()

    def _on_browse(self, e):
        d = wx.DirDialog(self, _("Выберите родительскую папку для подключения"))
        if d.ShowModal() == wx.ID_OK:
            chosen = d.GetPath()
            if chosen:
                try:
                    if os.path.exists(chosen) and os.listdir(chosen):
                        chosen = os.path.join(chosen, self.remote_name)
                except Exception:
                    chosen = os.path.join(chosen, self.remote_name)
                self.txt_folder.SetValue(chosen)
        d.Destroy()

    def get_values(self):
        if self._is_letter_mode():
            target = self.letter_combo.GetStringSelection().rstrip(":")
        else:
            target = self.txt_folder.GetValue().strip()
        subpath = self.txt_subpath.GetValue().strip().strip("/\\").replace("\\", "/")
        return target, subpath


class MainApp(wx.Frame):
    def __init__(self):
        decrypt_config()
        reload_translations()

        super().__init__(None, title=_("Cloud Explorer"), size=(1020, 700))

        self.cur_rem = ""
        self.cur_path = ""
        self.quota_data = {}
        self.remote_features_cache = {}
        self.transfer_windows = []
        self.current_items = []
        self.clipboard_entry = None
        self._list_req_id = 0
        self.drive_view_mode = "normal"
        self.sort_col, self.sort_reverse = get_sort_settings()
        self.mount_manager = MountManager()
        self.tray_icon = None
        self.active_hotkeys = {}
        self._force_exit = False
        self._ipc_sock = None
        self._ipc_stop = False
        cleanup_rclone_old()

        menubar = wx.MenuBar()
        self.file_menu = wx.Menu()

        self.m_manage = self.file_menu.Append(wx.ID_ANY, _("Управление аккаунтами"))
        self.file_menu.AppendSeparator()
        self.m_up_file = self.file_menu.Append(wx.ID_ANY, _("Загрузить файл"))
        self.m_up_folder = self.file_menu.Append(wx.ID_ANY, _("Загрузить папку"))
        self.m_mkdir = self.file_menu.Append(wx.ID_ANY, _("Создать папку") + "\tCtrl+Shift+N")
        self.m_search = self.file_menu.Append(wx.ID_ANY, _("Поиск") + "\tCtrl+F")
        self.file_menu.AppendSeparator()
        self.m_sync = self.file_menu.Append(wx.ID_ANY, _("Синхронизировать с папкой ПК..."))
        self.m_dedupe = self.file_menu.Append(wx.ID_ANY, _("Поиск и удаление дубликатов..."))
        self.m_cleanup_trash = self.file_menu.Append(wx.ID_ANY, _("Корзина"))
        self.file_menu.AppendSeparator()
        self.m_settings = self.file_menu.Append(wx.ID_ANY, _("Настройки"))
        self.m_minimize_tray = self.file_menu.Append(wx.ID_ANY, _("Свернуть или показать окно (трей)") + "\tCtrl+M")
        self.file_menu.AppendSeparator()
        self.m_exit = self.file_menu.Append(wx.ID_EXIT, _("Выход"))

        self.view_menu = wx.Menu()
        self.sort_menu = wx.Menu()
        self.m_sort_name = self.sort_menu.AppendRadioItem(2020, _("По имени"))
        self.m_sort_size = self.sort_menu.AppendRadioItem(2021, _("По размеру"))
        self.m_sort_type = self.sort_menu.AppendRadioItem(2022, _("По типу"))
        self.m_sort_date = self.sort_menu.AppendRadioItem(2023, _("По дате изменения"))
        self.sort_menu.AppendSeparator()
        self.m_sort_asc = self.sort_menu.AppendRadioItem(2024, _("По возрастанию"))
        self.m_sort_desc = self.sort_menu.AppendRadioItem(2025, _("По убыванию"))
        self.m_sort_sub = self.view_menu.AppendSubMenu(self.sort_menu, _("Сортировка"))

        self.quota_menu = wx.Menu()
        self.m_q_total = self.quota_menu.Append(2001, _("Общий объём") + "\tCtrl+1")
        self.m_q_used = self.quota_menu.Append(2002, _("Занято") + "\tCtrl+2")
        self.m_q_free = self.quota_menu.Append(2003, _("Свободно") + "\tCtrl+3")
        self.m_quota_sub = self.view_menu.AppendSubMenu(self.quota_menu, _("Объём диска"))

        self.drive_menu = wx.Menu()
        self.m_drive_normal = self.drive_menu.AppendRadioItem(2040, _("Мой диск"))
        self.m_drive_shared = self.drive_menu.AppendRadioItem(2041, _("Доступные мне"))
        self.m_drive_starred = self.drive_menu.AppendRadioItem(2042, _("Избранные"))
        self.m_drive_trash = self.drive_menu.AppendRadioItem(2043, _("Корзина Google Диска"))
        self.drive_menu.AppendSeparator()
        self.m_drive_untrash = self.drive_menu.Append(2044, _("Восстановить из корзины"))
        self.m_drive_shared_drives = self.drive_menu.Append(2045, _("Общие диски Google Workspace..."))
        self.m_drive_sub = self.view_menu.AppendSubMenu(self.drive_menu, _("Google Диск"))

        self.view_menu.AppendSeparator()
        self.m_refresh = self.view_menu.Append(wx.ID_ANY, _("Обновить") + "\tF5")
        self.m_show_transfers = self.view_menu.Append(wx.ID_ANY, _("Показать окна передач") + "\tCtrl+4")

        self.help_menu = wx.Menu()
        self.m_help = self.help_menu.Append(wx.ID_HELP, _("Справка") + "\tF1")
        self.m_check_app_update = self.help_menu.Append(wx.ID_ANY, _("Проверить обновление программы"))
        self.m_check_rclone_update = self.help_menu.Append(wx.ID_ANY, _("Проверить обновление rclone"))
        self.help_menu.AppendSeparator()
        self.m_about = self.help_menu.Append(wx.ID_ABOUT, _("О программе..."))

        menubar.Append(self.file_menu, _("&Файл"))
        menubar.Append(self.view_menu, _("&Вид"))
        menubar.Append(self.help_menu, _("&Справка"))
        self.SetMenuBar(menubar)

        p = wx.Panel(self)
        v = wx.BoxSizer(wx.VERTICAL)

        self.choice = wx.Choice(p)
        self.path_lbl = wx.StaticText(p, label="/")
        self.list = wx.ListCtrl(p, style=wx.LC_REPORT | wx.SUNKEN_BORDER)
        self.list.InsertColumn(0, _("Имя"), width=380)
        self.list.InsertColumn(1, _("Размер"), width=110)
        self.list.InsertColumn(2, _("Тип"), width=90)
        self.list.InsertColumn(3, _("Изменён"), width=160)
        self.list.SetDropTarget(CloudDropTarget(self))

        v.Add(self.choice, 0, wx.EXPAND | wx.ALL, 5)
        v.Add(self.path_lbl, 0, wx.LEFT | wx.BOTTOM, 10)
        v.Add(self.list, 1, wx.EXPAND | wx.ALL, 5)
        p.SetSizer(v)

        self.CreateStatusBar(1)

        accel = wx.AcceleratorTable([
            (wx.ACCEL_CTRL, ord('1'), 2001),
            (wx.ACCEL_CTRL, ord('2'), 2002),
            (wx.ACCEL_CTRL, ord('3'), 2003),
            (wx.ACCEL_CTRL, ord('4'), 2004),
            (wx.ACCEL_CTRL, ord('L'), 2005),
            (wx.ACCEL_ALT, wx.WXK_RETURN, 2006),
            (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord('N'), 2007),
            (wx.ACCEL_CTRL, ord('D'), 2008),
            (wx.ACCEL_NORMAL, wx.WXK_DELETE, 2009),
            (wx.ACCEL_CTRL, ord('C'), 2010),
            (wx.ACCEL_CTRL, ord('X'), 2011),
            (wx.ACCEL_CTRL, ord('V'), 2012),
            (wx.ACCEL_CTRL, ord('F'), 2013),
            (wx.ACCEL_NORMAL, wx.WXK_F1, 2014),
            (wx.ACCEL_NORMAL, wx.WXK_F5, 2015),
            (wx.ACCEL_CTRL, ord('R'), 2015),
            (wx.ACCEL_CTRL, ord('M'), 2016),
        ])
        self.SetAcceleratorTable(accel)

        self.Bind(wx.EVT_MENU, self.on_manage, self.m_manage)
        self.Bind(wx.EVT_MENU, self.on_upload_file, self.m_up_file)
        self.Bind(wx.EVT_MENU, self.on_upload_folder, self.m_up_folder)
        self.Bind(wx.EVT_MENU, self.on_mkdir, self.m_mkdir)
        self.Bind(wx.EVT_MENU, lambda e: self.refresh_files(announce=True), self.m_refresh)
        self.Bind(wx.EVT_MENU, self.on_search, self.m_search)
        self.Bind(wx.EVT_MENU, self.on_sync_folder, self.m_sync)
        self.Bind(wx.EVT_MENU, self.on_dedupe, self.m_dedupe)
        self.Bind(wx.EVT_MENU, self.on_cleanup_trash, self.m_cleanup_trash)
        self.Bind(wx.EVT_MENU, self.on_settings, self.m_settings)
        self.Bind(wx.EVT_MENU, self.on_show_transfers, self.m_show_transfers)
        self.Bind(wx.EVT_MENU, lambda e: self.on_minimize_tray_action(), self.m_minimize_tray)
        self.Bind(wx.EVT_MENU, self.on_help, self.m_help)
        self.Bind(wx.EVT_MENU, lambda e: self.check_app_updates(silent_if_latest=False), self.m_check_app_update)
        self.Bind(wx.EVT_MENU, lambda e: self.check_rclone_updates(silent_if_latest=False), self.m_check_rclone_update)
        self.Bind(wx.EVT_MENU, self.on_about, self.m_about)
        self.Bind(wx.EVT_MENU, self.on_exit_menu, self.m_exit)

        self.Bind(wx.EVT_MENU, self.on_q_total, id=2001)
        self.Bind(wx.EVT_MENU, self.on_q_used, id=2002)
        self.Bind(wx.EVT_MENU, self.on_q_free, id=2003)
        self.Bind(wx.EVT_MENU, self.on_show_transfers, id=2004)
        self.Bind(wx.EVT_MENU, self.on_copy_public_link_hotkey, id=2005)
        self.Bind(wx.EVT_MENU, self.on_properties_hotkey, id=2006)
        self.Bind(wx.EVT_MENU, self.on_mkdir, id=2007)
        self.Bind(wx.EVT_MENU, self.on_download_hotkey, id=2008)
        self.Bind(wx.EVT_MENU, self.on_delete_hotkey, id=2009)
        self.Bind(wx.EVT_MENU, self.on_copy_hotkey, id=2010)
        self.Bind(wx.EVT_MENU, self.on_cut_hotkey, id=2011)
        self.Bind(wx.EVT_MENU, self.on_paste_hotkey, id=2012)
        self.Bind(wx.EVT_MENU, self.on_search, id=2013)
        self.Bind(wx.EVT_MENU, self.on_help, id=2014)
        self.Bind(wx.EVT_MENU, lambda e: self.refresh_files(announce=True), id=2015)
        self.Bind(wx.EVT_MENU, lambda e: self.on_minimize_tray_action(), id=2017)
        self.Bind(wx.EVT_MENU, self.on_rename_hotkey, id=2018)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(col=0, toggle_if_same=False), id=2020)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(col=1, toggle_if_same=False), id=2021)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(col=2, toggle_if_same=False), id=2022)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(col=3, toggle_if_same=False), id=2023)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(reverse=False), id=2024)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(reverse=True), id=2025)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(reverse=not self.sort_reverse), id=2026)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(col=0, toggle_if_same=True), id=2027)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(col=1, toggle_if_same=True), id=2028)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(col=2, toggle_if_same=True), id=2029)
        self.Bind(wx.EVT_MENU, lambda e: self.set_sort(col=3, toggle_if_same=True), id=2030)
        self.Bind(wx.EVT_MENU, self.on_delete_permanent_hotkey, id=2035)
        self.Bind(wx.EVT_MENU, lambda e: self.set_drive_view_mode("normal"), id=2040)
        self.Bind(wx.EVT_MENU, lambda e: self.set_drive_view_mode("shared_with_me"), id=2041)
        self.Bind(wx.EVT_MENU, lambda e: self.set_drive_view_mode("starred_only"), id=2042)
        self.Bind(wx.EVT_MENU, lambda e: self.set_drive_view_mode("trashed_only"), id=2043)
        self.Bind(wx.EVT_MENU, self.on_untrash_selected, id=2044)
        self.Bind(wx.EVT_MENU, self.on_list_shared_drives, id=2045)

        self.Bind(wx.EVT_CLOSE, self.on_exit)
        self.Bind(wx.EVT_ICONIZE, self.on_iconize)
        self.Bind(wx.EVT_HOTKEY, lambda e: self.toggle_tray_window(), id=9001)
        self._global_tray_registered = False

        self.choice.Bind(wx.EVT_CHOICE, self.on_rem_change)
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_enter)
        self.list.Bind(wx.EVT_LIST_COL_CLICK, self.on_col_click)
        self.list.Bind(wx.EVT_CONTEXT_MENU, self.on_menu)
        self.list.Bind(wx.EVT_KEY_DOWN, self.on_key)

        self.refresh_ui_texts()
        self.apply_hotkeys()
        self.refresh_remotes()
        apply_theme(self)
        self._start_ipc_listener()

        # Восстановление подключённых ранее локальных дисков
        wx.CallLater(800, self.restore_saved_mounts)

        # Неблокирующая проверка обновлений программы, rclone и WinFsp при запуске
        if get_auto_update_enabled():
            wx.CallLater(1500, lambda: self.check_app_updates(silent_if_latest=True))
            wx.CallLater(2500, lambda: self.check_rclone_updates(silent_if_latest=True))
            wx.CallLater(4000, self.check_winfsp_updates_silent)

    def _start_ipc_listener(self):
        port_file = os.path.join(tempfile.gettempdir(), "ce_instance.port")
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            sock.listen(5)
            sock.settimeout(0.5)
            port = int(sock.getsockname()[1])
            self._ipc_sock = sock
            self._ipc_stop = False
            with open(port_file, "w", encoding="utf-8") as f:
                f.write(str(port))

            def serve():
                while not self._ipc_stop:
                    try:
                        conn, _ = sock.accept()
                    except socket.timeout:
                        continue
                    except Exception:
                        break
                    try:
                        data = conn.recv(64)
                        if data and b"RAISE" in data and not self.IsBeingDeleted():
                            wx.CallAfter(self._activate_existing_window)
                    except Exception:
                        pass
                    finally:
                        try:
                            conn.close()
                        except Exception:
                            pass

            threading.Thread(target=serve, daemon=True).start()
        except Exception:
            pass

    def _stop_ipc_listener(self):
        self._ipc_stop = True
        if self._ipc_sock is not None:
            try:
                self._ipc_sock.close()
            except Exception:
                pass
            self._ipc_sock = None
        port_file = os.path.join(tempfile.gettempdir(), "ce_instance.port")
        try:
            if os.path.exists(port_file):
                os.remove(port_file)
        except Exception:
            pass

    def _activate_existing_window(self):
        if self.IsBeingDeleted():
            return
        self.restore_from_tray()
        try:
            self.list.SetFocus()
        except Exception:
            pass
        accessible_helper.speak(_("Окно Cloud Explorer уже открыто"))

    def cleanup_temp_dir(self):
        try:
            candidates = {
                os.path.join(tempfile.gettempdir(), "CloudExplorerClipboard"),
                os.path.join(get_effective_temp_dir(), "CloudExplorerClipboard"),
            }
            for temp_dir in candidates:
                if os.path.isdir(temp_dir):
                    shutil.rmtree(temp_dir, ignore_errors=True)
        except Exception:
            pass

    def toggle_tray_window(self):
        if self.IsShown():
            self.minimize_to_tray()
        else:
            self.restore_from_tray()
            accessible_helper.speak(_("Окно показано"))

    def on_minimize_tray_action(self):
        self.toggle_tray_window()

    def force_exit(self):
        self._force_exit = True
        self.Close()

    def minimize_to_tray(self):
        if self.tray_icon is None:
            self.tray_icon = CloudExplorerTrayIcon(self)
        self.Hide()
        accessible_helper.speak(_("Свёрнуто в системный трей"))

    def restore_from_tray(self):
        self.Show()
        if self.IsIconized():
            self.Iconize(False)
        self.Raise()
        if self.tray_icon is not None:
            try:
                self.tray_icon.RemoveIcon()
                self.tray_icon.Destroy()
            except Exception:
                pass
            self.tray_icon = None

    def on_iconize(self, e):
        if e.IsIconized() and get_minimize_to_tray():
            wx.CallAfter(self.minimize_to_tray)
        else:
            e.Skip()

    def apply_hotkeys(self):
        hk = get_hotkeys()
        self.active_hotkeys = hk

        action_ids = {
            "q_total": 2001,
            "q_used": 2002,
            "q_free": 2003,
            "transfers": 2004,
            "link": 2005,
            "props": 2006,
            "mkdir": 2007,
            "download": 2008,
            "delete": 2009,
            "delete_permanent": 2035,
            "copy": 2010,
            "cut": 2011,
            "paste": 2012,
            "search": 2013,
            "help": 2014,
            "refresh": 2015,
            "minimize_tray": 2017,
            "rename": 2018,
            "sort_order": 2026,
            "sort_name": 2027,
            "sort_size": 2028,
            "sort_type": 2029,
            "sort_date": 2030,
        }

        if getattr(self, "_global_tray_registered", False):
            try:
                self.UnregisterHotKey(9001)
            except Exception:
                pass
        self._global_tray_registered = False
        tray_hk = parse_win_hotkey(hk.get("minimize_tray", ""))
        if tray_hk:
            try:
                self._global_tray_registered = bool(self.RegisterHotKey(9001, tray_hk[0], tray_hk[1]))
            except Exception:
                self._global_tray_registered = False

        entries = []
        for action, cmd_id in action_ids.items():
            if action == "minimize_tray" and self._global_tray_registered:
                continue
            parsed = parse_hotkey_str(hk.get(action, ""))
            if parsed:
                flags, keycode = parsed
                entries.append((flags, keycode, cmd_id))

        self.SetAcceleratorTable(wx.AcceleratorTable(entries))

        def _lbl(base, action):
            val = hk.get(action, "").strip()
            return f"{base}\t{val}" if val else base

        self.m_mkdir.SetItemLabel(_lbl(_("Создать папку"), "mkdir"))
        self.m_refresh.SetItemLabel(_lbl(_("Обновить"), "refresh"))
        self.m_search.SetItemLabel(_lbl(_("Поиск"), "search"))
        self.m_show_transfers.SetItemLabel(_lbl(_("Показать окна передач"), "transfers"))
        self.m_minimize_tray.SetItemLabel(_lbl(_("Свернуть или показать окно (трей)"), "minimize_tray"))
        self.m_help.SetItemLabel(_lbl(_("Справка"), "help"))
        self.m_q_total.SetItemLabel(_lbl(_("Общий объём"), "q_total"))
        self.m_q_used.SetItemLabel(_lbl(_("Занято"), "q_used"))
        self.m_q_free.SetItemLabel(_lbl(_("Свободно"), "q_free"))
        self.m_sort_name.SetItemLabel(_lbl(_("По имени"), "sort_name"))
        self.m_sort_size.SetItemLabel(_lbl(_("По размеру"), "sort_size"))
        self.m_sort_type.SetItemLabel(_lbl(_("По типу"), "sort_type"))
        self.m_sort_date.SetItemLabel(_lbl(_("По дате изменения"), "sort_date"))
        self.m_sort_asc.SetItemLabel(_("По возрастанию"))
        self.m_sort_desc.SetItemLabel(_lbl(_("По убыванию"), "sort_order"))

    def on_exit(self, e):
        if not self._force_exit and get_minimize_to_tray():
            if hasattr(e, "CanVeto") and e.CanVeto():
                e.Veto()
            self.minimize_to_tray()
            return

        if getattr(self, "_global_tray_registered", False):
            try:
                self.UnregisterHotKey(9001)
            except Exception:
                pass

        if self.tray_icon is not None:
            try:
                self.tray_icon.RemoveIcon()
                self.tray_icon.Destroy()
            except Exception:
                pass
            self.tray_icon = None
        for dlg in list(self.transfer_windows):
            try:
                if dlg and not dlg.IsBeingDeleted() and not dlg.transfer_finished:
                    dlg.is_cancelled = True
                    if dlg.process and dlg.process.poll() is None:
                        dlg.process.terminate()
                    dlg._cleanup_log_file()
            except Exception:
                pass
        self._stop_ipc_listener()
        self.mount_manager.unmount_all()
        self.cleanup_temp_dir()
        encrypt_config()
        _release_single_instance()
        self.Destroy()

    def _set_column(self, index, text, width):
        item = wx.ListItem()
        item.SetText(text)
        item.SetWidth(width)
        self.list.SetColumn(index, item)

    def refresh_ui_texts(self):
        self.SetTitle(_("Cloud Explorer"))
        self.m_manage.SetItemLabel(_("Управление аккаунтами"))
        self.m_up_file.SetItemLabel(_("Загрузить файл"))
        self.m_up_folder.SetItemLabel(_("Загрузить папку"))
        self.m_mkdir.SetItemLabel(_("Создать папку") + "\tCtrl+Shift+N")
        self.m_refresh.SetItemLabel(_("Обновить") + "\tF5")
        self.m_search.SetItemLabel(_("Поиск") + "\tCtrl+F")
        self.m_settings.SetItemLabel(_("Настройки"))
        self.m_sync.SetItemLabel(_("Синхронизировать с папкой ПК..."))
        self.m_dedupe.SetItemLabel(_("Поиск и удаление дубликатов..."))
        self.m_show_transfers.SetItemLabel(_("Показать окна передач") + "\tCtrl+4")
        self.m_minimize_tray.SetItemLabel(_("Свернуть или показать окно (трей)") + "\tCtrl+M")
        self.m_sort_sub.SetItemLabel(_("Сортировка"))
        self.m_quota_sub.SetItemLabel(_("Объём диска"))
        self.m_drive_sub.SetItemLabel(_("Google Диск"))
        self.m_drive_normal.SetItemLabel(_("Мой диск"))
        self.m_drive_shared.SetItemLabel(_("Доступные мне"))
        self.m_drive_starred.SetItemLabel(_("Избранные"))
        self.m_drive_trash.SetItemLabel(_("Корзина Google Диска"))
        self.m_drive_untrash.SetItemLabel(_("Восстановить из корзины"))
        self.m_drive_shared_drives.SetItemLabel(_("Общие диски Google Workspace..."))
        self.m_help.SetItemLabel(_("Справка") + "\tF1")
        self.m_check_app_update.SetItemLabel(_("Проверить обновление программы"))
        self.m_check_rclone_update.SetItemLabel(_("Проверить обновление rclone"))
        self.m_about.SetItemLabel(_("О программе..."))
        self.m_exit.SetItemLabel(_("Выход"))
        self.GetMenuBar().SetMenuLabel(0, _("&Файл"))
        self.GetMenuBar().SetMenuLabel(1, _("&Вид"))
        self.GetMenuBar().SetMenuLabel(2, _("&Справка"))

        self._set_column(0, _("Имя"), 380)
        self._set_column(1, _("Размер"), 110)
        self._set_column(2, _("Тип"), 90)
        self._set_column(3, _("Изменён"), 160)

        self.update_trash_menu_state()
        self._sync_sort_menu()
        self.apply_hotkeys()

    def format_size(self, size_bytes):
        try:
            size = int(size_bytes)
        except Exception:
            return ""

        if size < 0:
            return ""

        units = ["Б", "КБ", "МБ", "ГБ", "ТБ"]
        value = float(size)
        unit_index = 0

        while value >= 1024 and unit_index < len(units) - 1:
            value /= 1024.0
            unit_index += 1

        if unit_index == 0:
            return f"{int(value)} {units[unit_index]}"
        if value >= 100:
            return f"{int(value)} {units[unit_index]}"
        if value >= 10:
            return f"{value:.1f} {units[unit_index]}"
        return f"{value:.2f} {units[unit_index]}"

    def format_modtime(self, modtime):
        if not modtime:
            return ""
        text = str(modtime).replace("T", " ")
        return text[:16]

    def get_trash_remote_type(self):
        if not self.cur_rem:
            return ""
        rtype = get_remote_type(self.cur_rem)
        if rtype in ("yandex", "mailru"):
            return rtype
        return ""

    def _set_menu_item_visible(self, menu, item, visible, after_item=None):
        if not menu or not item:
            return
        attached = menu.FindItemById(item.GetId()) is not None
        if visible and not attached:
            pos = menu.GetMenuItemCount()
            if after_item is not None:
                for i in range(menu.GetMenuItemCount()):
                    if menu.FindItemByPosition(i).GetId() == after_item.GetId():
                        pos = i + 1
                        break
            menu.Insert(pos, item)
        elif not visible and attached:
            menu.Remove(item)

    def get_remote_capabilities(self, rem=None):
        if not rem:
            return {
                "about": False,
                "public_link": False,
                "cleanup": False,
                "permanent_delete": False,
                "is_drive": False,
            }
        rtype = get_remote_type(rem)
        feats = self.remote_features_cache.get(rem) or {}
        about_ok = bool(feats["About"]) if "About" in feats else (rtype != "iclouddrive")
        link_ok = bool(feats["PublicLink"]) if "PublicLink" in feats else (rtype not in ("iclouddrive", "crypt"))
        cleanup_ok = (rtype in ("yandex", "mailru", "drive")) or bool(feats.get("CleanUp", False))
        perm_ok = rtype in ("yandex", "drive", "mega")
        return {
            "about": about_ok,
            "public_link": link_ok,
            "cleanup": cleanup_ok,
            "permanent_delete": perm_ok,
            "is_drive": rtype == "drive",
        }

    def update_trash_menu_state(self):
        caps = self.get_remote_capabilities(self.cur_rem)
        rtype = self.get_trash_remote_type()

        if rtype == "yandex":
            self.m_cleanup_trash.SetItemLabel(_("Очистить корзину Яндекс.Диска"))
        elif rtype == "mailru":
            self.m_cleanup_trash.SetItemLabel(_("Очистить корзину Mail.ru"))
        elif self.cur_rem and get_remote_type(self.cur_rem) == "drive":
            self.m_cleanup_trash.SetItemLabel(_("Очистить корзину Google Диска"))
        elif caps["cleanup"]:
            self.m_cleanup_trash.SetItemLabel(_("Очистить корзину"))
        else:
            self.m_cleanup_trash.SetItemLabel(_("Корзина"))

        self._set_menu_item_visible(
            self.file_menu,
            self.m_cleanup_trash,
            caps["cleanup"],
            after_item=self.m_dedupe,
        )

        is_drive = caps["is_drive"]
        has_rem = bool(self.cur_rem)
        self.m_sync.Enable(has_rem)
        self.m_dedupe.Enable(has_rem)

        self._set_menu_item_visible(
            self.view_menu,
            self.m_quota_sub,
            caps["about"],
            after_item=self.m_sort_sub,
        )
        drive_anchor = self.m_quota_sub if caps["about"] else self.m_sort_sub
        self._set_menu_item_visible(
            self.view_menu,
            self.m_drive_sub,
            is_drive,
            after_item=drive_anchor,
        )

        for item_id in (2040, 2041, 2042, 2043, 2045):
            self.drive_menu.Enable(item_id, is_drive)
        self.drive_menu.Enable(2044, is_drive and self.drive_view_mode == "trashed_only")
        mode_map = {
            "normal": self.m_drive_normal,
            "shared_with_me": self.m_drive_shared,
            "starred_only": self.m_drive_starred,
            "trashed_only": self.m_drive_trash,
        }
        radio = mode_map.get(self.drive_view_mode, self.m_drive_normal)
        radio.Check(True)

    def _drive_scope_flags(self, remote_name=None):
        rem = remote_name or self.cur_rem
        if not rem or get_remote_type(rem) != "drive":
            return []
        if self.drive_view_mode == "shared_with_me":
            return ["--drive-shared-with-me"]
        if self.drive_view_mode == "starred_only":
            return ["--drive-starred-only"]
        if self.drive_view_mode == "trashed_only":
            return ["--drive-trashed-only"]
        return []

    def _append_transfer_flags(self, args, remotes=None):
        rtypes = [get_remote_type(r) for r in (remotes or []) if r]
        return list(args) + get_global_transfer_flags(rtypes)

    def _drive_mode_label(self):
        labels = {
            "shared_with_me": _("Доступные мне"),
            "starred_only": _("Избранные"),
            "trashed_only": _("Корзина Google Диска"),
        }
        return labels.get(self.drive_view_mode, "")

    def set_drive_view_mode(self, mode):
        if not self.cur_rem or get_remote_type(self.cur_rem) != "drive":
            return
        self.drive_view_mode = mode if mode in ("normal", "shared_with_me", "starred_only", "trashed_only") else "normal"
        self.cur_path = ""
        self.update_trash_menu_state()
        lbl = self._drive_mode_label() or _("Мой диск")
        accessible_helper.speak(lbl)
        self.refresh_files(announce=True)

    def refresh_remotes(self):
        prev_rem = self.cur_rem
        out = run_rclone(["listremotes"])
        rems = [l.strip() for l in out.splitlines() if l.strip()]
        self.choice.Clear()
        if rems:
            ordered = sync_remote_order_with_existing(rems)
            self.choice.AppendItems(ordered)
            idx = self.choice.FindString(f"{prev_rem}:") if prev_rem else wx.NOT_FOUND
            self.choice.SetSelection(idx if idx != wx.NOT_FOUND else 0)
            self.on_rem_change(None)
        else:
            self.cur_rem = ""
            self.cur_path = ""
            self.quota_data = {}
            self.current_items = []
            self.list.DeleteAllItems()
            self.path_lbl.SetLabel("/")
            self.update_trash_menu_state()
            self.SetStatusText(_("Нет подключённых облаков. Откройте Управление аккаунтами."))

    def on_rem_change(self, e):
        sel = self.choice.GetStringSelection()
        self.cur_rem = sel.rstrip(':') if sel else ""
        self.cur_path = ""
        self.drive_view_mode = "normal"
        self.quota_data = {}
        self.update_trash_menu_state()
        self.refresh_files(announce=True)

        target_rem = self.cur_rem

        def _apply_features(rem_name):
            if self.IsBeingDeleted() or rem_name != self.cur_rem:
                return
            self.update_trash_menu_state()

        def q():
            if not target_rem:
                return
            if target_rem not in self.remote_features_cache:
                feat_out, feat_err, feat_code = run_rclone_full(["backend", "features", f"{target_rem}:"], timeout=25)
                if feat_code == 0 and feat_out:
                    try:
                        feat_json = json.loads(feat_out)
                        feats = feat_json.get("Features") if isinstance(feat_json, dict) else None
                        if isinstance(feats, dict):
                            self.remote_features_cache[target_rem] = feats
                            wx.CallAfter(_apply_features, target_rem)
                    except Exception:
                        pass

            if not self.get_remote_capabilities(target_rem)["about"]:
                if target_rem == self.cur_rem:
                    self.quota_data = {}
                return

            out = run_rclone(["about", f"{target_rem}:", "--json"])
            try:
                parsed = json.loads(out)
            except Exception:
                parsed = {}
            if target_rem == self.cur_rem:
                self.quota_data = parsed

        threading.Thread(target=q, daemon=True).start()

    def say_quota(self, key, label):
        if self.cur_rem and not self.get_remote_capabilities(self.cur_rem)["about"]:
            txt = _("Этот облачный сервис не поддерживает просмотр объёма диска")
            self.SetStatusText(txt)
            accessible_helper.speak(txt)
            return
        raw = self.quota_data.get(key)
        if raw is None:
            txt = f"{label}: {_('неизвестно')}"
        else:
            val = raw / (1024 ** 3)
            txt = f"{label} {val:.2f} {_('гигабайт')}"
        self.SetStatusText(txt)
        accessible_helper.speak(txt)

    def on_q_total(self, e):
        self.say_quota("total", _("Общий объем"))

    def on_q_used(self, e):
        self.say_quota("used", _("Занято"))

    def on_q_free(self, e):
        self.say_quota("free", _("Свободно"))

    def _sort_items(self, items):
        def sort_key(it):
            is_dir = 0 if it.get("IsDir") else 1
            if self.sort_col == 0:
                val = (it.get("Name") or "").lower()
            elif self.sort_col == 1:
                val = int(it.get("Size") or 0)
            elif self.sort_col == 2:
                val = 0 if it.get("IsDir") else 1
            else:
                val = it.get("ModTime") or ""
            return val

        dirs = [it for it in items if it.get("IsDir")]
        files = [it for it in items if not it.get("IsDir")]
        dirs.sort(key=sort_key, reverse=self.sort_reverse)
        files.sort(key=sort_key, reverse=self.sort_reverse)
        return dirs + files

    def _sync_sort_menu(self):
        col_items = {
            0: self.m_sort_name,
            1: self.m_sort_size,
            2: self.m_sort_type,
            3: self.m_sort_date,
        }
        item = col_items.get(self.sort_col)
        if item:
            item.Check(True)
        if self.sort_reverse:
            self.m_sort_desc.Check(True)
        else:
            self.m_sort_asc.Check(True)

    def set_sort(self, col=None, reverse=None, toggle_if_same=False, announce=True):
        if col is not None:
            if toggle_if_same and col == self.sort_col and reverse is None:
                self.sort_reverse = not self.sort_reverse
            else:
                self.sort_col = col
                if reverse is not None:
                    self.sort_reverse = bool(reverse)
                elif not toggle_if_same:
                    pass
                else:
                    self.sort_reverse = False
        elif reverse is not None:
            self.sort_reverse = bool(reverse)

        save_sort_settings(self.sort_col, self.sort_reverse)
        self._sync_sort_menu()
        self.upd_ui(self.current_items, announce=False)

        if announce:
            col_names = {
                0: _("по имени"),
                1: _("по размеру"),
                2: _("по типу"),
                3: _("по дате изменения"),
            }
            order_txt = _("по убыванию") if self.sort_reverse else _("по возрастанию")
            msg = f"{_('Сортировка')}: {col_names.get(self.sort_col, '')}, {order_txt}"
            self.SetStatusText(msg)
            accessible_helper.speak(msg)

    def on_col_click(self, e):
        col = e.GetColumn()
        self.set_sort(col=col, toggle_if_same=True, announce=True)

    def refresh_files(self, announce=False):
        if not self.cur_rem:
            return

        self._list_req_id += 1
        req_id = self._list_req_id
        target_rem = self.cur_rem
        target_path = self.cur_path

        mode_tag = self._drive_mode_label()
        path_text = f"{target_rem}:/{target_path}"
        if mode_tag:
            path_text = f"{path_text} [{mode_tag}]"
        self.path_lbl.SetLabel(path_text)
        self.SetStatusText(_("Загрузка..."))
        scope_flags = self._drive_scope_flags(target_rem)

        def go():
            out, stderr, code = run_rclone_full(["lsjson", *scope_flags, f"{target_rem}:{target_path}"])
            if req_id != self._list_req_id or (not self) or self.IsBeingDeleted():
                return
            if code != 0:
                wx.CallAfter(self._on_list_error, stderr or _("Ошибка чтения папки"), req_id)
                return
            try:
                data = json.loads(out)
                if not isinstance(data, list):
                    data = []
            except Exception:
                data = []
            for it in data:
                if isinstance(it, dict):
                    it["__remote"] = target_rem
                    rel_part = (it.get("Path") or it.get("Name") or "").strip("/")
                    it["__rel_path"] = f"{target_path}/{rel_part}".strip("/") if target_path else rel_part
            wx.CallAfter(self.upd_ui, data, announce, req_id)

        threading.Thread(target=go, daemon=True).start()

    def _on_list_error(self, err_msg, req_id):
        if req_id != self._list_req_id or self.IsBeingDeleted():
            return
        self.current_items = []
        self.list.DeleteAllItems()
        msg = f"{_('Ошибка')}: {err_msg}"
        self.SetStatusText(msg)
        accessible_helper.speak(msg)

    def upd_ui(self, data, announce=False, req_id=None):
        if req_id is not None and req_id != self._list_req_id:
            return
        self.current_items = self._sort_items(data or [])
        self.list.DeleteAllItems()

        for i in self.current_items:
            idx = self.list.GetItemCount()

            if i.get("IsDir"):
                size_text = ""
                type_text = _("Папка")
            else:
                size_text = self.format_size(i.get("Size", 0))
                type_text = _("Файл")

            self.list.InsertItem(idx, i.get("Name", ""))
            self.list.SetItem(idx, 1, size_text)
            self.list.SetItem(idx, 2, type_text)
            self.list.SetItem(idx, 3, self.format_modtime(i.get("ModTime", "")))

        count = len(self.current_items)
        status_msg = f"{_('Объектов')}: {count}" if count else _("Папка пуста")
        self.SetStatusText(status_msg)
        if announce:
            folder_label = self.cur_path.split("/")[-1] if self.cur_path else self.cur_rem
            accessible_helper.speak(f"{folder_label}, {status_msg}")

    def get_selected_indices(self):
        indices = []
        idx = self.list.GetFirstSelected()
        while idx != -1:
            indices.append(idx)
            idx = self.list.GetNextSelected(idx)
        return indices

    def get_selected_items_data(self):
        return [
            self.current_items[idx]
            for idx in self.get_selected_indices()
            if 0 <= idx < len(self.current_items)
        ]

    def get_selected_index(self):
        return self.list.GetFirstSelected()

    def get_selected_name(self):
        idx = self.get_selected_index()
        if idx == -1:
            return None
        return self.list.GetItemText(idx)

    def get_selected_item_data(self):
        idx = self.get_selected_index()
        if idx == -1 or idx >= len(self.current_items):
            return None
        return self.current_items[idx]

    def build_remote_path(self, name):
        if name:
            if self.cur_path:
                return f"{self.cur_rem}:{self.cur_path}/{name}"
            return f"{self.cur_rem}:{name}"
        return f"{self.cur_rem}:{self.cur_path}" if self.cur_path else f"{self.cur_rem}:"

    def get_current_remote_dir(self):
        return f"{self.cur_rem}:{self.cur_path}" if self.cur_path else f"{self.cur_rem}:"

    def copy_to_clipboard(self, text):
        if not text:
            return False

        if wx.TheClipboard.Open():
            try:
                wx.TheClipboard.SetData(wx.TextDataObject(text))
                return True
            finally:
                wx.TheClipboard.Close()
        return False

    def get_file_clipboard_paths(self):
        file_data = wx.FileDataObject()
        if not wx.TheClipboard.Open():
            return []

        try:
            ok = wx.TheClipboard.GetData(file_data)
        finally:
            wx.TheClipboard.Close()

        if ok:
            return list(file_data.GetFilenames())
        return []

    def set_file_clipboard_paths(self, paths):
        clean_paths = [p for p in paths if p and os.path.exists(p)]
        if not clean_paths:
            return False

        data = wx.FileDataObject()
        for path in clean_paths:
            data.AddFile(path)

        if not wx.TheClipboard.Open():
            return False

        try:
            wx.TheClipboard.SetData(data)
            return True
        finally:
            wx.TheClipboard.Close()

    def get_temp_cloud_dir(self):
        root = os.path.join(get_effective_temp_dir(), "CloudExplorerClipboard")
        os.makedirs(root, exist_ok=True)
        return root

    def make_temp_download_target(self, name):
        folder = os.path.join(self.get_temp_cloud_dir(), uuid.uuid4().hex)
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, name)

    def item_name(self, item):
        return (item or {}).get("Name", "")

    def item_is_dir(self, item):
        return bool(item and item.get("IsDir", False))

    def item_remote(self, item):
        return (item or {}).get("__remote", self.cur_rem).strip().rstrip(":")

    def item_rel_path(self, item):
        if not item:
            return ""
        rel = item.get("__rel_path")
        if rel:
            return rel.strip("/")
        name = (item.get("Name") or item.get("Path") or "").strip("/")
        if self.cur_path and name:
            return f"{self.cur_path}/{name}".strip("/")
        return name

    def item_remote_path(self, item):
        remote = self.item_remote(item)
        rel_path = self.item_rel_path(item).strip("/")
        return f"{remote}:{rel_path}" if rel_path else f"{remote}:"

    def selected_item(self):
        return self.get_selected_item_data()

    def download_item_to_local_path(self, item, local_target, title, on_finish_callback=None, auto_close_on_finish=False):
        if not item:
            return
        rem = self.item_remote(item)
        scope_flags = self._drive_scope_flags(rem)
        if self.item_is_dir(item):
            os.makedirs(local_target, exist_ok=True)
            args = [
                RCLONE_EXE,
                "--config",
                CONF_PATH,
                "copy",
                *scope_flags,
                self.item_remote_path(item),
                local_target
            ]
        else:
            os.makedirs(os.path.dirname(local_target), exist_ok=True)
            args = [
                RCLONE_EXE,
                "--config",
                CONF_PATH,
                "copyto",
                *scope_flags,
                self.item_remote_path(item),
                local_target
            ]
        args = self._append_transfer_flags(args, [rem])

        self.create_transfer_dialog(
            title,
            args,
            on_finish_callback=on_finish_callback,
            auto_close_on_finish=auto_close_on_finish,
            refresh_after=False
        )

    def copy_cloud_items_to_windows_clipboard(self, items):
        if not items:
            return

        temp_folder = os.path.join(self.get_temp_cloud_dir(), uuid.uuid4().hex)
        os.makedirs(temp_folder, exist_ok=True)

        targets = []
        pending = len(items)
        lock = threading.Lock()

        for item in items:
            name = self.item_name(item)
            if not name:
                continue
            local_target = os.path.join(temp_folder, name)
            targets.append(local_target)

            def on_one_done():
                nonlocal pending
                with lock:
                    pending -= 1
                    done = (pending == 0)
                if done:
                    if self.set_file_clipboard_paths(targets):
                        msg = _("Скопировано в буфер обмена Windows")
                    else:
                        msg = _("Не удалось скопировать в буфер обмена Windows")
                    self.SetStatusText(msg)
                    accessible_helper.speak(msg)

            self.download_item_to_local_path(
                item,
                local_target,
                f"{_('Подготовка к копированию')}: {name}",
                on_one_done,
                auto_close_on_finish=(len(items) > 1),
            )

    def copy_cloud_item_to_windows_clipboard(self, item_or_name):
        if isinstance(item_or_name, dict):
            item = item_or_name
        else:
            item = self.selected_item()
        if item:
            self.copy_cloud_items_to_windows_clipboard([item])

    def open_cloud_item(self, item_or_name):
        if isinstance(item_or_name, dict):
            item = item_or_name
            name = self.item_name(item)
        else:
            name = item_or_name
            item = self.selected_item()
        if not item or not name:
            return

        if self.item_is_dir(item):
            self.cur_rem = self.item_remote(item)
            self.cur_path = self.item_rel_path(item).strip("/")
            idx = self.choice.FindString(self.cur_rem + ":")
            if idx != wx.NOT_FOUND:
                self.choice.SetSelection(idx)
            self.refresh_files(announce=True)
            self.Raise()
            return

        local_target = self.make_temp_download_target(name)

        def after_download():
            try:
                if hasattr(os, "startfile"):
                    os.startfile(local_target)
                else:
                    wx.LaunchDefaultApplication(local_target)
                msg = f"{_('Открыто')}: {name}"
                self.SetStatusText(msg)
                accessible_helper.speak(msg)
            except Exception as ex:
                msg = f"{_('Не удалось открыть файл')}: {ex}"
                wx.MessageBox(msg, _("Ошибка"), wx.OK | wx.ICON_ERROR)
                self.SetStatusText(msg)
                accessible_helper.speak(_("Не удалось открыть файл"))

        self.download_item_to_local_path(
            item,
            local_target,
            _("Открытие файла"),
            after_download,
            auto_close_on_finish=True
        )

    def show_properties_item(self, item):
        if not item:
            return
        name = self.item_name(item)
        is_dir = self.item_is_dir(item)
        size_text = "" if is_dir else self.format_size(item.get("Size", 0))
        full_path = self.item_remote_path(item)
        mod_time = item.get("ModTime", "") or _("неизвестно")
        item_type = _("Папка") if is_dir else _("Файл")
        lines = [
            f"{_('Имя')}: {name}",
            f"{_('Тип')}: {item_type}",
            f"{_('Полный путь')}: {full_path}",
        ]
        if not is_dir and size_text:
            lines.append(f"{_('Размер')}: {size_text}")
        lines.append(f"{_('Изменен')}: {mod_time}")
        scope_flags = self._drive_scope_flags(self.item_remote(item))
        dlg = PropertiesDlg(
            self,
            "\n".join(lines),
            remote_path=full_path if not is_dir else None,
            extra_flags=scope_flags,
        )
        dlg.ShowModal()
        dlg.Destroy()

    def do_public_link_item(self, item, expire="", unlink=False):
        if not item:
            return
        rem = self.item_remote(item)
        if not self.get_remote_capabilities(rem)["public_link"]:
            msg = _("Этот облачный сервис не поддерживает публичные ссылки.")
            self.SetStatusText(msg)
            accessible_helper.speak(msg)
            wx.MessageBox(msg, _("Публичная ссылка"), wx.OK | wx.ICON_INFORMATION, parent=self)
            return
        cmd = ["link", *self._drive_scope_flags(rem)]
        if unlink:
            cmd.append("--unlink")
        elif expire:
            cmd.extend(["--expire", expire])
        cmd.append(self.item_remote_path(item))

        stdout, stderr, code = run_rclone_full(cmd)
        if unlink:
            if code != 0:
                detail = (stderr or stdout or _("не поддерживается")).strip()
                msg = f"{_('Не удалось удалить публичную ссылку')}:\n{detail}"
                self.SetStatusText(msg)
                accessible_helper.speak(_("Не удалось удалить публичную ссылку"))
                wx.MessageBox(msg, _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=self)
            else:
                msg = _("Публичная ссылка удалена")
                self.SetStatusText(msg)
                accessible_helper.speak(msg)
            return

        link = ""
        for line in (stdout or "").splitlines():
            s = line.strip()
            if s.startswith(("http://", "https://")):
                link = s
                break

        if code != 0 or not link:
            detail = (stderr or stdout or _("не поддерживается")).strip()
            if "doesn't support public links" in detail.lower():
                detail = _("Этот облачный сервис не поддерживает публичные ссылки.")
            msg = f"{_('Не удалось получить публичную ссылку')}:\n{detail}"
            self.SetStatusText(f"{_('Не удалось получить публичную ссылку')}: {detail}")
            accessible_helper.speak(_("Не удалось получить публичную ссылку"))
            wx.MessageBox(msg, _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=self)
            return

        copied = self.copy_to_clipboard(link)
        if copied:
            msg = _("Ссылка скопирована в буфер обмена")
            self.SetStatusText(msg)
            accessible_helper.speak(msg)
        else:
            msg = _("Ссылка получена, но не удалось скопировать в буфер")
            self.SetStatusText(msg)
            accessible_helper.speak(msg)
            wx.MessageBox(f"{msg}\n\n{link}", _("Ошибка"), wx.OK | wx.ICON_WARNING, parent=self)

    def do_public_link_expire(self, item):
        if not item:
            return
        d = PublicLinkExpireDlg(self)
        if d.ShowModal() == wx.ID_OK:
            duration = d.get_duration()
            d.Destroy()
            self.do_public_link_item(item, expire=duration)
        else:
            d.Destroy()

    def do_download_items(self, items):
        if not items:
            return
        d = wx.DirDialog(self, _("Выберите папку для скачивания"))
        if d.ShowModal() != wx.ID_OK:
            d.Destroy()
            return
        dest_dir = d.GetPath()
        d.Destroy()

        for item in items:
            name = self.item_name(item)
            if not name:
                continue
            rem = self.item_remote(item)
            scope_flags = self._drive_scope_flags(rem)
            if self.item_is_dir(item):
                local_target = os.path.join(dest_dir, name)
                os.makedirs(local_target, exist_ok=True)
                args = [RCLONE_EXE, "--config", CONF_PATH, "copy", *scope_flags, self.item_remote_path(item), local_target]
            else:
                args = [RCLONE_EXE, "--config", CONF_PATH, "copyto", *scope_flags, self.item_remote_path(item), os.path.join(dest_dir, name)]
            args = self._append_transfer_flags(args, [rem])
            self.create_transfer_dialog(f"{_('Скачивание')}: {name}", args, refresh_after=False)

    def do_download_item(self, item):
        if item:
            self.do_download_items([item])

    def do_delete_items(self, items, refresh_callback=None, permanent=False):
        if not items:
            return
        if permanent:
            if len(items) == 1:
                prompt = f"{_('Удалить НАВСЕГДА (мимо корзины)')} {self.item_name(items[0])}?\n\n{_('Восстановить объект будет невозможно.')}"
            else:
                prompt = f"{_('Удалить НАВСЕГДА (мимо корзины) выбранные объекты')} ({len(items)})?\n\n{_('Восстановить объекты будет невозможно.')}"
            title = _("Безвозвратное удаление")
        else:
            if len(items) == 1:
                prompt = f"{_('Удалить')} {self.item_name(items[0])}?"
            else:
                prompt = f"{_('Удалить выбранные объекты')} ({len(items)})?"
            title = _("Удаление")

        if wx.MessageBox(prompt, title, wx.YES_NO | wx.ICON_WARNING if permanent else wx.ICON_QUESTION, parent=self) != wx.YES:
            return

        self.SetStatusText(_("Удаление..."))
        accessible_helper.speak(_("Удаление..."))

        def worker():
            errors = []
            deleted_ok = []
            try:
                for item in items:
                    op = "purge" if self.item_is_dir(item) else "deletefile"
                    target_path = self.item_remote_path(item)
                    rem = self.item_remote(item)
                    rtype = get_remote_type(rem)
                    cmd = [op, *self._drive_scope_flags(rem)]
                    if permanent:
                        if rtype == "yandex":
                            cmd.append("--yandex-hard-delete")
                        elif rtype == "drive":
                            cmd.append("--drive-use-trash=false")
                        elif rtype == "mega":
                            cmd.append("--mega-hard-delete")
                    cmd.append(target_path)
                    out_unused, stderr, code = run_rclone_full(cmd, timeout=180)
                    if code != 0:
                        errors.append(f"{self.item_name(item)}: {stderr or 'rclone error'}")
                    else:
                        deleted_ok.append(item)
            except Exception as ex:
                errors.append(str(ex))

            def done():
                if self.IsBeingDeleted():
                    return
                if deleted_ok and not callable(refresh_callback):
                    deleted_ids = {id(it) for it in deleted_ok}
                    deleted_paths = {self.item_remote_path(it) for it in deleted_ok}
                    self.current_items = [
                        it for it in self.current_items
                        if id(it) not in deleted_ids and self.item_remote_path(it) not in deleted_paths
                    ]
                    self.upd_ui(self.current_items, announce=False)

                if errors:
                    msg = "\n".join(errors[:5])
                    self.SetStatusText(_("Ошибка удаления"))
                    accessible_helper.speak(_("Ошибка удаления"))
                    wx.MessageBox(msg, _("Ошибка удаления"), wx.OK | wx.ICON_ERROR, parent=self)
                else:
                    self.SetStatusText(_("Удалено"))
                    accessible_helper.speak(_("Удалено"))

                for it in deleted_ok:
                    rem = self.item_remote(it)
                    pdir = "/".join(self.item_rel_path(it).split("/")[:-1]).strip("/")
                    self.mount_manager.invalidate_cache_async(rem, pdir)

                if callable(refresh_callback):
                    refresh_callback(None)
                else:
                    self.refresh_files()
                    wx.CallLater(400, self.refresh_files)

            wx.CallAfter(done)

        threading.Thread(target=worker, daemon=True).start()

    def do_delete_item(self, item, refresh_callback=None):
        if item:
            self.do_delete_items([item], refresh_callback=refresh_callback)

    def do_rename_item(self, item, refresh_callback=None):
        if not item:
            return
        old_name = self.item_name(item)
        d = InputDlg(self, _("Переименовать"), _("Новое имя:"), old_name)
        ok_btn = d.FindWindowById(wx.ID_OK)
        cancel_btn = d.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("ОК"))
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))
        if d.ShowModal() == wx.ID_OK:
            new_name = d.GetValue().strip()
            if new_name and new_name != old_name:
                old_path = self.item_remote_path(item)
                rel_dir = "/".join(self.item_rel_path(item).split("/")[:-1]).strip("/")
                new_rel = f"{rel_dir}/{new_name}".strip("/")
                new_path = f"{self.item_remote(item)}:{new_rel}"
                self.SetStatusText(_("Переименование..."))
                accessible_helper.speak(_("Переименование..."))

                def worker():
                    try:
                        out_unused, stderr, code = run_rclone_full(["moveto", old_path, new_path], timeout=120)
                    except Exception as ex:
                        stderr, code = str(ex), -1

                    def done():
                        if self.IsBeingDeleted():
                            return
                        if code == 0:
                            txt = f"{_('Переименовано в')} {new_name}"
                            self.SetStatusText(txt)
                            accessible_helper.speak(txt)
                            self.mount_manager.invalidate_cache_async(self.item_remote(item), rel_dir)
                            if callable(refresh_callback):
                                refresh_callback(None)
                            else:
                                self.refresh_files()
                                wx.CallLater(400, self.refresh_files)
                        else:
                            msg = f"{_('Ошибка переименования')}: {stderr or 'rclone error'}"
                            self.SetStatusText(msg)
                            accessible_helper.speak(_("Ошибка переименования"))
                            wx.MessageBox(msg, _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=self)

                    wx.CallAfter(done)

                threading.Thread(target=worker, daemon=True).start()
        d.Destroy()

    def copy_move_items_to_cloud(self, items, mode, refresh_callback=None):
        if not items:
            return
        d = TreeDialog(self, _("Выберите папку"))
        if d.ShowModal() == wx.ID_OK:
            dst = d.GetSelectedPath()
            if dst:
                for item in items:
                    name = self.item_name(item)
                    if not name:
                        continue
                    is_dir = self.item_is_dir(item)
                    if mode == "copy" and is_dir:
                        op = "copy"
                    else:
                        op = "copyto" if mode == "copy" else "moveto"
                    dst_target = f"{dst}/{name}" if not dst.endswith(":") else f"{dst}{name}"
                    src_path = self.item_remote_path(item)
                    if src_path == dst_target:
                        continue
                    dst_rem, sep_unused, dst_rel = dst.partition(":")
                    src_rem = self.item_remote(item)
                    src_dir = "/".join(self.item_rel_path(item).split("/")[:-1]).strip("/")
                    args = [RCLONE_EXE, "--config", CONF_PATH, op, *self._drive_scope_flags(src_rem), src_path, dst_target]
                    args = self._append_transfer_flags(args, [src_rem, dst_rem])

                    def after(d_rem=dst_rem, d_dir=dst_rel.strip("/"), s_rem=src_rem, s_dir=src_dir, is_move=(mode == "move")):
                        self.mount_manager.invalidate_cache_async(d_rem, d_dir)
                        if is_move:
                            self.mount_manager.invalidate_cache_async(s_rem, s_dir)
                        if callable(refresh_callback):
                            refresh_callback(None)
                        else:
                            self.refresh_files()
                            wx.CallLater(400, self.refresh_files)

                    self.create_transfer_dialog(f"{_('Передача')}: {name}", args, on_finish_callback=after)
        d.Destroy()

    def copy_move_item_to_cloud(self, item, mode, refresh_callback=None):
        if item:
            self.copy_move_items_to_cloud([item], mode, refresh_callback=refresh_callback)

    def show_properties(self, name):
        self.show_properties_item(self.selected_item())

    def on_menu(self, e):
        m = wx.Menu()
        items_sel = self.get_selected_items_data()

        if items_sel:
            n = self.get_selected_name()
            caps = self.get_remote_capabilities(self.item_remote(items_sel[0]))
            menu_items = [
                (_("Открыть") + "\tEnter", "open"),
                (_("Копировать") + "\tCtrl+C", "copy_clipboard"),
                (_("Вырезать") + "\tCtrl+X", "cut"),
                (_("Переименовать") + "\tF2", "rename"),
            ]
            if caps["public_link"]:
                menu_items.extend([
                    (_("Копировать публичную ссылку") + "\tCtrl+L", "link"),
                    (_("Публичная ссылка со сроком..."), "link_expire"),
                    (_("Удалить публичную ссылку"), "unlink"),
                ])
            menu_items.extend([
                (_("Свойства") + "\tAlt+Enter", "props"),
                (_("Копировать в..."), "copy"),
                (_("Переместить в..."), "move"),
                (_("Скачать") + "\tCtrl+D", "dl"),
                (_("Удалить") + "\tDelete", "del"),
            ])
            if caps["permanent_delete"]:
                menu_items.append((_("Удалить навсегда") + "\tShift+Delete", "del_perm"))
            if caps["is_drive"] and self.drive_view_mode == "trashed_only":
                menu_items.append((_("Восстановить из корзины"), "untrash"))

            for txt, cmd in menu_items:
                it = m.Append(wx.ID_ANY, txt)
                self.Bind(wx.EVT_MENU, lambda evt, c=cmd, name=n: self.handle_action(c, name), it)
        else:
            caps = self.get_remote_capabilities(self.cur_rem)
            it_ref = m.Append(wx.ID_ANY, _("Обновить") + "\tF5")
            self.Bind(wx.EVT_MENU, lambda evt: self.refresh_files(announce=True), it_ref)
            if self.cur_rem:
                it_sync = m.Append(wx.ID_ANY, _("Синхронизировать с папкой ПК..."))
                self.Bind(wx.EVT_MENU, self.on_sync_folder, it_sync)
                it_dedupe = m.Append(wx.ID_ANY, _("Поиск и удаление дубликатов..."))
                self.Bind(wx.EVT_MENU, self.on_dedupe, it_dedupe)
            if caps["cleanup"]:
                cleanup_item = m.Append(wx.ID_ANY, self.m_cleanup_trash.GetItemLabel())
                self.Bind(wx.EVT_MENU, self.on_cleanup_trash, cleanup_item)

        self.PopupMenu(m)
        m.Destroy()

    def register_transfer_window(self, dlg):
        self.transfer_windows.append(dlg)

        def on_dlg_destroy(evt):
            if dlg in self.transfer_windows:
                self.transfer_windows.remove(dlg)
            evt.Skip()

        dlg.Bind(wx.EVT_WINDOW_DESTROY, on_dlg_destroy)

    def create_transfer_dialog(self, title, args, on_finish_callback=None, auto_close_on_finish=False, refresh_after=True):
        holder = {"dlg": None}

        def finish_callback():
            try:
                if refresh_after:
                    self.refresh_files()
                    wx.CallLater(400, self.refresh_files)
            finally:
                if callable(on_finish_callback):
                    on_finish_callback()
                if auto_close_on_finish:
                    dlg = holder.get("dlg")
                    if dlg and not dlg.IsBeingDeleted():
                        wx.CallLater(300, dlg.Destroy)

        dlg = TransferProgressDlg(self, title, args, on_finish_callback=finish_callback)
        holder["dlg"] = dlg
        self.register_transfer_window(dlg)
        dlg.Show()
        dlg.Raise()
        return dlg

    def on_show_transfers(self, e):
        alive = []
        shown = 0

        for dlg in self.transfer_windows:
            if dlg and dlg.GetHandle():
                alive.append(dlg)
                try:
                    dlg.Show()
                    dlg.Raise()
                    shown += 1
                except Exception:
                    pass

        self.transfer_windows = alive

        if shown == 0:
            txt = _("Активных или скрытых окон передачи нет")
            self.SetStatusText(txt)
            accessible_helper.speak(txt)

    def mark_clipboard_entry(self, mode, items=None):
        items = items if items is not None else self.get_selected_items_data()
        if not items:
            return

        entries = []
        for item in items:
            name = self.item_name(item)
            if not name:
                continue
            entries.append({
                "source_path": self.item_remote_path(item),
                "name": name,
                "is_dir": self.item_is_dir(item),
            })

        if not entries:
            return

        self.clipboard_entry = {
            "mode": mode,
            "items": entries,
        }
        if mode == "move":
            msg = f"{_('Вырезано')}: {len(entries)}" if len(entries) > 1 else f"{_('Вырезано')}: {entries[0]['name']}"
            self.SetStatusText(msg)
            accessible_helper.speak(msg)

    def paste_internal_entry(self):
        if not self.clipboard_entry:
            return False

        mode = self.clipboard_entry["mode"]
        entries = self.clipboard_entry.get("items", [])
        if not entries:
            return False

        for entry in entries:
            src = entry["source_path"]
            name = entry["name"]
            dst = self.build_remote_path(name)
            if src == dst:
                continue

            is_dir = bool(entry.get("is_dir", False))
            if mode == "copy" and is_dir:
                op = "copy"
            else:
                op = "copyto" if mode == "copy" else "moveto"

            dst_rem = self.cur_rem
            dst_dir = self.cur_path
            src_rem, sep_unused, src_rel = src.partition(":")
            src_dir = "/".join(src_rel.strip("/").split("/")[:-1]).strip("/")
            args = [RCLONE_EXE, "--config", CONF_PATH, op, *self._drive_scope_flags(src_rem), src, dst]
            args = self._append_transfer_flags(args, [src_rem, dst_rem])

            def after_paste(d_rem=dst_rem, d_dir=dst_dir, s_rem=src_rem, s_dir=src_dir, is_move=(mode == "move")):
                self.mount_manager.invalidate_cache_async(d_rem, d_dir)
                if is_move:
                    self.mount_manager.invalidate_cache_async(s_rem, s_dir)

            self.create_transfer_dialog(f"{_('Передача')}: {name}", args, on_finish_callback=after_paste)

        if mode == "move":
            self.clipboard_entry = None

        return True

    def upload_local_paths(self, paths):
        if not paths or not self.cur_rem:
            return False

        remote_dir = self.get_current_remote_dir()
        started = False

        target_rem = self.cur_rem
        target_dir = self.cur_path

        def after_upload(rem=target_rem, rel=target_dir):
            self.mount_manager.invalidate_cache_async(rem, rel)

        for local_path in paths:
            base_name = os.path.basename(local_path.rstrip("\\/"))
            if not base_name or not os.path.exists(local_path):
                continue

            if os.path.isdir(local_path):
                args = [
                    RCLONE_EXE,
                    "--config",
                    CONF_PATH,
                    "copy",
                    local_path,
                    self.build_remote_path(base_name)
                ]
                args = self._append_transfer_flags(args, [target_rem])
                self.create_transfer_dialog(f"{_('Загрузка папки')}: {base_name}", args, on_finish_callback=after_upload)
            else:
                args = [
                    RCLONE_EXE,
                    "--config",
                    CONF_PATH,
                    "copy",
                    local_path,
                    remote_dir
                ]
                args = self._append_transfer_flags(args, [target_rem])
                self.create_transfer_dialog(f"{_('Загрузка')}: {base_name}", args, on_finish_callback=after_upload)
            started = True

        return started

    def paste_external_files(self):
        paths = self.get_file_clipboard_paths()
        if not paths:
            return False
        return self.upload_local_paths(paths)

    def do_paste(self):
        if self.clipboard_entry:
            return self.paste_internal_entry()

        if self.paste_external_files():
            return True

        self.SetStatusText(_("Вставка недоступна"))
        accessible_helper.speak(_("Вставка недоступна"))
        return False

    def do_rename(self, old_name):
        self.do_rename_item(self.selected_item())

    def do_public_link(self, name):
        self.do_public_link_item(self.selected_item())

    def do_download(self, name):
        self.do_download_items(self.get_selected_items_data())

    def do_delete(self, name):
        self.do_delete_items(self.get_selected_items_data())

    def on_cleanup_trash(self, e):
        caps = self.get_remote_capabilities(self.cur_rem)
        rtype = self.get_trash_remote_type()
        if not rtype and self.cur_rem and get_remote_type(self.cur_rem) == "drive":
            rtype = "drive"
        if not caps["cleanup"]:
            msg = _("Этот облачный сервис не поддерживает очистку корзины.")
            self.SetStatusText(msg)
            accessible_helper.speak(msg)
            return

        if rtype == "yandex":
            confirm_text = _("Очистить корзину Яндекс.Диска?")
            done_text = _("Корзина Яндекс.Диска очищена")
        elif rtype == "drive":
            confirm_text = _("Очистить корзину Google Диска?")
            done_text = _("Корзина Google Диска очищена")
        elif rtype == "mailru":
            confirm_text = _("Очистить корзину Mail.ru?")
            done_text = _("Корзина Mail.ru очищена")
        else:
            confirm_text = _("Очистить корзину облака?")
            done_text = _("Корзина очищена")

        if wx.MessageBox(confirm_text, _("Корзина"), wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
            return

        rem = self.cur_rem
        self.SetStatusText(_("Очистка корзины..."))
        accessible_helper.speak(_("Очистка корзины..."))

        def worker():
            out_unused, stderr, code = run_rclone_full(["cleanup", f"{rem}:"], timeout=120)

            def done():
                if self.IsBeingDeleted():
                    return
                if code == 0:
                    self.SetStatusText(done_text)
                    accessible_helper.speak(done_text)
                    self.mount_manager.invalidate_cache_async(rem, "")
                    if self.drive_view_mode == "trashed_only":
                        self.refresh_files()
                else:
                    detail = stderr or "rclone error"
                    msg = f"{_('Не удалось очистить корзину')}: {detail}"
                    self.SetStatusText(msg)
                    accessible_helper.speak(_("Не удалось очистить корзину"))
                    wx.MessageBox(msg, _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=self)

            wx.CallAfter(done)

        threading.Thread(target=worker, daemon=True).start()

    def on_untrash_selected(self, e):
        if not self.cur_rem or get_remote_type(self.cur_rem) != "drive" or self.drive_view_mode != "trashed_only":
            return
        items = self.get_selected_items_data()
        if not items:
            wx.MessageBox(_("Выберите файлы или папки в корзине для восстановления."), _("Восстановление"), wx.OK | wx.ICON_INFORMATION, parent=self)
            return

        self.SetStatusText(_("Восстановление из корзины..."))
        accessible_helper.speak(_("Восстановление из корзины..."))

        def worker():
            errors = []
            restored = 0
            for it in items:
                path = self.item_remote_path(it)
                out_unused, stderr, code = run_rclone_full(["backend", "untrash", path], timeout=90)
                if code != 0:
                    errors.append(f"{self.item_name(it)}: {stderr or 'rclone error'}")
                else:
                    restored += 1

            def done():
                if self.IsBeingDeleted():
                    return
                if errors:
                    msg = "\n".join(errors[:5])
                    self.SetStatusText(_("Ошибка восстановления"))
                    accessible_helper.speak(_("Ошибка восстановления"))
                    wx.MessageBox(msg, _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=self)
                else:
                    msg = f"{_('Восстановлено из корзины')}: {restored}"
                    self.SetStatusText(msg)
                    accessible_helper.speak(msg)
                self.mount_manager.invalidate_cache_async(self.cur_rem, "")
                self.refresh_files()

            wx.CallAfter(done)

        threading.Thread(target=worker, daemon=True).start()

    def on_list_shared_drives(self, e):
        if not self.cur_rem or get_remote_type(self.cur_rem) != "drive":
            return
        rem = self.cur_rem
        self.SetStatusText(_("Загрузка общих дисков..."))

        def worker():
            stdout, stderr, code = run_rclone_full(["backend", "drives", f"{rem}:"], timeout=30)

            def done():
                if self.IsBeingDeleted():
                    return
                if code != 0:
                    self.SetStatusText(_("Ошибка"))
                    wx.MessageBox(stderr or _("Не удалось получить список общих дисков."), _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=self)
                    return
                text = (stdout or "").strip()
                if not text or text in ("[]", "null"):
                    text = _("Общие диски Google Workspace (Shared Drives) не найдены для этого аккаунта.")
                else:
                    try:
                        parsed = json.loads(text)
                        if isinstance(parsed, list):
                            if not parsed:
                                text = _("Общие диски Google Workspace (Shared Drives) не найдены для этого аккаунта.")
                            else:
                                lines = [f"{d.get('name', '')} (ID: {d.get('id', '')})" for d in parsed if isinstance(d, dict)]
                                text = "\n".join(lines) if lines else text
                    except Exception:
                        pass
                self.SetStatusText(_("Готово"))
                dlg = PropertiesDlg(self, text)
                dlg.SetTitle(_("Общие диски Google Workspace"))
                dlg.ShowModal()
                dlg.Destroy()

            wx.CallAfter(done)

        threading.Thread(target=worker, daemon=True).start()

    def on_dedupe(self, e):
        if not self.cur_rem:
            return
        d = DedupeDlg(self, self.cur_rem, self.cur_path)
        if d.ShowModal() != wx.ID_OK:
            d.Destroy()
            return
        full_disk, by_hash, mode = d.get_options()
        d.Destroy()

        target = f"{self.cur_rem}:" if full_disk else self.get_current_remote_dir()
        if mode != "list":
            confirm = _("Выбранный режим может удалить или переименовать дубликаты в {target}.\n\nПродолжить?").format(target=target)
            if wx.MessageBox(confirm, _("Дубликаты"), wx.YES_NO | wx.ICON_WARNING, parent=self) != wx.YES:
                return

        cmd = ["dedupe", *self._drive_scope_flags(self.cur_rem), "--dedupe-mode", mode]
        if by_hash:
            cmd.append("--by-hash")
        cmd.append(target)

        rem = self.cur_rem
        rel = self.cur_path
        self.SetStatusText(_("Поиск дубликатов..."))
        accessible_helper.speak(_("Поиск дубликатов..."))

        def worker():
            stdout, stderr, code = run_rclone_full(cmd, timeout=300)

            def done():
                if self.IsBeingDeleted():
                    return
                report = "\n".join(x for x in (stdout, stderr) if x).strip()
                if not report:
                    report = _("Дубликатов не найдено.") if code == 0 else _("Ошибка при проверке дубликатов.")
                self.SetStatusText(_("Проверка дубликатов завершена"))
                accessible_helper.speak(_("Проверка дубликатов завершена"))
                if mode != "list":
                    self.mount_manager.invalidate_cache_async(rem, "" if full_disk else rel)
                    self.refresh_files()
                dlg = PropertiesDlg(self, report)
                dlg.SetTitle(_("Результат поиска дубликатов"))
                dlg.ShowModal()
                dlg.Destroy()

            wx.CallAfter(done)

        threading.Thread(target=worker, daemon=True).start()

    def on_sync_folder(self, e):
        if not self.cur_rem:
            return
        remote_dir = self.get_current_remote_dir()
        d = SyncDlg(self, remote_dir)
        if d.ShowModal() != wx.ID_OK:
            d.Destroy()
            return
        local_dir, local_to_cloud = d.get_values()
        d.Destroy()

        if not local_dir or not os.path.isdir(local_dir):
            wx.MessageBox(_("Укажите существующую локальную папку на ПК."), _("Синхронизация"), wx.OK | wx.ICON_WARNING, parent=self)
            return

        src, dst = (local_dir, remote_dir) if local_to_cloud else (remote_dir, local_dir)
        confirm = _("Синхронизировать:\n{src}\n→\n{dst}\n\nЛишние файлы в папке назначения будут удалены. Продолжить?").format(src=src, dst=dst)
        if wx.MessageBox(confirm, _("Синхронизация"), wx.YES_NO | wx.ICON_WARNING, parent=self) != wx.YES:
            return

        rem = self.cur_rem
        rel = self.cur_path
        args = [RCLONE_EXE, "--config", CONF_PATH, "sync", *self._drive_scope_flags(rem), src, dst]
        args = self._append_transfer_flags(args, [rem])
        self.create_transfer_dialog(
            f"{_('Синхронизация')}: {os.path.basename(local_dir.rstrip(os.sep)) or remote_dir}",
            args,
            on_finish_callback=lambda r=rem, p=rel: self.mount_manager.invalidate_cache_async(r, p),
            refresh_after=True,
        )

    def restore_saved_mounts(self):
        saved = get_saved_mounts()
        if not saved or not is_winfsp_installed():
            return

        def worker():
            for rem, entry in saved.items():
                if self.IsBeingDeleted():
                    return
                if isinstance(entry, dict):
                    tgt = entry.get("target", "")
                    sub = entry.get("subpath", "")
                else:
                    tgt = str(entry)
                    sub = ""
                if not tgt:
                    continue
                ok, info = self.mount_manager.mount_remote(rem, tgt, cloud_subpath=sub)
                if ok:
                    wx.CallAfter(self.SetStatusText, f"{_('Диск подключён')}: {info}")

        threading.Thread(target=worker, daemon=True).start()

    def on_about(self, e):
        dlg = AboutDlg(self)
        dlg.ShowModal()
        dlg.Destroy()

    def check_app_updates(self, silent_if_latest=False):
        if not silent_if_latest:
            self.SetStatusText(_("Проверка обновления программы..."))
            accessible_helper.speak(_("Проверка обновления программы..."))

        def worker():
            res = check_app_update()
            wx.CallAfter(self._on_app_update_checked, res, silent_if_latest)

        threading.Thread(target=worker, daemon=True).start()

    def _on_app_update_checked(self, res, silent_if_latest):
        if self.IsBeingDeleted():
            return
        if res.get("error"):
            if not silent_if_latest:
                wx.MessageBox(res["error"], _("Обновление программы"), wx.OK | wx.ICON_WARNING, parent=self)
                self.SetStatusText(res["error"])
            return

        if not res.get("has_update"):
            if not silent_if_latest:
                msg = f"{_('Установлена актуальная версия программы')}: {res.get('current')}"
                self.SetStatusText(msg)
                accessible_helper.speak(msg)
                wx.MessageBox(msg, _("Обновление программы"), wx.OK | wx.ICON_INFORMATION, parent=self)
            return

        if not res.get("asset_url"):
            return

        dlg = AppUpdateDlg(self, res.get("current", ""), res.get("latest", ""), res.get("notes", ""))
        choice = dlg.ShowModal()
        dlg.Destroy()
        if choice != wx.ID_OK:
            return

        self.SetStatusText(_("Скачивание обновления программы..."))
        accessible_helper.speak(_("Скачивание обновления программы..."))

        prog_dlg = AppUpdateProgressDlg(self)
        prog_dlg.Show()
        prog_dlg.Raise()

        def worker():
            last_ui_ts = [0.0]

            def on_progress(downloaded, total, percent, phase):
                now = time.time()
                if phase == "download" and percent not in (0, 100) and (now - last_ui_ts[0] < 0.15):
                    return
                last_ui_ts[0] = now
                if not self.IsBeingDeleted() and prog_dlg and not prog_dlg.IsBeingDeleted():
                    wx.CallAfter(prog_dlg.update_progress, downloaded, total, percent, phase)

            def is_cancelled():
                return self.IsBeingDeleted() or not prog_dlg or prog_dlg.IsBeingDeleted() or prog_dlg.cancelled

            try:
                prepared = download_app_update(
                    res["asset_url"],
                    res["asset_name"],
                    progress_cb=on_progress,
                    cancel_check=is_cancelled,
                )

                def on_ready():
                    if prog_dlg and not prog_dlg.IsBeingDeleted():
                        prog_dlg.Destroy()
                    if self.IsBeingDeleted():
                        cleanup_prepared_update(prepared)
                        return

                    self.SetStatusText(_("Обновление загружено"))
                    accessible_helper.speak(_("Обновление загружено и готово к установке"))
                    prompt = (
                        f"{_('Обновление Cloud Explorer')} ({res.get('latest', '')}) {_('загружено и готово к установке.')}\n\n"
                        f"{_('Перезапустить программу сейчас для установки обновления?')}"
                    )
                    if wx.MessageBox(prompt, _("Обновление программы"), wx.YES_NO | wx.ICON_QUESTION, parent=self) == wx.YES:
                        try:
                            launch_app_update(prepared)
                            self.force_exit()
                        except Exception as launch_ex:
                            wx.MessageBox(
                                f"{_('Не удалось обновить программу')}:\n{launch_ex}",
                                _("Ошибка"),
                                wx.OK | wx.ICON_ERROR,
                                parent=self,
                            )
                    else:
                        cleanup_prepared_update(prepared)

                wx.CallAfter(on_ready)
            except InterruptedError:
                def on_cancelled():
                    if prog_dlg and not prog_dlg.IsBeingDeleted():
                        prog_dlg.Destroy()
                    if not self.IsBeingDeleted():
                        self.SetStatusText(_("Обновление отменено"))
                        accessible_helper.speak(_("Обновление отменено"))

                wx.CallAfter(on_cancelled)
            except Exception as ex:
                def on_err():
                    if prog_dlg and not prog_dlg.IsBeingDeleted():
                        prog_dlg.Destroy()
                    if not self.IsBeingDeleted():
                        self.SetStatusText(_("Ошибка обновления программы"))
                        accessible_helper.speak(_("Ошибка обновления программы"))
                        wx.MessageBox(
                            f"{_('Не удалось обновить программу')}:\n{ex}",
                            _("Ошибка"),
                            wx.OK | wx.ICON_ERROR,
                            self,
                        )

                wx.CallAfter(on_err)

        threading.Thread(target=worker, daemon=True).start()

    def on_winfsp_dialog(self, e):
        dlg = WinFspDlg(self, self.mount_manager)
        dlg.ShowModal()
        dlg.Destroy()

    def check_winfsp_updates_silent(self):
        if not is_winfsp_installed():
            return

        def worker():
            res = check_winfsp_update()
            if res.get("has_update"):
                def ask():
                    if self.IsBeingDeleted():
                        return
                    prompt = (
                        f"{_('Доступна новая версия WinFsp')}: {res.get('latest')}\n"
                        f"{_('Текущая версия')}: {res.get('current')}\n\n"
                        f"{_('Скачать и запустить обновление сейчас?')}"
                    )
                    if wx.MessageBox(prompt, _("Обновление WinFsp"), wx.YES_NO | wx.ICON_QUESTION, parent=self) == wx.YES:
                        download_and_run_winfsp_msi(self, res.get("msi_url"), res.get("msi_name"), status_callback=self.SetStatusText)

                wx.CallAfter(ask)

        threading.Thread(target=worker, daemon=True).start()

    def check_rclone_updates(self, silent_if_latest=False):
        if not silent_if_latest:
            self.SetStatusText(_("Проверка обновления rclone..."))
            accessible_helper.speak(_("Проверка обновления rclone..."))

        def worker():
            res = check_rclone_update()
            wx.CallAfter(self._on_rclone_update_checked, res, silent_if_latest)

        threading.Thread(target=worker, daemon=True).start()

    def _on_rclone_update_checked(self, res, silent_if_latest):
        if self.IsBeingDeleted():
            return
        if res.get("error"):
            if not silent_if_latest:
                wx.MessageBox(res["error"], _("Обновление rclone"), wx.OK | wx.ICON_WARNING)
                self.SetStatusText(res["error"])
            return

        if not res.get("has_update"):
            if not silent_if_latest:
                msg = f"{_('Установлена актуальная версия rclone')}: {res.get('current')}"
                self.SetStatusText(msg)
                accessible_helper.speak(msg)
                wx.MessageBox(msg, _("Обновление rclone"), wx.OK | wx.ICON_INFORMATION)
            return

        branch_label = _("Бета (тестовая)") if res.get("channel") == "beta" else _("Релизная (стабильная)")
        if res.get("is_switch"):
            prompt = (
                f"{_('Выбрана ветка rclone')}: {branch_label}\n"
                f"{_('Версия для установки')}: {res.get('latest')}\n"
                f"{_('Текущая версия')}: {res.get('current')}\n\n"
                f"{_('Установить эту версию rclone.exe сейчас?')}"
            )
        else:
            prompt = (
                f"{_('Доступна новая версия rclone')}: {res.get('latest')} ({branch_label})\n"
                f"{_('Текущая версия')}: {res.get('current')}\n\n"
                f"{_('Обновить rclone.exe сейчас?')}"
            )
        if wx.MessageBox(prompt, _("Обновление rclone"), wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
            return

        self.SetStatusText(_("Обновление rclone..."))
        accessible_helper.speak(_("Обновление rclone..."))

        def updater():
            ok, stdout, stderr = run_rclone_selfupdate()

            def done():
                if ok:
                    msg = f"{_('rclone успешно обновлён до версии')} {res.get('latest')}"
                    self.SetStatusText(msg)
                    accessible_helper.speak(msg)
                    wx.MessageBox(msg, _("Обновление rclone"), wx.OK | wx.ICON_INFORMATION)
                else:
                    msg = f"{_('Не удалось обновить rclone')}:\n{stderr or stdout}"
                    self.SetStatusText(_("Ошибка обновления rclone"))
                    accessible_helper.speak(_("Ошибка обновления rclone"))
                    wx.MessageBox(msg, _("Ошибка"), wx.OK | wx.ICON_ERROR)

            wx.CallAfter(done)

        threading.Thread(target=updater, daemon=True).start()

    def on_search(self, e):
        dlg = SearchResultsDlg(self)
        dlg.Show()
        dlg.Raise()

    def get_help_file_path(self):
        lang = "en"
        try:
            lang = get_language_setting()
            if lang == "system":
                lang = get_system_language()
        except Exception:
            try:
                lang = get_current_language()
            except Exception:
                lang = "en"
        if lang not in ("ru", "tr", "en"):
            lang = "en"

        names = {
            "ru": "help_ru.html",
            "tr": "help_tr.html",
            "en": "help_en.html",
        }
        target_name = names.get(lang, "help_en.html")

        for base_dir in (APP_DIR, RESOURCE_DIR):
            doc_dir = os.path.join(base_dir, "document")
            path = os.path.join(doc_dir, target_name)
            if os.path.exists(path):
                return path
            fallback = os.path.join(doc_dir, "help_en.html")
            if os.path.exists(fallback):
                return fallback

        return os.path.join(APP_DIR, "document", target_name)

    def on_help(self, e):
        path = self.get_help_file_path()
        if os.path.exists(path):
            try:
                if hasattr(os, "startfile"):
                    os.startfile(path)
                else:
                    webbrowser.open(path)
            except Exception as ex:
                wx.MessageBox(f"{_('Не удалось открыть справку')}: {ex}", _("Ошибка"), wx.OK | wx.ICON_ERROR)
        else:
            wx.MessageBox(
                f"{_('Файл справки не найден')}:\n{path}",
                _("Справка"),
                wx.OK | wx.ICON_INFORMATION
            )

    def on_exit_menu(self, e):
        self.force_exit()

    def on_settings(self, e):
        d = LanguageSettingsDlg(self, winfsp_callback=lambda: self.on_winfsp_dialog(None))
        old_lang = get_language_setting()
        old_theme = get_theme_setting()
        old_rclone_channel = get_rclone_channel()
        old_temp_dir = get_custom_temp_dir()

        if d.ShowModal() == wx.ID_OK:
            new_lang = d.get_selected_value()
            new_theme = d.get_selected_theme()
            new_rclone_channel = d.get_rclone_channel()
            new_temp_dir = d.get_temp_dir()
            set_autostart_enabled(d.get_autostart())
            save_minimize_to_tray(d.get_minimize_to_tray())
            save_auto_update_enabled(d.get_auto_update())
            save_logging_enabled(d.get_logging_enabled())
            save_rclone_channel(new_rclone_channel)
            save_transfer_settings(d.get_transfer_settings_values())
            if new_temp_dir != old_temp_dir:
                self.cleanup_temp_dir()
                save_custom_temp_dir(new_temp_dir)
                if new_temp_dir and get_effective_temp_dir() != os.path.abspath(new_temp_dir):
                    wx.MessageBox(
                        _("Не удалось использовать указанную временную папку (нет прав или путь недоступен). Будет использована системная папка."),
                        _("Временная папка"),
                        wx.OK | wx.ICON_WARNING,
                        parent=self,
                    )
                elif self.mount_manager.get_mounted_map():
                    wx.MessageBox(
                        _("Папка временных файлов сохранена. Для применения нового пути кэша к уже подключённым дискам переподключите их."),
                        _("Временная папка"),
                        wx.OK | wx.ICON_INFORMATION,
                        parent=self,
                    )
            save_hotkeys(d.get_hotkeys_map())
            self.apply_hotkeys()

            if new_theme != old_theme:
                save_theme_setting(new_theme)
                apply_theme(self)

            if new_lang != old_lang:
                save_language_setting(new_lang)

                res = wx.MessageBox(
                    _("Для применения языка требуется перезапуск программы.\nПерезапустить сейчас?"),
                    _("Смена языка"),
                    wx.YES_NO | wx.ICON_QUESTION
                )

                if res == wx.YES:
                    d.Destroy()
                    self._stop_ipc_listener()
                    self.mount_manager.unmount_all()
                    self.cleanup_temp_dir()
                    encrypt_config()
                    _release_single_instance()
                    extra_args = [x for x in sys.argv[1:] if x != "--wait-restart"] + ["--wait-restart"]
                    if getattr(sys, "frozen", False):
                        subprocess.Popen([sys.executable] + extra_args)
                    else:
                        subprocess.Popen([sys.executable, os.path.abspath(__file__)] + extra_args)
                    self.Destroy()
                    return
                reload_translations()
                self.refresh_ui_texts()
                self.refresh_remotes()
            else:
                reload_translations()
                self.refresh_ui_texts()
                self.refresh_remotes()

            if new_rclone_channel != old_rclone_channel and (
                new_lang == old_lang or locals().get("res") != wx.YES
            ):
                wx.CallAfter(lambda: self.check_rclone_updates(silent_if_latest=False))

        d.Destroy()

    def handle_action(self, cmd, n):
        items = self.get_selected_items_data()
        if cmd == "open":
            self.open_cloud_item(n)
        elif cmd == "copy_clipboard":
            self.copy_cloud_items_to_windows_clipboard(items)
        elif cmd == "cut":
            self.mark_clipboard_entry("move", items)
        elif cmd == "rename":
            self.do_rename(n)
        elif cmd == "link":
            self.do_public_link(n)
        elif cmd == "link_expire":
            self.do_public_link_expire(self.selected_item())
        elif cmd == "unlink":
            self.do_public_link_item(self.selected_item(), unlink=True)
        elif cmd == "props":
            self.show_properties(n)
        elif cmd in ["copy", "move"]:
            self.copy_move_items_to_cloud(items, cmd)
        elif cmd == "dl":
            self.do_download(n)
        elif cmd == "del":
            self.do_delete(n)
        elif cmd == "del_perm":
            self.do_delete_items(items, permanent=True)
        elif cmd == "untrash":
            self.on_untrash_selected(None)

    def on_enter(self, e):
        name = self.get_selected_name()
        if name:
            self.open_cloud_item(name)

    def on_copy_public_link_hotkey(self, e):
        name = self.get_selected_name()
        if name:
            self.do_public_link(name)

    def on_properties_hotkey(self, e):
        name = self.get_selected_name()
        if name:
            self.show_properties(name)

    def on_download_hotkey(self, e):
        items = self.get_selected_items_data()
        if items:
            self.do_download_items(items)

    def on_delete_hotkey(self, e):
        items = self.get_selected_items_data()
        if items:
            self.do_delete_items(items)

    def on_delete_permanent_hotkey(self, e):
        items = self.get_selected_items_data()
        if items:
            self.do_delete_items(items, permanent=True)

    def on_copy_hotkey(self, e):
        items = self.get_selected_items_data()
        if items:
            self.copy_cloud_items_to_windows_clipboard(items)

    def on_cut_hotkey(self, e):
        items = self.get_selected_items_data()
        if items:
            self.mark_clipboard_entry("move", items)

    def on_paste_hotkey(self, e):
        self.do_paste()

    def on_rename_hotkey(self, e):
        name = self.get_selected_name()
        if name:
            self.do_rename(name)

    def on_key(self, e):
        key = e.GetKeyCode()

        if key == wx.WXK_BACK:
            self.cur_path = "/".join(self.cur_path.split("/")[:-1]).strip("/")
            self.refresh_files(announce=True)
            return

        combo = format_key_event(e)
        if combo:
            combo_up = combo.upper()
            hk = self.active_hotkeys or {}
            dispatch = {
                "refresh": lambda: self.refresh_files(announce=True),
                "rename": lambda: self.on_rename_hotkey(None),
                "props": lambda: self.on_properties_hotkey(None),
                "link": lambda: self.on_copy_public_link_hotkey(None),
                "download": lambda: self.on_download_hotkey(None),
                "copy": lambda: self.on_copy_hotkey(None),
                "cut": lambda: self.on_cut_hotkey(None),
                "paste": lambda: self.on_paste_hotkey(None),
                "delete": lambda: self.on_delete_hotkey(None),
                "delete_permanent": lambda: self.on_delete_permanent_hotkey(None),
                "mkdir": lambda: self.on_mkdir(None),
                "search": lambda: self.on_search(None),
                "help": lambda: self.on_help(None),
                "q_total": lambda: self.on_q_total(None),
                "q_used": lambda: self.on_q_used(None),
                "q_free": lambda: self.on_q_free(None),
                "transfers": lambda: self.on_show_transfers(None),
                "sort_name": lambda: self.set_sort(col=0, toggle_if_same=True),
                "sort_size": lambda: self.set_sort(col=1, toggle_if_same=True),
                "sort_type": lambda: self.set_sort(col=2, toggle_if_same=True),
                "sort_date": lambda: self.set_sort(col=3, toggle_if_same=True),
                "sort_order": lambda: self.set_sort(reverse=not self.sort_reverse),
            }
            for action, fn in dispatch.items():
                if hk.get(action, "").strip().upper() == combo_up:
                    fn()
                    return

        e.Skip()

    def on_mount_current(self, e):
        if not self.cur_rem:
            wx.MessageBox(_("Сначала выберите или добавьте облако."), _("Монтирование"), wx.OK | wx.ICON_INFORMATION)
            return
        self.mount_or_unmount_remote(self.cur_rem, parent_win=self)

    def mount_or_unmount_remote(self, remote_name, parent_win=None, on_change=None):
        win = parent_win or self
        mounted_target = self.mount_manager.get_mount_letter(remote_name)

        if mounted_target:
            target_desc = f"{mounted_target}:" if (len(mounted_target) == 1 and mounted_target.isalpha()) else mounted_target
            res = wx.MessageBox(
                _("Диск '{name}' сейчас подключён как {letter}.\n\nОтключить этот диск?").format(
                    name=remote_name,
                    letter=target_desc,
                ),
                _("Отключение диска"),
                wx.YES_NO | wx.ICON_QUESTION,
                parent=win,
            )
            if res == wx.YES:
                self.mount_manager.unmount_remote(remote_name)
                remove_mount_entry(remote_name)
                msg = f"{_('Диск отключён')}: {remote_name} ({target_desc})"
                self.SetStatusText(msg)
                accessible_helper.speak(msg)
                if callable(on_change):
                    on_change()
            return

        if not is_winfsp_installed():
            prompt_and_install_winfsp(win, status_callback=self.SetStatusText)
            return

        free_letters = get_free_drive_letters()
        dlg = MountTargetDlg(win, remote_name, free_letters)
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        chosen, subpath = dlg.get_values()
        dlg.Destroy()

        if not chosen:
            wx.MessageBox(_("Не указана буква диска или папка для монтирования."), _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=win)
            return

        is_ltr = len(chosen.rstrip(":")) == 1 and chosen.rstrip(":").isalpha()
        chosen_disp = f"{chosen.rstrip(':').upper()}:" if is_ltr else chosen
        self.SetStatusText(f"{_('Подключение диска')} {remote_name} -> {chosen_disp}...")
        accessible_helper.speak(f"{_('Подключение диска')} {chosen_disp}")

        def worker():
            ok, info = self.mount_manager.mount_remote(remote_name, chosen, cloud_subpath=subpath)

            def done():
                if ok:
                    save_mount_entry(remote_name, chosen, subpath=subpath)
                    msg = f"{_('Диск подключён')}: {info}"
                    self.SetStatusText(msg)
                    accessible_helper.speak(msg)
                    if callable(on_change):
                        on_change()
                    ready_note = (
                        _("Теперь диск доступен в «Этот компьютер».")
                        if is_ltr
                        else f"{_('Теперь папка доступна в Проводнике Windows')}: {chosen_disp}"
                    )
                    wx.MessageBox(
                        f"{msg}\n\n{ready_note}",
                        _("Монтирование"),
                        wx.OK | wx.ICON_INFORMATION,
                        parent=win,
                    )
                else:
                    msg = f"{_('Не удалось подключить диск')}:\n{info}"
                    self.SetStatusText(_("Ошибка подключения диска"))
                    accessible_helper.speak(_("Ошибка подключения диска"))
                    wx.MessageBox(msg, _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=win)

            wx.CallAfter(done)

        threading.Thread(target=worker, daemon=True).start()

    def on_manage(self, e):
        d = DiskManager(self)
        d.ShowModal()
        d.Destroy()
        self.refresh_remotes()

    def on_upload_file(self, e):
        d = wx.FileDialog(self, _("Выберите файл для загрузки"), style=wx.FD_OPEN | wx.FD_MULTIPLE)
        if d.ShowModal() == wx.ID_OK:
            self.upload_local_paths(d.GetPaths())
        d.Destroy()

    def on_upload_folder(self, e):
        d = wx.DirDialog(self, _("Выберите папку для загрузки"))
        if d.ShowModal() == wx.ID_OK:
            self.upload_local_paths([d.GetPath()])
        d.Destroy()

    def on_mkdir(self, e):
        d = InputDlg(self, _("Папка"), _("Имя:"))

        ok_btn = d.FindWindowById(wx.ID_OK)
        cancel_btn = d.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("ОК"))
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))

        if d.ShowModal() == wx.ID_OK:
            name = d.GetValue().strip()
            if name:
                target = self.build_remote_path(name)
                self.SetStatusText(_("Создание папки..."))
                accessible_helper.speak(_("Создание папки..."))

                parent_rel = self.cur_path
                target_rem = self.cur_rem

                def worker():
                    try:
                        out_unused, stderr, code = run_rclone_full(["mkdir", target], timeout=120)
                    except Exception as ex:
                        stderr, code = str(ex), -1

                    def done():
                        if self.IsBeingDeleted():
                            return
                        if code == 0:
                            txt = f"{_('Папка создана')}: {name}"
                            self.SetStatusText(txt)
                            accessible_helper.speak(txt)
                            self.mount_manager.invalidate_cache_async(target_rem, parent_rel)
                            self.refresh_files()
                            wx.CallLater(400, self.refresh_files)
                        else:
                            msg = f"{_('Не удалось создать папку')}: {stderr or 'rclone error'}"
                            self.SetStatusText(msg)
                            accessible_helper.speak(_("Не удалось создать папку"))
                            wx.MessageBox(msg, _("Ошибка"), wx.OK | wx.ICON_ERROR, parent=self)

                    wx.CallAfter(done)

                threading.Thread(target=worker, daemon=True).start()
        d.Destroy()


_SINGLE_INSTANCE_MUTEX = None
_MUTEX_NAME = "Local\\CloudExplorerSingleInstanceLock"


def _acquire_single_instance(wait_restart=False):
    global _SINGLE_INSTANCE_MUTEX
    if os.name != "nt":
        return True
    attempts = 40 if wait_restart else 1
    for _i in range(attempts):
        h = ctypes.windll.kernel32.CreateMutexW(None, False, _MUTEX_NAME)
        last_err = ctypes.windll.kernel32.GetLastError()
        if h and last_err != 183:  # ERROR_ALREADY_EXISTS = 183
            _SINGLE_INSTANCE_MUTEX = h
            return True
        if h:
            ctypes.windll.kernel32.CloseHandle(h)
        if not wait_restart:
            return False
        time.sleep(0.1)
    return False


def _release_single_instance():
    global _SINGLE_INSTANCE_MUTEX
    if _SINGLE_INSTANCE_MUTEX and os.name == "nt":
        try:
            ctypes.windll.kernel32.CloseHandle(_SINGLE_INSTANCE_MUTEX)
        except Exception:
            pass
        _SINGLE_INSTANCE_MUTEX = None


def _notify_existing_instance():
    port_file = os.path.join(tempfile.gettempdir(), "ce_instance.port")
    try:
        if os.path.exists(port_file):
            with open(port_file, "r", encoding="utf-8") as f:
                port = int(f.read().strip())
            with socket.create_connection(("127.0.0.1", port), timeout=1.5) as s:
                s.sendall(b"RAISE\n")
            return True
    except Exception:
        pass
    return False


if __name__ == "__main__":
    logger.install_global_error_hooks()
    if len(sys.argv) >= 3 and sys.argv[1] == "--link":
        try:
            handle_cli_link(sys.argv[2])
        except Exception as ex:
            logger.log_error(f"CLI --link error: {ex}", sys.exc_info())
    else:
        wait_restart = "--wait-restart" in sys.argv
        if not _acquire_single_instance(wait_restart=wait_restart):
            _notify_existing_instance()
            sys.exit(0)
        try:
            a = wx.App()
            decrypt_config()
            logger.set_logging_enabled(get_logging_enabled())
            reload_translations()
            if not get_license_accepted():
                lic = LicenseDlg(None)
                if lic.ShowModal() != wx.ID_OK:
                    lic.Destroy()
                    encrypt_config()
                    sys.exit(0)
                lic.Destroy()
                save_license_accepted(True)
            MainApp().Show()
            a.MainLoop()
        except Exception as ex:
            logger.log_error(f"Fatal startup/runtime error: {ex}", sys.exc_info())
            try:
                if os.name == "nt":
                    ctypes.windll.user32.MessageBoxW(
                        None,
                        f"Cloud Explorer error:\n{ex}\n\nLog: {logger.ERROR_LOG_FILE}",
                        "Cloud Explorer",
                        0x10,
                    )
            except Exception:
                pass
            sys.exit(1)
        finally:
            _release_single_instance()
