#!/usr/bin/env python3
"""Exercise the ordered cold-phase runner without host or benchmark actions."""

import contextlib
import datetime
import hashlib
import importlib.util
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

CONTROLLER_SCRIPT = Path(__file__).with_name(
    "native-benchmark-fresh-cold-controller.py"
)
RUNNER_SCRIPT = Path(__file__).with_name("native-benchmark-fresh-cold-phase-runner.py")
RENEWAL_HELPER_SCRIPT = Path(__file__).with_name(
    "native-benchmark-cold-live-renewal.py"
)
RENEWAL_COLLECTOR = b"# synthetic collector exercised only through an injected callback\n"
CONTROLLER_SPEC = importlib.util.spec_from_file_location(
    "fresh_cold_controller_for_phase_test", CONTROLLER_SCRIPT
)
CONTROLLER = importlib.util.module_from_spec(CONTROLLER_SPEC)
CONTROLLER_SPEC.loader.exec_module(CONTROLLER)
RUNNER_SPEC = importlib.util.spec_from_file_location(
    "fresh_cold_phase_runner_tested", RUNNER_SCRIPT
)
RUNNER = importlib.util.module_from_spec(RUNNER_SPEC)
RUNNER_SPEC.loader.exec_module(RUNNER)
UTC = datetime.timezone.utc
BASE_TIME = datetime.datetime(2026, 11, 28, 18, 0, tzinfo=UTC)


# encode one canonical test object


def canonical(value):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


# calculate one exact test digest


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


# build one exact injected evidence budget observation
def budget_usage(byte_count, phase_members=0, warm_members=0):
    return {
        "bytes": byte_count,
        "phaseMembers": phase_members,
        "warmMembers": warm_members,
    }


# publish one private test artifact


def write_private(path, raw):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(0o600)
    return sha256(raw)


# build one actual-order independently hashed phase plan


def build_plan(source_digests):
    attempts = []
    # derive every test row from the controller's exact closed schedule
    for ordinal, attempt_id in enumerate(CONTROLLER.ALL_COLD_ATTEMPTS, start=1):
        spec = CONTROLLER.cold_attempt_spec(attempt_id)
        attempts.append(
            {
                "attemptId": attempt_id,
                "attemptRowSha256": sha256(f"row:{attempt_id}".encode()),
                "ordinal": ordinal,
                "proofKind": spec.proof_kind,
                "stratum": spec.stratum,
            }
        )
    return {
        "attempts": attempts,
        "concurrency": 1,
        "contractVersion": RUNNER.PHASE_PLAN_VERSION,
        "fixtureId": CONTROLLER.FIXTURE_ID,
        "interAttemptDelayMs": 500,
        "maximumEvidenceBytes": RUNNER.MAXIMUM_EVIDENCE_BYTES,
        "nativeEligible": False,
        "noRetries": True,
        "officialTarget": None,
        "phaseGate": RUNNER.PHASE_GATE,
        "sources": source_digests,
    }


# create one complete local phase source fixture


def phase_fixture(root, *, live_age_seconds=20):
    repository = root / "repository"
    evidence = repository / ".omx" / "evidence"
    evidence.mkdir(mode=0o700, parents=True)
    warm_root = root / "warm"
    warm_root.mkdir(mode=0o700)
    warm_raw = {
        "warmFinalSealSha256": b"warm terminal seal\n",
        "warmManifestSha256": canonical({"kind": "warm-manifest"}),
        "warmPlanSha256": canonical([{"attemptId": "warm-test"}]),
        "warmRunJournalSha256": b'{"phase":"started"}\n{"phase":"finished"}\n',
        "warmSourceInitialSealSha256": b"reviewed warm source closure\n",
    }
    warm_paths = {
        "warmFinalSealSha256": warm_root / "SHA256SUMS",
        "warmManifestSha256": warm_root / "manifest.json",
        "warmPlanSha256": warm_root / "plan.json",
        "warmRunJournalSha256": warm_root / "run.jsonl",
        "warmSourceInitialSealSha256": (warm_root / "source-initial.SHA256SUMS"),
    }
    genesis = {
        "capturedCompletedAt": BASE_TIME.isoformat(),
        "capturedStartedAt": (BASE_TIME - datetime.timedelta(seconds=1)).isoformat(),
        "collectorSha256": sha256(RENEWAL_COLLECTOR),
        "contractVersion": "weather-backend-direct-live-observation/v1",
        "sshHostAlias": "blueberry",
        "host": {"hostname": "blueberry", "architecture": "aarch64"},
    }
    genesis_raw = canonical(genesis)
    sources = {
        "attemptSealHelperSha256": "1" * 64,
        "controllerSha256": "2" * 64,
        "initialLiveReceiptSha256": "0" * 64,
        "liveCollectorSha256": sha256(RENEWAL_COLLECTOR),
        "liveRenewalGenesisSha256": sha256(genesis_raw),
        "liveRenewalHelperSha256": sha256(RENEWAL_HELPER_SCRIPT.read_bytes()),
        "masterSourceBundleSha256": "4" * 64,
        "masterSourceReceiptSha256": "5" * 64,
        "phaseRunnerSha256": "f" * 64,
        "priorStartSha256": "6" * 64,
        "rawCustodySha256": "7" * 64,
        "stageBundleSha256": "8" * 64,
        "stageManifestSha256": "9" * 64,
        "stageReceiptSha256": "a" * 64,
        "transportSha256": "b" * 64,
    }
    # bind all actual warm fixture bytes into the independent plan
    for field, path in warm_paths.items():
        sources[field] = write_private(path, warm_raw[field])
    sources["warmRunTerminalSha256"] = sha256(b'{"phase":"finished"}\n')
    live = dict(genesis)
    live["capturedCompletedAt"] = (
        BASE_TIME - datetime.timedelta(seconds=live_age_seconds)
    ).isoformat()
    live["capturedStartedAt"] = (
        BASE_TIME - datetime.timedelta(seconds=live_age_seconds + 1)
    ).isoformat()
    live_path = root / "live.json"
    live_raw = canonical(live)
    sources["initialLiveReceiptSha256"] = write_private(live_path, live_raw)
    plan = build_plan(sources)
    plan_path = root / "phase-plan.json"
    plan_raw = canonical(plan)
    write_private(plan_path, plan_raw)
    helper = root / "attempt-seal-helper.py"
    write_private(helper, b"# exact reviewed helper\n")
    renewal_evidence = repository / RUNNER.RENEWAL_EVIDENCE_RELATIVE
    renewal_evidence.mkdir(mode=0o700, parents=True)
    collector = renewal_evidence / "collect.py"
    write_private(collector, RENEWAL_COLLECTOR)
    scripts = repository / "scripts"
    scripts.mkdir(mode=0o700)
    renewal_helper = scripts / "native-benchmark-cold-live-renewal.py"
    write_private(renewal_helper, RENEWAL_HELPER_SCRIPT.read_bytes())
    renewal_genesis = renewal_evidence / "direct-live-status.json"
    write_private(renewal_genesis, genesis_raw)
    config = RUNNER.PhaseConfig(
        repository=repository,
        phase_root=(evidence / "blueberry-native-slot01-cold-phase-20261128-182300"),
        plan_path=plan_path,
        warm_root=warm_root,
        stage_manifest=root / "stage-manifest.json",
        stage_bundle=root / "stage.tar",
        stage_receipt=root / "stage-receipt.json",
        live_receipt=live_path,
        live_collector=collector,
        renewal_helper=renewal_helper,
        renewal_genesis=renewal_genesis,
        prior_start=root / "prior-start.json",
        attempt_seal_helper=helper,
        sudo_password_file=root / "host-login.env",
        known_hosts_file=root / "known_hosts",
    )
    context = RUNNER.PhaseContext(
        phase_plan_sha256=sha256(plan_raw),
        phase_runner_sha256=sources["phaseRunnerSha256"],
        renewal_helper_sha256=sources["liveRenewalHelperSha256"],
        renewal_genesis_sha256=sources["liveRenewalGenesisSha256"],
        controller_sha256=sources["controllerSha256"],
        attempt_seal_helper_sha256=sources["attemptSealHelperSha256"],
    )
    return config, context, plan, live


# build one exact helper-shaped command status
def renewal_command_status(
    raw_stdout,
    *,
    failure=False,
    timed_out=False,
    stdout_suppressed=False,
    stderr_suppressed=False,
    stdout_bytes=None,
    stderr_bytes=0,
):
    status = {
        "argvSha256": "a" * 64,
        "exitCode": None if timed_out else 0,
        "stderrBytes": stderr_bytes,
        "stderrSha256": None if stderr_suppressed else sha256(b""),
        "stdoutBytes": len(raw_stdout) if stdout_bytes is None else stdout_bytes,
        "stdoutSha256": None if stdout_suppressed else sha256(raw_stdout),
        "timeoutSeconds": 120,
    }
    # add only the helper's typed failure custody members when requested
    if failure:
        status.update(
            {
                "stdoutRetainedBytes": len(raw_stdout),
                "stdoutSuppressed": stdout_suppressed,
                "stdoutTruncated": False,
                "stderrSuppressed": stderr_suppressed,
            }
        )
        # distinguish one bounded timeout from other helper failures
        if timed_out:
            status["timedOut"] = True
    return status


# build one exact helper success with a fresh stable receipt
def renewal_success(plan, live):
    receipt = json.loads(json.dumps(live))
    receipt["capturedStartedAt"] = (
        BASE_TIME - datetime.timedelta(seconds=2)
    ).isoformat()
    receipt["capturedCompletedAt"] = (
        BASE_TIME - datetime.timedelta(seconds=1)
    ).isoformat()
    receipt_raw = canonical(receipt)
    remote_raw = b'{\n  "actualReadOnlyCollector": true\n}\n'
    return {
        "collectorSha256": plan["sources"]["liveCollectorSha256"],
        "commandStatus": renewal_command_status(remote_raw),
        "contractVersion": "weather-native-cold-live-renewal/v1",
        "genesisSha256": plan["sources"]["liveRenewalGenesisSha256"],
        "receipt": receipt,
        "receiptRaw": receipt_raw,
        "receiptSha256": sha256(receipt_raw),
        "remoteRawStdout": remote_raw,
        "remoteRawStdoutSha256": sha256(remote_raw),
        "sshHostAlias": "blueberry",
    }


# build one exact helper failure with bounded raw stdout and no raw stderr
def renewal_failure(
    plan,
    kind,
    raw_stdout,
    *,
    timed_out=False,
    stdout_suppressed=False,
    stderr_suppressed=False,
    stdout_bytes=None,
    stderr_bytes=0,
):
    return {
        "collectorSha256": plan["sources"]["liveCollectorSha256"],
        "commandStatus": renewal_command_status(
            raw_stdout,
            failure=True,
            timed_out=timed_out,
            stdout_suppressed=stdout_suppressed,
            stderr_suppressed=stderr_suppressed,
            stdout_bytes=stdout_bytes,
            stderr_bytes=stderr_bytes,
        ),
        "contractVersion": "weather-native-cold-live-renewal-failure/v1",
        "failureKind": kind,
        "genesisSha256": plan["sources"]["liveRenewalGenesisSha256"],
        "remoteRawStdout": raw_stdout,
        "remoteRawStdoutSha256": None if stdout_suppressed else sha256(raw_stdout),
        "sshHostAlias": "blueberry",
    }


class FakePhase:
    """Provide deterministic admission, execution, seal, lock, and time fakes."""

    def __init__(self, config, plan):
        self.config = config
        self.plan = plan
        self.events = []
        self.execute_ordinals = []
        self.sleep_calls = []
        self.lock_entries = 0
        self.lock_exits = 0
        self.complete_markers = set()
        self.http_error_ordinals = set()
        self.crash_ordinal = None
        self.incomplete_crash = False
        self.source_bindings = {}

    # retain one exact outer lock around all replay and execution
    @contextlib.contextmanager
    def lock(self, _context):
        self.lock_entries += 1
        self.events.append("lock-enter")
        try:
            yield {"path": "test-resource-heavy.lock", "sha256": "d" * 64}
        finally:
            self.events.append("lock-exit")
            self.lock_exits += 1

    # admit before the durable grant or any workload evidence exists
    def admit(self, attempt_config, attempt_context, _now):
        ordinal = int(attempt_config.capture_id.rsplit("-", 1)[1])
        grant = self.config.phase_root / "grants" / f"{ordinal:04d}.json"
        # prove the runner never grants before local admission
        if grant.exists():
            raise AssertionError("grant existed before local admission")
        # require the runner to propagate its independently checked plan digest
        if attempt_context.phase_plan_sha256 != sha256(canonical(self.plan)):
            raise AssertionError("phase plan was not independently bound")
        self.events.append(f"admit:{ordinal}")
        return SimpleNamespace(
            config=attempt_config,
            source_binding_sha256=self.source_bindings.get(ordinal, "d" * 64),
        )

    # materialize only a private fake attempt after its exact outer grant
    def execute(self, admitted, _lock_identity, grant_raw):
        ordinal = int(admitted.config.capture_id.rsplit("-", 1)[1])
        outer_grant = self.config.phase_root / "grants" / f"{ordinal:04d}.json"
        # prove execution sees the exact already durable outer grant
        if outer_grant.read_bytes() != grant_raw:
            raise AssertionError("outer grant bytes changed before execution")
        attempt_root = admitted.config.evidence_root
        attempt_root.mkdir(mode=0o700)
        write_private(attempt_root / "phase-grant.json", grant_raw)
        self.events.append(f"execute:{ordinal}")
        self.execute_ordinals.append(ordinal)
        # leave an intentionally unsealed attempt for the no-retry branch
        if self.crash_ordinal == ordinal and self.incomplete_crash:
            raise KeyboardInterrupt("simulated process crash before completion")
        write_private(
            attempt_root / "complete.marker",
            (b"http-error\n" if ordinal in self.http_error_ordinals else b"complete\n"),
        )
        self.complete_markers.add(ordinal)
        # simulate a process death after a complete sealed attempt but before receipt
        if self.crash_ordinal == ordinal:
            raise KeyboardInterrupt("simulated process crash after completion")

    # return the exact reviewed helper summary shape in producer order
    def seal(self, attempt_root, **expected):
        ordinal = int(attempt_root.name.split("-", 2)[1])
        grant_raw = (attempt_root / "phase-grant.json").read_bytes()
        # require byte identity with the helper's caller-supplied grant
        if grant_raw != expected["expected_grant_raw"]:
            raise RUNNER.PhaseError("attempt grant differs")
        marker = attempt_root / "complete.marker"
        # refuse any attempt that never reached its fake complete seal
        if not marker.is_file():
            raise RUNNER.PhaseError("attempt is incomplete")
        # admit completed HTTP errors without treating them as incomplete transport
        if marker.read_bytes() not in {b"complete\n", b"http-error\n"}:
            raise RUNNER.PhaseError("attempt terminal classification differs")
        attempt_id = self.plan["attempts"][ordinal - 1]["attemptId"]
        # bind the fake helper call to the same identities as the real helper API
        if expected != {
            "expected_grant_raw": grant_raw,
            "expected_attempt_id": attempt_id,
            "expected_fixture_id": CONTROLLER.FIXTURE_ID,
            "proof_kind": self.plan["attempts"][ordinal - 1]["proofKind"],
            "expected_phase_gate": RUNNER.PHASE_GATE,
        }:
            raise RUNNER.PhaseError("helper expected identity differs")
        start_sha = sha256(f"start:{ordinal}".encode())
        stop_sha = sha256(f"stop:{ordinal}".encode())
        return {
            "attemptId": attempt_id,
            "contractVersion": ("weather-native-cold-phase-attempt-seal-validation/v1"),
            "fixtureId": CONTROLLER.FIXTURE_ID,
            "nativeEligible": False,
            "officialTarget": None,
            "phaseGate": RUNNER.PHASE_GATE,
            "phaseGrantSha256": sha256(grant_raw),
            "proofKind": self.plan["attempts"][ordinal - 1]["proofKind"],
            "rawCustodySummarySha256": sha256(f"custody:{ordinal}".encode()),
            "rawOutputSha256s": [start_sha, stop_sha],
            "rawSealSha256": sha256(f"seal:{ordinal}".encode()),
            "sealedMemberCount": 9,
            "sealedMemberSetSha256": sha256(f"members:{ordinal}".encode()),
            "semanticResourceProofSha256": sha256(f"semantic:{ordinal}".encode()),
            "terminalSha256": sha256(f"terminal:{ordinal}".encode()),
            "terminalResultSha256": sha256(f"result:{ordinal}".encode()),
            "totalEvidenceBytes": 4096,
        }

    # record exact requested pacing without waiting in tests
    def sleep(self, seconds):
        self.sleep_calls.append(seconds)


# run one fake phase using the production ordering and custody code


def run_fake(config, context, harness, **overrides):
    # fail if a fresh test unexpectedly crosses the physical renewal boundary
    def unexpected_renewal(*_args, **_kwargs):
        raise AssertionError("fresh test receipt should not renew")

    arguments = {
        "controller": CONTROLLER,
        "seal_validator": harness.seal,
        "renewal_callback": unexpected_renewal,
        "admit_attempt": harness.admit,
        "execute_attempt": harness.execute,
        "lock_factory": harness.lock,
        "monotonic": lambda: 100.0,
        "sleep": harness.sleep,
        "now": lambda: BASE_TIME,
        "source_recheck": lambda _config, _context: None,
    }
    arguments.update(overrides)
    return RUNNER.run_phase(config, context, **arguments)


class PhaseRunnerTests(unittest.TestCase):
    """Prove the outer runner's exact nonretry phase lifecycle."""

    # veto a phase before its first grant when the conservative reserve cannot fit
    def test_evidence_budget_vetoes_before_grant_and_terminalizes_without_retry(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            harness = FakePhase(config, plan)
            calls = []

            # admit the locked root but deny the first complete attempt reservation
            def measured(_config, maximum):
                calls.append(maximum)
                # admit both initial layout checks before the first attempt reserve
                if len(calls) <= 2:
                    return budget_usage(0)
                reserve = (
                    RUNNER.MAX_ATTEMPT_EVIDENCE_BYTES
                    + RUNNER.MAX_PHASE_ATTEMPT_OVERHEAD_BYTES
                )
                # deny the attempt reserve while leaving the fixed terminal reserve
                if len(calls) == 3:
                    return budget_usage(maximum - reserve + 1)
                # prove terminalization checks capacity before either terminal write
                if len(calls) == 4:
                    self.assertFalse((config.phase_root / "terminal.json").exists())
                    return budget_usage(
                        maximum - RUNNER.MAX_PHASE_TERMINAL_RESERVE_BYTES
                    )
                return budget_usage(maximum)

            with self.assertRaisesRegex(
                RUNNER.PhaseError,
                "attempt 1 pre-admission evidence budget forbids execution",
            ):
                run_fake(config, context, harness, budget_measure=measured)
            self.assertEqual(harness.execute_ordinals, [])
            self.assertNotIn("admit:1", harness.events)
            self.assertFalse((config.phase_root / "grants/0001.json").exists())
            terminal = json.loads((config.phase_root / "terminal.json").read_bytes())
            self.assertEqual(terminal["status"], "failed-no-retry")
            self.assertTrue((config.phase_root / "SHA256SUMS").is_file())
            self.assertEqual(len(calls), 5)
            self.assertEqual(
                plan["maximumEvidenceBytes"], RUNNER.MAXIMUM_EVIDENCE_BYTES
            )

    # reject near-cap existing evidence before writing a terminal or seal
    def test_initial_near_cap_phase_refusal_performs_no_write(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            RUNNER.phase_layout(config, canonical(plan), CONTROLLER, create=True)
            used = RUNNER.measure_evidence_usage(config, RUNNER.MAXIMUM_EVIDENCE_BYTES)
            filler = config.phase_root / "attempts/near-cap.bin"
            target = (
                RUNNER.MAXIMUM_EVIDENCE_BYTES
                - RUNNER.MAX_PHASE_TERMINAL_RESERVE_BYTES
                + 1
            )
            # create only sparse logical bytes for the exact reserve boundary
            with filler.open("xb") as handle:
                handle.truncate(target - used["bytes"])
            filler.chmod(0o600)
            # retain the exact pre-run file membership and sizes
            before = {
                path.relative_to(config.phase_root): path.stat().st_size
                for path in config.phase_root.rglob("*")
                if path.is_file()
            }
            harness = FakePhase(config, plan)
            with self.assertRaisesRegex(
                RUNNER.PhaseError, "initial phase evidence budget forbids mutation"
            ):
                run_fake(config, context, harness)
            # prove the refused run did not add or replace any phase artifact
            after = {
                path.relative_to(config.phase_root): path.stat().st_size
                for path in config.phase_root.rglob("*")
                if path.is_file()
            }
            self.assertEqual(after, before)
            self.assertFalse((config.phase_root / "terminal.json").exists())
            self.assertFalse((config.phase_root / "SHA256SUMS").exists())
            self.assertEqual(harness.execute_ordinals, [])

    # refuse insufficient initial capacity before allocating an absent phase root
    def test_initial_capacity_refusal_does_not_create_phase_layout(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            harness = FakePhase(config, plan)

            # deny only the complete fixed layout and terminal reserve admission
            def measured(_config, maximum):
                return budget_usage(
                    maximum - RUNNER.MAX_PHASE_INITIAL_LAYOUT_RESERVE_BYTES + 1
                )

            with self.assertRaisesRegex(
                RUNNER.PhaseError, "initial phase evidence budget forbids mutation"
            ):
                run_fake(config, context, harness, budget_measure=measured)
            self.assertFalse(config.phase_root.exists())
            self.assertEqual(harness.execute_ordinals, [])
            self.assertNotIn("admit:1", harness.events)

    # reject an unmeasurable pre-existing phase member without mutation
    def test_initial_invalid_phase_state_performs_no_write(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            RUNNER.phase_layout(config, canonical(plan), CONTROLLER, create=True)
            invalid = config.phase_root / "attempts/invalid-link"
            invalid.symlink_to(config.plan_path)
            before = {path.name for path in config.phase_root.iterdir()}
            harness = FakePhase(config, plan)
            with self.assertRaisesRegex(
                RUNNER.PhaseError, "initial phase evidence budget forbids mutation"
            ):
                run_fake(config, context, harness)
            self.assertEqual(
                {path.name for path in config.phase_root.iterdir()}, before
            )
            self.assertTrue(invalid.is_symlink())
            self.assertFalse((config.phase_root / "terminal.json").exists())
            self.assertFalse((config.phase_root / "SHA256SUMS").exists())
            self.assertEqual(harness.execute_ordinals, [])

    # refuse an exactly full member set without a partial terminal or seal
    def test_exact_full_member_set_reserves_no_partial_terminal(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            RUNNER.phase_layout(config, canonical(plan), CONTROLLER, create=True)
            harness = FakePhase(config, plan)
            # the empty initialized layout has exactly seven retained members
            with (
                mock.patch.object(RUNNER, "MAX_EVIDENCE_MEMBERS", 7),
                self.assertRaisesRegex(
                    RUNNER.PhaseError,
                    "initial phase evidence budget forbids mutation",
                ),
            ):
                run_fake(config, context, harness)
            self.assertFalse((config.phase_root / "terminal.json").exists())
            self.assertFalse((config.phase_root / "SHA256SUMS").exists())
            self.assertEqual(harness.execute_ordinals, [])

    # never recreate a root that disappeared before read-only layout validation
    def test_read_only_layout_validation_never_recreates_disappeared_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            RUNNER.phase_layout(config, canonical(plan), CONTROLLER, create=True)
            original_layout = RUNNER.phase_layout
            harness = FakePhase(config, plan)

            # remove the root after the run's existence check but before validation
            def disappear_then_validate(*args, **kwargs):
                self.assertFalse(kwargs["create"])
                shutil.rmtree(config.phase_root)
                return original_layout(*args, **kwargs)

            with (
                mock.patch.object(
                    RUNNER,
                    "phase_layout",
                    side_effect=disappear_then_validate,
                ),
                self.assertRaisesRegex(
                    RUNNER.PhaseError, "phase root creation state differs"
                ),
            ):
                run_fake(config, context, harness)
            self.assertFalse(config.phase_root.exists())
            self.assertEqual(harness.lock_entries, 0)

    # stop mocked recursive scans on the first member beyond their fixed bound
    def test_recursive_scanners_stop_before_exhausting_excess_members(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            metadata = SimpleNamespace(
                st_dev=1,
                st_ino=1,
                st_mode=0o100600,
                st_nlink=1,
                st_size=1,
                st_mtime_ns=1,
                st_ctime_ns=1,
            )

            # expose four entries and fail if a scanner requests an unbounded fifth
            def bounded_iterator(counter):
                # produce only the exact first excess member
                for ordinal in range(1, 6):
                    counter.append(ordinal)
                    # old eager sorting would consume this forbidden fifth member
                    if ordinal == 5:
                        raise AssertionError("scanner exhausted an unbounded iterator")
                    yield SimpleNamespace(
                        name=f"member-{ordinal}",
                        path=str(root / f"member-{ordinal}"),
                        stat=lambda follow_symlinks=False: metadata,
                    )

            snapshot_counter = []
            with (
                mock.patch.object(RUNNER, "MAX_EVIDENCE_MEMBERS", 3),
                mock.patch.object(
                    RUNNER.os,
                    "scandir",
                    return_value=contextlib.nullcontext(
                        bounded_iterator(snapshot_counter)
                    ),
                ),
                self.assertRaisesRegex(
                    RUNNER.PhaseError, "member count exceeds its bound"
                ),
            ):
                RUNNER.evidence_snapshot(
                    root, RUNNER.MAXIMUM_EVIDENCE_BYTES, "mock evidence"
                )
            self.assertEqual(snapshot_counter, [1, 2, 3, 4])
            seal_counter = []
            with (
                mock.patch.object(RUNNER, "MAX_EVIDENCE_MEMBERS", 3),
                mock.patch.object(
                    RUNNER.os,
                    "scandir",
                    return_value=contextlib.nullcontext(bounded_iterator(seal_counter)),
                ),
                self.assertRaisesRegex(
                    RUNNER.PhaseError, "member count exceeds its bound"
                ),
            ):
                RUNNER.seal_phase_root(root)
            self.assertEqual(seal_counter, [1, 2, 3, 4])
            self.assertFalse((root / "SHA256SUMS").exists())

    # measure both exact roots and reject an oversized logical member without allocation
    def test_recursive_evidence_measurement_is_stable_and_bounded(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, _context, plan, _live = phase_fixture(Path(temporary))
            RUNNER.phase_layout(config, canonical(plan), CONTROLLER, create=True)
            used = RUNNER.measure_evidence_usage(config, RUNNER.MAXIMUM_EVIDENCE_BYTES)
            expected = 0
            # total the same ordinary test fixture roots independently
            for root in (config.warm_root, config.phase_root):
                # include only retained regular test artifacts
                for path in root.rglob("*"):
                    # skip the phase layout directories
                    if path.is_file():
                        expected += path.stat().st_size
            self.assertEqual(used["bytes"], expected)
            oversized = config.phase_root / "attempts/oversized.bin"
            # count sparse logical bytes while keeping the test's disk use bounded
            with oversized.open("xb") as handle:
                handle.truncate(RUNNER.MAXIMUM_EVIDENCE_BYTES)
            oversized.chmod(0o600)
            with self.assertRaisesRegex(
                RUNNER.PhaseError, "phase evidence bytes exceed the phase cap"
            ):
                RUNNER.measure_evidence_usage(config, RUNNER.MAXIMUM_EVIDENCE_BYTES)

    # execute all exact app, process, and DB attempts under one lock
    def test_full_exact_order_one_lock_and_bound_receipt_chain(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            harness = FakePhase(config, plan)
            harness.http_error_ordinals.add(1)
            result = run_fake(config, context, harness)
            self.assertEqual(result["status"], "complete-nonpromotable")
            self.assertEqual(harness.execute_ordinals, list(range(1, 60)))
            self.assertEqual((harness.lock_entries, harness.lock_exits), (1, 1))
            self.assertEqual(
                [row["stratum"] for row in plan["attempts"]],
                ["application-cache-cold"] * 3
                + ["process-pool-cold"] * 28
                + ["db-os-cold"] * 28,
            )
            self.assertEqual(harness.events[0], "lock-enter")
            self.assertEqual(harness.events[-1], "lock-exit")
            # require admission before execution for every exact ordinal
            for ordinal in range(1, 60):
                self.assertLess(
                    harness.events.index(f"admit:{ordinal}"),
                    harness.events.index(f"execute:{ordinal}"),
                )
            previous = sha256((config.phase_root / "receipts/0000.json").read_bytes())
            # verify the complete previous-receipt chain and raw producer order
            for ordinal in range(1, 60):
                receipt_raw = (
                    config.phase_root / "receipts" / f"{ordinal:04d}.json"
                ).read_bytes()
                receipt = json.loads(receipt_raw)
                self.assertEqual(receipt["previousReceiptSha256"], previous)
                self.assertEqual(
                    receipt["rawOutputSha256s"],
                    [
                        sha256(f"start:{ordinal}".encode()),
                        sha256(f"stop:{ordinal}".encode()),
                    ],
                )
                previous = sha256(receipt_raw)
            self.assertTrue((config.phase_root / "SHA256SUMS").is_file())
            self.assertEqual(
                (
                    config.phase_root
                    / "attempts/attempt-0001-application-cache-cold/complete.marker"
                ).read_bytes(),
                b"http-error\n",
            )
            self.assertTrue((config.phase_root / "receipts/0001.json").is_file())
            self.assertEqual(len(harness.sleep_calls), 58)
            self.assertTrue(all(value == 0.5 for value in harness.sleep_calls))

    # close one successful diagnostic observation without granting a second attempt
    def test_one_attempt_diagnostic_is_sealed_and_cannot_continue(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            harness = FakePhase(config, plan)
            result = run_fake(replace(config, maximum_attempts=1), context, harness)
            self.assertEqual(result["attemptCount"], 1)
            self.assertEqual(
                result["status"], "diagnostic-prefix-complete-nonpromotable"
            )
            self.assertEqual(harness.execute_ordinals, [1])
            self.assertFalse((config.phase_root / "grants/0002.json").exists())
            self.assertTrue((config.phase_root / "SHA256SUMS").is_file())
            with self.assertRaisesRegex(RUNNER.PhaseError, "closed diagnostic prefix"):
                run_fake(config, context, harness)
            self.assertEqual(harness.execute_ordinals, [1])

    # recover one complete dangling attempt without executing it again
    def test_crash_resume_recovers_complete_dangling_attempt_without_retry(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            crashed = FakePhase(config, plan)
            crashed.crash_ordinal = 1
            with self.assertRaises(KeyboardInterrupt):
                run_fake(config, context, crashed)
            self.assertFalse((config.phase_root / "receipts/0001.json").exists())
            resumed = FakePhase(config, plan)
            result = run_fake(config, context, resumed)
            self.assertEqual(result["status"], "complete-nonpromotable")
            self.assertNotIn(1, resumed.execute_ordinals)
            self.assertEqual(resumed.execute_ordinals, list(range(2, 60)))
            self.assertTrue((config.phase_root / "receipts/0001.json").is_file())

    # abort one incomplete dangling grant and never enter its workload twice
    def test_incomplete_dangling_grant_is_terminal_and_never_retried(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            crashed = FakePhase(config, plan)
            crashed.crash_ordinal = 1
            crashed.incomplete_crash = True
            with self.assertRaises(KeyboardInterrupt):
                run_fake(config, context, crashed)
            resumed = FakePhase(config, plan)
            with self.assertRaisesRegex(
                RUNNER.PhaseError, "dangling phase grant forbids retry"
            ):
                run_fake(config, context, resumed)
            self.assertEqual(resumed.execute_ordinals, [])
            terminal = json.loads((config.phase_root / "terminal.json").read_bytes())
            self.assertEqual(terminal["status"], "failed-no-retry")
            self.assertTrue((config.phase_root / "SHA256SUMS").is_file())

    # recheck terminal state immediately after the outer resource lock is acquired
    def test_terminal_created_at_lock_boundary_prevents_all_workload(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            harness = FakePhase(config, plan)

            @contextlib.contextmanager
            def terminal_lock(_context):
                harness.lock_entries += 1
                harness.events.append("lock-enter")
                RUNNER.phase_layout(config, canonical(plan), CONTROLLER, create=True)
                RUNNER.abort_phase(config.phase_root, "injected lock boundary", 1)
                try:
                    yield {"path": "test-resource-heavy.lock"}
                finally:
                    harness.events.append("lock-exit")
                    harness.lock_exits += 1

            with self.assertRaisesRegex(
                RUNNER.PhaseError, "phase is terminal failed-no-retry"
            ):
                run_fake(config, context, harness, lock_factory=terminal_lock)
            self.assertEqual((harness.lock_entries, harness.lock_exits), (1, 1))
            self.assertEqual(harness.execute_ordinals, [])
            self.assertFalse(
                any(event.startswith("admit:") for event in harness.events)
            )

    # reject a changed prior receipt through the completed root digest closure
    def test_completed_phase_previous_receipt_tamper_is_rejected_before_lock(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            completed = FakePhase(config, plan)
            run_fake(config, context, completed)
            receipt = config.phase_root / "receipts/0001.json"
            receipt.write_bytes(receipt.read_bytes() + b" ")
            replay = FakePhase(config, plan)
            with self.assertRaisesRegex(
                RUNNER.PhaseError, "phase root seal digest closure differs"
            ):
                run_fake(config, context, replay)
            self.assertEqual(replay.lock_entries, 0)
            self.assertEqual(replay.execute_ordinals, [])

    # terminalize a tampered partial receipt chain before recovering later work
    def test_partial_previous_receipt_tamper_aborts_without_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            crashed = FakePhase(config, plan)
            crashed.crash_ordinal = 2
            with self.assertRaises(KeyboardInterrupt):
                run_fake(config, context, crashed)
            receipt_path = config.phase_root / "receipts/0001.json"
            receipt = json.loads(receipt_path.read_bytes())
            receipt["sourceBindingSha256"] = "f" * 64
            write_private(receipt_path, canonical(receipt))
            resumed = FakePhase(config, plan)
            with self.assertRaisesRegex(
                RUNNER.PhaseError, "settled phase receipt forbids execution"
            ):
                run_fake(config, context, resumed)
            self.assertEqual(resumed.execute_ordinals, [])
            terminal = json.loads((config.phase_root / "terminal.json").read_bytes())
            self.assertEqual(terminal["nextOrdinal"], 1)

    # retain one source-compatible mocked renewal before its exact grant admission
    def test_successful_renewal_retains_raw_status_and_receipt_custody(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, live = phase_fixture(
                Path(temporary), live_age_seconds=500
            )
            harness = FakePhase(config, plan)
            calls = []
            source_events = []

            # emulate only the approved helper API after the outer lock is held
            def renew(collector_raw, genesis_raw, password_file, *, now):
                self.assertEqual(harness.events, ["lock-enter"])
                source_events.append("renew")
                self.assertEqual(
                    sha256(collector_raw), plan["sources"]["liveCollectorSha256"]
                )
                self.assertEqual(sha256(genesis_raw), context.renewal_genesis_sha256)
                self.assertEqual(password_file, config.sudo_password_file)
                self.assertTrue(callable(now))
                calls.append(now())
                return renewal_success(plan, live)

            result = run_fake(
                config,
                context,
                harness,
                renewal_callback=renew,
                source_recheck=lambda _config, _context: source_events.append("check"),
            )
            self.assertEqual(result["status"], "complete-nonpromotable")
            self.assertEqual(calls, [BASE_TIME])
            renewal_index = source_events.index("renew")
            self.assertEqual(
                source_events[renewal_index - 1 : renewal_index + 2],
                ["check", "renew", "check"],
            )
            renewal_root = config.phase_root / "renewals/0001"
            self.assertEqual(
                {path.name for path in renewal_root.iterdir()},
                {
                    "command-status.json",
                    "receipt.json",
                    "remote.stdout",
                    "success.json",
                },
            )
            self.assertEqual(
                (renewal_root / "receipt.json").read_bytes(),
                (config.phase_root / "live-receipts/0001.json").read_bytes(),
            )
            self.assertLess(
                harness.events.index("lock-enter"), harness.events.index("admit:1")
            )
            replay = FakePhase(config, plan)
            run_fake(config, context, replay)
            self.assertEqual(replay.execute_ordinals, [])

    # retain a bounded timeout failure and abort before any attempt admission
    def test_renewal_timeout_retains_typed_failure_without_stderr(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(
                Path(temporary), live_age_seconds=500
            )
            harness = FakePhase(config, plan)
            raw_stdout = b"partial collector stdout\n"

            # raise one helper-shaped typed timeout after the deferred clock seam
            def renew(_collector, _genesis, _password_file, *, now):
                self.assertTrue(callable(now))
                error = RuntimeError("sanitized timeout")
                error.failure = renewal_failure(
                    plan,
                    "timeout",
                    raw_stdout,
                    timed_out=True,
                    stderr_suppressed=True,
                    stderr_bytes=24,
                )
                raise error

            with self.assertRaisesRegex(
                RUNNER.PhaseError, "phase live admission forbids retry"
            ):
                run_fake(config, context, harness, renewal_callback=renew)
            renewal_root = config.phase_root / "renewals/0001"
            self.assertEqual((renewal_root / "remote.stdout").read_bytes(), raw_stdout)
            self.assertTrue((renewal_root / "failure.json").is_file())
            self.assertFalse((renewal_root / "receipt.json").exists())
            self.assertFalse((renewal_root / "remote.stderr").exists())
            failure = json.loads((renewal_root / "failure.json").read_bytes())
            self.assertIsNone(failure["helperFailure"]["commandStatus"]["stderrSha256"])
            self.assertTrue(
                failure["helperFailure"]["commandStatus"]["stderrSuppressed"]
            )
            self.assertEqual(harness.execute_ordinals, [])
            self.assertNotIn("admit:1", harness.events)

    # suppress reflected protected stdout without retaining its bytes or digest
    def test_renewal_secret_reflection_retains_no_secret_or_secret_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(
                Path(temporary), live_age_seconds=500
            )
            harness = FakePhase(config, plan)
            reflected = b"test-only-reflected-password"

            # mirror the approved helper's fully suppressed reflection projection
            def renew(_collector, _genesis, _password_file, *, now):
                self.assertTrue(callable(now))
                error = RuntimeError("sanitized secret reflection")
                error.failure = renewal_failure(
                    plan,
                    "secret-reflection",
                    b"",
                    stdout_suppressed=True,
                    stdout_bytes=len(reflected),
                )
                raise error

            with self.assertRaisesRegex(
                RUNNER.PhaseError, "phase live admission forbids retry"
            ):
                run_fake(config, context, harness, renewal_callback=renew)
            renewal_root = config.phase_root / "renewals/0001"
            self.assertEqual((renewal_root / "remote.stdout").read_bytes(), b"")
            failure = json.loads((renewal_root / "failure.json").read_bytes())
            helper_failure = failure["helperFailure"]
            self.assertIsNone(helper_failure["remoteRawStdoutSha256"])
            self.assertIsNone(helper_failure["commandStatus"]["stdoutSha256"])
            # scan every sealed local artifact for the reflected input and its hash
            retained = b"".join(
                path.read_bytes()
                for path in config.phase_root.rglob("*")
                if path.is_file()
            )
            self.assertNotIn(reflected, retained)
            self.assertNotIn(sha256(reflected).encode(), retained)

    # retain the helper's actual identity-drift failure before terminal abort
    def test_renewal_identity_drift_aborts_before_admission_or_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(
                Path(temporary), live_age_seconds=500
            )
            harness = FakePhase(config, plan)
            raw_stdout = b'{\n  "driftedPid": 999\n}\n'

            # mirror the approved helper's typed identity-drift result
            def renew(_collector, _genesis, _password_file, *, now):
                self.assertTrue(callable(now))
                error = RuntimeError("sanitized identity drift")
                error.failure = renewal_failure(plan, "identity-drift", raw_stdout)
                raise error

            with self.assertRaisesRegex(
                RUNNER.PhaseError, "phase live admission forbids retry"
            ):
                run_fake(config, context, harness, renewal_callback=renew)
            failure = json.loads(
                (config.phase_root / "renewals/0001/failure.json").read_bytes()
            )
            self.assertEqual(failure["failureKind"], "identity-drift")
            self.assertEqual(harness.execute_ordinals, [])
            self.assertNotIn("admit:1", harness.events)
            self.assertTrue((config.phase_root / "terminal.json").is_file())

    # refuse a different reviewed source binding before the next durable grant
    def test_source_binding_drift_aborts_before_second_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            harness = FakePhase(config, plan)
            harness.source_bindings[2] = "e" * 64
            with self.assertRaisesRegex(
                RUNNER.PhaseError, "phase source binding forbids execution"
            ):
                run_fake(config, context, harness)
            self.assertEqual(harness.execute_ordinals, [1])
            self.assertFalse((config.phase_root / "grants/0002.json").exists())
            self.assertTrue((config.phase_root / "terminal.json").is_file())

    # load the actual approved renewal module without invoking physical I/O when fresh
    def test_actual_renewal_module_has_no_io_before_fresh_admission(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, context, plan, _live = phase_fixture(Path(temporary))
            harness = FakePhase(config, plan)
            result = run_fake(
                config,
                context,
                harness,
                renewal_callback=None,
                renewal_module=None,
            )
            self.assertEqual(result["status"], "complete-nonpromotable")
            self.assertEqual(list((config.phase_root / "renewals").iterdir()), [])

    # bind controller and helper bytes to independent expected source digests
    def test_execution_source_recheck_rejects_any_source_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, context, _plan, _live = phase_fixture(root)
            scripts = config.repository / "scripts"
            runner_raw = b"# reviewed phase runner\n"
            controller_raw = b"# reviewed controller\n"
            helper_raw = b"# reviewed seal helper\n"
            write_private(
                scripts / "native-benchmark-fresh-cold-phase-runner.py",
                runner_raw,
            )
            write_private(
                scripts / "native-benchmark-fresh-cold-controller.py",
                controller_raw,
            )
            write_private(config.attempt_seal_helper, helper_raw)
            exact_context = RUNNER.PhaseContext(
                phase_plan_sha256=context.phase_plan_sha256,
                phase_runner_sha256=sha256(runner_raw),
                renewal_helper_sha256=context.renewal_helper_sha256,
                renewal_genesis_sha256=context.renewal_genesis_sha256,
                controller_sha256=sha256(controller_raw),
                attempt_seal_helper_sha256=sha256(helper_raw),
            )
            # refuse the synthetic genesis under the real pin before exercising the local one
            with self.assertRaisesRegex(
                RUNNER.PhaseError, "phase executable source changed"
            ):
                RUNNER.recheck_execution_sources(config, exact_context)
            with mock.patch.object(RUNNER, "RENEWAL_GENESIS_SHA256", exact_context.renewal_genesis_sha256):
                RUNNER.recheck_execution_sources(config, exact_context)
                write_private(config.attempt_seal_helper, helper_raw + b"# changed\n")
                with self.assertRaisesRegex(
                    RUNNER.PhaseError, "phase executable source changed"
                ):
                    RUNNER.recheck_execution_sources(config, exact_context)

    # bind final seal, manifest, plan, and run journal as exact warm authority
    def test_warm_closure_recheck_rejects_manifest_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, _context, plan, _live = phase_fixture(Path(temporary))
            RUNNER.recheck_warm_closure(config, plan)
            write_private(
                config.warm_root / "manifest.json", canonical({"changed": True})
            )
            with self.assertRaisesRegex(
                RUNNER.PhaseError, "phase warmManifestSha256 changed"
            ):
                RUNNER.recheck_warm_closure(config, plan)

    # reject caller-reordered rows even under a newly supplied plan digest
    def test_plan_cannot_choose_a_different_attempt_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            _config, context, plan, _live = phase_fixture(Path(temporary))
            plan["attempts"][0], plan["attempts"][1] = (
                plan["attempts"][1],
                plan["attempts"][0],
            )
            raw = canonical(plan)
            changed_context = RUNNER.PhaseContext(
                phase_plan_sha256=sha256(raw),
                phase_runner_sha256=context.phase_runner_sha256,
                renewal_helper_sha256=context.renewal_helper_sha256,
                renewal_genesis_sha256=context.renewal_genesis_sha256,
                controller_sha256=context.controller_sha256,
                attempt_seal_helper_sha256=context.attempt_seal_helper_sha256,
            )
            with self.assertRaisesRegex(
                RUNNER.PhaseError, "attempt order or source digest differs"
            ):
                RUNNER.validate_plan(plan, raw, changed_context, CONTROLLER)


# run the focused local suite directly
if __name__ == "__main__":
    unittest.main()
