#!/usr/bin/env python3
"""Validate one closed cold-phase attempt evidence tree without modifying it."""

import base64
import datetime
import hashlib
import ipaddress
import json
import math
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

CONTRACT_VERSION = "weather-native-cold-phase-attempt-seal-validation/v1"
DB_PROOF_KIND = "db-os-d-loop"
PRESTART_PROOF_KIND = "exclusive-prestart"
PROOF_KINDS = frozenset({DB_PROOF_KIND, PRESTART_PROOF_KIND})
PHASE_GATES = frozenset(
    {
        "single-attempt-prefix-only-nonpromotable",
        "phase-owned-ordered-nonpromotable",
    }
)
GRANT_CONTRACT = "weather-native-fresh-cold-phase-grant/v2"
CONTROLLER_CONTRACT = "weather-native-fresh-cold-controller/v1"
CLIENT_CONTRACT = "weather-backend-performance-direct-native-cold-client/v1"
HTTP_RESULT_CONTRACT = "weather-backend-performance-direct-native-http-client/v1"
RAW_CUSTODY_CONTRACT = "weather-native-exclusive-http-raw-custody/v1"
SEMANTIC_GATE = "complete-target-read-only-validate-exclusive-http-raw-outputs"
SHA256 = re.compile(r"[0-9a-f]{64}")
ATTEMPT_ID = re.compile(
    r"planned-functional-v4-r2:run-slot-01:[0-9]{4}:"
    r"[a-z0-9][a-z0-9.-]*:"
    r"(?:application-cache-cold|process-pool-cold|db-os-cold)"
)
FIXTURE_ID = re.compile(r"rust-rewrite-[0-9a-f]{16}")
MAX_FILES = 8192
MAX_DIRECTORIES = 512
MAX_DEPTH = 12
MAX_PATH_BYTES = 1024
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024
MAX_SEAL_BYTES = 2 * 1024 * 1024
READ_SIZE = 64 * 1024
CAPTURE_PATHS = frozenset(
    {
        "SHA256SUMS",
        "phase-grant.json",
        "terminal.json",
        "terminal-result.json",
        "raw-custody-summary.json",
        "semantic-resource-proof.json",
        "cold-proof.json",
        "cold-proof.stdout",
        "cold-proof-command.json",
        "prestart-projection.json",
        "raw-controller/manifest.json",
        "raw-controller/0000.intent.json",
        "raw-controller/0000.result.json",
        "raw-controller/0001.intent.json",
        "raw-controller/0001.result.json",
        "raw-controller/0000.raw.bin",
        "raw-controller/0001.raw.bin",
        "transport/controller-0000-outbound.raw",
        "transport/controller-0001-inbound.raw",
        "transport/controller-0002-outbound.raw",
        "transport/controller-0003-inbound.raw",
        "transport/controller-0004-outbound.raw",
        "transport/controller-0005-inbound.raw",
    }
)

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
COLD_OPERATIONS = (
    "page.home",
    "page.logs",
    "page.map",
    "page.forecast",
    "page.trends",
    "page.settings",
    "page.privacy",
    "api.sites",
    "api.health",
    "api.current",
    "api.daily-precipitation",
    "api.history-25",
    "api.forecast-default",
    "api.forecast-1d",
    "api.forecast-5d",
    "api.forecast-10d",
    "api.forecast-overnight",
    "api.rain-collection",
    "api.trends",
    "api.tides",
    "edge.viewer-context",
    "edge.property-sensor-layout",
    "edge.forecast-adjustment-settings",
    "edge.widget-forecast-v1",
    "edge.widget-forecast-v2",
    "edge.widget-forecast-v3",
    "edge.forecast-observations",
    "edge.solar-cloud-evidence",
)
APPLICATION_OPERATIONS = (
    "edge.viewer-context",
    "edge.forecast-observations",
    "edge.solar-cloud-evidence",
)
SOURCE_BINDING_FIELDS = {
    "candidateCatalogSha256",
    "captureEpochSha256",
    "currentReleaseStateSha256",
    "deploymentEnvironmentSha256",
    "markerSha256",
    "postgresImage",
    "postgresImageId",
    "producerSourceSha256s",
    "release",
    "restoreHandoffSha256",
    "serverImage",
    "serverImageId",
    "webImage",
    "webImageId",
}
SOURCE_OUTER_FIELDS = SOURCE_BINDING_FIELDS - {"markerSha256", "producerSourceSha256s"}
PRODUCER_SOURCE_FILES = {
    "native-benchmark-exclusive-parent-resources.py",
    "native-benchmark-exclusive-parent-slices.py",
    "native-benchmark-live-observation.py",
    "native-benchmark-node-api.py",
    "native-benchmark-retention-extension.py",
    "native-benchmark-service-resources.py",
}
RAW_START_KEYS = {
    "activeEnvironmentTarget",
    "apiContainerId",
    "apiContainerName",
    "apiInternalHostHealth",
    "apiInternalIPv4",
    "apiInternalNetworkEndpointId",
    "apiInternalOrigin",
    "apiInternalPort",
    "apiInternalSubnet",
    "candidateCatalogSha256",
    "captureEpochSha256",
    "contractVersion",
    "currentReleaseStateSha256",
    "deploymentEnvironmentSha256",
    "deploymentRoot",
    "exclusiveResourceV2",
    "fixtureId",
    "fixtureRoot",
    "hostLoopbackOrigin",
    "hostLoopbackPublicationVerified",
    "maintenanceListenerConfigured",
    "migrationExecuted",
    "networkId",
    "networkName",
    "postgresContainerId",
    "postgresContainerName",
    "postgresImage",
    "postgresImageId",
    "profile",
    "release",
    "restoreHandoffSha256",
    "serverImage",
    "serverImageId",
    "startedAt",
    "volumeDevice",
    "volumeName",
    "webContainerId",
    "webContainerName",
    "webImage",
    "webImageId",
    "webInternalHostHealth",
    "webInternalIPv4",
    "webInternalNetworkEndpointId",
    "webInternalOrigin",
    "webInternalPort",
    "webInternalSubnet",
    "webMapProviderAvailable",
    "webMapProviderStatus",
    "webOrdinaryPagePrefetched",
    "webProductionMountsUsed",
    "webReadinessPaths",
    "workerExecuted",
}


class AttemptSealError(RuntimeError):
    """Report one incomplete, mutable, or inconsistent attempt evidence tree."""


@dataclass(frozen=True)
class FileRecord:
    """Retain one stable file identity and content digest."""

    identity: tuple
    sha256: str
    size: int
    raw: bytes | None


@dataclass(frozen=True)
class TreeSnapshot:
    """Retain one complete recursive evidence-tree observation."""

    directories: dict
    files: dict
    total_bytes: int


# calculate one byte identity
def _sha256(raw):
    return hashlib.sha256(raw).hexdigest()


# encode one controller-compatible canonical JSON document
def _canonical_bytes(value):
    return (
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


# encode one canonical JSON payload without receipt framing
def _canonical_payload(value):
    return _canonical_bytes(value)[:-1]


# parse one strict JSON value without imposing producer formatting
def _parse_json_value(raw, label):
    try:
        value = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_object_without_duplicates,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
        )
    except (
        UnicodeDecodeError,
        ValueError,
        TypeError,
        RecursionError,
    ) as error:
        raise AttemptSealError(f"{label} is not strict JSON") from error
    return value


# parse one exact LF-terminated controller transport object
def _parse_frame(raw, label):
    # require one complete transport frame without trailing content
    if not raw or not raw.endswith(b"\n") or b"\n" in raw[:-1]:
        raise AttemptSealError(f"{label} framing differs")
    value = _parse_json_value(raw[:-1], label)
    # require the protocol's object root
    if not isinstance(value, dict):
        raise AttemptSealError(f"{label} object differs")
    return value


# parse one exact target-produced pretty or compact raw output
def _parse_raw_output(raw, label, *, indented):
    value = _parse_json_value(raw, label)
    # require an object before reproducing source formatting
    if not isinstance(value, dict):
        raise AttemptSealError(f"{label} object differs")
    try:
        expected = (
            json.dumps(value, sort_keys=True, indent=2)
            if indented
            else json.dumps(value, sort_keys=True)
        ) + "\n"
        encoded = expected.encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as error:
        raise AttemptSealError(f"{label} encoding differs") from error
    # bind bytes to the actual target producer's formatting
    if encoded != raw:
        raise AttemptSealError(f"{label} encoding differs")
    return value


# parse one exact JavaScript millisecond UTC timestamp
def _javascript_time(value, label):
    if (
        not isinstance(value, str)
        or re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:"
            r"[0-9]{2}\.[0-9]{3}Z",
            value,
        )
        is None
    ):
        raise AttemptSealError(f"{label} timestamp differs")
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise AttemptSealError(f"{label} timestamp differs") from error


# parse one exact helper whole-second UTC timestamp
def _helper_time(value, label):
    if (
        not isinstance(value, str)
        or re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",
            value,
        )
        is None
    ):
        raise AttemptSealError(f"{label} timestamp differs")
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise AttemptSealError(f"{label} timestamp differs") from error


# derive one exact closed controller attempt strategy
def _attempt_spec(attempt_id):
    match = ATTEMPT_ID.fullmatch(attempt_id) if isinstance(attempt_id, str) else None
    if match is None:
        raise AttemptSealError("attempt seal expected identity differs")
    _prefix, _slot, ordinal_raw, operation_id, stratum = attempt_id.split(":")
    ordinal = int(ordinal_raw)
    # close every ordinal to the source schedule operation
    if stratum == "application-cache-cold":
        index = ordinal - 1121
        operations = APPLICATION_OPERATIONS
        preparation = "fresh-disposable-application-cache"
        proof_kind = PRESTART_PROOF_KIND
    elif stratum == "process-pool-cold":
        index = ordinal - 1124
        operations = COLD_OPERATIONS
        preparation = "fresh-disposable-os-process-and-loopback-listener"
        proof_kind = PRESTART_PROOF_KIND
    else:
        index = ordinal - 1152
        operations = COLD_OPERATIONS
        preparation = "fresh-disposable-db-os-cold-api"
        proof_kind = DB_PROOF_KIND
    if not 0 <= index < len(operations) or operations[index] != operation_id:
        raise AttemptSealError("attempt seal expected identity differs")
    return {
        "operationId": operation_id,
        "preparationClassification": preparation,
        "proofKind": proof_kind,
        "remotePort": 3001 if operation_id.startswith("api.") else 3000,
        "stratum": stratum,
    }


# retain stable identity fields without read-side access time
def _identity(metadata):
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_uid,
        metadata.st_gid,
        metadata.st_nlink,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )


# reject JavaScript-style nonfinite constants
def _reject_constant(value):
    raise ValueError(f"nonfinite JSON constant {value}")


# reject finite-looking numbers that overflow Python floats
def _finite_float(value):
    parsed = float(value)
    # keep JSON numeric values finite across validators
    if not math.isfinite(parsed):
        raise ValueError("nonfinite JSON number")
    return parsed


# reject duplicate JSON members at every nesting level
def _object_without_duplicates(pairs):
    value = {}
    # inspect every member before publishing the object
    for key, member in pairs:
        # reject ambiguous duplicate ownership
        if key in value:
            raise ValueError(f"duplicate JSON member {key!r}")
        value[key] = member
    return value


# parse one exact compact controller JSON document
def _parse_json(raw, label):
    try:
        value = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_object_without_duplicates,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
        )
        canonical = _canonical_bytes(value)
    except (
        UnicodeDecodeError,
        UnicodeEncodeError,
        ValueError,
        TypeError,
        RecursionError,
    ) as error:
        raise AttemptSealError(f"{label} is not strict JSON") from error
    # reject alternate encodings and non-object roots
    if not isinstance(value, dict) or canonical != raw:
        raise AttemptSealError(f"{label} is not canonical JSON")
    return value


# validate one safe relative seal member path
def _safe_relative_path(value):
    # reject names that cannot round-trip through the seal's UTF-8 path model
    try:
        encoded = value.encode("utf-8") if isinstance(value, str) else b""
    except UnicodeEncodeError as error:
        raise AttemptSealError("attempt seal member path is unsafe") from error
    # reject ambiguous or oversized path spellings
    if (
        not isinstance(value, str)
        or not value
        or "\\" in value
        or "\x00" in value
        or "\n" in value
        or "\r" in value
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
        or len(encoded) > MAX_PATH_BYTES
    ):
        raise AttemptSealError("attempt seal member path is unsafe")
    path = PurePosixPath(value)
    # accept only normalized nonempty paths beneath the attempt root
    if (
        path.is_absolute()
        or str(path) != value
        or any(part in ("", ".", "..") for part in path.parts)
        or len(path.parts) > MAX_DEPTH
    ):
        raise AttemptSealError("attempt seal member path escapes its root")
    return path


# read one already-open regular file with bounds
def _read_file(descriptor, size, capture):
    digest = hashlib.sha256()
    chunks = [] if capture else None
    remaining = size
    # read exactly the admitted immutable file size
    while remaining:
        chunk = os.read(descriptor, min(READ_SIZE, remaining))
        # reject truncation after the opening identity was captured
        if not chunk:
            raise AttemptSealError("attempt evidence file ended during validation")
        digest.update(chunk)
        # retain only schema-bearing documents needed by later gates
        if chunks is not None:
            chunks.append(chunk)
        remaining -= len(chunk)
    # refuse bytes beyond the admitted file identity
    if os.read(descriptor, 1):
        raise AttemptSealError("attempt evidence file grew during validation")
    return digest.hexdigest(), b"".join(chunks) if chunks is not None else None


# recursively capture one stable private evidence tree
def _scan_tree(root_descriptor):
    files = {}
    directories = {}
    counters = {"files": 0, "directories": 0, "bytes": 0}

    # walk one directory through its pinned descriptor
    def walk(directory_descriptor, parts):
        try:
            entries = os.scandir(directory_descriptor)
        except OSError as error:
            raise AttemptSealError(
                "attempt evidence directory is unreadable"
            ) from error
        # consume directory entries incrementally without an unbounded name list
        with entries:
            for entry in entries:
                name = entry.name
                # reject separator-bearing or special directory entries
                if (
                    not isinstance(name, str)
                    or name in ("", ".", "..")
                    or "/" in name
                    or "\x00" in name
                ):
                    raise AttemptSealError("attempt evidence member name is unsafe")
                relative = "/".join((*parts, name))
                path = _safe_relative_path(relative)
                try:
                    opening = os.stat(
                        name, dir_fd=directory_descriptor, follow_symlinks=False
                    )
                except OSError as error:
                    raise AttemptSealError(
                        "attempt evidence member is unavailable"
                    ) from error
                # descend only through private real directories
                if stat.S_ISDIR(opening.st_mode):
                    counters["directories"] += 1
                    # bound recursive directory state before retaining its identity
                    if counters["directories"] > MAX_DIRECTORIES:
                        raise AttemptSealError(
                            "attempt evidence directory count exceeds its bound"
                        )
                    # require exact owner-only directory authority
                    if (
                        opening.st_uid != os.geteuid()
                        or stat.S_IMODE(opening.st_mode) != 0o700
                    ):
                        raise AttemptSealError(
                            "attempt evidence directory is not owner-private"
                        )
                    try:
                        child = os.open(
                            name,
                            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=directory_descriptor,
                        )
                    except OSError as error:
                        raise AttemptSealError(
                            "attempt evidence directory could not be pinned"
                        ) from error
                    try:
                        opened = os.fstat(child)
                        # freeze the opened directory identity
                        if _identity(opened) != _identity(opening):
                            raise AttemptSealError(
                                "attempt evidence directory changed while opening"
                            )
                        walk(child, path.parts)
                        closed = os.fstat(child)
                        published = os.stat(
                            name,
                            dir_fd=directory_descriptor,
                            follow_symlinks=False,
                        )
                        # reject directory drift across recursion
                        if _identity(closed) != _identity(opening) or _identity(
                            published
                        ) != _identity(opening):
                            raise AttemptSealError(
                                "attempt evidence directory changed during validation"
                            )
                        directories[str(path)] = _identity(opening)
                    finally:
                        os.close(child)
                    continue
                # accept only private single-link regular files
                if (
                    not stat.S_ISREG(opening.st_mode)
                    or opening.st_uid != os.geteuid()
                    or stat.S_IMODE(opening.st_mode) != 0o600
                    or opening.st_nlink != 1
                    or opening.st_size < 0
                    or opening.st_size > MAX_FILE_BYTES
                ):
                    raise AttemptSealError("attempt evidence file identity differs")
                counters["files"] += 1
                counters["bytes"] += opening.st_size
                # bound retained file identities
                if counters["files"] > MAX_FILES:
                    raise AttemptSealError(
                        "attempt evidence file count exceeds its bound"
                    )
                # bound aggregate evidence bytes
                if counters["bytes"] > MAX_TOTAL_BYTES:
                    raise AttemptSealError(
                        "attempt evidence byte count exceeds its bound"
                    )
                try:
                    descriptor = os.open(
                        name,
                        os.O_RDONLY | os.O_NOFOLLOW,
                        dir_fd=directory_descriptor,
                    )
                except OSError as error:
                    raise AttemptSealError(
                        "attempt evidence file could not be pinned"
                    ) from error
                try:
                    opened = os.fstat(descriptor)
                    # freeze the opened file identity
                    if _identity(opened) != _identity(opening):
                        raise AttemptSealError(
                            "attempt evidence file changed while opening"
                        )
                    digest, raw = _read_file(
                        descriptor, opening.st_size, str(path) in CAPTURE_PATHS
                    )
                    closed = os.fstat(descriptor)
                    published = os.stat(
                        name, dir_fd=directory_descriptor, follow_symlinks=False
                    )
                    # reject file drift across its full read
                    if _identity(closed) != _identity(opening) or _identity(
                        published
                    ) != _identity(opening):
                        raise AttemptSealError(
                            "attempt evidence file changed during validation"
                        )
                finally:
                    os.close(descriptor)
                files[str(path)] = FileRecord(
                    identity=_identity(opening),
                    sha256=digest,
                    size=opening.st_size,
                    raw=raw,
                )

    walk(root_descriptor, ())
    return TreeSnapshot(
        directories=directories,
        files=files,
        total_bytes=counters["bytes"],
    )


# parse and validate the exact recursive SHA256SUMS closure
def _validate_seal(snapshot):
    seal = snapshot.files.get("SHA256SUMS")
    # require one retained bounded raw seal
    if seal is None or seal.raw is None or not 0 < seal.size <= MAX_SEAL_BYTES:
        raise AttemptSealError("attempt evidence SHA256SUMS is unavailable")
    try:
        text = seal.raw.decode("ascii", errors="strict")
    except UnicodeDecodeError as error:
        raise AttemptSealError("attempt evidence SHA256SUMS is not ASCII") from error
    # require one newline-delimited canonical frame
    if not text.endswith("\n") or "\r" in text:
        raise AttemptSealError("attempt evidence SHA256SUMS framing differs")
    records = {}
    rows = text.splitlines()
    # admit every member once through the exact two-space format
    for row in rows:
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", row)
        # require the exact lowercase digest format
        if match is None:
            raise AttemptSealError("attempt evidence SHA256SUMS row differs")
        path = str(_safe_relative_path(match.group(2)))
        # reject self-reference and duplicate claims
        if path == "SHA256SUMS" or path in records:
            raise AttemptSealError("attempt evidence SHA256SUMS member repeats")
        records[path] = match.group(1)
    expected_paths = set(snapshot.files) - {"SHA256SUMS"}
    # bind every filesystem file exactly once
    if set(records) != expected_paths:
        raise AttemptSealError("attempt evidence seal membership differs")
    # require the controller's canonical lexical order and every exact digest
    expected_raw = "".join(
        f"{records[path]}  {path}\n" for path in sorted(records)
    ).encode("ascii")
    # require lexical controller seal order
    if expected_raw != seal.raw:
        raise AttemptSealError("attempt evidence SHA256SUMS order differs")
    # compare all independently calculated digests
    for path, digest in records.items():
        # compare every sealed claim to the independently read member bytes
        if snapshot.files[path].sha256 != digest:
            raise AttemptSealError("attempt evidence member digest differs")
    expected_directories = {
        str(PurePosixPath(path).parent)
        for path in records
        if PurePosixPath(path).parent != PurePosixPath(".")
    }
    # add every ancestor needed by deeper sealed members
    for path in tuple(expected_directories):
        parent = PurePosixPath(path).parent
        # retain every non-root ancestor
        while parent != PurePosixPath("."):
            expected_directories.add(str(parent))
            parent = parent.parent
    # reject empty or otherwise unsealed directories
    if set(snapshot.directories) != expected_directories:
        raise AttemptSealError("attempt evidence contains an unsealed directory")
    return records, seal.sha256


# reject any nested attempt to claim native promotion
def _reject_promotion(value):
    # descend through object authority claims
    if isinstance(value, dict):
        # inspect every nested authority claim
        for key, member in value.items():
            # require negative native eligibility
            if key == "nativeEligible" and member is not False:
                raise AttemptSealError("attempt evidence claims native eligibility")
            # require absent official target authority
            if key == "officialTarget" and member is not None:
                raise AttemptSealError("attempt evidence claims an official target")
            # require negative promotability
            if key == "promotable" and member is not False:
                raise AttemptSealError("attempt evidence claims promotability")
            _reject_promotion(member)
    # descend through array authority claims
    elif isinstance(value, list):
        # inspect every array member recursively
        for member in value:
            _reject_promotion(member)


# validate one exact outer-supplied attempt grant
def _validate_grant(
    raw,
    expected_raw,
    attempt_id,
    fixture_id,
    proof_kind,
    expected_phase_gate,
):
    # bind local evidence to independently retained bytes
    if type(expected_raw) is not bytes or raw != expected_raw:
        raise AttemptSealError("attempt phase grant bytes differ")
    grant = _parse_json(raw, "attempt phase grant")
    keys = {
        "attemptId",
        "attemptRowSha256",
        "contractVersion",
        "fixtureId",
        "liveReceiptSha256",
        "nativeEligible",
        "officialTarget",
        "ordinal",
        "phaseGate",
        "phasePlanSha256",
        "previousReceiptSha256",
        "proofKind",
        "sourceBindingSha256",
        "stratum",
    }
    # require the complete source-defined v2 grant
    if (
        set(grant) != keys
        or grant.get("contractVersion") != GRANT_CONTRACT
        or grant.get("attemptId") != attempt_id
        or grant.get("fixtureId") != fixture_id
        or grant.get("proofKind") != proof_kind
        or grant.get("phaseGate") != expected_phase_gate
        or grant.get("stratum") != attempt_id.rsplit(":", 1)[-1]
        or grant.get("nativeEligible") is not False
        or grant.get("officialTarget") is not None
        or type(grant.get("ordinal")) is not int
        or grant["ordinal"] <= 0
        or any(
            not isinstance(grant.get(field), str)
            or SHA256.fullmatch(grant[field]) is None
            for field in (
                "attemptRowSha256",
                "liveReceiptSha256",
                "phasePlanSha256",
                "sourceBindingSha256",
            )
        )
        or not isinstance(grant.get("previousReceiptSha256"), str)
        or SHA256.fullmatch(grant["previousReceiptSha256"]) is None
    ):
        raise AttemptSealError("attempt phase grant authority differs")
    _reject_promotion(grant)
    return grant


# validate one successful controller terminal envelope
def _validate_controller_terminal(
    value, attempt_id, fixture_id, proof_kind, expected_phase_gate
):
    keys = {
        "attemptId",
        "contractVersion",
        "fixtureCleanupAcknowledged",
        "fixtureId",
        "masterCleanupAcknowledged",
        "nativeEligible",
        "officialTarget",
        "phaseGate",
        "proofCleanupAcknowledged",
        "rawRecorderComplete",
        "reason",
        "semanticResourceGate",
        "status",
    }
    # require one successful fully cleaned controller terminal
    if (
        set(value) != keys
        or value.get("contractVersion") != CONTROLLER_CONTRACT
        or value.get("attemptId") != attempt_id
        or value.get("fixtureId") != fixture_id
        or value.get("status") != "complete"
        or value.get("reason") is not None
        or value.get("nativeEligible") is not False
        or value.get("officialTarget") is not None
        or value.get("fixtureCleanupAcknowledged") is not True
        or value.get("masterCleanupAcknowledged") is not True
        or value.get("rawRecorderComplete") is not True
        or value.get("semanticResourceGate") != SEMANTIC_GATE
        or value.get("phaseGate") != expected_phase_gate
        or value.get("proofCleanupAcknowledged") is not (proof_kind == DB_PROOF_KIND)
    ):
        raise AttemptSealError("attempt controller terminal differs")
    _reject_promotion(value)


# validate one exact installed-source binding against the outer grant digest
def _validate_source_binding(value, expected_sha256):
    digest_fields = {
        "candidateCatalogSha256",
        "captureEpochSha256",
        "currentReleaseStateSha256",
        "deploymentEnvironmentSha256",
        "markerSha256",
        "restoreHandoffSha256",
    }
    image_fields = {"postgresImage", "serverImage", "webImage"}
    image_id_fields = {"postgresImageId", "serverImageId", "webImageId"}
    producers = value.get("producerSourceSha256s") if isinstance(value, dict) else None
    if (
        not isinstance(value, dict)
        or set(value) != SOURCE_BINDING_FIELDS
        or _sha256(_canonical_bytes(value)) != expected_sha256
        or any(
            not isinstance(value.get(field), str)
            or SHA256.fullmatch(value[field]) is None
            for field in digest_fields
        )
        or any(
            not isinstance(value.get(field), str)
            or re.fullmatch(
                r"[^\s:@/]+(?:/[^\s:@/]+)*@sha256:[0-9a-f]{64}", value[field]
            )
            is None
            for field in image_fields
        )
        or any(
            not isinstance(value.get(field), str)
            or re.fullmatch(r"sha256:[0-9a-f]{64}", value[field]) is None
            for field in image_id_fields
        )
        or not isinstance(value.get("release"), str)
        or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value["release"]) is None
        or not isinstance(producers, dict)
        or set(producers) != PRODUCER_SOURCE_FILES
        or any(
            not isinstance(name, str)
            or not name
            or not isinstance(digest, str)
            or SHA256.fullmatch(digest) is None
            for name, digest in producers.items()
        )
    ):
        raise AttemptSealError("attempt source binding differs")
    return value


# validate one exact source packet chain and return its immutable waves
def _validate_resource_packets(
    start_resource, stop_resource, fixture_id, lifecycle_id, source_binding_sha256
):
    wrappers = [
        *start_resource["packets"],
        stop_resource["terminalPacket"],
    ]
    phases = ("opening", "ready", "terminal")
    previous = None
    waves = []
    slice_sha256 = None
    # bind every exact packet and wave to the same grant source
    for ordinal, (wrapper, phase) in enumerate(zip(wrappers, phases, strict=True)):
        if not isinstance(wrapper, dict) or set(wrapper) != {"packet", "packetSha256"}:
            raise AttemptSealError("attempt resource packet envelope differs")
        packet = wrapper.get("packet")
        if (
            not isinstance(packet, dict)
            or set(packet)
            != {
                "contractVersion",
                "fixtureId",
                "lifecycleId",
                "nativeEligible",
                "officialTarget",
                "ordinal",
                "phase",
                "previousPacketSha256",
                "sourceBindingSha256",
                "wave",
            }
            or wrapper.get("packetSha256") != _sha256(_canonical_bytes(packet))
            or packet.get("contractVersion")
            != "weather-native-exclusive-parent-resource-packet/v2"
            or packet.get("fixtureId") != fixture_id
            or packet.get("lifecycleId") != lifecycle_id
            or packet.get("nativeEligible") is not False
            or packet.get("officialTarget") is not None
            or packet.get("ordinal") != ordinal
            or packet.get("phase") != phase
            or packet.get("previousPacketSha256") != previous
            or packet.get("sourceBindingSha256") != source_binding_sha256
            or not isinstance(packet.get("wave"), dict)
        ):
            raise AttemptSealError("attempt resource packet chain differs")
        wave = packet["wave"]
        authority = wave.get("authority")
        collector_bindings = {
            "exclusiveCollectorSha256": start_resource["sourceBinding"][
                "producerSourceSha256s"
            ]["native-benchmark-exclusive-parent-resources.py"],
            "ambientPrimitiveSha256": start_resource["sourceBinding"][
                "producerSourceSha256s"
            ]["native-benchmark-service-resources.py"],
            "liveObservationHelperSha256": start_resource["sourceBinding"][
                "producerSourceSha256s"
            ]["native-benchmark-live-observation.py"],
        }
        if (
            wave.get("fixtureId") != fixture_id
            or wave.get("lifecycleId") != lifecycle_id
            or wave.get("phase") != phase
            or not isinstance(wave.get("sliceRecordSha256"), str)
            or SHA256.fullmatch(wave["sliceRecordSha256"]) is None
            or not isinstance(authority, dict)
            or authority.get("physicalCapture") is not True
            or wave.get("collectorBindings") != collector_bindings
        ):
            raise AttemptSealError("attempt resource wave differs")
        if slice_sha256 is None:
            slice_sha256 = wave["sliceRecordSha256"]
        elif wave["sliceRecordSha256"] != slice_sha256:
            raise AttemptSealError("attempt resource slice identity differs")
        waves.append(wave)
        previous = wrapper["packetSha256"]
    return waves, slice_sha256


# validate retained raw start and stop source documents
def _validate_raw_lifecycle(snapshot, grant, fixture_id):
    start_record = snapshot.files["raw-controller/0000.raw.bin"]
    stop_record = snapshot.files["raw-controller/0001.raw.bin"]
    if start_record.raw is None or stop_record.raw is None:
        raise AttemptSealError("attempt raw lifecycle bytes are unavailable")
    start = _parse_raw_output(
        start_record.raw, "attempt raw fixture start", indented=True
    )
    stop = _parse_raw_output(
        stop_record.raw, "attempt raw fixture stop", indented=False
    )
    start_resource = start.get("exclusiveResourceV2")
    stop_resource = stop.get("exclusiveResourceV2")
    if (
        set(start) != RAW_START_KEYS
        or start.get("contractVersion") != "weather-native-node-api/v1"
        or start.get("fixtureId") != fixture_id
        or start.get("fixtureRoot") != f"/var/lib/weather-native-benchmark/{fixture_id}"
        or start.get("volumeName") != f"weather-native-benchmark-{fixture_id}-slot-01"
        or start.get("profile") != "api-web"
        or start.get("apiInternalPort") != 3001
        or start.get("webInternalPort") != 3000
        or start.get("hostLoopbackPublicationVerified") is not False
        or start.get("maintenanceListenerConfigured") is not False
        or start.get("migrationExecuted") is not False
        or start.get("workerExecuted") is not False
        or start.get("webMapProviderAvailable") is not False
        or start.get("webMapProviderStatus") != "unavailable-no-credentials-or-egress"
        or start.get("webOrdinaryPagePrefetched") is not False
        or start.get("webProductionMountsUsed") is not False
        or start.get("webReadinessPaths") != ["/api/v1/health"]
        or not isinstance(start_resource, dict)
        or set(start_resource)
        != {
            "lifecycleId",
            "nativeEligible",
            "officialTarget",
            "packets",
            "parentAdmission",
            "sourceBinding",
            "workerIncluded",
        }
        or start_resource.get("nativeEligible") is not False
        or start_resource.get("officialTarget") is not None
        or start_resource.get("workerIncluded") is not False
        or not isinstance(start_resource.get("parentAdmission"), dict)
        or start_resource["parentAdmission"].get("state") != "active"
        or not isinstance(start_resource.get("packets"), list)
        or len(start_resource["packets"]) != 2
    ):
        raise AttemptSealError("attempt raw fixture start differs")
    started_at = _helper_time(start.get("startedAt"), "attempt raw fixture start")
    lifecycle_id = start_resource.get("lifecycleId")
    if (
        not isinstance(lifecycle_id, str)
        or re.fullmatch(re.escape(fixture_id) + r":[0-9a-f]{32}", lifecycle_id) is None
    ):
        raise AttemptSealError("attempt raw fixture lifecycle differs")
    source_binding = _validate_source_binding(
        start_resource.get("sourceBinding"), grant["sourceBindingSha256"]
    )
    if any(start.get(field) != source_binding[field] for field in SOURCE_OUTER_FIELDS):
        raise AttemptSealError("attempt raw fixture source identity differs")
    if (
        set(stop)
        != {
            "contractVersion",
            "exclusiveResourceV2",
            "fixtureId",
            "status",
            "stoppedAt",
        }
        or stop.get("contractVersion") != "weather-native-node-api/v1"
        or stop.get("fixtureId") != fixture_id
        or stop.get("status") != "stopped"
        or not isinstance(stop_resource, dict)
        or set(stop_resource)
        != {
            "captureError",
            "nativeEligible",
            "officialTarget",
            "parentCleanup",
            "terminalPacket",
            "workerIncluded",
        }
        or stop_resource.get("captureError") is not None
        or stop_resource.get("nativeEligible") is not False
        or stop_resource.get("officialTarget") is not None
        or stop_resource.get("workerIncluded") is not False
        or not isinstance(stop_resource.get("parentCleanup"), dict)
        or stop_resource["parentCleanup"].get("state") != "removed"
    ):
        raise AttemptSealError("attempt raw fixture stop differs")
    stopped_at = _helper_time(stop.get("stoppedAt"), "attempt raw fixture stop")
    if started_at > stopped_at:
        raise AttemptSealError("attempt raw fixture chronology differs")
    waves, slice_sha256 = _validate_resource_packets(
        start_resource,
        stop_resource,
        fixture_id,
        lifecycle_id,
        grant["sourceBindingSha256"],
    )
    return {
        "lifecycleId": lifecycle_id,
        "sliceRecordSha256": slice_sha256,
        "sourceBinding": source_binding,
        "start": start,
        "startRaw": start_record.raw,
        "stop": stop,
        "waves": waves,
    }


# validate the six exact source protocol frames retained by the transport
def _validate_transport(snapshot, terminal_result, grant, spec, proof_raw):
    names = [
        "controller-0000-outbound.raw",
        "controller-0001-inbound.raw",
        "controller-0002-outbound.raw",
        "controller-0003-inbound.raw",
        "controller-0004-outbound.raw",
        "controller-0005-inbound.raw",
    ]
    expected_members = {f"transport/{name}" for name in names}
    actual_members = {path for path in snapshot.files if path.startswith("transport/")}
    if actual_members != expected_members:
        raise AttemptSealError("attempt controller transport membership differs")
    frames = []
    # parse every exact retained frame in protocol order
    for name in names:
        record = snapshot.files[f"transport/{name}"]
        if record.raw is None:
            raise AttemptSealError("attempt controller transport frame is unavailable")
        frames.append(_parse_frame(record.raw, f"attempt controller transport {name}"))
    start_packet, prepare, prepared, cleanup, cleaned, terminal = frames
    common_start = {
        "attemptId": grant["attemptId"],
        "fixtureId": grant["fixtureId"],
        "knownHostsFile": start_packet.get("knownHostsFile"),
        "sourceReceiptSha256": grant["liveReceiptSha256"],
        "type": "start",
    }
    if not isinstance(start_packet.get("knownHostsFile"), str) or not start_packet[
        "knownHostsFile"
    ].endswith("/known_hosts"):
        raise AttemptSealError("attempt controller start trust path differs")
    # bind the selected proof strategy to its exact start packet
    if spec["proofKind"] == DB_PROOF_KIND:
        try:
            decoded = base64.b64decode(
                start_packet.get("coldProofBase64", ""), validate=True
            )
        except (TypeError, ValueError) as error:
            raise AttemptSealError(
                "attempt controller DB proof packet differs"
            ) from error
        expected_start = {
            **common_start,
            "coldProofBase64": start_packet.get("coldProofBase64"),
            "coldProofSha256": _sha256(proof_raw),
        }
        if decoded != proof_raw:
            raise AttemptSealError("attempt controller DB proof packet differs")
    else:
        expected_start = {**common_start, "preparationKind": spec["stratum"]}
    if start_packet != expected_start:
        raise AttemptSealError("attempt controller start packet differs")
    if prepare != {"type": "prepare", "attemptId": grant["attemptId"]}:
        raise AttemptSealError("attempt controller prepare packet differs")
    api = prepared.get("api") if isinstance(prepared, dict) else None
    if (
        not isinstance(api, dict)
        or set(prepared)
        != {
            "api",
            "attemptId",
            "fixtureId",
            "sourceReceiptSha256",
            "type",
            *({"prestartProof"} if spec["proofKind"] == PRESTART_PROOF_KIND else set()),
        }
        or prepared.get("type") != "prepared"
        or prepared.get("attemptId") != grant["attemptId"]
        or prepared.get("fixtureId") != grant["fixtureId"]
        or prepared.get("sourceReceiptSha256") != grant["liveReceiptSha256"]
    ):
        raise AttemptSealError("attempt controller prepared packet differs")
    expected_cleanup = {
        "type": "cleanup",
        "attemptId": grant["attemptId"],
        "fixtureId": grant["fixtureId"],
        "cleanupIdentitySha256": api.get("cleanupIdentitySha256"),
    }
    if cleanup != expected_cleanup:
        raise AttemptSealError("attempt controller cleanup packet differs")
    if cleaned != {
        "type": "cleaned",
        "attemptId": grant["attemptId"],
        "fixtureId": grant["fixtureId"],
        "cleanupIdentitySha256": api.get("cleanupIdentitySha256"),
        "stoppedAt": cleaned.get("stoppedAt"),
    }:
        raise AttemptSealError("attempt controller cleaned packet differs")
    _javascript_time(cleaned.get("stoppedAt"), "attempt cleaned packet")
    if terminal != terminal_result:
        raise AttemptSealError("attempt terminal result transport binding differs")
    return prepared, cleaned, start_packet


# validate one complete physical DB proof and its exact command custody
def _validate_db_proof(snapshot, fixture_id):
    proof_json = snapshot.files.get("cold-proof.json")
    proof_stdout = snapshot.files.get("cold-proof.stdout")
    proof_stderr = snapshot.files.get("cold-proof.stderr")
    proof_command = snapshot.files.get("cold-proof-command.json")
    # require every exact proof command artifact
    if (
        proof_json is None
        or proof_json.raw is None
        or proof_stdout is None
        or proof_stdout.raw is None
        or proof_stderr is None
        or proof_stderr.size != 0
        or proof_command is None
        or proof_command.raw is None
        or proof_json.raw != proof_stdout.raw
    ):
        raise AttemptSealError("attempt DB cold proof binding differs")
    command = _parse_json(proof_command.raw, "attempt DB cold proof command")
    # require one successful exact proof command
    if command != {
        "contractVersion": "weather-native-fresh-cold-proof-command/v1",
        "returnCode": 0,
        "status": "completed",
        "stderrBytes": 0,
        "stderrSha256": _sha256(b""),
        "stdoutBytes": proof_stdout.size,
        "stdoutSha256": proof_stdout.sha256,
    }:
        raise AttemptSealError("attempt DB cold proof command differs")
    proof = _parse_json(proof_json.raw, "attempt DB cold proof")
    inner = proof.get("inner")
    outer = proof.get("outer")
    storage = proof.get("storageIdentity")
    target = proof.get("target")
    volumes = proof.get("volumes")
    volume_names = [
        f"weather-native-benchmark-{fixture_id}-slot-{ordinal:02d}"
        for ordinal in range(1, 6)
    ]
    fixture_root = f"/var/lib/weather-native-benchmark/{fixture_id}"
    expected_mount = f"{fixture_root}/mnt"
    if (
        set(proof)
        != {
            "completedAt",
            "contractVersion",
            "inner",
            "outer",
            "startedAt",
            "storageIdentity",
            "target",
            "volumes",
        }
        or proof.get("contractVersion") != "weather-page-d-loop-cold-proof/v1"
        or not isinstance(storage, dict)
        or set(storage)
        != {
            "backingFile",
            "backingFileBytes",
            "loopDevice",
            "loopUuid",
            "mount",
            "mountSource",
            "volumeNames",
        }
        or storage.get("volumeNames") != volume_names
        or storage.get("backingFile") != f"{fixture_root}/fixture.ext4"
        or type(storage.get("backingFileBytes")) is not int
        or storage["backingFileBytes"] <= 0
        or not isinstance(storage.get("loopDevice"), str)
        or re.fullmatch(r"/dev/loop[0-9]+", storage["loopDevice"]) is None
        or storage.get("mountSource") != storage.get("loopDevice")
        or not isinstance(storage.get("loopUuid"), str)
        or re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
            storage["loopUuid"],
        )
        is None
        or storage.get("mount") != expected_mount
        or not isinstance(volumes, list)
        or volumes
        != [{"name": name, "runningAttachments": []} for name in volume_names]
        or not isinstance(inner, dict)
        or set(inner)
        != {
            "completedAt",
            "completedFiles",
            "fadviseCompleted",
            "fallbackUsed",
            "mincoreCompleted",
            "startedAt",
            "totalPages",
            "totalResidentAfter",
        }
        or not isinstance(outer, dict)
        or set(outer)
        != {
            "backingFileBytes",
            "completedAt",
            "completedFiles",
            "fadviseCompleted",
            "fallbackUsed",
            "mincoreCompleted",
            "startedAt",
            "totalPages",
            "totalResidentAfter",
        }
        or not isinstance(target, dict)
        or set(target)
        != {
            "fileCount",
            "inventoryAfterSha256",
            "inventoryBeforeSha256",
            "pgdataRoot",
            "postmasterPidAbsent",
            "totalBytes",
            "volumeName",
        }
        or target.get("volumeName") != volume_names[0]
        or target.get("pgdataRoot")
        != f"{expected_mount}/docker-volumes/{volume_names[0]}"
        or target.get("postmasterPidAbsent") is not True
        or type(target.get("fileCount")) is not int
        or target["fileCount"] <= 0
        or type(target.get("totalBytes")) is not int
        or target["totalBytes"] <= 0
        or target.get("inventoryBeforeSha256") != target.get("inventoryAfterSha256")
        or not isinstance(target.get("inventoryBeforeSha256"), str)
        or SHA256.fullmatch(target["inventoryBeforeSha256"]) is None
    ):
        raise AttemptSealError("attempt DB cold proof schema differs")
    # bind both eviction layers to exact successful zero-residency evidence
    for layer, expected_files in ((inner, target["fileCount"]), (outer, 1)):
        if (
            layer.get("completedFiles") != expected_files
            or layer.get("fadviseCompleted") is not True
            or layer.get("fallbackUsed") is not False
            or layer.get("mincoreCompleted") is not True
            or type(layer.get("totalPages")) is not int
            or layer["totalPages"] <= 0
            or layer.get("totalResidentAfter") != 0
        ):
            raise AttemptSealError("attempt DB cold proof eviction differs")
    if outer.get("backingFileBytes") != storage["backingFileBytes"]:
        raise AttemptSealError("attempt DB cold proof backing identity differs")
    started = _javascript_time(proof.get("startedAt"), "attempt DB proof start")
    inner_started = _javascript_time(inner.get("startedAt"), "attempt DB inner start")
    inner_completed = _javascript_time(
        inner.get("completedAt"), "attempt DB inner completion"
    )
    outer_started = _javascript_time(outer.get("startedAt"), "attempt DB outer start")
    outer_completed = _javascript_time(
        outer.get("completedAt"), "attempt DB outer completion"
    )
    completed = _javascript_time(
        proof.get("completedAt"), "attempt DB proof completion"
    )
    if not (
        started
        == inner_started
        <= inner_completed
        == outer_started
        <= outer_completed
        == completed
    ):
        raise AttemptSealError("attempt DB cold proof chronology differs")
    return proof, proof_json.raw


# validate one exact target-produced non-database prestart projection
def _validate_prestart_projection(projection, prepared, raw_lifecycle, grant, spec):
    raw_start = raw_lifecycle["start"]
    api = projection.get("api") if isinstance(projection, dict) else None
    proof = projection.get("prestartProof") if isinstance(projection, dict) else None
    custody = projection.get("custody") if isinstance(projection, dict) else None
    cleanup_identity = (
        projection.get("cleanupIdentity") if isinstance(projection, dict) else None
    )
    process_identity = (
        projection.get("containerIdentities") if isinstance(projection, dict) else None
    )
    observation = (
        projection.get("prestartObservation") if isinstance(projection, dict) else None
    )
    authority = projection.get("authority") if isinstance(projection, dict) else None
    if (
        not isinstance(projection, dict)
        or set(projection)
        != {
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
        or projection.get("contractVersion")
        != "weather-native-exclusive-http-prestart-raw-projection/v1"
        or projection.get("attemptId") != grant["attemptId"]
        or projection.get("fixtureId") != grant["fixtureId"]
        or projection.get("lifecycleId") != raw_lifecycle["lifecycleId"]
        or projection.get("stratum") != spec["stratum"]
        or authority
        != {
            "nativeEligible": False,
            "officialTarget": None,
            "promotable": False,
            "reason": "prestart custody is not workload receipt authority",
        }
    ):
        raise AttemptSealError("attempt prestart projection authority differs")
    endpoint_prefix = "api" if spec["operationId"].startswith("api.") else "web"
    if (
        not isinstance(api, dict)
        or set(api)
        != {
            "bridgeIpv4",
            "cleanupIdentitySha256",
            "endpointIdSha256",
            "networkIdSha256",
            "port",
            "processIdentitySha256",
            "readyAt",
            "startedAt",
        }
        or api.get("port") != spec["remotePort"]
        or api.get("bridgeIpv4") != raw_start[f"{endpoint_prefix}InternalIPv4"]
        or api.get("endpointIdSha256")
        != _sha256(raw_start[f"{endpoint_prefix}InternalNetworkEndpointId"].encode())
        or api.get("networkIdSha256") != _sha256(raw_start["networkId"].encode())
        or any(
            not isinstance(api.get(field), str) or SHA256.fullmatch(api[field]) is None
            for field in (
                "cleanupIdentitySha256",
                "endpointIdSha256",
                "networkIdSha256",
                "processIdentitySha256",
            )
        )
        or _javascript_time(api.get("startedAt"), "attempt prestart process start")
        > _javascript_time(api.get("readyAt"), "attempt prestart ready")
        or prepared.get("api") != api
    ):
        raise AttemptSealError("attempt prestart API projection differs")
    if (
        not isinstance(proof, dict)
        or set(proof)
        != {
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
        or proof.get("contractVersion")
        != "weather-backend-native-exclusive-prestart-proof/v1"
        or proof.get("attemptId") != grant["attemptId"]
        or proof.get("fixtureId") != grant["fixtureId"]
        or proof.get("cleanupIdentitySha256") != api["cleanupIdentitySha256"]
        or proof.get("processIdentitySha256") != api["processIdentitySha256"]
        or proof.get("profile") != "api-web"
        or proof.get("rawStartSha256") != _sha256(raw_lifecycle["startRaw"])
        or proof.get("openingPacketSha256")
        != raw_start["exclusiveResourceV2"]["packets"][0]["packetSha256"]
        or proof.get("readyPacketSha256")
        != raw_start["exclusiveResourceV2"]["packets"][1]["packetSha256"]
        or proof.get("sliceRecordSha256") != raw_lifecycle["sliceRecordSha256"]
        or proof.get("sourceBindingSha256") != grant["sourceBindingSha256"]
        or proof.get("sourceReceiptSha256") != grant["liveReceiptSha256"]
        or proof.get("stratum") != spec["stratum"]
        or proof.get("webOrdinaryPagePrefetched") is not False
        or proof.get("webProductionMountsUsed") is not False
        or proof.get("webReadinessPaths") != ["/api/v1/health"]
        or any(
            not isinstance(proof.get(field), str)
            or SHA256.fullmatch(proof[field]) is None
            for field in (
                "openingPacketSha256",
                "readyPacketSha256",
                "sliceRecordSha256",
            )
        )
        or _javascript_time(proof.get("completedAt"), "attempt prestart completion")
        > _javascript_time(api["readyAt"], "attempt prestart ready")
        or prepared.get("prestartProof") != proof
    ):
        raise AttemptSealError("attempt prestart proof differs")
    cleanup_fields = (
        "fixtureId",
        "networkId",
        "apiContainerId",
        "postgresContainerId",
        "apiInternalNetworkEndpointId",
        "webContainerId",
        "webInternalNetworkEndpointId",
    )
    expected_cleanup = {field: raw_start[field] for field in cleanup_fields}
    if (
        cleanup_identity != expected_cleanup
        or _sha256(_canonical_payload(cleanup_identity)) != api["cleanupIdentitySha256"]
    ):
        raise AttemptSealError("attempt prestart cleanup identity differs")
    roles = (
        process_identity.get("roles") if isinstance(process_identity, dict) else None
    )
    expected_roles = {
        "api": (
            raw_start["apiContainerId"],
            raw_start["apiContainerName"],
            raw_start["serverImageId"],
        ),
        "postgres": (
            raw_start["postgresContainerId"],
            raw_start["postgresContainerName"],
            raw_start["postgresImageId"],
        ),
        "web": (
            raw_start["webContainerId"],
            raw_start["webContainerName"],
            raw_start["webImageId"],
        ),
    }
    if (
        not isinstance(process_identity, dict)
        or set(process_identity)
        != {
            "contractVersion",
            "fixtureId",
            "lifecycleId",
            "prestartObservationSha256",
            "roles",
        }
        or process_identity.get("contractVersion")
        != "weather-native-exclusive-http-process-identity/v1"
        or process_identity.get("fixtureId") != grant["fixtureId"]
        or process_identity.get("lifecycleId") != raw_lifecycle["lifecycleId"]
        or not isinstance(roles, dict)
        or set(roles) != {"api", "postgres", "web"}
    ):
        raise AttemptSealError("attempt prestart process identity differs")
    # bind each retained process role to the exact raw start identity
    for name, identity in expected_roles.items():
        role = roles[name]
        if (
            not isinstance(role, dict)
            or set(role)
            != {
                "binding",
                "containerId",
                "imageId",
                "name",
                "pid",
                "running",
                "startedAt",
            }
            or not isinstance(role.get("binding"), dict)
            or role.get("containerId") != identity[0]
            or role.get("name") != identity[1]
            or role.get("imageId") != identity[2]
            or type(role.get("pid")) is not int
            or role["pid"] <= 0
            or role.get("running") is not True
        ):
            raise AttemptSealError("attempt prestart process role differs")
        _javascript_time(role.get("startedAt"), "attempt prestart container start")
    if _sha256(_canonical_bytes(process_identity)) != api["processIdentitySha256"]:
        raise AttemptSealError("attempt prestart process digest differs")
    if (
        not isinstance(observation, dict)
        or set(observation)
        != {
            "closedAt",
            "contractVersion",
            "openedAt",
            "phase",
            "sliceRecordSha256",
            "waveSha256",
        }
        or observation.get("contractVersion")
        != "weather-native-exclusive-http-prestart-observation/v1"
        or observation.get("phase") != "workload"
        or observation.get("sliceRecordSha256") != proof["sliceRecordSha256"]
        or observation.get("waveSha256")
        != process_identity["prestartObservationSha256"]
        or not isinstance(observation.get("waveSha256"), str)
        or SHA256.fullmatch(observation["waveSha256"]) is None
        or _javascript_time(observation.get("openedAt"), "attempt observation open")
        > _javascript_time(observation.get("closedAt"), "attempt observation close")
    ):
        raise AttemptSealError("attempt prestart observation differs")
    if (
        not isinstance(custody, dict)
        or set(custody)
        != {
            "handoffSha256",
            "journalSha256",
            "openingPacketSha256",
            "readyPacketSha256",
            "sliceRecordSha256",
            "sourceBindingSha256",
        }
        or custody.get("handoffSha256") != _sha256(raw_lifecycle["startRaw"])
        or custody.get("openingPacketSha256") != proof["openingPacketSha256"]
        or custody.get("readyPacketSha256") != proof["readyPacketSha256"]
        or custody.get("sliceRecordSha256") != proof["sliceRecordSha256"]
        or custody.get("sourceBindingSha256") != grant["sourceBindingSha256"]
        or not isinstance(custody.get("journalSha256"), str)
        or SHA256.fullmatch(custody["journalSha256"]) is None
    ):
        raise AttemptSealError("attempt prestart custody differs")
    _reject_promotion(projection)
    return proof


# validate one strict client terminal row and its complete proof branch
def _validate_terminal_result(value, snapshot, grant, proof_kind):
    attempt_id = grant["attemptId"]
    fixture_id = grant["fixtureId"]
    spec = _attempt_spec(attempt_id)
    prestart = proof_kind == PRESTART_PROOF_KIND
    if spec["proofKind"] != proof_kind:
        raise AttemptSealError("attempt proof strategy differs")
    proof = None
    proof_raw = None
    # validate the physical source proof before its protocol use
    if not prestart:
        proof, proof_raw = _validate_db_proof(snapshot, fixture_id)
    raw_lifecycle = _validate_raw_lifecycle(snapshot, grant, fixture_id)
    prepared, cleaned, _start_packet = _validate_transport(
        snapshot, value, grant, spec, proof_raw
    )
    api = prepared["api"]
    raw_start = raw_lifecycle["start"]
    raw_stop = raw_lifecycle["stop"]
    endpoint_prefix = "api" if spec["operationId"].startswith("api.") else "web"
    # validate the prepared packet from the selected source branch
    if prestart:
        projection_record = snapshot.files.get("prestart-projection.json")
        if projection_record is None or projection_record.raw is None:
            raise AttemptSealError("attempt prestart projection is unavailable")
        projection = _parse_json(projection_record.raw, "attempt prestart projection")
        source_proof = _validate_prestart_projection(
            projection, prepared, raw_lifecycle, grant, spec
        )
        source_proof_sha256 = _sha256(_canonical_bytes(source_proof))
    else:
        source_proof = proof
        source_proof_sha256 = _sha256(proof_raw)
        cleanup_fields = (
            "fixtureId",
            "networkId",
            "apiContainerId",
            "postgresContainerId",
            "apiInternalNetworkEndpointId",
            "webContainerId",
            "webInternalNetworkEndpointId",
        )
        cleanup_identity = {field: raw_start[field] for field in cleanup_fields}
        expected_api = {
            "bridgeIpv4": raw_start[f"{endpoint_prefix}InternalIPv4"],
            "cleanupIdentitySha256": _sha256(_canonical_payload(cleanup_identity)),
            "endpointIdSha256": _sha256(
                raw_start[f"{endpoint_prefix}InternalNetworkEndpointId"].encode()
            ),
            "networkIdSha256": _sha256(raw_start["networkId"].encode()),
            "port": spec["remotePort"],
            "processIdentitySha256": _sha256(raw_lifecycle["startRaw"]),
            "readyAt": api.get("readyAt"),
            "startedAt": _helper_time(
                raw_start["startedAt"], "attempt raw start"
            ).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        }
        try:
            address = ipaddress.ip_address(expected_api["bridgeIpv4"])
            subnet = ipaddress.ip_network(raw_start[f"{endpoint_prefix}InternalSubnet"])
        except ValueError as error:
            raise AttemptSealError(
                "attempt prepared bridge identity differs"
            ) from error
        if (
            set(api)
            != {
                "bridgeIpv4",
                "cleanupIdentitySha256",
                "endpointIdSha256",
                "networkIdSha256",
                "port",
                "processIdentitySha256",
                "readyAt",
                "startedAt",
            }
            or api != expected_api
            or not address.is_private
            or address not in subnet
            or _javascript_time(api["startedAt"], "attempt prepared start")
            > _javascript_time(api["readyAt"], "attempt prepared ready")
        ):
            raise AttemptSealError("attempt DB prepared packet differs")
    expected_stopped = _helper_time(raw_stop["stoppedAt"], "attempt raw stop").strftime(
        "%Y-%m-%dT%H:%M:%S.000Z"
    )
    if cleaned.get("stoppedAt") != expected_stopped:
        raise AttemptSealError("attempt cleaned packet chronology differs")
    terminal_keys = {
        "attemptId",
        "cleanup",
        "coldProofSha256",
        "contractVersion",
        "controllerEvidence",
        "result",
        "type",
    }
    if prestart:
        terminal_keys.update({"preparationKind", "prestartProofSha256"})
    result = value.get("result")
    if (
        set(value) != terminal_keys
        or value.get("type") != "terminal"
        or value.get("contractVersion") != CLIENT_CONTRACT
        or value.get("attemptId") != attempt_id
        or value.get("coldProofSha256") != (None if prestart else source_proof_sha256)
        or value.get("cleanup") != {"code": None, "message": None, "status": "complete"}
        or (prestart and value.get("preparationKind") != spec["stratum"])
        or (prestart and value.get("prestartProofSha256") != source_proof_sha256)
        or not isinstance(result, dict)
        or set(result)
        != {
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
        or result.get("contractVersion") != HTTP_RESULT_CONTRACT
        or result.get("nativeEligibility") != "requires-external-proof-adjudication"
        or result.get("status") != "complete"
        or result.get("stopReason") is not None
    ):
        raise AttemptSealError("attempt client terminal envelope differs")
    attempts = result.get("attempts")
    attempt = attempts[0] if isinstance(attempts, list) and len(attempts) == 1 else None
    binding = result.get("binding")
    direct = binding.get("directConfiguration") if isinstance(binding, dict) else None
    bound_attempt = (
        direct["attempts"][0]
        if isinstance(direct, dict)
        and isinstance(direct.get("attempts"), list)
        and len(direct["attempts"]) == 1
        else None
    )
    expected_statuses = (
        bound_attempt.get("expectedStatuses")
        if isinstance(bound_attempt, dict)
        and isinstance(bound_attempt.get("expectedStatuses"), list)
        else []
    )
    completed = (
        isinstance(attempt, dict)
        and len(expected_statuses) == 1
        and attempt.get("terminalCategory") == "completed"
        and attempt.get("errorCategory") is None
        and attempt.get("semanticClassification") == "complete-html-or-json"
        and attempt.get("httpStatus") == expected_statuses[0]
    )
    http_error = (
        isinstance(attempt, dict)
        and len(expected_statuses) == 1
        and attempt.get("terminalCategory") == "error"
        and attempt.get("errorCategory") == "http"
        and attempt.get("semanticClassification") == "status-only"
        and type(attempt.get("httpStatus")) is int
        and attempt.get("httpStatus") not in expected_statuses
    )
    if (
        not isinstance(attempt, dict)
        or set(attempt)
        != {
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
        or attempt.get("attemptId") != attempt_id
        or attempt.get("operationId") != spec["operationId"]
        or attempt.get("stratum") != spec["stratum"]
        or attempt.get("runSlotId") != "run-slot-01"
        or attempt.get("preparationClassification") != spec["preparationClassification"]
        or not (completed or http_error)
        or type(attempt.get("elapsedNanoseconds")) is not int
        or attempt["elapsedNanoseconds"] < 0
        or attempt.get("requestBodyBytes") != 0
        or type(attempt.get("responseBodyBytes")) is not int
        or attempt["responseBodyBytes"] <= 0
    ):
        raise AttemptSealError("attempt HTTP terminal row differs")
    terminal_counts = {"completed": 0, "error": 0, "timeout": 0}
    terminal_counts[attempt["terminalCategory"]] = 1
    if (
        result.get("policy")
        != {
            "concurrency": 1,
            "maximumDurationMs": 28800000,
            "noRetries": True,
            "pacingMs": 500,
            "warmTimeoutMs": 60000,
        }
        or result.get("sourceAttemptIds") != [attempt_id]
        or result.get("terminalCounts") != terminal_counts
        or _javascript_time(result.get("startedAt"), "attempt result start")
        > _javascript_time(result.get("completedAt"), "attempt result completion")
        or result.get("comparison")
        != {
            "approvedBaselineSummarySha256": APPROVED_WARM_SUMMARY_SHA256,
            "approvedObservedPauseBoundaries": [1840, 2990, 4160, 5203, 5205, 5400],
            "approvedObservedPauseDurationMs": 252987,
            "approvedPausePolicy": APPROVED_PAUSE_POLICY,
            "approvedProcessBoundaryAfterAttempt": 741,
            "comparisonEligible": False,
            "limitation": COMPARISON_LIMITATION,
            "matchedPolicy": APPROVED_MATCHED_POLICY,
            "requiredProcessSegments": 2,
        }
    ):
        raise AttemptSealError("attempt HTTP policy or chronology differs")
    fixture_authority = {
        "contractVersion": "weather-backend-performance-direct-fixture-authority/v1",
        "fixtureId": fixture_id,
        "origin": "http://127.0.0.1:13001/",
        "sourceReceiptSha256": grant["liveReceiptSha256"],
    }
    lifecycle = {
        "attemptId": attempt_id,
        "cleanupIdentitySha256": api["cleanupIdentitySha256"],
        "contractVersion": "weather-backend-performance-direct-fixture-lifecycle/v1",
        "fixtureAuthoritySha256": _sha256(_canonical_bytes(fixture_authority)),
        "processIdentitySha256": api["processIdentitySha256"],
        "readyAt": api["readyAt"],
        "startedAt": api["startedAt"],
    }
    physical_proof = {
        "attemptId": attempt_id,
        "completedAt": source_proof["completedAt"],
        "contractVersion": "weather-backend-performance-direct-physical-proof/v1",
        "sourceContractVersion": source_proof["contractVersion"],
        "sourceProof": source_proof,
        "sourceProofSha256": source_proof_sha256,
    }
    preparation = {
        "fixtureAuthoritySha256": lifecycle["fixtureAuthoritySha256"],
        "lifecycleSha256": _sha256(_canonical_bytes(lifecycle)),
        "physicalProofSha256": _sha256(_canonical_bytes(physical_proof)),
        "sourceProofSha256": source_proof_sha256,
    }
    if result.get("preparationEvidence") != [preparation]:
        raise AttemptSealError("attempt preparation evidence differs")
    controller = value.get("controllerEvidence")
    controller_keys = {
        "cleanedPacketSha256",
        "endpointIdSha256",
        "knownHostsSha256",
        "networkIdSha256",
        "preparedPacketSha256",
        "remotePort",
    }
    if prestart:
        controller_keys.add("prestartProofSha256")
    if (
        not isinstance(controller, dict)
        or set(controller) != controller_keys
        or controller.get("cleanedPacketSha256") != _sha256(_canonical_bytes(cleaned))
        or controller.get("endpointIdSha256") != api["endpointIdSha256"]
        or not isinstance(controller.get("knownHostsSha256"), str)
        or SHA256.fullmatch(controller["knownHostsSha256"]) is None
        or controller.get("networkIdSha256") != api["networkIdSha256"]
        or controller.get("preparedPacketSha256") != _sha256(_canonical_bytes(prepared))
        or controller.get("remotePort") != spec["remotePort"]
        or (prestart and controller.get("prestartProofSha256") != source_proof_sha256)
    ):
        raise AttemptSealError("attempt controller evidence differs")
    if (
        not isinstance(binding, dict)
        or set(binding)
        != {
            "contractVersion",
            "directConfiguration",
            "executionClass",
            "role",
            "workloadIdentity",
            "workloadSource",
        }
        or binding.get("contractVersion")
        != "weather-backend-performance-direct-binding/v1"
        or binding.get("executionClass") != "caller-supplied-origin-read-only-http"
        or binding.get("role") != "baseline"
        or not isinstance(direct, dict)
        or set(direct)
        != {
            "attempts",
            "baseUrl",
            "contractVersion",
            "generation",
            "maximumResponseBytes",
            "resourceInterval",
            "role",
            "runId",
        }
        or direct.get("baseUrl") != "http://127.0.0.1:13001/"
        or direct.get("contractVersion")
        != "weather-backend-performance-direct-input/v1"
        or direct.get("generation") != "node-v1"
        or direct.get("maximumResponseBytes") != 16 * 1024 * 1024
        or direct.get("resourceInterval") is not None
        or direct.get("role") != "baseline"
        or direct.get("runId") != ("native-cold-" + attempt_id.replace(":", "."))[:128]
        or not isinstance(bound_attempt, dict)
        or set(bound_attempt)
        != {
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
        or _sha256(_canonical_bytes(bound_attempt)) != grant["attemptRowSha256"]
        or bound_attempt.get("attemptId") != attempt_id
        or bound_attempt.get("operationId") != spec["operationId"]
        or bound_attempt.get("runSlotId") != "run-slot-01"
        or bound_attempt.get("stratum") != spec["stratum"]
        or bound_attempt.get("timeoutMs") != 30000
        or not isinstance(bound_attempt.get("expectedStatuses"), list)
        or len(bound_attempt["expectedStatuses"]) != 1
        or type(bound_attempt["expectedStatuses"][0]) is not int
        or not isinstance(bound_attempt.get("method"), str)
        or not isinstance(bound_attempt.get("path"), str)
        or not bound_attempt["path"].startswith("/")
        or not isinstance(bound_attempt.get("headers"), dict)
    ):
        raise AttemptSealError("attempt direct source binding differs")
    workload_identity = {
        "attempts": [bound_attempt],
        "functionalDefinitionSha256": FUNCTIONAL_DEFINITION_SHA256,
        "functionalScheduleVersion": FUNCTIONAL_SCHEDULE_VERSION,
        "maximumResponseBytes": 16 * 1024 * 1024,
        "workloadSha256": WORKLOAD_SHA256,
    }
    if binding.get("workloadIdentity") != {
        "algorithm": "SHA-256",
        "value": _sha256(_canonical_payload(workload_identity)),
    } or binding.get("workloadSource") != {
        "functionalDefinitionSha256": FUNCTIONAL_DEFINITION_SHA256,
        "functionalScheduleVersion": FUNCTIONAL_SCHEDULE_VERSION,
        "selectedAttemptCount": 1,
        "workloadSha256": WORKLOAD_SHA256,
    }:
        raise AttemptSealError("attempt workload binding differs")
    receipts = result.get("operationReceipts")
    receipt = receipts[0] if isinstance(receipts, list) and len(receipts) == 1 else None
    if (
        not isinstance(receipt, dict)
        or set(receipt)
        != {
            "attemptDenominator",
            "evidenceClass",
            "nativeEligible",
            "operationStratum",
            "sourceBinding",
            "terminalCounts",
        }
        or receipt.get("attemptDenominator")
        != {"observedAttempts": 1, "plannedAttempts": 1}
        or receipt.get("evidenceClass") != "physical-http-unadjudicated"
        or receipt.get("nativeEligible") is not False
        or receipt.get("operationStratum")
        != {
            "observedAttempts": 1,
            "operationId": spec["operationId"],
            "stratum": spec["stratum"],
        }
        or receipt.get("terminalCounts") != terminal_counts
        or receipt.get("sourceBinding")
        != {
            "preparationEvidenceSha256": _sha256(_canonical_bytes([preparation])),
            "sourceAttemptIds": [attempt_id],
        }
    ):
        raise AttemptSealError("attempt operation receipt differs")
    _reject_promotion(value)
    return raw_lifecycle


# validate semantic replay and the retained raw-output summary together
def _validate_semantic_custody(
    summary,
    semantic,
    snapshot,
    fixture_id,
    source_binding_sha256,
    raw_lifecycle,
):
    summary_keys = {
        "contractVersion",
        "nativeEligible",
        "officialTarget",
        "rawOutputSha256s",
        "semanticResourceGate",
    }
    semantic_keys = {
        "contractVersion",
        "fixtureId",
        "lifecycleId",
        "nativeEligible",
        "officialTarget",
        "rawOutputSha256s",
        "resourceSequence",
        "sourceBindingSha256",
    }
    hashes = summary.get("rawOutputSha256s") if isinstance(summary, dict) else None
    authority = (
        semantic.get("resourceSequence", {}).get("authority")
        if isinstance(semantic, dict)
        and isinstance(semantic.get("resourceSequence"), dict)
        else None
    )
    sequence = semantic.get("resourceSequence") if isinstance(semantic, dict) else None
    parent_summaries = (
        sequence.get("parentSummaries") if isinstance(sequence, dict) else None
    )
    # require exact paired semantic custody documents
    if (
        not isinstance(summary, dict)
        or set(summary) != summary_keys
        or summary.get("contractVersion")
        != "weather-native-benchmark-client-raw-custody/v1"
        or summary.get("nativeEligible") is not False
        or summary.get("officialTarget") is not None
        or summary.get("semanticResourceGate") != SEMANTIC_GATE
        or not isinstance(hashes, list)
        or len(hashes) != 2
        or any(
            not isinstance(value, str) or SHA256.fullmatch(value) is None
            for value in hashes
        )
        or len(set(hashes)) != 2
        or not isinstance(semantic, dict)
        or set(semantic) != semantic_keys
        or semantic.get("contractVersion") != RAW_CUSTODY_CONTRACT
        or semantic.get("fixtureId") != fixture_id
        or semantic.get("nativeEligible") is not False
        or semantic.get("officialTarget") is not None
        or semantic.get("rawOutputSha256s") != hashes
        or not isinstance(semantic.get("lifecycleId"), str)
        or semantic["lifecycleId"] != raw_lifecycle["lifecycleId"]
        or not isinstance(semantic.get("sourceBindingSha256"), str)
        or semantic.get("sourceBindingSha256") != source_binding_sha256
        or not isinstance(sequence, dict)
        or set(sequence)
        != {
            "authority",
            "contractVersion",
            "fixtureId",
            "lifecycleId",
            "parentSummaries",
            "peakAggregation",
            "sliceRecordSha256",
            "waves",
        }
        or sequence.get("contractVersion")
        != "weather-native-exclusive-parent-resource-sequence/v1"
        or sequence.get("fixtureId") != fixture_id
        or sequence.get("lifecycleId") != raw_lifecycle["lifecycleId"]
        or sequence.get("sliceRecordSha256") != raw_lifecycle["sliceRecordSha256"]
        or sequence.get("waves") != raw_lifecycle["waves"]
        or sequence.get("peakAggregation")
        != "fresh-parent-only; component peaks are never summed"
        or authority
        != {
            "nativeEligible": False,
            "physicalCapture": True,
            "promotable": False,
            "reason": "worker and exact workload receipt authority are not yet bound",
        }
        or not isinstance(parent_summaries, dict)
        or set(parent_summaries) != {"api", "postgres", "web"}
        or any(
            not isinstance(value, dict)
            or set(value)
            != {
                "freshParentLifetimePeakBytes",
                "lifetimeCpuDelta",
                "lifetimeMemoryEventsDelta",
                "steadyMemoryCurrentBytes",
                "workloadCpuDelta",
                "workloadMemoryEventsDelta",
            }
            for value in parent_summaries.values()
        )
    ):
        raise AttemptSealError("attempt semantic resource custody differs")
    recorder_hashes = _validate_raw_recorder(
        snapshot, fixture_id, source_binding_sha256
    )
    # bind both semantic documents to the recorder's ordered raw outputs
    if recorder_hashes != hashes:
        raise AttemptSealError("attempt raw output custody differs")
    _reject_promotion(summary)
    _reject_promotion(semantic)
    return hashes


# replay the exact two-output raw recorder chain without invoking its producer
def _validate_raw_recorder(snapshot, fixture_id, source_binding_sha256):
    expected_members = {
        "raw-controller/manifest.json",
        "raw-controller/0000.intent.json",
        "raw-controller/0000.raw.bin",
        "raw-controller/0000.result.json",
        "raw-controller/0001.intent.json",
        "raw-controller/0001.raw.bin",
        "raw-controller/0001.result.json",
    }
    actual_members = {
        path for path in snapshot.files if path.startswith("raw-controller/")
    }
    # require the complete start-to-stop recorder closure and no foreign leaf
    if actual_members != expected_members:
        raise AttemptSealError("attempt raw recorder membership differs")
    manifest_record = snapshot.files["raw-controller/manifest.json"]
    # require a captured manifest body
    if manifest_record.raw is None:
        raise AttemptSealError("attempt raw recorder manifest is unavailable")
    manifest = _parse_json(manifest_record.raw, "attempt raw recorder manifest")
    identity_keys = {
        "captureId",
        "fixtureId",
        "sourceBindingSha256",
        "clientReceiptSha256",
        "controllerSha256",
    }
    identity = {key: manifest.get(key) for key in identity_keys}
    # bind recorder identity to the outer grant
    if (
        set(manifest) != {"contractVersion", *identity_keys}
        or manifest.get("contractVersion")
        != "weather-native-benchmark-client-raw-manifest/v1"
        or manifest.get("fixtureId") != fixture_id
        or manifest.get("sourceBindingSha256") != source_binding_sha256
        or not isinstance(manifest.get("captureId"), str)
        or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", manifest["captureId"])
        is None
        or any(
            not isinstance(manifest.get(field), str)
            or SHA256.fullmatch(manifest[field]) is None
            for field in ("clientReceiptSha256", "controllerSha256")
        )
    ):
        raise AttemptSealError("attempt raw recorder identity differs")
    identity_sha256 = _sha256(_canonical_bytes(identity))
    previous = None
    raw_hashes = []
    # replay the exact linked start and stop result records
    for ordinal, phase in enumerate(("start", "stop")):
        prefix = f"raw-controller/{ordinal:04d}"
        intent_record = snapshot.files[f"{prefix}.intent.json"]
        result_record = snapshot.files[f"{prefix}.result.json"]
        raw_record = snapshot.files[f"{prefix}.raw.bin"]
        # require captured linked receipt bodies
        if intent_record.raw is None or result_record.raw is None:
            raise AttemptSealError("attempt raw recorder receipt is unavailable")
        intent = _parse_json(
            intent_record.raw, f"attempt raw recorder intent {ordinal}"
        )
        result = _parse_json(
            result_record.raw, f"attempt raw recorder result {ordinal}"
        )
        # require exact ordered intent linkage
        if intent != {
            "contractVersion": "weather-native-benchmark-client-raw-intent/v1",
            "identitySha256": identity_sha256,
            "ordinal": ordinal,
            "phase": phase,
            "previousResultSha256": previous,
        }:
            raise AttemptSealError("attempt raw recorder intent chain differs")
        # require successful retained output classification
        if (
            set(result)
            != {
                "completed",
                "contractVersion",
                "exitCode",
                "intentSha256",
                "ordinal",
                "phase",
                "previousResultSha256",
                "rawBytes",
                "rawSha256",
                "rawStored",
                "status",
                "stderrSha256",
            }
            or result.get("completed") is not True
            or result.get("contractVersion")
            != "weather-native-benchmark-client-raw-result/v1"
            or result.get("exitCode") != 0
            or result.get("intentSha256") != intent_record.sha256
            or result.get("ordinal") != ordinal
            or result.get("phase") != phase
            or result.get("previousResultSha256") != previous
            or result.get("rawBytes") != raw_record.size
            or raw_record.size <= 0
            or result.get("rawSha256") != raw_record.sha256
            or result.get("rawStored") is not True
            or result.get("status") != "success"
            or result.get("stderrSha256") != _sha256(b"")
        ):
            raise AttemptSealError("attempt raw recorder result chain differs")
        previous = result_record.sha256
        raw_hashes.append(raw_record.sha256)
    return raw_hashes


# validate one complete sealed nonpromotable attempt tree
def validate_attempt_seal(
    attempt_root,
    *,
    expected_grant_raw,
    expected_attempt_id,
    expected_fixture_id,
    proof_kind,
    expected_phase_gate,
):
    # reject incomplete or cross-strategy caller authority
    if (
        type(expected_grant_raw) is not bytes
        or not isinstance(expected_attempt_id, str)
        or ATTEMPT_ID.fullmatch(expected_attempt_id) is None
        or not isinstance(expected_fixture_id, str)
        or FIXTURE_ID.fullmatch(expected_fixture_id) is None
        or not isinstance(proof_kind, str)
        or proof_kind not in PROOF_KINDS
        or not isinstance(expected_phase_gate, str)
        or expected_phase_gate not in PHASE_GATES
    ):
        raise AttemptSealError("attempt seal expected identity differs")
    expected_spec = _attempt_spec(expected_attempt_id)
    if expected_spec["proofKind"] != proof_kind:
        raise AttemptSealError("attempt seal expected identity differs")
    try:
        root = Path(attempt_root)
    except TypeError as error:
        raise AttemptSealError("attempt evidence root path differs") from error
    try:
        # reject relative roots and every symlinked path spelling
        if not root.is_absolute() or root.resolve(strict=True) != root:
            raise AttemptSealError("attempt evidence root is not canonical")
        opening = root.lstat()
        # require exact owner-only root authority
        if (
            not stat.S_ISDIR(opening.st_mode)
            or opening.st_uid != os.geteuid()
            or stat.S_IMODE(opening.st_mode) != 0o700
        ):
            raise AttemptSealError("attempt evidence root is not owner-private")
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except AttemptSealError:
        raise
    except (OSError, RuntimeError) as error:
        raise AttemptSealError("attempt evidence root could not be pinned") from error
    try:
        opened = os.fstat(descriptor)
        # freeze the opened root identity
        if _identity(opened) != _identity(opening):
            raise AttemptSealError("attempt evidence root changed while opening")
        first = _scan_tree(descriptor)
        second = _scan_tree(descriptor)
        # require two identical full observations before interpreting evidence
        if first != second:
            raise AttemptSealError("attempt evidence tree changed during validation")
        published = root.lstat()
        final = os.fstat(descriptor)
        # reject root replacement across both scans
        if _identity(published) != _identity(opening) or _identity(final) != _identity(
            opening
        ):
            raise AttemptSealError("attempt evidence root changed during validation")
    except AttemptSealError:
        raise
    except OSError as error:
        raise AttemptSealError(
            "attempt evidence tree changed during validation"
        ) from error
    finally:
        os.close(descriptor)
    records, raw_seal_sha256 = _validate_seal(first)
    required = {
        "phase-grant.json",
        "terminal.json",
        "terminal-result.json",
        "raw-custody-summary.json",
        "semantic-resource-proof.json",
    }
    # require all summary-bearing root members
    if not required <= set(first.files):
        raise AttemptSealError("attempt evidence required member is missing")
    grant_raw = first.files["phase-grant.json"].raw
    # require the captured grant body
    if grant_raw is None:
        raise AttemptSealError("attempt phase grant is unavailable")
    grant = _validate_grant(
        grant_raw,
        expected_grant_raw,
        expected_attempt_id,
        expected_fixture_id,
        proof_kind,
        expected_phase_gate,
    )
    terminal = _parse_json(first.files["terminal.json"].raw, "attempt terminal")
    terminal_result = _parse_json(
        first.files["terminal-result.json"].raw, "attempt client terminal"
    )
    raw_summary = _parse_json(
        first.files["raw-custody-summary.json"].raw,
        "attempt raw custody summary",
    )
    semantic = _parse_json(
        first.files["semantic-resource-proof.json"].raw,
        "attempt semantic resource proof",
    )
    _validate_controller_terminal(
        terminal,
        expected_attempt_id,
        expected_fixture_id,
        proof_kind,
        expected_phase_gate,
    )
    raw_lifecycle = _validate_terminal_result(terminal_result, first, grant, proof_kind)
    raw_hashes = _validate_semantic_custody(
        raw_summary,
        semantic,
        first,
        expected_fixture_id,
        grant["sourceBindingSha256"],
        raw_lifecycle,
    )
    cold_names = {
        path
        for path in first.files
        if PurePosixPath(path).name.startswith(
            ("cold-proof", "proof-owner-claim", "proof-cleanup")
        )
    }
    # require exact proof presence or absence for the selected strategy
    if proof_kind == PRESTART_PROOF_KIND and cold_names:
        raise AttemptSealError("non-database attempt contains DB cold-proof evidence")
    if (
        proof_kind == DB_PROOF_KIND
        and not {
            "cold-proof.json",
            "cold-proof.stdout",
            "cold-proof.stderr",
            "cold-proof-command.json",
        }
        <= cold_names
    ):
        raise AttemptSealError("database attempt cold-proof custody is incomplete")
    summary = {
        "attemptId": expected_attempt_id,
        "contractVersion": CONTRACT_VERSION,
        "fixtureId": expected_fixture_id,
        "nativeEligible": False,
        "officialTarget": None,
        "phaseGate": expected_phase_gate,
        "phaseGrantSha256": first.files["phase-grant.json"].sha256,
        "proofKind": proof_kind,
        "rawCustodySummarySha256": first.files["raw-custody-summary.json"].sha256,
        "rawOutputSha256s": raw_hashes,
        "rawSealSha256": raw_seal_sha256,
        "sealedMemberCount": len(records),
        "sealedMemberSetSha256": _sha256(
            _canonical_bytes(
                [
                    {
                        "path": path,
                        "sha256": records[path],
                        "size": first.files[path].size,
                    }
                    # retain the exact lexical seal-member order
                    for path in sorted(records)
                ]
            )
        ),
        "semanticResourceProofSha256": first.files[
            "semantic-resource-proof.json"
        ].sha256,
        "terminalResultSha256": first.files["terminal-result.json"].sha256,
        "terminalSha256": first.files["terminal.json"].sha256,
        "totalEvidenceBytes": first.total_bytes,
    }
    _reject_promotion(summary)
    return summary


__all__ = [
    "DB_PROOF_KIND",
    "PRESTART_PROOF_KIND",
    "AttemptSealError",
    "validate_attempt_seal",
]
