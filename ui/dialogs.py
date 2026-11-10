"""Message boxes shared by several views."""

from pathlib import Path
from typing import List, Tuple

from PySide6.QtWidgets import QMessageBox, QWidget

FAILURE_PREVIEW_LIMIT = 5


def inform_dataset_not_loaded(parent: QWidget) -> None:
    QMessageBox.information(parent, "情報", "先にデータセットフォルダを読み込んでください。")


def confirm_with_unsaved_changes(parent: QWidget, title: str, unsaved_count: int, detail: str) -> bool:
    """Ask Yes/No (default No) after stating how many images have unsaved edits."""
    answer = QMessageBox.question(
        parent,
        title,
        f"アプリ内に未保存の変更が {unsaved_count} 枚あります。\n{detail}",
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
        "空txtを作成できませんでした",
        f"{len(failures)} 件のtxtを作成できませんでした。\n"
        + (f"{note}\n" if note else "")
        + f"\n{details}",
    )


__all__ = [
    "confirm_with_unsaved_changes",
    "inform_dataset_not_loaded",
    "warn_failed_txt_creations",
]
