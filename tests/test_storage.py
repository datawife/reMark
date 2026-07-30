import json
import tempfile
import unittest
from pathlib import Path

from remarkable.storage import DEFAULT_SETTINGS, SettingsStore, normalize_path


class SettingsStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def store(self, config=None, legacy=None):
        return SettingsStore(config_home=config or self.root / "config",
                             legacy_path=legacy or self.root / "missing")

    def test_defaults_are_written_as_json(self):
        store = self.store()
        data = store.load()
        self.assertTrue(data["live-preview"])
        self.assertEqual(data["editor-zoom"], 1.0)
        saved = json.loads(store.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["style"], DEFAULT_SETTINGS["style"])

    def test_literal_legacy_settings_are_migrated_without_eval(self):
        legacy = self.root / "legacy.settings"
        legacy.write_text("{'font': 'Mono 11', 'line-numbers': False}", encoding="utf-8")
        store = self.store(legacy=legacy)
        self.assertEqual(store.load()["font"], "Mono 11")
        saved = json.loads(store.path.read_text(encoding="utf-8"))
        self.assertFalse(saved["line-numbers"])

    def test_recent_files_are_normalized_deduplicated_and_limited(self):
        store = self.store()
        store.load()
        paths = [self.root / str(number) / "file.md" for number in range(12)]
        for path in paths:
            store.add_recent(path)
        store.add_recent(paths[5])
        self.assertEqual(len(store.recent_files), 10)
        self.assertEqual(store.recent_files[0], normalize_path(paths[5]))
        self.assertEqual(len(store.recent_files), len(set(store.recent_files)))
        self.assertEqual(self.store().load()["recent-files"], store.recent_files)

    def test_remove_and_clear_recent(self):
        store = self.store()
        store.load()
        first, second = self.root / "one.md", self.root / "two.md"
        store.add_recent(first)
        store.add_recent(second)
        store.remove_recent(first)
        self.assertEqual(store.recent_files, [normalize_path(second)])
        store.clear_recent()
        self.assertEqual(store.recent_files, [])

    def test_malicious_legacy_value_is_not_executed(self):
        marker = self.root / "owned"
        legacy = self.root / "legacy.settings"
        legacy.write_text("__import__('pathlib').Path(%r).touch()" % str(marker), encoding="utf-8")
        self.store(legacy=legacy).load()
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
