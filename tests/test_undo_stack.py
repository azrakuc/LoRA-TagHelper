"""Tests for core.undo_stack (Issue #2: Undo split out of BackupManager)."""

from tests.helpers import TempDirTestCase
from core.dataset import DatasetModel
from core.undo_stack import DEFAULT_MAX_UNDO_DEPTH, UndoStack


class UndoStackTest(TempDirTestCase):
    def dataset(self, caption="a"):
        return DatasetModel(str(self.make_dataset_folder({"1.png": caption})))

    def test_push_and_undo(self):
        dataset = self.dataset()
        stack = UndoStack()
        self.assertFalse(stack.can_undo)
        self.assertFalse(stack.undo(dataset))
        stack.push(dataset)
        dataset.items[0].current_tags = ["b"]
        self.assertTrue(stack.can_undo)
        self.assertTrue(stack.undo(dataset))
        self.assertEqual(dataset.items[0].current_tags, ["a"])
        self.assertFalse(stack.can_undo)

    def test_depth_is_limited_to_30(self):
        self.assertEqual(DEFAULT_MAX_UNDO_DEPTH, 30)
        dataset = self.dataset("0")
        stack = UndoStack()
        for value in range(1, 36):
            stack.push(dataset)
            dataset.items[0].current_tags = [str(value)]
        self.assertEqual(stack.depth, 30)
        undo_count = 0
        while stack.undo(dataset):
            undo_count += 1
        self.assertEqual(undo_count, 30)
        # The oldest 5 states were discarded.
        self.assertEqual(dataset.items[0].current_tags, ["5"])

    def test_clear(self):
        dataset = self.dataset()
        stack = UndoStack()
        stack.push(dataset)
        stack.clear()
        self.assertFalse(stack.can_undo)

    def test_record_pushes_only_when_dataset_changes(self):
        dataset = self.dataset()
        stack = UndoStack()
        with stack.record(dataset) as record:
            pass
        self.assertFalse(record.changed)
        self.assertFalse(stack.can_undo)

        with stack.record(dataset) as record:
            dataset.items[0].current_tags = ["a"]  # same content -> not a change
        self.assertFalse(record.changed)
        self.assertFalse(stack.can_undo)

        with stack.record(dataset) as record:
            dataset.items[0].current_tags.append("b")
        self.assertTrue(record.changed)
        self.assertEqual(stack.depth, 1)
        stack.undo(dataset)
        self.assertEqual(dataset.items[0].current_tags, ["a"])

    def test_record_tracks_checked_state(self):
        dataset = self.dataset()
        stack = UndoStack()
        with stack.record(dataset):
            dataset.items[0].is_checked = True
        self.assertTrue(stack.can_undo)
        stack.undo(dataset)
        self.assertFalse(dataset.items[0].is_checked)

    def test_record_keeps_partial_change_when_block_raises(self):
        dataset = self.dataset()
        stack = UndoStack()
        with self.assertRaises(RuntimeError):
            with stack.record(dataset):
                dataset.items[0].current_tags = ["changed"]
                raise RuntimeError("boom")
        self.assertTrue(stack.can_undo)
        stack.undo(dataset)
        self.assertEqual(dataset.items[0].current_tags, ["a"])

    def test_push_once_groups_one_editing_session(self):
        dataset = self.dataset()
        item = dataset.items[0]
        stack = UndoStack()
        session = object()
        for text in ("a,", "a, b", "a, bc"):
            stack.push_once(dataset, session)
            item.current_tags = [t.strip() for t in text.split(",") if t.strip()]
        self.assertEqual(stack.depth, 1)
        stack.undo(dataset)
        self.assertEqual(item.current_tags, ["a"])

    def test_push_once_starts_new_step_after_other_undo_operations(self):
        dataset = self.dataset()
        item = dataset.items[0]
        stack = UndoStack()
        session = object()
        self.assertTrue(stack.push_once(dataset, session))
        item.current_tags = ["a", "b"]
        # Another operation in between -> the same session pushes again.
        with stack.record(dataset):
            item.current_tags = ["a", "b", "c"]
        self.assertTrue(stack.push_once(dataset, session))
        item.current_tags = ["a", "b", "c", "d"]
        self.assertEqual(stack.depth, 3)
        # Undo, then editing again in the same session also starts a new step.
        stack.undo(dataset)
        self.assertTrue(stack.push_once(dataset, session))
        self.assertFalse(stack.push_once(dataset, session))
        # A different session (another selected image) always pushes.
        self.assertTrue(stack.push_once(dataset, object()))
