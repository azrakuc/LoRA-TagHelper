"""Dataset-wide tag quality review and batch editing view."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal, QObject, QThread
from PySide6.QtGui import QPixmap, QIcon
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QTabWidget, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QListWidget, QListWidgetItem, QLineEdit,
    QComboBox, QSpinBox, QMessageBox, QHeaderView, QAbstractItemView, QFormLayout,
    QPlainTextEdit, QProgressBar,
)

from core.tag_quality_checker import TagQualityChecker, parse_dictionary_category_map
from core.tag_dictionary import normalize_tag
from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
from core.ai_tag_advisor import AITagAdvisor


class _AIWorker(QObject):
    finished = Signal(str, str)

    def __init__(self, advisor, tags):
        super().__init__(); self.advisor = advisor; self.tags = tags

    def run(self):
        try: self.finished.emit(self.advisor.check_tags_text(self.tags), "")
        except Exception as error: self.finished.emit("", str(error))


class TagCleansingView(QWidget):
    data_changed = Signal()

    def __init__(self, dataset, backup_mgr, config_mgr, suggester=None, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.backup_mgr = backup_mgr
        self.config_mgr = config_mgr
        self.suggester = suggester
        self.checker = TagQualityChecker()
        self.csv_tags = self._load_csv_tags()
        self._init_ui()

    def _load_csv_tags(self):
        path = getattr(self.suggester, "csv_path", None)
        if not path or not Path(path).is_file():
            return set()
        # TagSuggester already loaded the CSV at application startup.
        return {entry.tag for entry in getattr(self.suggester, "entries", [])}

    def _init_ui(self):
        layout = QVBoxLayout(self)
        self.subtabs = QTabWidget()
        self.stats_tab = QWidget(); self._build_stats_tab()
        self.issues_tab = QWidget(); self._build_issues_tab()
        self.bulk_tab = QWidget(); self._build_bulk_tab()
        self.unknown_tab = QWidget(); self._build_unknown_tab()
        self.ai_tab = QWidget(); self._build_ai_tab()
        self.subtabs.addTab(self.stats_tab, "📊 統計")
        self.subtabs.addTab(self.issues_tab, "🔎 タイポ・矛盾")
        self.subtabs.addTab(self.bulk_tab, "🧹 一括操作")
        self.subtabs.addTab(self.unknown_tab, "📖 辞書外タグ")
        self.subtabs.addTab(self.ai_tab, "🧪 AIチェック")
        layout.addWidget(self.subtabs)
        self.refresh()

    def _build_stats_tab(self):
        layout = QVBoxLayout(self.stats_tab)
        top = QHBoxLayout()
        self.stats_summary = QLabel("データセットを読み込んでください")
        top.addWidget(self.stats_summary, 1)
        refresh = QPushButton("更新"); refresh.clicked.connect(self.refresh); top.addWidget(refresh)
        layout.addLayout(top)
        split = QSplitter(Qt.Horizontal)
        left = QWidget(); left_layout = QVBoxLayout(left); left_layout.addWidget(QLabel("タグ出現頻度（共通タグは情報表示のみ）"))
        self.frequency_table = self._table(["タグ", "画像数", "出現率", "カテゴリ"])
        self.frequency_table.itemSelectionChanged.connect(self._show_frequency_images)
        left_layout.addWidget(self.frequency_table)
        right = QWidget(); right_layout = QVBoxLayout(right); right_layout.addWidget(QLabel("該当画像"))
        self.stats_images = QListWidget(); right_layout.addWidget(self.stats_images)
        split.addWidget(left); split.addWidget(right); split.setSizes([600, 400]); layout.addWidget(split)
        self.frequency_table.itemSelectionChanged.connect(self._show_frequency_images)

    def _build_issues_tab(self):
        layout = QVBoxLayout(self.issues_tab)
        row = QHBoxLayout(); row.addWidget(QLabel("表記ゆれ・矛盾タグ・Danbooru CSV未登録タグを検出します。"), 1)
        button = QPushButton("検出開始"); button.clicked.connect(self.refresh_issues); row.addWidget(button); layout.addLayout(row)
        split = QSplitter(Qt.Horizontal)
        left = QWidget(); ll = QVBoxLayout(left)
        self.issues_table = self._table(["タグ", "問題", "画像数", "修正候補"])
        self.issues_table.itemSelectionChanged.connect(self._show_issue_images)
        ll.addWidget(self.issues_table)
        actions = QHBoxLayout(); self.issue_replacement = QLineEdit(); self.issue_replacement.setPlaceholderText("置換先タグ（空欄で削除）")
        self.btn_replace_issue = QPushButton("選択タグを一括修正"); self.btn_replace_issue.clicked.connect(self._apply_issue)
        actions.addWidget(self.issue_replacement, 1); actions.addWidget(self.btn_replace_issue); ll.addLayout(actions)
        right = QWidget(); rl = QVBoxLayout(right); rl.addWidget(QLabel("該当画像")); self.issue_images = QListWidget(); rl.addWidget(self.issue_images)
        split.addWidget(left); split.addWidget(right); split.setSizes([700, 350]); layout.addWidget(split)

    def _build_bulk_tab(self):
        layout = QVBoxLayout(self.bulk_tab)
        form = QFormLayout()
        self.bulk_tag = QLineEdit(); self.bulk_tag.setPlaceholderText("操作するタグ")
        if self.suggester and hasattr(self.bulk_tag, "set_suggester"): self.bulk_tag.set_suggester(self.suggester)
        self.filter_mode = QComboBox(); self.filter_mode.addItems(["全画像", "指定タグを含む", "指定タグを含まない", "タグ数レンジ"])
        self.filter_tag = QLineEdit(); self.filter_tag.setPlaceholderText("絞り込みタグ")
        range_row = QWidget(); rh = QHBoxLayout(range_row); rh.setContentsMargins(0,0,0,0)
        self.min_tags = QSpinBox(); self.min_tags.setRange(0, 9999); self.min_tags.setPrefix("最小 ")
        self.max_tags = QSpinBox(); self.max_tags.setRange(0, 9999); self.max_tags.setValue(5); self.max_tags.setPrefix("最大 ")
        rh.addWidget(self.min_tags); rh.addWidget(self.max_tags)
        form.addRow("対象タグ", self.bulk_tag); form.addRow("対象画像条件", self.filter_mode); form.addRow("条件タグ", self.filter_tag); form.addRow("タグ数", range_row)
        layout.addLayout(form)
        actions = QHBoxLayout(); add = QPushButton("条件に一致する画像へ追加"); add.clicked.connect(lambda: self._run_bulk("add"))
        remove = QPushButton("条件に一致する画像から除去"); remove.clicked.connect(lambda: self._run_bulk("remove"))
        actions.addWidget(add); actions.addWidget(remove); layout.addLayout(actions)
        self.bulk_summary = QLabel("データセットを読み込んでください"); layout.addWidget(self.bulk_summary)
        self.bulk_images = QListWidget(); layout.addWidget(self.bulk_images, 1)
        self.filter_mode.currentIndexChanged.connect(self._update_filter_controls); self._update_filter_controls()

    def _build_unknown_tab(self):
        layout = QVBoxLayout(self.unknown_tab)
        row = QHBoxLayout(); self.unknown_hint = QLabel("現在のJSON辞書に登録されていないタグ"); row.addWidget(self.unknown_hint, 1)
        detect = QPushButton("再検出"); detect.clicked.connect(self.refresh_unknown); row.addWidget(detect); layout.addLayout(row)
        split = QSplitter(Qt.Horizontal)
        left = QWidget(); ll = QVBoxLayout(left)
        self.unknown_table = self._table(["タグ", "画像数", "Danbooru CSV"]); self.unknown_table.itemSelectionChanged.connect(self._show_unknown_images); ll.addWidget(self.unknown_table)
        actions = QHBoxLayout(); self.btn_dictionary_edit = QPushButton("辞書エディタで開く"); self.btn_dictionary_edit.clicked.connect(self._open_dictionary_editor)
        self.btn_unknown_remove = QPushButton("データセットから一括削除"); self.btn_unknown_remove.clicked.connect(self._remove_unknown)
        actions.addWidget(self.btn_dictionary_edit); actions.addWidget(self.btn_unknown_remove); ll.addLayout(actions)
        right = QWidget(); rl = QVBoxLayout(right); rl.addWidget(QLabel("該当画像")); self.unknown_images = QListWidget(); rl.addWidget(self.unknown_images)
        split.addWidget(left); split.addWidget(right); split.setSizes([700, 350]); layout.addWidget(split)

    def _build_ai_tab(self):
        layout = QVBoxLayout(self.ai_tab)
        self.ai_status = QLabel(); self.ai_status.setWordWrap(True); layout.addWidget(self.ai_status)
        self.ai_run = QPushButton("ユニークタグをAIチェック")
        self.ai_run.clicked.connect(self._run_ai_check); layout.addWidget(self.ai_run, 0, Qt.AlignLeft)
        self.ai_progress = QProgressBar(); self.ai_progress.setRange(0, 0); self.ai_progress.hide(); layout.addWidget(self.ai_progress)
        self.ai_result = QPlainTextEdit(); self.ai_result.setReadOnly(True); self.ai_result.setPlaceholderText("AIチェック結果がここに表示されます。画像は送信されず、タグ名のみを送信します。"); layout.addWidget(self.ai_result, 1)
        self._ai_thread = None; self._ai_worker = None
        self._refresh_ai_status()

    def _refresh_ai_status(self):
        base_url = self.config_mgr.ai_base_url if self.config_mgr else ""
        model = self.config_mgr.ai_model if self.config_mgr else ""
        is_local = base_url.lower().startswith(("http://localhost", "http://127.0.0.1", "http://[::1]"))
        has_credentials = bool(self.config_mgr and self.config_mgr.ai_api_key)
        enabled = bool(base_url and model and (has_credentials or is_local))
        self.ai_run.setEnabled(enabled and self._ai_thread is None)
        self.ai_status.setText(
            (f"接続先: {base_url}　モデル: {model}\nタグ名のテキストのみを送信します。画像データは送信しません。"
             if enabled else "AI機能は無効です。設定タブで接続先・モデルを指定してください。外部APIではAPIキーが必要です（ローカルLLMを除く）。")
        )

    def _run_ai_check(self):
        self._refresh_ai_status()
        if not self.ai_run.isEnabled(): return
        tags = sorted({tag for item in self.dataset.items for tag in item.current_tags}, key=str.casefold)
        if not tags:
            QMessageBox.information(self, "タグなし", "チェック対象のタグがありません。"); return
        if not self.config_mgr.ai_base_url.lower().startswith(("http://localhost", "http://127.0.0.1", "http://[::1]")):
            answer = QMessageBox.warning(
                self, "タグデータの送信確認",
                f"ユニークタグ {len(tags)} 件を次のサーバーへ送信します。画像は送信しません。\n\n"
                f"送信先: {self.config_mgr.ai_base_url}\nタグ名にも学習データの情報が含まれる場合があります。実行しますか？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes: return
        self.ai_run.setEnabled(False); self.ai_progress.show(); self.ai_result.setPlainText("AIチェック中…")
        thread = QThread(self); worker = _AIWorker(
            AITagAdvisor(self.config_mgr.ai_api_key, self.config_mgr.ai_model, self.config_mgr.ai_base_url), tags
        )
        worker.moveToThread(thread); thread.started.connect(worker.run); worker.finished.connect(self._finish_ai_check)
        worker.finished.connect(thread.quit); worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater); thread.finished.connect(self._clear_ai_thread)
        self._ai_thread = thread; self._ai_worker = worker; thread.start()

    def _finish_ai_check(self, result, error):
        self.ai_result.setPlainText("AIチェックに失敗しました:\n" + error if error else result)
        self.ai_progress.hide()

    def _clear_ai_thread(self):
        self._ai_thread = None; self._ai_worker = None; self._refresh_ai_status()

    @staticmethod
    def _table(headers):
        table = QTableWidget(0, len(headers)); table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows); table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers); table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        return table

    def _items_for(self, tag):
        return [item for item in self.dataset.items if tag in item.current_tags]

    @staticmethod
    def _fill_images(widget, items):
        widget.clear()
        for item in items:
            entry = QListWidgetItem(item.filename)
            pixmap = QPixmap(str(item.image_path))
            if not pixmap.isNull(): entry.setIcon(QIcon(pixmap.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
            widget.addItem(entry)

    def refresh(self):
        self._refresh_ai_status()
        dictionary = self.config_mgr.load_tag_dictionary_data() if self.config_mgr else {}
        stats = self.checker.get_statistics(self.dataset, parse_dictionary_category_map(dictionary))
        self.stats_summary.setText(
            f"画像 {stats.image_count} 枚　|　ユニークタグ {stats.unique_tag_count} 種　|　"
            f"孤立タグ（1〜2枚） {stats.isolated_tag_count} 種　|　タグ数5以下 {len(stats.sparse_images)} 枚　|　"
            f"タグなし画像 {len(stats.empty_images)} 枚"
        )
        self.frequency_table.setRowCount(len(stats.frequency))
        category_map = parse_dictionary_category_map(dictionary)
        for row, (tag, count) in enumerate(stats.frequency):
            values = [tag, str(count), f"{count / stats.image_count:.1%}" if stats.image_count else "0%",
                      category_map.get(normalize_tag(tag), "その他")]
            for col, value in enumerate(values): self.frequency_table.setItem(row, col, QTableWidgetItem(value))
        self._current_stats = stats
        self._fill_images(self.stats_images, stats.sparse_images and [item for item, _ in stats.sparse_images] or [])
        self.refresh_issues(); self.refresh_unknown()

    def _show_frequency_images(self):
        row = self.frequency_table.currentRow()
        self._fill_images(self.stats_images, self._items_for(self.frequency_table.item(row, 0).text()) if row >= 0 else [])

    def refresh_issues(self):
        issues = self.checker.find_issues(self.dataset, self.csv_tags if self.csv_tags else None)
        self.issues_table.setRowCount(len(issues)); self._issues = issues
        for row, issue in enumerate(issues):
            values = [issue.tag, issue.issue, str(issue.image_count), ", ".join(issue.candidates)]
            for col, value in enumerate(values): self.issues_table.setItem(row, col, QTableWidgetItem(value))

    def _selected_issue(self):
        row = self.issues_table.currentRow()
        return self._issues[row] if 0 <= row < len(getattr(self, "_issues", [])) else None

    def _show_issue_images(self):
        issue = self._selected_issue()
        self._fill_images(self.issue_images, self._items_for(issue.tag) if issue else [])
        if issue and issue.candidates: self.issue_replacement.setText(issue.candidates[0])

    def _apply_issue(self):
        issue = self._selected_issue(); replacement = self.issue_replacement.text().strip()
        if not issue: return
        if replacement == issue.tag: return
        targets = self._items_for(issue.tag)
        if not targets: return
        self.backup_mgr.push_undo_state(self.dataset)
        changed = self.checker.bulk_replace_tag(self.dataset, issue.tag, replacement, targets)
        self._after_mutation(changed, "タグを修正")

    def _update_filter_controls(self):
        mode = self.filter_mode.currentIndex()
        self.filter_tag.setEnabled(mode in (1, 2)); self.min_tags.setEnabled(mode == 3); self.max_tags.setEnabled(mode == 3)

    def _bulk_targets(self):
        mode = self.filter_mode.currentIndex(); condition = normalize_tag(self.filter_tag.text())
        if mode in (1, 2) and not condition: return []
        result = []
        for item in self.dataset.items:
            normalized = {normalize_tag(tag) for tag in item.current_tags}
            if mode == 1 and condition not in normalized: continue
            if mode == 2 and condition in normalized: continue
            if mode == 3 and not self.min_tags.value() <= len(item.current_tags) <= self.max_tags.value(): continue
            result.append(item)
        return result

    def _run_bulk(self, operation):
        tag = self.bulk_tag.text().strip()
        if not tag:
            QMessageBox.information(self, "タグ未入力", "対象タグを入力してください。"); return
        targets = self._bulk_targets()
        if self.filter_mode.currentIndex() in (1, 2) and not self.filter_tag.text().strip():
            QMessageBox.information(self, "条件タグ未入力", "絞り込みに使うタグを入力してください。"); return
        matching = [item for item in targets if (not any(normalize_tag(t) == normalize_tag(tag) for t in item.current_tags) if operation == "add" else tag in item.current_tags)]
        if operation == "remove" and matching and all(sum(tag in item.current_tags for item in self.dataset.items) == len(self.dataset.items) for _ in (0,)):
            QMessageBox.information(self, "全画像共通タグ", "全画像に付いているタグは、このタブから削除できません。"); return
        if not matching: self.bulk_summary.setText(f"条件一致 {len(targets)} 枚 / 変更対象 0 枚"); return
        self.backup_mgr.push_undo_state(self.dataset)
        changed = self.checker.bulk_add_tag(self.dataset, tag, targets) if operation == "add" else sum(self.checker.bulk_remove_tag(self.dataset, tag, [item]) for item in targets)
        self.bulk_summary.setText(f"条件一致 {len(targets)} 枚 / 変更 {changed} 枚")
        self._fill_images(self.bulk_images, targets)
        self._after_mutation(changed, "タグを追加" if operation == "add" else "タグを除去")

    def refresh_unknown(self):
        dictionary = self.config_mgr.load_tag_dictionary_data() if self.config_mgr else {}
        available = bool(self.config_mgr and self.config_mgr.tag_dictionary_available)
        self.unknown_hint.setText(
            "現在のJSON辞書に登録されていないタグ" if available
            else "JSON辞書が未設定または見つからないため、辞書外タグを判定できません。"
        )
        unknown = self.checker.find_unknown_tags(self.dataset, dictionary, self.csv_tags) if available else []
        self._unknown = unknown; self.unknown_table.setRowCount(len(unknown))
        for row, entry in enumerate(unknown):
            for col, value in enumerate((entry.tag, str(entry.image_count), "既知" if entry.csv_known else "未知")):
                self.unknown_table.setItem(row, col, QTableWidgetItem(value))

    def _selected_unknown(self):
        row = self.unknown_table.currentRow()
        return self._unknown[row] if 0 <= row < len(getattr(self, "_unknown", [])) else None

    def _show_unknown_images(self):
        entry = self._selected_unknown(); self._fill_images(self.unknown_images, self._items_for(entry.tag) if entry else [])

    def _open_dictionary_editor(self):
        entry = self._selected_unknown()
        if not entry: return
        if not self.config_mgr.tag_dictionary_available:
            QMessageBox.information(self, "JSON辞書が未設定", "設定でJSON辞書を作成・選択してください。"); return
        dialog = DictionaryEditorDialog(self.config_mgr.tag_dictionary_path, [entry.tag], self)
        dialog.dictionary_saved.connect(self.refresh)
        dialog.exec()

    def _remove_unknown(self):
        entry = self._selected_unknown()
        if not entry: return
        if len(self._items_for(entry.tag)) == len(self.dataset.items):
            QMessageBox.information(self, "全画像共通タグ", "全画像共通タグはここから削除できません。"); return
        targets = self._items_for(entry.tag)
        self.backup_mgr.push_undo_state(self.dataset)
        changed = self.checker.bulk_remove_tag(self.dataset, entry.tag, targets)
        self._after_mutation(changed, "辞書外タグを削除")

    def _after_mutation(self, changed, action):
        if not changed:
            return
        self.refresh(); self.data_changed.emit()
        QMessageBox.information(self, "処理完了", f"{action}しました。変更画像数: {changed} 枚\nCtrl+Zで元に戻せます。")
