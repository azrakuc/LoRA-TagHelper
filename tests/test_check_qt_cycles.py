"""tools/check_qt_cycles.py（テストのあとに Qt のオブジェクトが循環参照に残っていないかの確認）のテスト（#41）。"""

import os
import unittest
import weakref

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QObject

    from tools.check_qt_cycles import check, qt_objects_left_in_cycles


def make_cyclic_qobject():
    """自分自身を属性に持つ QObject（参照カウントでは消えず、GC でしか消えない）。"""
    obj = QObject()
    obj.myself = obj
    return weakref.ref(obj)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class CheckQtCyclesTest(unittest.TestCase):
    def test_counts_qt_objects_in_cycles_and_then_frees_them(self):
        qt_objects_left_in_cycles()
        ref = make_cyclic_qobject()
        self.assertIsNotNone(ref())
        self.assertEqual(qt_objects_left_in_cycles(), {"QObject": 1})
        self.assertIsNone(ref())                       # 数えたあと、実際に回収する
        self.assertEqual(qt_objects_left_in_cycles(), {})

    def test_reports_only_the_test_classes_that_leave_cycles(self):
        class Leaks(unittest.TestCase):
            def test_leak(self):
                make_cyclic_qobject()

        class Clean(unittest.TestCase):
            def test_clean(self):
                QObject()

        class Fails(unittest.TestCase):
            def test_fail(self):
                self.fail("失敗")

        loader = unittest.defaultTestLoader
        suite = unittest.TestSuite([loader.loadTestsFromTestCase(cls) for cls in (Leaks, Clean, Fails)])
        leaks, failures = check(suite)
        self.assertEqual([(name.rsplit(".", 1)[-1], counts) for name, counts in leaks], [("Leaks", {"QObject": 1})])
        self.assertEqual([name.rsplit(".", 1)[-1] for name in failures], ["Fails"])


if __name__ == "__main__":
    unittest.main()
