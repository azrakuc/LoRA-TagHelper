"""Tests for ui.dataset_events (Issue #3). Skipped when PySide6 is unavailable."""

import os
import unittest

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])
    from ui.dataset_events import Change, DatasetChange, DatasetEvents


class _View:
    def __init__(self, name):
        self.name = name
        self.applied = []
        self.activated = 0

    def apply_dataset_change(self, change):
        self.applied.append(change)


class _ActivatableView(_View):
    def activate(self):
        self.activated += 1


class _CurrentView:
    """表示中の画面（テストで切り替える）。DatasetEvents の is_active に渡す。

    lambda で ``self.current`` を読むと、lambda がテスト自身を持ち、テストは events を持つので、
    循環参照になる（#41）。この入れ物だけを渡す。
    """

    def __init__(self):
        self.view = None

    def __call__(self, view) -> bool:
        return view is self.view


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class DatasetEventsTest(unittest.TestCase):
    @property
    def current(self):
        return self._current.view

    @current.setter
    def current(self, view):
        self._current.view = view

    def setUp(self):
        self._current = _CurrentView()
        self.events = DatasetEvents(is_active=self._current)
        self.a, self.b = _View("a"), _ActivatableView("b")
        self.events.register(self.a)
        self.events.register(self.b)
        self.emitted = []
        self.events.changed.connect(self.emitted.append)

    def test_active_view_gets_change_immediately_others_wait(self):
        self.current = self.a
        self.events.notify(Change.TAGS, source="x")
        self.assertEqual([c.kinds for c in self.a.applied], [Change.TAGS])
        self.assertEqual(self.b.applied, [])
        self.assertTrue(self.events.has_pending(self.b))
        self.assertEqual(len(self.emitted), 1)

    def test_pending_changes_are_merged_and_applied_once_on_activate(self):
        self.events.notify(Change.TAGS, source="x")
        self.events.notify(Change.SAVED, clear_copy=True, all_saved=False)
        self.events.notify(Change.TAGS, source="x")
        self.current = self.b
        self.events.activate(self.b)
        self.assertEqual(len(self.b.applied), 1)
        change = self.b.applied[0]
        self.assertEqual(change.kinds, Change.TAGS | Change.SAVED)
        self.assertIsNone(change.source)          # different sources -> refresh fully
        self.assertTrue(change.clear_copy)
        self.assertFalse(change.all_saved)
        self.assertEqual(self.b.activated, 1)
        self.assertFalse(self.events.has_pending(self.b))
        # Showing again without new changes only calls activate().
        self.events.activate(self.b)
        self.assertEqual(len(self.b.applied), 1)
        self.assertEqual(self.b.activated, 2)

    def test_activate_ignores_unregistered_views(self):
        stranger = _ActivatableView("stranger")
        self.events.activate(stranger)
        self.assertEqual(stranger.activated, 0)

    def test_register_requires_handler(self):
        with self.assertRaises(TypeError):
            self.events.register(object())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class DatasetChangeTest(unittest.TestCase):
    def test_only_tags_from(self):
        view = object()
        self.assertTrue(DatasetChange(Change.TAGS, source=view).only_tags_from(view))
        self.assertFalse(DatasetChange(Change.TAGS, source=object()).only_tags_from(view))
        self.assertFalse(DatasetChange(Change.TAGS | Change.SAVED, source=view).only_tags_from(view))

    def test_merge_keeps_same_source(self):
        view = object()
        merged = DatasetChange(Change.TAGS, source=view).merged(DatasetChange(Change.TAGS, source=view))
        self.assertTrue(merged.only_tags_from(view))
        self.assertTrue(merged.has(Change.TAGS))
        self.assertFalse(merged.has(Change.LOADED))


if __name__ == "__main__":
    unittest.main()
