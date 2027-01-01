import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from research.catalog import load_candidates


class ResearchTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "research.json"
        self.record = dict(id="sample", version=1, name="小市值", source="自研")

    def load(self, records):
        self.path.write_text(json.dumps(records), encoding="utf-8")
        return load_candidates(self.path)

    def test_versions_and_search(self):
        first, second = self.load([self.record, dict(self.record, version=2, risks="流动性")])
        self.assertTrue(first.matches("SAMPLE"))
        self.assertTrue(first.matches("小市值"))
        self.assertFalse(first.matches("流动性"))
        self.assertTrue(second.matches("流动性"))

    def test_duplicate_version(self):
        with self.assertRaisesRegex(ValueError, "策略版本重复"):
            self.load([self.record, self.record])

    def test_invalid_records(self):
        for record in [{}, dict(self.record, version=True), dict(self.record, version=0),
                       dict(self.record, source=" "), dict(self.record, risks=[])]:
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, "第 1 条"):
                self.load([record])
