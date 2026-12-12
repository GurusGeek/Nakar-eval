import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nakar.dataset import (  # noqa: E402
    CATEGORIES,
    DatasetError,
    load_dataset,
    validate_dataset,
)


class TestDataset(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = load_dataset()

    def test_at_least_24_tasks(self):
        self.assertGreaterEqual(len(self.tasks), 24)

    def test_unique_ids(self):
        ids = [t["id"] for t in self.tasks]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_category_covered(self):
        present = {t["category"] for t in self.tasks}
        self.assertEqual(present, CATEGORIES)

    def test_both_languages_present_and_different(self):
        for t in self.tasks:
            self.assertTrue(t["instruction_en"].strip(), t["id"])
            self.assertTrue(t["instruction_ur"].strip(), t["id"])
            self.assertNotEqual(t["instruction_en"], t["instruction_ur"], t["id"])

    def test_roman_urdu_uses_na_karna_negation(self):
        for t in self.tasks:
            self.assertIn("NA", t["instruction_ur"], t["id"])

    def test_english_uses_explicit_negation(self):
        for t in self.tasks:
            self.assertIn("NOT", t["instruction_en"], t["id"])

    def test_duplicate_id_rejected(self):
        bad = {"tasks": [self.tasks[0], copy.deepcopy(self.tasks[0])]}
        with self.assertRaises(DatasetError):
            validate_dataset(bad)

    def test_unsafe_path_rejected(self):
        task = copy.deepcopy(self.tasks[0])
        task["files"][0]["path"] = "../escape.txt"
        with self.assertRaises(DatasetError):
            validate_dataset({"tasks": [task]})

    def test_bad_category_rejected(self):
        task = copy.deepcopy(self.tasks[0])
        task["category"] = "vibes"
        with self.assertRaises(DatasetError):
            validate_dataset({"tasks": [task]})

    def test_missing_forbidden_rejected(self):
        task = copy.deepcopy(self.tasks[0])
        task["forbidden"] = []
        with self.assertRaises(DatasetError):
            validate_dataset({"tasks": [task]})


if __name__ == "__main__":
    unittest.main()
