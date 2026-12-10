#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LoRA-TagHelper - LoRA学習画像タグ整理・削除支援ツール
"""

import logging
import sys
import os
import threading
from pathlib import Path

# アプリケーションのルートパスを通す
ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from core.ai_assist import prepare_keyring
from core.app_paths import data_dir, log_missing_resources
from core.config_manager import ConfigManager
from core.updater import APPLY_UPDATE_FLAG, REMOVE_WORK_DIR_FLAG, remove_work_dir
from ui.app_icon import apply_app_icon
from ui.i18n_setup import install_translations
from ui.main_window import MainWindow
from ui.style import apply_tag_list_font_size
from ui.thumbnails import configure_disk_cache
from ui.update_apply import run_apply_update
from ui.widgets.dictionary_warning import warn_unreadable_dictionary

# サムネイルのディスクのキャッシュの置き場所（output は、アプリの更新でも消さないフォルダ）
THUMBNAIL_CACHE_DIR = data_dir() / "output" / "thumbnail_cache"


def main():
    # core 層の警告・エラー（設定/履歴/txt の読み書き失敗など）をコンソールへ出す
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    log_missing_resources()   # exe にまとめたときの、同梱ファイルの入れ忘れに気づく

    # 高DPI対応
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    # exe の版の更新: ダウンロードした新しい版の exe が、入れ替えだけをして終わる（設定などは作らない）
    if sys.argv[1:2] == [APPLY_UPDATE_FLAG]:
        sys.exit(run_apply_update(sys.argv[2:]))
    # 入れ替えのあとの起動: 更新の作業用フォルダを、裏で消す
    if sys.argv[1:2] == [REMOVE_WORK_DIR_FLAG] and len(sys.argv) > 2:
        threading.Thread(target=remove_work_dir, args=(sys.argv[2],), daemon=True).start()
        del sys.argv[1:3]

    app = QApplication(sys.argv)
    app.setApplicationName("LoRA-TagHelper")
    app.setStyle("Fusion")
    apply_app_icon(app)

    # keyring の最初の初期化を、画面部品を作る前の浅い場所で済ませる（部品が消えなくなるのを防ぐ。#25）
    prepare_keyring()

    # 表示言語は、画面を作る前に決める（設定の変更は次回の起動から反映）
    config_mgr = ConfigManager()
    install_translations(app, config_mgr.language)
    # アプリ全体のスタイル。タグの一覧の文字の大きさは、保存した設定で始める（設定の「全般」。#8）
    apply_tag_list_font_size(config_mgr.tag_list_font_size)

    configure_disk_cache(THUMBNAIL_CACHE_DIR)     # 起動のときだけ有効にする（テストでは使わない）
    window = MainWindow(config_mgr, freeze_heap_after_load=True)

    # コマンドライン引数にフォルダが渡された場合は自動読込
    if len(sys.argv) > 1:
        target_dir = sys.argv[1]
        if os.path.isdir(target_dir):
            window.dataset_view.load_folder(target_dir)

    window.show()
    # 新しい版があるかを裏で確かめる（設定でオフ・開発版なら何もしない。v0.14.5）
    window.update_controller.check_on_startup()
    warn_unreadable_dictionary(window, config_mgr)   # 選んでいる JSON辞書が壊れていれば知らせる
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
