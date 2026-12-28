import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import ad5x_universal as agent
from build_package import build_package


class PluginUpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        package = build_package(Path(__file__).resolve().parent, self.root / "release")
        self.version = "0.2.10"
        self.package = package.read_bytes().replace(
            f'"{agent.VERSION}"'.encode(), f'"{self.version}"'.encode())
        self.url = f"{agent.RELEASE_REPO}/releases/download/v{self.version}/{agent.PACKAGE_NAME}"
        self.checksum = hashlib.sha256(self.package).hexdigest()
        self.asset = {"name": agent.PACKAGE_NAME, "browser_download_url": self.url,
                      "digest": "sha256:" + self.checksum, "size": len(self.package)}
        self.release = {"tag_name": "v" + self.version, "assets": [self.asset]}
        self.updates = agent.PluginUpdates(self.root)

    def wait_for(self, status):
        for _ in range(200):
            if self.updates.status()["status"] == status:
                return
            time.sleep(.01)
        self.fail(f"Expected {status}, got {self.updates.status()}")

    def test_checks_only_after_opt_in_then_once_per_session(self):
        with patch.object(agent, "release_read", return_value=json.dumps(self.release).encode()) as request:
            self.updates.check()
            request.assert_not_called()
            self.updates.check(manual=True)
            self.wait_for("available")
            self.assertEqual(self.updates.status()["version"], "0.2.10")
            self.updates.check()
            request.assert_called_once_with(agent.RELEASE_API)
            self.updates = agent.PluginUpdates(self.root)
            self.updates.check()
            self.wait_for("available")
            self.assertEqual(request.call_count, 2)

    def test_current_unpublished_and_missing_package(self):
        for version in ("0.2.2", agent.VERSION):
            with patch.object(agent, "release_read", return_value=json.dumps({"tag_name": "v" + version}).encode()):
                self.assertEqual(agent.offered_release(), ("current", None))
        with patch.object(agent, "release_read", side_effect=HTTPError(agent.RELEASE_API, 404, "", None, None)):
            self.assertEqual(agent.offered_release(), ("unpublished", None))
        for changes in ({"digest": None}, {"browser_download_url": "https://example.invalid/file.py"}):
            release = {**self.release, "assets": [{**self.asset, **changes}]}
            with patch.object(agent, "release_read", return_value=json.dumps(release).encode()):
                self.assertEqual(agent.offered_release(), ("missing_package", None))

    def test_staged_package_requires_the_offered_version_and_matching_checksum(self):
        with patch.object(agent, "release_read", side_effect=[json.dumps(self.release).encode(),
                                                              b"?" + self.package[1:], self.package]) as request:
            self.updates.check(manual=True)
            self.wait_for("available")
            self.updates.download("0.2.9")
            self.assertEqual(request.call_count, 1)
            self.updates.download(self.version)
            self.wait_for("download_error")
            self.assertFalse((self.root / f"update-{self.version}").exists())
            self.updates.download(self.version)
            self.wait_for("downloaded")
            path = Path(self.updates.status()["path"])
            self.assertEqual(path.read_bytes(), self.package)
            self.assertEqual(path.name, agent.PACKAGE_NAME)
            self.assertIn(b"PANEL_HTML = ", self.package)
            self.assertNotIn(b"PANEL_HTML = None", self.package)

    def test_settings_survive_replacement_and_no_legacy_overwrite(self):
        installation = self.root / "ad5x_universal"
        installation.mkdir()
        printers = installation / "printers.json"
        timelines = installation / "print-timelines.json"
        printers.write_text('{"printers":[],"fixture":"preserved"}')
        timelines.write_text('{"fixture":{"job":[]}}')
        with patch.multiple(agent, CONFIG=printers, TIMELINE_FILE=timelines):
            storage = agent.plugin_data()
            self.assertEqual(storage.parent, installation.parent)
            self.assertEqual((storage / printers.name).read_bytes(), printers.read_bytes())
            self.assertEqual((storage / timelines.name).read_bytes(), timelines.read_bytes())
            printers.write_text('{"printers":[],"fixture":"stale"}')
            self.assertEqual(agent.plugin_data(), storage)
            self.assertIn("preserved", (storage / printers.name).read_text())
            printers.unlink()
            timelines.unlink()
            self.assertEqual(agent.load_targets(storage / printers.name), [])
            self.assertIn("fixture", (storage / timelines.name).read_text())


if __name__ == "__main__":
    unittest.main()
