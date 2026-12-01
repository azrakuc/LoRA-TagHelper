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


class UndoStackDiffTest(TempDirTestCase):
    """v0.15 stage 4: only changed images are stored, and Redo."""

    def dataset(self):
        return DatasetModel(str(self.make_dataset_folder({"1.png": "a", "2.png": "b", "3.png": "c"})))

    def tags(self, dataset):
        return [item.current_tags for item in dataset.items]

    def test_record_stores_only_changed_images(self):
        dataset = self.dataset()
        stack = UndoStack()
        with stack.record(dataset):
            dataset.items[1].current_tags = ["x"]
        step = stack._undo_steps[-1]
        self.assertEqual([item for item, _state in step], [dataset.items[1]])

    def test_record_with_items_compares_only_those_images(self):
        dataset = self.dataset()
        stack = UndoStack()
        with stack.record(dataset, [dataset.items[0]]) as record:
            dataset.items[2].current_tags = ["outside"]  # not passed -> not recorded
        self.assertFalse(record.changed)
        self.assertFalse(stack.can_undo)

        with stack.record(dataset, [dataset.items[0]]) as record:
            dataset.items[0].current_tags = ["x"]
        self.assertTrue(record.changed)
        stack.undo(dataset)
        self.assertEqual(self.tags(dataset), [["a"], ["b"], ["outside"]])

    def test_undo_keeps_changes_made_outside_the_step(self):
        dataset = self.dataset()
        stack = UndoStack()
        with stack.record(dataset):
            dataset.items[0].current_tags = ["x"]
        dataset.items[1].is_checked = True  # not recorded
        stack.undo(dataset)
        self.assertEqual(dataset.items[0].current_tags, ["a"])
        self.assertTrue(dataset.items[1].is_checked)

    def test_undo_redo_round_trip(self):
        dataset = self.dataset()
        stack = UndoStack()
        self.assertFalse(stack.can_redo)
        self.assertFalse(stack.redo(dataset))
        with stack.record(dataset):
            dataset.items[0].current_tags = ["x"]
        with stack.record(dataset):
            dataset.items[1].current_tags = ["y"]
            dataset.items[1].is_checked = True

        self.assertTrue(stack.undo(dataset))
        self.assertEqual(self.tags(dataset), [["x"], ["b"], ["c"]])
        self.assertFalse(dataset.items[1].is_checked)
        self.assertTrue(stack.undo(dataset))
        self.assertEqual(self.tags(dataset), [["a"], ["b"], ["c"]])
        self.assertEqual((stack.depth, stack.redo_depth), (0, 2))

        self.assertTrue(stack.redo(dataset))
        self.assertEqual(self.tags(dataset), [["x"], ["b"], ["c"]])
        self.assertTrue(stack.redo(dataset))
        self.assertEqual(self.tags(dataset), [["x"], ["y"], ["c"]])
        self.assertTrue(dataset.items[1].is_checked)
        self.assertFalse(stack.redo(dataset))
        self.assertEqual((stack.depth, stack.redo_depth), (2, 0))

        # Undo after Redo goes back again.
        self.assertTrue(stack.undo(dataset))
        self.assertEqual(self.tags(dataset), [["x"], ["b"], ["c"]])

    def test_new_step_clears_redo(self):
        dataset = self.dataset()
        stack = UndoStack()
        with stack.record(dataset):
            dataset.items[0].current_tags = ["x"]
        stack.undo(dataset)
        self.assertTrue(stack.can_redo)
        with stack.record(dataset):  # no change -> Redo is kept
            pass
        self.assertTrue(stack.can_redo)
        with stack.record(dataset):
            dataset.items[2].current_tags = ["z"]
        self.assertFalse(stack.can_redo)
        stack.undo(dataset)
        self.assertTrue(stack.can_redo)
        stack.push_once(dataset, object(), [dataset.items[0]])
        self.assertFalse(stack.can_redo)

    def test_redo_depth_is_limited(self):
        dataset = self.dataset()
        stack = UndoStack(max_depth=3)
        for value in range(5):
            with stack.record(dataset):
                dataset.items[0].current_tags = [str(value)]
        self.assertEqual(stack.depth, 3)
        while stack.undo(dataset):
            pass
        self.assertEqual(stack.redo_depth, 3)
        self.assertEqual(dataset.items[0].current_tags, ["1"])
        while stack.redo(dataset):
            pass
        self.assertEqual(dataset.items[0].current_tags, ["4"])

    def test_clear_removes_redo(self):
        dataset = self.dataset()
        stack = UndoStack()
        with stack.record(dataset):
            dataset.items[0].current_tags = ["x"]
        stack.undo(dataset)
        stack.clear()
        self.assertFalse(stack.can_undo)
        self.assertFalse(stack.can_redo)

    def test_push_once_with_items_stores_only_those_images(self):
        dataset = self.dataset()
        item = dataset.items[1]
        stack = UndoStack()
        session = object()
        self.assertTrue(stack.push_once(dataset, session, [item]))
        item.current_tags = ["b", "x"]
        self.assertFalse(stack.push_once(dataset, session, [item]))
        item.current_tags = ["b", "x", "y"]
        self.assertEqual([i for i, _state in stack._undo_steps[-1]], [item])
        stack.undo(dataset)
        self.assertEqual(self.tags(dataset), [["a"], ["b"], ["c"]])
        stack.redo(dataset)
        self.assertEqual(item.current_tags, ["b", "x", "y"])
        # Redo bumps the version, so the same session starts a new step.
        self.assertTrue(stack.push_once(dataset, session, [item]))

    def test_record_with_empty_items_pushes_nothing(self):
        dataset = self.dataset()
        stack = UndoStack()
        with stack.record(dataset, []) as record:
            pass
        self.assertFalse(record.changed)
        stack.push(dataset, [])
        self.assertFalse(stack.can_undo)

    def test_undo_and_redo_do_not_share_lists_with_the_image(self):
        dataset = self.dataset()
        item = dataset.items[0]
        stack = UndoStack()
        with stack.record(dataset):
            item.current_tags.append("x")
        stack.undo(dataset)
        item.current_tags.append("edited in place")   # must not leak into the Redo state
        item.deleted_tags.append("y")
        stack.redo(dataset)
        self.assertEqual(item.current_tags, ["a", "x"])
        self.assertEqual(item.deleted_tags, [])
        item.current_tags.append("again")              # must not leak into the Undo state
        stack.undo(dataset)
        self.assertEqual(item.current_tags, ["a", "edited in place"])
        self.assertEqual(item.deleted_tags, ["y"])
