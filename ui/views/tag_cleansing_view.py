"""Dataset-wide tag quality review and batch editing view（タブ6「🧹 タグクレンジング」）.

サブタブごとのクラスに分けてある（Issue #4）。この親は、サブタブの切り替え、シグナルの中継、
データセットの変更通知（apply_dataset_change）の振り分けだけを受け持つ。

- 🧽 不要タグ削除: ui/views/tag_cleansing_remove.py（RemoveTagsTab）。画像比較の前に使うので先頭に置く
- 🖼️ 画像比較: ui/views/tag_cleansing_compare.py（CompareTab）
- 📊 集計・確認: ui/views/tag_cleansing_findings.py（FindingsTab）
- 🤖 AIタグ補完: ui/views/ai_assist_view.py（AITagAssistView）
"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from ui.dataset_events import Change
from ui.views.ai_assist_view import AITagAssistView
from ui.views.tag_cleansing_compare import CompareTab
from ui.views.tag_cleansing_findings import FindingsTab
from ui.views.tag_cleansing_remove import RemoveTagsTab
from core.i18n import tr


class TagCleansingView(QWidget):
    data_changed = Signal()
    dictionary_saved = Signal()
    save_requested = Signal()
    always_delete_requested = Signal(list)  # 不要タグ削除の「次回からも自動で消す」

    def __init__(self, dataset, undo_stack, config_mgr, suggester=None, parent=None, ai_service=None,
                 history_mgr=None):
        super().__init__(parent)
        self.ai_service = ai_service
        self.history_mgr = history_mgr
        self.dataset = dataset
        self.undo_stack = undo_stack
        self.config_mgr = config_mgr
        self.suggester = suggester
        self._init_ui()

    def set_suggester(self, suggester):
        self.suggester = suggester
        self.remove_tab.set_suggester(suggester)
        self.compare_tab.set_suggester(suggester)
        self.stats_tab.set_suggester(suggester)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        self.subtabs = QTabWidget()
        self.remove_tab = RemoveTagsTab(self.dataset, self.undo_stack, self.config_mgr, self.suggester,
                                        history_mgr=self.history_mgr)
        self.remove_tab.data_changed.connect(self.data_changed.emit)
        self.remove_tab.always_delete_requested.connect(self.always_delete_requested.emit)
        self.compare_tab = CompareTab(self.dataset, self.undo_stack, self.config_mgr, self.suggester)
        self.stats_tab = FindingsTab(self.dataset, self.undo_stack, self.config_mgr, self.suggester)
        for tab in (self.compare_tab, self.stats_tab):
            tab.data_changed.connect(self.data_changed.emit)
            tab.dictionary_saved.connect(self.dictionary_saved.emit)
        self.stats_tab.refresh_requested.connect(self.refresh)
        self.subtabs.addTab(self.remove_tab, tr("🧽 不要タグ削除"))
        self.subtabs.addTab(self.compare_tab, tr("🖼️ 画像比較"))
        self.subtabs.addTab(self.stats_tab, tr("📊 集計・確認"))
        self.ai_view = None
        if self.ai_service is not None:
            self.ai_view = AITagAssistView(self.dataset, self.undo_stack, self.ai_service)
            self.ai_view.data_changed.connect(self.data_changed.emit)
            self.ai_view.save_requested.connect(self.save_requested.emit)
            self.subtabs.addTab(self.ai_view, tr("🤖 AIタグ補完"))
        self.subtabs.currentChanged.connect(self._on_subtab_changed)
        layout.addWidget(self.subtabs)
        self.refresh()

    # ---------------------------------------------------------------- 表示の切り替え
    def activate(self):
        """タブ6が表示されたとき: 表示中のサブタブを最新にし、画像比較のサムネイルを読み込む。"""
        if self._stats_tab_active() and self.stats_tab.findings_dirty:
            self.stats_tab.refresh_findings()
        if self._ai_tab_active():
            self.ai_view.activate()
        self.compare_tab.activate()

    def _stats_tab_active(self) -> bool:
        return self.subtabs.currentWidget() is self.stats_tab

    def _ai_tab_active(self) -> bool:
        return self.ai_view is not None and self.subtabs.currentWidget() is self.ai_view

    def _on_subtab_changed(self, index):
        if self.subtabs.widget(index) is self.stats_tab and self.stats_tab.findings_dirty:
            self.stats_tab.refresh_findings()
        elif self.ai_view is not None and self.subtabs.widget(index) is self.ai_view:
            self.ai_view.activate()

    # ---------------------------------------------------------------- 更新
    def apply_dataset_change(self, change):
        """データセットの変更を表示に反映する（ui.dataset_events から呼ばれる）。"""
        if change.has(Change.DICTIONARY):
            # AIタグ補完のカテゴリ（辞書・カテゴリ順・問答無用タグ）を作り直す
            if self.ai_view is not None:
                self.ai_view.settings_changed()
            elif self.ai_service is not None:
                self.ai_service.refresh_categories()
        self.refresh()

    def refresh(self):
        """全サブタブを最新にする。集計・確認は表示中のときだけ作り直し、それ以外は表示時に作り直す。"""
        self.stats_tab.invalidate()
        self.remove_tab.refresh()
        self.compare_tab.refresh()
        if self._stats_tab_active():
            self.stats_tab.refresh_findings()
        if self.ai_view is not None:
            self.ai_view.refresh()
