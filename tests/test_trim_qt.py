"""tools/trim_qt.py（.venv の PySide6 から使わない Qt のファイルを消す、Issue #42）のテスト。

本物の PySide6 には触らない。仮のフォルダに、同じ名前のファイルを置いて確かめる。
"""

import contextlib
import io
import json
import unittest
from pathlib import Path

from tests.helpers import TempDirTestCase
from tools import trim_qt

KEPT = list(trim_qt.REQUIRED_FILES) + [
    "Qt6Help.dll", "QtSql.pyd", "opengl32sw.dll",       # 段階 2 で検討するもの（段階 1 では残す）
    "resources/icudtl.dat", "plugins/tls/qschannelbackend.dll",
    "lib/something.lib", "doc/readme.txt", "new_in_a_future_version.dll",   # 一覧にないものは残す
]
TRIMMED = [
    "Qt6Qml.dll", "Qt6QmlModels.dll", "Qt6Quick.dll", "Qt6QuickControls2.dll", "Qt6LabsSettings.dll",
    "Qt6LottieVectorImageGenerator.dll", "QtQml.pyd", "QtQmlFeatures.pyd", "QtQuickWidgets.pyd",
    "QtLabsStyleKit.pyd", "pyside6qml.abi3.dll", "qmllint.exe", "qmlls.exe", "svgtoqml.exe",
    "qml/QtQuick/Controls/qmldir", "plugins/qmltooling/qmldbg_tcp.dll",
    "plugins/vectorimageformats/qlottievectorimage.dll",
    "Qt6Designer.dll", "Qt6DesignerComponents.dll", "QtDesigner.pyd", "designer.exe", "plugins/designer/x.dll",
    "assistant.exe", "linguist.exe", "lupdate.exe", "lrelease.exe", "uic.exe", "rcc.exe",
    "metatypes/a.json", "include/QtCore/qglobal.h", "typesystems/t.xml", "glue/g.cpp",
    "translations/qt_ja.qm", "translations/assistant_ja.qm", "translations/designer_de.qm",
]


class TrimQtTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.package = self.tmp / "PySide6"
        for relative in KEPT + TRIMMED:
            path = self.package / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * 100)
        self.record = self.tmp / trim_qt.RECORD_NAME

    def existing(self, names):
        return [name for name in names if (self.package / name).exists()]

    def test_only_listed_files_are_removed(self):
        removed, freed, errors = trim_qt.trim(self.package)
        self.assertEqual(errors, [])
        self.assertEqual(self.existing(TRIMMED), [])
        self.assertEqual(self.existing(KEPT), KEPT)
        self.assertFalse((self.package / "qml").exists())               # フォルダごと
        self.assertTrue((self.package / "translations").is_dir())       # 翻訳のフォルダは残る
        self.assertTrue((self.package / "plugins/vectorimageformats").is_dir())
        self.assertGreater(freed, 0)
        self.assertGreater(removed, 0)

    def test_running_again_changes_nothing(self):
        trim_qt.trim(self.package)
        self.assertEqual(trim_qt.trim(self.package), (0, 0, []))
        self.assertEqual(self.existing(KEPT), KEPT)

    def test_required_files_are_never_in_the_list(self):
        for relative in trim_qt.REQUIRED_FILES:
            self.assertFalse(trim_qt.is_trimmed(relative), relative)
        self.assertTrue(trim_qt.is_trimmed("QT6QUICK.DLL"))               # 大文字・小文字は区別しない
        self.assertFalse(trim_qt.is_trimmed("sub/Qt6Quick.dll"))          # 決めたフォルダの直下だけ

    def test_record_skips_until_the_version_or_the_list_changes(self):
        message = trim_qt.run(self.package, self.record, "6.12.0")
        self.assertIn("Removed", message)
        self.assertEqual(json.loads(self.record.read_text(encoding="utf-8")),
                         {"pyside6_essentials": "6.12.0", "trim_list_version": trim_qt.TRIM_LIST_VERSION})
        (self.package / "Qt6Quick.dll").write_bytes(b"back")             # 入れ直して戻ったとしても
        self.assertIn("already", trim_qt.run(self.package, self.record, "6.12.0"))   # 同じ版なら確かめない
        self.assertTrue((self.package / "Qt6Quick.dll").exists())
        trim_qt.run(self.package, self.record, "6.12.1")                  # 版が変わったら消し直す
        self.assertFalse((self.package / "Qt6Quick.dll").exists())
        (self.package / "Qt6Quick.dll").write_bytes(b"back")
        self.record.write_text(json.dumps({"pyside6_essentials": "6.12.1", "trim_list_version": 0}),
                               encoding="utf-8")
        trim_qt.run(self.package, self.record, "6.12.1")                  # 一覧の版が変わったら消し直す
        self.assertFalse((self.package / "Qt6Quick.dll").exists())

    def test_broken_record_is_rewritten(self):
        self.record.write_text("{broken", encoding="utf-8")
        trim_qt.run(self.package, self.record, "6.12.0")
        self.assertEqual(self.existing(TRIMMED), [])
        self.assertEqual(trim_qt.read_record(self.record)["pyside6_essentials"], "6.12.0")

    def test_force_trims_even_with_a_record(self):
        trim_qt.write_record(self.record, "6.12.0")
        trim_qt.run(self.package, self.record, "6.12.0", force=True)
        self.assertEqual(self.existing(TRIMMED), [])

    def test_failures_do_not_stop_and_are_not_recorded(self):
        original_unlink = Path.unlink

        def failing_unlink(path, *args, **kwargs):
            if path.name == "designer.exe":
                raise PermissionError("in use")
            return original_unlink(path, *args, **kwargs)
        Path.unlink = failing_unlink
        try:
            message = trim_qt.run(self.package, self.record, "6.12.0")
        finally:
            Path.unlink = original_unlink
        self.assertIn("designer.exe", message)
        self.assertFalse(self.record.exists())          # 次の実行で、消し直す
        self.assertFalse((self.package / "Qt6Quick.dll").exists())       # ほかは消えている

    def test_main_always_returns_0_and_never_touches_the_real_venv(self):
        # main は、今の Python（.venv）の PySide6 を探す。テストでは本物に触らないよう、必ず差し替える
        original_locate, original_run = trim_qt.locate, trim_qt.run
        try:
            trim_qt.locate = lambda: (None, None)                    # PySide6 がない
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(trim_qt.main([]), 0)
            trim_qt.locate = lambda: (self.package, "6.12.0")

            def failing_run(*_args, **_kwargs):
                raise OSError("unexpected")
            trim_qt.run = failing_run                                # 思わぬ失敗でも止めない
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(trim_qt.main([]), 0)
            self.assertIn("unexpected", output.getvalue())
        finally:
            trim_qt.locate, trim_qt.run = original_locate, original_run


if __name__ == "__main__":
    unittest.main()
