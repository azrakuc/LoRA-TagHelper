import logging
import time
from pathlib import Path

from PySide6.QtCore import Qt, QEventLoop, QProcess, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QTabWidget,
    QMessageBox, QStatusBar, QFileDialog,
)

from core.dataset import DatasetModel
from core.tag_cleaner import TagCleaner
from core.config_manager import ConfigManager
from core.history_manager import HistoryManager
from core.tag_translation import STORE_FILE_NAME, TagTranslator, TranslationStore
from core.backup_manager import BackupManager
from core.undo_stack import UndoStack
from ui.dataset_events import Change, DatasetEvents
from ui.gc_tuning import freeze_long_lived_objects
from core.tag_suggester import TagSuggester
from ui.views.tag_manager_view import TagManagerView
from ui.views.tag_cleansing_view import TagCleansingView
from ui.widgets.translation_ui import (
    request_cancel, set_ai_service, set_translator, translate_automatically, translation_running,
)
from ui.dialogs import confirm_clear_work_record, confirm_with_unsaved_changes, inform_dataset_not_loaded
from ui.restore_controller import RestoreController
from ui.save_controller import SaveController
from ui.update_controller import UpdateController
from ui.widgets.about_dialog import AboutDialog, APP_NAME
from core.i18n import tr
from core.version import IS_DEV_BUILD, __version__
from core.ai_assist import AIAssistService, migrate_legacy_settings

from ui.views import (
    DatasetView,
    TagCheckView,
    PreviewView,
    HistoryView,
    SettingsView
)

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    def __init__(self, config_mgr: ConfigManager = None, freeze_heap_after_load: bool = False):
        """freeze_heap_after_load: データセットを読み込んだあと、長く残るオブジェクトを GC の対象から外す
        （ui/gc_tuning.py。アプリの起動だけが True にする。テストでは回収のしかたを変えない）。"""
        super().__init__()
        self._freeze_heap_after_load = freeze_heap_after_load
        self._auto_translate_pending = False    # 読み込んだあと、タブ2をまだ開いていない（開いたときに自動翻訳する。#7）
        title = tr("LoRA-TagHelper - LoRAタグ整理・削除支援ツール")
        if IS_DEV_BUILD:
            title += tr(" [開発版 v{version}]", version=__version__)
        self.setWindowTitle(title)
        self.resize(1325, 850)
        self.setMinimumSize(950, 650)

        # コアマネージャーの初期化（起動処理は、表示言語を読むために先に作って渡す）
        self.config_mgr = config_mgr or ConfigManager()
        # 廃止した「AIチェック」の設定（平文のAPIキーなど）を AIタグ補完へ移す
        self._ai_migration_messages = migrate_legacy_settings(self.config_mgr.config)
        if self._ai_migration_messages:
            self.config_mgr.save()
        self.ai_service = AIAssistService(self.config_mgr)
        self.tag_suggester = TagSuggester(
            csv_path=self.config_mgr.autocomplete_csv_path or None,
            dictionary_path=self.config_mgr.tag_dictionary_path or None,
        )
        # タグの訳（JSON辞書 → Danbooru タグ CSV → 自動翻訳の結果）。表や辞書エディタが共有する。
        # 自動翻訳の AI は AIタグ補完と同じ設定・APIキー・使用回数の記録を使う
        self.tag_translator = TagTranslator(
            self.config_mgr, TranslationStore(Path(self.config_mgr.config_path).parent / STORE_FILE_NAME))
        self.tag_translator.set_csv_entries(self.tag_suggester.entries)
        # キャッシュにだけある自動翻訳の訳（辞書を設定する前に訳した分など）を JSON辞書に写して残す
        self.tag_translator.save_machine_translations()
        set_translator(self.tag_translator)
        set_ai_service(self.ai_service)
        self.dataset = DatasetModel()
        self.cleaner = TagCleaner(self.dataset)
        self.history_mgr = HistoryManager()
        self.backup_mgr = BackupManager()
        self.undo_stack = UndoStack()

        self._init_ui()
        self._init_menubar()
        self._update_status_bar()
        if self._ai_migration_messages:
            self.status_bar.showMessage(" ".join(self._ai_migration_messages), 10000)

    def _init_ui(self):
        central_widget = QWidget()
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(4, 4, 4, 4)

        self.tabs = QTabWidget()

        # 各画面ビューの作成
        self.dataset_view = DatasetView(
            self.dataset, self.config_mgr, parent=self, backup_mgr=self.backup_mgr
        )
        self.dataset_view.folder_loaded.connect(self._on_folder_loaded)
        self.dataset_view.loading_changed.connect(self._on_dataset_loading_changed)
        self.dataset_view.start_cleaning_requested.connect(self.run_auto_clean)

        self.tag_check_view = TagCheckView(
            self.dataset, self.cleaner, self.undo_stack, self.history_mgr, parent=self,
            config_mgr=self.config_mgr,
        )
        self.tag_check_view.set_suggester(self.tag_suggester)
        self.tag_check_view.data_changed.connect(self._on_tag_check_data_changed)
        self.tag_check_view.tags_removed.connect(self._on_tag_check_tags_removed)
        self.tag_check_view.always_delete_requested.connect(self._add_always_delete_tags)
        self.tag_check_view.dictionary_saved.connect(self._on_tag_check_dictionary_saved)

        self.preview_view = PreviewView(self.dataset, self.undo_stack, self.config_mgr, parent=self)
        self.preview_view.data_changed.connect(self._on_preview_data_changed)
        self.preview_view.dictionary_saved.connect(self._on_preview_dictionary_saved)
        self.preview_view.save_requested.connect(self._request_save)

        # タブ4「タグマネージャー」: タグコピペ（今までのタブ4）とタグ編集（v0.15）を切り替える入れ物
        self.tag_manager_view = TagManagerView(self.dataset, self.undo_stack, self.config_mgr, parent=self)
        self.tag_set_equalizer_view = self.tag_manager_view.copy_view
        self.tag_editor_view = self.tag_manager_view.editor_view
        self.tag_editor_view.set_suggester(self.tag_suggester)
        self.tag_editor_view.data_changed.connect(self._on_tag_editor_data_changed)
        self.tag_editor_view.work_marks_changed.connect(self._save_work_record)
        self.tag_editor_view.save_requested.connect(self._request_save)
        self.tag_editor_view.undo_requested.connect(self._undo)
        self.tag_editor_view.redo_requested.connect(self._redo)
        self.tag_set_equalizer_view.set_suggester(self.tag_suggester)
        self.tag_set_equalizer_view.data_changed.connect(self._on_equalizer_data_changed)
        self.tag_set_equalizer_view.save_requested.connect(self._request_save)
        self.tag_set_equalizer_view.external_editor_requested.connect(self._launch_external_editor)
        self.tag_set_equalizer_view.reload_requested.connect(self._reload_dataset_from_disk)
        self.tag_set_equalizer_view.btn_open_external_editor.setEnabled(
            bool(self.config_mgr.external_editor_path)
        )

        self.history_view = HistoryView(
            self.history_mgr,
            self.dataset,
            self.backup_mgr,
            parent=self,
        )
        self.history_view.restore_requested.connect(self._on_history_restore_requested)

        self.tag_cleansing_view = TagCleansingView(
            self.dataset, self.undo_stack, self.config_mgr, self.tag_suggester, parent=self,
            ai_service=self.ai_service,
        )
        self.tag_cleansing_view.data_changed.connect(self._on_cleansing_data_changed)
        self.tag_cleansing_view.save_requested.connect(self._request_save)
        self.tag_cleansing_view.dictionary_saved.connect(self._on_cleansing_dictionary_saved)

        self.settings_view = SettingsView(
            self.config_mgr, parent=self, ai_service=self.ai_service, dataset=self.dataset)
        self.settings_view.set_suggester(self.tag_suggester)
        self.settings_view.settings_saved.connect(self._on_settings_saved)
        self.settings_view.clear_work_record_requested.connect(self._clear_work_record)
        self.settings_view.dictionary_updated.connect(self._on_settings_dictionary_updated)
        self.settings_view.translation_settings_changed.connect(self.tag_check_view.update_translation_controls)
        self.settings_view.translation_settings_changed.connect(self.tag_manager_view.editor_view.update_translation_controls)

        # タブへの登録
        self.tabs.addTab(self.dataset_view, tr("📂 1. データセット選択"))
        self.tabs.addTab(self.tag_check_view, tr("🏷️ 2. タグ整理・削除前確認"))
        self.tabs.addTab(self.preview_view, tr("📋 3. タグソート・保存"))
        self.tabs.addTab(self.tag_manager_view, tr("🔁 4. タグマネージャー"))
        self.tabs.addTab(self.history_view, tr("📜 5. 削除履歴"))
        self.tabs.addTab(self.tag_cleansing_view, tr("🧹 6. タグクレンジング"))
        self.tabs.addTab(self.settings_view, tr("⚙️ 7. 設定"))

        # ステータスバー（RestoreController が使うので、コントローラーより先に作る）
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)

        # データセットの変更通知（Issue #3）。表示中のタブはすぐ、それ以外は表示されたときに更新する
        # lambda に self を持たせない（持たせると MainWindow が消えなくなる。#23）。持たせるのは tabs だけ
        tabs = self.tabs
        self.events = DatasetEvents(is_active=lambda view: tabs.currentWidget() is view, parent=self)
        for view in (self.tag_check_view, self.preview_view, self.tag_manager_view,
                     self.history_view, self.tag_cleansing_view):
            self.events.register(view)
        self.events.changed.connect(self._on_dataset_event)
        self.save_controller = SaveController(self, self.dataset, self.backup_mgr, self.events, self.tabs)
        self.restore_controller = RestoreController(
            self, self.dataset, self.cleaner, self.config_mgr, self.backup_mgr, self.undo_stack, self.events,
            show_status=self.status_bar.showMessage,
        )
        self.restore_controller.rebuild_requested.connect(self._rebuild_check_summaries)
        # アプリからの更新（v0.14.5）。起動時の確認は、起動ファイル（lora-taghelper.py）から呼ぶ
        self.update_controller = UpdateController(self, self.config_mgr, self.dataset)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        # 保存していないタグセットがあるときは、データセットの切り替え・更新の前に聞く
        confirm_tag_sets = self.tag_cleansing_view.builder_tab.confirm_leave
        self.dataset_view.confirm_leave = confirm_tag_sets
        self.update_controller.confirm_leave = confirm_tag_sets

        main_layout.addWidget(self.tabs)
        self.setCentralWidget(central_widget)

    def _init_menubar(self):
        menubar = self.menuBar()

        # ファイルメニュー
        file_menu = menubar.addMenu(tr("ファイル (&F)"))

        act_open = QAction(tr("📂 フォルダを開く..."), self)
        act_open.setShortcut(QKeySequence.Open)
        act_open.triggered.connect(self._open_folder_dialog)
        file_menu.addAction(act_open)

        act_save = QAction(tr("💾 タグソート・保存..."), self)
        act_save.setShortcut(QKeySequence.Save)
        act_save.triggered.connect(self._show_preview_tab)
        file_menu.addAction(act_save)

        file_menu.addSeparator()

        act_exit = QAction(tr("終了 (&X)"), self)
        act_exit.setShortcut(QKeySequence.Quit)
        act_exit.triggered.connect(self.close)
        file_menu.addAction(act_exit)

        # 編集メニュー (Undo, Redo, 重複排除)
        edit_menu = menubar.addMenu(tr("編集 (&E)"))

        self.act_undo = QAction(tr("↩️ 直前の変更を元に戻す (Undo)"), self)
        self.act_undo.setShortcut(QKeySequence.Undo)
        self.act_undo.triggered.connect(self._undo)
        edit_menu.addAction(self.act_undo)

        self.act_redo = QAction(tr("↪️ 元に戻した変更をやり直す (Redo)"), self)
        # Windows の標準の Ctrl+Y と、ほかのアプリでよく使う Ctrl+Shift+Z の両方（v0.15 段階 4 の S1）
        self.act_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.act_redo.triggered.connect(self._redo)
        edit_menu.addAction(self.act_redo)

        edit_menu.addSeparator()

        act_dedup_all = QAction(tr("🔄 全画像の重複タグを整理"), self)
        act_dedup_all.triggered.connect(self._deduplicate_all)
        edit_menu.addAction(act_dedup_all)

        # ツールメニュー (バックアップ復元)
        tools_menu = menubar.addMenu(tr("ツール (&T)"))

        act_restore = QAction(tr("⏪ バックアップから元の状態を復元..."), self)
        act_restore.triggered.connect(self._restore_backup_dialog)
        tools_menu.addAction(act_restore)

        # ヘルプメニュー（著作権表示・ライセンス）
        help_menu = menubar.addMenu(tr("ヘルプ (&H)"))

        self.act_about = QAction(tr("{app} について...", app=APP_NAME), self)
        self.act_about.triggered.connect(self._show_about)
        help_menu.addAction(self.act_about)

        # 新しい版の確認と更新（v0.14.5）
        self.act_check_update = QAction(tr("更新を確認..."), self)
        self.act_check_update.triggered.connect(self._check_for_update)
        help_menu.addAction(self.act_check_update)
        help_menu.addSeparator()

        # PySide6（Qt）は LGPL のため、Qt の情報とライセンスも見られるようにする
        self.act_about_qt = QAction(tr("Qt について..."), self)
        self.act_about_qt.triggered.connect(self._show_about_qt)
        help_menu.addAction(self.act_about_qt)

    def _check_for_update(self):
        self.update_controller.check_now()

    def _show_about(self):
        AboutDialog(self).exec()

    def _show_preview_tab(self):
        self.tabs.setCurrentWidget(self.preview_view)

    def _show_about_qt(self):
        QMessageBox.aboutQt(self, tr("Qt について"))

    def _open_folder_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, tr("LoRA学習用画像フォルダを選択"))
        if folder:
            self.dataset_view.load_folder(folder)

    def _on_dataset_loading_changed(self, loading: bool):
        for index in range(1, self.tabs.count()):
            self.tabs.setTabEnabled(index, not loading)
        self.menuBar().setEnabled(not loading)

    # ---------------- 画面更新の共通処理 ----------------

    def _rebuild_check_summaries(self, reset_removed_count: bool = False):
        """要チェックタグ集計を現在のタグ状態から作り直す（問答無用タグは除外）。"""
        if reset_removed_count:
            self.cleaner.always_removed_count = 0
        self.cleaner.update_summaries(self.config_mgr.effective_check_tags())

    def _on_dataset_event(self, change):
        """どの変更のあとも、ステータスバー（未保存の件数・Undo の有無）を更新し、作業記録を保存する。"""
        self._update_status_bar()
        self._save_work_record()     # 確認済の切り替え・Undo などで印が変わっていれば書く

    # ---------------- 作業記録（作業完了の印・確認済） ----------------
    def _save_work_record(self):
        try:
            self.dataset.save_work_record()
        except OSError as error:
            # 作業は続けられるので、ダイアログで止めずに知らせる（次の変更で、もう一度書く）
            logger.warning("作業記録を保存できませんでした: %s", error)
            self.status_bar.showMessage(tr("作業記録を保存できませんでした: {error}", error=error), 10000)

    def _clear_work_record(self):
        if not self.dataset.folder_path or self.dataset.total_images == 0:
            inform_dataset_not_loaded(self)
            return
        if not confirm_clear_work_record(self, self.dataset.folder_path.name):
            return
        try:
            self.dataset.clear_work_record()
        except OSError as error:
            QMessageBox.critical(self, tr("作業記録"), tr("作業記録を消せませんでした:\n{error}", error=error))
            return
        self.events.notify(Change.TAGS)
        self.status_bar.showMessage(tr("作業記録を消しました。"), 4000)

    def _on_folder_loaded(self, folder_path: str):
        self._auto_translate_pending = True      # 読み込みにつき 1 回、タブ2を最初に開いたときに訳す
        self.undo_stack.clear()
        self.cleaner.tag_summaries.clear()
        self.cleaner.always_removed_count = 0
        if self.config_mgr.strip_weights_on_load:  # 設定の「重み記号の除去」。オフなら、重み記号付きのタグはそのまま残す
            self.cleaner.strip_weighted_tags(self.config_mgr.protected_tags)
        self.history_mgr.register_project(folder_path)
        self.events.notify(Change.LOADED, clear_copy=True)
        if self._freeze_heap_after_load:
            freeze_long_lived_objects()
        if self.dataset_view.last_empty_txt_backup_path:
            self.status_bar.showMessage(
                tr("空txt作成前のバックアップを作成しました: {path}",
                   path=self.dataset_view.last_empty_txt_backup_path),
                8000,
            )
        if self.config_mgr.ui_settings.get("auto_clean_on_load", True):
            self.run_auto_clean()
        self._schedule_auto_translation()        # すでにタブ2を開いているときのため（切り替えが起きないので）

    def _schedule_auto_translation(self):
        """読み込んだあとの最初のタブ2の表示で、自動翻訳を 1 回だけ頼む。設定がオフでも、この 1 回は使い切る。"""
        if not self._auto_translate_pending or self.tabs.currentWidget() is not self.tag_check_view:
            return
        self._auto_translate_pending = False
        # 表示と、自動整理の結果の反映が終わってから動かす（進み具合の画面が、タブの切り替えの途中で出ないように）
        QTimer.singleShot(0, self._run_auto_translation)

    def _run_auto_translation(self):
        """「自動で翻訳する」: データセット全体のタグのうち訳のないものを訳す（確認の出し方は translate_automatically）。"""
        if self.dataset.total_images == 0 or translation_running():
            return
        tags = list(dict.fromkeys(tag for item in self.dataset.items for tag in item.current_tags))
        if translate_automatically(self, tags):
            self.events.notify(Change.DICTIONARY)       # 訳が増えた: 表示中の画面は描き直し、隠れた画面は表示のときに

    def run_auto_clean(self):
        """要件6: 自動整理処理の実行"""
        if not self.dataset.folder_path or self.dataset.total_images == 0:
            QMessageBox.information(self, tr("情報"), tr("画像フォルダを読み込んでください。"))
            return

        # 自動整理実行（問答無用タグ削除 & 要チェックタグ集計）。タグが変わったときだけ Undo に積む
        with self.undo_stack.record(self.dataset):
            self.cleaner.auto_clean(
                self.config_mgr.effective_always_delete_tags(),
                self.config_mgr.check_before_delete_tags
            )

        # 変更を通知してから確認画面へ移る（タグ整理タブは表示されたときに更新される）
        self.events.notify(Change.TAGS)
        self.tabs.setCurrentWidget(self.tag_check_view)

        msg = tr(
            "自動整理が完了しました。 問答無用削除タグ: 計 {removed} 件削除 / 要チェックタグ: {found} 種類を検出",
            removed=self.cleaner.always_removed_count, found=len(self.cleaner.tag_summaries),
        )
        self.status_bar.showMessage(msg, 6000)

    def _on_tag_check_data_changed(self):
        self.events.notify(Change.TAGS, source=self.tag_check_view)

    def _on_tag_check_tags_removed(self):
        """タブ2「不要タグ削除」でタグを消した: 要チェックタグの集計を作り直し、タブ2も含めて表示を更新する。"""
        self._rebuild_check_summaries()
        self.events.notify(Change.TAGS)

    def _on_preview_data_changed(self):
        self.events.notify(Change.TAGS, source=self.preview_view)

    def _on_preview_dictionary_saved(self):
        self.events.notify(Change.DICTIONARY, source=self.preview_view)

    # ---------------- 保存・復元（ui/save_controller.py・ui/restore_controller.py） ----------------

    def _request_save(self):
        self.save_controller.request_save()

    def _reload_dataset_from_disk(self):
        self.restore_controller.reload_dataset_from_disk()

    def _on_history_restore_requested(self, folder_path: str, backup_path: str):
        self.restore_controller.restore_from_history(folder_path, backup_path)

    def _restore_backup_dialog(self):
        self.restore_controller.restore_backup_dialog()

    def _on_equalizer_data_changed(self, changed_count: int, skipped_count: int):
        # skipped_count は使わないが、シグナル data_changed(int, int) の形に合わせて受け取る
        if changed_count:
            # 発信元のタグコピペタブは自身で表示を更新済み（貼り付け印などを保つ）
            self.events.notify(Change.TAGS, source=self.tag_set_equalizer_view)
        else:
            self._update_status_bar()

    def _on_tag_editor_data_changed(self):
        self.events.notify(Change.TAGS, source=self.tag_editor_view)

    def _on_cleansing_data_changed(self):
        self._rebuild_check_summaries()
        self.events.notify(Change.TAGS, source=self.tag_cleansing_view)

    def _add_always_delete_tags(self, tags):
        """タブ2「不要タグ削除」から、問答無用の削除タグにタグを登録する（設定ファイルにすぐ保存する）。

        設定画面（タブ7）は表示中のリストを保存するので、そちらの編集中のリストにも足しておく
        （足さないと、あとで設定を保存したときに登録が消える）。
        """
        def merged(current):
            return list(current) + [tag for tag in tags if tag not in current]
        self.config_mgr.always_delete_tags = merged(self.config_mgr.always_delete_tags)
        self.config_mgr.save()
        self.settings_view.editor_always.set_tags(merged(self.settings_view.editor_always.get_tags()))
        self.settings_view._check_duplicates()
        # AIタグ補完は問答無用の削除タグを候補から外すので、カテゴリを作り直す
        self.ai_service.refresh_categories()

    def _launch_external_editor(self):
        if not self.dataset.folder_path or not self.dataset.folder_path.is_dir():
            inform_dataset_not_loaded(self)
            return
        editor_path = Path(self.config_mgr.external_editor_path)
        if not editor_path.is_file():
            QMessageBox.warning(
                self, tr("エディタが見つかりません"),
                tr("設定画面で外部編集エディタの実行ファイルを指定してください。"),
            )
            return

        dirty_count = self.dataset.total_modified
        if dirty_count and not confirm_with_unsaved_changes(
            self, tr("未保存の変更があります"), dirty_count,
            tr("外部エディタにはディスク上のファイルが読み込まれます。起動しますか？"),
        ):
            return

        started, _process_id = QProcess.startDetached(
            str(editor_path),
            [str(self.dataset.folder_path)],
            str(self.dataset.folder_path),
        )
        if not started:
            QMessageBox.critical(
                self, tr("起動エラー"),
                tr("外部エディタを起動できませんでした。\n{path}", path=editor_path),
            )

    def _on_settings_saved(self):
        self.tag_suggester = TagSuggester(
            csv_path=self.config_mgr.autocomplete_csv_path or None,
            dictionary_path=self.config_mgr.tag_dictionary_path or None,
        )
        self.tag_translator.set_csv_entries(self.tag_suggester.entries)
        self.tag_translator.save_machine_translations()  # JSON辞書を選び直したときも写す
        self.tag_check_view.set_suggester(self.tag_suggester)
        self.tag_set_equalizer_view.set_suggester(self.tag_suggester)
        self.tag_editor_view.set_suggester(self.tag_suggester)
        self.tag_cleansing_view.set_suggester(self.tag_suggester)
        self.settings_view.set_suggester(self.tag_suggester)
        self.tag_set_equalizer_view.btn_open_external_editor.setEnabled(
            bool(self.config_mgr.external_editor_path)
        )
        # AIタグ補完の接続設定・タグ辞書CSVを読み直す。カテゴリ（辞書・カテゴリ順・問答無用タグ）は
        # 辞書変更の通知で、各タブ（AIタグ補完を含む）が作り直す
        self.ai_service.reload_settings()
        self.events.notify(Change.DICTIONARY, source=self.settings_view)
        self.status_bar.showMessage(tr("設定を保存しました。"), 3000)

    def _on_settings_dictionary_updated(self, dictionary_path: str):
        configured_path = self.config_mgr.tag_dictionary_path
        if not configured_path:
            return
        try:
            if Path(configured_path).resolve() != Path(dictionary_path).resolve():
                return
        except OSError:
            return
        self.events.notify(Change.DICTIONARY, source=self.settings_view)
        self.status_bar.showMessage(tr("タグ辞書を更新しました。"), 4000)

    def _on_tag_check_dictionary_saved(self):
        self.events.notify(Change.DICTIONARY, source=self.tag_check_view)
        self.status_bar.showMessage(tr("タグ辞書を更新しました。"), 4000)

    def _on_cleansing_dictionary_saved(self):
        self.events.notify(Change.DICTIONARY, source=self.tag_cleansing_view)
        self.status_bar.showMessage(tr("タグ辞書を更新しました。"), 4000)

    def _on_tab_changed(self, index: int):
        # 表示されたタブに、表示していない間の変更をまとめて反映する
        self.events.activate(self.tabs.widget(index))
        self._update_status_bar()
        self._schedule_auto_translation()

    def _undo(self):
        """直前の一括変更を元に戻す (要件17)"""
        if not self.undo_stack.can_undo:
            QMessageBox.information(self, tr("Undo"), tr("元に戻せる変更履歴がありません。"))
            return

        if self.undo_stack.undo(self.dataset):
            self._after_undo_or_redo(tr("直前の変更を元に戻しました (Undo)。"))

    def _redo(self):
        """Undo で戻した変更をやり直す（v0.15 段階 4）。"""
        if not self.undo_stack.can_redo:
            QMessageBox.information(self, tr("Redo"), tr("やり直せる変更履歴がありません。"))
            return

        if self.undo_stack.redo(self.dataset):
            self._after_undo_or_redo(tr("元に戻した変更をやり直しました (Redo)。"))

    def _after_undo_or_redo(self, message: str):
        """Undo・Redo で状態が変わったあと: 要チェックタグの集計を作り直し、全タブに通知する。"""
        self._rebuild_check_summaries()
        self.events.notify(Change.TAGS, clear_copy=True)
        self.status_bar.showMessage(message, 4000)

    def _deduplicate_all(self):
        """全画像の重複タグを整理"""
        if not self.dataset.folder_path or self.dataset.total_images == 0:
            return

        with self.undo_stack.record(self.dataset):
            count = self.cleaner.deduplicate_dataset_tags()
        # タグコピペタブはタグ数表示を更新する（コピー中のタグセットは保持）
        self.events.notify(Change.TAGS)
        QMessageBox.information(
            self, tr("重複タグ整理"), tr("全画像から合計 {count} 個の重複タグを整理しました。", count=count)
        )

    def _update_status_bar(self):
        total = self.dataset.total_images
        with_txt = self.dataset.total_with_txt
        modified = self.dataset.total_modified
        undo_available = tr("可") if self.undo_stack.can_undo else tr("なし")
        redo_available = tr("可") if self.undo_stack.can_redo else tr("なし")

        status = tr(
            "画像数: {total} | txtあり: {with_txt} | 未保存変更: {modified} 件 | Undo: {undo} / Redo: {redo}",
            total=total, with_txt=with_txt, modified=modified, undo=undo_available, redo=redo_available,
        )
        if self.dataset.folder_path:
            status = f"[{self.dataset.folder_path.name}] " + status
        self.status_bar.showMessage(status)

    def _background_work_running(self) -> bool:
        ai_view = self.tag_cleansing_view.ai_view
        return (
            self.save_controller.running
            or self.dataset_view._load_thread is not None
            or (ai_view is not None and ai_view.has_running_work())
            or translation_running()
            or self.update_controller.running
        )

    def closeEvent(self, event):
        # 実行中のスレッドを残したまま終了すると異常終了し、txt の保存が途中で止まる恐れもある。
        # スレッドの終了通知は GUI スレッドで処理されるため、イベントを処理しながら待つ。
        if self._background_work_running():
            request_cancel()  # 自動翻訳は、次のリクエストの前で止める（訳せた分は保存される）
            self.status_bar.showMessage(tr("実行中の処理（保存・読み込み・AIの応答・自動翻訳）の完了を待っています…"))
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                while self._background_work_running():
                    QApplication.processEvents(QEventLoop.AllEvents, 50)
                    time.sleep(0.01)
            finally:
                QApplication.restoreOverrideCursor()
        if not self.tag_cleansing_view.builder_tab.confirm_leave():
            event.ignore()
            return
        if self.tag_cleansing_view.ai_view is not None:
            self.tag_cleansing_view.ai_view.shutdown()
        self._save_work_record()
        super().closeEvent(event)
