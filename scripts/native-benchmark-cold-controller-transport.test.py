import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("native-benchmark-cold-controller-transport.py")
SPEC = importlib.util.spec_from_file_location(
    "native_benchmark_cold_controller_transport", SCRIPT
)
transport_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(transport_module)


class ColdControllerTransportTests(unittest.TestCase):
    # create one bounded temporary parent and process registry
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.parent = Path(self.temporary.name).resolve()
        self.processes = []
        self.root_ordinal = 0

    # stop only local test children and remove their bounded temporary roots
    def tearDown(self):
        # close and reap every child created by the current test
        for process in self.processes:
            # close caller-owned pipes after each transport has been closed
            for stream in (process.stdin, process.stdout):
                # tolerate a stream already closed by one assertion path
                if stream is not None and not stream.closed:
                    stream.close()
            # stop only a still-running local fixture child
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
        self.temporary.cleanup()

    # create one unique exact 0700 evidence root
    def new_root(self):
        root = self.parent / f"evidence-{self.root_ordinal}"
        self.root_ordinal += 1
        root.mkdir(mode=0o700)
        return root

    # launch one finite local binary-pipe fixture child
    def spawn(self, source):
        process = subprocess.Popen(
            [sys.executable, "-c", source],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=False,
            bufsize=0,
        )
        self.processes.append(process)
        return process

    # close one transport and wait briefly for its finite child
    def finish(self, transport, process):
        transport.close()
        # close stdin so a child waiting for another request can exit
        if process.stdin is not None and not process.stdin.closed:
            process.stdin.close()
        # stop a deliberately delayed fixture without waiting for its full delay
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=2)

    # retain exact outbound intent and delayed inbound bytes before parsing
    def test_delayed_ack_uses_exact_raw_custody(self):
        root = self.new_root()
        inbound = b' { "ok" : true, "type" : "ack" } \n'
        process = self.spawn(
            "import sys,time\n"
            "sys.stdin.buffer.readline()\n"
            "time.sleep(0.05)\n"
            f"sys.stdout.buffer.write({inbound!r})\n"
            "sys.stdout.buffer.flush()\n"
        )
        transport = transport_module.ColdControllerTransport(process, root)
        packet = {"type": "start", "value": "snow \N{SNOWMAN}"}
        transport.send(packet, timeout=1)
        self.assertEqual(transport.receive(1), {"ok": True, "type": "ack"})
        expected_outbound = '{"type":"start","value":"snow \N{SNOWMAN}"}\n'.encode()
        self.assertEqual(
            (root / "controller-0000-outbound.raw").read_bytes(),
            expected_outbound,
        )
        self.assertEqual(
            (root / "controller-0001-inbound.raw").read_bytes(),
            inbound,
        )
        # require private single-link custody leaves
        for member in root.iterdir():
            metadata = member.stat()
            self.assertEqual(metadata.st_mode & 0o777, 0o600)
            self.assertEqual(metadata.st_nlink, 1)
        self.finish(transport, process)

    # preserve a truncated frame and make EOF permanently terminal
    def test_partial_eof_is_retained_without_retry(self):
        root = self.new_root()
        partial = b'{"type":"ack"'
        process = self.spawn(
            "import sys\n"
            f"sys.stdout.buffer.write({partial!r})\n"
            "sys.stdout.buffer.flush()\n"
        )
        transport = transport_module.ColdControllerTransport(process, root)
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "ended before a complete frame",
        ):
            transport.receive(1)
        self.assertEqual(
            (root / "controller-0000-inbound-partial.raw").read_bytes(),
            partial,
        )
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "terminal after an earlier failure",
        ):
            transport.receive(1)
        self.finish(transport, process)

    # retain an exact bounded partial and stop accepting late timeout output
    def test_timeout_is_terminal(self):
        root = self.new_root()
        partial = b'{"late":'
        process = self.spawn(
            "import sys,time\n"
            f"sys.stdout.buffer.write({partial!r})\n"
            "sys.stdout.buffer.flush()\n"
            "time.sleep(10)\n"
        )
        transport = transport_module.ColdControllerTransport(process, root)
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "read timed out",
        ):
            transport.receive(0.05)
        self.assertEqual(
            (root / "controller-0000-inbound-partial.raw").read_bytes(),
            partial,
        )
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "terminal after an earlier failure",
        ):
            transport.send({"type": "late"}, timeout=1)
        self.finish(transport, process)

    # retain full write intent before classifying a broken child stdin
    def test_broken_pipe_retains_intent_and_is_terminal(self):
        root = self.new_root()
        process = self.spawn("")
        process.wait(timeout=2)
        transport = transport_module.ColdControllerTransport(process, root)
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "write failed",
        ):
            transport.send({"type": "start"}, timeout=1)
        self.assertEqual(
            (root / "controller-0000-outbound.raw").read_bytes(),
            b'{"type":"start"}\n',
        )
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "terminal after an earlier failure",
        ):
            transport.send({"type": "retry"}, timeout=1)
        self.finish(transport, process)

    # preserve queued observed input when a later send becomes terminal
    def test_send_failure_retains_previously_queued_input(self):
        root = self.new_root()
        first = b'{"ordinal":1}\n'
        queued = b'{"ordinal":2}\n'
        process = self.spawn(
            "import sys\n"
            f"sys.stdout.buffer.write({(first + queued)!r})\n"
            "sys.stdout.buffer.flush()\n"
        )
        transport = transport_module.ColdControllerTransport(process, root)
        self.assertEqual(transport.receive(1), {"ordinal": 1})
        process.wait(timeout=2)
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "write failed",
        ):
            transport.send({"type": "next"}, timeout=1)
        self.assertEqual((root / "controller-0000-inbound.raw").read_bytes(), first)
        self.assertEqual(
            (root / "controller-0001-outbound.raw").read_bytes(),
            b'{"type":"next"}\n',
        )
        self.assertEqual(
            (root / "controller-0002-inbound-unconsumed.raw").read_bytes(),
            queued,
        )
        self.finish(transport, process)

    # consume no more than one queued complete follow-up frame
    def test_one_queued_frame_is_delivered_serially(self):
        root = self.new_root()
        first = b'{"ordinal":1}\n'
        second = b'{"ordinal":2}\n'
        process = self.spawn(
            "import sys,time\n"
            f"sys.stdout.buffer.write({(first + second)!r})\n"
            "sys.stdout.buffer.flush()\n"
            "time.sleep(0.1)\n"
        )
        transport = transport_module.ColdControllerTransport(process, root)
        self.assertEqual(transport.receive(1), {"ordinal": 1})
        self.assertEqual(transport.receive(1), {"ordinal": 2})
        self.assertEqual((root / "controller-0000-inbound.raw").read_bytes(), first)
        self.assertEqual((root / "controller-0001-inbound.raw").read_bytes(), second)
        self.finish(transport, process)

    # retain every extra observed frame before rejecting queue overflow
    def test_excess_queued_frames_are_retained_before_failure(self):
        root = self.new_root()
        first = b'{"ordinal":1}\n'
        excess = b'{"ordinal":2}\n{"ordinal":3}\n'
        process = self.spawn(
            "import sys\n"
            f"sys.stdout.buffer.write({(first + excess)!r})\n"
            "sys.stdout.buffer.flush()\n"
        )
        transport = transport_module.ColdControllerTransport(process, root)
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "excess queued frames",
        ):
            transport.receive(1)
        self.assertEqual((root / "controller-0000-inbound.raw").read_bytes(), first)
        self.assertEqual(
            (root / "controller-0001-inbound-rejected.raw").read_bytes(), excess
        )
        self.finish(transport, process)

    # retain queued complete and partial bytes when the caller closes early
    def test_close_retains_unconsumed_observed_bytes_and_fails(self):
        cases = (
            b'{"ordinal":2}\n',
            b'{"ordinal":',
        )
        # isolate every create-once close record
        for trailing in cases:
            with self.subTest(trailing=trailing):
                root = self.new_root()
                first = b'{"ordinal":1}\n'
                process = self.spawn(
                    "import sys\n"
                    f"sys.stdout.buffer.write({(first + trailing)!r})\n"
                    "sys.stdout.buffer.flush()\n"
                )
                transport = transport_module.ColdControllerTransport(process, root)
                self.assertEqual(transport.receive(1), {"ordinal": 1})
                with self.assertRaisesRegex(
                    transport_module.ColdControllerTransportError,
                    "closed with unconsumed input",
                ):
                    transport.close()
                self.assertEqual(
                    (root / "controller-0001-inbound-unconsumed.raw").read_bytes(),
                    trailing,
                )
                self.finish(transport, process)

    # restore caller pipe modes without taking child process ownership
    def test_clean_close_restores_pipes_without_terminating_child(self):
        root = self.new_root()
        process = self.spawn("import time\ntime.sleep(10)\n")
        self.assertTrue(os.get_blocking(process.stdin.fileno()))
        self.assertTrue(os.get_blocking(process.stdout.fileno()))
        transport = transport_module.ColdControllerTransport(process, root)
        self.assertFalse(os.get_blocking(process.stdin.fileno()))
        self.assertFalse(os.get_blocking(process.stdout.fileno()))
        transport.close()
        self.assertTrue(os.get_blocking(process.stdin.fileno()))
        self.assertTrue(os.get_blocking(process.stdout.fileno()))
        self.assertIsNone(process.poll())
        self.finish(transport, process)

    # avoid restoring flags through a recycled caller descriptor number
    def test_close_does_not_modify_recycled_caller_fd(self):
        root = self.new_root()
        process = self.spawn("import time\ntime.sleep(10)\n")
        transport = transport_module.ColdControllerTransport(process, root)
        caller_fd = process.stdin.fileno()
        process.stdin.close()
        replacement_read, replacement_write = os.pipe()
        try:
            self.assertEqual(replacement_read, caller_fd)
            os.set_blocking(replacement_read, False)
            transport.close()
            self.assertFalse(os.get_blocking(replacement_read))
            self.assertIsNone(process.poll())
        finally:
            # close only the two local replacement descriptors
            os.close(replacement_read)
            os.close(replacement_write)
        self.finish(transport, process)

    # recheck terminal state only after deterministic operation-lock acquisition
    def test_begin_rechecks_closed_state_after_lock_acquisition(self):
        # simulate close winning exactly between an old precheck and lock entry
        class CloseAtAcquire:
            # bind the state transition to one transport instance
            def __init__(self, owner):
                self.owner = owner
                self.locked = False
                self.releases = 0

            # complete the competing close transition while granting the lock
            def acquire(self, blocking=True):
                self.owner._closed = True
                self.locked = True
                return True

            # record release after the post-lock closed-state rejection
            def release(self):
                self.locked = False
                self.releases += 1

        root = self.new_root()
        process = self.spawn("import time\ntime.sleep(10)\n")
        transport = transport_module.ColdControllerTransport(process, root)
        original_lock = transport._operation
        race_lock = CloseAtAcquire(transport)
        transport._operation = race_lock
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "transport is closed",
        ):
            transport.send({"type": "raced"}, timeout=1)
        self.assertFalse(race_lock.locked)
        self.assertEqual(race_lock.releases, 1)
        self.assertEqual(list(root.iterdir()), [])
        # restore untouched resources for ordinary caller-owned cleanup
        transport._operation = original_lock
        transport._closed = False
        self.finish(transport, process)

    # retain rejected frames before strict duplicate and number validation
    def test_strict_json_rejects_duplicates_and_nonfinite_numbers(self):
        cases = (
            (b'{"value":1,"value":2}\n', "strict JSON"),
            (b'{"value":1e400}\n', "strict JSON"),
            (b'{"value":"\xff"}\n', "strict JSON"),
            (b'{"value":1}\r\n', "strict JSON"),
        )
        # give every malformed child an independent create-once root
        for raw, message in cases:
            with self.subTest(raw=raw):
                root = self.new_root()
                process = self.spawn(
                    "import sys\n"
                    f"sys.stdout.buffer.write({raw!r})\n"
                    "sys.stdout.buffer.flush()\n"
                )
                transport = transport_module.ColdControllerTransport(process, root)
                with self.assertRaisesRegex(
                    transport_module.ColdControllerTransportError,
                    message,
                ):
                    transport.receive(1)
                self.assertEqual(
                    (root / "controller-0000-inbound.raw").read_bytes(), raw
                )
                self.finish(transport, process)

    # preserve a queued valid frame when the preceding frame is malformed
    def test_malformed_first_frame_retains_queued_observed_input(self):
        root = self.new_root()
        malformed = b'{"value":1,"value":2}\n'
        queued = b'{"ordinal":2}\n'
        process = self.spawn(
            "import sys\n"
            f"sys.stdout.buffer.write({(malformed + queued)!r})\n"
            "sys.stdout.buffer.flush()\n"
        )
        transport = transport_module.ColdControllerTransport(process, root)
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "strict JSON",
        ):
            transport.receive(1)
        self.assertEqual((root / "controller-0000-inbound.raw").read_bytes(), malformed)
        self.assertEqual(
            (root / "controller-0001-inbound-unconsumed.raw").read_bytes(),
            queued,
        )
        self.finish(transport, process)

    # enforce the per-frame bound without allocating a large fixture
    def test_inbound_frame_limit_retains_bounded_partial(self):
        root = self.new_root()
        partial = b"x" * 16
        process = self.spawn(
            "import sys,time\n"
            f"sys.stdout.buffer.write({partial!r})\n"
            "sys.stdout.buffer.flush()\n"
            "time.sleep(10)\n"
        )
        transport = transport_module.ColdControllerTransport(process, root)
        with (
            patch.object(transport_module, "MAX_FRAME_BYTES", 16),
            self.assertRaisesRegex(
                transport_module.ColdControllerTransportError,
                "frame exceeds its byte bound",
            ),
        ):
            transport.receive(1)
        self.assertEqual(
            (root / "controller-0000-inbound-partial.raw").read_bytes(),
            partial,
        )
        self.finish(transport, process)

    # reject an outbound frame before evidence or pipe publication
    def test_outbound_frame_limit_is_terminal_before_write(self):
        root = self.new_root()
        process = self.spawn("import time\ntime.sleep(10)\n")
        transport = transport_module.ColdControllerTransport(process, root)
        with (
            patch.object(transport_module, "MAX_FRAME_BYTES", 7),
            self.assertRaisesRegex(
                transport_module.ColdControllerTransportError,
                "outbound frame exceeds",
            ),
        ):
            transport.send({"a": 1}, timeout=1)
        self.assertEqual(list(root.iterdir()), [])
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "terminal after an earlier failure",
        ):
            transport.send({}, timeout=1)
        self.finish(transport, process)

    # stop when intended and partial bytes fill the aggregate evidence budget
    def test_total_raw_limit_is_bounded(self):
        root = self.new_root()
        process = self.spawn(
            "import sys,time\n"
            "sys.stdin.buffer.readline()\n"
            "sys.stdout.buffer.write(b'{}\\n')\n"
            "sys.stdout.buffer.flush()\n"
            "time.sleep(10)\n"
        )
        transport = transport_module.ColdControllerTransport(process, root)
        with patch.object(transport_module, "MAX_TOTAL_RAW_BYTES", 9):
            transport.send({"a": 1}, timeout=1)
            with self.assertRaisesRegex(
                transport_module.ColdControllerTransportError,
                "total bound",
            ):
                transport.receive(1)
        self.assertEqual(
            (root / "controller-0000-outbound.raw").read_bytes(), b'{"a":1}\n'
        )
        self.assertEqual(
            (root / "controller-0001-inbound-partial.raw").read_bytes(), b"{"
        )
        self.assertEqual(sum(member.stat().st_size for member in root.iterdir()), 9)
        self.finish(transport, process)

    # allow one complete frame to end exactly at the aggregate byte limit
    def test_complete_frame_may_fill_total_raw_limit(self):
        root = self.new_root()
        process = self.spawn(
            "import sys\nsys.stdout.buffer.write(b'{}\\n')\nsys.stdout.buffer.flush()\n"
        )
        transport = transport_module.ColdControllerTransport(process, root)
        with patch.object(transport_module, "MAX_TOTAL_RAW_BYTES", 3):
            self.assertEqual(transport.receive(1), {})
        self.assertEqual((root / "controller-0000-inbound.raw").read_bytes(), b"{}\n")
        self.finish(transport, process)

    # reject roots and streams that cannot provide exact private binary custody
    def test_requires_private_root_and_binary_pipes(self):
        public_root = self.new_root()
        public_root.chmod(0o755)
        process = self.spawn("import time\ntime.sleep(10)\n")
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "owner-private 0700",
        ):
            transport_module.ColdControllerTransport(process, public_root)

        text_root = self.new_root()
        text_process = subprocess.Popen(
            [sys.executable, "-c", "import time;time.sleep(10)"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.processes.append(text_process)
        with self.assertRaisesRegex(
            transport_module.ColdControllerTransportError,
            "binary subprocess pipe",
        ):
            transport_module.ColdControllerTransport(text_process, text_root)


# execute the isolated unittest file directly
if __name__ == "__main__":
    unittest.main()
