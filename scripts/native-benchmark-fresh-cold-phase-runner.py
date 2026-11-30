#!/usr/bin/env python3
"""Run the exact slot-01 cold phase under one outer resource lock."""

import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import re
import stat
import sys
import time
from dataclasses import dataclass
from pathlib import Path

PHASE_PLAN_VERSION = "weather-native-fresh-cold-phase-plan/v2"
PHASE_GENESIS_VERSION = "weather-native-fresh-cold-phase-genesis/v2"
PHASE_GRANT_VERSION = "weather-native-fresh-cold-phase-grant/v2"
PHASE_RECEIPT_VERSION = "weather-native-fresh-cold-phase-receipt/v2"
PHASE_TERMINAL_VERSION = "weather-native-fresh-cold-phase-terminal/v2"
PHASE_FINAL_VERSION = "weather-native-fresh-cold-phase-final/v2"
PHASE_GATE = "phase-owned-ordered-nonpromotable"
PHASE_ROOT_PATTERN = re.compile(r"blueberry-native-slot01-cold-phase-[0-9]{8}-[0-9]{6}")
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
MAX_JSON_BYTES = 16 * 1024 * 1024
MAX_PHASE_MEMBER_BYTES = 64 * 1024 * 1024
MAX_RENEWAL_STDOUT_BYTES = 64 * 1024
MAXIMUM_EVIDENCE_BYTES = 512 * 1024 * 1024
MAX_ATTEMPT_EVIDENCE_BYTES = 256 * 1024 * 1024
MAX_PHASE_ATTEMPT_OVERHEAD_BYTES = 64 * 1024 * 1024
MAX_PHASE_SEAL_BYTES = 1024 * 1024
MAX_EVIDENCE_MEMBERS = 100_000
MAX_PHASE_TERMINAL_RESERVE_BYTES = MAX_JSON_BYTES + MAX_PHASE_SEAL_BYTES
MAX_PHASE_INITIAL_LAYOUT_RESERVE_BYTES = (
    2 * MAX_JSON_BYTES
) + MAX_PHASE_TERMINAL_RESERVE_BYTES
MAX_PHASE_TERMINAL_RESERVE_MEMBERS = 2
MAX_PHASE_INITIAL_LAYOUT_RESERVE_MEMBERS = 9
MAX_ATTEMPT_SEAL_FILES = 8_192
MAX_ATTEMPT_SEAL_DIRECTORIES = 512
MAX_PHASE_ATTEMPT_OUTER_MEMBER_RESERVE = 11
MAX_PHASE_ATTEMPT_MEMBER_RESERVE = (
    MAX_ATTEMPT_SEAL_FILES
    + MAX_ATTEMPT_SEAL_DIRECTORIES
    + MAX_PHASE_ATTEMPT_OUTER_MEMBER_RESERVE
)
MAX_PHASE_RECORD_AND_TERMINAL_RESERVE_MEMBERS = 3
RENEWAL_GENESIS_SHA256 = (
    "7d912b1d7cbd36cb6d835ae18b72fd13680d7de19c32fb79471dbabd07bd4d44"
)
RENEWAL_EVIDENCE_RELATIVE = Path(
    ".omx/evidence/blueberry-native-direct-live-status-20261127-184940"
)


class PhaseError(RuntimeError):
    """Report one fail-closed phase authority or lifecycle failure."""


@dataclass(frozen=True)
class PhaseConfig:
    """Hold fixed local paths used by every derived phase attempt."""

    repository: Path
    phase_root: Path
    plan_path: Path
    warm_root: Path
    stage_manifest: Path
    stage_bundle: Path
    stage_receipt: Path
    live_receipt: Path
    live_collector: Path
    renewal_helper: Path
    renewal_genesis: Path
    prior_start: Path
    attempt_seal_helper: Path
    sudo_password_file: Path
    known_hosts_file: Path
    maximum_attempts: int | None = None


@dataclass(frozen=True)
class PhaseContext:
    """Hold independently supplied phase and executable source identities."""

    phase_plan_sha256: str
    phase_runner_sha256: str
    renewal_helper_sha256: str
    renewal_genesis_sha256: str
    controller_sha256: str
    attempt_seal_helper_sha256: str


# reject one unsafe phase branch consistently
def require(condition, message):
    # fail closed on every missing exact authority
    if not condition:
        raise PhaseError(message)


# encode one canonical create-once phase record
def canonical_bytes(value):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


# digest exact retained bytes
def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


# parse one strict UTC instant
def parse_utc(value, label):
    require(isinstance(value, str), f"{label} timestamp is missing")
    # accept only timezone-bearing input and normalize it to UTC
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise PhaseError(f"{label} timestamp is invalid") from error
    require(parsed.tzinfo is not None, f"{label} timestamp lacks timezone")
    return parsed.astimezone(datetime.timezone.utc)


# render one supplied wall clock as JavaScript-canonical UTC
def format_utc(value):
    require(
        isinstance(value, datetime.datetime) and value.tzinfo is not None,
        "phase wall clock lacks timezone",
    )
    return (
        value.astimezone(datetime.timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


# read one stable bounded regular file
def read_regular(path, maximum, label):
    path = Path(path)
    require(path.is_absolute(), f"{label} path must be absolute")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    # retain the same inode and byte count through the complete read
    try:
        before = os.fstat(descriptor)
        require(
            stat.S_ISREG(before.st_mode)
            and before.st_nlink == 1
            and 0 <= before.st_size <= maximum,
            f"{label} must be one bounded regular file",
        )
        chunks = []
        remaining = before.st_size
        # consume exactly the admitted byte count
        while remaining:
            chunk = os.read(descriptor, min(65536, remaining))
            require(bool(chunk), f"{label} ended early")
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        after = os.fstat(descriptor)
        require(
            (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            )
            == (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
                after.st_ctime_ns,
            ),
            f"{label} changed while read",
        )
        return raw
    finally:
        os.close(descriptor)


# parse one canonical bounded JSON object
def read_json(path, label):
    raw = read_regular(path, MAX_JSON_BYTES, label)
    # decode only after exact byte custody
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise PhaseError(f"{label} is invalid") from error
    require(
        isinstance(value, dict) and canonical_bytes(value) == raw,
        f"{label} is not one canonical object",
    )
    return value, raw


# publish one owner-private create-once artifact
def create_once(path, raw):
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
    )
    # synchronize every exact output byte before admission
    try:
        offset = 0
        # finish the bounded write without replacing any prior evidence
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            require(written > 0, "phase evidence write made no progress")
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


# publish one canonical create-once JSON artifact
def write_json(path, value):
    create_once(path, canonical_bytes(value))


# load one independently digest-bound source module without import side effects
def load_module(path, name, expected_sha256):
    raw = read_regular(path, 4 * 1024 * 1024, f"{name} source")
    require(sha256(raw) == expected_sha256, f"{name} source digest differs")
    module = importlib.util.module_from_spec(
        importlib.util.spec_from_loader(name, loader=None, origin=str(path))
    )
    module.__file__ = str(path)
    exec(compile(raw, str(path), "exec"), module.__dict__)  # noqa: S102 - digest-bound reviewed source
    return module


# recheck both independently reviewed executable sources throughout the phase
def recheck_execution_sources(config, context):
    expected_renewal_helper = (
        config.repository / "scripts/native-benchmark-cold-live-renewal.py"
    )
    expected_renewal_evidence = config.repository / RENEWAL_EVIDENCE_RELATIVE
    require(
        config.renewal_helper == expected_renewal_helper.resolve(strict=True)
        and config.renewal_genesis
        == (expected_renewal_evidence / "direct-live-status.json").resolve(strict=True)
        and config.live_collector
        == (expected_renewal_evidence / "collect.py").resolve(strict=True),
        "phase renewal source path differs",
    )
    runner_raw = read_regular(
        config.repository / "scripts/native-benchmark-fresh-cold-phase-runner.py",
        4 * 1024 * 1024,
        "phase runner source",
    )
    controller_raw = read_regular(
        config.repository / "scripts/native-benchmark-fresh-cold-controller.py",
        4 * 1024 * 1024,
        "phase controller source",
    )
    helper_raw = read_regular(
        config.attempt_seal_helper,
        4 * 1024 * 1024,
        "phase attempt seal helper source",
    )
    renewal_helper_raw = read_regular(
        config.renewal_helper,
        4 * 1024 * 1024,
        "phase live renewal helper source",
    )
    renewal_genesis_raw = read_regular(
        config.renewal_genesis,
        1024 * 1024,
        "phase live renewal genesis",
    )
    require(
        sha256(runner_raw) == context.phase_runner_sha256
        and sha256(controller_raw) == context.controller_sha256
        and sha256(helper_raw) == context.attempt_seal_helper_sha256
        and sha256(renewal_helper_raw) == context.renewal_helper_sha256
        and sha256(renewal_genesis_raw) == context.renewal_genesis_sha256
        and context.renewal_genesis_sha256 == RENEWAL_GENESIS_SHA256,
        "phase executable source changed",
    )


# recheck the independently pinned clean warm terminal closure
def recheck_warm_closure(config, plan):
    sources = plan["sources"]
    members = {
        "warmFinalSealSha256": config.warm_root / "SHA256SUMS",
        "warmManifestSha256": config.warm_root / "manifest.json",
        "warmPlanSha256": config.warm_root / "plan.json",
        "warmRunJournalSha256": config.warm_root / "run.jsonl",
        "warmSourceInitialSealSha256": (config.warm_root / "source-initial.SHA256SUMS"),
    }
    retained = {}
    # bind the same exact warm bytes before every phase attempt admission
    for field, path in members.items():
        raw = read_regular(path, 512 * 1024 * 1024, f"phase {field}")
        require(sha256(raw) == sources[field], f"phase {field} changed")
        retained[field] = raw
    run_lines = retained["warmRunJournalSha256"].splitlines(keepends=True)
    require(
        len(run_lines) == 2
        and run_lines[-1].endswith(b"\n")
        and sha256(run_lines[-1]) == sources["warmRunTerminalSha256"],
        "phase warm run terminal changed",
    )


# project the live receipt fields that must never drift across renewal
def stable_live_identity(receipt):
    require(isinstance(receipt, dict), "live receipt identity is missing")
    return {
        key: value
        for key, value in receipt.items()
        if key not in {"capturedStartedAt", "capturedCompletedAt"}
    }


# validate the independently hashed exact v2 phase plan
def validate_plan(plan, raw, context, controller):
    require(
        sha256(raw) == context.phase_plan_sha256,
        "independent phase plan digest differs",
    )
    sources = plan.get("sources")
    attempts = plan.get("attempts")
    require(
        plan.get("contractVersion") == PHASE_PLAN_VERSION
        and plan.get("fixtureId") == controller.FIXTURE_ID
        and plan.get("phaseGate") == PHASE_GATE
        and plan.get("concurrency") == 1
        and plan.get("interAttemptDelayMs") == 500
        and plan.get("maximumEvidenceBytes") == MAXIMUM_EVIDENCE_BYTES
        and plan.get("noRetries") is True
        and plan.get("nativeEligible") is False
        and plan.get("officialTarget") is None
        and set(plan)
        == {
            "attempts",
            "concurrency",
            "contractVersion",
            "fixtureId",
            "interAttemptDelayMs",
            "maximumEvidenceBytes",
            "nativeEligible",
            "noRetries",
            "officialTarget",
            "phaseGate",
            "sources",
        }
        and isinstance(sources, dict)
        and set(sources)
        == {
            "attemptSealHelperSha256",
            "controllerSha256",
            "initialLiveReceiptSha256",
            "liveCollectorSha256",
            "liveRenewalGenesisSha256",
            "liveRenewalHelperSha256",
            "masterSourceBundleSha256",
            "masterSourceReceiptSha256",
            "phaseRunnerSha256",
            "priorStartSha256",
            "rawCustodySha256",
            "stageBundleSha256",
            "stageManifestSha256",
            "stageReceiptSha256",
            "transportSha256",
            "warmFinalSealSha256",
            "warmManifestSha256",
            "warmPlanSha256",
            "warmRunJournalSha256",
            "warmRunTerminalSha256",
            "warmSourceInitialSealSha256",
        }
        and all(
            isinstance(value, str) and SHA256_PATTERN.fullmatch(value) is not None
            for value in sources.values()
        )
        and sources["controllerSha256"] == context.controller_sha256
        and sources["phaseRunnerSha256"] == context.phase_runner_sha256
        and sources["liveRenewalHelperSha256"] == context.renewal_helper_sha256
        and sources["liveRenewalGenesisSha256"] == context.renewal_genesis_sha256
        and sources["attemptSealHelperSha256"] == context.attempt_seal_helper_sha256,
        "phase plan source authority differs",
    )
    require(
        isinstance(attempts, list)
        and len(attempts) == len(controller.ALL_COLD_ATTEMPTS),
        "phase plan attempt denominator differs",
    )
    # bind every exact ordinal to the controller's closed schedule and strategy
    for ordinal, (row, attempt_id) in enumerate(
        zip(attempts, controller.ALL_COLD_ATTEMPTS, strict=True), start=1
    ):
        spec = controller.cold_attempt_spec(attempt_id)
        require(
            row
            == {
                "attemptId": attempt_id,
                "attemptRowSha256": row.get("attemptRowSha256"),
                "ordinal": ordinal,
                "proofKind": spec.proof_kind,
                "stratum": spec.stratum,
            }
            and SHA256_PATTERN.fullmatch(row["attemptRowSha256"] or "") is not None,
            "phase plan attempt order or source digest differs",
        )
    return plan


# validate one existing owner-private directory without following replacement
def validate_directory(path, label):
    metadata = path.lstat()
    require(
        stat.S_ISDIR(metadata.st_mode)
        and stat.S_IMODE(metadata.st_mode) == 0o700
        and metadata.st_uid == os.geteuid()
        and metadata.st_gid == os.getegid()
        and path.resolve(strict=True) == path,
        f"{label} identity differs",
    )


# validate the exact absent or existing phase root location without mutation
def validate_phase_root_path(config):
    evidence_parent = config.repository / ".omx" / "evidence"
    require(
        config.phase_root.is_absolute()
        and config.phase_root.parent.resolve(strict=True)
        == evidence_parent.resolve(strict=True)
        and PHASE_ROOT_PATTERN.fullmatch(config.phase_root.name) is not None,
        "phase root path differs",
    )
    return evidence_parent


# snapshot one evidence tree without following aliases or special files
def evidence_snapshot(root, maximum, label):
    root = Path(root)
    require(root.is_absolute(), f"{label} root must be absolute")
    root_metadata = root.lstat()
    require(
        stat.S_ISDIR(root_metadata.st_mode) and root.resolve(strict=True) == root,
        f"{label} root identity differs",
    )
    stack = [(root, Path("."), 0)]
    records = []
    total = 0
    # inspect every member through a bounded non-symlink traversal
    while stack:
        directory, relative_directory, depth = stack.pop()
        require(depth <= 32, f"{label} tree depth exceeds its bound")
        # stream each directory so the member bound applies before retention
        with os.scandir(directory) as iterator:
            # reject every alias, special member, or oversized tree incrementally
            for entry in iterator:
                require(
                    len(records) < MAX_EVIDENCE_MEMBERS,
                    f"{label} member count exceeds its bound",
                )
                metadata = entry.stat(follow_symlinks=False)
                relative = relative_directory / entry.name
                identity = (
                    relative.as_posix(),
                    metadata.st_dev,
                    metadata.st_ino,
                    metadata.st_mode,
                    metadata.st_nlink,
                    metadata.st_size,
                    metadata.st_mtime_ns,
                    metadata.st_ctime_ns,
                )
                # descend only through real directories observed without alias following
                if stat.S_ISDIR(metadata.st_mode):
                    records.append(("directory", *identity))
                    stack.append((Path(entry.path), relative, depth + 1))
                else:
                    require(
                        stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1,
                        f"{label} member identity differs",
                    )
                    total += metadata.st_size
                    require(total <= maximum, f"{label} bytes exceed the phase cap")
                    records.append(("file", *identity))
    return tuple(sorted(records)), total


# measure the stable combined warm and phase evidence byte count
def measure_evidence_usage(config, maximum):
    warm_root = config.warm_root.resolve(strict=True)
    phase_root = config.phase_root
    require(
        phase_root.is_absolute()
        and phase_root.parent.resolve(strict=True) / phase_root.name == phase_root,
        "phase evidence root path differs",
    )
    require(
        warm_root != phase_root
        and warm_root not in phase_root.parents
        and phase_root not in warm_root.parents,
        "warm and phase evidence roots overlap",
    )
    first_warm = evidence_snapshot(warm_root, maximum, "warm evidence")
    phase_exists = os.path.lexists(phase_root)
    # measure an existing phase or preserve an exact absent layout admission
    if phase_exists:
        first_phase = evidence_snapshot(phase_root, maximum, "phase evidence")
    else:
        first_phase = ((), 0)
    second_warm = evidence_snapshot(warm_root, maximum, "warm evidence")
    # require the phase root's presence to remain unchanged across both passes
    if phase_exists:
        second_phase = evidence_snapshot(phase_root, maximum, "phase evidence")
    else:
        require(
            not os.path.lexists(phase_root),
            "phase evidence appeared while measured",
        )
        second_phase = ((), 0)
    require(
        first_warm == second_warm and first_phase == second_phase,
        "warm or phase evidence changed while measured",
    )
    used = first_warm[1] + first_phase[1]
    require(used <= maximum, "combined warm and phase evidence exceeds its cap")
    return {
        "bytes": used,
        "phaseMembers": len(first_phase[0]),
        "warmMembers": len(first_warm[0]),
    }


# admit one bounded evidence state before any create-once grant or workload
def admit_evidence_budget(
    config,
    plan,
    budget_measure,
    reserve,
    label,
    *,
    reserve_members=0,
):
    maximum = plan.get("maximumEvidenceBytes")
    require(
        maximum == MAXIMUM_EVIDENCE_BYTES
        and type(reserve) is int
        and 0 <= reserve <= maximum,
        f"{label} evidence budget authority differs",
    )
    usage = budget_measure(config, maximum)
    require(
        isinstance(usage, dict)
        and set(usage) == {"bytes", "phaseMembers", "warmMembers"}
        and all(type(value) is int and value >= 0 for value in usage.values())
        and type(reserve_members) is int
        and 0 <= reserve_members <= MAX_EVIDENCE_MEMBERS
        and usage["bytes"] <= maximum
        and usage["bytes"] + reserve <= maximum
        and usage["phaseMembers"] <= MAX_EVIDENCE_MEMBERS
        and usage["phaseMembers"] + reserve_members <= MAX_EVIDENCE_MEMBERS,
        f"{label} evidence budget is exhausted",
    )
    return dict(usage)


# create or validate the exact resumable phase directory layout
def phase_layout(config, plan_raw, controller, *, create):
    validate_phase_root_path(config)
    exists = os.path.lexists(config.phase_root)
    require(
        (create and not exists) or (not create and exists),
        "phase root creation state differs",
    )
    # allocate only one proven-absent phase root through an exclusive mkdir
    if create:
        config.phase_root.mkdir(mode=0o700)
        # create the fixed phase namespaces before any attempt admission
        for name in (
            "attempts",
            "grants",
            "live-receipts",
            "receipts",
            "renewals",
        ):
            (config.phase_root / name).mkdir(mode=0o700)
        create_once(config.phase_root / "phase-plan.json", plan_raw)
        write_json(
            config.phase_root / "receipts/0000.json",
            {
                "completedAttemptIds": [],
                "contractVersion": PHASE_GENESIS_VERSION,
                "fixtureId": controller.FIXTURE_ID,
                "nativeEligible": False,
                "officialTarget": None,
                "phaseGate": PHASE_GATE,
                "phasePlanSha256": sha256(plan_raw),
                "previousReceiptSha256": None,
                "status": "complete-prefix",
            },
        )
    validate_directory(config.phase_root, "phase root")
    # reject missing, replaced, or unexpected top-level phase namespaces
    expected = {
        "attempts",
        "grants",
        "live-receipts",
        "phase-plan.json",
        "receipts",
        "renewals",
    }
    optional = {"SHA256SUMS", "terminal.json", "final.json"}
    require(
        {path.name for path in config.phase_root.iterdir()} <= expected | optional
        and expected <= {path.name for path in config.phase_root.iterdir()},
        "phase root membership differs",
    )
    for name in ("attempts", "grants", "live-receipts", "receipts", "renewals"):
        validate_directory(config.phase_root / name, f"phase {name}")
    require(
        read_regular(
            config.phase_root / "phase-plan.json", MAX_JSON_BYTES, "retained phase plan"
        )
        == plan_raw,
        "retained phase plan bytes differ",
    )
    return create


# build one exact v2 grant from only verified chain and source state
def build_grant(plan, ordinal, previous_receipt_sha256, live_receipt_sha256):
    row = plan["attempts"][ordinal - 1]
    return {
        "attemptId": row["attemptId"],
        "attemptRowSha256": row["attemptRowSha256"],
        "contractVersion": PHASE_GRANT_VERSION,
        "fixtureId": plan["fixtureId"],
        "liveReceiptSha256": live_receipt_sha256,
        "nativeEligible": False,
        "officialTarget": None,
        "ordinal": ordinal,
        "phaseGate": PHASE_GATE,
        "phasePlanSha256": sha256(canonical_bytes(plan)),
        "previousReceiptSha256": previous_receipt_sha256,
        "proofKind": row["proofKind"],
        "sourceBindingSha256": None,
        "stratum": row["stratum"],
    }


# validate one retained v2 grant against its exact schedule and chain position
def validate_grant(grant_raw, plan, row, ordinal, previous_receipt_sha256):
    try:
        grant = json.loads(grant_raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise PhaseError("phase grant bytes are invalid") from error
    live_sha256 = grant.get("liveReceiptSha256") if isinstance(grant, dict) else None
    source_binding_sha256 = (
        grant.get("sourceBindingSha256") if isinstance(grant, dict) else None
    )
    expected = build_grant(plan, ordinal, previous_receipt_sha256, live_sha256)
    expected["sourceBindingSha256"] = source_binding_sha256
    require(
        canonical_bytes(grant) == grant_raw
        and grant == expected
        and row == plan["attempts"][ordinal - 1]
        and SHA256_PATTERN.fullmatch(live_sha256 or "") is not None
        and SHA256_PATTERN.fullmatch(source_binding_sha256 or "") is not None,
        "phase grant schedule or chain authority differs",
    )
    return grant


# validate one historical retained live receipt bound by its exact grant
def validate_retained_live(phase_root, ordinal, grant, baseline_identity):
    retained = phase_root / "live-receipts" / f"{ordinal:04d}.json"
    receipt, raw = read_json(retained, "retained phase live receipt")
    require(
        sha256(raw) == grant["liveReceiptSha256"]
        and stable_live_identity(receipt) == baseline_identity,
        "retained phase live receipt authority differs",
    )
    return receipt


# validate the exact create-once outer namespace as one complete prefix
def validate_phase_state(root, plan):
    attempts = plan["attempts"]

    # parse one exact numeric JSON namespace
    def numbered_files(directory, include_genesis=False):
        values = set()
        # reject every noncanonical or non-file member before deriving a prefix
        for path in directory.iterdir():
            match = re.fullmatch(r"([0-9]{4})\.json", path.name)
            metadata = path.lstat()
            require(
                match is not None
                and stat.S_ISREG(metadata.st_mode)
                and metadata.st_uid == os.geteuid()
                and metadata.st_gid == os.getegid()
                and stat.S_IMODE(metadata.st_mode) == 0o600
                and metadata.st_nlink == 1,
                f"phase {directory.name} membership differs",
            )
            value = int(match.group(1))
            require(
                (include_genesis or value > 0) and value not in values,
                f"phase {directory.name} ordinal differs",
            )
            values.add(value)
        return values

    receipt_ids = numbered_files(root / "receipts", include_genesis=True)
    grant_ids = numbered_files(root / "grants")
    live_ids = numbered_files(root / "live-receipts")
    completed = max(receipt_ids) if receipt_ids else -1
    require(
        receipt_ids == set(range(completed + 1)) and 0 <= completed <= len(attempts),
        "phase receipts are not one complete prefix",
    )
    allowed_grants = set(range(1, completed + 1))
    # admit at most one exact dangling grant after the settled prefix
    if completed < len(attempts):
        allowed_grants.add(completed + 1)
    require(
        set(range(1, completed + 1)) <= grant_ids <= allowed_grants,
        "phase grants are not one complete prefix plus one dangling grant",
    )
    require(
        live_ids == grant_ids,
        "phase live receipts are not exactly grant-bound",
    )
    renewal_ids = set()
    # validate every successful renewal namespace before deriving the next attempt
    for directory in (root / "renewals").iterdir():
        match = re.fullmatch(r"([0-9]{4})", directory.name)
        require(match is not None, "phase renewal namespace differs")
        ordinal = int(match.group(1))
        validate_directory(directory, "phase renewal root")
        require(
            ordinal not in renewal_ids
            and {path.name for path in directory.iterdir()}
            == {
                "command-status.json",
                "receipt.json",
                "remote.stdout",
                "success.json",
            },
            "phase renewal success membership differs",
        )
        remote_raw = read_regular(
            directory / "remote.stdout",
            MAX_RENEWAL_STDOUT_BYTES,
            "retained renewal stdout",
        )
        command_status, _status_raw = read_json(
            directory / "command-status.json", "retained renewal command status"
        )
        receipt_raw = read_regular(
            directory / "receipt.json", MAX_JSON_BYTES, "retained renewal receipt"
        )
        success, _success_raw = read_json(
            directory / "success.json", "retained renewal success"
        )
        validate_renewal_command_status(command_status, remote_raw, failure=False)
        require(
            success
            == {
                "collectorSha256": plan["sources"]["liveCollectorSha256"],
                "contractVersion": "weather-native-fresh-cold-renewal-success/v1",
                "genesisSha256": plan["sources"]["liveRenewalGenesisSha256"],
                "ordinal": ordinal,
                "receiptSha256": sha256(receipt_raw),
                "remoteRawStdoutSha256": sha256(remote_raw),
                "renewalHelperSha256": plan["sources"]["liveRenewalHelperSha256"],
                "sshHostAlias": "blueberry",
            }
            and read_regular(
                root / "live-receipts" / f"{ordinal:04d}.json",
                MAX_JSON_BYTES,
                "grant-bound renewal receipt",
            )
            == receipt_raw,
            "phase renewal success authority differs",
        )
        renewal_ids.add(ordinal)
    require(renewal_ids <= grant_ids, "phase renewals are not grant-bound")
    attempt_ids = set()
    # bind every attempt directory name to its plan-owned ordinal and stratum
    for path in (root / "attempts").iterdir():
        match = re.fullmatch(r"attempt-([0-9]{4})-([a-z0-9-]+)", path.name)
        require(match is not None, "phase attempt namespace differs")
        ordinal = int(match.group(1))
        require(
            1 <= ordinal <= len(attempts)
            and path.name == f"attempt-{ordinal:04d}-{attempts[ordinal - 1]['stratum']}"
            and ordinal not in attempt_ids,
            "phase attempt schedule identity differs",
        )
        validate_directory(path, "phase attempt root")
        attempt_ids.add(ordinal)
    require(
        set(range(1, completed + 1)) <= attempt_ids <= grant_ids,
        "phase attempt roots are not grant-bound",
    )
    return completed, grant_ids - set(range(1, completed + 1))


# validate one already settled outer receipt and its recursively sealed attempt
def validate_settled_attempt(
    phase_root,
    grant_path,
    receipt_path,
    attempt_root,
    plan,
    row,
    ordinal,
    previous_receipt_sha256,
    baseline_identity,
    fixture_id,
    seal_validator,
):
    require(os.path.lexists(grant_path), "phase receipt lacks its grant")
    grant_raw = read_regular(grant_path, MAX_JSON_BYTES, "phase grant")
    grant = validate_grant(
        grant_raw,
        plan,
        row,
        ordinal,
        previous_receipt_sha256,
    )
    validate_retained_live(phase_root, ordinal, grant, baseline_identity)
    receipt, receipt_raw = read_json(receipt_path, "phase receipt")
    summary = seal_validator(
        attempt_root,
        expected_grant_raw=grant_raw,
        expected_attempt_id=row["attemptId"],
        expected_fixture_id=fixture_id,
        proof_kind=row["proofKind"],
        expected_phase_gate=PHASE_GATE,
    )
    validate_receipt(
        receipt,
        summary,
        plan,
        row,
        ordinal,
        previous_receipt_sha256,
        grant_raw,
    )
    return receipt, receipt_raw


# validate one secret-safe helper command status against retained stdout custody
def validate_renewal_command_status(status, raw_stdout, *, failure):
    base = {
        "argvSha256",
        "exitCode",
        "stderrBytes",
        "stderrSha256",
        "stdoutBytes",
        "stdoutSha256",
        "timeoutSeconds",
    }
    failure_only = {
        "stderrSuppressed",
        "stdoutRetainedBytes",
        "stdoutSuppressed",
        "stdoutTruncated",
    }
    require(isinstance(status, dict), "renewal command status is missing")
    # admit only the helper's exact success or typed failure status extension
    if failure:
        require(
            (
                set(status) == base | failure_only
                or set(status) == base | failure_only | {"timedOut"}
            )
            and status.get("stdoutRetainedBytes") == len(raw_stdout)
            and type(status.get("stdoutSuppressed")) is bool
            and type(status.get("stderrSuppressed")) is bool
            and type(status.get("stdoutTruncated")) is bool
            and (
                status.get("stdoutSuppressed") is False
                or status.get("stdoutTruncated") is False
            )
            and ("timedOut" not in status or status.get("timedOut") is True),
            "renewal failure command status differs",
        )
    else:
        require(
            set(status) == base
            and status.get("exitCode") == 0
            and status.get("stderrBytes") == 0
            and status.get("stdoutBytes") == len(raw_stdout)
            and status.get("stdoutSha256") == sha256(raw_stdout),
            "renewal success command status differs",
        )
    require(
        SHA256_PATTERN.fullmatch(status.get("argvSha256", "")) is not None
        and (status.get("exitCode") is None or type(status.get("exitCode")) is int)
        and type(status.get("stderrBytes")) is int
        and status["stderrBytes"] >= 0
        and (
            status.get("stderrSha256") is None
            if status.get("stderrSuppressed") is True
            else SHA256_PATTERN.fullmatch(status.get("stderrSha256", "")) is not None
        )
        and type(status.get("stdoutBytes")) is int
        and status["stdoutBytes"] >= 0
        and (
            status.get("stdoutSha256") is None
            if status.get("stdoutSuppressed") is True
            else SHA256_PATTERN.fullmatch(status.get("stdoutSha256", "")) is not None
        )
        and type(status.get("timeoutSeconds")) is int
        and status["timeoutSeconds"] > 0,
        "renewal command status field differs",
    )
    return status


# retain one typed renewal failure without serializing protected stderr or secrets
def retain_renewal_failure(directory, ordinal, failure, context, plan):
    raw_stdout = b""
    status = {
        "commandStarted": False,
        "contractVersion": "weather-native-fresh-cold-renewal-command-status/v1",
        "status": "unavailable-pre-command",
    }
    projected = {
        "contractVersion": "weather-native-fresh-cold-renewal-failure/v1",
        "failureKind": "unavailable-pre-command",
        "helperFailure": None,
        "ordinal": ordinal,
        "renewalGenesisSha256": context.renewal_genesis_sha256,
        "renewalHelperSha256": context.renewal_helper_sha256,
    }
    # preserve the helper's exact sanitized typed failure when it is available
    if isinstance(failure, dict):
        candidate_raw = failure.get("remoteRawStdout")
        candidate_status = failure.get("commandStatus")
        require(
            set(failure)
            == {
                "collectorSha256",
                "commandStatus",
                "contractVersion",
                "failureKind",
                "genesisSha256",
                "remoteRawStdout",
                "remoteRawStdoutSha256",
                "sshHostAlias",
            }
            and failure.get("contractVersion")
            == "weather-native-cold-live-renewal-failure/v1"
            and failure.get("collectorSha256") == plan["sources"]["liveCollectorSha256"]
            and failure.get("genesisSha256") == context.renewal_genesis_sha256
            and failure.get("sshHostAlias") == "blueberry"
            and type(candidate_raw) is bytes
            and len(candidate_raw) <= MAX_RENEWAL_STDOUT_BYTES
            and isinstance(candidate_status, dict)
            and (
                candidate_raw == b"" and failure.get("remoteRawStdoutSha256") is None
                if candidate_status.get("stdoutSuppressed") is True
                else failure.get("remoteRawStdoutSha256") == sha256(candidate_raw)
            )
            and isinstance(failure.get("failureKind"), str)
            and bool(failure["failureKind"]),
            "renewal typed failure differs",
        )
        raw_stdout = candidate_raw
        status = validate_renewal_command_status(
            candidate_status, raw_stdout, failure=True
        )
        projected["failureKind"] = failure["failureKind"]
        projected["helperFailure"] = {
            key: value for key, value in failure.items() if key != "remoteRawStdout"
        }
    create_once(directory / "remote.stdout", raw_stdout)
    write_json(directory / "command-status.json", status)
    write_json(directory / "failure.json", projected)


# reread every helper, genesis, and collector byte around physical renewal
def recheck_renewal_sources(config, context, plan, source_recheck):
    source_recheck(config, context)
    collector_raw = read_regular(
        config.live_collector, 1024 * 1024, "renewal collector source"
    )
    genesis_raw = read_regular(
        config.renewal_genesis, 1024 * 1024, "renewal genesis source"
    )
    require(
        sha256(collector_raw) == plan["sources"]["liveCollectorSha256"]
        and sha256(genesis_raw) == context.renewal_genesis_sha256,
        "renewal source input differs",
    )
    return collector_raw, genesis_raw


# execute and retain one exact helper renewal inside its ordinal namespace
def renew_phase_live_receipt(
    config,
    context,
    plan,
    ordinal,
    baseline_identity,
    renew,
    wall_clock,
    source_recheck,
    execute=None,
):
    collector_raw, genesis_raw = recheck_renewal_sources(
        config, context, plan, source_recheck
    )
    directory = config.phase_root / "renewals" / f"{ordinal:04d}"
    require(not os.path.lexists(directory), "renewal ordinal already exists")
    directory.mkdir(mode=0o700)
    kwargs = {"now": wall_clock}
    # expose the injected execution seam only to pure local tests
    if execute is not None:
        kwargs["execute"] = execute
    try:
        result = renew(
            collector_raw,
            genesis_raw,
            config.sudo_password_file,
            **kwargs,
        )
    except Exception as error:
        retain_renewal_failure(
            directory,
            ordinal,
            getattr(error, "failure", None),
            context,
            plan,
        )
        recheck_renewal_sources(config, context, plan, source_recheck)
        raise PhaseError("live renewal failed with retained custody") from error
    try:
        require(
            isinstance(result, dict)
            and set(result)
            == {
                "collectorSha256",
                "commandStatus",
                "contractVersion",
                "genesisSha256",
                "receipt",
                "receiptRaw",
                "receiptSha256",
                "remoteRawStdout",
                "remoteRawStdoutSha256",
                "sshHostAlias",
            },
            "renewal result schema differs",
        )
        receipt_raw = result["receiptRaw"]
        raw_stdout = result["remoteRawStdout"]
        require(
            result.get("contractVersion") == "weather-native-cold-live-renewal/v1"
            and result.get("collectorSha256") == plan["sources"]["liveCollectorSha256"]
            and result.get("genesisSha256") == context.renewal_genesis_sha256
            and result.get("sshHostAlias") == "blueberry"
            and type(receipt_raw) is bytes
            and 0 < len(receipt_raw) <= MAX_JSON_BYTES
            and type(raw_stdout) is bytes
            and 0 < len(raw_stdout) <= MAX_RENEWAL_STDOUT_BYTES
            and result.get("receiptSha256") == sha256(receipt_raw)
            and result.get("remoteRawStdoutSha256") == sha256(raw_stdout)
            and canonical_bytes(result["receipt"]) == receipt_raw
            and stable_live_identity(result["receipt"]) == baseline_identity,
            "renewal result digest or stable identity differs",
        )
        validate_renewal_command_status(
            result["commandStatus"], raw_stdout, failure=False
        )
        create_once(directory / "remote.stdout", raw_stdout)
        write_json(directory / "command-status.json", result["commandStatus"])
        create_once(directory / "receipt.json", receipt_raw)
        write_json(
            directory / "success.json",
            {
                "collectorSha256": result["collectorSha256"],
                "contractVersion": "weather-native-fresh-cold-renewal-success/v1",
                "genesisSha256": result["genesisSha256"],
                "ordinal": ordinal,
                "receiptSha256": result["receiptSha256"],
                "remoteRawStdoutSha256": result["remoteRawStdoutSha256"],
                "renewalHelperSha256": context.renewal_helper_sha256,
                "sshHostAlias": result["sshHostAlias"],
            },
        )
    except Exception as error:
        # retain a schema failure without trusting malformed helper projections
        if not os.path.lexists(directory / "failure.json"):
            retain_renewal_failure(directory, ordinal, None, context, plan)
        recheck_renewal_sources(config, context, plan, source_recheck)
        raise PhaseError("live renewal result failed closed") from error
    recheck_renewal_sources(config, context, plan, source_recheck)
    return directory / "receipt.json", result["receiptSha256"]


# parse one current or renewed live receipt and retain it byte for byte
def admit_live_receipt(
    path,
    expected_sha256,
    baseline_identity,
    phase_root,
    ordinal,
    now,
):
    receipt, raw = read_json(path, "phase live receipt")
    require(sha256(raw) == expected_sha256, "phase live receipt digest differs")
    completed = parse_utc(receipt.get("capturedCompletedAt"), "phase live completion")
    require(
        completed <= now and (now - completed).total_seconds() <= 600,
        "phase live receipt is stale or future-dated",
    )
    identity = stable_live_identity(receipt)
    require(
        baseline_identity is None or identity == baseline_identity,
        "renewed live source identity drifted",
    )
    retained = phase_root / "live-receipts" / f"{ordinal:04d}.json"
    # retain one copy per admitted attempt and refuse digest ambiguity
    if os.path.lexists(retained):
        require(
            read_regular(retained, MAX_JSON_BYTES, "retained phase live receipt")
            == raw,
            "retained phase live receipt changed",
        )
    else:
        create_once(retained, raw)
    return retained, sha256(raw), identity, completed


# collect one bounded phase member set before sorting or digest reads
def bounded_phase_members(root, label):
    root = Path(root)
    stack = [(root, 0)]
    members = []
    observed = 0
    # stream every directory before retaining at most the fixed member bound
    while stack:
        directory, depth = stack.pop()
        require(depth <= 32, f"{label} tree depth exceeds its bound")
        with os.scandir(directory) as iterator:
            # reject the first excess member without exhausting its directory
            for entry in iterator:
                observed += 1
                require(
                    observed <= MAX_EVIDENCE_MEMBERS,
                    f"{label} member count exceeds its bound",
                )
                metadata = entry.stat(follow_symlinks=False)
                # descend only through real directories without following aliases
                if stat.S_ISDIR(metadata.st_mode):
                    stack.append((Path(entry.path), depth + 1))
                else:
                    require(
                        stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1,
                        f"{label} member identity differs",
                    )
                    members.append(Path(entry.path))
    return sorted(members)


# seal the phase root without following or omitting any retained regular artifact
def seal_phase_root(root):
    members = bounded_phase_members(root, "phase seal")
    rows = []
    seal_size = 0
    # close every exact relative file except the seal itself
    for path in members:
        relative = path.relative_to(root)
        # exclude the create-once seal from its own digest closure
        if relative == Path("SHA256SUMS"):
            continue
        raw = read_regular(path, MAX_PHASE_MEMBER_BYTES, "phase seal member")
        row = f"{sha256(raw)}  {relative.as_posix()}\n"
        seal_size += len(row)
        require(
            seal_size <= MAX_PHASE_SEAL_BYTES,
            "phase root seal exceeds its evidence bound",
        )
        rows.append(row)
    seal = "".join(rows).encode()
    create_once(root / "SHA256SUMS", seal)


# validate one complete root seal before any resume decision
def validate_phase_root_seal(root):
    seal = read_regular(root / "SHA256SUMS", MAX_PHASE_SEAL_BYTES, "phase root seal")
    records = {}
    # parse every exact relative member without allowing duplicates or traversal
    for line in seal.decode("ascii", errors="strict").splitlines():
        parts = line.split("  ", 1)
        require(
            len(parts) == 2
            and SHA256_PATTERN.fullmatch(parts[0]) is not None
            and parts[1] not in records
            and not Path(parts[1]).is_absolute()
            and ".." not in Path(parts[1]).parts,
            "phase root seal member differs",
        )
        records[parts[1]] = parts[0]
    actual = {}
    # re-read every exact sealed member without following a replaced alias
    for path in bounded_phase_members(root, "sealed phase"):
        # leave the seal itself outside the member map
        if path.relative_to(root) == Path("SHA256SUMS"):
            continue
        raw = read_regular(path, MAX_PHASE_MEMBER_BYTES, "sealed phase member")
        actual[path.relative_to(root).as_posix()] = sha256(raw)
    require(records == actual, "phase root seal digest closure differs")
    return records


# admit only one immutable absent, terminal, or completed outer phase state
def recheck_phase_terminal_state(root):
    terminal = os.path.lexists(root / "terminal.json")
    completed = os.path.lexists(root / "final.json")
    sealed = os.path.lexists(root / "SHA256SUMS")
    require(
        not (terminal and completed) and (terminal or completed or not sealed),
        "phase terminal, final, or root seal states overlap",
    )
    # a terminal phase remains immutable after its exact root seal is validated
    if terminal:
        validate_phase_root_seal(root)
        raise PhaseError("phase is terminal failed-no-retry")
    # a diagnostic prefix is sealed and deliberately cannot be resumed
    if completed:
        validate_phase_root_seal(root)
        final, _raw = read_json(root / "final.json", "phase final")
        if final.get("status") == "diagnostic-prefix-complete-nonpromotable":
            raise PhaseError("phase is a closed diagnostic prefix")
    return completed


# retain one terminal phase refusal before releasing the outer resource lock
def abort_phase(root, reason, next_ordinal):
    plan, plan_raw = read_json(root / "phase-plan.json", "terminal phase plan")
    attempts = plan.get("attempts")
    next_attempt_id = None
    # retain the exact next closed attempt whenever the ordinal remains in range
    if isinstance(attempts, list) and 1 <= next_ordinal <= len(attempts):
        row = attempts[next_ordinal - 1]
        next_attempt_id = row.get("attemptId") if isinstance(row, dict) else None
    terminal = {
        "contractVersion": PHASE_TERMINAL_VERSION,
        "fixtureId": plan.get("fixtureId"),
        "nativeEligible": False,
        "nextAttemptId": next_attempt_id,
        "nextOrdinal": next_ordinal,
        "officialTarget": None,
        "phaseGate": PHASE_GATE,
        "phasePlanSha256": sha256(plan_raw),
        "reason": reason,
        "status": "failed-no-retry",
    }
    terminal_raw = canonical_bytes(terminal)
    require(
        len(terminal_raw) <= MAX_JSON_BYTES,
        "phase terminal exceeds its evidence bound",
    )
    create_once(root / "terminal.json", terminal_raw)
    seal_phase_root(root)
    return terminal


# derive one controller config and independent context from the exact phase row
def attempt_inputs(config, plan, controller, ordinal, live_path, live_sha256):
    row = plan["attempts"][ordinal - 1]
    sources = plan["sources"]
    attempt_root = (
        config.phase_root / "attempts" / f"attempt-{ordinal:04d}-{row['stratum']}"
    )
    selected_config = controller.ControllerConfig(
        evidence_root=attempt_root,
        warm_root=config.warm_root,
        stage_manifest=config.stage_manifest,
        stage_bundle=config.stage_bundle,
        stage_receipt=config.stage_receipt,
        stage_receipt_sha256=sources["stageReceiptSha256"],
        live_receipt=live_path,
        live_receipt_sha256=live_sha256,
        live_collector=config.live_collector,
        prior_start=config.prior_start,
        attempt_id=row["attemptId"],
        capture_id=f"phase-{ordinal:04d}",
        sudo_password_file=config.sudo_password_file,
        known_hosts_file=config.known_hosts_file,
        phase_root=config.phase_root,
    )
    selected_context = controller.ExpectedContext(
        repository=config.repository,
        warm_root=config.warm_root,
        stage_manifest_sha256=sources["stageManifestSha256"],
        stage_bundle_sha256=sources["stageBundleSha256"],
        warm_plan_sha256=sources["warmPlanSha256"],
        live_collector_sha256=sources["liveCollectorSha256"],
        transport_sha256=sources["transportSha256"],
        raw_custody_sha256=sources["rawCustodySha256"],
        master_source_bundle_sha256=sources["masterSourceBundleSha256"],
        master_source_receipt_sha256=sources["masterSourceReceiptSha256"],
        attempt_row_sha256=row["attemptRowSha256"],
        prior_start_sha256=sources["priorStartSha256"],
        phase_plan_sha256=sha256(canonical_bytes(plan)),
    )
    return selected_config, selected_context


# run or resume the exact phase under one non-nested resource lock
def run_phase(
    config,
    context,
    *,
    controller,
    seal_validator,
    renewal_callback=None,
    renewal_module=None,
    renewal_execute=None,
    admit_attempt=None,
    execute_attempt=None,
    lock_factory=None,
    monotonic=time.monotonic,
    sleep=time.sleep,
    now=None,
    source_recheck=None,
    warm_recheck=None,
    budget_measure=None,
):
    # preserve the injected clock exactly or select a fresh UTC wall clock
    wall_clock = (
        now
        if callable(now)
        else lambda: now or datetime.datetime.now(datetime.timezone.utc)
    )
    plan, plan_raw = read_json(config.plan_path, "phase plan")
    validate_plan(plan, plan_raw, context, controller)
    limit = len(plan["attempts"])
    # never exceed the original denominator or treat a bounded smoke as full evidence
    if config.maximum_attempts is not None:
        require(
            type(config.maximum_attempts) is int
            and 1 <= config.maximum_attempts <= limit,
            "maximum attempts is outside the saved workload",
        )
        limit = config.maximum_attempts
    selected_source_recheck = source_recheck or recheck_execution_sources
    selected_warm_recheck = warm_recheck or recheck_warm_closure
    selected_budget_measure = budget_measure or measure_evidence_usage
    selected_source_recheck(config, context)
    selected_warm_recheck(config, plan)
    selected_renewal_module = renewal_module
    # load the independently pinned helper only after every source gate succeeds
    if renewal_callback is None and selected_renewal_module is None:
        selected_renewal_module = load_module(
            config.renewal_helper,
            "native_benchmark_cold_live_renewal_phase",
            context.renewal_helper_sha256,
        )
    selected_renewal = renewal_callback or selected_renewal_module.renew_live_receipt
    require(callable(selected_renewal), "live renewal helper entrypoint is unavailable")
    initial_receipt, initial_raw = read_json(
        config.live_receipt, "initial live receipt"
    )
    renewal_genesis_raw = read_regular(
        config.renewal_genesis, 1024 * 1024, "phase renewal genesis"
    )
    # the fixed historical genesis may retain the collector's indented encoding
    try:
        renewal_genesis = json.loads(renewal_genesis_raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise PhaseError("phase renewal genesis is invalid") from error
    require(
        sha256(initial_raw) == plan["sources"]["initialLiveReceiptSha256"]
        and sha256(renewal_genesis_raw) == context.renewal_genesis_sha256
        and isinstance(renewal_genesis, dict)
        and stable_live_identity(initial_receipt)
        == stable_live_identity(renewal_genesis),
        "initial live receipt or renewal genesis identity differs",
    )
    baseline_identity = stable_live_identity(initial_receipt)
    current_live_path = config.live_receipt
    current_live_sha256 = sha256(initial_raw)
    validate_phase_root_path(config)
    phase_existed_before_lock = os.path.lexists(config.phase_root)
    completed_before_lock = False
    # inspect but never create one pre-existing phase before the resource lock
    if phase_existed_before_lock:
        phase_layout(config, plan_raw, controller, create=False)
        completed_before_lock = recheck_phase_terminal_state(config.phase_root)
    selected_lock = lock_factory or controller.resource_heavy_lock
    selected_admit = admit_attempt or (
        lambda attempt_config, attempt_context, current: controller.preflight(
            attempt_config, attempt_context, now=current, phase_owned=True
        )
    )
    selected_execute = execute_attempt or (
        lambda admitted, lock_identity, grant_raw: controller.execute_admitted_locked(
            admitted,
            lock_identity,
            grant_raw,
            action_factory=controller.RemoteActions,
            transport_class=None,
            custody_module=None,
        )
    )
    with selected_lock(
        controller.ExpectedContext(
            repository=config.repository,
            warm_root=config.warm_root,
            stage_manifest_sha256=plan["sources"]["stageManifestSha256"],
            stage_bundle_sha256=plan["sources"]["stageBundleSha256"],
            warm_plan_sha256=plan["sources"]["warmPlanSha256"],
            live_collector_sha256=plan["sources"]["liveCollectorSha256"],
            transport_sha256=plan["sources"]["transportSha256"],
            raw_custody_sha256=plan["sources"]["rawCustodySha256"],
            master_source_bundle_sha256=plan["sources"]["masterSourceBundleSha256"],
            master_source_receipt_sha256=plan["sources"]["masterSourceReceiptSha256"],
            attempt_row_sha256=plan["attempts"][0]["attemptRowSha256"],
            prior_start_sha256=plan["sources"]["priorStartSha256"],
        )
    ) as lock_identity:
        # close the state race at the first instruction under the resource lock
        validate_phase_root_path(config)
        phase_exists_under_lock = os.path.lexists(config.phase_root)
        # revalidate any phase that existed or appeared at the lock boundary
        if phase_exists_under_lock:
            phase_layout(config, plan_raw, controller, create=False)
            completed_phase = recheck_phase_terminal_state(config.phase_root)
        else:
            completed_phase = False
        require(
            (not phase_existed_before_lock or phase_exists_under_lock)
            and (not completed_before_lock or completed_phase),
            "completed phase state disappeared before resource lock acquisition",
        )

        # terminalize only after proving its complete fixed reserve still fits
        def terminalize(reason, next_ordinal):
            admit_evidence_budget(
                config,
                plan,
                selected_budget_measure,
                MAX_PHASE_TERMINAL_RESERVE_BYTES,
                "terminal phase reserve",
                reserve_members=MAX_PHASE_TERMINAL_RESERVE_MEMBERS,
            )
            terminal = abort_phase(config.phase_root, reason, next_ordinal)
            admit_evidence_budget(
                config,
                plan,
                selected_budget_measure,
                0,
                "terminal phase",
            )
            return terminal

        # convert every admission-budget refusal into one durable no-retry phase
        def enforce_budget(
            reserve,
            label,
            next_ordinal,
            reserve_members=MAX_PHASE_TERMINAL_RESERVE_MEMBERS,
        ):
            try:
                return admit_evidence_budget(
                    config,
                    plan,
                    selected_budget_measure,
                    reserve,
                    label,
                    reserve_members=reserve_members,
                )
            except Exception as error:
                # never mutate one already completed and recursively sealed phase
                if not completed_phase:
                    terminalize(
                        f"{label} evidence budget failed: {error}", next_ordinal
                    )
                raise PhaseError(
                    f"{label} evidence budget forbids execution"
                ) from error

        initial_reserve = (
            MAX_PHASE_TERMINAL_RESERVE_BYTES
            if phase_exists_under_lock
            else MAX_PHASE_INITIAL_LAYOUT_RESERVE_BYTES
        )
        initial_member_reserve = (
            MAX_PHASE_TERMINAL_RESERVE_MEMBERS
            if phase_exists_under_lock
            else MAX_PHASE_INITIAL_LAYOUT_RESERVE_MEMBERS
        )
        # refuse an absent, over-cap, or unmeasurable state before any phase write
        try:
            admit_evidence_budget(
                config,
                plan,
                selected_budget_measure,
                initial_reserve,
                "initial phase",
                reserve_members=initial_member_reserve,
            )
        except Exception as error:
            raise PhaseError(
                "initial phase evidence budget forbids mutation"
            ) from error
        phase_layout(
            config,
            plan_raw,
            controller,
            create=not phase_exists_under_lock,
        )
        admit_evidence_budget(
            config,
            plan,
            selected_budget_measure,
            MAX_PHASE_TERMINAL_RESERVE_BYTES,
            "initialized phase",
            reserve_members=MAX_PHASE_TERMINAL_RESERVE_MEMBERS,
        )
        genesis, previous_receipt_raw = read_json(
            config.phase_root / "receipts/0000.json",
            "phase genesis receipt",
        )
        require(
            genesis
            == {
                "completedAttemptIds": [],
                "contractVersion": PHASE_GENESIS_VERSION,
                "fixtureId": controller.FIXTURE_ID,
                "nativeEligible": False,
                "officialTarget": None,
                "phaseGate": PHASE_GATE,
                "phasePlanSha256": sha256(plan_raw),
                "previousReceiptSha256": None,
                "status": "complete-prefix",
            },
            "phase genesis receipt differs",
        )
        # reject non-prefix outer state before deriving or entering the next attempt
        try:
            completed_count, dangling_grants = validate_phase_state(
                config.phase_root, plan
            )
        except Exception as error:
            # never rewrite an already sealed completed phase during validation
            if not completed_phase:
                terminalize(f"phase prefix state differs: {error}", 1)
            raise PhaseError("phase prefix state forbids execution") from error
        require(
            (not completed_phase or completed_count == len(plan["attempts"]))
            and len(dangling_grants) <= 1,
            "phase completion state differs",
        )
        # a cap cannot discard any previously admitted or retained work
        require(
            completed_count + len(dangling_grants) <= limit,
            "retained attempts exceed the diagnostic cap",
        )
        # receipt recovery and new work always follow the same exact ordinal order
        previous_receipt_sha256 = sha256(previous_receipt_raw)
        settled_at = None
        settled_monotonic = None
        phase_source_binding_sha256 = None
        # stop before issuing any grant beyond the requested diagnostic cap
        for ordinal, row in enumerate(plan["attempts"][:limit], start=1):
            selected_source_recheck(config, context)
            selected_warm_recheck(config, plan)
            grant_path = config.phase_root / "grants" / f"{ordinal:04d}.json"
            receipt_path = config.phase_root / "receipts" / f"{ordinal:04d}.json"
            attempt_root = (
                config.phase_root
                / "attempts"
                / f"attempt-{ordinal:04d}-{row['stratum']}"
            )
            # validate every already settled receipt and its recursive attempt seal
            if os.path.lexists(receipt_path):
                try:
                    receipt, receipt_raw = validate_settled_attempt(
                        config.phase_root,
                        grant_path,
                        receipt_path,
                        attempt_root,
                        plan,
                        row,
                        ordinal,
                        previous_receipt_sha256,
                        baseline_identity,
                        controller.FIXTURE_ID,
                        seal_validator,
                    )
                    receipt_binding = receipt["sourceBindingSha256"]
                    # establish once, then require one source identity for the phase
                    if phase_source_binding_sha256 is None:
                        phase_source_binding_sha256 = receipt_binding
                    else:
                        require(
                            receipt_binding == phase_source_binding_sha256,
                            "phase source binding changed across settled attempts",
                        )
                    receipt_finished = parse_utc(
                        receipt["finishedAt"], "phase receipt finish"
                    )
                    require(
                        settled_at is None or settled_at <= receipt_finished,
                        "phase receipt chronology differs",
                    )
                except Exception as error:
                    # terminalize a broken settled prefix without retrying later work
                    if not completed_phase:
                        terminalize(
                            f"settled attempt {ordinal} differs: {error}",
                            ordinal,
                        )
                    raise PhaseError(
                        "settled phase receipt forbids execution"
                    ) from error
                previous_receipt_raw = receipt_raw
                previous_receipt_sha256 = sha256(receipt_raw)
                settled_at = receipt_finished
                settled_monotonic = None
                continue
            # recover only a complete valid sealed attempt after a dangling grant
            if os.path.lexists(grant_path):
                grant_raw = read_regular(
                    grant_path, MAX_JSON_BYTES, "dangling phase grant"
                )
                try:
                    grant = validate_grant(
                        grant_raw,
                        plan,
                        row,
                        ordinal,
                        previous_receipt_sha256,
                    )
                    validate_retained_live(
                        config.phase_root, ordinal, grant, baseline_identity
                    )
                    summary = seal_validator(
                        attempt_root,
                        expected_grant_raw=grant_raw,
                        expected_attempt_id=row["attemptId"],
                        expected_fixture_id=controller.FIXTURE_ID,
                        proof_kind=row["proofKind"],
                        expected_phase_gate=PHASE_GATE,
                    )
                    recovered_finished_at = format_utc(wall_clock())
                    recovered_finished = parse_utc(
                        recovered_finished_at, "phase recovered receipt finish"
                    )
                    require(
                        settled_at is None or settled_at <= recovered_finished,
                        "phase recovered receipt chronology differs",
                    )
                    receipt = build_receipt(
                        summary,
                        plan,
                        row,
                        ordinal,
                        previous_receipt_sha256,
                        grant_raw,
                        recovered_finished_at,
                    )
                    admit_evidence_budget(
                        config,
                        plan,
                        selected_budget_measure,
                        MAX_JSON_BYTES + MAX_PHASE_TERMINAL_RESERVE_BYTES,
                        "recovered receipt reserve",
                        reserve_members=(MAX_PHASE_RECORD_AND_TERMINAL_RESERVE_MEMBERS),
                    )
                    write_json(receipt_path, receipt)
                    admit_evidence_budget(
                        config,
                        plan,
                        selected_budget_measure,
                        0,
                        "recovered attempt",
                        reserve_members=MAX_PHASE_TERMINAL_RESERVE_MEMBERS,
                    )
                    previous_receipt_raw = canonical_bytes(receipt)
                    previous_receipt_sha256 = sha256(previous_receipt_raw)
                    recovered_binding = receipt["sourceBindingSha256"]
                    # recover only the same phase-wide reviewed source identity
                    if phase_source_binding_sha256 is None:
                        phase_source_binding_sha256 = recovered_binding
                    else:
                        require(
                            recovered_binding == phase_source_binding_sha256,
                            "phase source binding changed on recovery",
                        )
                    settled_at = parse_utc(
                        receipt["finishedAt"], "phase receipt finish"
                    )
                    settled_monotonic = monotonic()
                    continue
                except Exception as error:
                    terminalize(
                        f"dangling grant is not one complete sealed attempt: {error}",
                        ordinal,
                    )
                    raise PhaseError("dangling phase grant forbids retry") from error
            # an attempt namespace without its durable outer grant is never rerunnable
            if os.path.lexists(attempt_root):
                terminalize(
                    "attempt root exists without its exact outer grant",
                    ordinal,
                )
                raise PhaseError("ungranted attempt root forbids retry")
            enforce_budget(
                MAX_ATTEMPT_EVIDENCE_BYTES + MAX_PHASE_ATTEMPT_OVERHEAD_BYTES,
                f"attempt {ordinal} pre-admission",
                ordinal,
                MAX_PHASE_ATTEMPT_MEMBER_RESERVE,
            )
            current_now = wall_clock()
            # enforce UTC pacing on resume and monotonic pacing within this process
            if settled_monotonic is not None:
                monotonic_remaining = 0.5 - (monotonic() - settled_monotonic)
                require(
                    monotonic_remaining <= 0.5,
                    "phase monotonic clock moved backwards",
                )
                # wait only the unsatisfied portion of the fixed pacing interval
                if monotonic_remaining > 0:
                    sleep(monotonic_remaining)
            elif settled_at is not None:
                utc_remaining = 0.5 - (current_now - settled_at).total_seconds()
                require(utc_remaining <= 0.5, "phase UTC clock moved backwards")
                # use UTC only when the settled receipt predates this process
                if utc_remaining > 0:
                    sleep(utc_remaining)
            # renew before admission when the retained observation cannot stay fresh
            try:
                live_receipt, _live_raw = read_json(
                    current_live_path, "current live receipt"
                )
                live_completed = parse_utc(
                    live_receipt.get("capturedCompletedAt"),
                    "current live completion",
                )
                # refresh only through the caller's independently reviewed collector
                if (current_now - live_completed).total_seconds() > 480:
                    current_live_path, current_live_sha256 = renew_phase_live_receipt(
                        config,
                        context,
                        plan,
                        ordinal,
                        baseline_identity,
                        selected_renewal,
                        wall_clock,
                        selected_source_recheck,
                        execute=renewal_execute,
                    )
                retained_live, retained_live_sha256, identity, _completed = (
                    admit_live_receipt(
                        current_live_path,
                        current_live_sha256,
                        baseline_identity,
                        config.phase_root,
                        ordinal,
                        wall_clock(),
                    )
                )
            except Exception as error:
                terminalize(
                    f"attempt {ordinal} live admission failed without retry: {error}",
                    ordinal,
                )
                raise PhaseError("phase live admission forbids retry") from error
            enforce_budget(
                MAX_ATTEMPT_EVIDENCE_BYTES + MAX_PHASE_ATTEMPT_OVERHEAD_BYTES,
                f"attempt {ordinal} post-renewal",
                ordinal,
                MAX_PHASE_ATTEMPT_MEMBER_RESERVE,
            )
            require(identity == baseline_identity, "phase live source identity differs")
            attempt_config, attempt_context = attempt_inputs(
                config,
                plan,
                controller,
                ordinal,
                retained_live,
                retained_live_sha256,
            )
            try:
                admitted = selected_admit(
                    attempt_config,
                    attempt_context,
                    wall_clock(),
                )
            except Exception as error:
                terminalize(
                    f"attempt {ordinal} admission failed without retry: {error}",
                    ordinal,
                )
                raise
            grant = build_grant(
                plan,
                ordinal,
                previous_receipt_sha256,
                retained_live_sha256,
            )
            try:
                require(
                    SHA256_PATTERN.fullmatch(admitted.source_binding_sha256 or "")
                    is not None
                    and (
                        phase_source_binding_sha256 is None
                        or admitted.source_binding_sha256 == phase_source_binding_sha256
                    ),
                    "phase source binding changed before grant",
                )
            except Exception as error:
                terminalize(
                    f"attempt {ordinal} source binding changed: {error}",
                    ordinal,
                )
                raise PhaseError("phase source binding forbids execution") from error
            # let the first admitted attempt establish the phase-wide binding
            if phase_source_binding_sha256 is None:
                phase_source_binding_sha256 = admitted.source_binding_sha256
            grant["sourceBindingSha256"] = admitted.source_binding_sha256
            grant_raw = canonical_bytes(grant)
            enforce_budget(
                MAX_ATTEMPT_EVIDENCE_BYTES + MAX_PHASE_ATTEMPT_OVERHEAD_BYTES,
                f"attempt {ordinal} pre-grant",
                ordinal,
                MAX_PHASE_ATTEMPT_MEMBER_RESERVE,
            )
            create_once(grant_path, grant_raw)
            # enter the workload only after local admission and its exact durable grant
            try:
                selected_execute(admitted, lock_identity, grant_raw)
                admit_evidence_budget(
                    config,
                    plan,
                    selected_budget_measure,
                    0,
                    f"attempt {ordinal} post-execution",
                    reserve_members=MAX_PHASE_TERMINAL_RESERVE_MEMBERS,
                )
            except Exception as error:
                terminalize(
                    f"attempt {ordinal} failed without retry: {error}",
                    ordinal,
                )
                raise
            try:
                summary = seal_validator(
                    attempt_config.evidence_root,
                    expected_grant_raw=grant_raw,
                    expected_attempt_id=row["attemptId"],
                    expected_fixture_id=controller.FIXTURE_ID,
                    proof_kind=row["proofKind"],
                    expected_phase_gate=PHASE_GATE,
                )
            except Exception as error:
                terminalize(
                    f"attempt {ordinal} seal failed without retry: {error}",
                    ordinal,
                )
                raise PhaseError("attempt seal forbids retry") from error
            finished_at = format_utc(wall_clock())
            require(
                settled_at is None
                or settled_at <= parse_utc(finished_at, "phase receipt finish"),
                "phase receipt chronology differs",
            )
            receipt = build_receipt(
                summary,
                plan,
                row,
                ordinal,
                previous_receipt_sha256,
                grant_raw,
                finished_at,
            )
            enforce_budget(
                MAX_JSON_BYTES + MAX_PHASE_TERMINAL_RESERVE_BYTES,
                f"attempt {ordinal} receipt reserve",
                ordinal,
                MAX_PHASE_RECORD_AND_TERMINAL_RESERVE_MEMBERS,
            )
            write_json(receipt_path, receipt)
            enforce_budget(0, f"attempt {ordinal} settled", ordinal + 1)
            previous_receipt_raw = canonical_bytes(receipt)
            previous_receipt_sha256 = sha256(previous_receipt_raw)
            settled_at = parse_utc(finished_at, "phase receipt finish")
            settled_monotonic = monotonic()
        final = {
            "attemptCount": limit,
            "contractVersion": PHASE_FINAL_VERSION,
            "fixtureId": controller.FIXTURE_ID,
            "lastReceiptSha256": previous_receipt_sha256,
            "nativeEligible": False,
            "officialTarget": None,
            "phaseGate": PHASE_GATE,
            "phasePlanSha256": sha256(plan_raw),
            "sourceBindingSha256": phase_source_binding_sha256,
            "status": (
                "diagnostic-prefix-complete-nonpromotable"
                if limit < len(plan["attempts"])
                else "complete-nonpromotable"
            ),
        }
        enforce_budget(
            MAX_JSON_BYTES + MAX_PHASE_SEAL_BYTES,
            "pre-final phase",
            limit + 1,
        )
        # reuse only an exact already sealed final result on completed resume
        if completed_phase:
            existing, _raw = read_json(config.phase_root / "final.json", "phase final")
            require(existing == final, "completed phase final receipt differs")
        else:
            write_json(config.phase_root / "final.json", final)
            seal_phase_root(config.phase_root)
        admit_evidence_budget(config, plan, selected_budget_measure, 0, "final phase")
        return final


# validate one outer receipt against the helper's exact digest summary
def validate_receipt(
    receipt,
    summary,
    plan,
    row,
    ordinal,
    previous_receipt_sha256,
    grant_raw,
):
    require(
        receipt
        == build_receipt(
            summary,
            plan,
            row,
            ordinal,
            previous_receipt_sha256,
            grant_raw,
            receipt.get("finishedAt"),
        ),
        "phase receipt or previous-chain authority differs",
    )
    return receipt


# build one receipt from only the recursively validated attempt summary
def build_receipt(
    summary,
    plan,
    row,
    ordinal,
    previous_receipt_sha256,
    grant_raw,
    finished_at,
):
    required = {
        "attemptId",
        "contractVersion",
        "fixtureId",
        "nativeEligible",
        "officialTarget",
        "phaseGate",
        "phaseGrantSha256",
        "proofKind",
        "rawCustodySummarySha256",
        "rawOutputSha256s",
        "rawSealSha256",
        "sealedMemberCount",
        "sealedMemberSetSha256",
        "semanticResourceProofSha256",
        "terminalSha256",
        "terminalResultSha256",
        "totalEvidenceBytes",
    }
    # parse the exact grant already recursively bound by the helper
    try:
        grant = json.loads(grant_raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise PhaseError("phase grant bytes are invalid") from error
    output_sha256s = (
        summary.get("rawOutputSha256s") if isinstance(summary, dict) else None
    )
    require(
        isinstance(summary, dict)
        and set(summary) == required
        and summary.get("contractVersion")
        == "weather-native-cold-phase-attempt-seal-validation/v1"
        and summary.get("attemptId") == row["attemptId"]
        and summary.get("fixtureId") == plan["fixtureId"]
        and summary.get("proofKind") == row["proofKind"]
        and summary.get("phaseGate") == PHASE_GATE
        and summary.get("nativeEligible") is False
        and summary.get("officialTarget") is None
        and all(
            isinstance(summary.get(field), str)
            and SHA256_PATTERN.fullmatch(summary[field]) is not None
            for field in (
                "phaseGrantSha256",
                "rawCustodySummarySha256",
                "rawSealSha256",
                "sealedMemberSetSha256",
                "semanticResourceProofSha256",
                "terminalSha256",
                "terminalResultSha256",
            )
        )
        and summary["phaseGrantSha256"] == sha256(grant_raw)
        and isinstance(output_sha256s, list)
        and len(output_sha256s) == 2
        and len(set(output_sha256s)) == 2
        and all(
            isinstance(value, str) and SHA256_PATTERN.fullmatch(value) is not None
            for value in output_sha256s
        )
        and type(summary.get("sealedMemberCount")) is int
        and summary["sealedMemberCount"] > 0
        and type(summary.get("totalEvidenceBytes")) is int
        and summary["totalEvidenceBytes"] > 0
        and canonical_bytes(grant) == grant_raw
        and grant.get("sourceBindingSha256") is not None,
        "attempt seal digest summary differs",
    )
    parse_utc(finished_at, "phase receipt finish")
    return {
        "attemptId": row["attemptId"],
        "contractVersion": PHASE_RECEIPT_VERSION,
        "finishedAt": finished_at,
        "fixtureId": plan["fixtureId"],
        "phaseGrantSha256": summary["phaseGrantSha256"],
        "liveReceiptSha256": grant["liveReceiptSha256"],
        "nativeEligible": False,
        "officialTarget": None,
        "ordinal": ordinal,
        "phaseGate": PHASE_GATE,
        "phasePlanSha256": sha256(canonical_bytes(plan)),
        "previousReceiptSha256": previous_receipt_sha256,
        "proofKind": row["proofKind"],
        "rawCustodySummarySha256": summary["rawCustodySummarySha256"],
        "rawOutputSha256s": output_sha256s,
        "rawSealSha256": summary["rawSealSha256"],
        "sealedMemberCount": summary["sealedMemberCount"],
        "sealedMemberSetSha256": summary["sealedMemberSetSha256"],
        "semanticResourceProofSha256": summary["semanticResourceProofSha256"],
        "sourceBindingSha256": grant["sourceBindingSha256"],
        "status": "complete-attempt-nonpromotable",
        "stratum": row["stratum"],
        "terminalSha256": summary["terminalSha256"],
        "terminalResultSha256": summary["terminalResultSha256"],
        "totalEvidenceBytes": summary["totalEvidenceBytes"],
    }


# parse the exact phase and live-renewal source CLI
def parse_args(argv=None):
    repository = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase-root", required=True, type=Path)
    parser.add_argument("--phase-plan", required=True, type=Path)
    parser.add_argument("--expected-phase-plan-sha256", required=True)
    parser.add_argument("--expected-phase-runner-sha256", required=True)
    parser.add_argument("--expected-renewal-helper-sha256", required=True)
    parser.add_argument("--expected-renewal-genesis-sha256", required=True)
    parser.add_argument("--expected-controller-sha256", required=True)
    parser.add_argument("--attempt-seal-helper", required=True, type=Path)
    parser.add_argument("--expected-attempt-seal-helper-sha256", required=True)
    parser.add_argument("--warm-root", required=True, type=Path)
    parser.add_argument("--stage-manifest", required=True, type=Path)
    parser.add_argument("--stage-bundle", required=True, type=Path)
    parser.add_argument("--stage-receipt", required=True, type=Path)
    parser.add_argument("--live-receipt", required=True, type=Path)
    parser.add_argument("--live-collector", required=True, type=Path)
    parser.add_argument("--renewal-helper", required=True, type=Path)
    parser.add_argument("--renewal-genesis", required=True, type=Path)
    parser.add_argument("--prior-start", required=True, type=Path)
    parser.add_argument("--maximum-attempts", type=int)
    parser.add_argument(
        "--sudo-password-file",
        type=Path,
        default=Path.home() / ".config/ansel/host-login.env",
    )
    parser.add_argument(
        "--known-hosts-file", type=Path, default=Path.home() / ".ssh/known_hosts"
    )
    args = parser.parse_args(argv)
    return (
        PhaseConfig(
            repository=repository,
            phase_root=args.phase_root,
            plan_path=args.phase_plan,
            warm_root=args.warm_root,
            stage_manifest=args.stage_manifest,
            stage_bundle=args.stage_bundle,
            stage_receipt=args.stage_receipt,
            live_receipt=args.live_receipt,
            live_collector=args.live_collector,
            renewal_helper=args.renewal_helper,
            renewal_genesis=args.renewal_genesis,
            prior_start=args.prior_start,
            attempt_seal_helper=args.attempt_seal_helper,
            sudo_password_file=args.sudo_password_file,
            known_hosts_file=args.known_hosts_file,
            maximum_attempts=args.maximum_attempts,
        ),
        PhaseContext(
            phase_plan_sha256=args.expected_phase_plan_sha256,
            phase_runner_sha256=args.expected_phase_runner_sha256,
            renewal_helper_sha256=args.expected_renewal_helper_sha256,
            renewal_genesis_sha256=args.expected_renewal_genesis_sha256,
            controller_sha256=args.expected_controller_sha256,
            attempt_seal_helper_sha256=args.expected_attempt_seal_helper_sha256,
        ),
    )


# execute only after every independently supplied phase source digest is admitted
def main(argv=None):
    os.umask(0o077)
    try:
        config, context = parse_args(argv)
        controller = load_module(
            config.repository / "scripts/native-benchmark-fresh-cold-controller.py",
            "native_benchmark_fresh_cold_controller_phase",
            context.controller_sha256,
        )
        helper = load_module(
            config.attempt_seal_helper,
            "native_benchmark_cold_phase_attempt_seal",
            context.attempt_seal_helper_sha256,
        )
        run_phase(
            config,
            context,
            controller=controller,
            seal_validator=helper.validate_attempt_seal,
        )
        return 0
    except (PhaseError, OSError, KeyError, TypeError, ValueError) as error:
        print(f"native-benchmark-fresh-cold-phase-runner: {error}", file=sys.stderr)
        return 1


# keep source imports and pure tests free of phase side effects
if __name__ == "__main__":
    raise SystemExit(main())
