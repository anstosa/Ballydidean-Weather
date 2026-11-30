import fcntl
import hashlib
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("native-benchmark-client-raw-custody.py")
SPEC = importlib.util.spec_from_file_location(
    "native_benchmark_client_raw_custody", SCRIPT
)
custody = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(custody)


class ClientRawCustodyTests(unittest.TestCase):
    # create one canonical owner-private capture root
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve() / "capture"
        self.root.mkdir(mode=0o700)
        self.identity = {
            "captureId": "fixture-http-custody-01",
            "clientReceiptSha256": "1" * 64,
            "controllerSha256": "2" * 64,
            "fixtureId": "rust-rewrite-0123456789abcdef",
            "sourceBindingSha256": "3" * 64,
        }

    # remove the bounded temporary capture
    def tearDown(self):
        self.temporary.cleanup()

    # return one exact completed result
    def completed(self, stdout=b"{}\n", stderr=b"", returncode=0):
        return lambda: subprocess.CompletedProcess([], returncode, stdout, stderr)

    # retain an entire staged capture and return exact independent byte identities
    def test_records_start_samples_stop_and_reads_exact_bytes(self):
        outputs = (b"start\x00\n", b"sample one\n", b"sample two\n", b"stop\n")
        phases = ("start", "sample", "sample", "stop")
        for phase, raw in zip(phases, outputs, strict=True):
            result = custody.record_controller_output(
                self.root, self.identity, phase, self.completed(raw)
            )
            self.assertTrue(result["result"]["completed"])
            self.assertEqual(result["rawOutput"], raw)
            self.assertFalse(result["nativeEligible"])
        retained = custody.read_completed_controller_outputs(self.root, self.identity)
        self.assertEqual(retained["rawOutputs"], list(outputs))
        self.assertEqual(
            retained["rawOutputSha256s"],
            [hashlib.sha256(raw).hexdigest() for raw in outputs],
        )
        self.assertFalse(retained["nativeEligible"])
        self.assertIsNone(retained["officialTarget"])
        # every published leaf remains an owner-private single-link regular file
        for member in self.root.iterdir():
            metadata = member.stat()
            self.assertEqual(metadata.st_mode & 0o777, 0o600)
            self.assertEqual(metadata.st_nlink, 1)
        with self.assertRaisesRegex(custody.RawCustodyError, "terminal"):
            custody.record_controller_output(
                self.root, self.identity, "sample", self.completed()
            )

    # exercise the callback boundary with one real local subprocess
    def test_records_actual_subprocess_stdout(self):
        # observe the durable intent before the finite local child is launched
        def execute():
            self.assertTrue((self.root / "0000.intent.json").is_file())
            self.assertFalse((self.root / "0000.result.json").exists())
            return subprocess.run(
                [
                    "python3",
                    "-c",
                    "import sys;sys.stdout.buffer.write(b'exact\\x00raw\\n')",
                ],
                capture_output=True,
                check=False,
                timeout=5,
            )

        custody.record_controller_output(self.root, self.identity, "start", execute)
        custody.record_controller_output(
            self.root, self.identity, "stop", self.completed(b"done\n")
        )
        retained = custody.read_completed_controller_outputs(self.root, self.identity)
        self.assertEqual(retained["rawOutputs"][0], b"exact\x00raw\n")

    # reject invalid phase order before calling the supplied adapter
    def test_rejects_phase_drift_without_execution(self):
        called = False

        # mark any accidental execution
        def execute():
            nonlocal called
            called = True
            return subprocess.CompletedProcess([], 0, b"x", b"")

        with self.assertRaisesRegex(custody.RawCustodyError, "first phase"):
            custody.record_controller_output(
                self.root, self.identity, "sample", execute
            )
        self.assertFalse(called)
        custody.record_controller_output(
            self.root, self.identity, "start", self.completed(b"start")
        )
        with self.assertRaisesRegex(custody.RawCustodyError, "progression"):
            custody.record_controller_output(self.root, self.identity, "start", execute)
        self.assertFalse(called)

    # retain failure stdout but only a digest of private stderr
    def test_failure_is_terminal_and_stderr_is_never_retained(self):
        result = custody.record_controller_output(
            self.root,
            self.identity,
            "start",
            self.completed(b"partial\n", b"private diagnostic", 7),
        )
        self.assertEqual(result["result"]["status"], "failed")
        self.assertFalse(result["result"]["completed"])
        self.assertNotIn(
            b"private diagnostic",
            b"".join(path.read_bytes() for path in self.root.iterdir()),
        )
        self.assertEqual(
            result["result"]["stderrSha256"],
            hashlib.sha256(b"private diagnostic").hexdigest(),
        )
        with self.assertRaisesRegex(custody.RawCustodyError, "incomplete"):
            custody.record_controller_output(
                self.root, self.identity, "stop", self.completed()
            )

    # preserve bounded partial timeout stdout and stop without retry
    def test_timeout_is_terminal_with_partial_stdout(self):
        def timeout():
            raise subprocess.TimeoutExpired(
                [], 1, output=b"partial timeout", stderr=b"secret"
            )

        result = custody.record_controller_output(
            self.root, self.identity, "start", timeout
        )
        self.assertEqual(result["result"]["status"], "timeout")
        self.assertEqual((self.root / "0000.raw.bin").read_bytes(), b"partial timeout")
        with self.assertRaisesRegex(custody.RawCustodyError, "not complete"):
            custody.read_completed_controller_outputs(self.root, self.identity)

    # leave one unmatched pre-execution intent after an unclassified crash
    def test_callback_crash_leaves_unmatched_intent(self):
        def crash():
            raise RuntimeError("injected controller crash")

        with self.assertRaisesRegex(RuntimeError, "injected"):
            custody.record_controller_output(self.root, self.identity, "start", crash)
        self.assertTrue((self.root / "0000.intent.json").is_file())
        self.assertFalse((self.root / "0000.result.json").exists())
        with self.assertRaisesRegex(custody.RawCustodyError, "unmatched intent"):
            custody.record_controller_output(
                self.root, self.identity, "start", self.completed()
            )

    # retain only the identity of an oversized response
    def test_oversized_stdout_is_terminal_without_large_leaf(self):
        raw = b"x" * (custody.MAX_RAW_BYTES + 1)
        result = custody.record_controller_output(
            self.root, self.identity, "start", self.completed(raw)
        )
        self.assertEqual(result["result"]["status"], "limit-exceeded")
        self.assertFalse(result["result"]["rawStored"])
        self.assertFalse((self.root / "0000.raw.bin").exists())

    # enforce the aggregate-byte and output-count caps before appending data
    def test_enforces_aggregate_and_output_count_bounds(self):
        with patch.object(custody, "MAX_TOTAL_RAW_BYTES", 5):
            custody.record_controller_output(
                self.root, self.identity, "start", self.completed(b"1234")
            )
            result = custody.record_controller_output(
                self.root, self.identity, "sample", self.completed(b"12")
            )
        self.assertEqual(result["result"]["status"], "limit-exceeded")
        other = self.root.parent / "other"
        other.mkdir(mode=0o700)
        with patch.object(custody, "MAX_OUTPUTS", 2):
            custody.record_controller_output(
                other, self.identity, "start", self.completed(b"start")
            )
            with self.assertRaisesRegex(custody.RawCustodyError, "count"):
                custody.record_controller_output(
                    other, self.identity, "sample", self.completed(b"sample")
                )
            # preserve the last slot for the terminal stop
            custody.record_controller_output(
                other, self.identity, "stop", self.completed(b"stop")
            )
            self.assertEqual(
                custody.read_completed_controller_outputs(other, self.identity)[
                    "rawOutputs"
                ],
                [b"start", b"stop"],
            )

    # refuse to publish captured bytes after the root path changes during execution
    def test_root_replacement_after_intent_leaves_original_incomplete(self):
        moved = self.root.parent / "moved-capture"

        # simulate path replacement without touching any other root
        def execute():
            self.root.rename(moved)
            self.root.mkdir(mode=0o700)
            return subprocess.CompletedProcess([], 0, b"start", b"")

        with self.assertRaisesRegex(custody.RawCustodyError, "root changed"):
            custody.record_controller_output(self.root, self.identity, "start", execute)
        self.assertTrue((moved / "0000.intent.json").is_file())
        self.assertFalse((moved / "0000.raw.bin").exists())
        self.assertFalse((moved / "0000.result.json").exists())
        self.assertEqual(list(self.root.iterdir()), [])

    # reject rehashed earlier phase drift during full prefix and complete replay
    def test_rejects_rehashed_non_start_prefix(self):
        custody.record_controller_output(
            self.root, self.identity, "start", self.completed(b"start")
        )
        custody.record_controller_output(
            self.root, self.identity, "stop", self.completed(b"stop")
        )
        first_intent = self.root / "0000.intent.json"
        first_result = self.root / "0000.result.json"
        second_intent = self.root / "0001.intent.json"
        second_result = self.root / "0001.result.json"
        # rebuild all affected hashes to isolate the phase invariant
        intent = json.loads(first_intent.read_bytes())
        intent["phase"] = "sample"
        first_intent.write_bytes(custody.canonical_bytes(intent))
        result = json.loads(first_result.read_bytes())
        result["phase"] = "sample"
        result["intentSha256"] = custody.sha256(first_intent.read_bytes())
        first_result.write_bytes(custody.canonical_bytes(result))
        intent = json.loads(second_intent.read_bytes())
        intent["previousResultSha256"] = custody.sha256(first_result.read_bytes())
        second_intent.write_bytes(custody.canonical_bytes(intent))
        result = json.loads(second_result.read_bytes())
        result["previousResultSha256"] = custody.sha256(first_result.read_bytes())
        result["intentSha256"] = custody.sha256(second_intent.read_bytes())
        second_result.write_bytes(custody.canonical_bytes(result))
        with self.assertRaisesRegex(custody.RawCustodyError, "first phase"):
            custody.read_completed_controller_outputs(self.root, self.identity)

    # reject a FIFO without waiting for its producer
    def test_rejects_fifo_leaf_without_blocking(self):
        os.mkfifo(self.root / "manifest.json", mode=0o600)
        with self.assertRaisesRegex(custody.RawCustodyError, "unsafe"):
            custody.record_controller_output(
                self.root, self.identity, "start", lambda: self.fail("must not execute")
            )

    # reject a busy capture root instead of waiting or replaying an action
    def test_busy_root_fails_closed(self):
        descriptor = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(custody.RawCustodyError, "busy"):
                custody.record_controller_output(
                    self.root,
                    self.identity,
                    "start",
                    lambda: self.fail("must not execute"),
                )
            self.assertEqual(list(self.root.iterdir()), [])
        finally:
            os.close(descriptor)

    # preserve raw bytes and the unmatched intent if result publication fails
    def test_crash_after_raw_publication_never_resumes(self):
        create = custody.create_once

        # inject failure at exactly the final receipt write
        def fail_result(descriptor, name, value):
            if name.endswith(".result.json"):
                raise OSError("injected result publication failure")
            return create(descriptor, name, value)

        with (
            patch.object(custody, "create_once", side_effect=fail_result),
            self.assertRaisesRegex(OSError, "injected result"),
        ):
            custody.record_controller_output(
                self.root, self.identity, "start", self.completed(b"partial")
            )
        self.assertEqual((self.root / "0000.raw.bin").read_bytes(), b"partial")
        with self.assertRaisesRegex(custody.RawCustodyError, "unmatched intent"):
            custody.record_controller_output(
                self.root, self.identity, "start", lambda: self.fail("must not execute")
            )

    # reject a changed raw output on the second bounded read
    def test_closing_raw_read_checks_retained_digest(self):
        custody.record_controller_output(
            self.root, self.identity, "start", self.completed(b"start")
        )
        custody.record_controller_output(
            self.root, self.identity, "stop", self.completed(b"stop")
        )
        read = custody.read_leaf
        reads = 0

        # return a forged replacement only during the closing read
        def changed_second_read(descriptor, name, maximum):
            nonlocal reads
            if name == "0000.raw.bin":
                reads += 1
                # preserve the size while changing the bytes
                if reads == 2:
                    return b"other"
            return read(descriptor, name, maximum)

        with (
            patch.object(custody, "read_leaf", side_effect=changed_second_read),
            self.assertRaisesRegex(custody.RawCustodyError, "changed after replay"),
        ):
            custody.read_completed_controller_outputs(self.root, self.identity)

    # reject source drift and byte tampering before another execution
    def test_rejects_identity_and_raw_drift(self):
        custody.record_controller_output(
            self.root, self.identity, "start", self.completed(b"start")
        )
        changed = {**self.identity, "controllerSha256": "4" * 64}
        with self.assertRaisesRegex(custody.RawCustodyError, "manifest identity"):
            custody.record_controller_output(
                self.root, changed, "stop", lambda: self.fail("must not execute")
            )
        raw = self.root / "0000.raw.bin"
        raw.write_bytes(b"other")
        os.chmod(raw, 0o600)
        with self.assertRaisesRegex(custody.RawCustodyError, "stdout digest"):
            custody.record_controller_output(
                self.root, self.identity, "stop", self.completed()
            )

    # reject foreign members and unsafe root permissions
    def test_rejects_unsafe_filesystem_state(self):
        foreign = self.root / "foreign"
        foreign.write_bytes(b"x")
        os.chmod(foreign, 0o600)
        with self.assertRaisesRegex(custody.RawCustodyError, "foreign"):
            custody.record_controller_output(
                self.root, self.identity, "start", self.completed()
            )
        foreign.unlink()
        os.chmod(self.root, 0o755)
        with self.assertRaisesRegex(custody.RawCustodyError, "0700"):
            custody.record_controller_output(
                self.root, self.identity, "start", self.completed()
            )

    # reject a root symlink before obtaining the directory lock
    def test_rejects_symlink_root(self):
        link = self.root.parent / "capture-link"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(custody.RawCustodyError, "canonical"):
            custody.record_controller_output(
                link, self.identity, "start", self.completed()
            )

    # reject hardlinked leaves through the exact single-link invariant
    def test_rejects_hardlinked_leaf(self):
        custody.record_controller_output(
            self.root, self.identity, "start", self.completed(b"start")
        )
        os.link(self.root / "0000.raw.bin", self.root / "extra-link")
        with self.assertRaisesRegex(custody.RawCustodyError, "foreign|unsafe"):
            custody.record_controller_output(
                self.root, self.identity, "stop", self.completed()
            )


if __name__ == "__main__":
    unittest.main()
