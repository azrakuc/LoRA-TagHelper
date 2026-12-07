"""画像プレビューのウィンドウ（v0.15 タグ編集）: 画像を大きく見ながら、元のウィンドウでタグを編集するための別ウィンドウ。

モーダルではないので、開いたままタグエディタを操作できる。画像はウィンドウの大きさに合わせて拡大・縮小され
（アスペクト比は保つ）、ウィンドウの大きさと位置は自由に変えられる。タグは画像の下の欄に出し、欄の高さは
タグの数では変わらない（多いときは欄の中をスクロールする。画像との境界をドラッグすると高さを変えられる）。表示する画像は、持ち主（タグエディタ）が
``set_item`` で渡す。このウィンドウ自身は、タグを編集しない。
"""

from typing import Optional

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget

from core.dataset import ImageItem
from core.i18n import tr
from ui.style import LABEL_HINT, LABEL_MUTED, set_label_role

CANVAS_BACKGROUND = "#09090b"
CANVAS_MESSAGE_COLOR = "#a1a1aa"
DEFAULT_SIZE = (900, 900)
MINIMUM_SIZE = (240, 240)
TAGS_HEIGHT = 110          # タグの欄の最初の高さ（境界をドラッグして変えられる）
TAGS_MINIMUM_HEIGHT = 32


class _ImageCanvas(QWidget):
    """画像を、自分の大きさに収まるように（アスペクト比を保って）中央に描く。

    QLabel に pixmap を入れると、画像の大きさより小さくできなくなるので、自分で描く。
    縮小した画像は、大きさが変わるまで覚えておく（描くたびに縮小し直さない）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source = QPixmap()
        self._message = ""
        self._scaled = QPixmap()
        self._scaled_for = None
        self.setMinimumSize(1, 1)
        self.setAutoFillBackground(False)

    def set_source(self, pixmap: QPixmap, message: str = "") -> None:
        self._source = pixmap
        self._message = message
        self._scaled = QPixmap()
        self._scaled_for = None
        self.update()

    def source_size(self):
        return self._source.size()

    def _target_rect(self) -> QRect:
        size = self._source.size().scaled(self.size(), Qt.KeepAspectRatio)
        rect = QRect(0, 0, size.width(), size.height())
        rect.moveCenter(self.rect().center())
        return rect

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(CANVAS_BACKGROUND))
        if self._source.isNull():
            painter.setPen(QColor(CANVAS_MESSAGE_COLOR))
            painter.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self._message)
            return
        target = self._target_rect()
        if self._scaled_for != target.size():
            self._scaled = self._source.scaled(target.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self._scaled_for = target.size()
        painter.drawPixmap(target.topLeft(), self._scaled)


class ImagePreviewWindow(QWidget):
    """画像を大きく見るための、閉じるまで開いたままの別ウィンドウ（親のタグエディタと一緒に閉じる）。"""

    step_requested = Signal(int)     # 前の画像（-1）・次の画像（+1）のボタン。どの画像にするかは持ち主が決める

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(tr("画像プレビュー"))
        self.resize(*DEFAULT_SIZE)
        self.setMinimumSize(*MINIMUM_SIZE)
        self._item: Optional[ImageItem] = None
        self._loaded_path = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        top_bar = QHBoxLayout()
        self.lbl_title = QLabel()
        self.lbl_title.setStyleSheet("QLabel { font-size: 15px; font-weight: bold; color: #60a5fa; }")
        top_bar.addWidget(self.lbl_title, stretch=1)
        self.btn_prev = QPushButton(tr("◀ 前の画像"))
        self.btn_prev.clicked.connect(self._request_previous)
        top_bar.addWidget(self.btn_prev)
        self.btn_next = QPushButton(tr("次の画像 ▶"))
        self.btn_next.clicked.connect(self._request_next)
        top_bar.addWidget(self.btn_next)
        layout.addLayout(top_bar)
        self.splitter = QSplitter(Qt.Vertical)
        image_area = QWidget()
        image_layout = QVBoxLayout(image_area)
        image_layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = _ImageCanvas()
        image_layout.addWidget(self.canvas, stretch=1)
        self.lbl_info = QLabel()
        set_label_role(self.lbl_info, LABEL_HINT)
        image_layout.addWidget(self.lbl_info)
        self.splitter.addWidget(image_area)
        self.lbl_tags = QLabel()
        self.lbl_tags.setWordWrap(True)
        self.lbl_tags.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_tags.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        set_label_role(self.lbl_tags, LABEL_MUTED)
        self.tags_area = QScrollArea()
        self.tags_area.setWidgetResizable(True)
        self.tags_area.setMinimumHeight(TAGS_MINIMUM_HEIGHT)
        self.tags_area.setWidget(self.lbl_tags)
        self.splitter.addWidget(self.tags_area)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStretchFactor(0, 1)     # ウィンドウの大きさを変えたら、画像だけが伸び縮みする
        self.splitter.setSizes([DEFAULT_SIZE[1] - TAGS_HEIGHT, TAGS_HEIGHT])
        layout.addWidget(self.splitter, stretch=1)

    def current_item(self) -> Optional[ImageItem]:
        return self._item

    def _request_previous(self) -> None:
        self.step_requested.emit(-1)

    def _request_next(self) -> None:
        self.step_requested.emit(1)

    def set_item(self, item: Optional[ImageItem], position: int = 0, total: int = 0) -> None:
        """item を表示する（None なら空にする）。position / total は、一覧の中の何枚目か（1 から）。

        同じ画像を続けて渡したときは、画像を読み直さず、タグと枚数の表示だけを更新する。
        前後のボタンは、その向きに画像があるときだけ押せる（空のときは、一覧に画像があれば「次の画像」で先頭へ）。
        """
        self._item = item
        self.btn_prev.setEnabled(position > 1)
        self.btn_next.setEnabled(position < total)
        if item is None:
            self._loaded_path = None
            self.lbl_title.setText("")
            self.lbl_info.setText("")
            self.lbl_tags.setText("")
            self.canvas.set_source(QPixmap(), tr("画像を選んでください"))
            return
        title = item.filename if not total else f"{item.filename}（{position} / {total}）"
        self.lbl_title.setText(title)
        self.lbl_tags.setText(", ".join(item.current_tags) if item.current_tags else tr("(タグなし)"))
        if self._loaded_path != item.image_path:
            self.tags_area.verticalScrollBar().setValue(0)     # 別の画像は、タグの先頭から見せる
            self._load_image(item)

    def _load_image(self, item: ImageItem) -> None:
        self._loaded_path = item.image_path
        if not item.image_path.exists():
            self.lbl_info.setText("")
            self.canvas.set_source(QPixmap(), tr("画像ファイルが存在しません"))
            return
        pixmap = QPixmap(str(item.image_path))
        if pixmap.isNull():
            self.lbl_info.setText("")
            self.canvas.set_source(QPixmap(), tr("画像の読み込みに失敗しました"))
            return
        self.lbl_info.setText(tr("解像度: {width} × {height} | ファイル: {name}",
                                 width=pixmap.width(), height=pixmap.height(), name=item.image_path.name))
        self.canvas.set_source(pixmap)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)
