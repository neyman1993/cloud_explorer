import wx, json
from settings import run_rclone, apply_theme, _
import accessible_helper

class TreeDialog(wx.Dialog):
    def __init__(self, parent, title):
        super().__init__(parent, title=title, size=(400, 500), style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        
        v = wx.BoxSizer(wx.VERTICAL)
        self.tree = wx.TreeCtrl(self, style=wx.TR_HAS_BUTTONS | wx.TR_SINGLE)
        self.root = self.tree.AddRoot(_("Облака"))
        
        v.Add(self.tree, 1, wx.EXPAND | wx.ALL, 10)
        
        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        v.Add(btns, 0, wx.ALIGN_RIGHT | wx.ALL, 10)
        
        self.SetSizer(v)
        ok_btn = self.FindWindowById(wx.ID_OK)
        cancel_btn = self.FindWindowById(wx.ID_CANCEL)
        if ok_btn:
            ok_btn.SetLabel(_("ОК"))
        if cancel_btn:
            cancel_btn.SetLabel(_("Отмена"))
        self.tree.Bind(wx.EVT_TREE_ITEM_EXPANDING, self.on_expand)
        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, self.on_select)
        
        self.load_remotes()
        apply_theme(self)

    def load_remotes(self):
        out = run_rclone(["listremotes"])
        rems = [l.strip().rstrip(':') for l in out.splitlines() if l.strip()]
        for r in rems:
            item = self.tree.AppendItem(self.root, r)
            self.tree.SetItemHasChildren(item, True)
            self.tree.SetItemData(item, {"remote": r, "path": ""})
        self.tree.Expand(self.root)

    def on_expand(self, e):
        item = e.GetItem()
        if item == self.root: return
        
        # Очищаем старые подпапки
        self.tree.DeleteChildren(item)
        data = self.tree.GetItemData(item)
        
        out = run_rclone(["lsjson", f"{data['remote']}:{data['path']}", "--dirs-only"])
        try:
            dirs = json.loads(out)
            for d in dirs:
                new_path = f"{data['path']}/{d['Name']}".strip("/")
                child = self.tree.AppendItem(item, d['Name'])
                self.tree.SetItemData(child, {"remote": data['remote'], "path": new_path})
                self.tree.SetItemHasChildren(child, True)
        except: pass

    def on_select(self, e):
        item = e.GetItem()
        if item != self.root:
            data = self.tree.GetItemData(item)
            txt = f"{data['remote']}:/{data['path']}"
            accessible_helper.speak(txt)

    def GetSelectedPath(self):
        item = self.tree.GetSelection()
        if not item or item == self.root: return None
        data = self.tree.GetItemData(item)
        return f"{data['remote']}:{data['path']}"