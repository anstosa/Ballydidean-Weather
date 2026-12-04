#!/usr/bin/env python3
"""Exercise fresh SDK staging without downloading or deleting real SDK packages."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import subprocess

SPEC = importlib.util.spec_from_file_location(
    "wear_emulator_installer", Path(__file__).resolve().parents[1] / "mobile/android/scripts/install-ci-emulator.py"
)
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)


class EmulatorInstallerTest(unittest.TestCase):
    # require a different empty staging root after a corrupt first download
    def test_failed_archive_is_not_reused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sdk = root / "sdk"
            sdk.mkdir()
            (sdk / "licenses").mkdir()
            (sdk / "licenses/android-sdk-license").write_text("accepted fixture")
            attempts = []

            # simulate one corrupt archive followed by a complete sdkmanager package
            def run(command, **kwargs):
                # treat the installed executable probe as a successful binary launch
                if command[-1] == "-version":
                    return subprocess.CompletedProcess(command, 0)
                stage = Path(command[1].split("=", 1)[1])
                self.assertFalse((stage / ".temp/broken.zip").exists())
                self.assertEqual("accepted fixture", (stage / "licenses/android-sdk-license").read_text())
                attempts.append(stage)
                (stage / ".temp").mkdir()
                (stage / ".temp/broken.zip").write_bytes(b"not a zip")
                # make the second attempt contain a validated executable
                if len(attempts) == 2:
                    (stage / "emulator").mkdir()
                    (stage / "emulator/emulator").write_text("fixture binary")
                    return subprocess.CompletedProcess(command, 0)
                return subprocess.CompletedProcess(command, 1)

            with patch.object(INSTALLER.subprocess, "run", side_effect=run):
                INSTALLER.install(sdk, root, "sdkmanager", retry_delay=0)
            self.assertEqual(2, len(attempts))
            self.assertNotEqual(attempts[0], attempts[1])
            self.assertTrue((sdk / "emulator/emulator").is_file())
            self.assertTrue(all(not stage.exists() for stage in attempts))

    # preserve unrelated or incomplete packages instead of deleting arbitrary sdk state
    def test_unknown_partial_package_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "emulator").mkdir()
            marker = root / "emulator/keep.txt"
            marker.write_text("existing package")
            with self.assertRaisesRegex(RuntimeError, "clean runner"):
                INSTALLER.install(root, root, "sdkmanager", retry_delay=0)
            self.assertTrue(marker.is_file())


# run only the bounded fake-installer regression cases
if __name__ == "__main__":
    unittest.main()
