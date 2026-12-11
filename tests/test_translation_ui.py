"""Tests for tag translations in tab 2, the dictionary editor and the settings (AI / Google Translate)."""

import json
import os
import unittest
from unittest import mock

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from tests.helpers import CallRecorder, DUMMY_IMAGE_BYTES, TempDirTestCase, caller_is_released_without_gc

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    APP = QApplication.instance() or QApplication([])
    from core.config_manager import ConfigManager
    from core.tag_dictionary import build_empty_dictionary_template
    from core.tag_suggester import TagSuggestion
    from core.ai_assist.llm.usage import UsageTracker
    from core.tag_translation import TagTranslator, TranslationSettings, TranslationStore
    from tests.test_tag_translation import FakeProvider
    from ui.dataset_events import Change
    from ui.widgets import translation_ui


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TranslationUITestBase(TempDirTestCase):
    def tearDown(self):
        # 一覧のサムネイルは別のスレッドで読む。読み終える前に、仮のフォルダを消さない
        from ui.thumbnails import get_thumbnail_loader
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def setUp(self):
        super().setUp()
        self.dictionary_path = self.tmp / "dict.json"
        dictionary = build_empty_dictionary_template()
        dictionary["translations"] = {"hat": "帽子（辞書）"}
        self.dictionary_path.write_text(json.dumps(dictionary, ensure_ascii=False), encoding="utf-8")
        self.config = ConfigManager(self.tmp / "config.json")
        self.config.tag_dictionary_path = str(self.dictionary_path)
        self.config.tag_dictionary_mode = "json"
        self.sent = []

        def fake_google(texts, api_key):
            self.sent.append(list(texts))
            return [f"G:{t}" for t in texts]
        self.translator = TagTranslator(self.config, TranslationStore(self.tmp / "gt.json"), fake_google)
        self.translator.set_csv_entries([TagSuggestion("smile", "笑顔")])
        translation_ui.set_translator(self.translator)
        self.addCleanup(translation_ui.set_translator, None)
        # AIタグ補完のサービスの代わり（設定・使用回数の記録）
        self.ai_service = mock.Mock()
        self.ai_service.settings.model_name = "gemini-test"
        self.ai_service.settings.rpd_limit = 10
        self.ai_service.tracker = UsageTracker(self.tmp / "ai_usage.json", rpm=0, rpd=10)
        translation_ui.set_ai_service(self.ai_service)
        self.addCleanup(translation_ui.set_ai_service, None)
        self.provider = FakeProvider()
        p = mock.patch("core.ai_assist.llm.create_provider", return_value=self.provider)
        p.start()
        self.addCleanup(p.stop)
        self.dialogs = []
        self.answer = QMessageBox.Yes

        def fake_exec(box):
            self.dialogs.append((box.icon(), box.text(), box.standardButton(box.defaultButton())))
            return self.answer
        self.warnings = []
        self.infos = []
        for name, replacement in (("exec", fake_exec),
                                  ("warning", lambda *a, **k: self.warnings.append(a[2])),
                                  ("information", lambda *a, **k: self.infos.append(a[2])),
                                  ("critical", lambda *a, **k: self.infos.append(a[2]))):
            p = mock.patch.object(QMessageBox, name, replacement)
            p.start()
            self.addCleanup(p.stop)

    def enable_ai(self, used_requests=0):
        TranslationSettings(enabled=True, service="ai", alert_percent=80).to_config(self.config.config)
        if used_requests:
            self.ai_service.tracker.record(None, used_requests)

    def enable_google(self, used=0, free_chars=1000):
        TranslationSettings(enabled=True, service="google", free_chars=free_chars, alert_percent=80).to_config(self.config.config)
        self.translator.store.usage.clear()
        if used:
            self.translator.store.add_usage(used)
        p = mock.patch("ui.widgets.translation_ui.get_google_api_key", return_value="KEY")
        p.start()
        self.addCleanup(p.stop)


class GoogleFlowTest(TranslationUITestBase):
    def test_disabled_by_default(self):
        self.assertFalse(translation_ui.translate_missing(None, ["zxzx"]))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.provider.calls, [])
        button = translation_ui.make_translate_button()
        self.assertFalse(button.isEnabled())

    def test_ai_sends_only_untranslated_and_alerts_at_80_percent(self):
        self.enable_ai(used_requests=7)  # 1日 10 回中 7 回 → 送信後 8 回 = 80%
        self.assertTrue(translation_ui.translate_missing(None, ["hat", "smile", "zxzx", "my_memo"]))
        self.assertEqual([tags for tags, _ in self.provider.calls], [["zxzx", "my memo"]])
        self.assertEqual(self.translator.lookup("zxzx")[0], "AI:zxzx")
        icon, text, default = self.dialogs[-1]
        self.assertEqual((icon, default), (QMessageBox.Question, QMessageBox.Yes))
        self.assertIn("gemini-test", text)
        self.assertIn("7 / 10", text)
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("80.0", self.warnings[0])
        self.assertIn("AI", translation_ui.make_translate_button().toolTip())

    def test_ai_over_daily_limit_warns_and_defaults_to_no(self):
        self.enable_ai(used_requests=10)
        self.answer = QMessageBox.No
        self.assertFalse(translation_ui.translate_missing(None, ["zxzx"]))
        icon, _text, default = self.dialogs[-1]
        self.assertEqual((icon, default), (QMessageBox.Warning, QMessageBox.No))
        self.assertEqual(self.provider.calls, [])

    def test_ai_missing_key_is_reported(self):
        from core.ai_assist.llm.base import LLMError
        self.enable_ai()
        with mock.patch("core.ai_assist.llm.create_provider", side_effect=LLMError("Gemini APIキーが未設定です")):
            self.assertFalse(translation_ui.translate_missing(None, ["zxzx"]))
        self.assertIn("Gemini APIキーが未設定です", self.infos[-1])

    def test_sends_only_untranslated_and_alerts_at_80_percent(self):
        self.enable_google(used=790)  # 1000文字中 790 → 送信後 80% 以上
        self.assertTrue(translation_ui.translate_missing(None, ["hat", "smile", "zxzx", "my_memo"]))
        self.assertEqual(self.sent, [["zxzx", "my memo"]])
        icon, text, default = self.dialogs[-1]
        self.assertEqual((icon, default), (QMessageBox.Question, QMessageBox.Yes))
        self.assertIn("790", text)
        self.assertEqual(len(self.warnings), 1)  # 80% に達したのでアラート
        self.assertIn("80.1", self.warnings[0])
        self.assertTrue(translation_ui.make_translate_button().isEnabled())

    def test_no_alert_below_threshold(self):
        self.enable_google(used=0)
        translation_ui.translate_missing(None, ["zxzx"])
        self.assertEqual(self.warnings, [])

    def test_over_free_tier_warns_and_defaults_to_no(self):
        self.enable_google(used=998)
        self.answer = QMessageBox.No
        self.assertFalse(translation_ui.translate_missing(None, ["zxzx"]))
        icon, text, default = self.dialogs[-1]
        self.assertEqual((icon, default), (QMessageBox.Warning, QMessageBox.No))
        self.assertEqual(self.sent, [])


def unexpected_error(*_args, **_kwargs):
    # 実際の処理と同じく、毎回新しい例外を作る（例外を 1 つだけ作って side_effect に渡すと、Mock がその例外を
    # 持ち続け、トレースバックの先の _Run・ダイアログまで循環に残る。#40）
    raise RuntimeError("想定外")


class BackgroundRunTest(TranslationUITestBase):
    """レビュー #20 M3: 通信は QThread で行い、保存は画面のスレッドで行う。終了時の待機と中止に対応する。"""

    def setUp(self):
        super().setUp()
        import threading
        self.threading = threading
        self.main_thread = threading.get_ident()
        self.work_threads = []
        self.save_threads = []
        real_save = TranslationStore.save

        def recording_save(store):
            self.save_threads.append(threading.get_ident())
            return real_save(store)
        p = mock.patch.object(TranslationStore, "save", recording_save)
        p.start()
        self.addCleanup(p.stop)

    def wait_until_idle(self, timeout=5.0):
        import time
        deadline = time.monotonic() + timeout
        while translation_ui.translation_running() and time.monotonic() < deadline:
            APP.processEvents()
            time.sleep(0.005)

    def test_ai_request_runs_off_the_gui_thread_and_saves_on_it(self):
        self.enable_ai()
        threads = self.work_threads
        real_generate = self.provider.generate

        def generate(*args, **kwargs):
            threads.append(self.threading.get_ident())
            return real_generate(*args, **kwargs)
        self.provider.generate = generate
        self.assertTrue(translation_ui.translate_missing(None, ["zxzx"]))
        self.assertEqual(len(threads), 1)
        self.assertNotEqual(threads[0], self.main_thread)             # 通信は別スレッド
        self.assertTrue(self.save_threads)
        self.assertEqual(set(self.save_threads), {self.main_thread})  # キャッシュの保存は画面のスレッド
        self.assertEqual(self.translator.lookup("zxzx")[0], "AI:zxzx")
        self.wait_until_idle()
        self.assertFalse(translation_ui.translation_running())

    def test_google_request_runs_off_the_gui_thread_and_saves_on_it(self):
        self.enable_google()
        threads = self.work_threads
        real = self.translator.translate_func

        def func(texts, key):
            threads.append(self.threading.get_ident())
            return real(texts, key)
        self.translator.translate_func = func
        self.assertTrue(translation_ui.translate_missing(None, ["zxzx"]))
        self.assertNotEqual(threads[0], self.main_thread)
        self.assertEqual(set(self.save_threads), {self.main_thread})
        self.assertEqual(self.translator.store.month_usage(), len("zxzx"))   # 使用量も画面のスレッドで足す
        self.wait_until_idle()

    def test_running_state_is_visible_while_working_for_the_closing_wait(self):
        self.enable_ai()
        seen = []
        real_generate = self.provider.generate

        def generate(*args, **kwargs):
            seen.append(translation_ui.translation_running())
            return real_generate(*args, **kwargs)
        self.provider.generate = generate
        translation_ui.translate_missing(None, ["zxzx"])
        self.assertEqual(seen, [True])
        self.wait_until_idle()
        self.assertFalse(translation_ui.translation_running())

    def test_worker_and_thread_are_kept_until_the_thread_finishes(self):
        # start_worker の決まり: on_thread_finished まで worker とスレッドへの参照を持つ。持たないと、
        # 関数を抜けた時点で worker が消され、スレッドの後片付けとぶつかってプロセスが落ちていた
        self.enable_ai()
        seen = []
        real_generate = self.provider.generate

        def generate(*args, **kwargs):
            run = translation_ui._active_runs[-1]
            seen.append((run.worker is not None, run.thread is not None))
            return real_generate(*args, **kwargs)
        self.provider.generate = generate
        translation_ui.translate_missing(None, ["zxzx"])
        self.assertEqual(seen, [(True, True)])
        runs = list(translation_ui._active_runs)
        self.wait_until_idle()
        for run in runs:   # 後片付けが済んだら手放す
            self.assertIsNone(run.worker)
            self.assertIsNone(run.thread)

    def test_main_window_waits_for_translation_when_closing(self):
        from ui.main_window import MainWindow
        window = MainWindow.__new__(MainWindow)
        window.tag_cleansing_view = mock.Mock(ai_view=None)
        window.save_controller = mock.Mock(running=False)
        window.dataset_view = mock.Mock(_load_thread=None)
        window.update_controller = mock.Mock(running=True)          # 更新の確認・ダウンロード中も待つ（v0.14.5）
        self.assertTrue(MainWindow._background_work_running(window))
        window.update_controller = mock.Mock(running=False)
        self.assertFalse(MainWindow._background_work_running(window))
        dummy = object()
        translation_ui._active_runs.append(dummy)
        self.addCleanup(lambda: dummy in translation_ui._active_runs and translation_ui._active_runs.remove(dummy))
        self.assertTrue(MainWindow._background_work_running(window))

    def test_request_cancel_stops_google_between_requests(self):
        self.enable_google(free_chars=10_000_000)
        keys = [f"tag{i}" for i in range(250)]
        real = self.translator.translate_func
        calls = []

        def func(texts, key):
            calls.append(len(texts))
            if len(calls) == 1:
                translation_ui.request_cancel()      # 1 回目の通信中に［中止］（終了時の中止と同じ経路）
            return real(texts, key)
        self.translator.translate_func = func
        self.assertTrue(translation_ui.translate_missing(None, keys))
        self.assertEqual(calls, [100])                # 残りの 150 件は送らない
        self.assertEqual(len([k for k in keys if self.translator.lookup(k)[0]]), 100)   # 訳せた分は残る
        self.wait_until_idle()

    def test_error_midway_keeps_the_translated_part(self):
        from core.tag_translation import AI_BATCH_SIZE
        self.enable_ai()
        keys = [f"t{i}" for i in range(AI_BATCH_SIZE * 2)]
        real_generate = self.provider.generate

        def generate(system, user, image=None, schema=None):
            if self.provider.calls:
                from core.ai_assist.llm.base import LLMError
                raise LLMError("2 回目で失敗")
            return real_generate(system, user, image, schema)
        self.provider.generate = generate
        self.assertTrue(translation_ui.translate_missing(None, keys))
        self.assertIn("2 回目で失敗", self.infos[-1])                     # 翻訳できませんでした（critical）
        self.assertIn(str(AI_BATCH_SIZE), self.infos[-1])               # 止まるまでに訳した件数
        self.assertEqual(len([k for k in keys if self.translator.lookup(k)[0]]), AI_BATCH_SIZE)
        self.assertEqual(set(self.save_threads), {self.main_thread})
        self.wait_until_idle()

    def test_unexpected_error_is_shown_not_raised(self):
        self.enable_ai()
        self.provider.generate = mock.Mock(side_effect=unexpected_error)
        with self.assertLogs("core.tag_translation", level="ERROR"):
            self.assertFalse(translation_ui.translate_missing(None, ["zxzx"]))
        self.assertIn("想定外", self.infos[-1])
        self.wait_until_idle()

    def test_failed_run_does_not_keep_the_callers(self):
        # #40: 例外を run.outcome に持ったまま投げ直すと、run・ダイアログ・呼び出し元の部品が循環に残った
        def fail(_cancelled, _progress):
            raise RuntimeError("失敗")

        def run_and_ignore():
            try:
                translation_ui.run_with_progress(None, "x", 1, fail)
            except RuntimeError:
                pass
            self.wait_until_idle()
        self.assertTrue(caller_is_released_without_gc(run_and_ignore))

        self.enable_ai()
        self.provider.generate = mock.Mock(side_effect=unexpected_error)

        def translate():
            with self.assertLogs("core.tag_translation", level="ERROR"):
                translation_ui.translate_missing(None, ["zxzx"])
            self.wait_until_idle()
        self.assertTrue(caller_is_released_without_gc(translate))
        self.assertIn("想定外", self.infos[-1])   # エラーの表示は今までどおり

    def test_save_failure_is_reported(self):
        self.enable_ai()
        def disk_full(*_args):
            raise OSError("disk full")   # 毎回新しい例外を作る（unexpected_error と同じ理由。#41）

        with mock.patch.object(TranslationStore, "save", side_effect=disk_full):
            with self.assertLogs("ui.widgets.translation_ui", level="WARNING"):
                translation_ui.translate_missing(None, ["zxzx"])
        self.assertIn("disk full", self.infos[-1])
        self.wait_until_idle()


class AutomaticTranslationTest(BackgroundRunTest):
    """「自動で翻訳する」（#7）: 読み込んだあとに、ボタンを押さずに、確認を省いて訳す。"""

    def enable_auto_ai(self, used_requests=0, *, use=True, auto=True):
        TranslationSettings(enabled=use, service="ai", alert_percent=80, auto_translate=auto).to_config(self.config.config)
        if used_requests:
            self.ai_service.tracker.record(None, used_requests)

    def test_does_nothing_unless_both_settings_are_on(self):
        for use, auto in ((False, False), (True, False), (False, True)):
            self.enable_auto_ai(use=use, auto=auto)
            self.assertFalse(translation_ui.translate_automatically(None, ["zxzx"]))
        self.assertEqual(self.provider.calls, [])
        self.assertEqual((self.dialogs, self.infos, self.warnings), ([], [], []))    # 画面も出さない

    def test_translates_without_asking_when_below_the_limit(self):
        self.enable_auto_ai(used_requests=3)
        self.assertTrue(translation_ui.translate_automatically(None, ["hat", "smile", "zxzx", "my_memo"]))
        self.assertEqual([tags for tags, _ in self.provider.calls], [["zxzx", "my memo"]])      # 訳のないタグだけ
        self.assertEqual(self.translator.lookup("zxzx")[0], "AI:zxzx")
        self.assertEqual(self.dialogs, [])                       # 件数の確認は出さない
        self.assertEqual(self.warnings, [])                      # 4 / 10 回。アラートの割合より下
        self.wait_until_idle()

    def test_alerts_about_high_usage_after_translating(self):
        self.enable_auto_ai(used_requests=7)                     # 送信後 8 回 / 10 回 = 80%
        self.assertTrue(translation_ui.translate_automatically(None, ["zxzx"]))
        self.assertEqual(self.dialogs, [])
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("80.0", self.warnings[0])
        self.wait_until_idle()

    def test_stays_silent_when_nothing_needs_translating(self):
        self.enable_auto_ai()
        self.assertFalse(translation_ui.translate_automatically(None, ["hat", "smile"]))     # 辞書と CSV に訳がある
        self.assertFalse(translation_ui.translate_automatically(None, []))
        self.assertEqual((self.provider.calls, self.dialogs, self.infos), ([], [], []))      # 「訳のないタグはありません」も出さない
        # ボタンで押したときは、今までどおり知らせる
        self.assertFalse(translation_ui.translate_missing(None, ["hat"]))
        self.assertEqual(len(self.infos), 1)

    def test_asks_only_when_the_limit_would_be_exceeded_and_defaults_to_no(self):
        self.enable_auto_ai(used_requests=10)
        self.answer = QMessageBox.No
        self.assertFalse(translation_ui.translate_automatically(None, ["zxzx"]))
        icon, text, default = self.dialogs[-1]
        self.assertEqual((icon, default), (QMessageBox.Warning, QMessageBox.No))
        self.assertIn("上限", text)
        self.assertEqual(self.provider.calls, [])
        self.wait_until_idle()

    def test_google_also_translates_without_asking_below_the_free_tier(self):
        TranslationSettings(enabled=True, service="google", free_chars=1000, alert_percent=80,
                            auto_translate=True).to_config(self.config.config)
        with mock.patch("ui.widgets.translation_ui.get_google_api_key", return_value="KEY"):
            self.assertTrue(translation_ui.translate_automatically(None, ["zxzx", "hat"]))
            self.assertEqual(self.sent, [["zxzx"]])
            self.assertEqual(self.dialogs, [])
            self.answer = QMessageBox.No
            self.translator.store.add_usage(998)                 # 無料枠の上限に近づけると、確認が出る
            self.assertFalse(translation_ui.translate_automatically(None, ["new_tag"]))
            self.assertEqual(self.dialogs[-1][0], QMessageBox.Warning)
            self.assertEqual(self.sent, [["zxzx"]])              # 「いいえ」なら送らない
            self.answer = QMessageBox.Yes                        # 「はい」なら、今までどおり送る（無料枠は目安で、止まらない）
            self.assertTrue(translation_ui.translate_automatically(None, ["new_tag"]))
            self.assertEqual(self.sent, [["zxzx"], ["new tag"]])
        self.wait_until_idle()

    def test_a_failure_is_reported_once_and_the_button_still_asks(self):
        from core.ai_assist.llm.base import LLMError
        self.enable_auto_ai()
        with mock.patch("core.ai_assist.llm.create_provider", side_effect=LLMError("Gemini APIキーが未設定です")):
            self.assertFalse(translation_ui.translate_automatically(None, ["zxzx"]))
        self.assertEqual(len(self.infos), 1)
        self.assertIn("Gemini APIキーが未設定です", self.infos[-1])
        self.wait_until_idle()


class TagCheckTableTest(TranslationUITestBase):
    def test_translation_column_and_edit_saves_to_dictionary(self):
        from core.dataset import DatasetModel
        from core.tag_cleaner import TagCleaner
        from core.undo_stack import UndoStack
        from ui.views.tag_check_view import TagCheckView

        data = self.tmp / "data"
        data.mkdir()
        (data / "a.png").write_bytes(DUMMY_IMAGE_BYTES)
        (data / "a.txt").write_text("hat, smile, zxzx", encoding="utf-8")
        dataset = DatasetModel(str(data))
        cleaner = TagCleaner(dataset)
        cleaner.update_summaries(["hat", "smile", "zxzx"])
        history = mock.Mock()
        view = TagCheckView(dataset, cleaner, UndoStack(), history, config_mgr=self.config)
        view.refresh_views()
        rows = {view.table_tags.item(r, 0).text(): view.table_tags.item(r, 1) for r in range(view.table_tags.rowCount())}
        self.assertEqual(rows["hat"].text(), "帽子（辞書）")
        self.assertEqual(rows["smile"].text(), "笑顔")
        self.assertEqual(rows["zxzx"].text(), "")
        self.assertTrue(rows["zxzx"].flags() & Qt.ItemIsEditable)
        self.assertFalse(view.table_tags.item(0, 0).flags() & Qt.ItemIsEditable)
        saved = []
        view.dictionary_saved.connect(lambda: saved.append(True))
        rows["zxzx"].setText("作業メモ")  # 手で入力
        APP.processEvents()
        data_json = json.loads(self.dictionary_path.read_text(encoding="utf-8"))
        self.assertEqual(data_json["translations"]["zxzx"], "作業メモ")
        self.assertEqual(saved, [True])
        # 削除用サブタブの表にも訳が出る
        view.remove_tab.refresh()
        remove_rows = {view.remove_tab.table.item(r, 0).data(Qt.UserRole): view.remove_tab.table.item(r, 1).text()
                       for r in range(view.remove_tab.table.rowCount())}
        self.assertEqual(remove_rows.get("zxzx"), "作業メモ")


class NewDatasetTest(TranslationUITestBase):
    def test_tab2_shows_the_new_dataset_after_loading(self):
        """別のデータを読み込んでタブ2を開くと、右側（画像・編集欄）も新しいデータになる。"""
        from core.dataset import DatasetModel
        from core.tag_cleaner import TagCleaner
        from core.undo_stack import UndoStack
        from ui.dataset_events import Change, DatasetChange
        from ui.views.tag_check_view import TagCheckView

        def make(name, captions):
            folder = self.tmp / name
            folder.mkdir()
            for stem, caption in captions.items():
                (folder / f"{stem}.png").write_bytes(DUMMY_IMAGE_BYTES)
                (folder / f"{stem}.txt").write_text(caption, encoding="utf-8")
            return folder

        old, new = make("old", {"old1": "hat, a"}), make("new", {"new1": "hat, b", "new2": "hat, c"})
        dataset = DatasetModel(str(old))
        cleaner = TagCleaner(dataset)
        cleaner.update_summaries(["hat"])
        view = TagCheckView(dataset, cleaner, UndoStack(), mock.Mock(), config_mgr=self.config)
        view.refresh_views()
        view._on_image_selected(dataset.items[0])
        view.remove_tab._targets = ["a"]
        self.assertEqual([c.item.filename for c in view.thumb_grid.cards], ["old1.png"])

        dataset.load(str(new))  # 同じタグ hat が同じ1行目に来る
        cleaner.update_summaries(["hat"])
        view.apply_dataset_change(DatasetChange(Change.LOADED | Change.TAGS))
        self.assertEqual([c.item.filename for c in view.thumb_grid.cards], ["new1.png", "new2.png"])
        # 編集対象も新しいデータの画像（タグを選ぶと先頭の画像が選ばれる。前のデータの画像は残らない）
        self.assertEqual(view.current_item.filename, "new1.png")
        self.assertEqual(view.txt_item_caption.toPlainText(), "hat, b")
        self.assertEqual(view.remove_tab._targets, [])


class DictionaryEditorTest(TranslationUITestBase):
    def test_edit_and_auto_fill_then_save(self):
        from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
        self.enable_google()
        dialog = DictionaryEditorDialog(str(self.dictionary_path), ["hat", "smile", "hinagishi nozomi", "zxzx"])
        cells = {dialog.table.item(r, 0).text(): r for r in range(dialog.table.rowCount())}
        self.assertEqual(dialog.table.item(cells["hat"], 1).text(), "帽子（辞書）")
        dialog.table.item(cells["hinagishi nozomi"], 1).setText("雛岸のぞみ")  # 手で入力した行は Google で上書きしない
        dialog._auto_translate()
        self.assertEqual(self.sent, [["hinagishi nozomi", "zxzx"]])
        self.assertEqual(dialog.table.item(cells["zxzx"], 1).text(), "G:zxzx")
        self.assertEqual(dialog.table.item(cells["hinagishi nozomi"], 1).text(), "雛岸のぞみ")
        dialog._save()
        saved = json.loads(self.dictionary_path.read_text(encoding="utf-8"))
        # 手で直した訳は translations、自動翻訳の訳は machine_translations に分けて入れる。
        # 手で直したタグの自動翻訳の訳（G:hinagishi nozomi）は残さない
        self.assertEqual(saved["translations"], {"hat": "帽子（辞書）", "hinagishi nozomi": "雛岸のぞみ"})
        self.assertEqual(saved["machine_translations"], {"zxzx": "G:zxzx"})

    def test_save_keeps_machine_translations_written_while_open(self):
        from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
        self.translator.store.cache["zxzx"] = "Z訳"
        self.translator.save_machine_translations()
        dialog = DictionaryEditorDialog(str(self.dictionary_path), ["hat", "zxzx"])
        # 開いている間に、ほかの画面の自動翻訳が辞書ファイルに書いた
        self.translator.store.cache["other tag"] = "別の訳"
        self.translator.save_machine_translations()
        cells = {dialog.table.item(r, 0).text(): r for r in range(dialog.table.rowCount())}
        dialog.table.item(cells["zxzx"], 1).setText("")  # このダイアログで空にした訳は戻さない
        dialog.table.item(cells["hat"], 1).setText("帽子")
        dialog._save()
        saved = json.loads(self.dictionary_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["translations"], {"hat": "帽子"})
        self.assertEqual(saved["machine_translations"], {"other tag": "別の訳"})
        self.assertNotIn("zxzx", self.translator.store.cache)


class MachineTranslationColorTest(TranslationUITestBase):
    def test_machine_translations_are_colored_and_hand_edits_are_not(self):
        self.translator.store.cache["zxzx"] = "自動"
        self.translator.save_machine_translations()
        tables = translation_ui.dictionary_translations()
        machine = translation_ui.translation_item("zxzx", tables)
        self.assertEqual(machine.text(), "自動")
        self.assertEqual(machine.foreground().color().name(), translation_ui.MACHINE_TRANSLATION_COLOR)
        self.assertTrue(machine.font().italic())
        for tag in ("hat", "smile"):  # 辞書（手）と CSV の訳は通常の色
            item = translation_ui.translation_item(tag, tables)
            self.assertNotEqual(item.foreground().color().name(), translation_ui.MACHINE_TRANSLATION_COLOR)
            self.assertFalse(item.font().italic())
        # 手で直すと通常の色になる
        self.assertTrue(translation_ui.save_translation(None, "zxzx", "確かめた訳"))
        edited = translation_ui.translation_item("zxzx", translation_ui.dictionary_translations())
        self.assertEqual(edited.text(), "確かめた訳")
        self.assertFalse(edited.font().italic())


class SettingsWidgetTest(TranslationUITestBase):
    def test_load_apply_and_usage_display(self):
        from ui.views.translation_settings import TranslationSettingsWidget
        self.translator.store.add_usage(450)
        self.ai_service.tracker.record(None, 9)
        with mock.patch("ui.views.translation_settings.get_google_api_key", return_value=""),                 mock.patch("ui.views.translation_settings.set_google_api_key") as set_key:
            TranslationSettings(enabled=False, service="ai", free_chars=1000, alert_percent=80).to_config(self.config.config)
            widget = TranslationSettingsWidget()
            widget.load(self.config.config)
            # AI: 今日の回数 / 1日あたりの上限
            self.assertIn("9 / 10", widget.usage_label.text())
            self.assertIn("⚠", widget.usage_label.text())  # 90% ≥ 80%
            self.assertIn("gemini-test", widget.ai_model_label.text())
            self.assertFalse(widget.ai_group.isHidden())
            self.assertTrue(widget.google_group.isHidden())
            # Google翻訳: 今月の文字数 / 無料枠
            widget.service.setCurrentIndex(widget.service.findData("google"))
            self.assertIn("45.0", widget.usage_label.text())
            self.assertNotIn("⚠", widget.usage_label.text())
            self.assertTrue(widget.ai_group.isHidden())
            widget.enabled.setChecked(True)
            widget.api_key.setText("NEWKEY")
            self.assertEqual(widget.apply(self.config.config), "")
        set_key.assert_called_once_with("NEWKEY")
        self.assertEqual(TranslationSettings.from_config(self.config.config),
                         TranslationSettings(enabled=True, service="google", free_chars=1000, alert_percent=80))

    def test_auto_translate_check_is_saved_and_works_only_with_the_use_check(self):
        from ui.views.translation_settings import TranslationSettingsWidget
        changes = CallRecorder()   # lambda で widget を持たない（#23）
        with mock.patch("ui.views.translation_settings.get_google_api_key", return_value=""):
            widget = TranslationSettingsWidget()
            widget.settings_changed.connect(changes)
            TranslationSettings(enabled=False, auto_translate=True).to_config(self.config.config)
            widget.load(self.config.config)
            self.assertEqual(len(changes.calls), 0)              # 読み込みでは「変えた」にならない
            self.assertTrue(widget.auto_translate.isChecked())   # 値は残す
            self.assertFalse(widget.auto_translate.isEnabled())  # 「自動翻訳を使う」がオフの間は押せない
            widget.enabled.setChecked(True)
            self.assertTrue(widget.auto_translate.isEnabled())
            self.assertEqual(len(changes.calls), 1)
            widget.auto_translate.setChecked(False)
            self.assertEqual(len(changes.calls), 2)              # 変えたらすぐ保存の合図が出る
            self.assertEqual(widget.apply(self.config.config), "")
        saved = TranslationSettings.from_config(self.config.config)
        self.assertEqual((saved.enabled, saved.auto_translate), (True, False))

    def test_ai_without_daily_limit_shows_count_only(self):
        from ui.views.translation_settings import TranslationSettingsWidget
        self.ai_service.settings.rpd_limit = 0
        with mock.patch("ui.views.translation_settings.get_google_api_key", return_value=""):
            widget = TranslationSettingsWidget()
            widget.load(self.config.config)
        self.assertIn("未設定", widget.usage_label.text())


class ImmediateSaveTest(TempDirTestCase):
    """自動翻訳のオン/オフは、変えたらすぐ保存し、タブ2のボタンにすぐ反映する（保存し忘れでボタンが押せない問題）。"""

    def test_checking_enable_saves_config_and_enables_tab2_and_tab4_buttons(self):
        from ui.main_window import MainWindow
        with mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json"),                 mock.patch("ui.views.translation_settings.get_google_api_key", return_value=""):
            config = ConfigManager(self.tmp / "config.json")
            window = MainWindow(config)
            self.addCleanup(translation_ui.set_translator, None)
            self.addCleanup(translation_ui.set_ai_service, None)
            widget = window.settings_view.translation_settings_tab
            widget.load(config.config)  # 読み込みでは保存しない
            self.assertNotIn("tag_translation", json.loads((self.tmp / "config.json").read_text(encoding="utf-8")))
            self.assertFalse(window.tag_check_view.btn_auto_translate.isEnabled())
            self.assertFalse(window.tag_manager_view.editor_view.btn_auto_translate.isEnabled())
            widget.enabled.setChecked(True)  # ［設定を保存］は押さない
        saved = json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["tag_translation"]["enabled"], True)
        self.assertEqual(saved["tag_translation"]["service"], "ai")
        self.assertTrue(window.tag_check_view.btn_auto_translate.isEnabled())
        self.assertTrue(window.tag_check_view.remove_tab.translate_button.isEnabled())
        self.assertTrue(window.tag_manager_view.editor_view.btn_auto_translate.isEnabled())     # タブ4（#6）


class AutoTranslateWhenTab2OpensTest(TempDirTestCase):
    """「自動で翻訳する」（#7）: データセットを読み込んだあと、タブ2を最初に開いたときに 1 回だけ訳す。"""

    def setUp(self):
        super().setUp()
        from ui.main_window import MainWindow
        patcher = mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.data = self.tmp / "data"
        self.data.mkdir()
        for name, caption in {"a": "1girl, zxzx, Long_Hair", "b": "1girl, zxzx, hat, long hair"}.items():
            (self.data / f"{name}.png").write_bytes(DUMMY_IMAGE_BYTES)
            (self.data / f"{name}.txt").write_text(caption, encoding="utf-8")
        self.config = ConfigManager(self.tmp / "config.json")
        self.config.always_delete_tags = []
        self.config.check_before_delete_tags = []
        self.window = MainWindow(self.config)
        self.addCleanup(translation_ui.set_translator, None)
        self.addCleanup(translation_ui.set_ai_service, None)
        self.addCleanup(setattr, self, "window", None)
        self.translate = CallRecorder(return_value=False)
        patcher = mock.patch("ui.widgets.translation_ui.translate_missing", self.translate)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.changes = CallRecorder()
        self.window.events.changed.connect(self.changes)

    def turn_on(self, use=True, auto=True):
        TranslationSettings(enabled=use, auto_translate=auto).to_config(self.config.config)

    def load(self):
        self.window.dataset.load(str(self.data))
        self.window._on_folder_loaded(str(self.data))     # 読み込みの終わり: 自動整理 → タブ2へ
        APP.processEvents()                              # 表示してから動く（イベントループに戻ったあと）

    def go_to(self, widget):
        self.window.tabs.setCurrentWidget(widget)
        APP.processEvents()

    def sent_tags(self):
        return [call[0][1] for call in self.translate.calls]

    def test_translates_the_dataset_tags_once_when_tab2_opens_after_loading(self):
        self.turn_on()
        self.assertEqual(self.translate.calls, [])            # 読み込む前は何もしない
        self.load()
        self.assertEqual(len(self.translate.calls), 1)
        self.assertTrue(self.translate.calls[0][1]["automatic"])
        # データセット全体のタグを、重複なく（表記の違いは別々のまま。訳のないものを選ぶのは翻訳側）
        self.assertEqual(sorted(self.sent_tags()[0]), sorted({"1girl", "zxzx", "Long_Hair", "hat", "long hair"}))
        self.assertIs(self.window.tabs.currentWidget(), self.window.tag_check_view)

    def test_opening_tab2_again_does_not_translate_again_but_a_reload_does(self):
        self.turn_on()
        self.load()
        self.go_to(self.window.settings_view)
        self.go_to(self.window.tag_check_view)
        self.go_to(self.window.tag_manager_view)
        self.go_to(self.window.tag_check_view)
        self.assertEqual(len(self.translate.calls), 1)
        self.go_to(self.window.dataset_view)
        self.load()                                           # 読み込み直し
        self.assertEqual(len(self.translate.calls), 2)

    def test_does_nothing_unless_both_settings_are_on(self):
        for use, auto in ((False, False), (True, False), (False, True)):
            self.turn_on(use, auto)
            self.go_to(self.window.dataset_view)
            self.load()
        self.assertEqual(self.translate.calls, [])

    def test_setting_turned_on_after_the_first_opening_waits_for_the_next_load(self):
        self.turn_on(use=True, auto=False)
        self.load()
        self.turn_on()
        self.go_to(self.window.settings_view)
        self.go_to(self.window.tag_check_view)
        self.assertEqual(self.translate.calls, [])            # 1 回の読み込みにつき 1 回（初めて開いたときに済んでいる）
        self.go_to(self.window.dataset_view)
        self.load()
        self.assertEqual(len(self.translate.calls), 1)

    def test_without_auto_clean_it_waits_until_tab2_is_opened(self):
        self.turn_on()
        self.config.ui_settings["auto_clean_on_load"] = False
        self.load()
        self.assertEqual(self.translate.calls, [])
        self.assertIsNot(self.window.tabs.currentWidget(), self.window.tag_check_view)
        self.go_to(self.window.tag_check_view)
        self.assertEqual(len(self.translate.calls), 1)

    def test_tabs_are_told_when_translations_were_added(self):
        self.turn_on()
        self.translate.return_value = True
        self.load()
        self.assertTrue(any(call[0][0].has(Change.DICTIONARY) for call in self.changes.calls))

    def test_no_notice_when_nothing_was_translated(self):
        self.turn_on()
        self.load()
        self.assertFalse(any(call[0][0].has(Change.DICTIONARY) for call in self.changes.calls))


if __name__ == "__main__":
    unittest.main()
