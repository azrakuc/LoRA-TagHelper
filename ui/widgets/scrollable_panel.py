"""QSplitter の中の枠を、境界を自由に動かせるようにする入れ物（タブ4のタグコピペとタグ編集）。"""

from PySide6.QtWidgets import QFrame, QScrollArea, QWidget

PANEL_MIN_WIDTH = 160     # 境界をここまで寄せられる


def scrollable_panel(panel: QWidget) -> QScrollArea:
    """panel を、中身の幅に縛られずに境界を動かせる入れ物に入れる。

    枠の中身（ボタンの列など）より狭くしても、中身は詰めたり動かしたりせず、左上を基点にしたまま
    隠れた分をスクロールで見る。
    """
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setMinimumWidth(PANEL_MIN_WIDTH)
    area.setWidget(panel)
    return area
