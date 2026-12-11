"""Message boxes shared by several views."""

from pathlib import Path
from typing import List, Tuple

from PySide6.QtWidgets import QMessageBox, QWidget

from core.i18n import tr

FAILURE_PREVIEW_LIMIT = 5

SAVE_CHOICE_SAVE = "save"
SAVE_CHOICE_DISCARD = "discard"
SAVE_CHOICE_CANCEL = "cancel"


def inform_dataset_not_loaded(parent: QWidget) -> None:
    QMessageBox.information(parent, tr("情報"), tr("先にデータセットフォルダを読み込んでください。"))


def confirm_clear_work_record(parent: QWidget, folder_name: str) -> bool:
    """作業記録を消してよいかを聞く（既定は「いいえ」）。"""
    answer = QMessageBox.question(
        parent,
        tr("作業記録を消す"),
        tr("データセット「{name}」の作業完了の印と確認済を、すべて外して記録を消します。", name=folder_name)
        + "\n" + tr("この操作は元に戻せません。タグと .txt は変わりません。よろしいですか？"),
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    return answer == QMessageBox.Yes


def ask_save_tag_sets(parent: QWidget, folder_name: str) -> str:
    """保存していないタグセットをどうするかを聞く（SAVE_CHOICE_*。既定は「保存」）。"""
    answer = QMessageBox.question(
        parent,
        tr("タグセット"),
        tr("データセット「{name}」のタグセットに、保存していない変更があります。保存しますか？", name=folder_name),
        QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
        QMessageBox.Save,
    )
    if answer == QMessageBox.Save:
        return SAVE_CHOICE_SAVE
    return SAVE_CHOICE_DISCARD if answer == QMessageBox.Discard else SAVE_CHOICE_CANCEL


def confirm_with_unsaved_changes(parent: QWidget, title: str, unsaved_count: int, detail: str) -> bool:
    """Ask Yes/No (default No) after stating how many images have unsaved edits."""
    answer = QMessageBox.question(
        parent,
        title,
        tr("アプリ内に未保存の変更が {count} 枚あります。", count=unsaved_count) + f"\n{detail}",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    return answer == QMessageBox.Yes


def warn_failed_txt_creations(parent: QWidget, failures: List[Tuple[Path, str]], note: str = "") -> None:
    """Warn that empty sidecar txt files could not be created (first few listed)."""
    details = "\n".join(
        f"{path.name}: {error}" for path, error in failures[:FAILURE_PREVIEW_LIMIT]
    )
    QMessageBox.warning(
        parent,
        tr("空txtを作成できませんでした"),
        tr("{count} 件のtxtを作成できませんでした。", count=len(failures)) + "\n"
        + (f"{note}\n" if note else "")
        + f"\n{details}",
    )


__all__ = [
    "SAVE_CHOICE_CANCEL",
    "SAVE_CHOICE_DISCARD",
    "SAVE_CHOICE_SAVE",
    "ask_save_tag_sets",
    "confirm_clear_work_record",
    "confirm_with_unsaved_changes",
    "inform_dataset_not_loaded",
    "warn_failed_txt_creations",
]
