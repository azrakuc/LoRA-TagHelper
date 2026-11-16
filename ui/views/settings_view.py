from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QFileDialog,
    QMessageBox, QGroupBox, QSplitter, QFrame, QTabWidget, QScrollArea, QComboBox,
)

from core.config_manager import ConfigManager
from core.i18n import AUTO, available_languages, language_name, tr
from ui.views.ai_assist_settings import AIAssistSettingsWidget
from ui.views.sort_settings_view import TagSortSettingsWidget
from ui.views.translation_settings import TranslationSettingsWidget
from ui.widgets.tag_list_editor import TagListEditor


class SettingsView(QWidget):
    settings_saved = Signal()
    dictionary_updated = Signal(str)
    translation_settings_changed = Signal()  # 「🌐 タグの訳」の自動翻訳の設定をすぐ保存した

    def __init__(self, config_mgr: ConfigManager, parent=None, ai_service=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self.ai_service = ai_service
        self._init_ui()
        self.sort_settings_tab.dictionary_updated.connect(self.dictionary_updated.emit)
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

        # ---- タブ1: 自動削除 & 要チェックタグ設定 ----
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

        # ---- タブ2: タグ自動整列・辞書設定 ----
        self.sort_settings_tab = TagSortSettingsWidget(self.config_mgr)
        self.sort_settings_scroll = QScrollArea()
        self.sort_settings_scroll.setWidgetResizable(True)
        self.sort_settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sort_settings_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.sort_settings_tab.setMinimumWidth(0)
        self.sort_settings_tab.setMinimumHeight(900)
        self.sort_settings_scroll.setWidget(self.sort_settings_tab)
        tabs.addTab(self.sort_settings_scroll, tr("🏷️ タグ自動整列・辞書設定"))

        autocomplete_tab = QWidget()
        autocomplete_layout = QVBoxLayout(autocomplete_tab)
        autocomplete_layout.addWidget(QLabel(
            tr("DanbooruタグのCSVを指定すると、タグ入力欄の候補に使用します。"
            "CSVの1列目をタグ名、2列目を翻訳として読み込みます。言語は問いません。")
        ))
        autocomplete_path_row = QHBoxLayout()
        self.autocomplete_csv_path_edit = QLineEdit()
        self.autocomplete_csv_path_edit.setReadOnly(True)
        self.autocomplete_csv_path_edit.setPlaceholderText(
            tr("未指定時は output/danbooru-machine-jp.csv を使用")
        )
        autocomplete_path_row.addWidget(self.autocomplete_csv_path_edit, 1)
        self.btn_browse_autocomplete_csv = QPushButton(tr("CSVを選択..."))
        self.btn_browse_autocomplete_csv.clicked.connect(self._browse_autocomplete_csv)
        autocomplete_path_row.addWidget(self.btn_browse_autocomplete_csv)
        self.btn_clear_autocomplete_csv = QPushButton(tr("標準に戻す"))
        self.btn_clear_autocomplete_csv.clicked.connect(self.autocomplete_csv_path_edit.clear)
        autocomplete_path_row.addWidget(self.btn_clear_autocomplete_csv)
        autocomplete_layout.addLayout(autocomplete_path_row)
        autocomplete_layout.addWidget(QLabel(
            tr("選択したCSVは初期導入に含まれません。配布元から入手してファイルを選択してください。")
        ))
        autocomplete_layout.addStretch(1)
        tabs.addTab(autocomplete_tab, tr("🔤 オートコンプリート辞書"))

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

        editor_box = QGroupBox(tr("外部編集エディタ"))
        editor_layout = QHBoxLayout(editor_box)
        self.external_editor_path_edit = QLineEdit()
        self.external_editor_path_edit.setPlaceholderText(tr("エディタの実行ファイルを指定"))
        self.external_editor_path_edit.setToolTip(
            tr("4. タグコピペ・保存から、現在のデータセットフォルダを渡して起動します。")
        )
        editor_layout.addWidget(self.external_editor_path_edit, 1)
        self.btn_browse_external_editor = QPushButton(tr("参照..."))
        self.btn_browse_external_editor.clicked.connect(self._browse_external_editor)
        editor_layout.addWidget(self.btn_browse_external_editor)
        main_layout.addWidget(editor_box)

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
        main_layout.addWidget(language_box)

        # 下部ボタングループ
        bottom_layout = QHBoxLayout()
        bottom_layout.addStretch()

        self.btn_save_config = QPushButton(tr("💾 設定を保存"))
        self.btn_save_config.setObjectName("successBtn")
        self.btn_save_config.clicked.connect(self.save_to_config)
        bottom_layout.addWidget(self.btn_save_config)

        main_layout.addLayout(bottom_layout)

    def load_from_config(self):
        self.editor_always.set_tags(self.config_mgr.always_delete_tags)
        self.editor_check.set_tags(self.config_mgr.check_before_delete_tags)
        self.autocomplete_csv_path_edit.setText(self.config_mgr.autocomplete_csv_path)
        self.external_editor_path_edit.setText(self.config_mgr.external_editor_path)
        index = self.language_combo.findData(self.config_mgr.language)
        self.language_combo.setCurrentIndex(index if index >= 0 else 0)
        if self.ai_settings_tab:
            self.ai_settings_tab.load(self.ai_service.settings)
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

    def _browse_autocomplete_csv(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("オートコンプリート用Danbooru CSVを選択"),
            self.autocomplete_csv_path_edit.text().strip(),
            tr("CSVファイル (*.csv);;すべてのファイル (*.*)"),
        )
        if path:
            self.autocomplete_csv_path_edit.setText(path)

    def set_suggester(self, suggester):
        for editor in (self.editor_always, self.editor_check,
                       self.sort_settings_tab.custom_tag_editor):
            editor.set_suggester(suggester)

    def _save_translation_settings(self):
        """自動翻訳のオン/オフなどは、変えたらすぐ保存する（接続テストだけして保存し忘れると、ボタンが押せないため）。"""
        self.translation_settings_tab.settings().to_config(self.config_mgr.config)
        self.config_mgr.save()
        self.translation_settings_changed.emit()

    def _on_tags_changed(self):
        self._check_duplicates()

    def _check_duplicates(self):
        """要件5: 同じタグが両方のリストにある場合、問答無用タグを優先＆警告表示"""
        always_set = set(self.editor_always.get_tags())
        check_set = set(self.editor_check.get_tags())
        duplicates = sorted(list(always_set & check_set))

        if duplicates:
            self.lbl_warning.setText(
                tr("⚠️ 【警告】以下のタグが両方のリストに重複登録されています:\n「{duplicates}」\n※ 実行時は『問答無用の削除タグ』が最優先され、自動削除されます。", duplicates=', '.join(duplicates))
            )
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
        if not self.sort_settings_tab.validate_dictionary_selection():
            QMessageBox.critical(
                self,
                tr("辞書設定エラー"),
                tr("選択したJSON辞書を読み込めません。ファイルを確認するか、辞書選択を解除してください。"),
            )
            return

        selected_dictionary_path = self.sort_settings_tab.dictionary_path_edit.text().strip()
        autocomplete_csv_path = self.autocomplete_csv_path_edit.text().strip()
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
        self.config_mgr.fixed_tag_count = self.sort_settings_tab.spin_default_fixed.value()
        self.config_mgr.fixed_tag_positions = self.sort_settings_tab.get_fixed_tag_positions()
        self.config_mgr.tag_dictionary_path = selected_dictionary_path
        self.config_mgr.autocomplete_csv_path = autocomplete_csv_path
        dictionary_available = bool(
            selected_dictionary_path and Path(selected_dictionary_path).is_file()
        )
        self.config_mgr.tag_dictionary_mode = "json" if dictionary_available else "legacy"
        if dictionary_available:
            self.config_mgr.tag_dictionary_group_order = self.sort_settings_tab.get_group_order()
        else:
            self.config_mgr.tag_group_order = self.sort_settings_tab.get_group_order()
            self.config_mgr.custom_tag_groups = self.sort_settings_tab.custom_groups_data
        self.config_mgr.sort_strict_mode = self.sort_settings_tab.chk_strict_mode.isChecked()
        self.config_mgr.external_editor_path = self.external_editor_path_edit.text()
        language_changed = self.language_combo.currentData() != self.config_mgr.language
        self.config_mgr.language = self.language_combo.currentData()
        key_error = ""
        if self.ai_settings_tab:
            self.ai_settings_tab.settings().to_config(self.config_mgr.config)
            key_error = self.ai_settings_tab.save_api_keys()
        translation_key_error = self.translation_settings_tab.apply(self.config_mgr.config)
        key_error = "\n".join(error for error in (key_error, translation_key_error) if error)
        self.config_mgr.save()
        self._check_duplicates()

        if key_error:
            QMessageBox.warning(self, tr("APIキー"), key_error)
        message = tr("設定とタグリストを保存しました。")
        if language_changed:
            message += "\n" + tr("表示言語は次回の起動から反映されます。")
        QMessageBox.information(self, tr("保存完了"), message)
        self.settings_saved.emit()
