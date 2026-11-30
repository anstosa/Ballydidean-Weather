#!/usr/bin/env python3
"""Run one fail-closed source-bound slot-01 DB/OS-cold observation."""

import argparse
import base64
import contextlib
import datetime
import errno
import fcntl
import hashlib
import importlib.util
import io
import ipaddress
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

FIXTURE_ID = "rust-rewrite-d2f5a81e164c7b2e"
FIXTURE_ROOT = Path("/var/lib/weather-native-benchmark") / FIXTURE_ID
RUNTIME_ROOT = Path("/run") / f"weather-native-benchmark-{FIXTURE_ID}"
VOLUME_PREFIX = f"weather-native-benchmark-{FIXTURE_ID}-"
TARGET_VOLUME = VOLUME_PREFIX + "slot-01"
DEPLOYMENT_ROOT = Path("/opt/weather/current")
PRIOR_NODE_START_SHA256 = (
    "dfbd96709d1b66e6fa425874e90aa653c6e44b15c1c3816c37e2b5c2f7692532"
)
MASTER_MACHINE_SHA256 = (
    "0a9f3ce03a9d25d09565428c589235dce5cfe4a43e5b93dc8d2090f3ac012cca"
)
MASTER_SSH_HOST = "admin@192.168.11.10"
MASTER_BOOT_ID = "e3a218cb-2cac-45b8-a519-bde58f630580"
MASTER_NODE = "/home/admin/n/bin/node"
MASTER_NODE_SHA256 = "16143bdaa79716e871d3d9b2f50ce680bca293eba7f0c3fc1d004ed2258fc839"
MASTER_NODE_VERSION = "v24.12.0"
MASTER_AFFINITY = [0, 1]
SOURCE_REVISION = "0bccbaf28de39b68a11f24e09661f1edf842c105"
WARM_ATTEMPTS = 5600
LIVE_MAX_AGE_SECONDS = 600
MAX_JSON_BYTES = 16 * 1024 * 1024
MAX_BUNDLE_BYTES = 4 * 1024 * 1024
MAX_HOST_OUTPUT_BYTES = 16 * 1024 * 1024
MAXIMUM_PHASE_EVIDENCE_BYTES = 512 * 1024 * 1024
MAX_ATTEMPT_EVIDENCE_BYTES = 256 * 1024 * 1024
MAX_TRANSPORT_EVIDENCE_BYTES = 64 * 1024 * 1024
MAX_RAW_RECORDER_EVIDENCE_BYTES = 64 * 1024 * 1024
MAX_MASTER_CLIENT_STDERR_BYTES = 8 * 1024 * 1024
MAX_DIRECT_CONTROLLER_EVIDENCE_BYTES = 118 * 1024 * 1024
MAX_TERMINAL_EVIDENCE_BYTES = 1024 * 1024
MAX_SEAL_EVIDENCE_BYTES = 1024 * 1024
MAX_CONTROLLER_EVIDENCE_MEMBERS = 32_768
FIXTURE_READY_TIMEOUT_SECONDS = 30
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
CAPTURE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
EVIDENCE_NAME_PATTERN = re.compile(
    r"blueberry-native-slot01-(application-cache-cold|process-pool-cold|db-os-cold)-fresh-"
    r"[0-9]{8}-[0-9]{6}"
)
PHASE_ATTEMPT_EVIDENCE_NAME_PATTERN = re.compile(
    r"attempt-[0-9]{4}-(application-cache-cold|process-pool-cold|db-os-cold)"
)
ATTEMPT_PATTERN = re.compile(
    r"planned-functional-v4-r2:run-slot-01:(1[0-9]{3}):"
    r"([a-z0-9][a-z0-9.-]*):"
    r"(application-cache-cold|process-pool-cold|db-os-cold)"
)

EXCLUSIVE_SOURCE_FILES = (
    "native-benchmark-node-api.py",
    "native-benchmark-exclusive-parent-slices.py",
    "native-benchmark-exclusive-parent-resources.py",
    "native-benchmark-service-resources.py",
    "native-benchmark-live-observation.py",
    "native-benchmark-retention-extension.py",
)
STAGE_SOURCE_FILES = (
    "native-benchmark-cold-proof.py",
    "native-benchmark-consumed-worker-history.py",
    "native-benchmark-consumed-worker-reset.py",
    "native-benchmark-exclusive-parent-resources.py",
    "native-benchmark-exclusive-parent-slices.py",
    "native-benchmark-exclusive-worker-current.py",
    "native-benchmark-expiry-admission.py",
    "native-benchmark-expiry-custody.py",
    "native-benchmark-fixture-restore.py",
    "native-benchmark-live-observation.py",
    "native-benchmark-node-api.py",
    "native-benchmark-open-meteo-current-cassette.mjs",
    "native-benchmark-retention-extension.py",
    "native-benchmark-service-resources.py",
    "native-benchmark-storage-admission.py",
    "native-benchmark-worker-current-db.py",
)
MASTER_SOURCE_FILES = (
    "backend-performance-direct-native-cold-client.mjs",
    "backend-performance-direct-native-http-client.mjs",
    "backend-performance-direct-binding.mjs",
    "backend-performance-direct-evaluator.mjs",
    "backend-performance-functional-schedule.mjs",
    "backend-performance-amended-schedule.mjs",
    "backend-performance-workload.mjs",
    "backend-performance-receipts.mjs",
    "backend-host-observation.mjs",
    "schema-preserving-release.mjs",
)
MASTER_CONFIG_FILES = (
    "backend-performance-functional-disposition-v4.json",
    "backend-performance-amended-disposition-v1.json",
    "backend-performance-workload-v2.json",
)
WARM_PLAN_KEYS = {
    "attemptId",
    "body",
    "expectedStatuses",
    "headers",
    "method",
    "operationId",
    "path",
    "runSlotId",
    "stratum",
    "timeoutMs",
}
WARM_ATTEMPT_KEYS = {
    "attemptId",
    "elapsedNanoseconds",
    "errorCategory",
    "httpStatus",
    "operationId",
    "preparationClassification",
    "requestBodyBytes",
    "responseBodyBytes",
    "runSlotId",
    "semanticClassification",
    "stratum",
    "terminalCategory",
}
RELEASE = "2026.11.04-6"
SCHEMA_RELEASE = "2026.11.03-3"
SCHEMA_REVISION = "7e045d5bc69969e9247440ce3b70744e1f9ef6c4"
MIGRATION_LEDGER_SHA256 = (
    "ef2efed497642d29e17519543a1a405d0591d79e2fc20d9b3be57db9178409bd"
)
MIGRATION_COUNT = 23
FUNCTIONAL_DEFINITION_SHA256 = (
    "7cef887550b999edd4af2e5095778031abd2ec3a454e5a2324c67556c31f9be9"
)
WORKLOAD_SHA256 = "b44eb296f1145a55202e941e24e750c0b0d5a4c37075c6f8e9ca346470bca53f"
FUNCTIONAL_SCHEDULE_VERSION = (
    "weather-backend-performance-schedule/functional-v4-r2-draft"
)
APPROVED_WARM_SUMMARY_SHA256 = (
    "9a2c32c8e6309539051fdd15a6354f543d54c819d771211833f3795d9d438f08"
)
APPROVED_PAUSE_POLICY = (
    "same evaluator process within each segment; checkpoint after every 40 terminal "
    "attempts, >=90s, or ordinary HTTP error; pause before the next request on "
    "transient client/server/control headroom veto; issue no request during a pause; "
    "require two consecutive clear client/server probes separated by 15s; resume the "
    "same exact next attempt without pooling or retry"
)
APPROVED_MATCHED_POLICY = (
    "same master/client runtime+affinity, same process boundary, same request/error/"
    "resource pause rules in candidate; no earlier canceled cohorts"
)
COMPARISON_LIMITATION = (
    "this client does not itself reproduce the approved two-process split or six "
    "supervised pause boundaries"
)
SOURCE_BINDING_OUTER_FIELDS = (
    "restoreHandoffSha256",
    "deploymentEnvironmentSha256",
    "currentReleaseStateSha256",
    "release",
    "candidateCatalogSha256",
    "captureEpochSha256",
    "postgresImage",
    "postgresImageId",
    "serverImage",
    "serverImageId",
    "webImage",
    "webImageId",
)
APPLICATION_CACHE_COLD_ATTEMPTS = (
    "planned-functional-v4-r2:run-slot-01:1121:edge.viewer-context:application-cache-cold",
    "planned-functional-v4-r2:run-slot-01:1122:edge.forecast-observations:application-cache-cold",
    "planned-functional-v4-r2:run-slot-01:1123:edge.solar-cloud-evidence:application-cache-cold",
)
PROCESS_POOL_COLD_ATTEMPTS = (
    "planned-functional-v4-r2:run-slot-01:1124:page.home:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1125:page.logs:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1126:page.map:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1127:page.forecast:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1128:page.trends:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1129:page.settings:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1130:page.privacy:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1131:api.sites:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1132:api.health:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1133:api.current:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1134:api.daily-precipitation:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1135:api.history-25:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1136:api.forecast-default:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1137:api.forecast-1d:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1138:api.forecast-5d:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1139:api.forecast-10d:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1140:api.forecast-overnight:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1141:api.rain-collection:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1142:api.trends:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1143:api.tides:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1144:edge.viewer-context:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1145:edge.property-sensor-layout:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1146:edge.forecast-adjustment-settings:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1147:edge.widget-forecast-v1:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1148:edge.widget-forecast-v2:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1149:edge.widget-forecast-v3:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1150:edge.forecast-observations:process-pool-cold",
    "planned-functional-v4-r2:run-slot-01:1151:edge.solar-cloud-evidence:process-pool-cold",
)
DB_OS_COLD_ATTEMPTS = (
    "planned-functional-v4-r2:run-slot-01:1152:page.home:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1153:page.logs:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1154:page.map:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1155:page.forecast:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1156:page.trends:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1157:page.settings:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1158:page.privacy:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1159:api.sites:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1160:api.health:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1161:api.current:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1162:api.daily-precipitation:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1163:api.history-25:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1164:api.forecast-default:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1165:api.forecast-1d:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1166:api.forecast-5d:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1167:api.forecast-10d:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1168:api.forecast-overnight:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1169:api.rain-collection:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1170:api.trends:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1171:api.tides:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1172:edge.viewer-context:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1173:edge.property-sensor-layout:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1174:edge.forecast-adjustment-settings:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1175:edge.widget-forecast-v1:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1176:edge.widget-forecast-v2:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1177:edge.widget-forecast-v3:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1178:edge.forecast-observations:db-os-cold",
    "planned-functional-v4-r2:run-slot-01:1179:edge.solar-cloud-evidence:db-os-cold",
)
ALL_COLD_ATTEMPTS = (
    *APPLICATION_CACHE_COLD_ATTEMPTS,
    *PROCESS_POOL_COLD_ATTEMPTS,
    *DB_OS_COLD_ATTEMPTS,
)
CANONICAL_ATTEMPTS = DB_OS_COLD_ATTEMPTS
PHASE_PLAN_VERSION = "weather-native-fresh-cold-phase-plan/v1"
PHASE_PREFIX_VERSION = "weather-native-fresh-cold-phase-prefix/v1"
PHASE_RECEIPT_VERSION = "weather-native-fresh-cold-phase-receipt/v1"
PHASE_OWNED_PLAN_VERSION = "weather-native-fresh-cold-phase-plan/v2"
PHASE_OWNED_GRANT_VERSION = "weather-native-fresh-cold-phase-grant/v2"
PHASE_OWNED_GATE = "phase-owned-ordered-nonpromotable"
PHASE_OWNED_SOURCE_KEYS = frozenset(
    {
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
)


class ControllerError(RuntimeError):
    """Report one incomplete or inconsistent controller operation."""


@dataclass(frozen=True)
class ColdAttemptSpec:
    """Close one reviewed cold attempt to its physical proof strategy."""

    attempt_id: str
    stratum: str
    operation_id: str
    expected_remote_port: int
    expected_preparation_classification: str
    proof_kind: str


@dataclass(frozen=True)
class ExpectedContext:
    """Hold independently fixed local evidence identities."""

    repository: Path
    warm_root: Path
    stage_manifest_sha256: str
    stage_bundle_sha256: str
    warm_plan_sha256: str
    live_collector_sha256: str
    transport_sha256: str
    raw_custody_sha256: str
    master_source_bundle_sha256: str
    master_source_receipt_sha256: str
    attempt_row_sha256: str
    prior_start_sha256: str = PRIOR_NODE_START_SHA256
    phase_plan_sha256: str | None = None
    phase_prefix_sha256: str | None = None


@dataclass(frozen=True)
class ControllerConfig:
    """Hold caller-selected paths and one canonical attempt."""

    evidence_root: Path
    warm_root: Path
    stage_manifest: Path
    stage_bundle: Path
    stage_receipt: Path
    stage_receipt_sha256: str
    live_receipt: Path
    live_receipt_sha256: str
    live_collector: Path
    prior_start: Path
    attempt_id: str
    capture_id: str
    sudo_password_file: Path
    known_hosts_file: Path
    phase_plan: Path | None = None
    phase_prefix_receipt: Path | None = None
    phase_root: Path | None = None


@dataclass(frozen=True)
class Preflight:
    """Retain all local proof admitted before remote construction."""

    config: ControllerConfig
    context: ExpectedContext
    warm_manifest: dict
    warm_terminal: dict
    stage_manifest: dict
    stage_receipt: dict
    live_receipt: dict
    prior_start: dict
    source_binding: dict
    source_binding_sha256: str
    live_receipt_raw: bytes
    master_sources: dict
    master_source_bundle: bytes
    master_source_bundle_sha256: str
    master_source_receipt: dict
    master_source_receipt_sha256: str
    canonical_attempt: dict
    canonical_attempt_sha256: str
    attempt_spec: ColdAttemptSpec
    phase_owned: bool
    phase_plan: dict | None
    phase_prefix: dict | None
    phase_prefix_sha256: str | None
    controller_sha256: str
    transport_sha256: str
    raw_custody_sha256: str
    expected_remote_port: int


# encode one stable receipt
def canonical_bytes(value):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


# reproduce the reviewed direct binding's canonical workload identity
def workload_identity_sha256(attempt):
    value = {
        "attempts": [attempt],
        "functionalDefinitionSha256": FUNCTIONAL_DEFINITION_SHA256,
        "functionalScheduleVersion": FUNCTIONAL_SCHEDULE_VERSION,
        "maximumResponseBytes": 16 * 1024 * 1024,
        "workloadSha256": WORKLOAD_SHA256,
    }
    return sha256(canonical_bytes(value)[:-1])


# digest exact bytes
def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


# derive one closed strategy without accepting caller-selected physical semantics
def cold_attempt_spec(attempt_id):
    match = (
        ATTEMPT_PATTERN.fullmatch(attempt_id) if isinstance(attempt_id, str) else None
    )
    require(
        match is not None and attempt_id in ALL_COLD_ATTEMPTS,
        "attempt is not one canonical slot-01 cold operation",
    )
    operation_id = match.group(2)
    stratum = match.group(3)
    expected_remote_port = 3001 if operation_id.startswith("api.") else 3000
    # bind each source stratum to its reviewed evaluator preparation contract
    if stratum == "application-cache-cold":
        preparation = "fresh-disposable-application-cache"
        proof_kind = "exclusive-prestart"
    elif stratum == "process-pool-cold":
        preparation = "fresh-disposable-os-process-and-loopback-listener"
        proof_kind = "exclusive-prestart"
    else:
        preparation = "fresh-disposable-db-os-cold-api"
        proof_kind = "db-os-d-loop"
    return ColdAttemptSpec(
        attempt_id=attempt_id,
        stratum=stratum,
        operation_id=operation_id,
        expected_remote_port=expected_remote_port,
        expected_preparation_classification=preparation,
        proof_kind=proof_kind,
    )


# raise one consistent controller failure
def require(condition, message):
    # reject the unsafe branch
    if not condition:
        raise ControllerError(message)


# parse one utc timestamp
def parse_utc(value, label):
    require(isinstance(value, str), f"{label} timestamp is missing")
    # normalize the only admitted utc suffix
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ControllerError(f"{label} timestamp is invalid") from error
    require(parsed.tzinfo is not None, f"{label} timestamp lacks timezone")
    return parsed.astimezone(datetime.timezone.utc)


# emit one millisecond utc timestamp
def utc_now():
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


# project one helper whole-second timestamp to canonical client milliseconds
def canonical_milliseconds(value, label):
    require(
        isinstance(value, str)
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",
            value,
        )
        is not None,
        f"{label} is not a canonical helper timestamp",
    )
    parsed = parse_utc(value, label)
    return parsed.strftime("%Y-%m-%dT%H:%M:%S.000Z")


# parse one JavaScript-canonical millisecond UTC timestamp
def javascript_milliseconds(value, label):
    require(
        isinstance(value, str)
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:"
            r"[0-9]{2}\.[0-9]{3}Z",
            value,
        )
        is not None,
        f"{label} is not a JavaScript-canonical timestamp",
    )
    return parse_utc(value, label)


# read one stable bounded regular file
def read_regular(path, maximum, label):
    path = Path(path)
    require(path.is_absolute(), f"{label} path must be absolute")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    # retain one pinned file through the read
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
        # consume the exact admitted size
        while remaining:
            chunk = os.read(descriptor, min(65536, remaining))
            require(bool(chunk), f"{label} read ended early")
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


# hold the one existing ultragoal resource lock for the complete controller lifetime
@contextlib.contextmanager
def resource_heavy_lock(context):
    path = context.repository / ".omx" / "ultragoal" / "resource-heavy.lock"
    require(
        path.is_absolute() and path.resolve(strict=True) == path,
        "resource-heavy lock path differs",
    )
    descriptor = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    opening = os.fstat(descriptor)
    # close the descriptor if its exact pre-lock identity is not admitted
    try:
        require(
            stat.S_ISREG(opening.st_mode)
            and stat.S_IMODE(opening.st_mode) == 0o600
            and opening.st_uid == os.geteuid()
            and opening.st_gid == os.getegid()
            and opening.st_nlink == 1
            and opening.st_size == 0,
            "resource-heavy lock identity differs",
        )
    except BaseException:
        os.close(descriptor)
        raise
    # refuse to wait behind or overlap any other heavy operation
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        os.close(descriptor)
        # normalize only the expected contention result
        if error.errno in (errno.EACCES, errno.EAGAIN):
            raise ControllerError("resource-heavy lock is already held") from error
        raise
    try:
        current = os.stat(path, follow_symlinks=False)
        require(
            (
                current.st_dev,
                current.st_ino,
                current.st_mode,
                current.st_uid,
                current.st_gid,
            )
            == (
                opening.st_dev,
                opening.st_ino,
                opening.st_mode,
                opening.st_uid,
                opening.st_gid,
            ),
            "resource-heavy lock changed after acquisition",
        )
        yield {
            "device": opening.st_dev,
            "inode": opening.st_ino,
            "mode": stat.S_IMODE(opening.st_mode),
            "path": str(path),
        }
    finally:
        # recheck the named lock even when the guarded controller raises
        try:
            closing = os.stat(path, follow_symlinks=False)
            require(
                (
                    closing.st_dev,
                    closing.st_ino,
                    closing.st_mode,
                    closing.st_uid,
                    closing.st_gid,
                )
                == (
                    opening.st_dev,
                    opening.st_ino,
                    opening.st_mode,
                    opening.st_uid,
                    opening.st_gid,
                ),
                "resource-heavy lock changed before release",
            )
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)


# parse one bounded json document
def read_json(path, maximum, label):
    raw = read_regular(path, maximum, label)
    # decode one complete document
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ControllerError(f"{label} is not valid JSON") from error
    require(isinstance(value, dict), f"{label} must be an object")
    return value, raw


# validate one sha256sum closure
def validate_sha256sums(root):
    sums_path = root / "SHA256SUMS"
    raw = read_regular(sums_path, 1024 * 1024, "warm SHA256SUMS")
    records = {}
    # validate every retained member
    for line in raw.decode("ascii", errors="strict").splitlines():
        parts = line.split("  ", 1)
        require(
            len(parts) == 2
            and SHA256_PATTERN.fullmatch(parts[0]) is not None
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", parts[1]) is not None
            and parts[1] not in records
            and parts[1] != "SHA256SUMS",
            "warm SHA256SUMS contains an unsafe member",
        )
        records[parts[1]] = parts[0]
    require(records, "warm SHA256SUMS is empty")
    # bind every listed file byte for byte
    for name, digest in records.items():
        member = read_regular(root / name, 512 * 1024 * 1024, f"warm {name}")
        require(sha256(member) == digest, f"warm {name} digest differs")
    return records


# classify one closed warm response using the actual retained semantic shapes
def classify_warm_terminal(attempt):
    complete = (
        attempt.get("terminalCategory") == "completed"
        and attempt.get("errorCategory") is None
        and attempt.get("httpStatus") == 200
        and attempt.get("semanticClassification") == "complete-html-or-json"
    )
    http_error = (
        attempt.get("terminalCategory") == "error"
        and attempt.get("errorCategory") == "http"
        and type(attempt.get("httpStatus")) is int
        and attempt.get("semanticClassification") == "status-only"
    )
    return complete, http_error


# validate the clean 5600-request terminal seal
def validate_warm_root(config, context):
    warm_root = config.warm_root
    require(
        warm_root.resolve(strict=True) == context.warm_root.resolve(strict=True),
        "warm evidence root differs from the approved fresh cohort",
    )
    records = validate_sha256sums(warm_root)
    required = {
        "attempts.jsonl",
        "client.jsonl",
        "combined-attempts.jsonl",
        "entered.jsonl",
        "manifest.json",
        "plan-metadata.json",
        "plan.json",
        "run.jsonl",
        "cleanup.jsonl",
        "client-stderr.txt",
        "source-initial.SHA256SUMS",
        "client.mjs",
        "evaluator.mjs",
        "client-observe.py",
        "observe.py",
        "supervise.py",
        "controller-review.md",
    }
    require(required <= set(records), "warm terminal seal is incomplete")
    initial_rows = (
        warm_root.joinpath("source-initial.SHA256SUMS")
        .read_text(encoding="ascii")
        .splitlines()
    )
    initial = {}
    # replay the exact reviewed supervisor source closure
    for row in initial_rows:
        parts = row.split("  ", 1)
        require(
            len(parts) == 2
            and SHA256_PATTERN.fullmatch(parts[0]) is not None
            and parts[1] not in initial,
            "warm initial source seal differs",
        )
        initial[parts[1]] = parts[0]
    require(
        set(initial)
        == {
            "plan.json",
            "plan-metadata.json",
            "evaluator.mjs",
            "client.mjs",
            "client-observe.py",
            "observe.py",
            "supervise.py",
            "manifest.json",
            "controller-review.md",
        }
        and all(
            sha256((warm_root / name).read_bytes()) == digest
            for name, digest in initial.items()
        ),
        "warm initial reviewed source closure differs",
    )
    manifest, manifest_raw = read_json(
        warm_root / "manifest.json", MAX_JSON_BYTES, "warm manifest"
    )
    plan_raw = read_regular(warm_root / "plan.json", 64 * 1024 * 1024, "warm plan")
    require(
        sha256(plan_raw) == context.warm_plan_sha256
        and manifest.get("planSha256") == context.warm_plan_sha256,
        "warm plan identity differs",
    )
    plan = json.loads(plan_raw)
    metadata, _ = read_json(
        warm_root / "plan-metadata.json", MAX_JSON_BYTES, "warm plan metadata"
    )
    require(
        isinstance(plan, list)
        and len(plan) == WARM_ATTEMPTS
        and metadata.get("planSha256") == context.warm_plan_sha256
        and metadata.get("release") == RELEASE
        and metadata.get("sourceRevision") == SOURCE_REVISION
        and metadata.get("total") == WARM_ATTEMPTS
        and metadata.get("timeoutMs") == 60000
        and metadata.get("concurrency") == 1
        and metadata.get("interAttemptDelayMs") == 500,
        "warm plan metadata differs",
    )
    # bind every canonical run-slot row and exact source order
    for index, row in enumerate(plan):
        slot = (index // 1120) + 1
        ordinal = (index % 1120) + 1
        match = re.fullmatch(
            rf"planned-functional-v4-r2:run-slot-{slot:02d}:{ordinal:04d}:"
            r"([a-z0-9][a-z0-9.-]*):warm",
            row.get("attemptId", "") if isinstance(row, dict) else "",
        )
        require(
            isinstance(row, dict)
            and set(row) == WARM_PLAN_KEYS
            and match is not None
            and row["operationId"] == match.group(1)
            and row["runSlotId"] == f"run-slot-{slot:02d}"
            and row["stratum"] == "warm"
            and row["method"] == "GET"
            and row["body"] is None
            and row["headers"] == {}
            and row["expectedStatuses"] == [200]
            and row["timeoutMs"] == 60000
            and isinstance(row["path"], str)
            and row["path"].startswith("/"),
            "warm plan canonical order or row schema differs",
        )
    exact = {
        "clientHost": "master",
        "physicalHostname": "master",
        "machineIdSha256": MASTER_MACHINE_SHA256,
        "bootId": MASTER_BOOT_ID,
        "nodePath": MASTER_NODE,
        "nodeSha256": MASTER_NODE_SHA256,
        "nodeVersion": MASTER_NODE_VERSION,
        "affinity": MASTER_AFFINITY,
        "origin": "https://weather.ballydidean.farm",
        "concurrency": 1,
        "interAttemptDelayMs": 500,
        "deadlineMs": 60000,
        "startOffset": 0,
        "priorCompleted": 0,
        "priorHttpErrors": 0,
        "priorReceiptSha256": None,
    }
    # bind every original comparison limit
    for key, expected in exact.items():
        require(manifest.get(key) == expected, f"warm manifest {key} differs")
    require(
        manifest.get("evaluatorSha256") == initial["evaluator.mjs"]
        and manifest.get("clientRunnerSha256") == initial["client.mjs"]
        and manifest.get("clientObserverSha256") == initial["client-observe.py"],
        "warm manifest reviewed source digests differ",
    )
    require(
        manifest.get("sshRoute")
        == "x1carbon admin@master with verified existing 192.168.11.10 host-key pin; strict control only",
        "warm master route differs",
    )
    run_lines = (warm_root / "run.jsonl").read_text().splitlines()
    require(len(run_lines) == 2, "warm run journal format differs")
    started = json.loads(run_lines[0])
    terminal = json.loads(run_lines[-1])
    expected_started_keys = {
        "phase",
        "started",
        *metadata.keys(),
        "clientManifestSha256",
        "clientHost",
        "startOffset",
        "priorCompleted",
        "priorHttpErrors",
        "priorReceiptSha256",
    }
    require(
        set(started) == expected_started_keys
        and started.get("phase") == "started"
        and all(started.get(key) == value for key, value in metadata.items())
        and started.get("clientHost") == "master"
        and started.get("startOffset") == 0
        and started.get("priorCompleted") == 0
        and started.get("priorHttpErrors") == 0
        and started.get("priorReceiptSha256") is None
        and started.get("clientManifestSha256") == sha256(manifest_raw)
        and parse_utc(started.get("started"), "warm start")
        <= parse_utc(terminal.get("finished"), "warm finish"),
        "warm started source/release journal differs",
    )
    require(
        terminal
        == {
            "phase": "finished",
            "started": terminal.get("started"),
            "finished": terminal.get("finished"),
            "admitted": True,
            "attempted": WARM_ATTEMPTS,
            "completed": terminal.get("completed"),
            "httpErrors": terminal.get("httpErrors"),
            "entered": WARM_ATTEMPTS,
            "enteredIncomplete": 0,
            "terminalComplete": WARM_ATTEMPTS,
            "segmentAttempted": WARM_ATTEMPTS,
            "segmentCompleted": terminal.get("segmentCompleted"),
            "priorReceiptSha256": None,
            "stopReason": None,
        }
        and type(terminal.get("completed")) is int
        and type(terminal.get("httpErrors")) is int
        and terminal["completed"] + terminal["httpErrors"] == WARM_ATTEMPTS
        and terminal.get("segmentCompleted") == terminal["completed"],
        "warm terminal denominator is incomplete",
    )
    require(
        parse_utc(terminal.get("started"), "warm controller start")
        <= parse_utc(started.get("started"), "warm admission start")
        <= parse_utc(terminal.get("finished"), "warm controller finish"),
        "warm supervisor terminal chronology differs",
    )
    attempts = (warm_root / "attempts.jsonl").read_text().splitlines()
    combined = (warm_root / "combined-attempts.jsonl").read_text().splitlines()
    entered = (warm_root / "entered.jsonl").read_text().splitlines()
    require(
        len(attempts) == len(combined) == len(entered) == WARM_ATTEMPTS
        and attempts == combined,
        "warm terminal row custody differs",
    )
    completed_rows = 0
    http_error_rows = 0
    # bind every grant and terminal row to its exact plan ordinal
    for index, (attempt_line, entered_line, planned) in enumerate(
        zip(attempts, entered, plan, strict=True)
    ):
        attempt = json.loads(attempt_line)
        grant = json.loads(entered_line)
        complete, http_error = classify_warm_terminal(attempt)
        # count the exact closed terminal category represented by this row
        if complete:
            completed_rows += 1
        elif http_error:
            http_error_rows += 1
        require(
            set(grant) == {"ordinal", "attemptId", "grantedAt"}
            and grant["ordinal"] == index + 1
            and grant["attemptId"] == planned["attemptId"]
            and parse_utc(grant["grantedAt"], "warm grant") is not None
            and set(attempt) == WARM_ATTEMPT_KEYS
            and attempt["attemptId"] == planned["attemptId"]
            and attempt["operationId"] == planned["operationId"]
            and attempt["runSlotId"] == planned["runSlotId"]
            and attempt["stratum"] == "warm"
            and attempt["preparationClassification"] == "not-required"
            and (complete or http_error)
            and type(attempt["elapsedNanoseconds"]) is int
            and attempt["elapsedNanoseconds"] >= 0
            and type(attempt["requestBodyBytes"]) is int
            and attempt["requestBodyBytes"] == 0
            and type(attempt["responseBodyBytes"]) is int
            and attempt["responseBodyBytes"] > 0,
            "warm attempt or grant row differs from the canonical plan",
        )
    require(
        completed_rows == terminal["completed"]
        and http_error_rows == terminal["httpErrors"],
        "warm row counts differ from the supervisor terminal",
    )
    client_lines = (warm_root / "client.jsonl").read_text().splitlines()
    client_terminal = json.loads(client_lines[-1]) if client_lines else None
    client_identity = (
        client_terminal.get("client") if isinstance(client_terminal, dict) else None
    )
    # bind the exact supervisor terminal and every retained cgroup record
    require(
        isinstance(client_terminal, dict)
        and set(client_terminal)
        == {
            "admitted",
            "attempted",
            "client",
            "completed",
            "finished",
            "httpErrors",
            "kind",
            "started",
            "stopReason",
        }
        and client_terminal.get("kind") == "finished"
        and client_terminal.get("admitted") is True
        and client_terminal.get("attempted") == WARM_ATTEMPTS
        and client_terminal.get("completed") == terminal["completed"]
        and client_terminal.get("httpErrors") == terminal["httpErrors"]
        and client_terminal.get("completed") == completed_rows
        and client_terminal.get("httpErrors") == http_error_rows
        and client_terminal.get("stopReason") is None
        and parse_utc(client_terminal.get("started"), "warm client start")
        <= parse_utc(client_terminal.get("finished"), "warm client finish")
        <= parse_utc(terminal.get("finished"), "warm controller finish")
        and isinstance(client_identity, dict)
        and set(client_identity)
        == {
            "affinity",
            "architecture",
            "bootId",
            "cgroups",
            "clientCgroup",
            "clientPsi",
            "freeDiskBytes",
            "headroomBytes",
            "host",
            "hostMemoryAvailable",
            "intensive",
            "kernel",
            "machineIdSha256",
            "nodeSha256",
            "nodeVersion",
            "ownCgroup",
            "psi",
            "ready",
            "scratchFilesystem",
            "time",
        }
        and client_identity.get("host") == "master"
        and client_identity.get("machineIdSha256") == MASTER_MACHINE_SHA256
        and client_identity.get("bootId") == MASTER_BOOT_ID
        and client_identity.get("kernel") == manifest.get("kernel")
        and client_identity.get("architecture") == "x86_64"
        and client_identity.get("affinity") == MASTER_AFFINITY
        and client_identity.get("nodeSha256") == MASTER_NODE_SHA256
        and client_identity.get("nodeVersion") == MASTER_NODE_VERSION
        and client_identity.get("scratchFilesystem") == "tmpfs"
        and client_identity.get("clientCgroup") == client_identity.get("ownCgroup")
        and isinstance(client_identity.get("cgroups"), list)
        and all(
            isinstance(row, dict)
            and set(row) == {"current", "max", "path"}
            and type(row.get("current")) is int
            and isinstance(row.get("max"), str)
            and isinstance(row.get("path"), str)
            for row in client_identity["cgroups"]
        )
        and isinstance(client_identity.get("psi"), dict)
        and set(client_identity["psi"]) == {"cpu", "io", "memory"}
        and isinstance(client_identity.get("clientPsi"), dict)
        and set(client_identity["clientPsi"]) == {"cpu", "io", "memory"}
        and isinstance(client_identity.get("intensive"), list)
        and type(client_identity.get("ready")) is bool
        and type(client_identity.get("hostMemoryAvailable")) is int
        and type(client_identity.get("headroomBytes")) is int
        and type(client_identity.get("freeDiskBytes")) is int
        and parse_utc(client_identity.get("time"), "warm client observation")
        <= parse_utc(terminal.get("finished"), "warm controller finish"),
        "warm client terminal artifact differs",
    )
    cleanup_lines = (warm_root / "cleanup.jsonl").read_text().splitlines()
    cleanup = json.loads(cleanup_lines[0]) if len(cleanup_lines) == 1 else None
    # require one acknowledged exact supervisor cleanup record
    require(
        isinstance(cleanup, dict)
        and set(cleanup) == {"time", "temporaryDirectory", "removed"}
        and cleanup.get("removed") is True
        and re.fullmatch(
            r"/dev/shm/weather-benchmark\.[A-Za-z0-9]{8}",
            cleanup.get("temporaryDirectory", ""),
        )
        is not None,
        "warm master cleanup was not acknowledged",
    )
    require(
        (warm_root / "client-stderr.txt").stat().st_size == 0,
        "warm client stderr is not empty",
    )
    return manifest, terminal


# close the exact helper-stage archive against its independently retained manifest
def validate_stage_bundle(bundle, manifest_raw, sources):
    expected_names = {"stage-manifest.json", *STAGE_SOURCE_FILES}
    try:
        with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:") as archive:
            members = archive.getmembers()
            require(
                len(members) == len(expected_names)
                and {member.name for member in members} == expected_names,
                "helper stage archive membership differs",
            )
            retained = {}
            # bind every regular deterministic archive member to its declared bytes
            for member in members:
                require(
                    member.isfile()
                    and member.mode == 0o600
                    and member.uid == 0
                    and member.gid == 0
                    and member.mtime == 0
                    and not member.pax_headers,
                    "helper stage archive metadata differs",
                )
                stream = archive.extractfile(member)
                require(stream is not None, "helper stage archive member is unreadable")
                raw = stream.read(member.size + 1)
                require(
                    len(raw) == member.size, "helper stage archive member size differs"
                )
                retained[member.name] = raw
    except (tarfile.TarError, EOFError, OSError) as error:
        raise ControllerError("helper stage archive is invalid") from error
    require(
        retained["stage-manifest.json"] == manifest_raw,
        "helper stage archived manifest differs",
    )
    # bind all sixteen reviewed helper sources to their manifest identities
    for name in STAGE_SOURCE_FILES:
        record = sources[name]
        require(
            record == {"sha256": sha256(retained[name]), "size": len(retained[name])},
            f"helper stage archived source {name} differs",
        )


# validate exact staged helper source material and receipt
def validate_stage(config, context):
    manifest, manifest_raw = read_json(
        config.stage_manifest, 64 * 1024, "helper stage manifest"
    )
    bundle = read_regular(config.stage_bundle, MAX_BUNDLE_BYTES, "helper stage bundle")
    receipt, receipt_raw = read_json(
        config.stage_receipt, 64 * 1024, "helper stage receipt"
    )
    require(
        sha256(manifest_raw) == context.stage_manifest_sha256
        and sha256(bundle) == context.stage_bundle_sha256
        and SHA256_PATTERN.fullmatch(config.stage_receipt_sha256) is not None
        and sha256(receipt_raw) == config.stage_receipt_sha256,
        "helper stage material identity differs",
    )
    sources = manifest.get("sources")
    # require every declared helper source record to be closed and bounded
    require(
        manifest.get("contractVersion")
        == "weather-native-benchmark-helper-stage-bundle/v1"
        and manifest.get("fixtureId") == FIXTURE_ID
        and manifest.get("fixtureRoot") == str(FIXTURE_ROOT)
        and manifest.get("nativePromotionAuthorized") is False
        and isinstance(sources, dict)
        and set(sources) == set(STAGE_SOURCE_FILES)
        and all(
            isinstance(record, dict)
            and set(record) == {"sha256", "size"}
            and SHA256_PATTERN.fullmatch(record.get("sha256", "")) is not None
            and type(record.get("size")) is int
            and 0 < record["size"] <= 2 * 1024 * 1024
            for record in sources.values()
        ),
        "helper stage manifest authority differs",
    )
    validate_stage_bundle(bundle, manifest_raw, sources)
    expected_receipt = {
        "contractVersion": "weather-native-benchmark-helper-stage-result/v1",
        "fixtureId": FIXTURE_ID,
        "fixtureRoot": str(FIXTURE_ROOT),
        "bundleManifestSha256": context.stage_manifest_sha256,
        "fixtureMarkerSha256": manifest.get("fixtureMarkerSha256"),
        "approvedCapSha256": manifest.get("approvedCapSha256"),
        "retentionExtensionSha256": manifest.get("retentionExtensionSha256"),
        "predecessorNodeApiSha256": manifest.get("predecessorNodeApiSha256"),
        "postStageSourceSha256": {
            name: record["sha256"] for name, record in sources.items()
        },
        "nativePromotionAuthorized": False,
        "status": "staged-no-native-promotion",
    }
    require(receipt == expected_receipt, "actual helper stage receipt differs")
    return manifest, receipt


# derive exact current ordinary source binding from the prior actual handoff
def validate_prior_start(config, context, stage_manifest):
    prior, raw = read_json(config.prior_start, MAX_JSON_BYTES, "prior node start")
    require(
        sha256(raw) == context.prior_start_sha256, "prior node start digest differs"
    )
    require(
        prior.get("contractVersion") == "weather-native-node-api/v1"
        and prior.get("fixtureId") == FIXTURE_ID
        and prior.get("fixtureRoot") == str(FIXTURE_ROOT)
        and prior.get("volumeName") == TARGET_VOLUME
        and prior.get("profile") == "api-web"
        and prior.get("apiInternalPort") == 3001
        and prior.get("webInternalPort") == 3000
        and prior.get("migrationExecuted") is False
        and prior.get("workerExecuted") is False,
        "prior actual api-web source handoff differs",
    )
    sources = stage_manifest["sources"]
    binding = {
        "markerSha256": stage_manifest["fixtureMarkerSha256"],
        **{field: prior[field] for field in SOURCE_BINDING_OUTER_FIELDS},
        "producerSourceSha256s": {
            name: sources[name]["sha256"] for name in EXCLUSIVE_SOURCE_FILES
        },
    }
    return prior, binding


# validate one fresh read-only live source receipt
def validate_live_receipt(config, context, binding, now):
    receipt, raw = read_json(config.live_receipt, MAX_JSON_BYTES, "direct live receipt")
    collector_raw = read_regular(
        config.live_collector, 1024 * 1024, "direct live collector"
    )
    require(
        SHA256_PATTERN.fullmatch(config.live_receipt_sha256) is not None
        and sha256(raw) == config.live_receipt_sha256,
        "direct live receipt digest differs",
    )
    require(
        sha256(collector_raw) == context.live_collector_sha256,
        "direct live collector identity differs",
    )
    completed = parse_utc(receipt.get("capturedCompletedAt"), "live completion")
    started = parse_utc(receipt.get("capturedStartedAt"), "live start")
    require(
        started <= completed <= now
        and (now - completed).total_seconds() <= LIVE_MAX_AGE_SECONDS,
        "direct live receipt is stale or future-dated",
    )
    require(
        receipt.get("contractVersion") == "weather-backend-direct-live-observation/v1"
        and receipt.get("evidenceClass") == "actual-read-only-ssh-observation"
        and receipt.get("collectorSha256") == sha256(collector_raw)
        and receipt.get("sshHostAlias") == "blueberry"
        and receipt.get("readOnly") is True
        and receipt.get("allIdentitiesStable") is True
        and receipt.get("release") == binding["release"]
        and receipt.get("observedReleaseEnvironmentSha256")
        == binding["deploymentEnvironmentSha256"],
        "direct live receipt source authority differs",
    )
    require(
        sha256(collector_raw)
        == binding.get("producerSourceSha256s", {}).get(
            "native-benchmark-live-observation.py"
        )
        or sha256(collector_raw) == context.live_collector_sha256,
        "direct live collector is not independently retained",
    )
    require(
        receipt.get("release") == RELEASE
        and receipt.get("schemaRelease") == SCHEMA_RELEASE
        and receipt.get("sourceReleaseCommit") == SOURCE_REVISION
        and receipt.get("schemaReleaseCommit") == SCHEMA_REVISION
        and receipt.get("migrationLedgerSha256") == MIGRATION_LEDGER_SHA256
        and receipt.get("migrationCount") == MIGRATION_COUNT,
        "direct live release, schema, or migration ledger differs",
    )
    host = receipt.get("host")
    require(
        isinstance(host, dict)
        and host.get("hostname") == "blueberry"
        and host.get("architecture") == "aarch64",
        "direct live receipt host differs",
    )
    images = receipt.get("releaseImages")
    expected_images = {
        "POSTGRES_IMAGE": binding["postgresImage"],
        "WEATHER_SERVER_IMAGE": binding["serverImage"],
        "WEATHER_WEB_IMAGE": binding["webImage"],
    }
    require(
        isinstance(images, dict)
        and all(images.get(key) == value for key, value in expected_images.items()),
        "direct live receipt installed images differ",
    )
    containers = receipt.get("containers")
    expected_containers = {
        "postgres": (binding["postgresImage"], binding["postgresImageId"]),
        "api": (binding["serverImage"], binding["serverImageId"]),
        "worker": (binding["serverImage"], binding["serverImageId"]),
        "web": (binding["webImage"], binding["webImageId"]),
    }
    require(isinstance(containers, dict), "direct live receipt containers are missing")
    # bind each ordinary source service
    for role, expected in expected_containers.items():
        row = containers.get(role)
        require(
            isinstance(row, dict)
            and row.get("repoDigest") == expected[0]
            and row.get("imageConfigId") == expected[1]
            and row.get("running") is True
            and row.get("health") == "healthy",
            f"direct live receipt {role} identity differs",
        )
    require(
        containers["web"].get("revisionLabel") == SOURCE_REVISION,
        "direct live receipt source revision differs",
    )
    return receipt, raw


# build one deterministic tar source bundle
def tar_bundle(members):
    output = io.BytesIO()
    # write fixed metadata for every member
    with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name in sorted(members):
            raw = members[name]
            item = tarfile.TarInfo(name)
            item.size = len(raw)
            item.mode = 0o600
            item.uid = 0
            item.gid = 0
            item.mtime = 0
            archive.addfile(item, io.BytesIO(raw))
    return output.getvalue()


# read and close the exact master source dependency set
def prepare_master_sources(context):
    members = {}
    sources = {}
    # retain every fixed ordinary source
    for name in MASTER_SOURCE_FILES:
        path = context.repository / "scripts" / name
        raw = read_regular(path, 2 * 1024 * 1024, f"master source {name}")
        member = f"scripts/{name}"
        members[member] = raw
        sources[member] = {"sha256": sha256(raw), "size": len(raw)}
    # retain every import-time checked schedule definition
    for name in MASTER_CONFIG_FILES:
        path = context.repository / "config" / name
        raw = read_regular(path, 2 * 1024 * 1024, f"master config {name}")
        member = f"config/{name}"
        members[member] = raw
        sources[member] = {"sha256": sha256(raw), "size": len(raw)}
    sums = "".join(
        f"{record['sha256']}  {name}\n" for name, record in sorted(sources.items())
    ).encode()
    members["SHA256SUMS"] = sums
    bundle = tar_bundle(members)
    require(len(bundle) <= MAX_BUNDLE_BYTES, "master source bundle exceeds its bound")
    receipt = {
        "contractVersion": "weather-native-fresh-cold-master-source/v1",
        "nativeEligible": False,
        "officialTarget": None,
        "runtime": {
            "affinity": MASTER_AFFINITY,
            "bootId": MASTER_BOOT_ID,
            "machineIdSha256": MASTER_MACHINE_SHA256,
            "nodePath": MASTER_NODE,
            "nodeSha256": MASTER_NODE_SHA256,
            "nodeVersion": MASTER_NODE_VERSION,
            "physicalHostname": "master",
            "route": f"direct -> {MASTER_SSH_HOST} (existing host-key pin)",
        },
        "sources": sources,
        "sourceBundleSha256": sha256(bundle),
    }
    return sources, bundle, receipt


# prove the retained source/config closure imports from its staged layout
def smoke_master_source_layout(bundle, node="node"):
    with tempfile.TemporaryDirectory(prefix="weather-cold-source-") as temporary:
        root = Path(temporary)
        # extract only the already closed deterministic source bundle
        with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:") as archive:
            members = archive.getmembers()
            require(
                all(
                    member.isfile()
                    and not member.name.startswith("/")
                    and ".." not in Path(member.name).parts
                    for member in members
                ),
                "master source bundle has an unsafe staged member",
            )
            archive.extractall(root, filter="data")
        result = subprocess.run(
            [
                node,
                "--input-type=module",
                "--eval",
                "await import('./scripts/backend-performance-direct-native-cold-client.mjs')",
            ],
            cwd=root,
            capture_output=True,
            timeout=30,
            check=False,
        )
        require(
            result.returncode == 0 and result.stdout == b"" and result.stderr == b"",
            "master staged source/config closure does not import cleanly",
        )


# derive one canonical selected source-schedule row from the closed staged bundle
def canonical_attempt_from_bundle(bundle, attempt_spec, node="node"):
    attempt_id = attempt_spec.attempt_id
    with tempfile.TemporaryDirectory(prefix="weather-cold-attempt-") as temporary:
        root = Path(temporary)
        # extract only the already validated deterministic master source members
        with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:") as archive:
            archive.extractall(root, filter="data")
        script = f"""
import {{bindBackendPerformanceDirectSchedule}} from './scripts/backend-performance-direct-binding.mjs';
const binding=bindBackendPerformanceDirectSchedule({{
  attemptIds:[{json.dumps(attempt_id)}],
  baseUrl:'http://127.0.0.1:13001/',generation:'node-v1',
  maximumResponseBytes:16777216,resourceInterval:null,role:'baseline',runId:'admission'
}});
const row=Object.fromEntries(Object.entries(binding.directConfiguration.attempts[0]).sort(([a],[b])=>a.localeCompare(b)));
process.stdout.write(JSON.stringify(row)+'\\n');
"""
        result = subprocess.run(
            [node, "--input-type=module", "--eval", script],
            cwd=root,
            capture_output=True,
            timeout=30,
            check=False,
        )
    require(
        result.returncode == 0
        and result.stderr == b""
        and 0 < len(result.stdout) <= 64 * 1024,
        "canonical master source attempt projection failed",
    )
    # accept only one canonical closed source row
    try:
        attempt = json.loads(result.stdout)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ControllerError("canonical master source attempt is invalid") from error
    require(
        isinstance(attempt, dict)
        and canonical_bytes(attempt) == result.stdout
        and set(attempt) == WARM_PLAN_KEYS
        and attempt.get("attemptId") == attempt_id
        and attempt.get("runSlotId") == "run-slot-01"
        and attempt.get("operationId") == attempt_spec.operation_id
        and attempt.get("stratum") == attempt_spec.stratum
        and attempt.get("timeoutMs") == 30000,
        "canonical master source attempt row differs",
    )
    return attempt, sha256(result.stdout)


# validate one independent exact phase plan and its already-complete prefix
def validate_phase_prefix(config, context, source_binding_sha256, now):
    require(
        config.phase_plan is not None
        and config.phase_prefix_receipt is not None
        and isinstance(context.phase_plan_sha256, str)
        and SHA256_PATTERN.fullmatch(context.phase_plan_sha256) is not None
        and isinstance(context.phase_prefix_sha256, str)
        and SHA256_PATTERN.fullmatch(context.phase_prefix_sha256) is not None,
        "non-database phase gate is incomplete",
    )
    plan, plan_raw = read_json(config.phase_plan, MAX_JSON_BYTES, "cold phase plan")
    prefix, prefix_raw = read_json(
        config.phase_prefix_receipt, MAX_JSON_BYTES, "cold phase prefix"
    )
    require(
        sha256(plan_raw) == context.phase_plan_sha256
        and sha256(prefix_raw) == context.phase_prefix_sha256
        and canonical_bytes(plan) == plan_raw
        and canonical_bytes(prefix) == prefix_raw,
        "cold phase plan or prefix identity differs",
    )
    require(
        plan
        == {
            "attemptIds": list(ALL_COLD_ATTEMPTS),
            "concurrency": 1,
            "contractVersion": PHASE_PLAN_VERSION,
            "fixtureId": FIXTURE_ID,
            "interAttemptDelayMs": 500,
            "liveReceiptSha256": config.live_receipt_sha256,
            "masterSourceBundleSha256": context.master_source_bundle_sha256,
            "masterSourceReceiptSha256": context.master_source_receipt_sha256,
            "nativeEligible": False,
            "noRetries": True,
            "officialTarget": None,
            "sourceBindingSha256": source_binding_sha256,
            "stageManifestSha256": context.stage_manifest_sha256,
        },
        "cold phase plan differs from the exact reviewed order",
    )
    completed = prefix.get("completedAttemptIds")
    expected_common = {
        "completedAttemptIds": completed,
        "nativeEligible": False,
        "officialTarget": None,
        "phasePlanSha256": context.phase_plan_sha256,
        "sourceBindingSha256": source_binding_sha256,
        "status": "complete-prefix",
    }
    genesis = {
        **expected_common,
        "contractVersion": PHASE_PREFIX_VERSION,
        "priorReceiptSha256": None,
    }
    chained = {
        **expected_common,
        "contractVersion": PHASE_RECEIPT_VERSION,
        "lastAttemptEvidenceSha256": prefix.get("lastAttemptEvidenceSha256"),
        "lastAttemptFinishedAt": prefix.get("lastAttemptFinishedAt"),
        "priorReceiptSha256": prefix.get("priorReceiptSha256"),
    }
    require(
        isinstance(completed, list)
        and completed == list(ALL_COLD_ATTEMPTS[: len(completed)])
        and len(completed) < len(ALL_COLD_ATTEMPTS)
        and (prefix == genesis if not completed else prefix == chained)
        and (
            not completed
            or (
                SHA256_PATTERN.fullmatch(prefix["priorReceiptSha256"] or "") is not None
                and SHA256_PATTERN.fullmatch(prefix["lastAttemptEvidenceSha256"] or "")
                is not None
                and javascript_milliseconds(
                    prefix["lastAttemptFinishedAt"], "prior cold attempt finish"
                )
                + datetime.timedelta(milliseconds=500)
                <= now
            )
        )
        and ALL_COLD_ATTEMPTS[len(completed)] == config.attempt_id,
        "cold phase prefix is not the exact next nonretry attempt",
    )
    return plan, prefix, sha256(prefix_raw)


# advance one admitted nonretry prefix only after a complete terminal packet
def build_phase_receipt(preflight_result, terminal, finished_at=None):
    require(
        preflight_result.phase_prefix is not None
        and preflight_result.phase_prefix_sha256 is not None,
        "cold phase prefix authority is unavailable",
    )
    selected_finished_at = finished_at or utc_now()
    javascript_milliseconds(selected_finished_at, "cold phase attempt finish")
    return {
        "completedAttemptIds": [
            *preflight_result.phase_prefix["completedAttemptIds"],
            preflight_result.config.attempt_id,
        ],
        "contractVersion": PHASE_RECEIPT_VERSION,
        "lastAttemptEvidenceSha256": sha256(canonical_bytes(terminal)),
        "lastAttemptFinishedAt": selected_finished_at,
        "nativeEligible": False,
        "officialTarget": None,
        "phasePlanSha256": preflight_result.context.phase_plan_sha256,
        "priorReceiptSha256": preflight_result.phase_prefix_sha256,
        "sourceBindingSha256": preflight_result.source_binding_sha256,
        "status": "complete-prefix",
    }


# validate every local prerequisite without remote construction
def preflight(config, context, now=None, *, phase_owned=False):
    selected_now = now or datetime.datetime.now(datetime.timezone.utc)
    require(selected_now.tzinfo is not None, "preflight clock lacks timezone")
    attempt_spec = cold_attempt_spec(config.attempt_id)
    require(
        SHA256_PATTERN.fullmatch(context.stage_manifest_sha256) is not None
        and SHA256_PATTERN.fullmatch(context.stage_bundle_sha256) is not None,
        "independent helper stage admission digests differ",
    )
    require(
        all(
            SHA256_PATTERN.fullmatch(value) is not None
            for value in (
                context.warm_plan_sha256,
                context.live_collector_sha256,
                context.transport_sha256,
                context.raw_custody_sha256,
                context.master_source_bundle_sha256,
                context.master_source_receipt_sha256,
                context.attempt_row_sha256,
            )
        ),
        "independent plan, collector, or controller support digest differs",
    )
    require(
        CAPTURE_ID_PATTERN.fullmatch(config.capture_id) is not None,
        "capture id differs",
    )
    evidence_parent = context.repository / ".omx" / "evidence"
    evidence_name = EVIDENCE_NAME_PATTERN.fullmatch(config.evidence_root.name)
    # admit either the standalone top-level name or the exact outer-owned attempt root
    if phase_owned:
        ordinal = ALL_COLD_ATTEMPTS.index(config.attempt_id) + 1
        phase_metadata = config.phase_root.lstat() if config.phase_root else None
        require(
            config.phase_root is not None
            and config.phase_root.is_absolute()
            and config.phase_root.resolve(strict=True) == config.phase_root
            and phase_metadata is not None
            and stat.S_ISDIR(phase_metadata.st_mode)
            and stat.S_IMODE(phase_metadata.st_mode) == 0o700
            and phase_metadata.st_uid == os.geteuid()
            and phase_metadata.st_gid == os.getegid()
            and config.phase_root.parent.resolve(strict=True)
            == evidence_parent.resolve(strict=True)
            and config.evidence_root.parent.resolve(strict=True)
            == (config.phase_root / "attempts").resolve(strict=True)
            and config.evidence_root.name
            == f"attempt-{ordinal:04d}-{attempt_spec.stratum}"
            and not os.path.lexists(config.evidence_root),
            "phase-owned evidence root differs",
        )
    else:
        require(
            config.phase_root is None
            and config.evidence_root.is_absolute()
            and config.evidence_root.parent.resolve(strict=True)
            == evidence_parent.resolve(strict=True)
            and evidence_name is not None
            and evidence_name.group(1) == attempt_spec.stratum
            and not os.path.lexists(config.evidence_root),
            "evidence root must be one new stratum-bound canonical fresh-cold directory",
        )
    warm_manifest, warm_terminal = validate_warm_root(config, context)
    stage_manifest, stage_receipt = validate_stage(config, context)
    prior_start, binding = validate_prior_start(config, context, stage_manifest)
    live_receipt, live_raw = validate_live_receipt(
        config, context, binding, selected_now
    )
    source_binding_sha256 = sha256(canonical_bytes(binding))
    phase_plan = None
    phase_prefix = None
    phase_prefix_sha256 = None
    # require ordered phase authority only for the new non-database strategy
    if attempt_spec.proof_kind == "exclusive-prestart" and not phase_owned:
        phase_plan, phase_prefix, phase_prefix_sha256 = validate_phase_prefix(
            config, context, source_binding_sha256, selected_now
        )
    # outer phase ownership must not inherit or fabricate standalone prefix authority
    if phase_owned:
        require(
            config.phase_plan is None
            and config.phase_prefix_receipt is None
            and isinstance(context.phase_plan_sha256, str)
            and SHA256_PATTERN.fullmatch(context.phase_plan_sha256) is not None
            and context.phase_prefix_sha256 is None,
            "phase-owned admission conflicts with standalone prefix authority",
        )
    sources, bundle, source_receipt = prepare_master_sources(context)
    source_receipt_raw = canonical_bytes(source_receipt)
    require(
        sha256(bundle) == context.master_source_bundle_sha256
        and sha256(source_receipt_raw) == context.master_source_receipt_sha256,
        "independent master source bundle or receipt identity differs",
    )
    smoke_master_source_layout(bundle)
    canonical_attempt, canonical_attempt_sha256 = canonical_attempt_from_bundle(
        bundle, attempt_spec
    )
    require(
        canonical_attempt_sha256 == context.attempt_row_sha256,
        "independent canonical source attempt identity differs",
    )
    transport_raw = read_regular(
        context.repository / "scripts/native-benchmark-cold-controller-transport.py",
        2 * 1024 * 1024,
        "controller transport source",
    )
    custody_raw = read_regular(
        context.repository / "scripts/native-benchmark-client-raw-custody.py",
        2 * 1024 * 1024,
        "raw custody source",
    )
    require(
        sha256(transport_raw) == context.transport_sha256
        and sha256(custody_raw) == context.raw_custody_sha256,
        "reviewed transport or raw custody source differs",
    )
    controller_raw = read_regular(
        Path(__file__).resolve(), 2 * 1024 * 1024, "controller source"
    )
    return Preflight(
        config=config,
        context=context,
        warm_manifest=warm_manifest,
        warm_terminal=warm_terminal,
        stage_manifest=stage_manifest,
        stage_receipt=stage_receipt,
        live_receipt=live_receipt,
        prior_start=prior_start,
        source_binding=binding,
        source_binding_sha256=source_binding_sha256,
        live_receipt_raw=live_raw,
        master_sources=sources,
        master_source_bundle=bundle,
        master_source_bundle_sha256=sha256(bundle),
        master_source_receipt=source_receipt,
        master_source_receipt_sha256=sha256(source_receipt_raw),
        canonical_attempt=canonical_attempt,
        canonical_attempt_sha256=canonical_attempt_sha256,
        attempt_spec=attempt_spec,
        phase_owned=phase_owned,
        phase_plan=phase_plan,
        phase_prefix=phase_prefix,
        phase_prefix_sha256=phase_prefix_sha256,
        controller_sha256=sha256(controller_raw),
        transport_sha256=context.transport_sha256,
        raw_custody_sha256=context.raw_custody_sha256,
        expected_remote_port=attempt_spec.expected_remote_port,
    )


# load one independently reviewed python implementation from exact bytes
def load_module(path, name, expected_sha256):
    raw = read_regular(path, 2 * 1024 * 1024, f"{name} source")
    require(sha256(raw) == expected_sha256, f"{name} source changed before load")
    module = importlib.util.module_from_spec(
        importlib.util.spec_from_loader(name, loader=None, origin=str(path))
    )
    module.__file__ = str(path)
    exec(compile(raw, str(path), "exec"), module.__dict__)  # noqa: S102 - reviewed digest-bound source
    return module


# locate only one canonical standalone or phase-owned attempt root
def controller_evidence_root(path):
    path = Path(path)
    # stop at the first exact attempt root and never infer a broader phase root
    for candidate in (path.parent, *path.parents):
        # accept only one fixed standalone or outer phase attempt basename
        if (
            EVIDENCE_NAME_PATTERN.fullmatch(candidate.name) is not None
            or PHASE_ATTEMPT_EVIDENCE_NAME_PATTERN.fullmatch(candidate.name) is not None
        ):
            return candidate
    return None


# classify one retained leaf into its independently reserved evidence budget
def controller_evidence_category(relative):
    # reserve the reviewed transport module's bounded namespace
    if relative.parts and relative.parts[0] == "transport":
        return "transport"
    # reserve the reviewed raw recorder's bounded namespace
    if relative.parts and relative.parts[0] == "raw-controller":
        return "raw-recorder"
    # isolate the only regular file written by the client child
    if relative == Path("master-client.stderr"):
        return "master-stderr"
    # preserve room for one final failure or success terminal
    if relative == Path("terminal.json"):
        return "terminal"
    # preserve room for one final digest closure
    if relative == Path("SHA256SUMS"):
        return "seal"
    return "direct"


# snapshot one attempt tree and enforce every reserved aggregate bound
def controller_evidence_snapshot(root):
    root = Path(root)
    metadata = root.lstat()
    require(
        root.is_absolute()
        and root.resolve(strict=True) == root
        and stat.S_ISDIR(metadata.st_mode)
        and stat.S_IMODE(metadata.st_mode) == 0o700
        and metadata.st_uid == os.geteuid(),
        "controller evidence root identity differs",
    )
    limits = {
        "direct": MAX_DIRECT_CONTROLLER_EVIDENCE_BYTES,
        "master-stderr": MAX_MASTER_CLIENT_STDERR_BYTES,
        "raw-recorder": MAX_RAW_RECORDER_EVIDENCE_BYTES,
        "seal": MAX_SEAL_EVIDENCE_BYTES,
        "terminal": MAX_TERMINAL_EVIDENCE_BYTES,
        "transport": MAX_TRANSPORT_EVIDENCE_BYTES,
    }
    totals = {name: 0 for name in limits}
    records = []
    stack = [(root, Path("."), 0)]
    # inspect the private tree without following directory or leaf aliases
    while stack:
        directory, relative_directory, depth = stack.pop()
        require(depth <= 16, "controller evidence tree depth exceeds its bound")
        # stream each directory so the member bound applies before retention
        with os.scandir(directory) as iterator:
            # classify every regular leaf before retaining the next member
            for entry in iterator:
                require(
                    len(records) < MAX_CONTROLLER_EVIDENCE_MEMBERS,
                    "controller evidence member count exceeds its bound",
                )
                member = entry.stat(follow_symlinks=False)
                relative = relative_directory / entry.name
                identity = (
                    relative.as_posix(),
                    member.st_dev,
                    member.st_ino,
                    member.st_mode,
                    member.st_nlink,
                    member.st_size,
                    member.st_mtime_ns,
                    member.st_ctime_ns,
                )
                # recurse only through a real directory observed without alias following
                if stat.S_ISDIR(member.st_mode):
                    records.append(("directory", *identity))
                    stack.append((Path(entry.path), relative, depth + 1))
                else:
                    require(
                        stat.S_ISREG(member.st_mode) and member.st_nlink == 1,
                        "controller evidence member identity differs",
                    )
                    category = controller_evidence_category(relative)
                    totals[category] += member.st_size
                    require(
                        totals[category] <= limits[category],
                        f"controller {category} evidence exceeds its bound",
                    )
                    records.append(("file", *identity))
    require(
        sum(totals.values()) <= MAX_ATTEMPT_EVIDENCE_BYTES,
        "controller attempt evidence exceeds its bound",
    )
    return tuple(sorted(records)), totals


# prove one complete attempt evidence tree is stable and within every reservation
def validate_controller_evidence_budget(root):
    first = controller_evidence_snapshot(root)
    second = controller_evidence_snapshot(root)
    require(first == second, "controller evidence changed while measured")
    member_records = []
    # retain only the exact stable regular-file identities for sealing
    for record in first[0]:
        # omit directories while preserving canonical relative file order
        if record[0] == "file":
            member_records.append(record)
    return {
        "memberRecords": tuple(member_records),
        "totals": dict(first[1]),
    }


# reject one controller create-once write before it can cross its reserved aggregate
def admit_controller_evidence_write(path, raw):
    require(type(raw) is bytes, "controller evidence value must be bytes")
    root = controller_evidence_root(path)
    # leave non-attempt utility writes under their existing fixed caller bounds
    if root is None:
        return
    relative = Path(path).relative_to(root)
    category = controller_evidence_category(relative)
    limits = {
        "direct": MAX_DIRECT_CONTROLLER_EVIDENCE_BYTES,
        "master-stderr": MAX_MASTER_CLIENT_STDERR_BYTES,
        "raw-recorder": MAX_RAW_RECORDER_EVIDENCE_BYTES,
        "seal": MAX_SEAL_EVIDENCE_BYTES,
        "terminal": MAX_TERMINAL_EVIDENCE_BYTES,
        "transport": MAX_TRANSPORT_EVIDENCE_BYTES,
    }
    _records, totals = controller_evidence_snapshot(root)
    require(
        totals[category] + len(raw) <= limits[category]
        and sum(totals.values()) + len(raw) <= MAX_ATTEMPT_EVIDENCE_BYTES,
        f"controller {category} evidence write exceeds its bound",
    )


# publish one private create-once file
def create_once(path, raw):
    admit_controller_evidence_write(path, raw)
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
    )
    # write and synchronize every byte
    try:
        offset = 0
        # finish the bounded write
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            require(written > 0, "evidence write made no progress")
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


# publish one canonical json file
def write_json(path, value):
    create_once(path, canonical_bytes(value))


# recheck both reviewed support sources after their final use
def recheck_support_sources(preflight_result):
    pairs = (
        (
            "native-benchmark-cold-controller-transport.py",
            preflight_result.transport_sha256,
        ),
        (
            "native-benchmark-client-raw-custody.py",
            preflight_result.raw_custody_sha256,
        ),
    )
    # reject source drift across the measured lifecycle
    for name, expected in pairs:
        raw = read_regular(
            preflight_result.context.repository / "scripts" / name,
            2 * 1024 * 1024,
            f"reviewed support {name}",
        )
        require(sha256(raw) == expected, f"reviewed support {name} changed")


# rederive the complete master source bundle and receipt around remote execution
def recheck_master_sources(preflight_result):
    sources, bundle, receipt = prepare_master_sources(preflight_result.context)
    require(
        sources == preflight_result.master_sources
        and bundle == preflight_result.master_source_bundle
        and sha256(bundle) == preflight_result.context.master_source_bundle_sha256
        and receipt == preflight_result.master_source_receipt
        and sha256(canonical_bytes(receipt))
        == preflight_result.context.master_source_receipt_sha256,
        "master execution source bytes changed after admission",
    )


# parse one protected password assignment only after preflight
def read_sudo_password(path):
    raw = read_regular(path, 16 * 1024, "sudo password file")
    mode = stat.S_IMODE(os.stat(path, follow_symlinks=False).st_mode)
    require(mode == 0o600, "sudo password file must be mode 0600")
    selected = None
    # find the one fixed assignment without logging its value
    for line in raw.decode("utf-8", errors="strict").splitlines():
        # ignore unrelated private settings
        if line.startswith("ANSEL_HOST_PASSWORD="):
            values = shlex.split(line.partition("=")[2])
            require(
                len(values) == 1 and selected is None,
                "sudo password assignment differs",
            )
            selected = values[0]
    require(isinstance(selected, str) and selected, "sudo password is unavailable")
    return selected


class RemoteActions:
    """Execute only the fixed Blueberry and master command surfaces."""

    # retain the post-preflight secret in memory only
    def __init__(self, preflight_result, evidence_root):
        self.preflight = preflight_result
        self.evidence_root = evidence_root
        self.password = read_sudo_password(preflight_result.config.sudo_password_file)
        self.remote_dir = (
            f"/dev/shm/weather-native-cold.{preflight_result.config.capture_id}"
        )
        self.master_owner_path = f"/dev/shm/weather-native-cold-owner.{preflight_result.config.capture_id}.json"
        self.proof_path = (
            RUNTIME_ROOT / f"cold-proof-{preflight_result.config.capture_id}.json"
        )
        self.master_owner_raw = canonical_bytes(
            {
                "captureId": preflight_result.config.capture_id,
                "controllerSha256": preflight_result.controller_sha256,
                "externalOwnerPath": self.master_owner_path,
                "remoteDirectory": self.remote_dir,
                "sourceBundleSha256": preflight_result.master_source_bundle_sha256,
            }
        )
        self.proof_owner_path = RUNTIME_ROOT / (
            f"cold-proof-owner-{preflight_result.config.capture_id}.json"
        )
        self.proof_owner_raw = canonical_bytes(
            {
                "captureId": preflight_result.config.capture_id,
                "controllerSha256": preflight_result.controller_sha256,
                "fixtureId": FIXTURE_ID,
                "proofPath": str(self.proof_path),
            }
        )
        self.fixture_owner_path = RUNTIME_ROOT / (
            f"node-api-owner-{preflight_result.config.capture_id}.json"
        )
        self.fixture_owner_raw = canonical_bytes(
            {
                "attemptId": preflight_result.config.attempt_id,
                "captureId": preflight_result.config.capture_id,
                "controllerSha256": preflight_result.controller_sha256,
                "fixtureId": FIXTURE_ID,
                "sourceBindingSha256": preflight_result.source_binding_sha256,
            }
        )
        self.master_member_sha256s = None

    # use the user's direct master alias with its existing host-key pin
    def master_command(self, command):
        return [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=10",
            "-o",
            "ServerAliveInterval=15",
            "-o",
            "ServerAliveCountMax=3",
            MASTER_SSH_HOST,
            command,
        ]

    # run one exact master command
    def master_run(self, command, *, input_bytes=None, timeout=60):
        return subprocess.run(
            self.master_command(command),
            input=input_bytes,
            capture_output=True,
            timeout=timeout,
            check=False,
        )

    # start the exact master client process
    def master_popen(self, command, stderr_handle):
        limited_command = [
            "/usr/bin/prlimit",
            f"--fsize={MAX_MASTER_CLIENT_STDERR_BYTES}:{MAX_MASTER_CLIENT_STDERR_BYTES}",
            "--",
            *self.master_command(command),
        ]
        return subprocess.Popen(
            limited_command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr_handle,
        )

    # claim one new empty master stage before any source allocation
    def claim_master(self):
        payload = base64.b64encode(self.master_owner_raw).decode()
        script = """import base64,os,pathlib,sys
owner=pathlib.Path(sys.argv[1]); remote=pathlib.Path(sys.argv[2]); raw=base64.b64decode(sys.argv[3],validate=True)
descriptor=os.open(owner,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
try:
 offset=0
 while offset<len(raw):
  written=os.write(descriptor,raw[offset:]); assert written>0; offset+=written
 os.fsync(descriptor)
finally: os.close(descriptor)
try: os.mkdir(remote,0o700)
except BaseException:
 if owner.read_bytes()==raw: owner.unlink()
 raise
print('master-owner-claimed')
"""
        command = (
            "set -eu; "
            + 'test "$(hostname)" = master; '
            + f'test "$(cat /proc/sys/kernel/random/boot_id)" = {MASTER_BOOT_ID}; '
            + 'test "$(findmnt -n -o FSTYPE --target /dev/shm)" = tmpfs; '
            + "test -z \"$(ss -H -ltn 'sport = :13001')\"; "
            + "exec python3 -B -c "
            + shlex.quote(script)
            + " "
            + " ".join(
                shlex.quote(value)
                for value in (self.master_owner_path, self.remote_dir, payload)
            )
        )
        return self.master_run(command, timeout=30)

    # run one fixed root command on Blueberry
    def blueberry(self, command, timeout, payload=b""):
        remote = "sudo -k -S -p '' bash -c " + shlex.quote(command)
        return subprocess.run(
            [
                "ssh",
                "-T",
                "-o",
                "BatchMode=yes",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                "ConnectTimeout=10",
                "blueberry",
                remote,
            ],
            input=(self.password + "\n").encode() + payload,
            capture_output=True,
            timeout=timeout,
            check=False,
        )

    # claim one new proof output identity before the proof helper can allocate it
    def claim_proof(self):
        owner_payload = base64.b64encode(self.proof_owner_raw).decode()
        stage_sha = self.preflight.config.stage_receipt_sha256
        proof_sha = self.preflight.stage_manifest["sources"][
            "native-benchmark-cold-proof.py"
        ]["sha256"]
        command = f"""set -eu
umask 077
test \"$(stat -c %U:%G:%a {shlex.quote(str(RUNTIME_ROOT))})\" = root:root:700
test \"$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "helper-stage.json"))} | cut -d' ' -f1)\" = {stage_sha}
test \"$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "native-benchmark-cold-proof.py"))} | cut -d' ' -f1)\" = {proof_sha}
test ! -e {shlex.quote(str(self.proof_owner_path))}
test ! -e {shlex.quote(str(self.proof_path))}
test ! -e {shlex.quote(str(RUNTIME_ROOT / "node-api"))}
test -z \"$(docker ps -aq --filter label=weather.native-benchmark.fixture-id={FIXTURE_ID})\"
test -z \"$(docker network ls -q --filter label=weather.native-benchmark.fixture-id={FIXTURE_ID})\"
python3 -B -c 'import base64,os,sys; p=sys.argv[1]; b=base64.b64decode(sys.argv[2],validate=True); f=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600); n=os.write(f,b); assert n==len(b); os.fsync(f); os.close(f)' {shlex.quote(str(self.proof_owner_path))} {shlex.quote(owner_payload)}
test \"$(sha256sum {shlex.quote(str(self.proof_owner_path))} | cut -d' ' -f1)\" = {sha256(self.proof_owner_raw)}
printf 'proof-owner-claimed\n'
"""
        return self.blueberry(command, 30)

    # claim the exclusive fixture lifecycle before invoking its allocating start
    def claim_fixture(self, timeout=30):
        require(
            type(timeout) in (int, float) and 0 < timeout <= 30,
            "fixture owner claim deadline differs",
        )
        owner_payload = base64.b64encode(self.fixture_owner_raw).decode()
        command = f"""set -eu
umask 077
test "$(stat -c %U:%G:%a {shlex.quote(str(RUNTIME_ROOT))})" = root:root:700
test "$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "helper-stage.json"))} | cut -d' ' -f1)" = {self.preflight.config.stage_receipt_sha256}
test ! -e {shlex.quote(str(self.fixture_owner_path))}
test ! -e {shlex.quote(str(RUNTIME_ROOT / "node-api"))}
test -z "$(docker ps -aq --filter label=weather.native-benchmark.fixture-id={FIXTURE_ID})"
test -z "$(docker network ls -q --filter label=weather.native-benchmark.fixture-id={FIXTURE_ID})"
python3 -B -c 'import base64,os,sys; p=sys.argv[1]; b=base64.b64decode(sys.argv[2],validate=True); f=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600); n=os.write(f,b); assert n==len(b); os.fsync(f); os.close(f)' {shlex.quote(str(self.fixture_owner_path))} {shlex.quote(owner_payload)}
test "$(sha256sum {shlex.quote(str(self.fixture_owner_path))} | cut -d' ' -f1)" = {sha256(self.fixture_owner_raw)}
printf 'fixture-owner-claimed\n'
"""
        return self.blueberry(command, timeout)

    # collect one read-only physical source, fixture, timer, and headroom snapshot
    def physical_check(self):
        script = """import hashlib,json,os,pathlib,subprocess
P=pathlib.Path
fixture=P(sys.argv[1]); runtime=P(sys.argv[2]); release=sys.argv[3]; fid=sys.argv[4]
def raw(path): return P(path).read_bytes()
def sha(path): return hashlib.sha256(raw(path)).hexdigest()
def command(*args):
 r=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20,check=False)
 assert r.returncode==0 and not r.stderr and len(r.stdout)<=4*1024*1024
 return r.stdout
def available(path):
 s=os.statvfs(path); return s.f_bavail*s.f_frsize
mem={line.split(':',1)[0]:int(line.split()[1])*1024 for line in raw('/proc/meminfo').decode().splitlines() if line.startswith(('MemAvailable:','SwapTotal:','SwapFree:'))}
vmstat=command('/usr/bin/vmstat','1','2').decode().splitlines()[-1].split()
names=['weather-web-1','weather-api-1','weather-worker-1','weather-postgres-1','weather-cloudflared-1']
containers={}
for row in json.loads(command('/usr/bin/docker','inspect',*names)):
 role=row['Name'].removeprefix('/weather-').removesuffix('-1')
 containers[role]={'id':row['Id'],'imageConfigId':row['Image'],'repoDigest':row['Config']['Image'],'pid':row['State']['Pid'],'running':row['State']['Running'],'health':row['State']['Health']['Status']}
retention=json.loads(raw(runtime/'retention-extension.json'))
timer=retention['expiryTimerName']
timer_rows={line.split('=',1)[0]:line.split('=',1)[1] for line in command('/usr/bin/systemctl','show',timer,'--property=LoadState,ActiveState,UnitFileState').decode().splitlines()}
volumes={name:sorted(child.name for child in (fixture/'mnt/docker-volumes'/name).iterdir()) for name in [f'weather-native-benchmark-{fid}-slot-{index:02d}' for index in range(1,6)]}
assert len(vmstat)>=16
result={'memAvailable':mem['MemAvailable'],'swapTotal':mem['SwapTotal'],'swapFree':mem['SwapFree'],'load1':os.getloadavg()[0],'cpuIdle':int(vmstat[14]),'cpuIowait':int(vmstat[15]),'outerFree':available(fixture),'innerFree':available(fixture/'mnt'),'fixtureContainers':command('/usr/bin/docker','ps','-aq','--filter',f'label=weather.native-benchmark.fixture-id={fid}').decode().splitlines(),'fixtureNetworks':command('/usr/bin/docker','network','ls','-q','--filter',f'label=weather.native-benchmark.fixture-id={fid}').decode().splitlines(),'nodeSessionExists':(runtime/'node-api').exists(),'markerSha256':sha(fixture/'.fixture-marker.json'),'approvedCapSha256':sha(fixture/'.approved-cap.json'),'restoreHandoffSha256':sha(fixture/'.restore-handoff.json'),'stageReceiptSha256':sha(runtime/'helper-stage.json'),'retentionExtensionSha256':sha(runtime/'retention-extension.json'),'retention':retention,'timer':timer_rows,'currentReleaseSha256':sha('/opt/weather/current/deploy/state/current-release'),'deploymentEnvironmentSha256':sha(f'/opt/weather/current/deploy/releases/{release}.env'),'productionContainers':containers,'volumes':volumes}
print(json.dumps(result,sort_keys=True,separators=(',',':')))
"""
        command = (
            "exec python3 -B -c "
            + shlex.quote("import sys\n" + script)
            + " "
            + " ".join(
                shlex.quote(value)
                for value in (
                    str(FIXTURE_ROOT),
                    str(RUNTIME_ROOT),
                    RELEASE,
                    FIXTURE_ID,
                )
            )
        )
        return self.blueberry(command, 40)

    # collect the original master evaluator-session admission thresholds
    def master_physical_check(self):
        script = r"""import hashlib,json,os,pathlib,re,subprocess
P=pathlib.Path
def raw(path): return P(path).read_bytes()
def pressure(path,kind):
 line=next(row for row in raw(path).decode().splitlines() if row.startswith(kind+' '))
 return float(next(field.split('=',1)[1] for field in line.split() if field.startswith('avg10=')))
mem={line.split(':',1)[0]:int(line.split()[1])*1024 for line in raw('/proc/meminfo').decode().splitlines() if line.startswith('MemAvailable:')}
relative=raw('/proc/self/cgroup').decode().strip().split('::',1)[1]
cgroup=P('/sys/fs/cgroup'+relative)
limit=raw(cgroup/'memory.max').decode().strip(); current=int(raw(cgroup/'memory.current'))
effective=mem['MemAvailable'] if limit=='max' else min(mem['MemAvailable'],int(limit)-current)
stat=os.statvfs('/dev/shm')
rows=subprocess.run(['/usr/bin/ps','-eo','pid=,stat=,comm='],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20,check=False)
assert rows.returncode==0 and not rows.stderr
intensive=[line.strip() for line in rows.stdout.decode().splitlines() if re.search(r'\s[RS][^ ]*\s+(rustc|clippy-driver|cc1|clang|cargo|ld\.lld|ninja)\s*$',line)]
node=P(sys.argv[1]); version=subprocess.run([str(node),'--version'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10,check=False)
assert version.returncode==0 and not version.stderr
listeners=subprocess.run(['/usr/bin/ss','-H','-ltn','sport = :13001'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10,check=False)
assert listeners.returncode==0 and not listeners.stderr
result={'hostname':os.uname().nodename,'bootId':raw('/proc/sys/kernel/random/boot_id').decode().strip(),'nodeSha256':hashlib.sha256(raw(node)).hexdigest(),'nodeVersion':version.stdout.decode().strip(),'effectiveHeadroom':effective,'clientCpuSomeAvg10':pressure(cgroup/'cpu.pressure','some'),'clientIoFullAvg10':pressure(cgroup/'io.pressure','full'),'clientMemoryFullAvg10':pressure(cgroup/'memory.pressure','full'),'hostMemoryFullAvg10':pressure('/proc/pressure/memory','full'),'scratchFilesystem':subprocess.check_output(['/usr/bin/findmnt','-n','-o','FSTYPE','/dev/shm'],timeout=10).decode().strip(),'scratchFree':stat.f_bavail*stat.f_frsize,'intensive':intensive,'port13001Free':listeners.stdout==b''}
print(json.dumps(result,sort_keys=True,separators=(',',':')))
"""
        command = (
            "exec python3 -B -c "
            + shlex.quote("import sys\n" + script)
            + " "
            + shlex.quote(MASTER_NODE)
        )
        return self.master_run(command, timeout=40)

    # replay the exact raw lifecycle through the staged target producer
    def verify_raw_semantics(self, raw_outputs, raw_sha256s, lifecycle_id):
        payload = canonical_bytes(
            {
                "fixtureId": FIXTURE_ID,
                "lifecycleId": lifecycle_id,
                "rawOutputSha256s": raw_sha256s,
                "rawOutputsBase64": [
                    base64.b64encode(raw).decode() for raw in raw_outputs
                ],
                "sourceBinding": self.preflight.source_binding,
            }
        )
        require(
            len(payload) <= 4 * 1024 * 1024,
            "semantic verifier payload exceeds its bound",
        )
        helper_path = RUNTIME_ROOT / "native-benchmark-node-api.py"
        helper_sha = self.preflight.stage_manifest["sources"][
            "native-benchmark-node-api.py"
        ]["sha256"]
        verifier = """import base64,hashlib,json,pathlib,sys,types
raw=sys.stdin.buffer.read(4*1024*1024+1)
assert 0<len(raw)<=4*1024*1024
p=json.loads(raw)
assert set(p)=={'fixtureId','lifecycleId','rawOutputSha256s','rawOutputsBase64','sourceBinding'}
path=pathlib.Path(sys.argv[1]); source=path.read_bytes()
assert hashlib.sha256(source).hexdigest()==sys.argv[2]
module=types.ModuleType('native_benchmark_node_api_actual')
module.__file__=str(path)
exec(compile(source,str(path),'exec'),module.__dict__)
outputs=[base64.b64decode(value,validate=True) for value in p['rawOutputsBase64']]
assert [hashlib.sha256(value).hexdigest() for value in outputs]==p['rawOutputSha256s']
result=module.validate_exclusive_http_raw_outputs(outputs,p['rawOutputSha256s'],p['fixtureId'],p['lifecycleId'],p['sourceBinding'])
print(json.dumps(result,sort_keys=True,separators=(',',':')))
"""
        command = f"""set -eu
test \"$(sha256sum {shlex.quote(str(helper_path))} | cut -d' ' -f1)\" = {helper_sha}
test \"$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "helper-stage.json"))} | cut -d' ' -f1)\" = {self.preflight.config.stage_receipt_sha256}
exec python3 -B -c {shlex.quote(verifier)} {shlex.quote(str(helper_path))} {helper_sha}
"""
        return self.blueberry(command, 30, payload=payload)

    # project one live pre-traffic handoff through the pinned staged target source
    def verify_prestart(self, raw_start, raw_sha256, lifecycle_id, timeout):
        spec = self.preflight.attempt_spec
        payload = canonical_bytes(
            {
                "attemptId": spec.attempt_id,
                "fixtureId": FIXTURE_ID,
                "lifecycleId": lifecycle_id,
                "rawStartBase64": base64.b64encode(raw_start).decode(),
                "rawStartSha256": raw_sha256,
                "sourceBinding": self.preflight.source_binding,
                "sourceReceiptSha256": self.preflight.config.live_receipt_sha256,
                "stratum": spec.stratum,
            }
        )
        require(
            0 < len(payload) <= 4 * 1024 * 1024,
            "prestart verifier payload exceeds its bound",
        )
        helper_path = RUNTIME_ROOT / "native-benchmark-node-api.py"
        helper_sha = self.preflight.stage_manifest["sources"][
            "native-benchmark-node-api.py"
        ]["sha256"]
        verifier = """import base64,hashlib,json,pathlib,sys,types
raw=sys.stdin.buffer.read(4*1024*1024+1)
assert 0<len(raw)<=4*1024*1024
p=json.loads(raw)
assert set(p)=={'attemptId','fixtureId','lifecycleId','rawStartBase64','rawStartSha256','sourceBinding','sourceReceiptSha256','stratum'}
path=pathlib.Path(sys.argv[1]); source=path.read_bytes()
assert hashlib.sha256(source).hexdigest()==sys.argv[2]
module=types.ModuleType('native_benchmark_node_api_prestart_actual')
module.__file__=str(path)
exec(compile(source,str(path),'exec'),module.__dict__)
start=base64.b64decode(p['rawStartBase64'],validate=True)
assert hashlib.sha256(start).hexdigest()==p['rawStartSha256']
result=module.validate_exclusive_http_prestart_raw(start,p['rawStartSha256'],p['fixtureId'],p['lifecycleId'],p['sourceBinding'],p['attemptId'],p['stratum'],p['sourceReceiptSha256'])
print(json.dumps(result,sort_keys=True,separators=(',',':')))
"""
        command = f"""set -eu
test \"$(sha256sum {shlex.quote(str(helper_path))} | cut -d' ' -f1)\" = {helper_sha}
test \"$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "helper-stage.json"))} | cut -d' ' -f1)\" = {self.preflight.config.stage_receipt_sha256}
exec python3 -B -c {shlex.quote(verifier)} {shlex.quote(str(helper_path))} {helper_sha}
"""
        return self.blueberry(command, timeout, payload=payload)

    # execute one cold proof against only the restored slot-01 volume
    def cold_proof(self):
        stage_sha = self.preflight.config.stage_receipt_sha256
        proof_sha = self.preflight.stage_manifest["sources"][
            "native-benchmark-cold-proof.py"
        ]["sha256"]
        volume_args = " ".join(
            "--volume-name " + shlex.quote(VOLUME_PREFIX + f"slot-{ordinal:02d}")
            for ordinal in range(1, 6)
        )
        command = f"""set -eu
test \"$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "helper-stage.json"))} | cut -d' ' -f1)\" = {stage_sha}
test \"$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "native-benchmark-cold-proof.py"))} | cut -d' ' -f1)\" = {proof_sha}
test \"$(sha256sum {shlex.quote(str(self.proof_owner_path))} | cut -d' ' -f1)\" = {sha256(self.proof_owner_raw)}
test ! -e {shlex.quote(str(self.proof_path))}
test -z \"$(docker ps -aq --filter label=weather.native-benchmark.fixture-id={FIXTURE_ID})\"
test -z \"$(docker network ls -q --filter label=weather.native-benchmark.fixture-id={FIXTURE_ID})\"
test ! -e {shlex.quote(str(RUNTIME_ROOT / "node-api"))}
timeout 1200 nice -n 19 ionice -c3 python3 -B {shlex.quote(str(RUNTIME_ROOT / "native-benchmark-cold-proof.py"))} \
  --fixture-marker {shlex.quote(str(FIXTURE_ROOT / ".fixture-marker.json"))} \
  --storage-admission {shlex.quote(str(FIXTURE_ROOT / ".storage-admission.json"))} \
  {volume_args} \
  --target-volume {TARGET_VOLUME} \
  --pgdata-root {shlex.quote(str(FIXTURE_ROOT / "mnt/docker-volumes" / TARGET_VOLUME))} \
  --output {shlex.quote(str(self.proof_path))}
cat {shlex.quote(str(self.proof_path))}
"""
        return self.blueberry(command, 1240)

    # execute the one api-web exclusive lifecycle start
    def start_fixture(self, timeout=30):
        helper_sha = self.preflight.stage_manifest["sources"][
            "native-benchmark-node-api.py"
        ]["sha256"]
        require(
            type(timeout) in (int, float) and 1 < timeout <= 30,
            "fixture start deadline differs",
        )
        inner_timeout = max(1.0, timeout - 1.0)
        inner_timeout_text = "29" if timeout == 30 else f"{inner_timeout:.3f}"
        command = f"""set -eu
test \"$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "native-benchmark-node-api.py"))} | cut -d' ' -f1)\" = {helper_sha}
test \"$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "helper-stage.json"))} | cut -d' ' -f1)\" = {self.preflight.config.stage_receipt_sha256}
exec timeout {inner_timeout_text} python3 -B {shlex.quote(str(RUNTIME_ROOT / "native-benchmark-node-api.py"))} start \
  --fixture-root {shlex.quote(str(FIXTURE_ROOT))} \
  --deployment-root {shlex.quote(str(DEPLOYMENT_ROOT))} \
  --listen-port 13001 --ready-timeout-seconds {FIXTURE_READY_TIMEOUT_SECONDS} \
  --profile api-web --exclusive-resource-v2
"""
        return self.blueberry(command, timeout)

    # execute one ownership-guarded lifecycle cleanup without any blind retry
    def guarded_fixture_cleanup(self):
        helper_sha = self.preflight.stage_manifest["sources"][
            "native-benchmark-node-api.py"
        ]["sha256"]
        binding_payload = base64.b64encode(
            canonical_bytes(self.preflight.source_binding)
        ).decode()
        command = f"""set -eu
test \"$(sha256sum {shlex.quote(str(self.fixture_owner_path))} | cut -d' ' -f1)\" = {sha256(self.fixture_owner_raw)}
test \"$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "native-benchmark-node-api.py"))} | cut -d' ' -f1)\" = {helper_sha}
test \"$(sha256sum {shlex.quote(str(RUNTIME_ROOT / "helper-stage.json"))} | cut -d' ' -f1)\" = {self.preflight.config.stage_receipt_sha256}
if test -d {shlex.quote(str(RUNTIME_ROOT / "node-api"))}; then
  python3 -B -c 'import base64,json,pathlib,sys; j=json.loads(pathlib.Path(sys.argv[1]).read_bytes()); b=json.loads(base64.b64decode(sys.argv[2],validate=True)); assert j.get("contractVersion")=="weather-native-node-api/v1" and j.get("fixtureId")==sys.argv[3] and j.get("fixtureRoot")==sys.argv[4] and j.get("profile")=="api-web" and j.get("exclusiveResourceV2") is True and "exclusiveWorkerCurrent" not in j and j.get("exclusiveSourceBinding")==b' {shlex.quote(str(RUNTIME_ROOT / "node-api" / "journal.json"))} {shlex.quote(binding_payload)} {FIXTURE_ID} {shlex.quote(str(FIXTURE_ROOT))}
  output=$(timeout 110 python3 -B {shlex.quote(str(RUNTIME_ROOT / "native-benchmark-node-api.py"))} stop --fixture-root {shlex.quote(str(FIXTURE_ROOT))})
else
  test -z \"$(docker ps -aq --filter label=weather.native-benchmark.fixture-id={FIXTURE_ID})\"
  test -z \"$(docker network ls -q --filter label=weather.native-benchmark.fixture-id={FIXTURE_ID})\"
  output='{{"contractVersion":"weather-native-owned-fixture-cleanup/v1","status":"no-allocation"}}'
fi
test -z \"$(docker ps -aq --filter label=weather.native-benchmark.fixture-id={FIXTURE_ID})\"
test -z \"$(docker network ls -q --filter label=weather.native-benchmark.fixture-id={FIXTURE_ID})\"
test ! -e {shlex.quote(str(RUNTIME_ROOT / "node-api"))}
rm -f -- {shlex.quote(str(self.fixture_owner_path))}
test ! -e {shlex.quote(str(self.fixture_owner_path))}
printf '%s\n' "$output"
"""
        return self.blueberry(command, 120)

    # remove only the owned proof after local custody
    def cleanup_proof(self, expected_proof_sha256):
        expected = expected_proof_sha256 or ""
        command = f"""set -eu
test \"$(sha256sum {shlex.quote(str(self.proof_owner_path))} | cut -d' ' -f1)\" = {sha256(self.proof_owner_raw)}
if test -e {shlex.quote(str(self.proof_path))}; then
  test -f {shlex.quote(str(self.proof_path))}
  test -n {shlex.quote(expected)}
  test \"$(sha256sum {shlex.quote(str(self.proof_path))} | cut -d' ' -f1)\" = {shlex.quote(expected)}
  rm -f -- {shlex.quote(str(self.proof_path))}
fi
rm -f -- {shlex.quote(str(self.proof_owner_path))}
test ! -e {shlex.quote(str(self.proof_path))}
test ! -e {shlex.quote(str(self.proof_owner_path))}
"""
        return self.blueberry(command, 30)

    # remove only exact source members from the separately claimed master stage
    def cleanup_master(self):
        require(
            isinstance(self.master_member_sha256s, dict),
            "master cleanup member identities are unavailable",
        )
        expected_members = json.dumps(
            self.master_member_sha256s, sort_keys=True, separators=(",", ":")
        )
        script = """import hashlib,json,pathlib,stat,sys
root=pathlib.Path(sys.argv[1]); owner=pathlib.Path(sys.argv[2]); expected=json.loads(sys.argv[3]); owner_sha=sys.argv[4]
owner_stat=owner.lstat()
assert stat.S_ISREG(owner_stat.st_mode) and stat.S_IMODE(owner_stat.st_mode)==0o600 and owner_stat.st_nlink==1
assert hashlib.sha256(owner.read_bytes()).hexdigest()==owner_sha
assert root.resolve(strict=True)==root and root.parent==pathlib.Path('/dev/shm')
files=sorted((path for path in root.rglob('*') if path.is_file()),key=str)
directories=sorted((path for path in root.rglob('*') if path.is_dir()),key=lambda path:len(path.parts),reverse=True)
actual={str(path.relative_to(root)):path for path in files}
# validate every partial or complete staged file before unlinking it
assert set(actual)<=set(expected)
for name,path in actual.items():
 metadata=path.lstat()
 assert stat.S_ISREG(metadata.st_mode) and metadata.st_nlink==1
 assert hashlib.sha256(path.read_bytes()).hexdigest()==expected[name]
# admit only the two declared source directory components
assert {str(path.relative_to(root)) for path in directories}<={'config','scripts'}
for path in files: path.unlink()
for path in directories: path.rmdir()
root.rmdir(); owner.unlink()
"""
        command = f"""set -eu
test \"$(hostname)\" = master
test -z \"$(ss -H -ltn 'sport = :13001')\"
test \"$(sha256sum {shlex.quote(self.master_owner_path)} | cut -d' ' -f1)\" = {sha256(self.master_owner_raw)}
test \"$(stat -c %a {shlex.quote(self.remote_dir)})\" = 700
python3 -B -c {shlex.quote(script)} {shlex.quote(self.remote_dir)} {shlex.quote(self.master_owner_path)} {shlex.quote(expected_members)} {sha256(self.master_owner_raw)}
test ! -e {shlex.quote(self.remote_dir)}
test ! -e {shlex.quote(self.master_owner_path)}
printf 'master-cleanup-complete\n'
"""
        return self.master_run(command, timeout=45)


# normalize proven hashed or literal lookup rows to the fixed literal target
def normalize_known_host_lookup(raw):
    pins = []
    # retain only strict key records returned for the fixed lookup
    for line in raw.splitlines():
        # discard ssh-keygen explanatory comments
        if not line or line.startswith(b"#"):
            continue
        fields = line.split()
        require(
            len(fields) == 3
            and fields[1]
            in {
                b"ssh-ed25519",
                b"ecdsa-sha2-nistp256",
                b"rsa-sha2-256",
                b"rsa-sha2-512",
            }
            and re.fullmatch(rb"[A-Za-z0-9+/]+={0,2}", fields[2]) is not None,
            "Blueberry host-key lookup returned an unsafe pin",
        )
        normalized = b"192.168.11.94 " + fields[1] + b" " + fields[2]
        # refuse duplicate lookup rows without changing key bytes
        require(normalized not in pins, "Blueberry host-key lookup repeats a pin")
        pins.append(normalized)
    require(pins, "Blueberry host-key pin is unavailable")
    return b"\n".join(pins) + b"\n"


# obtain exact existing Blueberry host-key pins without network mutation
def known_host_pins(path):
    result = subprocess.run(
        ["ssh-keygen", "-F", "192.168.11.94", "-f", str(path)],
        capture_output=True,
        timeout=10,
        check=False,
    )
    require(
        result.returncode == 0 and result.stderr == b"",
        "Blueberry host-key pin lookup failed",
    )
    return normalize_known_host_lookup(result.stdout)


# add exact host pins to the source transport bundle
def transport_bundle(preflight_result, pins, master_owner_raw):
    members = {}
    # rehydrate each exact retained source member
    for member in preflight_result.master_sources:
        members[member] = read_regular(
            preflight_result.context.repository / member,
            2 * 1024 * 1024,
            f"master transport source {member}",
        )
        require(
            sha256(members[member])
            == preflight_result.master_sources[member]["sha256"],
            f"master source {member} changed after preflight",
        )
    source_sums = "".join(
        f"{sha256(raw)}  {name}\n" for name, raw in sorted(members.items())
    )
    source_bundle_identity = (
        preflight_result.master_source_bundle_sha256 + "\n"
    ).encode()
    members["known_hosts"] = pins
    members["SOURCE-BUNDLE-SHA256"] = source_bundle_identity
    members["MASTER-OWNER.json"] = master_owner_raw
    members["SHA256SUMS"] = (
        source_sums
        + f"{sha256(pins)}  known_hosts\n"
        + f"{sha256(source_bundle_identity)}  SOURCE-BUNDLE-SHA256\n"
        + f"{sha256(master_owner_raw)}  MASTER-OWNER.json\n"
    ).encode()
    bundle = tar_bundle(members)
    require(
        len(bundle) <= MAX_BUNDLE_BYTES, "master transport bundle exceeds its bound"
    )
    member_sha256s = {name: sha256(raw) for name, raw in members.items()}
    return bundle, member_sha256s


# stage exact source into one private master tmpfs directory
def stage_master(actions, bundle):
    command = f"""set -eu
test \"$(hostname)\" = master
test \"$(cat /proc/sys/kernel/random/boot_id)\" = {MASTER_BOOT_ID}
test \"$(sha256sum {MASTER_NODE} | cut -d' ' -f1)\" = {MASTER_NODE_SHA256}
test \"$({MASTER_NODE} --version)\" = {MASTER_NODE_VERSION}
test \"$(findmnt -n -o FSTYPE --target /dev/shm)\" = tmpfs
test -z \"$(ss -H -ltn 'sport = :13001')\"
test \"$(sha256sum {shlex.quote(actions.master_owner_path)} | cut -d' ' -f1)\" = {sha256(actions.master_owner_raw)}
test \"$(stat -c %a {shlex.quote(actions.remote_dir)})\" = 700
python3 -B -c 'import pathlib,sys; p=pathlib.Path(sys.argv[1]); assert not any(p.iterdir())' {shlex.quote(actions.remote_dir)}
umask 077
tar --no-same-owner --no-same-permissions -xf - -C {shlex.quote(actions.remote_dir)}
cd {shlex.quote(actions.remote_dir)}
sha256sum -c SHA256SUMS >/dev/null
test \"$(stat -c %a known_hosts)\" = 600
test \"$(sha256sum MASTER-OWNER.json | cut -d' ' -f1)\" = {sha256(actions.master_owner_raw)}
{MASTER_NODE} --input-type=module --eval \"await import('./scripts/backend-performance-direct-native-cold-client.mjs')\"
cat SOURCE-BUNDLE-SHA256
"""
    result = actions.master_run(command, input_bytes=bundle, timeout=60)
    return result


# retain the exact master staging result before admitting its remote effects
def obtain_master_stage(actions, bundle, evidence_root, expected_bundle_sha256):
    status = "completed"
    return_code = None
    stdout = b""
    stderr = b""
    failure = None
    # retain partial subprocess output for timeout and invocation failures
    try:
        result = stage_master(actions, bundle)
        return_code = result.returncode
        stdout = result.stdout
        stderr = result.stderr
    except subprocess.TimeoutExpired as error:
        status = "timeout"
        stdout = error.stdout or b""
        stderr = error.stderr or b""
        failure = error
    except (OSError, subprocess.SubprocessError) as error:
        status = "invocation-error"
        failure = error
    require(
        type(stdout) is bytes and type(stderr) is bytes,
        "master stage output bytes differ",
    )
    create_once(evidence_root / "master-stage.stdout", stdout)
    create_once(evidence_root / "master-stage.stderr", stderr)
    write_json(
        evidence_root / "master-stage-command.json",
        {
            "contractVersion": "weather-native-fresh-cold-master-stage-command/v1",
            "returnCode": return_code,
            "status": status,
            "stderrBytes": len(stderr),
            "stderrSha256": sha256(stderr),
            "stdoutBytes": len(stdout),
            "stdoutSha256": sha256(stdout),
        },
    )
    # surface command failures only after exact local custody
    if failure is not None:
        raise ControllerError(f"master stage command {status}") from failure
    require(
        return_code == 0
        and stderr == b""
        and stdout == (expected_bundle_sha256 + "\n").encode(),
        "master stage command failed",
    )
    return result


# launch the exact affined master cold client
def launch_master(actions, stderr_handle):
    command = f"""set -eu
test \"$(hostname)\" = master
test \"$(cat /proc/sys/kernel/random/boot_id)\" = {MASTER_BOOT_ID}
test \"$(sha256sum {MASTER_NODE} | cut -d' ' -f1)\" = {MASTER_NODE_SHA256}
test -z \"$(ss -H -ltn 'sport = :13001')\"
cd {shlex.quote(actions.remote_dir)}
sha256sum -c SHA256SUMS >/dev/null
exec taskset -c 0,1 {MASTER_NODE} scripts/backend-performance-direct-native-cold-client.mjs
"""
    return actions.master_popen(command, stderr_handle)


# parse one exact successful captured output
def captured_raw(record, phase):
    require(
        isinstance(record, dict)
        and record.get("nativeEligible") is False
        and record.get("officialTarget") is None
        and isinstance(record.get("result"), dict)
        and record["result"].get("phase") == phase
        and record["result"].get("completed") is True
        and type(record.get("rawOutput")) is bytes,
        f"raw {phase} controller output is incomplete",
    )
    raw = record["rawOutput"]
    # decode one exact object only after raw custody
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ControllerError(f"raw {phase} controller output is invalid") from error
    require(isinstance(value, dict), f"raw {phase} controller output differs")
    return value, raw


# retain then validate one immediate physical guard snapshot
def physical_guard(preflight_result, actions, evidence_root, label, now=None):
    selected_now = now or datetime.datetime.now(datetime.timezone.utc)
    status = "completed"
    return_code = None
    stdout = b""
    stderr = b""
    failure = None
    # retain partial physical-check output before surfacing command failures
    try:
        result = actions.physical_check()
        return_code = result.returncode
        stdout = result.stdout
        stderr = result.stderr
    except subprocess.TimeoutExpired as error:
        status = "timeout"
        stdout = error.stdout or b""
        stderr = error.stderr or b""
        failure = error
    except (OSError, subprocess.SubprocessError) as error:
        status = "invocation-error"
        failure = error
    require(
        type(stdout) is bytes and type(stderr) is bytes,
        f"{label} physical guard output bytes differ",
    )
    create_once(evidence_root / f"{label}-physical.stdout", stdout)
    create_once(evidence_root / f"{label}-physical.stderr", stderr)
    write_json(
        evidence_root / f"{label}-physical-command.json",
        {
            "contractVersion": "weather-native-fresh-cold-physical-command/v1",
            "returnCode": return_code,
            "status": status,
            "stderrBytes": len(stderr),
            "stderrSha256": sha256(stderr),
            "stdoutBytes": len(stdout),
            "stdoutSha256": sha256(stdout),
        },
    )
    # reject invocation failure only after durable exact local custody
    if failure is not None:
        raise ControllerError(f"{label} physical guard command {status}") from failure
    require(
        return_code == 0 and stderr == b"" and 0 < len(stdout) <= MAX_HOST_OUTPUT_BYTES,
        f"{label} physical guard command failed",
    )
    # parse only after exact raw custody
    try:
        value = json.loads(stdout)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ControllerError(f"{label} physical guard is invalid") from error
    require(
        canonical_bytes(value) == stdout, f"{label} physical guard encoding differs"
    )
    require(
        type(value.get("memAvailable")) is int
        and value["memAvailable"] >= 4 * 2**30
        and type(value.get("load1")) in (int, float)
        and value["load1"] < 2
        and type(value.get("cpuIdle")) is int
        and value["cpuIdle"] >= 80
        and type(value.get("cpuIowait")) is int
        and value["cpuIowait"] <= 5
        and value.get("swapTotal") == value.get("swapFree")
        and value.get("outerFree", 0) >= 8 * 2**30
        and value.get("innerFree", 0) >= 4 * 2**30,
        f"{label} physical headroom differs",
    )
    require(
        value.get("fixtureContainers") == []
        and value.get("fixtureNetworks") == []
        and value.get("nodeSessionExists") is False
        and value.get("markerSha256") == preflight_result.source_binding["markerSha256"]
        and value.get("approvedCapSha256")
        == preflight_result.stage_manifest["approvedCapSha256"]
        and value.get("restoreHandoffSha256")
        == preflight_result.source_binding["restoreHandoffSha256"]
        and value.get("stageReceiptSha256")
        == preflight_result.config.stage_receipt_sha256
        and value.get("retentionExtensionSha256")
        == preflight_result.stage_manifest["retentionExtensionSha256"]
        and value.get("currentReleaseSha256")
        == preflight_result.source_binding["currentReleaseStateSha256"]
        and value.get("deploymentEnvironmentSha256")
        == preflight_result.source_binding["deploymentEnvironmentSha256"],
        f"{label} fixture or installed source identity differs",
    )
    retention = value.get("retention")
    timer = value.get("timer")
    require(
        isinstance(retention, dict)
        and retention.get("kind") == "weather-native-rust-rewrite-retention-extension"
        and retention.get("approvalAuthority") == "ansel"
        and retention.get("fixtureId") == FIXTURE_ID
        and retention.get("fixtureRoot") == str(FIXTURE_ROOT)
        and retention.get("markerSha256")
        == preflight_result.source_binding["markerSha256"]
        and retention.get("previousApprovedCapSha256")
        == preflight_result.stage_manifest["approvedCapSha256"]
        and retention.get("extensionSeconds") == 172800
        and retention.get("expiryTimerName")
        == f"weather-native-fixture-expiry-{FIXTURE_ID}-extension48h.timer"
        and retention.get("storageChange") == "retention-only-no-growth"
        and parse_utc(retention.get("expiresAt"), "retention expiry")
        - parse_utc(retention.get("previousExpiresAt"), "prior retention expiry")
        == datetime.timedelta(seconds=172800)
        and parse_utc(retention.get("expiresAt"), "retention expiry")
        > selected_now + datetime.timedelta(hours=1)
        and timer
        == {
            "ActiveState": "active",
            "LoadState": "loaded",
            "UnitFileState": "transient",
        },
        f"{label} retention authority or timer differs",
    )
    expected_volumes = {
        VOLUME_PREFIX + f"slot-{ordinal:02d}" for ordinal in range(1, 6)
    }
    volumes = value.get("volumes")
    require(
        isinstance(volumes, dict)
        and set(volumes) == expected_volumes
        and bool(volumes[TARGET_VOLUME])
        and all(
            volumes[VOLUME_PREFIX + f"slot-{ordinal:02d}"] == []
            for ordinal in range(2, 6)
        ),
        f"{label} exact restored slot-01 volume set differs",
    )
    actual_containers = value.get("productionContainers")
    expected_containers = preflight_result.live_receipt.get("containers")
    require(
        isinstance(actual_containers, dict)
        and isinstance(expected_containers, dict)
        and set(actual_containers) == set(expected_containers),
        f"{label} production source set differs",
    )
    # bind every current process to the fresh direct source receipt
    for role, actual in actual_containers.items():
        expected = expected_containers[role]
        require(
            actual
            == {
                "id": expected["id"],
                "imageConfigId": expected["imageConfigId"],
                "repoDigest": expected["repoDigest"],
                "pid": expected["pid"],
                "running": True,
                "health": "healthy",
            },
            f"{label} production {role} process differs",
        )
    return value


# retain and validate the original master evaluator-session admission thresholds
def master_physical_guard(actions, evidence_root):
    status = "completed"
    return_code = None
    stdout = b""
    stderr = b""
    failure = None
    # retain partial master output before surfacing a read-only check failure
    try:
        result = actions.master_physical_check()
        return_code = result.returncode
        stdout = result.stdout
        stderr = result.stderr
    except subprocess.TimeoutExpired as error:
        status = "timeout"
        stdout = error.stdout or b""
        stderr = error.stderr or b""
        failure = error
    except (OSError, subprocess.SubprocessError) as error:
        status = "invocation-error"
        failure = error
    require(
        type(stdout) is bytes and type(stderr) is bytes,
        "master physical guard output bytes differ",
    )
    create_once(evidence_root / "pre-proof-master-physical.stdout", stdout)
    create_once(evidence_root / "pre-proof-master-physical.stderr", stderr)
    write_json(
        evidence_root / "pre-proof-master-physical-command.json",
        {
            "contractVersion": "weather-native-fresh-cold-master-physical-command/v1",
            "returnCode": return_code,
            "status": status,
            "stderrBytes": len(stderr),
            "stderrSha256": sha256(stderr),
            "stdoutBytes": len(stdout),
            "stdoutSha256": sha256(stdout),
        },
    )
    # surface command failure only after exact local custody
    if failure is not None:
        raise ControllerError(f"master physical guard command {status}") from failure
    require(
        return_code == 0 and stderr == b"" and 0 < len(stdout) <= MAX_HOST_OUTPUT_BYTES,
        "master physical guard command failed",
    )
    # parse only the create-once retained canonical bytes
    try:
        value = json.loads(stdout)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ControllerError("master physical guard is invalid") from error
    require(
        canonical_bytes(value) == stdout,
        "master physical guard encoding differs",
    )
    require(
        value.get("hostname") == "master"
        and value.get("bootId") == MASTER_BOOT_ID
        and value.get("nodeSha256") == MASTER_NODE_SHA256
        and value.get("nodeVersion") == MASTER_NODE_VERSION
        and type(value.get("effectiveHeadroom")) is int
        and value["effectiveHeadroom"] >= 4 * 2**30
        and type(value.get("clientCpuSomeAvg10")) in (int, float)
        and value["clientCpuSomeAvg10"] < 10
        and type(value.get("clientIoFullAvg10")) in (int, float)
        and value["clientIoFullAvg10"] < 1
        and type(value.get("clientMemoryFullAvg10")) in (int, float)
        and value["clientMemoryFullAvg10"] < 1
        and type(value.get("hostMemoryFullAvg10")) in (int, float)
        and value["hostMemoryFullAvg10"] < 1
        and value.get("scratchFilesystem") == "tmpfs"
        and type(value.get("scratchFree")) is int
        and value["scratchFree"] >= 128 * 2**20
        and value.get("intensive") == []
        and value.get("port13001Free") is True,
        "master physical source or headroom differs",
    )
    return value


# validate the exact source-bound fixture start and opening-ready envelope
def validate_start_output(value, raw, preflight_result):
    require(
        value.get("contractVersion") == "weather-native-node-api/v1"
        and value.get("fixtureId") == FIXTURE_ID
        and value.get("fixtureRoot") == str(FIXTURE_ROOT)
        and value.get("volumeName") == TARGET_VOLUME
        and value.get("profile") == "api-web"
        and value.get("apiInternalPort") == 3001
        and value.get("webInternalPort") == 3000
        and value.get("hostLoopbackPublicationVerified") is False
        and value.get("maintenanceListenerConfigured") is False
        and value.get("migrationExecuted") is False
        and value.get("workerExecuted") is False
        and value.get("webOrdinaryPagePrefetched") is False
        and value.get("webProductionMountsUsed") is False,
        "fixture start authority differs",
    )
    evidence = value.get("exclusiveResourceV2")
    require(
        isinstance(evidence, dict)
        and evidence.get("nativeEligible") is False
        and evidence.get("officialTarget") is None
        and evidence.get("workerIncluded") is False
        and "workerCurrentAdmitted" not in evidence
        and evidence.get("sourceBinding") == preflight_result.source_binding,
        "fixture start source binding differs",
    )
    packets = evidence.get("packets")
    require(
        isinstance(packets, list)
        and len(packets) == 2
        and [packet.get("packet", {}).get("phase") for packet in packets]
        == ["opening", "ready"]
        and all(
            packet.get("packet", {}).get("sourceBindingSha256")
            == preflight_result.source_binding_sha256
            for packet in packets
        ),
        "fixture opening-ready resource envelope differs",
    )
    # bind duplicated installed identities to the independent source receipt
    for field in SOURCE_BINDING_OUTER_FIELDS:
        require(
            value.get(field) == preflight_result.source_binding[field],
            f"fixture {field} differs",
        )
    endpoint_prefix = "api" if preflight_result.expected_remote_port == 3001 else "web"
    address = ipaddress.ip_address(value[f"{endpoint_prefix}InternalIPv4"])
    subnet = ipaddress.ip_network(value[f"{endpoint_prefix}InternalSubnet"])
    require(address.is_private and address in subnet, "fixture bridge address differs")
    identities = {
        key: value[key]
        for key in (
            "fixtureId",
            "networkId",
            "apiContainerId",
            "postgresContainerId",
            "apiInternalNetworkEndpointId",
            "webContainerId",
            "webInternalNetworkEndpointId",
        )
    }
    cleanup_identity = sha256(
        json.dumps(identities, sort_keys=True, separators=(",", ":")).encode()
    )
    prepared = {
        "type": "prepared",
        "attemptId": preflight_result.config.attempt_id,
        "fixtureId": FIXTURE_ID,
        "sourceReceiptSha256": preflight_result.config.live_receipt_sha256,
        "api": {
            "bridgeIpv4": str(address),
            "port": preflight_result.expected_remote_port,
            "startedAt": canonical_milliseconds(value["startedAt"], "fixture start"),
            "readyAt": utc_now(),
            "processIdentitySha256": sha256(raw),
            "cleanupIdentitySha256": cleanup_identity,
            "endpointIdSha256": sha256(
                value[f"{endpoint_prefix}InternalNetworkEndpointId"].encode()
            ),
            "networkIdSha256": sha256(value["networkId"].encode()),
        },
    }
    lifecycle_id = evidence.get("lifecycleId")
    require(
        isinstance(lifecycle_id, str)
        and re.fullmatch(re.escape(FIXTURE_ID) + r":[0-9a-f]{32}", lifecycle_id)
        is not None,
        "fixture resource lifecycle id differs",
    )
    return prepared, lifecycle_id


# validate exact stopped resource cleanup
def validate_stop_output(value):
    evidence = value.get("exclusiveResourceV2")
    require(
        value.get("contractVersion") == "weather-native-node-api/v1"
        and value.get("fixtureId") == FIXTURE_ID
        and value.get("status") == "stopped"
        and isinstance(evidence, dict)
        and evidence.get("captureError") is None
        and evidence.get("nativeEligible") is False
        and evidence.get("officialTarget") is None
        and evidence.get("workerIncluded") is False
        and isinstance(evidence.get("parentCleanup"), dict)
        and evidence["parentCleanup"].get("state") == "removed"
        and isinstance(evidence.get("terminalPacket"), dict),
        "fixture stop resource cleanup differs",
    )
    return canonical_milliseconds(value["stoppedAt"], "fixture stop")


# validate one terminal complete response without granting native promotion
def validate_terminal(
    value,
    preflight_result,
    proof,
    proof_raw,
    prepared,
    cleaned,
    known_hosts_sha256,
):
    spec = preflight_result.attempt_spec
    prestart = spec.proof_kind == "exclusive-prestart"
    result = value.get("result")
    terminal_keys = {
        "attemptId",
        "cleanup",
        "coldProofSha256",
        "contractVersion",
        "controllerEvidence",
        "result",
        "type",
    }
    # require the two explicit non-database proof selectors only on that branch
    if prestart:
        terminal_keys.update({"preparationKind", "prestartProofSha256"})
    expected_proof_sha256 = (
        sha256(canonical_bytes(prepared["prestartProof"]))
        if prestart
        else sha256(proof_raw)
    )
    require(
        set(value) == terminal_keys
        and value.get("type") == "terminal"
        and value.get("contractVersion")
        == "weather-backend-performance-direct-native-cold-client/v1"
        and value.get("attemptId") == preflight_result.config.attempt_id
        and value.get("coldProofSha256")
        == (None if prestart else expected_proof_sha256)
        and (
            value.get("preparationKind") == spec.stratum
            and value.get("prestartProofSha256") == expected_proof_sha256
            if prestart
            else True
        )
        and value.get("cleanup")
        == {"code": None, "message": None, "status": "complete"}
        and isinstance(result, dict)
        and set(result)
        == {
            "attempts",
            "binding",
            "completedAt",
            "comparison",
            "contractVersion",
            "nativeEligibility",
            "operationReceipts",
            "policy",
            "preparationEvidence",
            "sourceAttemptIds",
            "startedAt",
            "status",
            "stopReason",
            "terminalCounts",
        }
        and result.get("contractVersion")
        == "weather-backend-performance-direct-native-http-client/v1"
        and result.get("nativeEligibility") == "requires-external-proof-adjudication"
        and result.get("status") == "complete"
        and result.get("stopReason") is None,
        "master cold client terminal result is incomplete",
    )
    attempts = result.get("attempts")
    attempt = attempts[0] if isinstance(attempts, list) and len(attempts) == 1 else {}
    completed = (
        attempt.get("terminalCategory") == "completed"
        and attempt.get("errorCategory") is None
        and attempt.get("semanticClassification") == "complete-html-or-json"
        and attempt.get("httpStatus")
        == preflight_result.canonical_attempt["expectedStatuses"][0]
    )
    http_error = (
        attempt.get("terminalCategory") == "error"
        and attempt.get("errorCategory") == "http"
        and attempt.get("semanticClassification") == "status-only"
        and type(attempt.get("httpStatus")) is int
        and attempt.get("httpStatus")
        not in preflight_result.canonical_attempt["expectedStatuses"]
    )
    require(
        isinstance(attempts, list)
        and len(attempts) == 1
        and set(attempts[0]) == WARM_ATTEMPT_KEYS
        and attempts[0].get("attemptId") == preflight_result.config.attempt_id
        and attempts[0].get("stratum") == spec.stratum
        and (completed or http_error)
        and type(attempts[0].get("httpStatus")) is int,
        "master cold response is incomplete",
    )
    require(
        attempt.get("operationId") == spec.operation_id
        and attempt.get("runSlotId") == "run-slot-01"
        and attempt.get("preparationClassification")
        == spec.expected_preparation_classification
        and type(attempt.get("elapsedNanoseconds")) is int
        and attempt["elapsedNanoseconds"] >= 0
        and attempt.get("requestBodyBytes") == 0
        and type(attempt.get("responseBodyBytes")) is int
        and attempt["responseBodyBytes"] > 0,
        "master cold attempt row differs",
    )
    terminal_counts = {"completed": 0, "error": 0, "timeout": 0}
    terminal_counts[attempt["terminalCategory"]] = 1
    require(
        result.get("policy")
        == {
            "concurrency": 1,
            "maximumDurationMs": 28800000,
            "noRetries": True,
            "pacingMs": 500,
            "warmTimeoutMs": 60000,
        }
        and result.get("sourceAttemptIds") == [preflight_result.config.attempt_id]
        and result.get("terminalCounts") == terminal_counts
        and parse_utc(result.get("startedAt"), "cold result start")
        <= parse_utc(result.get("completedAt"), "cold result completion"),
        "master cold policy, denominator, or chronology differs",
    )
    require(
        result.get("comparison")
        == {
            "approvedBaselineSummarySha256": APPROVED_WARM_SUMMARY_SHA256,
            "approvedObservedPauseBoundaries": [1840, 2990, 4160, 5203, 5205, 5400],
            "approvedObservedPauseDurationMs": 252987,
            "approvedPausePolicy": APPROVED_PAUSE_POLICY,
            "approvedProcessBoundaryAfterAttempt": 741,
            "comparisonEligible": False,
            "limitation": COMPARISON_LIMITATION,
            "matchedPolicy": APPROVED_MATCHED_POLICY,
            "requiredProcessSegments": 2,
        },
        "master cold comparison policy differs",
    )
    fixture_authority = {
        "contractVersion": "weather-backend-performance-direct-fixture-authority/v1",
        "fixtureId": FIXTURE_ID,
        "origin": "http://127.0.0.1:13001/",
        "sourceReceiptSha256": preflight_result.config.live_receipt_sha256,
    }
    lifecycle = {
        "attemptId": preflight_result.config.attempt_id,
        "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
        "contractVersion": "weather-backend-performance-direct-fixture-lifecycle/v1",
        "fixtureAuthoritySha256": sha256(canonical_bytes(fixture_authority)),
        "processIdentitySha256": prepared["api"]["processIdentitySha256"],
        "readyAt": prepared["api"]["readyAt"],
        "startedAt": prepared["api"]["startedAt"],
    }
    source_proof = prepared["prestartProof"] if prestart else proof
    source_proof_sha256 = expected_proof_sha256
    physical_proof = {
        "attemptId": preflight_result.config.attempt_id,
        "completedAt": source_proof["completedAt"],
        "contractVersion": "weather-backend-performance-direct-physical-proof/v1",
        "sourceContractVersion": source_proof["contractVersion"],
        "sourceProof": source_proof,
        "sourceProofSha256": source_proof_sha256,
    }
    preparation = {
        "fixtureAuthoritySha256": lifecycle["fixtureAuthoritySha256"],
        "lifecycleSha256": sha256(canonical_bytes(lifecycle)),
        "physicalProofSha256": sha256(canonical_bytes(physical_proof)),
        "sourceProofSha256": source_proof_sha256,
    }
    require(
        result.get("preparationEvidence") == [preparation],
        "master cold preparation evidence differs",
    )
    cleaned_sha256 = sha256(canonical_bytes(cleaned))
    controller = value.get("controllerEvidence")
    controller_keys = {
        "cleanedPacketSha256",
        "endpointIdSha256",
        "knownHostsSha256",
        "networkIdSha256",
        "preparedPacketSha256",
        "remotePort",
    }
    # bind the terminal controller to the exact prestart proof on non-DB attempts
    if prestart:
        controller_keys.add("prestartProofSha256")
    require(
        isinstance(controller, dict)
        and set(controller) == controller_keys
        and controller.get("cleanedPacketSha256") == cleaned_sha256
        and controller.get("endpointIdSha256") == prepared["api"]["endpointIdSha256"]
        and controller.get("knownHostsSha256") == known_hosts_sha256
        and controller.get("networkIdSha256") == prepared["api"]["networkIdSha256"]
        and controller.get("preparedPacketSha256") == sha256(canonical_bytes(prepared))
        and controller.get("remotePort") == preflight_result.expected_remote_port
        and (
            controller.get("prestartProofSha256") == expected_proof_sha256
            if prestart
            else True
        ),
        "master cold controller evidence differs",
    )
    binding = result.get("binding")
    require(
        isinstance(binding, dict)
        and set(binding)
        == {
            "contractVersion",
            "directConfiguration",
            "executionClass",
            "role",
            "workloadIdentity",
            "workloadSource",
        }
        and binding.get("contractVersion")
        == "weather-backend-performance-direct-binding/v1"
        and binding.get("executionClass") == "caller-supplied-origin-read-only-http"
        and binding.get("role") == "baseline",
        "master cold binding differs",
    )
    direct = binding["directConfiguration"]
    bound_attempt = (
        direct.get("attempts", [None])[0]
        if isinstance(direct, dict)
        and isinstance(direct.get("attempts"), list)
        and direct.get("attempts")
        else None
    )
    require(
        isinstance(direct, dict)
        and set(direct)
        == {
            "attempts",
            "baseUrl",
            "contractVersion",
            "generation",
            "maximumResponseBytes",
            "resourceInterval",
            "role",
            "runId",
        }
        and direct.get("baseUrl") == "http://127.0.0.1:13001/"
        and direct.get("contractVersion")
        == "weather-backend-performance-direct-input/v1"
        and direct.get("generation") == "node-v1"
        and direct.get("maximumResponseBytes") == 16 * 1024 * 1024
        and direct.get("resourceInterval") is None
        and direct.get("role") == "baseline"
        and isinstance(direct.get("attempts"), list)
        and len(direct["attempts"]) == 1
        and isinstance(bound_attempt, dict)
        and bound_attempt == preflight_result.canonical_attempt
        and sha256(canonical_bytes(bound_attempt))
        == preflight_result.canonical_attempt_sha256
        and bound_attempt.get("operationId") == attempt["operationId"]
        and len(bound_attempt.get("expectedStatuses", [])) == 1
        and (
            attempt.get("httpStatus") == bound_attempt["expectedStatuses"][0]
            if completed
            else http_error
        )
        and direct.get("runId")
        == ("native-cold-" + preflight_result.config.attempt_id.replace(":", "."))[
            :128
        ],
        "master cold direct configuration differs",
    )
    workload_identity = binding.get("workloadIdentity")
    require(
        isinstance(workload_identity, dict)
        and set(workload_identity) == {"algorithm", "value"}
        and workload_identity.get("algorithm") == "SHA-256"
        and workload_identity.get("value") == workload_identity_sha256(bound_attempt)
        and binding.get("workloadSource")
        == {
            "functionalDefinitionSha256": FUNCTIONAL_DEFINITION_SHA256,
            "functionalScheduleVersion": FUNCTIONAL_SCHEDULE_VERSION,
            "selectedAttemptCount": 1,
            "workloadSha256": WORKLOAD_SHA256,
        },
        "master cold workload binding differs",
    )
    receipts = result.get("operationReceipts")
    receipt = receipts[0] if isinstance(receipts, list) and len(receipts) == 1 else None
    require(
        isinstance(receipts, list)
        and len(receipts) == 1
        and isinstance(receipt, dict)
        and set(receipt)
        == {
            "attemptDenominator",
            "evidenceClass",
            "nativeEligible",
            "operationStratum",
            "sourceBinding",
            "terminalCounts",
        }
        and receipt.get("evidenceClass") == "physical-http-unadjudicated"
        and receipt.get("nativeEligible") is False
        and receipt.get("attemptDenominator")
        == {"observedAttempts": 1, "plannedAttempts": 1}
        and receipt.get("operationStratum")
        == {
            "observedAttempts": 1,
            "operationId": attempt["operationId"],
            "stratum": spec.stratum,
        }
        and receipt.get("terminalCounts") == terminal_counts
        and set(receipt.get("sourceBinding", {}))
        == {"preparationEvidenceSha256", "sourceAttemptIds"}
        and receipt.get("sourceBinding", {}).get("sourceAttemptIds")
        == [preflight_result.config.attempt_id]
        and receipt.get("sourceBinding", {}).get("preparationEvidenceSha256")
        == sha256(canonical_bytes([preparation])),
        "master cold operation receipt differs",
    )
    return value


# validate the actual target-side read-only semantic replay result
def validate_semantic_result(result, preflight_result, custody, lifecycle_id):
    require(
        isinstance(result, dict)
        and set(result)
        == {
            "contractVersion",
            "fixtureId",
            "lifecycleId",
            "nativeEligible",
            "officialTarget",
            "rawOutputSha256s",
            "resourceSequence",
            "sourceBindingSha256",
        }
        and result.get("contractVersion")
        == "weather-native-exclusive-http-raw-custody/v1"
        and result.get("fixtureId") == FIXTURE_ID
        and result.get("lifecycleId") == lifecycle_id
        and result.get("nativeEligible") is False
        and result.get("officialTarget") is None
        and result.get("sourceBindingSha256") == preflight_result.source_binding_sha256
        and result.get("rawOutputSha256s") == custody["rawOutputSha256s"],
        "target-side semantic resource replay differs",
    )
    authority = result.get("resourceSequence", {}).get("authority")
    require(
        isinstance(authority, dict)
        and authority.get("nativeEligible") is False
        and authority.get("promotable") is False,
        "target-side semantic resource replay is promotable",
    )
    return result


# validate one exact nonpromotable target-side pre-traffic projection
def validate_prestart_projection(result, preflight_result, raw_start, lifecycle_id):
    spec = preflight_result.attempt_spec
    raw_sha256 = sha256(raw_start)
    # raw start was recorder-custodied before this independent projection
    try:
        raw_value = json.loads(raw_start)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ControllerError("prestart raw start is invalid") from error
    endpoint_prefix = "api" if spec.operation_id.startswith("api.") else "web"
    api = result.get("api") if isinstance(result, dict) else None
    proof = result.get("prestartProof") if isinstance(result, dict) else None
    custody = result.get("custody") if isinstance(result, dict) else None
    authority = result.get("authority") if isinstance(result, dict) else None
    cleanup_identity = (
        result.get("cleanupIdentity") if isinstance(result, dict) else None
    )
    process_identity = (
        result.get("containerIdentities") if isinstance(result, dict) else None
    )
    observation = (
        result.get("prestartObservation") if isinstance(result, dict) else None
    )
    require(
        isinstance(result, dict)
        and set(result)
        == {
            "api",
            "attemptId",
            "authority",
            "cleanupIdentity",
            "containerIdentities",
            "contractVersion",
            "custody",
            "fixtureId",
            "lifecycleId",
            "prestartObservation",
            "prestartProof",
            "stratum",
        }
        and result.get("contractVersion")
        == "weather-native-exclusive-http-prestart-raw-projection/v1"
        and result.get("attemptId") == spec.attempt_id
        and result.get("fixtureId") == FIXTURE_ID
        and result.get("lifecycleId") == lifecycle_id
        and result.get("stratum") == spec.stratum
        and authority
        == {
            "nativeEligible": False,
            "officialTarget": None,
            "promotable": False,
            "reason": "prestart custody is not workload receipt authority",
        },
        "target prestart projection authority differs",
    )
    require(
        isinstance(api, dict)
        and set(api)
        == {
            "bridgeIpv4",
            "cleanupIdentitySha256",
            "endpointIdSha256",
            "networkIdSha256",
            "port",
            "processIdentitySha256",
            "readyAt",
            "startedAt",
        }
        and api.get("port") == spec.expected_remote_port
        and api.get("bridgeIpv4") == raw_value[f"{endpoint_prefix}InternalIPv4"]
        and api.get("endpointIdSha256")
        == sha256(raw_value[f"{endpoint_prefix}InternalNetworkEndpointId"].encode())
        and api.get("networkIdSha256") == sha256(raw_value["networkId"].encode())
        and all(
            SHA256_PATTERN.fullmatch(api.get(field, "")) is not None
            for field in (
                "cleanupIdentitySha256",
                "endpointIdSha256",
                "networkIdSha256",
                "processIdentitySha256",
            )
        )
        and isinstance(api.get("bridgeIpv4"), str)
        and javascript_milliseconds(api.get("startedAt"), "prestart process start")
        <= javascript_milliseconds(api.get("readyAt"), "prestart ready"),
        "target prestart API projection differs",
    )
    require(
        isinstance(proof, dict)
        and set(proof)
        == {
            "attemptId",
            "cleanupIdentitySha256",
            "completedAt",
            "contractVersion",
            "fixtureId",
            "openingPacketSha256",
            "processIdentitySha256",
            "profile",
            "rawStartSha256",
            "readyPacketSha256",
            "sliceRecordSha256",
            "sourceBindingSha256",
            "sourceReceiptSha256",
            "stratum",
            "webOrdinaryPagePrefetched",
            "webProductionMountsUsed",
            "webReadinessPaths",
        }
        and proof.get("contractVersion")
        == "weather-backend-native-exclusive-prestart-proof/v1"
        and proof.get("attemptId") == spec.attempt_id
        and proof.get("fixtureId") == FIXTURE_ID
        and proof.get("cleanupIdentitySha256") == api["cleanupIdentitySha256"]
        and proof.get("processIdentitySha256") == api["processIdentitySha256"]
        and proof.get("profile") == "api-web"
        and proof.get("rawStartSha256") == raw_sha256
        and proof.get("sourceBindingSha256") == preflight_result.source_binding_sha256
        and proof.get("sourceReceiptSha256")
        == preflight_result.config.live_receipt_sha256
        and proof.get("stratum") == spec.stratum
        and proof.get("webOrdinaryPagePrefetched") is False
        and proof.get("webProductionMountsUsed") is False
        and proof.get("webReadinessPaths") == ["/api/v1/health"]
        and all(
            SHA256_PATTERN.fullmatch(proof.get(field, "")) is not None
            for field in (
                "openingPacketSha256",
                "readyPacketSha256",
                "sliceRecordSha256",
            )
        )
        and javascript_milliseconds(
            proof.get("completedAt"), "prestart proof completion"
        )
        <= javascript_milliseconds(api["readyAt"], "prestart ready"),
        "target prestart proof differs",
    )
    expected_cleanup_identity = {
        field: raw_value[field]
        for field in (
            "fixtureId",
            "networkId",
            "apiContainerId",
            "postgresContainerId",
            "apiInternalNetworkEndpointId",
            "webContainerId",
            "webInternalNetworkEndpointId",
        )
    }
    require(
        isinstance(cleanup_identity, dict)
        and set(cleanup_identity)
        == {
            "apiContainerId",
            "apiInternalNetworkEndpointId",
            "fixtureId",
            "networkId",
            "postgresContainerId",
            "webContainerId",
            "webInternalNetworkEndpointId",
        }
        and cleanup_identity == expected_cleanup_identity
        and cleanup_identity.get("fixtureId") == FIXTURE_ID
        and sha256(
            json.dumps(cleanup_identity, sort_keys=True, separators=(",", ":")).encode()
        )
        == api["cleanupIdentitySha256"],
        "target prestart cleanup identity differs",
    )
    roles = (
        process_identity.get("roles") if isinstance(process_identity, dict) else None
    )
    expected_roles = {
        "api": (
            raw_value["apiContainerId"],
            raw_value["apiContainerName"],
            raw_value["serverImageId"],
        ),
        "postgres": (
            raw_value["postgresContainerId"],
            raw_value["postgresContainerName"],
            raw_value["postgresImageId"],
        ),
        "web": (
            raw_value["webContainerId"],
            raw_value["webContainerName"],
            raw_value["webImageId"],
        ),
    }
    require(
        isinstance(process_identity, dict)
        and set(process_identity)
        == {
            "contractVersion",
            "fixtureId",
            "lifecycleId",
            "prestartObservationSha256",
            "roles",
        }
        and process_identity.get("contractVersion")
        == "weather-native-exclusive-http-process-identity/v1"
        and process_identity.get("fixtureId") == FIXTURE_ID
        and process_identity.get("lifecycleId") == lifecycle_id
        and isinstance(roles, dict)
        and set(roles) == {"api", "postgres", "web"}
        and all(
            isinstance(role, dict)
            and set(role)
            == {
                "binding",
                "containerId",
                "imageId",
                "name",
                "pid",
                "running",
                "startedAt",
            }
            and isinstance(role["binding"], dict)
            and isinstance(role["containerId"], str)
            and isinstance(role["imageId"], str)
            and isinstance(role["name"], str)
            and type(role["pid"]) is int
            and role["pid"] > 0
            and role["running"] is True
            and javascript_milliseconds(role["startedAt"], "prestart container start")
            is not None
            for role in roles.values()
        )
        and all(
            roles[name]["containerId"] == identity[0]
            and roles[name]["name"] == identity[1]
            and roles[name]["imageId"] == identity[2]
            for name, identity in expected_roles.items()
        )
        and sha256(canonical_bytes(process_identity)) == api["processIdentitySha256"],
        "target prestart process identity differs",
    )
    require(
        isinstance(observation, dict)
        and set(observation)
        == {
            "closedAt",
            "contractVersion",
            "openedAt",
            "phase",
            "sliceRecordSha256",
            "waveSha256",
        }
        and observation.get("contractVersion")
        == "weather-native-exclusive-http-prestart-observation/v1"
        and observation.get("phase") == "workload"
        and observation.get("sliceRecordSha256") == proof["sliceRecordSha256"]
        and observation.get("waveSha256")
        == process_identity["prestartObservationSha256"]
        and SHA256_PATTERN.fullmatch(observation.get("waveSha256", "")) is not None
        and javascript_milliseconds(
            observation.get("openedAt"), "prestart observation open"
        )
        <= javascript_milliseconds(
            observation.get("closedAt"), "prestart observation close"
        ),
        "target prestart observation differs",
    )
    require(
        isinstance(custody, dict)
        and set(custody)
        == {
            "handoffSha256",
            "journalSha256",
            "openingPacketSha256",
            "readyPacketSha256",
            "sliceRecordSha256",
            "sourceBindingSha256",
        }
        and custody.get("handoffSha256") == raw_sha256
        and custody.get("openingPacketSha256") == proof["openingPacketSha256"]
        and custody.get("readyPacketSha256") == proof["readyPacketSha256"]
        and custody.get("sliceRecordSha256") == proof["sliceRecordSha256"]
        and custody.get("sourceBindingSha256") == preflight_result.source_binding_sha256
        and SHA256_PATTERN.fullmatch(custody.get("journalSha256", "")) is not None,
        "target prestart custody differs",
    )
    return {
        "api": api,
        "attemptId": spec.attempt_id,
        "fixtureId": FIXTURE_ID,
        "prestartProof": proof,
        "sourceReceiptSha256": preflight_result.config.live_receipt_sha256,
        "type": "prepared",
    }


# calculate one positive remainder inside the shared 30-second attempt deadline
def remaining_attempt_seconds(deadline, monotonic, minimum=1):
    remaining = deadline - monotonic()
    require(
        remaining > minimum,
        "non-database 30-second attempt deadline was exceeded",
    )
    return min(remaining, 30.0)


# drive exactly one request and one cleanup with no response retry
def obtain_cold_proof(preflight_result, actions, evidence_root):
    status = "completed"
    return_code = None
    stdout = b""
    stderr = b""
    failure = None
    # retain all exact command outputs before interpreting them
    try:
        result = actions.cold_proof()
        return_code = result.returncode
        stdout = result.stdout
        stderr = result.stderr
    except subprocess.TimeoutExpired as error:
        status = "timeout"
        stdout = error.stdout or b""
        stderr = error.stderr or b""
        failure = error
    except (OSError, subprocess.SubprocessError) as error:
        status = "invocation-error"
        failure = error
    require(
        type(stdout) is bytes and type(stderr) is bytes,
        "cold proof output bytes differ",
    )
    create_once(evidence_root / "cold-proof.stdout", stdout)
    create_once(evidence_root / "cold-proof.stderr", stderr)
    write_json(
        evidence_root / "cold-proof-command.json",
        {
            "contractVersion": "weather-native-fresh-cold-proof-command/v1",
            "returnCode": return_code,
            "status": status,
            "stderrBytes": len(stderr),
            "stderrSha256": sha256(stderr),
            "stdoutBytes": len(stdout),
            "stdoutSha256": sha256(stdout),
        },
    )
    # surface invocation failures only after durable exact output custody
    if failure is not None:
        raise ControllerError(f"cold proof command {status}") from failure
    require(
        return_code == 0 and stderr == b"" and 0 < len(stdout) <= MAX_HOST_OUTPUT_BYTES,
        "cold proof command failed",
    )
    # parse the proof before starting the client
    try:
        proof = json.loads(stdout)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ControllerError("cold proof output is invalid") from error
    require(
        canonical_bytes(proof) == stdout
        and proof.get("contractVersion") == "weather-page-d-loop-cold-proof/v1"
        and proof.get("target", {}).get("volumeName") == TARGET_VOLUME
        and proof.get("inner", {}).get("totalResidentAfter") == 0
        and proof.get("outer", {}).get("totalResidentAfter") == 0,
        "cold proof does not establish exact slot-01 dual-layer coldness",
    )
    require(
        proof.get("storageIdentity", {}).get("volumeNames")
        == [VOLUME_PREFIX + f"slot-{ordinal:02d}" for ordinal in range(1, 6)]
        and parse_utc(proof.get("startedAt"), "cold proof start")
        <= parse_utc(proof.get("completedAt"), "cold proof completion"),
        "cold proof physical source or chronology differs",
    )
    return proof, stdout


# drive exactly one request and one cleanup with no response retry
def drive_protocol(
    preflight_result,
    transport,
    actions,
    capture,
    read_complete,
    proof,
    proof_raw,
    post_cleanup,
    claim_fixture,
    semantic_verify,
    lifecycle_state,
    prestart_verify=None,
    monotonic=time.monotonic,
):
    spec = preflight_result.attempt_spec
    start_packet = {
        "attemptId": preflight_result.config.attempt_id,
        "fixtureId": FIXTURE_ID,
        "knownHostsFile": actions.remote_dir + "/known_hosts",
        "sourceReceiptSha256": preflight_result.config.live_receipt_sha256,
        "type": "start",
    }
    # preserve the reviewed DB start packet and select the exact alternate proof kind
    if spec.proof_kind == "db-os-d-loop":
        start_packet.update(
            {
                "coldProofBase64": base64.b64encode(proof_raw).decode(),
                "coldProofSha256": sha256(proof_raw),
            }
        )
    else:
        require(
            proof is None and proof_raw is None, "non-database D-loop proof differs"
        )
        start_packet["preparationKind"] = spec.stratum
    attempt_deadline = (
        monotonic() + 30 if spec.proof_kind == "exclusive-prestart" else None
    )
    transport.send(start_packet, timeout=25)
    request = transport.receive(25)
    require(
        request == {"type": "prepare", "attemptId": preflight_result.config.attempt_id},
        "master client did not request the exact fixture preparation",
    )
    # refuse even the ownership mutation after the shared attempt deadline
    if attempt_deadline is not None:
        claim_fixture(remaining_attempt_seconds(attempt_deadline, monotonic, 0.05))
    else:
        claim_fixture()
    lifecycle_state["claimed"] = True
    # expose protocol exit state while final ownership cleanup remains centralized
    try:
        start_callback = actions.start_fixture
        # keep fixture allocation and target projection inside the evaluator deadline
        if attempt_deadline is not None:
            start_callback = lambda: actions.start_fixture(
                remaining_attempt_seconds(attempt_deadline, monotonic)
            )
        start_record = capture("start", start_callback)
        start_value, start_raw = captured_raw(start_record, "start")
        db_prepared, lifecycle_id = validate_start_output(
            start_value, start_raw, preflight_result
        )
        prepared = db_prepared
        # replace all locally projected fields with the pinned target prestart projection
        if attempt_deadline is not None:
            require(callable(prestart_verify), "prestart verifier is unavailable")
            prepared, _ = prestart_verify(
                start_raw,
                lifecycle_id,
                remaining_attempt_seconds(attempt_deadline, monotonic),
            )
        send_timeout = (
            min(5, remaining_attempt_seconds(attempt_deadline, monotonic, 0.05))
            if attempt_deadline is not None
            else 5
        )
        transport.send(prepared, timeout=send_timeout)
        # cleanup has the JS client's separate 120-second custody deadline
        cleanup_timeout = 120 if attempt_deadline is not None else 40
        request = transport.receive(cleanup_timeout)
        require(
            request
            == {
                "type": "cleanup",
                "attemptId": preflight_result.config.attempt_id,
                "fixtureId": FIXTURE_ID,
                "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
            },
            "master client cleanup request differs",
        )
        lifecycle_state["cleanupAttempted"] = True
        stop_record = capture("stop", actions.guarded_fixture_cleanup)
        stop_value, _ = captured_raw(stop_record, "stop")
        stopped_at = validate_stop_output(stop_value)
        lifecycle_state["cleanupAcknowledged"] = True
        cleaned = {
            "type": "cleaned",
            "attemptId": preflight_result.config.attempt_id,
            "fixtureId": FIXTURE_ID,
            "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
            "stoppedAt": stopped_at,
        }
        post_cleanup()
        transport.send(cleaned, timeout=5)
        terminal = validate_terminal(
            transport.receive(25),
            preflight_result,
            proof,
            proof_raw,
            prepared,
            cleaned,
            actions.known_hosts_sha256,
        )
        custody = read_complete()
        require(
            isinstance(custody, dict)
            and set(custody)
            == {
                "contractVersion",
                "nativeEligible",
                "officialTarget",
                "rawOutputSha256s",
                "rawOutputs",
            }
            and custody.get("contractVersion")
            == "weather-native-benchmark-client-raw-custody/v1"
            and custody.get("nativeEligible") is False
            and custody.get("officialTarget") is None
            and isinstance(custody.get("rawOutputs"), list)
            and len(custody["rawOutputs"]) == 2
            and all(type(raw) is bytes for raw in custody["rawOutputs"])
            and isinstance(custody.get("rawOutputSha256s"), list)
            and custody["rawOutputSha256s"]
            == [sha256(raw) for raw in custody["rawOutputs"]],
            "raw controller start-stop custody is incomplete",
        )
        semantic_run = semantic_verify(
            custody["rawOutputs"], custody["rawOutputSha256s"], lifecycle_id
        )
        require(
            semantic_run.returncode == 0
            and semantic_run.stderr == b""
            and 0 < len(semantic_run.stdout) <= MAX_HOST_OUTPUT_BYTES,
            "target-side semantic resource replay failed",
        )
        # parse only the target producer's bounded result
        try:
            semantic_value = json.loads(semantic_run.stdout)
        except (UnicodeDecodeError, ValueError, RecursionError) as error:
            raise ControllerError(
                "target-side semantic resource replay is invalid"
            ) from error
        require(
            canonical_bytes(semantic_value) == semantic_run.stdout,
            "target-side semantic resource replay encoding differs",
        )
        semantic = validate_semantic_result(
            semantic_value, preflight_result, custody, lifecycle_id
        )
        return proof, terminal, custody, semantic
    finally:
        lifecycle_state["protocolExited"] = True


# seal one evidence directory after acknowledged cleanup
def seal_evidence(root):
    budget = validate_controller_evidence_budget(root)
    rows = []
    seal_size = 0
    # bind every final evidence member by relative name
    for record in budget["memberRecords"]:
        relative = Path(record[1])
        # avoid self-reference when resealing is refused
        if relative == Path("SHA256SUMS"):
            continue
        path = root / relative
        opening = path.lstat()
        require(
            (
                opening.st_dev,
                opening.st_ino,
                opening.st_mode,
                opening.st_nlink,
                opening.st_size,
                opening.st_mtime_ns,
                opening.st_ctime_ns,
            )
            == record[2:],
            "controller seal member changed after admission",
        )
        category = controller_evidence_category(relative)
        maximum = {
            "direct": MAX_DIRECT_CONTROLLER_EVIDENCE_BYTES,
            "master-stderr": MAX_MASTER_CLIENT_STDERR_BYTES,
            "raw-recorder": MAX_RAW_RECORDER_EVIDENCE_BYTES,
            "seal": MAX_SEAL_EVIDENCE_BYTES,
            "terminal": MAX_TERMINAL_EVIDENCE_BYTES,
            "transport": MAX_TRANSPORT_EVIDENCE_BYTES,
        }[category]
        raw = read_regular(path, maximum, "controller seal member")
        closing = path.lstat()
        require(
            (
                closing.st_dev,
                closing.st_ino,
                closing.st_mode,
                closing.st_nlink,
                closing.st_size,
                closing.st_mtime_ns,
                closing.st_ctime_ns,
            )
            == record[2:],
            "controller seal member changed after read",
        )
        row = f"{sha256(raw)}  {relative.as_posix()}\n"
        seal_size += len(row)
        require(
            seal_size <= MAX_SEAL_EVIDENCE_BYTES,
            "controller evidence seal exceeds its bound",
        )
        rows.append(row)
    seal = "".join(rows).encode()
    create_once(root / "SHA256SUMS", seal)
    validate_controller_evidence_budget(root)


# retain one final exact cleanup command before interpreting its acknowledgement
def obtain_cleanup_command(callback, evidence_root, label):
    status = "completed"
    return_code = None
    stdout = b""
    stderr = b""
    failure = None
    # preserve partial output if the owned cleanup command times out
    try:
        result = callback()
        return_code = result.returncode
        stdout = result.stdout
        stderr = result.stderr
    except subprocess.TimeoutExpired as error:
        status = "timeout"
        stdout = error.stdout or b""
        stderr = error.stderr or b""
        failure = error
    except (OSError, subprocess.SubprocessError) as error:
        status = "invocation-error"
        failure = error
    require(
        type(stdout) is bytes and type(stderr) is bytes,
        f"{label} cleanup output bytes differ",
    )
    create_once(evidence_root / f"{label}.stdout", stdout)
    create_once(evidence_root / f"{label}.stderr", stderr)
    write_json(
        evidence_root / f"{label}-command.json",
        {
            "contractVersion": "weather-native-fresh-cold-cleanup-command/v1",
            "returnCode": return_code,
            "status": status,
            "stderrBytes": len(stderr),
            "stderrSha256": sha256(stderr),
            "stdoutBytes": len(stdout),
            "stdoutSha256": sha256(stdout),
        },
    )
    # raise only after create-once custody of every available output byte
    if failure is not None:
        raise ControllerError(f"{label} cleanup command {status}") from failure
    return result


# retain one pre-allocation ownership claim before admitting any remote mutation
def obtain_owner_claim(callback, evidence_root, label, expected_stdout, claim_state):
    status = "completed"
    return_code = None
    stdout = b""
    stderr = b""
    failure = None
    # preserve partial output from a failed create-once ownership claim
    try:
        result = callback()
        return_code = result.returncode
        stdout = result.stdout
        stderr = result.stderr
    except subprocess.TimeoutExpired as error:
        status = "timeout"
        stdout = error.stdout or b""
        stderr = error.stderr or b""
        failure = error
    except (OSError, subprocess.SubprocessError) as error:
        status = "invocation-error"
        failure = error
    require(
        type(stdout) is bytes and type(stderr) is bytes,
        f"{label} owner claim output bytes differ",
    )
    create_once(evidence_root / f"{label}.stdout", stdout)
    create_once(evidence_root / f"{label}.stderr", stderr)
    write_json(
        evidence_root / f"{label}-command.json",
        {
            "contractVersion": "weather-native-fresh-cold-owner-claim-command/v1",
            "returnCode": return_code,
            "status": status,
            "stderrBytes": len(stderr),
            "stderrSha256": sha256(stderr),
            "stdoutBytes": len(stdout),
            "stdoutSha256": sha256(stdout),
        },
    )
    claim_state["claimed"] = return_code == 0
    # reject only after retaining the exact create-once command outputs
    if failure is not None:
        raise ControllerError(f"{label} owner claim command {status}") from failure
    require(
        return_code == 0 and stderr == b"" and stdout == expected_stdout,
        f"{label} owner claim was not acknowledged",
    )
    return result


# retain the target-side semantic verifier result before any parsing
def obtain_semantic_verifier(
    actions, evidence_root, raw_outputs, raw_sha256s, lifecycle_id
):
    status = "completed"
    return_code = None
    stdout = b""
    stderr = b""
    failure = None
    # retain partial target verifier output on timeout or invocation error
    try:
        result = actions.verify_raw_semantics(raw_outputs, raw_sha256s, lifecycle_id)
        return_code = result.returncode
        stdout = result.stdout
        stderr = result.stderr
    except subprocess.TimeoutExpired as error:
        status = "timeout"
        stdout = error.stdout or b""
        stderr = error.stderr or b""
        failure = error
    except (OSError, subprocess.SubprocessError) as error:
        status = "invocation-error"
        failure = error
    except Exception as error:  # noqa: BLE001 - retain verifier failure custody
        status = "invocation-error"
        failure = error
    require(
        type(stdout) is bytes and type(stderr) is bytes,
        "semantic verifier output bytes differ",
    )
    create_once(evidence_root / "semantic-verifier.stdout", stdout)
    create_once(evidence_root / "semantic-verifier.stderr", stderr)
    write_json(
        evidence_root / "semantic-verifier-command.json",
        {
            "contractVersion": "weather-native-fresh-cold-semantic-verifier-command/v1",
            "returnCode": return_code,
            "status": status,
            "stderrBytes": len(stderr),
            "stderrSha256": sha256(stderr),
            "stdoutBytes": len(stdout),
            "stdoutSha256": sha256(stdout),
        },
    )
    # surface verifier failure only after its exact raw command custody
    if failure is not None:
        raise ControllerError(f"semantic verifier command {status}") from failure
    return subprocess.CompletedProcess([], return_code, stdout, stderr)


# retain one target prestart projection before parsing any returned bytes
def obtain_prestart_verifier(
    actions,
    evidence_root,
    preflight_result,
    raw_start,
    lifecycle_id,
    timeout,
):
    status = "completed"
    return_code = None
    stdout = b""
    stderr = b""
    failure = None
    # retain partial target projection output on every invocation failure
    try:
        result = actions.verify_prestart(
            raw_start, sha256(raw_start), lifecycle_id, timeout
        )
        return_code = result.returncode
        stdout = result.stdout
        stderr = result.stderr
    except subprocess.TimeoutExpired as error:
        status = "timeout"
        stdout = error.stdout or b""
        stderr = error.stderr or b""
        failure = error
    except Exception as error:  # noqa: BLE001 - retain projection failure custody
        status = "invocation-error"
        failure = error
    require(
        type(stdout) is bytes and type(stderr) is bytes,
        "prestart verifier output bytes differ",
    )
    create_once(evidence_root / "prestart-verifier.stdout", stdout)
    create_once(evidence_root / "prestart-verifier.stderr", stderr)
    write_json(
        evidence_root / "prestart-verifier-command.json",
        {
            "contractVersion": "weather-native-fresh-cold-prestart-verifier-command/v1",
            "returnCode": return_code,
            "status": status,
            "stderrBytes": len(stderr),
            "stderrSha256": sha256(stderr),
            "stdoutBytes": len(stdout),
            "stdoutSha256": sha256(stdout),
        },
    )
    # reject only after exact create-once command custody
    if failure is not None:
        raise ControllerError(f"prestart verifier command {status}") from failure
    require(
        return_code == 0 and stderr == b"" and 0 < len(stdout) <= MAX_HOST_OUTPUT_BYTES,
        "prestart verifier command failed",
    )
    # parse only the separately retained projection bytes
    try:
        value = json.loads(stdout)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ControllerError("prestart verifier output is invalid") from error
    require(
        canonical_bytes(value) == stdout,
        "prestart verifier output encoding differs",
    )
    projection = validate_prestart_projection(
        value, preflight_result, raw_start, lifecycle_id
    )
    write_json(evidence_root / "prestart-projection.json", value)
    return projection, value


# perform at most one ownership-guarded fixture cleanup for the claimed lifecycle
def finalize_fixture_owner(actions, evidence_root, lifecycle_state):
    # preserve a completed or already attempted stop without any cleanup retry
    if not lifecycle_state["claimed"] or lifecycle_state["cleanupAttempted"]:
        return lifecycle_state["cleanupAcknowledged"]
    lifecycle_state["cleanupAttempted"] = True
    result = obtain_cleanup_command(
        actions.guarded_fixture_cleanup,
        evidence_root,
        "fixture-guarded-cleanup",
    )
    require(
        result.returncode == 0 and result.stderr == b"",
        "guarded fixture cleanup was not acknowledged",
    )
    lifecycle_state["cleanupAcknowledged"] = True
    return True


# hold the exact heavy-work lock across all controller preflight and cleanup
def execute(
    config,
    context,
    *,
    action_factory=RemoteActions,
    transport_class=None,
    custody_module=None,
    lock_factory=resource_heavy_lock,
):
    with lock_factory(context) as lock_identity:
        return execute_locked(
            config,
            context,
            lock_identity,
            action_factory=action_factory,
            transport_class=transport_class,
            custody_module=custody_module,
        )


# validate one phase-owned v2 grant before allocating its attempt evidence root
def validate_phase_owned_grant(admitted, phase_grant):
    config = admitted.config
    context = admitted.context
    require(
        admitted.phase_owned
        and type(phase_grant) is bytes
        and config.phase_root is not None
        and context.phase_plan_sha256 is not None,
        "phase-owned grant is unavailable for this admission",
    )
    ordinal = ALL_COLD_ATTEMPTS.index(config.attempt_id) + 1
    phase_root = config.phase_root
    directories = {
        "attempts": phase_root / "attempts",
        "grants": phase_root / "grants",
        "live-receipts": phase_root / "live-receipts",
        "receipts": phase_root / "receipts",
    }
    # pin every outer-owned namespace before reading its authority files
    for label, path in directories.items():
        metadata = path.lstat()
        require(
            stat.S_ISDIR(metadata.st_mode)
            and stat.S_IMODE(metadata.st_mode) == 0o700
            and metadata.st_uid == os.geteuid()
            and metadata.st_gid == os.getegid()
            and path.resolve(strict=True) == path,
            f"phase-owned {label} directory differs",
        )
    require(
        config.evidence_root.parent == directories["attempts"]
        and config.evidence_root.name
        == f"attempt-{ordinal:04d}-{admitted.attempt_spec.stratum}"
        and config.live_receipt == directories["live-receipts"] / f"{ordinal:04d}.json",
        "phase-owned attempt or live receipt path differs",
    )
    plan, plan_raw = read_json(
        phase_root / "phase-plan.json", MAX_JSON_BYTES, "phase-owned plan"
    )
    attempts = plan.get("attempts")
    sources = plan.get("sources")
    require(
        canonical_bytes(plan) == plan_raw
        and sha256(plan_raw) == context.phase_plan_sha256
        and plan.get("contractVersion") == PHASE_OWNED_PLAN_VERSION
        and plan.get("fixtureId") == FIXTURE_ID
        and plan.get("phaseGate") == PHASE_OWNED_GATE
        and plan.get("concurrency") == 1
        and plan.get("interAttemptDelayMs") == 500
        and plan.get("maximumEvidenceBytes") == MAXIMUM_PHASE_EVIDENCE_BYTES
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
        and set(sources) == PHASE_OWNED_SOURCE_KEYS
        and all(
            isinstance(value, str) and SHA256_PATTERN.fullmatch(value) is not None
            for value in sources.values()
        )
        and sources["controllerSha256"] == admitted.controller_sha256
        and sources["liveCollectorSha256"] == context.live_collector_sha256
        and sources["masterSourceBundleSha256"] == context.master_source_bundle_sha256
        and sources["masterSourceReceiptSha256"] == context.master_source_receipt_sha256
        and sources["priorStartSha256"] == context.prior_start_sha256
        and sources["rawCustodySha256"] == context.raw_custody_sha256
        and sources["stageBundleSha256"] == context.stage_bundle_sha256
        and sources["stageManifestSha256"] == context.stage_manifest_sha256
        and sources["stageReceiptSha256"] == config.stage_receipt_sha256
        and sources["transportSha256"] == context.transport_sha256
        and sources["warmPlanSha256"] == context.warm_plan_sha256
        and isinstance(attempts, list)
        and len(attempts) == len(ALL_COLD_ATTEMPTS),
        "phase-owned independent plan differs",
    )
    # bind the full plan order and every proof strategy before selecting one row
    for planned_ordinal, (row, attempt_id) in enumerate(
        zip(attempts, ALL_COLD_ATTEMPTS, strict=True), start=1
    ):
        spec = cold_attempt_spec(attempt_id)
        require(
            row
            == {
                "attemptId": attempt_id,
                "attemptRowSha256": row.get("attemptRowSha256"),
                "ordinal": planned_ordinal,
                "proofKind": spec.proof_kind,
                "stratum": spec.stratum,
            }
            and SHA256_PATTERN.fullmatch(row["attemptRowSha256"] or "") is not None,
            "phase-owned plan attempt order differs",
        )
    selected_row = attempts[ordinal - 1]
    previous_path = directories["receipts"] / f"{ordinal - 1:04d}.json"
    previous_raw = read_regular(
        previous_path, MAX_JSON_BYTES, "phase-owned previous receipt"
    )
    retained_grant = read_regular(
        directories["grants"] / f"{ordinal:04d}.json",
        MAX_JSON_BYTES,
        "phase-owned outer grant",
    )
    retained_live = read_regular(
        config.live_receipt, MAX_JSON_BYTES, "phase-owned retained live receipt"
    )
    # decode only after the exact outer grant bytes are independently retained
    try:
        grant = json.loads(retained_grant)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ControllerError("phase-owned outer grant is invalid") from error
    require(
        retained_grant == phase_grant
        and canonical_bytes(grant) == retained_grant
        and grant
        == {
            "attemptId": config.attempt_id,
            "attemptRowSha256": context.attempt_row_sha256,
            "contractVersion": PHASE_OWNED_GRANT_VERSION,
            "fixtureId": FIXTURE_ID,
            "liveReceiptSha256": config.live_receipt_sha256,
            "nativeEligible": False,
            "officialTarget": None,
            "ordinal": ordinal,
            "phaseGate": PHASE_OWNED_GATE,
            "phasePlanSha256": context.phase_plan_sha256,
            "previousReceiptSha256": sha256(previous_raw),
            "proofKind": admitted.attempt_spec.proof_kind,
            "sourceBindingSha256": admitted.source_binding_sha256,
            "stratum": admitted.attempt_spec.stratum,
        }
        and selected_row["attemptRowSha256"] == context.attempt_row_sha256
        and sha256(retained_live) == config.live_receipt_sha256
        and retained_live == admitted.live_receipt_raw,
        "phase-owned outer grant authority differs",
    )
    return retained_grant


# execute one controller lifecycle while its exact resource lock remains held
def execute_locked(
    config,
    context,
    lock_identity,
    *,
    action_factory,
    transport_class,
    custody_module,
):
    admitted = preflight(config, context)
    return execute_admitted_locked(
        admitted,
        lock_identity,
        None,
        action_factory=action_factory,
        transport_class=transport_class,
        custody_module=custody_module,
    )


# execute one already admitted lifecycle without acquiring or nesting its outer lock
def execute_admitted_locked(
    admitted,
    lock_identity,
    phase_grant,
    *,
    action_factory,
    transport_class,
    custody_module,
):
    config = admitted.config
    context = admitted.context
    validated_phase_grant = None
    # reject every caller-supplied grant outside an exact outer-owned admission
    if admitted.phase_owned:
        validated_phase_grant = validate_phase_owned_grant(admitted, phase_grant)
    else:
        require(
            phase_grant is None,
            "standalone admission cannot accept an outer phase grant",
        )
    config.evidence_root.mkdir(mode=0o700)
    evidence_root = config.evidence_root
    write_json(
        evidence_root / "preflight.json",
        {
            "contractVersion": "weather-native-fresh-cold-preflight/v1",
            "attemptId": config.attempt_id,
            "captureId": config.capture_id,
            "controllerSha256": admitted.controller_sha256,
            "fixtureId": FIXTURE_ID,
            "liveReceiptSha256": config.live_receipt_sha256,
            "resourceHeavyLock": lock_identity,
            "masterSourceBundleSha256": admitted.master_source_bundle_sha256,
            "masterSourceReceiptSha256": admitted.master_source_receipt_sha256,
            "nativeEligible": False,
            "officialTarget": None,
            "sourceBindingSha256": admitted.source_binding_sha256,
            "stageBundleSha256": context.stage_bundle_sha256,
            "stageManifestSha256": context.stage_manifest_sha256,
            "stageReceiptSha256": config.stage_receipt_sha256,
            "transportSha256": admitted.transport_sha256,
            "rawCustodySha256": admitted.raw_custody_sha256,
            "warmPlanSha256": context.warm_plan_sha256,
            "warmTerminal": admitted.warm_terminal,
        },
    )
    write_json(
        evidence_root / "master-source-receipt.json", admitted.master_source_receipt
    )
    write_json(evidence_root / "source-binding.json", admitted.source_binding)
    # retain the exact non-DB phase admission without changing the DB evidence schema
    if admitted.phase_plan is not None:
        write_json(evidence_root / "phase-plan.json", admitted.phase_plan)
        write_json(evidence_root / "phase-prefix-input.json", admitted.phase_prefix)
        write_json(
            evidence_root / "phase-admission.json",
            {
                "attemptId": admitted.config.attempt_id,
                "contractVersion": "weather-native-fresh-cold-phase-admission/v1",
                "nativeEligible": False,
                "officialTarget": None,
                "phasePlanSha256": admitted.context.phase_plan_sha256,
                "phasePrefixSha256": admitted.phase_prefix_sha256,
                "proofKind": admitted.attempt_spec.proof_kind,
                "stratum": admitted.attempt_spec.stratum,
            },
        )
        write_json(
            evidence_root / "phase-grant.json",
            {
                "attemptId": admitted.config.attempt_id,
                "contractVersion": "weather-native-fresh-cold-phase-grant/v1",
                "grantedAt": utc_now(),
                "nativeEligible": False,
                "officialTarget": None,
                "ordinal": len(admitted.phase_prefix["completedAttemptIds"]) + 1,
                "phasePlanSha256": admitted.context.phase_plan_sha256,
                "phasePrefixSha256": admitted.phase_prefix_sha256,
                "scope": "single-attempt-prefix-only",
            },
        )
    # retain the outer v2 grant byte for byte before any workload-side construction
    if validated_phase_grant is not None:
        create_once(evidence_root / "phase-grant.json", validated_phase_grant)
    actions = action_factory(admitted, evidence_root)
    selected_transport = transport_class
    # load the reviewed transport only after all preflight checks
    if selected_transport is None:
        module = load_module(
            context.repository
            / "scripts"
            / "native-benchmark-cold-controller-transport.py",
            "native_benchmark_cold_controller_transport",
            admitted.transport_sha256,
        )
        selected_transport = module.ColdControllerTransport
    selected_custody = custody_module
    # load the raw recorder only after all preflight checks
    if selected_custody is None:
        selected_custody = load_module(
            context.repository / "scripts" / "native-benchmark-client-raw-custody.py",
            "native_benchmark_client_raw_custody",
            admitted.raw_custody_sha256,
        )
    recheck_master_sources(admitted)
    pins = known_host_pins(config.known_hosts_file)
    actions.known_hosts_sha256 = sha256(pins)
    bundle, member_sha256s = transport_bundle(admitted, pins, actions.master_owner_raw)
    actions.master_member_sha256s = member_sha256s
    write_json(
        evidence_root / "master-transport.json",
        {
            "bytes": len(bundle),
            "knownHostsSha256": sha256(pins),
            "sourceBundleSha256": admitted.master_source_bundle_sha256,
            "transportBundleSha256": sha256(bundle),
        },
    )
    process = None
    cleanup_master_complete = False
    proof_cleanup_complete = False
    fixture_cleanup_complete = False
    master_state = {"claimed": False, "cleanupAttempted": False}
    proof_state = {"claimed": False, "cleanupAttempted": False}
    lifecycle_state = {
        "claimed": False,
        "cleanupAttempted": False,
        "cleanupAcknowledged": False,
        "protocolExited": False,
    }
    terminal = None
    reason = None
    caught_error = None
    cleanup_error = None
    proof_raw = None
    # retain remote artifacts on failure and clean only after complete custody
    try:
        obtain_owner_claim(
            actions.claim_master,
            evidence_root,
            "master-owner-claim",
            b"master-owner-claimed\n",
            master_state,
        )
        obtain_master_stage(
            actions,
            bundle,
            evidence_root,
            admitted.master_source_bundle_sha256,
        )
        physical_guard(admitted, actions, evidence_root, "pre-proof")
        master_physical_guard(actions, evidence_root)
        proof = None
        # run the physical D-loop proof only for the established DB strategy
        if admitted.attempt_spec.proof_kind == "db-os-d-loop":
            obtain_owner_claim(
                actions.claim_proof,
                evidence_root,
                "proof-owner-claim",
                b"proof-owner-claimed\n",
                proof_state,
            )
            proof, proof_raw = obtain_cold_proof(admitted, actions, evidence_root)
        raw_root = evidence_root / "raw-controller"
        transport_root = evidence_root / "transport"
        raw_root.mkdir(mode=0o700)
        transport_root.mkdir(mode=0o700)
        identity = {
            "captureId": config.capture_id,
            "fixtureId": FIXTURE_ID,
            "sourceBindingSha256": admitted.source_binding_sha256,
            "clientReceiptSha256": admitted.master_source_receipt_sha256,
            "controllerSha256": admitted.controller_sha256,
        }
        stderr_path = evidence_root / "master-client.stderr"
        with stderr_path.open("xb") as stderr_handle:
            process = launch_master(actions, stderr_handle)
            with selected_transport(process, transport_root) as transport:
                capture = lambda phase, callback: (
                    selected_custody.record_controller_output(
                        raw_root, identity, phase, callback
                    )
                )
                read_complete = lambda: (
                    selected_custody.read_completed_controller_outputs(
                        raw_root, identity
                    )
                )
                proof, terminal, custody, semantic = drive_protocol(
                    admitted,
                    transport,
                    actions,
                    capture,
                    read_complete,
                    proof,
                    proof_raw,
                    lambda: physical_guard(
                        admitted, actions, evidence_root, "post-cleanup"
                    ),
                    lambda timeout=30: obtain_owner_claim(
                        lambda: actions.claim_fixture(timeout),
                        evidence_root,
                        "fixture-owner-claim",
                        b"fixture-owner-claimed\n",
                        lifecycle_state,
                    ),
                    lambda outputs, digests, lifecycle: obtain_semantic_verifier(
                        actions,
                        evidence_root,
                        outputs,
                        digests,
                        lifecycle,
                    ),
                    lifecycle_state,
                    lambda raw, lifecycle, timeout: obtain_prestart_verifier(
                        actions,
                        evidence_root,
                        admitted,
                        raw,
                        lifecycle,
                        timeout,
                    ),
                )
        require(process.wait(timeout=20) == 0, "master client exit differs")
        require(stderr_path.stat().st_size == 0, "master client stderr is not empty")
        fixture_cleanup_complete = lifecycle_state["cleanupAcknowledged"]
        require(
            fixture_cleanup_complete,
            "fixture owner cleanup was not acknowledged",
        )
        # retain the DB proof only when the selected strategy actually used it
        if proof is not None:
            write_json(evidence_root / "cold-proof.json", proof)
        write_json(evidence_root / "terminal-result.json", terminal)
        write_json(evidence_root / "semantic-resource-proof.json", semantic)
        write_json(
            evidence_root / "raw-custody-summary.json",
            {
                "contractVersion": custody["contractVersion"],
                "nativeEligible": False,
                "officialTarget": None,
                "rawOutputSha256s": custody["rawOutputSha256s"],
                "semanticResourceGate": "complete-target-read-only-validate-exclusive-http-raw-outputs",
            },
        )
        # advance only the exact independently admitted non-DB phase prefix
        if admitted.phase_prefix is not None:
            write_json(
                evidence_root / "phase-receipt.json",
                build_phase_receipt(admitted, terminal),
            )
    except Exception as error:  # noqa: BLE001 - preserve terminal custody
        reason = f"{type(error).__name__}: {error}"
        caught_error = error
    finally:
        # stop only the exact owned client process
        if process is not None and process.poll() is None:
            process.terminate()
            # bound the owned process shutdown
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        cleanup_failures = []
        # recheck all locally executed source bytes on success and failure
        try:
            recheck_support_sources(admitted)
            recheck_master_sources(admitted)
        except Exception as error:  # noqa: BLE001 - retain source drift failure
            cleanup_failures.append(error)
        # run one guarded fixture cleanup only when no earlier stop was attempted
        try:
            fixture_cleanup_complete = finalize_fixture_owner(
                actions, evidence_root, lifecycle_state
            )
        except Exception as error:  # noqa: BLE001 - retain cleanup failure
            cleanup_failures.append(error)
        # remove only a separately claimed proof matching locally custodied bytes
        if proof_state["claimed"] and not proof_state["cleanupAttempted"]:
            proof_state["cleanupAttempted"] = True
            expected_proof_sha256 = sha256(proof_raw) if proof_raw is not None else None
            # use retained failed-command stdout only as an exact deletion identity
            if expected_proof_sha256 is None:
                proof_stdout = evidence_root / "cold-proof.stdout"
                if proof_stdout.is_file() and proof_stdout.stat().st_size > 0:
                    expected_proof_sha256 = sha256(proof_stdout.read_bytes())
            try:
                proof_cleanup = obtain_cleanup_command(
                    lambda: actions.cleanup_proof(expected_proof_sha256),
                    evidence_root,
                    "proof-cleanup",
                )
                require(
                    proof_cleanup.returncode == 0 and proof_cleanup.stderr == b"",
                    "cold proof cleanup was not acknowledged",
                )
                proof_cleanup_complete = True
            except Exception as error:  # noqa: BLE001 - retain cleanup failure
                cleanup_failures.append(error)
        # remove only independently digested members from the claimed master stage
        if master_state["claimed"] and not master_state["cleanupAttempted"]:
            master_state["cleanupAttempted"] = True
            try:
                master_cleanup = obtain_cleanup_command(
                    actions.cleanup_master,
                    evidence_root,
                    "master-cleanup",
                )
                require(
                    master_cleanup.returncode == 0
                    and master_cleanup.stderr == b""
                    and master_cleanup.stdout == b"master-cleanup-complete\n",
                    "master source cleanup was not acknowledged",
                )
                cleanup_master_complete = True
            except Exception as error:  # noqa: BLE001 - retain cleanup failure
                cleanup_failures.append(error)
        # reject any support-module or child-file budget breach before terminal seal
        try:
            validate_controller_evidence_budget(evidence_root)
        except Exception as error:  # noqa: BLE001 - retain evidence budget failure
            cleanup_failures.append(error)
        # preserve both the primary and any non-retried cleanup failures
        if cleanup_failures:
            cleanup_reason = "; ".join(
                f"{type(error).__name__}: {error}" for error in cleanup_failures
            )
            reason = (
                f"{reason}; cleanup: {cleanup_reason}"
                if reason is not None
                else f"cleanup: {cleanup_reason}"
            )
            cleanup_error = cleanup_failures[0]
        result = {
            "contractVersion": "weather-native-fresh-cold-controller/v1",
            "status": "complete"
            if terminal is not None and reason is None
            else "failed",
            "reason": reason,
            "attemptId": config.attempt_id,
            "fixtureId": FIXTURE_ID,
            "nativeEligible": False,
            "officialTarget": None,
            "masterCleanupAcknowledged": cleanup_master_complete,
            "proofCleanupAcknowledged": proof_cleanup_complete,
            "fixtureCleanupAcknowledged": fixture_cleanup_complete,
            "rawRecorderComplete": (
                evidence_root / "raw-custody-summary.json"
            ).is_file(),
            "semanticResourceGate": (
                "complete-target-read-only-validate-exclusive-http-raw-outputs"
                if (evidence_root / "semantic-resource-proof.json").is_file()
                else "incomplete-target-read-only-validate-exclusive-http-raw-outputs"
            ),
        }
        # mark the deliberately incomplete shared-phase orchestration only on non-DB
        if validated_phase_grant is not None:
            result["phaseGate"] = PHASE_OWNED_GATE
        elif admitted.phase_prefix is not None:
            result["phaseGate"] = "single-attempt-prefix-only-nonpromotable"
        write_json(evidence_root / "terminal.json", result)
        seal_evidence(evidence_root)
    # surface the primary failure only after terminal evidence and guarded cleanup
    if caught_error is not None:
        raise caught_error
    if cleanup_error is not None:
        raise cleanup_error
    return result


# parse the actual-only command line
def parse_args(argv=None):
    repository = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", required=True, type=Path)
    parser.add_argument("--warm-root", required=True, type=Path)
    parser.add_argument("--stage-manifest", required=True, type=Path)
    parser.add_argument("--stage-bundle", required=True, type=Path)
    parser.add_argument("--stage-receipt", required=True, type=Path)
    parser.add_argument("--stage-receipt-sha256", required=True)
    parser.add_argument("--expected-stage-manifest-sha256", required=True)
    parser.add_argument("--expected-stage-bundle-sha256", required=True)
    parser.add_argument("--live-receipt", required=True, type=Path)
    parser.add_argument("--live-receipt-sha256", required=True)
    parser.add_argument("--live-collector", required=True, type=Path)
    parser.add_argument("--expected-live-collector-sha256", required=True)
    parser.add_argument("--expected-warm-plan-sha256", required=True)
    parser.add_argument("--expected-transport-sha256", required=True)
    parser.add_argument("--expected-raw-custody-sha256", required=True)
    parser.add_argument("--expected-master-source-bundle-sha256", required=True)
    parser.add_argument("--expected-master-source-receipt-sha256", required=True)
    parser.add_argument("--expected-attempt-row-sha256", required=True)
    parser.add_argument("--phase-plan", type=Path)
    parser.add_argument("--phase-prefix-receipt", type=Path)
    parser.add_argument("--expected-phase-plan-sha256")
    parser.add_argument("--expected-phase-prefix-sha256")
    parser.add_argument("--prior-start", required=True, type=Path)
    parser.add_argument("--attempt-id", required=True)
    parser.add_argument("--capture-id", required=True)
    parser.add_argument(
        "--sudo-password-file",
        type=Path,
        default=Path.home() / ".config/ansel/host-login.env",
    )
    parser.add_argument(
        "--known-hosts-file", type=Path, default=Path.home() / ".ssh/known_hosts"
    )
    args = parser.parse_args(argv)
    config = ControllerConfig(
        evidence_root=args.evidence_root,
        warm_root=args.warm_root,
        stage_manifest=args.stage_manifest,
        stage_bundle=args.stage_bundle,
        stage_receipt=args.stage_receipt,
        stage_receipt_sha256=args.stage_receipt_sha256,
        live_receipt=args.live_receipt,
        live_receipt_sha256=args.live_receipt_sha256,
        live_collector=args.live_collector,
        prior_start=args.prior_start,
        attempt_id=args.attempt_id,
        capture_id=args.capture_id,
        sudo_password_file=args.sudo_password_file,
        known_hosts_file=args.known_hosts_file,
        phase_plan=args.phase_plan,
        phase_prefix_receipt=args.phase_prefix_receipt,
    )
    context = ExpectedContext(
        repository=repository,
        warm_root=repository
        / ".omx/evidence/blueberry-warm-http-60s-master-fresh-20261128-152500",
        stage_manifest_sha256=args.expected_stage_manifest_sha256,
        stage_bundle_sha256=args.expected_stage_bundle_sha256,
        warm_plan_sha256=args.expected_warm_plan_sha256,
        live_collector_sha256=args.expected_live_collector_sha256,
        transport_sha256=args.expected_transport_sha256,
        raw_custody_sha256=args.expected_raw_custody_sha256,
        master_source_bundle_sha256=args.expected_master_source_bundle_sha256,
        master_source_receipt_sha256=args.expected_master_source_receipt_sha256,
        attempt_row_sha256=args.expected_attempt_row_sha256,
        phase_plan_sha256=args.expected_phase_plan_sha256,
        phase_prefix_sha256=args.expected_phase_prefix_sha256,
    )
    return config, context


# run only after explicit cli invocation
def main(argv=None):
    os.umask(0o077)
    try:
        config, context = parse_args(argv)
        result = execute(config, context)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (
        ControllerError,
        OSError,
        subprocess.SubprocessError,
        KeyError,
        TypeError,
        ValueError,
    ) as error:
        print(f"native-benchmark-fresh-cold-controller: {error}", file=sys.stderr)
        return 1


# keep imports and tests side-effect free
if __name__ == "__main__":
    raise SystemExit(main())
