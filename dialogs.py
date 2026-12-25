import wx
import subprocess
import threading
import time
import os
import re
import tempfile
import uuid
import accessible_helper
from logger import log, log_command
from settings import apply_theme, get_effective_temp_dir, _


class MailruDlg(wx.Dialog):
    def __init__(self, parent, validator=None, allow_name_edit=True, initial_name="", initial_user=""):
        title = "Mail.ru" if allow_name_edit else f"{_('Переавторизовать')}: {initial_name}"
        size = (420, 385) if allow_name_edit else (420, 325)
        super().__init__(parent, title=title, size=size, style=wx.DEFAULT_DIALOG_STYLE)
        self._validator = validator
        self.allow_name_edit = allow_name_edit

        v = wx.BoxSizer(wx.VERTICAL)

        v.Add(wx.StaticText(self, label=_("Mail.ru требует пароль приложения:")), 0, wx.ALL, 10)

        btn_link = wx.Button(self, label=_("Получить пароль на Mail.ru"))
        link = "https://account.mail.ru/user/2-step-auth/passwords?back_url=https%3A%2F%2Fid.mail.ru%2Fsecurity"
        import webbrowser
        btn_link.Bind(wx.EVT_BUTTON, lambda e: webbrowser.open(link))
        v.Add(btn_link, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        v.Add(wx.StaticLine(self), 0, wx.EXPAND | wx.ALL, 10)

        if allow_name_edit:
            v.Add(wx.StaticText(self, label=_("Имя диска (оставьте пустым — подставится сервис и логин):")), 0, wx.LEFT | wx.RIGHT, 10)
            self.n = wx.TextCtrl(self, value=initial_name)
            v.Add(self.n, 0, wx.EXPAND | wx.ALL, 5)
        else:
            self.n = None

        v.Add(wx.StaticText(self, label=_("Почта:")), 0, wx.LEFT, 10)
        self.e = wx.TextCtrl(self, value=initial_user)
        v.Add(self.e, 0, wx.EXPAND | wx.ALL, 5)

        v.Add(wx.StaticText(self, label=_("Пароль приложения:")), 0, wx.LEFT, 10)
        self.p = wx.TextCtrl(self, style=wx.TE_PASSWORD)
        v.Add(self.p, 0, wx.EXPAND | wx.ALL, 5)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        v.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 10)

        self.SetSizer(v)
        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("ОК"))
            ok_btn.SetDefault()
            ok_btn.Bind(wx.EVT_BUTTON, self._on_ok)
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))
        self.SetAffirmativeId(wx.ID_OK)
        self.SetEscapeId(wx.ID_CANCEL)
        apply_theme(self)

    def _on_ok(self, e):
        if callable(self._validator):
            err = self._validator(self)
            if err:
                title, msg, focus_ctrl = err
                wx.MessageBox(msg, title, wx.OK | wx.ICON_WARNING, parent=self)
                if focus_ctrl:
                    wx.CallAfter(focus_ctrl.SetFocus)
                    if hasattr(focus_ctrl, "SelectAll"):
                        wx.CallAfter(focus_ctrl.SelectAll)
                return
        e.Skip()


class InputDlg(wx.TextEntryDialog):
    def __init__(self, parent, title, label, value=""):
        super().__init__(parent, label, title, value)


class TransferProgressDlg(wx.Dialog):
    def __init__(self, parent, title, cmd_args, on_finish_callback=None):
        super().__init__(
            parent,
            title=title,
            size=(620, 380),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER
        )

        self.cmd_args = cmd_args
        self.on_finish_callback = on_finish_callback
        self.process = None
        self.is_cancelled = False
        self.transfer_finished = False
        self.return_code = 0
        self.error_text = ""

        self.last_display = _("Подготовка передачи...")
        self.pending_display = None
        self.pending_percent = None
        self.last_logged_permission_error = 0

        self.log_file = os.path.join(
            get_effective_temp_dir(),
            f"ce_transfer_{uuid.uuid4().hex}.log"
        )
        self.last_ui_update_time = 0.0
        self.ui_update_interval = 2.0

        main_sizer = wx.BoxSizer(wx.VERTICAL)

        self.status_text = wx.TextCtrl(
            self,
            style=wx.TE_MULTILINE | wx.TE_READONLY
        )
        self.status_text.SetFont(
            wx.Font(12, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        )
        self.status_text.ChangeValue(self.last_display)
        main_sizer.Add(self.status_text, 1, wx.EXPAND | wx.ALL, 20)

        self.btn_sizer = wx.BoxSizer(wx.HORIZONTAL)

        self.btn_hide = wx.Button(self, label=_("Скрыть"))
        self.btn_hide.Bind(wx.EVT_BUTTON, self.on_hide)
        self.btn_sizer.Add(self.btn_hide, 0, wx.RIGHT, 10)

        self.btn_cancel = wx.Button(self, label=_("Отмена"))
        self.btn_cancel.Bind(wx.EVT_BUTTON, self.on_cancel)
        self.btn_sizer.Add(self.btn_cancel, 0)

        main_sizer.Add(self.btn_sizer, 0, wx.ALIGN_CENTER | wx.BOTTOM, 15)

        self.SetSizer(main_sizer)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        apply_theme(self)

        threading.Thread(target=self.run_transfer, daemon=True).start()
        threading.Thread(target=self.read_log, daemon=True).start()

    def _cleanup_log_file(self):
        try:
            if self.log_file and os.path.exists(self.log_file):
                os.remove(self.log_file)
        except Exception:
            pass

    def run_transfer(self):
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0

        full_cmd = self.cmd_args + [
            "--stats", "1s",
            "--stats-one-line",
            "--stats-log-level", "NOTICE",
            "--log-level", "NOTICE",
            "--log-file", self.log_file
        ]

        log("Запуск rclone...")
        log(f"Команда: {' '.join(full_cmd)}")

        try:
            self.process = subprocess.Popen(
                full_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                startupinfo=si,
                universal_newlines=True,
                encoding="utf-8",
                errors="ignore"
            )
            stdout, stderr = self.process.communicate()
            self.return_code = self.process.returncode
            self.error_text = (stderr or "").strip()
            log_command(full_cmd, stdout, stderr, self.process.returncode)
        except Exception as ex:
            self.return_code = -1
            self.error_text = str(ex)
            log(f"Ошибка запуска rclone: {ex}")

        if not self.is_cancelled:
            time.sleep(0.25)
            if not self.IsBeingDeleted():
                wx.CallAfter(self.on_finish)
        else:
            self._cleanup_log_file()

    def read_log(self):
        last_pos = 0

        while not self.is_cancelled and not self.transfer_finished:
            if not os.path.exists(self.log_file):
                time.sleep(0.2)
                continue

            try:
                with open(self.log_file, "r", encoding="utf-8", errors="ignore") as f:
                    f.seek(last_pos)
                    data = f.read()
                    last_pos = f.tell()

                if data and not self.is_cancelled and not self.transfer_finished:
                    for line in data.splitlines():
                        line = line.strip()
                        if not line:
                            continue

                        display = self.build_progress_text(line)
                        if display and not self.IsBeingDeleted():
                            wx.CallAfter(self.queue_or_apply_progress, display)

            except PermissionError:
                now = time.time()
                if now - self.last_logged_permission_error > 3:
                    log("Лог передачи временно занят другим процессом")
                    self.last_logged_permission_error = now
            except Exception as e:
                log(f"Ошибка чтения лога передачи: {e}")

            time.sleep(0.2)

    def normalize_units(self, text):
        replacements = [
            ("KiB", "КБ"),
            ("MiB", "МБ"),
            ("GiB", "ГБ"),
            ("TiB", "ТБ"),
            ("PiB", "ПБ"),
            ("kB", "КБ"),
            ("MB", "МБ"),
            ("GB", "ГБ"),
            ("TB", "ТБ"),
            ("PB", "ПБ"),
            (" B/s", " Б/с"),
            (" KB/s", " КБ/с"),
            (" MB/s", " МБ/с"),
            (" GB/s", " ГБ/с"),
            (" TB/s", " ТБ/с"),
            (" PB/s", " ПБ/с"),
        ]

        result = text
        for old, new in replacements:
            result = result.replace(old, new)
        return result.strip()

    def humanize_eta(self, eta_text):
        eta_text = eta_text.strip()

        if eta_text == "-" or not eta_text:
            return _("неизвестно")
        if eta_text == "0s":
            return f"0 {_('сек')}"

        match = re.fullmatch(r'(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?', eta_text)
        if not match:
            return eta_text

        hours = int(match.group(1) or 0)
        minutes = int(match.group(2) or 0)
        seconds = int(match.group(3) or 0)

        parts = []
        if hours:
            parts.append(f"{hours} {_('ч')}")
        if minutes:
            parts.append(f"{minutes} {_('мин')}")
        if seconds or not parts:
            parts.append(f"{seconds} {_('сек')}")

        return " ".join(parts)

    def extract_percent(self, text):
        m = re.search(r'(\d{1,3})%', text)
        if not m:
            return None
        try:
            return int(m.group(1))
        except Exception:
            return None

    def build_progress_text(self, line):
        m = re.search(
            r'NOTICE:\s*(.+?\s/\s.+?),\s*([0-9]{1,3}%|-),\s*(.+?/s),\s*ETA\s+(.+)$',
            line
        )
        if not m:
            return None

        data_part = self.normalize_units(m.group(1).strip())
        percent_part = m.group(2).strip()
        speed_part = self.normalize_units(m.group(3).strip())
        eta_part = self.humanize_eta(m.group(4).strip())

        return (
            f"{_('ПРОГРЕСС')}: {percent_part}\n\n"
            f"{_('ДАННЫЕ')}: {data_part}\n"
            f"{_('СКОРОСТЬ')}: {speed_part}\n"
            f"{_('ОСТАЛОСЬ')}: {eta_part}"
        )

    def queue_or_apply_progress(self, text):
        if self.IsBeingDeleted() or self.transfer_finished or self.is_cancelled:
            return
        self.pending_display = text
        self.pending_percent = self.extract_percent(text)

        if self.pending_percent == 100:
            self.apply_pending(force=True)
            return

        now = time.time()
        if now - self.last_ui_update_time >= self.ui_update_interval:
            self.apply_pending(force=False)

    def apply_pending(self, force=False):
        if not self.pending_display or self.IsBeingDeleted():
            return

        now = time.time()
        if not force and (now - self.last_ui_update_time < self.ui_update_interval):
            return

        new_text = self.pending_display
        self.last_display = new_text
        self.pending_display = None

        try:
            ins = self.status_text.GetInsertionPoint()
            sel_start, sel_end = self.status_text.GetSelection()
        except Exception:
            ins = 0
            sel_start, sel_end = 0, 0

        self.status_text.ChangeValue(new_text)

        max_len = len(new_text)
        ins = min(ins, max_len)
        sel_start = min(sel_start, max_len)
        sel_end = min(sel_end, max_len)

        try:
            self.status_text.SetInsertionPoint(ins)
            self.status_text.SetSelection(sel_start, sel_end)
        except Exception:
            pass

        self.last_ui_update_time = now

    def on_hide(self, e):
        self.Hide()

    def on_cancel(self, e):
        if self.transfer_finished:
            self.Destroy()
            return

        self.is_cancelled = True
        if self.process and self.process.poll() is None:
            try:
                self.process.terminate()
                try:
                    self.process.wait(timeout=1.5)
                except Exception:
                    si = subprocess.STARTUPINFO()
                    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    si.wShowWindow = 0
                    subprocess.run(
                        ['taskkill', '/F', '/T', '/PID', str(self.process.pid)],
                        startupinfo=si
                    )
            except Exception:
                pass
        self._cleanup_log_file()
        accessible_helper.speak(_("Передача отменена"))
        self.Destroy()

    def on_close(self, e):
        if self.transfer_finished:
            self.Destroy()
        else:
            self.Hide()

    def on_finish(self):
        if self.IsBeingDeleted():
            return
        self.transfer_finished = True
        self.apply_pending(force=True)

        # Read any trailing error lines from log file if stderr is empty
        err_detail = self.error_text
        if self.return_code != 0 and not err_detail and os.path.exists(self.log_file):
            try:
                with open(self.log_file, "r", encoding="utf-8", errors="ignore") as f:
                    err_lines = [l.strip() for l in f if "ERROR" in l]
                if err_lines:
                    err_detail = "\n".join(err_lines[-3:])
            except Exception:
                pass

        self._cleanup_log_file()

        final_text = self.last_display or ""
        if self.return_code == 0:
            banner = _("--- ОПЕРАЦИЯ ЗАВЕРШЕНА ---")
            spoken = _("Готово")
        else:
            banner = _("--- ОШИБКА ОПЕРАЦИИ ---")
            if err_detail:
                banner += f"\n{err_detail}"
            spoken = _("Ошибка передачи")

        final_text = f"{final_text}\n\n{banner}" if final_text else banner

        try:
            ins = self.status_text.GetInsertionPoint()
            sel_start, sel_end = self.status_text.GetSelection()
        except Exception:
            ins = 0
            sel_start, sel_end = 0, 0

        self.last_display = final_text
        self.status_text.ChangeValue(final_text)

        max_len = len(final_text)
        ins = min(ins, max_len)
        sel_start = min(sel_start, max_len)
        sel_end = min(sel_end, max_len)

        try:
            self.status_text.SetInsertionPoint(ins)
            self.status_text.SetSelection(sel_start, sel_end)
        except Exception:
            pass

        self.btn_sizer.Clear(True)
        self.btn_cancel = wx.Button(self, label=_("Закрыть"))
        self.btn_cancel.Bind(wx.EVT_BUTTON, lambda e: self.Destroy())
        self.btn_sizer.Add(self.btn_cancel)

        self.Layout()
        accessible_helper.speak(spoken)

        if callable(self.on_finish_callback):
            try:
                self.on_finish_callback()
            except Exception as e:
                log(f"Ошибка callback после завершения передачи: {e}")
