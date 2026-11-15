from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTextEdit, QCheckBox, QSplitter, QWidget
)

from core.dataset import ImageItem
from core.tag_parser import parse_tags, format_tags, deduplicate_tags
from core.tag_edit_service import set_tags
from ui.style import LABEL_HINT, set_label_role
from core.i18n import tr


class ImageDetailDialog(QDialog):
    caption_changed = Signal(object)  # ImageItem

    def __init__(self, item: ImageItem, all_items: Optional[List[ImageItem]] = None, parent=None):
        super().__init__(parent)
        self.item = item
        self.all_items = all_items or [item]
        self.current_index = self.all_items.index(item) if item in self.all_items else 0

        self.setWindowTitle(tr("画像詳細・キャプション編集 - {filename}", filename=self.item.filename))
        self.resize(1000, 750)
        self.setMinimumSize(800, 600)

        self._init_ui()
        self._load_item(self.item)

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)

        # トップバー（ファイル名、インデックス、前後ナビゲーション）
        top_bar = QHBoxLayout()
        self.lbl_title = QLabel()
        self.lbl_title.setStyleSheet("QLabel { font-size: 15px; font-weight: bold; color: #60a5fa; }")
        top_bar.addWidget(self.lbl_title)

        top_bar.addStretch()

        self.btn_prev = QPushButton(tr("◀ 前の画像"))
        self.btn_prev.clicked.connect(self._go_prev)
        top_bar.addWidget(self.btn_prev)

        self.lbl_counter = QLabel()
        self.lbl_counter.setStyleSheet("QLabel { color: #a1a1aa; padding: 0 8px; }")
        top_bar.addWidget(self.lbl_counter)

        self.btn_next = QPushButton(tr("次の画像 ▶"))
        self.btn_next.clicked.connect(self._go_next)
        top_bar.addWidget(self.btn_next)

        main_layout.addLayout(top_bar)

        # スプリッター（左：画像拡大、右：キャプション・タグ編集）
        splitter = QSplitter(Qt.Horizontal)

        # 左：画像表示
        img_container = QWidget()
        img_layout = QVBoxLayout(img_container)
        img_layout.setContentsMargins(0, 0, 0, 0)

        self.lbl_image = QLabel()
        self.lbl_image.setAlignment(Qt.AlignCenter)
        self.lbl_image.setStyleSheet("QLabel { background-color: #09090b; border: 1px solid #27272a; border-radius: 6px; }")
        img_layout.addWidget(self.lbl_image)

        self.lbl_info = QLabel()
        set_label_role(self.lbl_info, LABEL_HINT)
        img_layout.addWidget(self.lbl_info)

        splitter.addWidget(img_container)

        # 右：キャプション編集パネル
        edit_panel = QWidget()
        edit_layout = QVBoxLayout(edit_panel)
        edit_layout.setContentsMargins(8, 0, 0, 0)
        edit_layout.setSpacing(8)

        lbl_edit_title = QLabel(tr("キャプション / タグ編集 (カンマ区切り)"))
        lbl_edit_title.setStyleSheet("QLabel { font-weight: bold; color: #f4f4f5; }")
        edit_layout.addWidget(lbl_edit_title)

        self.txt_caption = QTextEdit()
        self.txt_caption.setStyleSheet("QTextEdit { font-size: 13px; line-height: 1.4; }")
        self.txt_caption.textChanged.connect(self._on_text_changed)
        edit_layout.addWidget(self.txt_caption)

        # タグ重複排除ボタン
        btn_dedup = QPushButton(tr("🔄 重複タグを整理"))
        btn_dedup.setToolTip(tr("キャプション内の重複しているタグを除去します"))
        btn_dedup.clicked.connect(self._deduplicate_caption)
        edit_layout.addWidget(btn_dedup)

        # 確認チェックボックス
        self.chk_confirm = QCheckBox(tr("この画像を確認済みにする"))
        self.chk_confirm.setStyleSheet("QCheckBox { font-weight: bold; font-size: 13px; color: #34d399; }")
        self.chk_confirm.toggled.connect(self._on_check_toggled)
        edit_layout.addWidget(self.chk_confirm)

        # 元のキャプション表示（比較用）
        lbl_orig_title = QLabel(tr("元のキャプション:"))
        lbl_orig_title.setStyleSheet("QLabel { color: #71717a; font-size: 11px; margin-top: 10px; }")
        edit_layout.addWidget(lbl_orig_title)

        self.lbl_orig_caption = QLabel()
        self.lbl_orig_caption.setWordWrap(True)
        self.lbl_orig_caption.setStyleSheet("QLabel { color: #71717a; font-size: 11px; background-color: #18181b; padding: 6px; border-radius: 4px; }")
        edit_layout.addWidget(self.lbl_orig_caption)

        edit_layout.addStretch()

        splitter.addWidget(edit_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        main_layout.addWidget(splitter)

        # ボトムボタン
        bottom_layout = QHBoxLayout()
        bottom_layout.addStretch()
        btn_close = QPushButton(tr("閉じる"))
        btn_close.clicked.connect(self.accept)
        bottom_layout.addWidget(btn_close)
        main_layout.addLayout(bottom_layout)

    def _load_item(self, item: ImageItem):
        self.item = item
        self.lbl_title.setText(item.filename)
        self.lbl_counter.setText(f"{self.current_index + 1} / {len(self.all_items)}")
        self.btn_prev.setEnabled(self.current_index > 0)
        self.btn_next.setEnabled(self.current_index < len(self.all_items) - 1)

        self.chk_confirm.blockSignals(True)
        self.chk_confirm.setChecked(item.is_checked)
        self.chk_confirm.blockSignals(False)

        self.txt_caption.blockSignals(True)
        self.txt_caption.setPlainText(item.current_caption)
        self.txt_caption.blockSignals(False)

        self.lbl_orig_caption.setText(item.original_caption if item.original_caption else tr("(キャプションなし)"))

        # 画像読み込み
        if item.image_path.exists():
            try:
                pixmap = QPixmap(str(item.image_path))
                if not pixmap.isNull():
                    w = pixmap.width()
                    h = pixmap.height()
                    self.lbl_info.setText(tr("解像度: {width} × {height} | ファイル: {name}", width=w, height=h, name=item.image_path.name))
                    # アスペクト比を維持してフィット
                    scaled = pixmap.scaled(600, 600, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    self.lbl_image.setPixmap(scaled)
                else:
                    self.lbl_image.setText(tr("画像の読み込みに失敗しました"))
            except Exception as e:
                self.lbl_image.setText(tr("画像読み込みエラー: {error}", error=e))
        else:
            self.lbl_image.setText(tr("画像ファイルが存在しません"))

    def _on_text_changed(self):
        new_text = self.txt_caption.toPlainText()
        set_tags(self.item, parse_tags(new_text))
        self.caption_changed.emit(self.item)

    def _deduplicate_caption(self):
        tags = parse_tags(self.txt_caption.toPlainText())
        deduped = deduplicate_tags(tags)
        self.txt_caption.setPlainText(format_tags(deduped))

    def _on_check_toggled(self, checked: bool):
        self.item.is_checked = checked
        self.caption_changed.emit(self.item)

    def _go_prev(self):
        if self.current_index > 0:
            self.current_index -= 1
            self._load_item(self.all_items[self.current_index])

    def _go_next(self):
        if self.current_index < len(self.all_items) - 1:
            self.current_index += 1
            self._load_item(self.all_items[self.current_index])
