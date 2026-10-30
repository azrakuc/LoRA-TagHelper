# -*- coding: utf-8 -*-
import json
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest

from core.tag_dictionary import build_custom_tag_dict, load_tag_dictionary


class TestSeedDictionaryBuilder(unittest.TestCase):
    def test_builder_generates_compatible_dictionary_and_review_outputs(self):
        repo_root = Path(__file__).resolve().parents[1]
        script_path = repo_root / "tools" / "build_seed_dictionary.py"

        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir_path = Path(tmpdir)
            input_path = tmpdir_path / "source.json"
            output_path = tmpdir_path / "seed_dictionary.json"
            review_path = tmpdir_path / "review_summary.json"
            csv_path = tmpdir_path / "review.csv"
            input_path.write_text(
                json.dumps(
                    [
                        {"name": "1girl", "category": 0, "post_count": 100},
                        {"name": "new_tag", "category": 0, "post_count": 20},
                        {"name": "new tag", "category": 0, "post_count": 25},
                        {"name": "another_unknown", "category": 5},
                        {"category": 0},
                    ]
                ),
                encoding="utf-8",
            )

            subprocess.run(
                [
                    sys.executable,
                    str(script_path),
                    "--input",
                    str(input_path),
                    "--output",
                    str(output_path),
                    "--review-output",
                    str(review_path),
                    "--csv-output",
                    str(csv_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )

            self.assertTrue(output_path.exists())
            self.assertTrue(review_path.exists())
            self.assertTrue(csv_path.exists())

            dictionary = json.loads(output_path.read_text(encoding="utf-8"))
            review = json.loads(review_path.read_text(encoding="utf-8"))
            self.assertIn("categories", dictionary)
            self.assertIn("new tag", dictionary["categories"]["other"]["tags"])
            self.assertIn("1girl", dictionary["categories"]["body_count"]["tags"])
            loaded_dictionary = load_tag_dictionary(output_path)
            mapped_tags = build_custom_tag_dict(loaded_dictionary)
            self.assertEqual(mapped_tags["new tag"], "other")
            self.assertEqual(mapped_tags["1girl"], "body_count")
            self.assertEqual(review["input_count"], 5)
            self.assertEqual(review["invalid_input_count"], 1)
            self.assertEqual(review["duplicate_input_count"], 1)
            self.assertEqual(review["unclassified_count"], 2)
            self.assertEqual(review["classification_counts"]["known"], 1)
            self.assertEqual(review["classification_counts"]["review_other"], 2)
            csv_content = csv_path.read_text(encoding="utf-8-sig")
            self.assertIn("new tag", csv_content)
            self.assertIn("review_other", csv_content)

    def test_dry_run_does_not_create_outputs(self):
        repo_root = Path(__file__).resolve().parents[1]
        script_path = repo_root / "tools" / "build_seed_dictionary.py"
        input_path = repo_root / "tools" / "sample_tags.json"

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "seed.json"
            result = subprocess.run(
                [
                    sys.executable,
                    str(script_path),
                    "--input",
                    str(input_path),
                    "--output",
                    str(output_path),
                    "--dry-run",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("New tags for review:", result.stdout)
            self.assertFalse(output_path.exists())


if __name__ == "__main__":
    unittest.main()
