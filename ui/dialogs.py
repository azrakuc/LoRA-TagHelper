"""Message boxes shared by several views."""

from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox, QWidget

from core.i18n import tr

FAILURE_PREVIEW_LIMIT = 5

SAVE_CHOICE_SAVE = "save"
SAVE_CHOICE_DISCARD = "discard"
SAVE_CHOICE_CANCEL = "cancel"

SORT_CHOICE_AI = "ai"
SORT_CHOICE_WORDS = "words"
SORT_CHOICE_CANCEL = "cancel"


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


def ask_set_name(parent: QWidget, current: str) -> Optional[str]:
    """登録してある「よく使うセット名」の直し先を聞く。やめたら None。"""
    name, accepted = QInputDialog.getText(
        parent, tr("よく使うセット名"), tr("「{name}」を次の名前に直します:", name=current), QLineEdit.Normal, current)
    return name.strip() if accepted else None


def ask_emotion_sort(parent: QWidget, count: int, model: str, requests: int, used: int, daily_limit: int) -> str:
    """表情の並べ替えに AI を使うかを聞く（SORT_CHOICE_*）。送る内容と使用回数を見せる。"""
    message = tr("{count} 行の名前とタグを AI（{model}）に送って分類します（リクエスト {requests} 回）。",
                 count=count, model=model, requests=requests)
    if daily_limit:
        message += "\n" + tr("今日の使用回数: {used} / {limit} 回", used=used, limit=daily_limit)
    else:
        message += "\n" + tr("今日の使用回数: {used} 回（1日あたりの上限は未設定）", used=used)
    box = QMessageBox(QMessageBox.Question, tr("喜怒哀楽で並べ替え"), message, QMessageBox.NoButton, parent)
    use_ai = box.addButton(tr("AI を使う"), QMessageBox.AcceptRole)
    use_words = box.addButton(tr("AI を使わない"), QMessageBox.ActionRole)
    box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(use_ai)
    box.exec()
    clicked = box.clickedButton()
    choice = SORT_CHOICE_AI if clicked is use_ai else SORT_CHOICE_WORDS if clicked is use_words else SORT_CHOICE_CANCEL
    box.deleteLater()
    return choice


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
    "SORT_CHOICE_AI",
    "SORT_CHOICE_CANCEL",
    "SORT_CHOICE_WORDS",
    "ask_emotion_sort",
    "confirm_clear_work_record",
    "confirm_with_unsaved_changes",
    "inform_dataset_not_loaded",
    "warn_failed_txt_creations",
]
