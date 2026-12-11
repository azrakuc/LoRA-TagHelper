from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QFileDialog,
    QMessageBox, QGroupBox, QSplitter, QFrame, QTabWidget, QScrollArea, QComboBox, QCheckBox,
    QSpinBox,
)

from core.config_manager import (
    TAG_LIST_FONT_SIZE_DEFAULT, TAG_LIST_FONT_SIZE_MAX, TAG_LIST_FONT_SIZE_MIN, ConfigManager,
)
from core.i18n import AUTO, available_languages, language_name, tr
from core.tag_dictionary import normalize_tag
from ui.style import apply_tag_list_font_size, tag_list_font_size
from ui.views.ai_assist_settings import AIAssistSettingsWidget
from ui.views.dictionary_settings_view import DictionarySettingsWidget
from ui.views.sort_settings_view import TagSortSettingsWidget
from ui.views.translation_settings import TranslationSettingsWidget
from ui.thumbnails import get_disk_cache
from ui.widgets.tag_list_editor import TagListEditor


class SettingsView(QWidget):
    settings_saved = Signal()
    dictionary_updated = Signal(str)
    clear_work_record_requested = Signal()   # 開いているデータセットの作業記録を消す
    translation_settings_changed = Signal()  # 「🌐 タグの訳」の自動翻訳の設定をすぐ保存した

    def __init__(self, config_mgr: ConfigManager, parent=None, ai_service=None, dataset=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self.dataset = dataset
        self.ai_service = ai_service
        self._init_ui()
        self.dictionary_settings_tab.dictionary_updated.connect(self.dictionary_updated.emit)
        self.sort_settings_tab.protected_tag_editor.tags_changed.connect(self._on_tags_changed)
        self.load_from_config()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 14, 14, 14)
        main_layout.setSpacing(12)

        # 重複警告バー（要件5: 重複登録を警告する）
        self.warning_frame = QFrame()
        self.warning_frame.setStyleSheet("""
            QFrame {
                background-color: #451a03;
                border: 1px solid #f59e0b;
                border-radius: 6px;
                padding: 8px;
            }
        """)
        warning_layout = QHBoxLayout(self.warning_frame)
        self.lbl_warning = QLabel()
        self.lbl_warning.setStyleSheet("QLabel { color: #fef3c7; font-weight: bold; }")
        self.lbl_warning.setWordWrap(True)
        warning_layout.addWidget(self.lbl_warning)
        self.warning_frame.hide()
        main_layout.addWidget(self.warning_frame)

        # タブウィジェット
        tabs = QTabWidget()

        # ---- 最初のタブ: 全般（外部エディタ・表示言語・アプリの更新・サムネイルのキャッシュ） ----
        # タブの外に固定すると、ほかのタブの設定画面が狭くなるので、1 つのタブにまとめる
        tabs.addTab(self._build_general_tab(), tr("🛠️ 全般"))

        # ---- タブ: 自動削除 & 要チェックタグ設定 ----
        tab_cleaner = QWidget()
        cleaner_layout = QVBoxLayout(tab_cleaner)
        cleaner_layout.setContentsMargins(8, 8, 8, 8)

        splitter = QSplitter(Qt.Horizontal)

        # 1. 問答無用の削除タグエディタ (要件3)
        self.editor_always = TagListEditor(
            tr("1. 問答無用の削除タグ (確認なしで自動削除)"),
            tr("ここに登録されたタグはフォルダ読込時に確認なしで自動的に削除されます（完全一致判定）。")
        )
        self.editor_always.tags_changed.connect(self._on_tags_changed)
        splitter.addWidget(self.editor_always)

        # 2. 削除前要チェックタグエディタ (要件4)
        self.editor_check = TagListEditor(
            tr("2. 削除前要チェックタグ (確認後に処理)"),
            tr("ここに登録されたタグはすぐには削除されず、該当画像を一覧化して確認画面に表示されます。")
        )
        self.editor_check.tags_changed.connect(self._on_tags_changed)
        splitter.addWidget(self.editor_check)

        cleaner_layout.addWidget(splitter)
        tabs.addTab(tab_cleaner, tr("🗑️ 自動削除・要チェックタグ"))

        # ---- タブ2: タグ自動整列・自動削除設定 ----
        self.sort_settings_tab = TagSortSettingsWidget(self.config_mgr)
        self.sort_settings_scroll = QScrollArea()
        self.sort_settings_scroll.setWidgetResizable(True)
        self.sort_settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sort_settings_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.sort_settings_tab.setMinimumWidth(0)
        self.sort_settings_tab.setMinimumHeight(560)
        self.sort_settings_scroll.setWidget(self.sort_settings_tab)
        tabs.addTab(self.sort_settings_scroll, tr("🏷️ タグ自動整列・自動削除設定"))

        # ---- タブ3: 辞書設定（オートコンプリート辞書・JSON辞書・厳密モード・カテゴリ順・ユーザーカスタム辞書） ----
        self.dictionary_settings_tab = DictionarySettingsWidget(self.config_mgr, dataset=self.dataset)
        self.dictionary_settings_scroll = QScrollArea()
        self.dictionary_settings_scroll.setWidgetResizable(True)
        self.dictionary_settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.dictionary_settings_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.dictionary_settings_tab.setMinimumWidth(0)
        self.dictionary_settings_tab.setMinimumHeight(900)
        self.dictionary_settings_scroll.setWidget(self.dictionary_settings_tab)
        tabs.addTab(self.dictionary_settings_scroll, tr("📚 辞書設定"))

        self.ai_settings_tab = AIAssistSettingsWidget() if self.ai_service else None
        if self.ai_settings_tab:
            tabs.addTab(self.ai_settings_tab, tr("🤖 AIタグ補完"))

        # 画面が低いときに入力欄や注意書きが潰れないよう、スクロールできるようにする
        self.translation_settings_tab = TranslationSettingsWidget()
        self.translation_settings_tab.settings_changed.connect(self._save_translation_settings)
        self.translation_settings_tab.setMinimumHeight(520)
        translation_scroll = QScrollArea()
        translation_scroll.setWidgetResizable(True)
        translation_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        translation_scroll.setWidget(self.translation_settings_tab)
        tabs.addTab(translation_scroll, tr("🌐 タグの訳"))

        main_layout.addWidget(tabs)

        # 下部ボタングループ
        bottom_layout = QHBoxLayout()
        bottom_layout.addStretch()

        self.btn_save_config = QPushButton(tr("💾 設定を保存"))
        self.btn_save_config.setObjectName("successBtn")
        self.btn_save_config.clicked.connect(self.save_to_config)
        bottom_layout.addWidget(self.btn_save_config)

        main_layout.addLayout(bottom_layout)

    def _build_general_tab(self) -> QWidget:
        """「全般」タブ。画面が低いときに項目が潰れないよう、スクロールできるようにする。"""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(12)

        editor_box = QGroupBox(tr("外部編集エディタ"))
        editor_layout = QHBoxLayout(editor_box)
        self.external_editor_path_edit = QLineEdit()
        self.external_editor_path_edit.setPlaceholderText(tr("エディタの実行ファイルを指定"))
        self.external_editor_path_edit.setToolTip(
            tr("4. タグマネージャーのタグコピペから、現在のデータセットフォルダを渡して起動します。")
        )
        editor_layout.addWidget(self.external_editor_path_edit, 1)
        self.btn_browse_external_editor = QPushButton(tr("参照..."))
        self.btn_browse_external_editor.clicked.connect(self._browse_external_editor)
        editor_layout.addWidget(self.btn_browse_external_editor)
        layout.addWidget(editor_box)

        # 表示言語（Issue #15）。言語の名前は、その言語自身での呼び方で表示する（翻訳しない）
        language_box = QGroupBox(tr("表示言語"))
        language_layout = QHBoxLayout(language_box)
        self.language_combo = QComboBox()
        self.language_combo.addItem(tr("自動（OS の言語に合わせる）"), AUTO)
        for language in available_languages():
            self.language_combo.addItem(language_name(language), language)
        language_layout.addWidget(self.language_combo)
        language_layout.addWidget(QLabel(tr("次回の起動から反映されます。")))
        language_layout.addStretch(1)
        layout.addWidget(language_box)

        # タグの一覧の文字の大きさ（#8）。タグを 1 行に 1 つずつ並べる一覧だけが変わる（ボタンや入力欄は変わらない）
        font_box = QGroupBox(tr("タグの一覧の文字の大きさ"))
        font_layout = QHBoxLayout(font_box)
        self.spin_tag_list_font_size = QSpinBox()
        self.spin_tag_list_font_size.setRange(TAG_LIST_FONT_SIZE_MIN, TAG_LIST_FONT_SIZE_MAX)
        self.spin_tag_list_font_size.setSuffix(" px")
        font_layout.addWidget(self.spin_tag_list_font_size)
        font_layout.addWidget(QLabel(tr(
            "タグを 1 行に 1 つずつ並べる一覧の文字の大きさです（標準は {default} px）。［💾 設定を保存］で、すぐ反映されます。",
            default=TAG_LIST_FONT_SIZE_DEFAULT)))
        font_layout.addStretch(1)
        layout.addWidget(font_box)

        # アプリの更新（v0.14.5）。確認では GitHub に問い合わせる（送るのはアプリの名前と版だけ）
        update_box = QGroupBox(tr("アプリの更新"))
        update_layout = QHBoxLayout(update_box)
        self.chk_check_updates = QCheckBox(tr("起動時に新しい版を確かめる"))
        self.chk_check_updates.setToolTip(tr(
            "起動時に GitHub に問い合わせ、新しい版があれば知らせます。送るのはアプリの名前と版だけです。\n"
            "オフにしても、［ヘルプ］→［更新を確認...］で確かめられます。"))
        update_layout.addWidget(self.chk_check_updates)
        update_layout.addStretch(1)
        layout.addWidget(update_box)

        # サムネイルのキャッシュ（v0.15）。縮小した画像をアプリの output フォルダに残し、次の起動から読み直す
        cache_box = QGroupBox(tr("サムネイルのキャッシュ"))
        cache_layout = QHBoxLayout(cache_box)
        cache_layout.addWidget(QLabel(tr("縮小した画像をアプリの output フォルダに残し、次の起動から読み直します（上限 1 GB）。")), 1)
        self.btn_clear_thumbnail_cache = QPushButton(tr("キャッシュを消す"))
        self.btn_clear_thumbnail_cache.setToolTip(tr("残したサムネイルをすべて消します。必要になれば、また作られます。"))
        self.btn_clear_thumbnail_cache.setEnabled(get_disk_cache() is not None)
        self.btn_clear_thumbnail_cache.clicked.connect(self._clear_thumbnail_cache)
        cache_layout.addWidget(self.btn_clear_thumbnail_cache)
        layout.addWidget(cache_box)

        # 作業記録（v0.15）。作業完了の印と確認済は、データセットのフォルダに自動で保存する
        record_box = QGroupBox(tr("作業記録"))
        record_layout = QHBoxLayout(record_box)
        record_label = QLabel(tr("タグ編集の「作業完了」の印と、タブ2の「確認済」は、データセットのフォルダに自動で保存します。"))
        record_label.setWordWrap(True)
        record_layout.addWidget(record_label, 1)
        self.btn_clear_work_record = QPushButton(tr("今のデータセットの記録を消す"))
        self.btn_clear_work_record.clicked.connect(self.clear_work_record_requested.emit)
        record_layout.addWidget(self.btn_clear_work_record)
        layout.addWidget(record_box)

        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    def _clear_thumbnail_cache(self):
        cache = get_disk_cache()
        if cache is None:
            return
        count, size = cache.clear()
        QMessageBox.information(
            self, tr("サムネイルのキャッシュ"),
            tr("{count} 個のファイル（{megabytes:.1f} MB）を消しました。", count=count, megabytes=size / (1024 * 1024)))

    def load_from_config(self):
        self.editor_always.set_tags(self.config_mgr.always_delete_tags)
        self.editor_check.set_tags(self.config_mgr.check_before_delete_tags)
        self.external_editor_path_edit.setText(self.config_mgr.external_editor_path)
        index = self.language_combo.findData(self.config_mgr.language)
        self.language_combo.setCurrentIndex(index if index >= 0 else 0)
        self.spin_tag_list_font_size.setValue(self.config_mgr.tag_list_font_size)
        self.chk_check_updates.setChecked(self.config_mgr.check_updates_on_startup)
        if self.ai_settings_tab:
            self.ai_settings_tab.load(self.ai_service.settings)
        self.dictionary_settings_tab.load_data()
        self.sort_settings_tab.load_data()
        self.translation_settings_tab.load(self.config_mgr.config)
        self._check_duplicates()

    def _browse_external_editor(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("外部編集エディタを選択"),
            self.external_editor_path_edit.text().strip(),
            tr("実行ファイル (*.exe);;すべてのファイル (*.*)"),
        )
        if path:
            self.external_editor_path_edit.setText(path)

    def set_suggester(self, suggester):
        for editor in (self.editor_always, self.editor_check,
                       self.sort_settings_tab.protected_tag_editor,
                       self.dictionary_settings_tab.custom_tag_editor):
            editor.set_suggester(suggester)

    def _save_translation_settings(self):
        """自動翻訳のオン/オフなどは、変えたらすぐ保存する（接続テストだけして保存し忘れると、ボタンが押せないため）。"""
        self.translation_settings_tab.settings().to_config(self.config_mgr.config)
        self.config_mgr.save()
        self.translation_settings_changed.emit()

    def _on_tags_changed(self):
        self._check_duplicates()

    def _check_duplicates(self):
        """同じタグを複数のリストに登録したときに警告する（どちらが優先されるかも示す）。

        - 問答無用の削除タグと削除前要チェックタグ（要件5）: 問答無用の削除タグが優先され、自動削除される
        - 問答無用の削除タグと重み除去の誤削除から除外: 重み除去の誤削除から除外が優先され、削除されない（正規化して比べる）
        """
        always_tags = self.editor_always.get_tags()
        check_set = set(self.editor_check.get_tags())
        always_and_check = sorted(set(always_tags) & check_set)
        protected = {normalize_tag(tag) for tag in self.sort_settings_tab.get_protected_tags()}
        always_and_protected = sorted({tag for tag in always_tags if normalize_tag(tag) in protected})

        messages = []
        if always_and_check:
            messages.append(
                tr("⚠️ 【警告】以下のタグが両方のリストに重複登録されています:\n「{duplicates}」\n※ 実行時は『問答無用の削除タグ』が最優先され、自動削除されます。", duplicates=', '.join(always_and_check))
            )
        if always_and_protected:
            messages.append(
                tr("⚠️ 【警告】以下のタグが『問答無用の削除タグ』と『重み除去の誤削除から除外』の両方に登録されています:\n「{duplicates}」\n※ 『重み除去の誤削除から除外』が優先され、削除されません。", duplicates=', '.join(always_and_protected))
            )
        if messages:
            self.lbl_warning.setText("\n\n".join(messages))
            self.warning_frame.show()
        else:
            self.warning_frame.hide()

    def save_to_config(self):
        if not self.sort_settings_tab.validate_fixed_positions():
            QMessageBox.critical(
                self,
                tr("位置指定エラー"),
                tr("タグ位置の書式または重複を確認してください。設定は保存されませんでした。"),
            )
            return
        if not self.dictionary_settings_tab.validate_dictionary_selection():
            QMessageBox.critical(
                self,
                tr("辞書設定エラー"),
                tr("選択したJSON辞書を読み込めません。ファイルを確認するか、辞書選択を解除してください。"),
            )
            return

        selected_dictionary_path = self.dictionary_settings_tab.dictionary_path()
        autocomplete_csv_path = self.dictionary_settings_tab.autocomplete_csv_path()
        if autocomplete_csv_path:
            csv_path = Path(autocomplete_csv_path)
            if not csv_path.is_file() or csv_path.suffix.lower() != ".csv":
                QMessageBox.critical(
                    self,
                    tr("CSV辞書設定エラー"),
                    tr("選択したオートコンプリート辞書CSVが見つかりません。ファイルを選び直すか、標準設定に戻してください。"),
                )
                return
        self.config_mgr.always_delete_tags = self.editor_always.get_tags()
        self.config_mgr.check_before_delete_tags = self.editor_check.get_tags()
        self.config_mgr.protected_tags = self.sort_settings_tab.get_protected_tags()
        self.config_mgr.strip_weights_on_load = self.sort_settings_tab.strip_weights_enabled()
        self.config_mgr.fixed_tag_count = self.sort_settings_tab.spin_default_fixed.value()
        self.config_mgr.fixed_tag_positions = self.sort_settings_tab.get_fixed_tag_positions()
        self.config_mgr.tag_dictionary_path = selected_dictionary_path
        self.config_mgr.autocomplete_csv_path = autocomplete_csv_path
        dictionary_available = bool(
            selected_dictionary_path and Path(selected_dictionary_path).is_file()
        )
        self.config_mgr.tag_dictionary_mode = "json" if dictionary_available else "legacy"
        if dictionary_available:
            self.config_mgr.tag_dictionary_group_order = self.dictionary_settings_tab.get_group_order()
        else:
            self.config_mgr.tag_group_order = self.dictionary_settings_tab.get_group_order()
            self.config_mgr.custom_tag_groups = self.dictionary_settings_tab.custom_groups_data
        self.config_mgr.sort_strict_mode = self.dictionary_settings_tab.chk_strict_mode.isChecked()
        self.config_mgr.external_editor_path = self.external_editor_path_edit.text()
        language_changed = self.language_combo.currentData() != self.config_mgr.language
        self.config_mgr.language = self.language_combo.currentData()
        tag_list_size = self.spin_tag_list_font_size.value()
        self.config_mgr.tag_list_font_size = tag_list_size
        self.config_mgr.check_updates_on_startup = self.chk_check_updates.isChecked()
        key_error = ""
        if self.ai_settings_tab:
            self.ai_settings_tab.settings().to_config(self.config_mgr.config)
            key_error = self.ai_settings_tab.save_api_keys()
        translation_key_error = self.translation_settings_tab.apply(self.config_mgr.config)
        key_error = "\n".join(error for error in (key_error, translation_key_error) if error)
        self.config_mgr.save()
        if tag_list_size != tag_list_font_size():
            apply_tag_list_font_size(tag_list_size)      # 起動し直さなくても、すぐ反映する（#8）
        self._check_duplicates()

        if key_error:
            QMessageBox.warning(self, tr("APIキー"), key_error)
        message = tr("設定とタグリストを保存しました。")
        if language_changed:
            message += "\n" + tr("表示言語は次回の起動から反映されます。")
        QMessageBox.information(self, tr("保存完了"), message)
        self.settings_saved.emit()
