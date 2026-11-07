from pathlib import Path
from typing import Optional, Callable, Dict, List
from html import escape
from collections import OrderedDict
from PIL import Image

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QPixmap, QImage, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QCheckBox, QScrollArea, QGridLayout, QFrame, QSizePolicy
)

from core.dataset import ImageItem


class ThumbnailCard(QFrame):
    clicked = Signal(object)          # self
    double_clicked = Signal(object)   # self
    checked_changed = Signal(object, bool)  # (self, is_checked) - 確認状態
    selection_changed = Signal(object, bool)  # (self, is_selected) - 操作対象選択
    zoom_requested = Signal(object)   # self
    _pixmap_cache = OrderedDict()
    _pixmap_cache_limit = 256

    def __init__(self, item: ImageItem, target_tag: str = "", thumb_size: int = 140,
                 show_confirm: bool = True, parent=None):
        super().__init__(parent)
        self.item = item
        self.target_tag = target_tag
        self.thumb_size = thumb_size
        self.show_confirm = show_confirm
        self._is_active_selected = False

        self.setFrameShape(QFrame.StyledPanel)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setFixedWidth(self.thumb_size + 24)

        self._init_ui()
        self.update_style()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        # トップバー（操作選択チェックボックス + 拡大ボタン）
        top_layout = QHBoxLayout()
        top_layout.setContentsMargins(0, 0, 0, 0)

        self.chk_select = QCheckBox("選択")
        self.chk_select.setChecked(False)  # デフォルトで選択なし
        self.chk_select.setStyleSheet("""
            QCheckBox { font-size: 11px; font-weight: bold; color: #60a5fa; }
            QCheckBox::indicator { width: 14px; height: 14px; }
        """)
        self.chk_select.toggled.connect(self._on_select_toggled)
        top_layout.addWidget(self.chk_select)

        top_layout.addStretch()

        self.btn_zoom = QPushButton("🔍")
        self.btn_zoom.setFixedSize(22, 20)
        self.btn_zoom.setToolTip("画像を拡大表示")
        self.btn_zoom.setStyleSheet("padding: 0px; font-size: 11px;")
        self.btn_zoom.clicked.connect(lambda: self.zoom_requested.emit(self))
        top_layout.addWidget(self.btn_zoom)

        layout.addLayout(top_layout)

        # サムネイル表示ラベル
        self.img_label = QLabel()
        self.img_label.setFixedSize(self.thumb_size, self.thumb_size)
        self.img_label.setAlignment(Qt.AlignCenter)
        self.img_label.setStyleSheet("background-color: #09090b; border-radius: 4px;")
        layout.addWidget(self.img_label)

        # ファイル名
        self.name_label = QLabel(self.item.filename)
        self.name_label.setStyleSheet("font-size: 11px; color: #e4e4e7; font-weight: bold;")
        self.name_label.setWordWrap(False)
        self.name_label.setToolTip(self.item.filename)
        layout.addWidget(self.name_label)

        # ボトムコントロール行（確認状態チェックボックス）
        bottom_layout = QHBoxLayout()
        bottom_layout.setContentsMargins(0, 0, 0, 0)

        self.chk_confirm = QCheckBox("確認済")
        self.chk_confirm.setChecked(self.item.is_checked)
        self.chk_confirm.setStyleSheet("""
            QCheckBox { font-size: 11px; font-weight: bold; }
            QCheckBox::indicator { width: 14px; height: 14px; }
        """)
        self.chk_confirm.toggled.connect(self._on_check_toggled)
        bottom_layout.addWidget(self.chk_confirm)
        bottom_layout.addStretch()
        self.chk_confirm.setVisible(self.show_confirm)

        layout.addLayout(bottom_layout)

        # 非同期/遅延ロード
        self.load_thumbnail()
        self.update_tooltip()

    def load_thumbnail(self):
        if not self.item.image_path.exists():
            self.img_label.setText("No Image")
            return

        try:
            stat = self.item.image_path.stat()
            cache_key = (str(self.item.image_path), self.thumb_size, stat.st_mtime_ns, stat.st_size)
            cached_pixmap = self._pixmap_cache.get(cache_key)
            if cached_pixmap is not None:
                self._pixmap_cache.move_to_end(cache_key)
                self.img_label.setPixmap(cached_pixmap)
                return
            with Image.open(self.item.image_path) as img:
                img.thumbnail((self.thumb_size * 2, self.thumb_size * 2))
                if img.mode != "RGBA":
                    img = img.convert("RGBA")
                data = img.tobytes("raw", "RGBA")
                qimg = QImage(data, img.width, img.height, QImage.Format_RGBA8888)
                pixmap = QPixmap.fromImage(qimg)
                scaled_pixmap = pixmap.scaled(
                    self.thumb_size, self.thumb_size,
                    Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
                self._pixmap_cache[cache_key] = scaled_pixmap
                self._pixmap_cache.move_to_end(cache_key)
                while len(self._pixmap_cache) > self._pixmap_cache_limit:
                    self._pixmap_cache.popitem(last=False)
                self.img_label.setPixmap(scaled_pixmap)
        except Exception as e:
            self.img_label.setText("Error")

    def update_tooltip(self):
        caption_preview = self.item.current_caption if self.item.current_caption else "(キャプションなし)"
        if len(caption_preview) > 120:
            caption_preview = caption_preview[:120] + "..."
        tooltip_text = (
            "<div style='background-color:#f4f4f5; color:#18181b; "
            "border:1px solid #a1a1aa; border-radius:4px; padding:8px; "
            "width:340px; white-space:normal;'>"
            f"<b>{escape(self.item.filename)}</b><br/>"
            "<span style='color:#52525b;'>現在のキャプション:</span><br/>"
            f"{escape(caption_preview)}"
            "</div>"
        )
        self.setToolTip(tooltip_text)
        self.name_label.setToolTip(tooltip_text)

    def _on_select_toggled(self, checked: bool):
        self.update_style()
        self.update_tooltip()
        if checked:
            self.clicked.emit(self)
        self.selection_changed.emit(self, checked)

    def _on_check_toggled(self, checked: bool):
        self.item.is_checked = checked
        self.update_style()
        self.update_tooltip()
        self.checked_changed.emit(self, checked)

    @property
    def is_action_selected(self) -> bool:
        return self.chk_select.isChecked()

    def set_action_selected(self, selected: bool):
        self.chk_select.setChecked(selected)
        # Callers may block checkbox signals while synchronizing selections;
        # refresh the card styling explicitly so a cleared selection loses its
        # blue highlight immediately.
        self.update_style()

    def set_active_focused(self, focused: bool):
        self._is_active_selected = focused
        self.update_style()
        self.update_tooltip()

    def update_style(self):
        # 枠線色：アクティブフォーカス > 選択中 > 確認済 > 通常
        if self._is_active_selected:
            border_color = "#3b82f6"
            bg_color = "#1e293b"
            border_width = "2px"
        elif self.chk_select.isChecked():
            border_color = "#2563eb"
            bg_color = "#131c2e" if not self.item.is_checked else "#0f2e24"
            border_width = "1px"
        elif self.item.is_checked:
            border_color = "#10b981"
            bg_color = "#06241b"
            border_width = "1px"
        else:
            border_color = "#3f3f46"
            bg_color = "#18181b"
            border_width = "1px"

        self.setStyleSheet(f"""
            ThumbnailCard {{
                background-color: {bg_color};
                border: {border_width} solid {border_color};
                border-radius: 8px;
            }}
        """)
        # チェックボックスの文字色
        chk_color = "#34d399" if self.item.is_checked else "#a1a1aa"
        self.chk_confirm.setStyleSheet(f"""
            QCheckBox {{
                color: {chk_color};
                font-size: 11px;
                font-weight: bold;
            }}
        """)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.double_clicked.emit(self)
        super().mouseDoubleClickEvent(event)


class ThumbnailGrid(QScrollArea):
    item_selected = Signal(object)      # ImageItem (フォーカス選択)
    item_double_clicked = Signal(object)# ImageItem
    item_checked_changed = Signal()     # 確認状態の変更
    action_selection_changed = Signal() # 操作対象選択の変更

    def __init__(self, thumb_size: int = 140, show_confirm: bool = True, parent=None):
        super().__init__(parent)
        self.thumb_size = thumb_size
        self.show_confirm = show_confirm
        self.cards: List[ThumbnailCard] = []
        self.selected_card: Optional[ThumbnailCard] = None
        self._items_signature = None
        self._target_tag = ""

        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setStyleSheet("background-color: #121215; border: 1px solid #27272a; border-radius: 6px;")

        self.container = QWidget()
        self.container.setStyleSheet("background-color: #121215;")
        self.grid_layout = QGridLayout(self.container)
        self.grid_layout.setContentsMargins(12, 12, 12, 12)
        self.grid_layout.setSpacing(12)
        self.grid_layout.setAlignment(Qt.AlignTop | Qt.AlignLeft)

        self.setWidget(self.container)

    def set_items(self, items: List[ImageItem], target_tag: str = ""):
        signature = (target_tag, tuple(str(item.image_path) for item in items))
        if signature == self._items_signature and len(self.cards) == len(items):
            for card, item in zip(self.cards, items):
                card.item = item
                card.target_tag = target_tag
                card.name_label.setText(item.filename)
                card.chk_confirm.blockSignals(True)
                card.chk_confirm.setChecked(item.is_checked)
                card.chk_confirm.blockSignals(False)
                card.update_style()
                card.update_tooltip()
            if self.selected_card:
                self.item_selected.emit(self.selected_card.item)
            self.action_selection_changed.emit()
            return

        self.clear()
        self._items_signature = signature
        self._target_tag = target_tag
        cols = max(1, self.viewport().width() // (self.thumb_size + 40))

        for idx, item in enumerate(items):
            card = ThumbnailCard(
                item, target_tag=target_tag, thumb_size=self.thumb_size,
                show_confirm=self.show_confirm,
            )
            card.clicked.connect(self._on_card_clicked)
            card.double_clicked.connect(self._on_card_double_clicked)
            card.zoom_requested.connect(self._on_card_double_clicked)
            card.checked_changed.connect(self._on_card_checked)
            card.selection_changed.connect(self._on_card_selection_changed)

            row = idx // cols
            col = idx % cols
            self.grid_layout.addWidget(card, row, col)
            self.cards.append(card)

        # 最初のカードをフォーカス
        if self.cards:
            self._select_card(self.cards[0])

        self.action_selection_changed.emit()

    def clear(self):
        for card in self.cards:
            self.grid_layout.removeWidget(card)
            card.deleteLater()
        self.cards.clear()
        self.selected_card = None
        self._items_signature = None
        self._target_tag = ""

    def _select_card(self, card: ThumbnailCard):
        if self.selected_card:
            self.selected_card.set_active_focused(False)
        self.selected_card = card
        if card:
            card.set_active_focused(True)
            self.item_selected.emit(card.item)

    def _on_card_clicked(self, card: ThumbnailCard):
        self._select_card(card)

    def _on_card_double_clicked(self, card: ThumbnailCard):
        self._select_card(card)
        self.item_double_clicked.emit(card.item)

    def _on_card_checked(self, card: ThumbnailCard, checked: bool):
        self.item_checked_changed.emit()

    def _on_card_selection_changed(self, card: ThumbnailCard, checked: bool):
        self.action_selection_changed.emit()

    def set_all_checked(self, checked: bool):
        """確認済状態の一括設定"""
        for card in self.cards:
            card.chk_confirm.setChecked(checked)
        self.item_checked_changed.emit()

    def set_all_action_selected(self, selected: bool):
        """操作対象選択の一括設定（全選択 / 全解除）"""
        for card in self.cards:
            card.chk_select.setChecked(selected)
        self.action_selection_changed.emit()

    def get_action_selected_items(self) -> List[ImageItem]:
        """チェックされている操作対象の画像アイテム一覧を返す"""
        return [card.item for card in self.cards if card.is_action_selected]

    @property
    def total_count(self) -> int:
        return len(self.cards)

    @property
    def selected_count(self) -> int:
        return sum(1 for card in self.cards if card.is_action_selected)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self):
        if not self.cards:
            return
        cols = max(1, self.viewport().width() // (self.thumb_size + 40))
        for idx, card in enumerate(self.cards):
            self.grid_layout.removeWidget(card)
            row = idx // cols
            col = idx % cols
            self.grid_layout.addWidget(card, row, col)
