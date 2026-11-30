#!/usr/bin/env python3
"""Exercise cold live renewal without opening SSH or touching a remote host."""

import copy
import datetime
import hashlib
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

SCRIPT = Path(__file__).with_name("native-benchmark-cold-live-renewal.py")
SPEC = importlib.util.spec_from_file_location(
    "native_benchmark_cold_live_renewal", SCRIPT
)
renewal = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(renewal)
UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 11, 28, 20, 0, tzinfo=UTC)
SECRET = "test-only-sudo-password"


# digest one exact test byte sequence
def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


# encode the collector's exact sorted indented stdout
def collector_bytes(value):
    return (
        json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False)
        + "\n"
    ).encode("utf-8")


# build one complete actual-shape stable container identity
def container_identity(role, ordinal):
    container_id = format(ordinal, "x") * 64
    image_id = f"sha256:{format(ordinal + 5, 'x') * 64}"
    return {
        "cgroup": (
            f"0::/docker.slice/docker-workload.slice/docker-{container_id}.scope"
        ),
        "health": "healthy",
        "id": container_id,
        "imageArchitecture": "arm64",
        "imageConfigId": image_id,
        "imageOs": "linux",
        "limits": {
            "CpuPeriod": 0,
            "CpuQuota": 0,
            "Memory": 268435456,
            "MemorySwap": 536870912,
            "NanoCpus": 500000000,
            "PidsLimit": 96,
        },
        "name": f"weather-{role}-1",
        "pid": 2000 + ordinal,
        "processStartTicks": str(3000 + ordinal),
        "repoDigest": f"example/{role}@sha256:{format(ordinal + 10, 'x') * 64}",
        "revisionLabel": (
            "0bccbaf28de39b68a11f24e09661f1edf842c105" if role == "web" else None
        ),
        "running": True,
        "startedAt": f"2026-11-20T19:47:1{ordinal}.123456789Z",
    }


# build one complete enriched genesis receipt with the prior actual schema
def genesis_receipt():
    return {
        "allIdentitiesStable": True,
        "capturedCompletedAt": "2026-11-27T18:49:42.116980+00:00",
        "capturedStartedAt": "2026-11-27T18:49:41.181647+00:00",
        "collectorSha256": "c" * 64,
        "containers": {
            role: container_identity(role, ordinal)
            for ordinal, role in enumerate(
                ("web", "api", "worker", "postgres", "cloudflared"), start=1
            )
        },
        "contractVersion": renewal.LIVE_CONTRACT_VERSION,
        "evidenceClass": "actual-read-only-ssh-observation",
        "host": {
            "architecture": "aarch64",
            "bootId": "e4fd26ea-d56b-4dcd-8224-094d0ae8f733",
            "cgroupVersion": "2",
            "dockerVersion": "26.1.5+dfsg1",
            "hostname": "blueberry",
            "kernel": "6.12.75+rpt-rpi-v8",
            "machineIdSha256": "b" * 64,
        },
        "migrationCount": 23,
        "migrationLedgerSha256": "e" * 64,
        "observedReleaseEnvironmentSha256": "d" * 64,
        "readOnly": True,
        "release": "2026.11.04-6",
        "releaseImages": {
            "CLOUDFLARED_IMAGE": "example/cloudflared@sha256:" + "1" * 64,
            "POSTGRES_IMAGE": "postgres@sha256:" + "2" * 64,
            "WEATHER_CONTROL_PLANE_SHA256": "3" * 64,
            "WEATHER_CONTROL_PLANE_VERSION": "17",
            "WEATHER_RELEASE": "2026.11.04-6",
            "WEATHER_SERVER_IMAGE": "example/server@sha256:" + "4" * 64,
            "WEATHER_WEB_IMAGE": "example/web@sha256:" + "5" * 64,
        },
        "schemaRelease": "2026.11.03-3",
        "schemaReleaseCommit": "7e045d5bc69969e9247440ce3b70744e1f9ef6c4",
        "sourceReleaseCommit": "0bccbaf28de39b68a11f24e09661f1edf842c105",
        "sshHostAlias": "blueberry",
    }


# derive one fresh exact original collector object from genesis
def observed_receipt(genesis, *, age_seconds=1):
    observed = {
        key: copy.deepcopy(value)
        for key, value in genesis.items()
        if key not in renewal.ENRICHMENT_FIELDS
    }
    observed["capturedStartedAt"] = (
        NOW - datetime.timedelta(seconds=age_seconds + 1)
    ).isoformat()
    observed["capturedCompletedAt"] = (
        NOW - datetime.timedelta(seconds=age_seconds)
    ).isoformat()
    return observed


class ColdLiveRenewalRegression(unittest.TestCase):
    """Keep the live renewal source closed and secret-safe."""

    # create one private local secret fixture and independently pinned source inputs
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.config = self.root / "config"
        self.config.mkdir(mode=0o700)
        self.secret = self.config / "host-login.env"
        self.secret.write_text(f"ANSEL_HOST_PASSWORD='{SECRET}'\n")
        self.secret.chmod(0o600)
        self.collector_raw = b"print('reviewed collector test fixture')\n"
        self.genesis = genesis_receipt()
        self.genesis["collectorSha256"] = sha256(self.collector_raw)
        self.genesis_raw = collector_bytes(self.genesis)

    # remove one isolated local test fixture
    def tearDown(self):
        self.temporary.cleanup()

    # run one renewal only through an injected subprocess result
    def run_renewal(self, stdout, *, stderr=b"", returncode=0):
        calls = []

        # retain the exact staged command and protected stdin for assertions
        def execute(argv, input_bytes, timeout_seconds):
            calls.append((argv, input_bytes, timeout_seconds))
            return SimpleNamespace(
                returncode=returncode,
                stderr=stderr,
                stdout=stdout,
            )

        with (
            patch.object(renewal, "COLLECTOR_SHA256", sha256(self.collector_raw)),
            patch.object(renewal, "GENESIS_SHA256", sha256(self.genesis_raw)),
            patch.object(renewal, "SUDO_PASSWORD_FILE", self.secret),
        ):
            result = renewal.renew_live_receipt(
                self.collector_raw,
                self.genesis_raw,
                self.secret,
                now=NOW,
                execute=execute,
            )
        return result, calls

    # retain the independently reviewed source and genesis pins
    def test_pins_proven_actual_collector_and_genesis(self):
        self.assertEqual(
            renewal.COLLECTOR_SHA256,
            "7c774ed13e101855d4b8269f2aa3e87d2d5cf91c6f4bc5c03943a0b22983bb7e",
        )
        self.assertEqual(
            renewal.GENESIS_SHA256,
            "7d912b1d7cbd36cb6d835ae18b72fd13680d7de19c32fb79471dbabd07bd4d44",
        )
        self.assertEqual(
            renewal.SOURCE_RELEASE_COMMIT,
            "0bccbaf28de39b68a11f24e09661f1edf842c105",
        )
        self.assertEqual(
            renewal.SCHEMA_RELEASE_COMMIT,
            "7e045d5bc69969e9247440ce3b70744e1f9ef6c4",
        )

    # produce one canonical enriched renewal while keeping the secret off every result
    def test_renews_exact_actual_shape_with_strict_blueberry_command(self):
        observed = observed_receipt(self.genesis)
        raw_stdout = collector_bytes(observed)
        result, calls = self.run_renewal(raw_stdout)

        self.assertEqual(len(calls), 1)
        argv, input_bytes, timeout_seconds = calls[0]
        self.assertEqual(
            argv[:-1],
            (
                renewal.SSH_PATH,
                "-T",
                "-o",
                "BatchMode=yes",
                "-o",
                "IdentitiesOnly=yes",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                "ConnectTimeout=10",
                "blueberry",
            ),
        )
        self.assertIn("/usr/bin/sudo -k -S", argv[-1])
        self.assertIn("/usr/bin/python3 -c", argv[-1])
        self.assertIn(sha256(self.collector_raw), argv[-1])
        self.assertNotIn(SECRET, " ".join(argv))
        self.assertNotIn(self.collector_raw.decode(), " ".join(argv))
        self.assertEqual(input_bytes, SECRET.encode() + b"\n" + self.collector_raw)
        self.assertEqual(timeout_seconds, renewal.COMMAND_TIMEOUT_SECONDS)
        self.assertEqual(result["remoteRawStdout"], raw_stdout)
        self.assertEqual(
            result["receipt"]["collectorSha256"], sha256(self.collector_raw)
        )
        self.assertEqual(result["receipt"]["sshHostAlias"], "blueberry")
        self.assertEqual(
            result["receipt"]["sourceReleaseCommit"],
            self.genesis["sourceReleaseCommit"],
        )
        self.assertEqual(
            renewal.stable_live_identity(result["receipt"]),
            renewal.stable_live_identity(self.genesis),
        )
        self.assertEqual(
            result["receiptRaw"], renewal.canonical_bytes(result["receipt"])
        )
        self.assertEqual(result["receiptSha256"], sha256(result["receiptRaw"]))
        self.assertEqual(result["commandStatus"]["stderrBytes"], 0)
        self.assertEqual(result["commandStatus"]["stdoutSha256"], sha256(raw_stdout))
        self.assertNotIn("timedOut", result["commandStatus"])
        self.assertNotIn(SECRET, repr(result))

    # sample freshness only after the physical collector execution has completed
    def test_samples_callable_wall_clock_after_remote_completion(self):
        completed_time = NOW + datetime.timedelta(seconds=5)
        observed = observed_receipt(self.genesis)
        observed["capturedStartedAt"] = (
            completed_time - datetime.timedelta(seconds=2)
        ).isoformat()
        observed["capturedCompletedAt"] = (
            completed_time - datetime.timedelta(seconds=1)
        ).isoformat()
        events = []

        # complete the injected physical command before allowing any wall sample
        def execute(_argv, _input_bytes, _timeout_seconds):
            events.append("execute")
            return SimpleNamespace(
                returncode=0,
                stderr=b"",
                stdout=collector_bytes(observed),
            )

        # prove the renewal did not sample the old pre-command instant
        def wall_clock():
            self.assertEqual(events, ["execute"])
            events.append("clock")
            return completed_time

        with (
            patch.object(renewal, "COLLECTOR_SHA256", sha256(self.collector_raw)),
            patch.object(renewal, "GENESIS_SHA256", sha256(self.genesis_raw)),
            patch.object(renewal, "SUDO_PASSWORD_FILE", self.secret),
        ):
            result = renewal.renew_live_receipt(
                self.collector_raw,
                self.genesis_raw,
                self.secret,
                now=wall_clock,
                execute=execute,
            )
        self.assertEqual(events, ["execute", "clock"])
        self.assertEqual(
            result["receipt"]["capturedCompletedAt"],
            observed["capturedCompletedAt"],
        )

    # pin the remote wrapper to hash collector stdin before compile
    def test_remote_wrapper_hashes_before_compile_and_command_is_closed(self):
        command = renewal.build_live_renewal_command()
        remote = command[-1]
        self.assertLess(
            renewal.REMOTE_WRAPPER.index("hashlib.sha256"),
            renewal.REMOTE_WRAPPER.index("compile("),
        )
        self.assertEqual(command[-2], "blueberry")
        self.assertNotIn("ProxyCommand", remote)
        self.assertNotIn("StrictHostKeyChecking=no", " ".join(command))
        self.assertNotIn("bash", remote)

    # hard-cap local child output before it can consume unbounded memory
    def test_bounded_executor_custodies_oversized_local_child_prefix(self):
        script = (
            f"import os;os.write(1,b'x'*{renewal.MAX_STDOUT_BYTES});os.write(1,b'y')"
        )
        completed = renewal.execute_live_renewal(
            (renewal.REMOTE_PYTHON, "-c", script),
            b"",
            5,
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(len(completed.stdout), renewal.MAX_STDOUT_BYTES)
        self.assertEqual(completed.stdout[:16], b"x" * 16)
        self.assertLessEqual(len(completed.stderr), renewal.MAX_STDOUT_BYTES)

    # retain bounded timeout stdout without ever reflecting protected stdin
    def test_bounded_executor_timeout_retains_partial_without_input_secret(self):
        script = "import os,time;os.write(1,b'partial\\n');time.sleep(2)"
        with self.assertRaises(subprocess.TimeoutExpired) as captured:
            renewal.execute_live_renewal(
                (renewal.REMOTE_PYTHON, "-c", script),
                SECRET.encode(),
                0.05,
            )
        self.assertEqual(captured.exception.output, b"partial\n")
        self.assertLessEqual(len(captured.exception.stderr), renewal.MAX_STDOUT_BYTES)
        self.assertNotIn(SECRET, repr(captured.exception))
        self.assertNotIn(SECRET, repr(captured.exception.output))

    # reject duplicate members malformed UTF-8 and non-object output from the mock command
    def test_rejects_malformed_remote_stdout_before_enrichment(self):
        cases = {
            "duplicate": b'{"readOnly":true,"readOnly":true}\n',
            "bad utf8": b"\xff\n",
            "array": b"[]\n",
            "nonfinite": b'{"value":NaN}\n',
        }
        # exercise every malformed byte family through the injected subprocess seam
        for label, raw in cases.items():
            with (
                self.subTest(label=label),
                self.assertRaises(renewal.RenewalError) as captured,
            ):
                self.run_renewal(raw)
            self.assertEqual(
                captured.exception.failure["failureKind"], "malformed-output"
            )
            self.assertEqual(captured.exception.failure["remoteRawStdout"], raw)
            self.assertEqual(
                captured.exception.failure["commandStatus"]["stdoutSha256"],
                sha256(raw),
            )

    # reject noncanonical or oversized command output instead of normalizing it
    def test_rejects_noncanonical_and_out_of_bounds_command_output(self):
        observed = observed_receipt(self.genesis)
        noncanonical = json.dumps(observed, sort_keys=True).encode("utf-8")
        oversized_stdout = b"x" * (renewal.MAX_STDOUT_BYTES + 1)
        oversized_stderr = b"x" * (renewal.MAX_STDERR_BYTES + 1)
        cases = {
            "noncanonical": (noncanonical, b""),
            "oversized stdout": (oversized_stdout, b""),
            "oversized stderr": (collector_bytes(observed), oversized_stderr),
        }
        # exercise each output boundary through the injected subprocess seam
        for label, (stdout, stderr) in cases.items():
            with (
                self.subTest(label=label),
                self.assertRaises(renewal.RenewalError) as captured,
            ):
                self.run_renewal(stdout, stderr=stderr)
            failure = captured.exception.failure
            self.assertIsNotNone(failure)
            # retain only the fixed stdout prefix when the remote stream exceeds it
            if label == "oversized stdout":
                self.assertEqual(
                    len(failure["remoteRawStdout"]), renewal.MAX_STDOUT_BYTES
                )
                self.assertEqual(failure["commandStatus"]["stdoutTruncated"], True)

    # reject identity drift or loss of the collector's read-only stability proof
    def test_rejects_drift_and_non_read_only_collector_results(self):
        cases = {}
        drift = observed_receipt(self.genesis)
        drift["containers"]["api"]["pid"] += 1
        cases["identity drift"] = drift
        writable = observed_receipt(self.genesis)
        writable["readOnly"] = False
        cases["not read only"] = writable
        unstable = observed_receipt(self.genesis)
        unstable["allIdentitiesStable"] = False
        cases["unstable"] = unstable
        wrong_class = observed_receipt(self.genesis)
        wrong_class["evidenceClass"] = "claimed-read-only-observation"
        cases["wrong class"] = wrong_class
        # reject every authority loss before returning canonical bytes
        for label, value in cases.items():
            raw = collector_bytes(value)
            with (
                self.subTest(label=label),
                self.assertRaises(renewal.RenewalError) as captured,
            ):
                self.run_renewal(raw)
            self.assertEqual(
                captured.exception.failure["failureKind"], "identity-drift"
            )
            self.assertEqual(captured.exception.failure["remoteRawStdout"], raw)

    # admit the exact inclusive freshness limit required by the phase
    def test_accepts_exact_600_second_freshness_boundary(self):
        observed = observed_receipt(self.genesis, age_seconds=600)
        result, _calls = self.run_renewal(collector_bytes(observed))
        self.assertEqual(
            result["receipt"]["capturedCompletedAt"],
            (NOW - datetime.timedelta(seconds=600)).isoformat(),
        )

    # reject stale and future capture clocks at the fixed 600-second boundary
    def test_rejects_stale_future_and_reversed_capture_time(self):
        stale = observed_receipt(self.genesis, age_seconds=601)
        future = observed_receipt(self.genesis, age_seconds=-1)
        reversed_clock = observed_receipt(self.genesis)
        reversed_clock["capturedStartedAt"] = (
            NOW + datetime.timedelta(seconds=1)
        ).isoformat()
        # keep every invalid clock fail-closed
        for label, value in {
            "stale": stale,
            "future": future,
            "reversed": reversed_clock,
        }.items():
            with self.subTest(label=label), self.assertRaises(renewal.RenewalError):
                self.run_renewal(collector_bytes(value))

    # never reflect remote stderr or the protected password in failures
    def test_command_failure_exposes_only_generic_secret_safe_error(self):
        observed = observed_receipt(self.genesis)
        with self.assertRaises(renewal.RenewalError) as captured:
            self.run_renewal(
                collector_bytes(observed),
                stderr=SECRET.encode(),
                returncode=1,
            )
        self.assertEqual(str(captured.exception), "live renewal command failed")
        failure = captured.exception.failure
        self.assertEqual(failure["failureKind"], "nonzero-or-stderr")
        self.assertEqual(failure["commandStatus"]["stderrBytes"], len(SECRET))
        self.assertIsNone(failure["commandStatus"]["stderrSha256"])
        self.assertEqual(failure["commandStatus"]["stderrSuppressed"], True)
        self.assertEqual(failure["commandStatus"]["stdoutSuppressed"], False)
        self.assertNotIn("stderr", failure)
        self.assertNotIn(SECRET, str(captured.exception))
        self.assertNotIn(SECRET, repr(captured.exception))
        self.assertNotIn(SECRET, repr(failure))
        self.assertNotIn(sha256(SECRET.encode()), repr(failure))

    # suppress a remote reflection of the protected password from typed custody
    def test_failure_never_retains_password_reflected_on_stdout(self):
        raw = SECRET.encode()
        with self.assertRaises(renewal.RenewalError) as captured:
            self.run_renewal(raw)
        failure = captured.exception.failure
        self.assertEqual(failure["remoteRawStdout"], b"")
        self.assertIsNone(failure["remoteRawStdoutSha256"])
        self.assertIsNone(failure["commandStatus"]["stdoutSha256"])
        self.assertEqual(failure["failureKind"], "secret-reflection")
        self.assertEqual(failure["commandStatus"]["stdoutSuppressed"], True)
        self.assertEqual(failure["commandStatus"]["stderrSuppressed"], False)
        self.assertNotIn(SECRET, repr(captured.exception))
        self.assertNotIn(SECRET, repr(failure))
        self.assertNotIn(sha256(SECRET.encode()), repr(failure))

    # reject source genesis and secret authority before any subprocess call
    def test_rejects_unpinned_source_genesis_and_unsafe_secret_file(self):
        execute = Mock()
        with self.assertRaisesRegex(renewal.RenewalError, "collector source digest"):
            renewal.renew_live_receipt(
                b"changed collector\n",
                self.genesis_raw,
                self.secret,
                now=NOW,
                execute=execute,
            )
        execute.assert_not_called()
        with (
            patch.object(renewal, "COLLECTOR_SHA256", sha256(self.collector_raw)),
            self.assertRaisesRegex(renewal.RenewalError, "genesis digest"),
        ):
            renewal.renew_live_receipt(
                self.collector_raw,
                self.genesis_raw + b" ",
                self.secret,
                now=NOW,
                execute=execute,
            )
        execute.assert_not_called()
        self.secret.chmod(0o644)
        with (
            patch.object(renewal, "COLLECTOR_SHA256", sha256(self.collector_raw)),
            patch.object(renewal, "GENESIS_SHA256", sha256(self.genesis_raw)),
            patch.object(renewal, "SUDO_PASSWORD_FILE", self.secret),
            self.assertRaisesRegex(renewal.RenewalError, "file authority"),
        ):
            renewal.renew_live_receipt(
                self.collector_raw,
                self.genesis_raw,
                self.secret,
                now=NOW,
                execute=execute,
            )
        execute.assert_not_called()

    # translate subprocess timeout without retaining command-controlled diagnostics
    def test_timeout_is_bounded_and_secret_safe(self):
        observed = observed_receipt(self.genesis)

        # raise only the standard timeout class through the injected seam
        def timeout(_argv, _input_bytes, timeout_seconds):
            raise subprocess.TimeoutExpired(
                "ssh",
                timeout_seconds,
                output=b"partial collector stdout\n",
                stderr=SECRET.encode(),
            )

        with (
            patch.object(renewal, "COLLECTOR_SHA256", sha256(self.collector_raw)),
            patch.object(renewal, "GENESIS_SHA256", sha256(self.genesis_raw)),
            patch.object(renewal, "SUDO_PASSWORD_FILE", self.secret),
            self.assertRaises(renewal.RenewalError) as captured,
        ):
            renewal.renew_live_receipt(
                self.collector_raw,
                self.genesis_raw,
                self.secret,
                now=NOW,
                execute=timeout,
            )
        self.assertEqual(str(captured.exception), "live renewal command timed out")
        self.assertIsNone(captured.exception.__cause__)
        failure = captured.exception.failure
        self.assertEqual(failure["failureKind"], "timeout")
        self.assertEqual(failure["remoteRawStdout"], b"partial collector stdout\n")
        self.assertEqual(failure["commandStatus"]["timedOut"], True)
        self.assertEqual(failure["commandStatus"]["stderrBytes"], len(SECRET))
        self.assertIsNone(failure["commandStatus"]["stderrSha256"])
        self.assertEqual(failure["commandStatus"]["stderrSuppressed"], True)
        self.assertNotIn("stderr", failure)
        self.assertNotIn(SECRET, str(captured.exception))
        self.assertNotIn(SECRET, repr(failure))
        self.assertNotIn(sha256(SECRET.encode()), repr(failure))
        self.assertEqual(observed["readOnly"], True)


# run the isolated regression suite directly
if __name__ == "__main__":
    unittest.main()
