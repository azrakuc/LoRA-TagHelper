#!/usr/bin/env python3
"""v0.15 段階 6: 画面を通した操作の時間（タグ編集の全画像の操作、Undo・Redo、各タブの集計）を測る。

使い方（開発版のリポジトリの直下で）:
    python tools/bench_ui.py WORK_DIR --images 10000 --repeat 5
    python tools/bench_ui.py WORK_DIR --dataset 本物のデータセットのフォルダ

- WORK_DIR に仮のデータセット（tools/bench_data.py の captions。画像は 0 バイト）と、測定用の設定・履歴を作る
  （リポジトリの config.json・history.json には触れない）。--dataset を渡すと、そのフォルダを読む
  （タグは編集のあとすべて Undo で戻すが、txt には保存しない）。
- 画面は offscreen で出す（QT_QPA_PLATFORM を設定していなければ）。描画の時間は含まない。
- MainWindow を通して測る（編集のあとの全タブへの通知・要チェックタグの集計を含む）。
- 各処理を repeat 回測り、真ん中の値（ms）を出す。
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import bench_data  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

PROBE_TAG = "bench_ui_probe"
REPLACED_TAG = "bench_ui_replaced"


def median_ms(app: QApplication, func: Callable[[], object], repeat: int,
              between: Callable[[], object] = None, before: Callable[[], object] = None) -> tuple[float, float]:
    """func を repeat 回測り、（真ん中の値, 最大）（ms）を返す。

    before は測る前に、between は測ったあとに毎回呼ぶ（測らない。準備と、元に戻す処理）。
    最大は、全世代の GC が重なって画面が止まる回を見るためのもの。"""
    values = []
    for _ in range(repeat):
        if before is not None:
            before()
            app.processEvents()
        start = time.perf_counter()
        func()
        app.processEvents()
        values.append((time.perf_counter() - start) * 1000)
        if between is not None:
            between()
            app.processEvents()
    return statistics.median(values), max(values)


def make_dataset(work: Path, images: int) -> Path:
    folder = work / f"dataset_{images}"
    if not folder.exists():
        folder.mkdir(parents=True)
        bench_data.write_captions(folder, images)
    return folder


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")   # Windows のコンソールの文字コードに左右されないようにする
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("work_dir", type=Path)
    parser.add_argument("--images", type=int, default=10000)
    parser.add_argument("--dataset", type=Path, default=None, help="仮のデータセットの代わりに読むフォルダ")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--freeze", action="store_true", help="アプリの起動と同じく、読み込みのあとに gc.freeze する")
    args = parser.parse_args(argv)
    work = args.work_dir
    work.mkdir(parents=True, exist_ok=True)
    folder = args.dataset or make_dataset(work, args.images)
    repeat = args.repeat

    app = QApplication.instance() or QApplication([])
    def report(label: str, value: tuple[float, float]) -> None:
        median, worst = value
        print(f"{label:46} {median:9.1f} {worst:9.1f}", flush=True)

    with tempfile.TemporaryDirectory(dir=work) as scratch, \
            mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", Path(scratch) / "history.json"), \
            mock.patch.object(QMessageBox, "information", staticmethod(lambda *a, **k: None)):
        from core.config_manager import ConfigManager
        from core.tag_edit_service import tag_usage
        from ui.main_window import MainWindow
        from ui.views.tag_editor_view import TARGET_ALL
        from ui.views.tag_manager_view import PAGE_EDIT

        config = ConfigManager(Path(scratch) / "config.json")
        config.ui_settings["auto_clean_on_load"] = False
        window = MainWindow(config, freeze_heap_after_load=args.freeze)
        dataset = window.dataset
        print(f"{'処理':44} 中央値 (ms)  最大 (ms)  [{folder.name}]")

        report("読み込み dataset.load", median_ms(app, lambda: dataset.load(str(folder)), 1))
        report("読み込みのあとの画面の準備", median_ms(app, lambda: window._on_folder_loaded(str(folder)), 1))
        items = dataset.items
        print(f"  画像 {len(items)} 枚")
        report("タグの使用数の集計 tag_usage", median_ms(app, lambda: tag_usage(items), repeat))
        checks = config.effective_check_tags()
        report(f"要チェックタグの集計（{len(checks)} 個）",
               median_ms(app, lambda: window.cleaner.update_summaries(checks), repeat))

        window.tabs.setCurrentWidget(window.tag_check_view)
        app.processEvents()
        report("タブ2「タグを削除」の更新", median_ms(app, window.tag_check_view.remove_tab.refresh, max(1, repeat // 2)))
        window.tabs.setCurrentWidget(window.tag_cleansing_view)
        app.processEvents()
        report("タブ6 の更新（表示中）", median_ms(app, window.tag_cleansing_view.refresh, max(1, repeat // 2)))

        report("タブ6 統計（表記ゆれ・孤立タグなどの集計）",
               median_ms(app, window.tag_cleansing_view.stats_tab.refresh_findings, max(1, repeat // 3)))

        window.tabs.setCurrentWidget(window.tag_manager_view)
        window.tag_manager_view.show_page(PAGE_EDIT)
        app.processEvents()
        editor = window.tag_editor_view
        common = editor._index.tag_counts()[0].variants[0]

        def undo_it():
            window._undo()

        def measure_edits(prefix: str) -> None:
            def add_all():
                editor.add_tags_to(TARGET_ALL, [PROBE_TAG])

            report(f"{prefix}全画像に追加", median_ms(app, add_all, repeat, undo_it))
            report(f"{prefix}  Undo（MainWindow）", median_ms(app, undo_it, repeat, before=add_all))

            def add_and_undo():
                add_all()
                undo_it()

            report(f"{prefix}  Redo（MainWindow）", median_ms(app, window._redo, repeat, undo_it, add_and_undo))
            report(f"{prefix}全画像から削除（最も多いタグ）",
                   median_ms(app, lambda: editor.remove_tags_from(TARGET_ALL, [common]), repeat, undo_it))
            report(f"{prefix}全画像で置き換え（最も多いタグ）",
                   median_ms(app, lambda: editor.replace_in_all_images(common, REPLACED_TAG), repeat, undo_it))

        measure_edits("[未選択] ")
        editor.list_images.selectAll()
        editor._refresh_selection()
        measure_edits("[全選択] ")
        editor.list_images.clearSelection()
        editor._refresh_selection()
        report("全画像を選ぶ", median_ms(app, lambda: (editor.list_images.selectAll(), editor._refresh_selection()),
                                         repeat, lambda: (editor.list_images.clearSelection(), editor._refresh_selection())))

        dataset.items.clear()   # 閉じるときの「未保存の変更」の確認を出さない
        window.close()
        app.processEvents()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
