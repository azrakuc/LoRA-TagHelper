"""選んでいる JSON辞書が読めないときの知らせ（起動時と、辞書を書き換える操作の前）。"""

from PySide6.QtWidgets import QMessageBox

from core.i18n import tr


def warn_unreadable_dictionary(parent, config_mgr) -> bool:
    """設定中の JSON辞書が読めなければ、直し方を知らせて True を返す。辞書がない・読めるときは False。"""
    error = config_mgr.tag_dictionary_error() if config_mgr else ""
    if not error:
        return False
    QMessageBox.warning(
        parent, tr("辞書読み込みエラー"),
        tr("JSON辞書を読み込めません。ファイルを直すか、タブ7「辞書設定」で別の辞書を選ぶか、選択を解除してください。\n"
           "直すまで、カテゴリは組み込みの分け方と順で表示します。\n\n{path}\n{error}",
           path=config_mgr.tag_dictionary_path, error=error),
    )
    return True
