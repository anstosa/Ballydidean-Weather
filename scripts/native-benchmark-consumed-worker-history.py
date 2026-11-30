#!/usr/bin/env python3
"""Retain exact custody evidence while rebuilding one consumed worker fixture."""

import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import stat
from datetime import datetime, timezone
from pathlib import Path

FIXTURE_BASE = Path("/var/lib/weather-native-benchmark")
AUTHORITY_OWNER = (0, 0)
MARKER_NAME = ".fixture-marker.json"
GUARD_NAME = ".worker-current-restore-required.json"
HANDOFF_NAME = ".restore-handoff.json"
ADMISSION_NAME = ".storage-admission.json"
RESET_ADMISSION_NAME = ".worker-current-reset-admission.json"
MAX_ARTIFACT_BYTES = 65536
FIXTURE_ID_RE = re.compile(r"rust-rewrite-[0-9a-f]{16}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
IMAGE_ID_RE = re.compile(r"sha256:[0-9a-f]{64}")
IMAGE_REFERENCE_RE = re.compile(r"[^\s:@/]+(?:/[^\s:@/]+)*@sha256:[0-9a-f]{64}")
SAMPLE_HASH_RE = re.compile(r"[0-9a-f]{32}")
LIFECYCLE_ID_RE = re.compile(r"rust-rewrite-[0-9a-f]{16}:[0-9a-f]{32}")
SECRET_DIRECTORY_RE = re.compile(r"\.restore-secrets-[0-9a-f]{16}")
# define the fixed fixture volume slots
VOLUME_SUFFIXES = tuple(f"slot-{index:02d}" for index in range(1, 6))
PRODUCER_SOURCE_NAMES_V1 = (
    "native-benchmark-fixture-restore.py",
    "native-benchmark-consumed-worker-reset.py",
    "native-benchmark-consumed-worker-history.py",
    "native-benchmark-storage-admission.py",
)
PRODUCER_SOURCE_NAMES_V2 = (
    *PRODUCER_SOURCE_NAMES_V1,
    "native-benchmark-retention-extension.py",
)
PRODUCER_SOURCE_NAMES = PRODUCER_SOURCE_NAMES_V2
SOURCE_CONTRACTS = {
    "reset-intent": {
        1: "weather-native-worker-current-reset-intent/v1",
        2: "weather-native-worker-current-reset-intent/v2",
    },
    "reset-complete": {
        1: "weather-native-worker-current-reset-complete/v1",
        2: "weather-native-worker-current-reset-complete/v2",
    },
    "restore-intent": {
        1: "weather-native-worker-current-restore-intent/v1",
        2: "weather-native-worker-current-restore-intent/v2",
    },
    "verified-storage": {
        1: "weather-native-worker-current-verified-storage/v1",
        2: "weather-native-worker-current-verified-storage/v2",
    },
    "completion": {
        1: "weather-native-worker-current-restore-completion/v1",
        2: "weather-native-worker-current-restore-completion/v2",
    },
}
CURRENT_SOURCE_VERSION = 2
MARKER_KEYS = {
    "schemaVersion",
    "kind",
    "fixtureId",
    "fixtureRoot",
    "backingFile",
    "mountpoint",
    "volumeRoot",
    "volumeNamespacePrefix",
}
GUARD_KEYS = {
    "contractVersion",
    "fixtureId",
    "fixtureRoot",
    "lifecycleId",
    "restoreHandoffSha256",
    "volumeName",
    "createdAt",
    "nativeEligible",
    "officialTarget",
}
HANDOFF_KEYS = {
    "schemaVersion",
    "kind",
    "fixtureId",
    "fixtureRoot",
    "volumeName",
    "volumeDevice",
    "databaseName",
    "imageId",
    "imageRepoDigest",
    "archiveSha256",
    "sourceArchiveCiphertextSha256",
    "markerSha256",
    "admissionReceiptSha256",
    "approvedCapSha256",
    "approvedCapExpiresAt",
    "expectationSha256",
    "expectedLedgerSha256",
    "actualLedgerSha256",
    "counts",
    "sampleHash",
    "serverVersionNum",
    "configSha256",
    "credentialDirectory",
    "credentialManifestSha256",
    "completedAt",
}
INTENT_KEYS = {
    "contractVersion",
    "fixtureId",
    "fixtureRoot",
    "markerSha256",
    "targetVolume",
    "guardSha256",
    "priorHandoffSha256",
    "priorAdmissionSha256",
    "resetAdmissionSha256",
    "producerSourceSha256s",
    "cleanupProof",
    "inventoryProof",
    "createdAt",
    "nativeEligible",
    "officialTarget",
}
RESET_COMPLETE_KEYS = {
    "contractVersion",
    "fixtureId",
    "fixtureRoot",
    "markerSha256",
    "targetVolume",
    "guardSha256",
    "priorHandoffSha256",
    "resetIntentSha256",
    "producerSourceSha256s",
    "resetResult",
    "completedAt",
    "nativeEligible",
    "officialTarget",
}
RESTORE_INTENT_KEYS = {
    "contractVersion",
    "fixtureId",
    "fixtureRoot",
    "markerSha256",
    "targetVolume",
    "guardSha256",
    "priorHandoffSha256",
    "resetIntentSha256",
    "resetCompleteSha256",
    "postResetAdmissionSha256",
    "postResetAdmissionRawBase64",
    "producerSourceSha256s",
    "emptyProof",
    "cleanupProof",
    "createdAt",
    "nativeEligible",
    "officialTarget",
}
VERIFIED_STORAGE_KEYS = {
    "contractVersion",
    "fixtureId",
    "fixtureRoot",
    "markerSha256",
    "targetVolume",
    "guardSha256",
    "priorHandoffSha256",
    "resetIntentSha256",
    "resetCompleteSha256",
    "restoreIntentSha256",
    "postResetAdmissionSha256",
    "newHandoffSha256",
    "newHandoffRawBase64",
    "producerSourceSha256s",
    "detachedStorageProof",
    "recordedAt",
    "nativeEligible",
    "officialTarget",
}
DETACHED_STORAGE_KEYS = {
    "schemaVersion",
    "kind",
    "fixtureId",
    "volumeName",
    "volumeDevice",
    "markerIdentitySha256",
    "databaseOwner",
    "rootIdentity",
    "parentIdentity",
    "mountIdentity",
    "inventorySha256",
    "entryCount",
    "logicalBytes",
    "allocatedBytes",
    "limits",
    "planSha256",
}
FILE_IDENTITY_KEYS = {
    "allocatedBytes",
    "changedNs",
    "device",
    "gid",
    "inode",
    "links",
    "mode",
    "modifiedNs",
    "size",
    "type",
    "uid",
}
MOUNT_IDENTITY_KEYS = {
    "device",
    "filesystemType",
    "lineSha256",
    "mountId",
    "mountpoint",
    "parentId",
    "root",
    "source",
}
COMPLETION_KEYS = {
    "contractVersion",
    "fixtureId",
    "fixtureRoot",
    "markerSha256",
    "targetVolume",
    "guardSha256",
    "priorHandoffSha256",
    "resetIntentSha256",
    "resetCompleteSha256",
    "restoreIntentSha256",
    "verifiedStorageSha256",
    "restoredHandoffSha256",
    "producerSourceSha256s",
    "completedAt",
    "nativeEligible",
    "officialTarget",
}
FAILURE_KEYS = {
    "contractVersion",
    "fixtureId",
    "fixtureRoot",
    "markerSha256",
    "targetVolume",
    "guardSha256",
    "priorHandoffSha256",
    "resetIntentSha256",
    "resetCompleteSha256",
    "restoreIntentSha256",
    "verifiedStorageSha256",
    "restoredHandoffSha256",
    "failure",
    "recordedAt",
    "nativeEligible",
    "officialTarget",
}
CONTEXT_KEYS = {
    "fixtureRoot",
    "marker",
    "markerSha256",
    "targetVolume",
    "guard",
    "guardRaw",
    "guardSha256",
    "priorHandoff",
    "priorHandoffRaw",
    "priorHandoffSha256",
    "rootHandoffState",
    "restoreIntentSha256",
    "verifiedStorageSha256",
    "restoredHandoffSha256",
    "failureSha256",
    "producerSourceSha256s",
    "historyState",
    "historyPaths",
}


class HistoryError(RuntimeError):
    """Report one bounded consumed-worker custody failure."""


# hash one byte sequence
def bytes_sha256(raw):
    return hashlib.sha256(raw).hexdigest()


# encode one canonical private json artifact
def canonical_json(payload):
    try:
        raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    except (TypeError, ValueError) as error:
        raise HistoryError("private artifact is not bounded JSON") from error
    # reject evidence that exceeds the fixed custody bound
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise HistoryError("private artifact exceeds the custody bound")
    return raw


# return one utc receipt timestamp
def utc_timestamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# require one exact sha256 value
def require_sha256(value, description):
    # reject non-string and malformed digests
    if not isinstance(value, str) or SHA256_RE.fullmatch(value) is None:
        raise HistoryError(f"{description} must be one lowercase sha256")
    return value


# identify one exact sha256 without raising on hostile json types
def is_sha256(value):
    return isinstance(value, str) and SHA256_RE.fullmatch(value) is not None


# require one exact object key set
def require_exact_keys(payload, expected, description):
    # reject open or drifting receipt schemas
    if not isinstance(payload, dict) or set(payload) != expected:
        raise HistoryError(f"{description} keys differ")


# parse one retained utc timestamp
def parse_timestamp(value, description, isoformat=False):
    # parse the guard's timezone-aware isoformat value
    if isoformat:
        try:
            parsed = datetime.fromisoformat(value) if isinstance(value, str) else None
        except ValueError as error:
            raise HistoryError(f"{description} is invalid") from error
        # require an explicit utc offset
        if (
            parsed is None
            or parsed.tzinfo is None
            or parsed.utcoffset().total_seconds() != 0
        ):
            raise HistoryError(f"{description} must be timezone-aware UTC")
        return parsed
    # parse the restore and history receipt format
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except (TypeError, ValueError) as error:
        raise HistoryError(f"{description} must use YYYY-MM-DDTHH:MM:SSZ") from error
    return parsed


# validate one bounded json proof recursively
def validate_json_value(value, description, depth=0):
    # cap nesting before traversing caller evidence
    if depth > 8:
        raise HistoryError(f"{description} is nested too deeply")
    # validate one proof object
    if isinstance(value, dict):
        # cap object width and require bounded string keys
        if len(value) > 256 or any(
            not isinstance(key, str) or not key or len(key) > 128 for key in value
        ):
            raise HistoryError(f"{description} has invalid object keys")
        # validate each retained member
        for key, member in value.items():
            validate_json_value(member, f"{description}.{key}", depth + 1)
        return
    # validate one proof list
    if isinstance(value, list):
        # cap list width
        if len(value) > 256:
            raise HistoryError(f"{description} has too many entries")
        # validate each retained entry
        for index, member in enumerate(value):
            validate_json_value(member, f"{description}[{index}]", depth + 1)
        return
    # accept only stable scalar json values
    if value is None or isinstance(value, (bool, int)):
        return
    # accept bounded strings
    if isinstance(value, str) and len(value) <= 32768:
        return
    raise HistoryError(f"{description} contains an unsupported value")


# require one canonical private path
def require_path(path, description, kind, owner=None, mode=None):
    # use production root custody unless a controlled test owner is installed
    required_owner = AUTHORITY_OWNER if owner is None else owner
    try:
        metadata = path.lstat()
    except OSError as error:
        raise HistoryError(f"{description} is unavailable") from error
    # reject every path alias
    if stat.S_ISLNK(metadata.st_mode):
        raise HistoryError(f"{description} must not be a symlink")
    # require the selected kind
    if kind == "directory" and not stat.S_ISDIR(metadata.st_mode):
        raise HistoryError(f"{description} must be a directory")
    # require one regular artifact
    if kind == "file" and not stat.S_ISREG(metadata.st_mode):
        raise HistoryError(f"{description} must be a regular file")
    # bind private ownership
    if (
        required_owner is not None
        and (
            metadata.st_uid,
            metadata.st_gid,
        )
        != required_owner
    ):
        raise HistoryError(f"{description} ownership differs")
    # bind exact permission bits
    if mode is not None and stat.S_IMODE(metadata.st_mode) != mode:
        raise HistoryError(f"{description} mode differs")
    return metadata


# read one stable root-private json artifact with its exact bytes
def read_private_json_raw(path, description):
    metadata = require_path(path, description, "file", mode=0o600)
    # reject aliases and oversized authority files
    if (
        metadata.st_nlink != 1
        or metadata.st_size > MAX_ARTIFACT_BYTES
        or path.resolve(strict=True) != path
    ):
        raise HistoryError(f"{description} must be one canonical private file")
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        opened = os.fstat(descriptor)
        # bind the opened inode to the inspected path
        if (
            opened.st_dev,
            opened.st_ino,
            opened.st_size,
            opened.st_nlink,
        ) != (
            metadata.st_dev,
            metadata.st_ino,
            metadata.st_size,
            metadata.st_nlink,
        ):
            raise HistoryError(f"{description} changed during validation")
        chunks = []
        remaining = MAX_ARTIFACT_BYTES + 1
        # complete one bounded read
        while remaining:
            chunk = os.read(descriptor, min(65536, remaining))
            # stop at eof
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        final = os.fstat(descriptor)
        # reject concurrent mutation or substitution
        if (
            len(raw) != metadata.st_size
            or len(raw) > MAX_ARTIFACT_BYTES
            or (
                final.st_dev,
                final.st_ino,
                final.st_size,
                final.st_mtime_ns,
                final.st_ctime_ns,
                final.st_nlink,
            )
            != (
                metadata.st_dev,
                metadata.st_ino,
                metadata.st_size,
                metadata.st_mtime_ns,
                metadata.st_ctime_ns,
                metadata.st_nlink,
            )
        ):
            raise HistoryError(f"{description} changed during validation")
    finally:
        os.close(descriptor)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise HistoryError(f"{description} is not valid JSON") from error
    # require one object at every custody boundary
    if not isinstance(payload, dict):
        raise HistoryError(f"{description} must be a JSON object")
    return payload, raw, bytes_sha256(raw)


# read one optional private artifact without accepting aliases
def read_optional_private_json_raw(path, description):
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise HistoryError(f"{description} cannot be inspected") from error
    return read_private_json_raw(path, description)


# fsync one artifact directory
def fsync_directory(parent):
    descriptor = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


# stage one exact private byte sequence beside its destination
def stage_private_raw(path, raw):
    temporary = path.parent / (
        f".worker-history-tmp-{os.getpid()}-{secrets.token_hex(8)}"
    )
    descriptor = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW,
        0o600,
    )
    try:
        offset = 0
        # complete every durable write
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            # reject stalled storage
            if written <= 0:
                raise HistoryError("private artifact write made no progress")
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return temporary


# create one immutable private artifact or verify its exact existing bytes
def create_once_raw(path, raw, description, allow_existing_exact=True):
    existing = read_optional_private_json_raw(path, description)
    # handle an already durable artifact explicitly
    if existing is not None:
        # reject every prior artifact when replay is forbidden
        if not allow_existing_exact:
            raise HistoryError(f"{description} already exists")
        # accept only the same exact retained bytes
        if existing[1] != raw:
            raise HistoryError(f"{description} bytes differ")
        return existing[2]
    temporary = stage_private_raw(path, raw)
    try:
        # publish without overwriting any competing evidence
        os.link(temporary, path, follow_symlinks=False)
        temporary.unlink()
        fsync_directory(path.parent)
    except BaseException:
        # remove only this invocation's known staging file
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise
    retained = read_private_json_raw(path, description)
    # require the durable destination to retain the staged bytes
    if retained[1] != raw:
        raise HistoryError(f"{description} changed after creation")
    return retained[2]


# atomically replace one exact current private artifact
def replace_exact_raw(path, expected_raw, new_raw, description):
    current = read_private_json_raw(path, description)
    # refuse replacement of any unrecognized current handoff
    if current[1] != expected_raw:
        raise HistoryError(f"{description} changed before replacement")
    temporary = stage_private_raw(path, new_raw)
    try:
        # recheck immediately before the atomic replacement
        current = read_private_json_raw(path, description)
        # reject a last-moment handoff change
        if current[1] != expected_raw:
            raise HistoryError(f"{description} changed before replacement")
        os.replace(temporary, path)
        fsync_directory(path.parent)
    except BaseException:
        # remove only this invocation's known staging file
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise


# remove one exact private artifact after final durable proof
def unlink_exact_raw(path, expected_raw, description):
    current = read_private_json_raw(path, description)
    # refuse removal of changed authority
    if current[1] != expected_raw:
        raise HistoryError(f"{description} changed before removal")
    os.unlink(path)
    fsync_directory(path.parent)


# resolve one explicit source-bearing history contract version
def source_contract_version(contract_version, stage):
    contracts = SOURCE_CONTRACTS.get(stage)
    # reject unknown stage names before inspecting version text
    if contracts is None:
        raise HistoryError("producer source contract stage differs")
    # accept only one exact documented version
    for version, expected in contracts.items():
        if contract_version == expected:
            return version
    raise HistoryError(f"{stage} contract version differs")


# validate the exact versioned producer source bundle
def validate_producer_sources(producer_sources, source_version=CURRENT_SOURCE_VERSION):
    # choose the closed source set only from an explicit contract version
    if source_version == 1:
        source_names = PRODUCER_SOURCE_NAMES_V1
    elif source_version == 2:
        source_names = PRODUCER_SOURCE_NAMES_V2
    else:
        raise HistoryError("producer source bundle version differs")
    # require every benchmark producer and no caller-selected source
    if not isinstance(producer_sources, dict) or set(producer_sources) != set(
        source_names
    ):
        raise HistoryError("producer source bundle keys differ")
    # validate every fixed source digest
    for filename in source_names:
        require_sha256(producer_sources[filename], f"producer source {filename} sha256")
    return dict(producer_sources)


# recover the source schema from the retained reset intent contract
def context_source_version(context):
    intent = read_private_json_raw(context["historyPaths"]["resetIntent"], "reset intent")
    return source_contract_version(intent[0].get("contractVersion"), "reset-intent")


# validate one exact fixture marker and caller binding
def validate_marker(fixture_root, supplied_marker, marker_sha256):
    fixture_root = Path(fixture_root)
    require_path(FIXTURE_BASE, "fixture base", "directory", mode=0o700)
    require_path(fixture_root, "fixture root", "directory", mode=0o700)
    # require canonical direct fixture custody
    if (
        FIXTURE_BASE.resolve(strict=True) != FIXTURE_BASE
        or fixture_root.resolve(strict=True) != fixture_root
        or fixture_root.parent != FIXTURE_BASE
        or FIXTURE_ID_RE.fullmatch(fixture_root.name) is None
    ):
        raise HistoryError("fixture root is outside the approved namespace")
    marker, _, actual_sha256 = read_private_json_raw(
        fixture_root / MARKER_NAME, "fixture marker"
    )
    require_exact_keys(marker, MARKER_KEYS, "fixture marker")
    expected = {
        "schemaVersion": 1,
        "kind": "weather-native-rust-rewrite-fixture",
        "fixtureId": fixture_root.name,
        "fixtureRoot": str(fixture_root),
        "backingFile": str(fixture_root / "fixture.ext4"),
        "mountpoint": str(fixture_root / "mnt"),
        "volumeRoot": str(fixture_root / "mnt" / "docker-volumes"),
        "volumeNamespacePrefix": f"weather-native-benchmark-{fixture_root.name}-",
    }
    # bind the actual marker, caller object, and caller digest
    if (
        marker != expected
        or supplied_marker != marker
        or require_sha256(marker_sha256, "marker sha256") != actual_sha256
    ):
        raise HistoryError("fixture marker binding differs")
    return fixture_root, marker


# validate one exact consumed-worker restore guard
def validate_guard(guard, marker, target_volume, prior_handoff_sha256):
    require_exact_keys(guard, GUARD_KEYS, "worker restore guard")
    created_at = parse_timestamp(guard.get("createdAt"), "guard createdAt", True)
    # bind the non-promotable consumed-worker identity
    if (
        guard.get("contractVersion")
        != "weather-native-worker-current-restore-required/v1"
        or guard.get("fixtureId") != marker["fixtureId"]
        or guard.get("fixtureRoot") != marker["fixtureRoot"]
        or not isinstance(guard.get("lifecycleId"), str)
        or LIFECYCLE_ID_RE.fullmatch(guard["lifecycleId"]) is None
        or not guard["lifecycleId"].startswith(f"{marker['fixtureId']}:")
        or guard.get("restoreHandoffSha256") != prior_handoff_sha256
        or guard.get("volumeName") != target_volume
        or guard.get("nativeEligible") is not False
        or guard.get("officialTarget") is not None
    ):
        raise HistoryError("worker restore guard values differ")
    return created_at


# validate one exact restore handoff identity
def validate_handoff(handoff, marker, marker_sha256, target_volume, description):
    require_exact_keys(handoff, HANDOFF_KEYS, description)
    completed_at = parse_timestamp(
        handoff.get("completedAt"), f"{description} completedAt"
    )
    parse_timestamp(
        handoff.get("approvedCapExpiresAt"), f"{description} approvedCapExpiresAt"
    )
    counts = handoff.get("counts")
    config = handoff.get("configSha256")
    credential_value = handoff.get("credentialDirectory")
    credential_directory = (
        Path(credential_value) if isinstance(credential_value, str) else Path("")
    )
    expected_volume_device = str(Path(marker["volumeRoot"]) / target_volume)
    # bind every scalar restore identity value
    if (
        handoff.get("schemaVersion") != 1
        or handoff.get("kind") != "weather-native-rust-rewrite-restore"
        or handoff.get("fixtureId") != marker["fixtureId"]
        or handoff.get("fixtureRoot") != marker["fixtureRoot"]
        or handoff.get("volumeName") != target_volume
        or handoff.get("volumeDevice") != expected_volume_device
        or handoff.get("databaseName") != "weather"
        or not isinstance(handoff.get("imageId"), str)
        or IMAGE_ID_RE.fullmatch(handoff["imageId"]) is None
        or not isinstance(handoff.get("imageRepoDigest"), str)
        or IMAGE_REFERENCE_RE.fullmatch(handoff["imageRepoDigest"]) is None
        or handoff.get("markerSha256") != marker_sha256
        or any(
            not is_sha256(handoff.get(key))
            for key in (
                "archiveSha256",
                "sourceArchiveCiphertextSha256",
                "admissionReceiptSha256",
                "approvedCapSha256",
                "expectationSha256",
                "expectedLedgerSha256",
                "actualLedgerSha256",
                "credentialManifestSha256",
            )
        )
        or handoff.get("actualLedgerSha256") != handoff.get("expectedLedgerSha256")
        or not isinstance(handoff.get("sampleHash"), str)
        or SAMPLE_HASH_RE.fullmatch(handoff["sampleHash"]) is None
        or not isinstance(handoff.get("serverVersionNum"), int)
        or isinstance(handoff.get("serverVersionNum"), bool)
        or handoff["serverVersionNum"] < 170000
        or not isinstance(counts, dict)
        or set(counts) != {"sites", "sources", "runs", "records"}
        or any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0
            for value in counts.values()
        )
        or not isinstance(config, dict)
        or set(config) != {"entrypointSha256", "rolesInitSha256", "runtimeAclSha256"}
        or any(not is_sha256(value) for value in config.values())
        or credential_directory.parent != Path(marker["fixtureRoot"])
        or SECRET_DIRECTORY_RE.fullmatch(credential_directory.name) is None
    ):
        raise HistoryError(f"{description} values differ")
    return completed_at


# require immutable database/source identity across the fresh restore
def validate_restore_transition(prior, restored, guard_created_at):
    immutable_keys = {
        "schemaVersion",
        "kind",
        "fixtureId",
        "fixtureRoot",
        "volumeName",
        "volumeDevice",
        "databaseName",
        "imageId",
        "imageRepoDigest",
        "archiveSha256",
        "sourceArchiveCiphertextSha256",
        "markerSha256",
        "expectationSha256",
        "expectedLedgerSha256",
        "actualLedgerSha256",
        "counts",
        "sampleHash",
        "serverVersionNum",
        "configSha256",
    }
    # reject a restore that changed retained dataset or runtime identity
    if any(prior[key] != restored[key] for key in immutable_keys):
        raise HistoryError("restored handoff immutable identity differs")
    restored_at = parse_timestamp(restored["completedAt"], "restored completedAt")
    # require fresh admission, credentials, and a post-guard completion
    if (
        restored["admissionReceiptSha256"] == prior["admissionReceiptSha256"]
        or restored["credentialDirectory"] == prior["credentialDirectory"]
        or restored["credentialManifestSha256"] == prior["credentialManifestSha256"]
        or restored_at <= guard_created_at
    ):
        raise HistoryError("restored handoff is not a fresh post-guard restore")


# derive only the fixed history artifact names
def history_paths(fixture_root, guard_sha256):
    prefix = f".worker-current-restore-{guard_sha256}-"
    return {
        "guard": fixture_root / f"{prefix}guard.json",
        "priorHandoff": fixture_root / f"{prefix}prior-handoff.json",
        "priorAdmission": fixture_root / f"{prefix}prior-admission.json",
        "resetAdmission": fixture_root / f"{prefix}reset-admission.json",
        "resetIntent": fixture_root / f"{prefix}reset-intent.json",
        "resetComplete": fixture_root / f"{prefix}reset-complete.json",
        "restoreIntent": fixture_root / f"{prefix}restore-intent.json",
        "verifiedStorage": fixture_root / f"{prefix}verified-storage.json",
        "restoredHandoff": fixture_root / f"{prefix}restored-handoff.json",
        "failure": fixture_root / f"{prefix}failure.json",
        "completion": fixture_root / f"{prefix}completion.json",
    }


# validate one reset intent against fixed fixture custody
def validate_reset_intent(
    payload,
    marker,
    marker_sha256,
    target_volume,
    guard_sha256,
    prior_handoff_sha256,
    paths,
):
    require_exact_keys(payload, INTENT_KEYS, "reset intent")
    source_version = source_contract_version(
        payload.get("contractVersion"), "reset-intent"
    )
    producer_sources = validate_producer_sources(
        payload.get("producerSourceSha256s"), source_version
    )
    validate_json_value(payload.get("cleanupProof"), "reset intent cleanup proof")
    validate_json_value(payload.get("inventoryProof"), "reset intent inventory proof")
    parse_timestamp(payload.get("createdAt"), "reset intent createdAt")
    prior_admission = read_private_json_raw(
        paths["priorAdmission"], "archived prior admission"
    )
    reset_admission = read_private_json_raw(
        paths["resetAdmission"], "archived reset admission"
    )
    # bind the reset intent to exact retained authority
    if (
        payload.get("fixtureId") != marker["fixtureId"]
        or payload.get("fixtureRoot") != marker["fixtureRoot"]
        or payload.get("markerSha256") != marker_sha256
        or payload.get("targetVolume") != target_volume
        or payload.get("guardSha256") != guard_sha256
        or payload.get("priorHandoffSha256") != prior_handoff_sha256
        or payload.get("priorAdmissionSha256") != prior_admission[2]
        or payload.get("resetAdmissionSha256") != reset_admission[2]
        or not is_sha256(payload.get("resetAdmissionSha256"))
        or not isinstance(payload.get("cleanupProof"), dict)
        or not isinstance(payload.get("inventoryProof"), dict)
        or payload.get("nativeEligible") is not False
        or payload.get("officialTarget") is not None
    ):
        raise HistoryError("reset intent values differ")
    return producer_sources


# validate one reset completion and its exact intent linkage
def validate_reset_complete(
    payload,
    marker,
    marker_sha256,
    target_volume,
    guard_sha256,
    prior_handoff_sha256,
    intent_sha256,
    producer_sources,
):
    require_exact_keys(payload, RESET_COMPLETE_KEYS, "reset completion")
    source_version = source_contract_version(
        payload.get("contractVersion"), "reset-complete"
    )
    observed_sources = validate_producer_sources(
        payload.get("producerSourceSha256s"), source_version
    )
    validate_json_value(payload.get("resetResult"), "reset completion result")
    parse_timestamp(payload.get("completedAt"), "reset completion completedAt")
    # bind the completion to the immutable reset intent
    if (
        payload.get("fixtureId") != marker["fixtureId"]
        or payload.get("fixtureRoot") != marker["fixtureRoot"]
        or payload.get("markerSha256") != marker_sha256
        or payload.get("targetVolume") != target_volume
        or payload.get("guardSha256") != guard_sha256
        or payload.get("priorHandoffSha256") != prior_handoff_sha256
        or payload.get("resetIntentSha256") != intent_sha256
        or observed_sources != producer_sources
        or not isinstance(payload.get("resetResult"), dict)
        or payload.get("nativeEligible") is not False
        or payload.get("officialTarget") is not None
    ):
        raise HistoryError("reset completion values differ")


# decode and validate exact embedded post-reset admission bytes
def decode_restore_admission(value):
    # require bounded canonical base64 text
    if not isinstance(value, str) or len(value) > MAX_ARTIFACT_BYTES * 2:
        raise HistoryError("restore intent admission encoding differs")
    try:
        raw = base64.b64decode(value.encode("ascii"), validate=True)
    except (UnicodeError, ValueError, binascii.Error) as error:
        raise HistoryError("restore intent admission encoding differs") from error
    # require one bounded json object without normalizing its retained bytes
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise HistoryError("restore intent admission exceeds the custody bound")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise HistoryError("restore intent admission is not valid JSON") from error
    # reject scalar or list admission evidence
    if not isinstance(payload, dict):
        raise HistoryError("restore intent admission must be a JSON object")
    return raw


# validate one durable full-restore intent and exact fresh admission
def validate_restore_intent(
    payload,
    fixture_root,
    marker,
    marker_sha256,
    target_volume,
    guard_sha256,
    prior_handoff_sha256,
    reset_intent_sha256,
    reset_complete_sha256,
    producer_sources,
    paths,
):
    require_exact_keys(payload, RESTORE_INTENT_KEYS, "restore intent")
    source_version = source_contract_version(
        payload.get("contractVersion"), "restore-intent"
    )
    observed_sources = validate_producer_sources(
        payload.get("producerSourceSha256s"), source_version
    )
    validate_json_value(payload.get("emptyProof"), "restore intent empty proof")
    validate_json_value(payload.get("cleanupProof"), "restore intent cleanup proof")
    parse_timestamp(payload.get("createdAt"), "restore intent createdAt")
    admission_raw = decode_restore_admission(payload.get("postResetAdmissionRawBase64"))
    current_admission = read_private_json_raw(
        fixture_root / ADMISSION_NAME, "post-reset normal admission"
    )
    reset_intent = read_private_json_raw(paths["resetIntent"], "reset intent")
    admission_sha256 = bytes_sha256(admission_raw)
    # bind a fresh exact normal admission and every reset predecessor
    if (
        payload.get("fixtureId") != marker["fixtureId"]
        or payload.get("fixtureRoot") != marker["fixtureRoot"]
        or payload.get("markerSha256") != marker_sha256
        or payload.get("targetVolume") != target_volume
        or payload.get("guardSha256") != guard_sha256
        or payload.get("priorHandoffSha256") != prior_handoff_sha256
        or payload.get("resetIntentSha256") != reset_intent_sha256
        or payload.get("resetCompleteSha256") != reset_complete_sha256
        or payload.get("postResetAdmissionSha256") != admission_sha256
        or current_admission[1] != admission_raw
        or admission_sha256 == reset_intent[0]["priorAdmissionSha256"]
        or admission_sha256 == reset_intent[0]["resetAdmissionSha256"]
        or observed_sources != producer_sources
        or not isinstance(payload.get("emptyProof"), dict)
        or not isinstance(payload.get("cleanupProof"), dict)
        or payload.get("nativeEligible") is not False
        or payload.get("officialTarget") is not None
    ):
        raise HistoryError("restore intent values differ")
    return admission_sha256


# hash one compact json object using the reset kernel's seal representation
def compact_json_sha256(payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return bytes_sha256(raw)


# validate one exact detached PGDATA description from the reset kernel
def validate_detached_storage_proof(proof, marker, target_volume):
    require_exact_keys(proof, DETACHED_STORAGE_KEYS, "detached storage proof")
    validate_json_value(proof, "detached storage proof")
    root_identity = proof.get("rootIdentity")
    parent_identity = proof.get("parentIdentity")
    mount_identity = proof.get("mountIdentity")
    database_owner = proof.get("databaseOwner")
    limits = proof.get("limits")
    require_exact_keys(root_identity, FILE_IDENTITY_KEYS, "detached root identity")
    require_exact_keys(parent_identity, FILE_IDENTITY_KEYS, "detached parent identity")
    require_exact_keys(mount_identity, MOUNT_IDENTITY_KEYS, "detached mount identity")
    require_exact_keys(database_owner, {"uid", "gid"}, "detached database owner")
    require_exact_keys(
        limits, {"maxEntries", "maxDepth", "maxPathBytes"}, "detached proof limits"
    )
    core = dict(proof)
    plan_sha256 = core.pop("planSha256")
    expected_device = str(Path(marker["volumeRoot"]) / target_volume)
    marker_identity_sha256 = compact_json_sha256(marker)
    integer_fields = (
        proof.get("entryCount"),
        proof.get("logicalBytes"),
        proof.get("allocatedBytes"),
        limits.get("maxEntries"),
        limits.get("maxDepth"),
        limits.get("maxPathBytes"),
    )
    # bind one non-empty detached PostgreSQL tree and its immutable plan seal
    if (
        proof.get("schemaVersion") != 1
        or proof.get("kind") != "weather-native-consumed-pgdata-reset-plan"
        or proof.get("fixtureId") != marker["fixtureId"]
        or proof.get("volumeName") != target_volume
        or proof.get("volumeDevice") != expected_device
        or proof.get("markerIdentitySha256") != marker_identity_sha256
        or database_owner != {"uid": 999, "gid": 999}
        or not is_sha256(proof.get("inventorySha256"))
        or not is_sha256(plan_sha256)
        or compact_json_sha256(core) != plan_sha256
        or any(
            not isinstance(value, int) or isinstance(value, bool) or value <= 0
            for value in integer_fields
        )
        or root_identity.get("uid") != 999
        or root_identity.get("gid") != 999
        or root_identity.get("mode") != 0o700
        or root_identity.get("type") != stat.S_IFDIR
        or not is_sha256(mount_identity.get("lineSha256"))
    ):
        raise HistoryError("detached storage proof values differ")
    return proof


# decode exact canonical verified handoff bytes retained inside one seal
def decode_verified_handoff(value):
    # require bounded canonical base64 text
    if not isinstance(value, str) or len(value) > MAX_ARTIFACT_BYTES * 2:
        raise HistoryError("verified handoff encoding differs")
    try:
        raw = base64.b64decode(value.encode("ascii"), validate=True)
    except (UnicodeError, ValueError, binascii.Error) as error:
        raise HistoryError("verified handoff encoding differs") from error
    # require one canonical bounded handoff object
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise HistoryError("verified handoff exceeds the custody bound")
    try:
        handoff = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise HistoryError("verified handoff is not valid JSON") from error
    # reject normalized or non-object handoff bytes
    if not isinstance(handoff, dict) or canonical_json(handoff) != raw:
        raise HistoryError("verified handoff is not canonical")
    return handoff, raw


# validate one durable verified-storage seal and its embedded handoff
def validate_verified_storage(
    payload,
    marker,
    marker_sha256,
    target_volume,
    guard_sha256,
    prior_handoff_sha256,
    reset_intent_sha256,
    reset_complete_sha256,
    restore_intent_sha256,
    restore_admission_sha256,
    producer_sources,
    prior_handoff,
    guard_created_at,
):
    require_exact_keys(payload, VERIFIED_STORAGE_KEYS, "verified storage seal")
    source_version = source_contract_version(
        payload.get("contractVersion"), "verified-storage"
    )
    observed_sources = validate_producer_sources(
        payload.get("producerSourceSha256s"), source_version
    )
    parse_timestamp(payload.get("recordedAt"), "verified storage recordedAt")
    proof = validate_detached_storage_proof(
        payload.get("detachedStorageProof"), marker, target_volume
    )
    handoff, raw = decode_verified_handoff(payload.get("newHandoffRawBase64"))
    validate_handoff(
        handoff, marker, marker_sha256, target_volume, "verified storage handoff"
    )
    validate_restore_transition(prior_handoff, handoff, guard_created_at)
    # bind exact restored bytes, detached proof, and every predecessor receipt
    if (
        payload.get("fixtureId") != marker["fixtureId"]
        or payload.get("fixtureRoot") != marker["fixtureRoot"]
        or payload.get("markerSha256") != marker_sha256
        or payload.get("targetVolume") != target_volume
        or payload.get("guardSha256") != guard_sha256
        or payload.get("priorHandoffSha256") != prior_handoff_sha256
        or payload.get("resetIntentSha256") != reset_intent_sha256
        or payload.get("resetCompleteSha256") != reset_complete_sha256
        or payload.get("restoreIntentSha256") != restore_intent_sha256
        or payload.get("postResetAdmissionSha256") != restore_admission_sha256
        or handoff.get("admissionReceiptSha256") != restore_admission_sha256
        or payload.get("newHandoffSha256") != bytes_sha256(raw)
        or observed_sources != producer_sources
        or proof.get("volumeDevice") != handoff.get("volumeDevice")
        or payload.get("nativeEligible") is not False
        or payload.get("officialTarget") is not None
    ):
        raise HistoryError("verified storage seal values differ")
    return handoff, raw


# validate one final completion receipt and its exact history chain
def validate_completion(
    payload,
    marker,
    marker_sha256,
    target_volume,
    guard_sha256,
    prior_handoff_sha256,
    intent_sha256,
    reset_complete_sha256,
    restore_intent_sha256,
    verified_storage_sha256,
    restored_handoff_sha256,
    producer_sources,
):
    require_exact_keys(payload, COMPLETION_KEYS, "restore completion")
    source_version = source_contract_version(
        payload.get("contractVersion"), "completion"
    )
    observed_sources = validate_producer_sources(
        payload.get("producerSourceSha256s"), source_version
    )
    parse_timestamp(payload.get("completedAt"), "restore completion completedAt")
    # bind the terminal receipt to every immutable predecessor
    if (
        payload.get("fixtureId") != marker["fixtureId"]
        or payload.get("fixtureRoot") != marker["fixtureRoot"]
        or payload.get("markerSha256") != marker_sha256
        or payload.get("targetVolume") != target_volume
        or payload.get("guardSha256") != guard_sha256
        or payload.get("priorHandoffSha256") != prior_handoff_sha256
        or payload.get("resetIntentSha256") != intent_sha256
        or payload.get("resetCompleteSha256") != reset_complete_sha256
        or payload.get("restoreIntentSha256") != restore_intent_sha256
        or payload.get("verifiedStorageSha256") != verified_storage_sha256
        or payload.get("restoredHandoffSha256") != restored_handoff_sha256
        or observed_sources != producer_sources
        or payload.get("nativeEligible") is not False
        or payload.get("officialTarget") is not None
    ):
        raise HistoryError("restore completion values differ")


# validate one terminal reset or restore failure receipt
def validate_failure(
    payload,
    marker,
    marker_sha256,
    target_volume,
    guard_sha256,
    prior_handoff_sha256,
    intent_sha256,
    reset_complete_sha256,
    restore_intent_sha256,
    verified_storage_sha256,
    restored_handoff_sha256,
):
    require_exact_keys(payload, FAILURE_KEYS, "consumed restore failure")
    validate_json_value(payload.get("failure"), "consumed restore failure payload")
    parse_timestamp(payload.get("recordedAt"), "consumed restore failure recordedAt")
    restored_binding_matches = payload.get(
        "restoredHandoffSha256"
    ) == restored_handoff_sha256 or (
        payload.get("restoredHandoffSha256") is None
        and payload.get("verifiedStorageSha256") is not None
        and payload.get("verifiedStorageSha256") == verified_storage_sha256
        and restored_handoff_sha256 is not None
    )
    # bind failure to the exact state that existed when retries stopped
    if (
        payload.get("contractVersion")
        != "weather-native-worker-current-restore-failure/v1"
        or payload.get("fixtureId") != marker["fixtureId"]
        or payload.get("fixtureRoot") != marker["fixtureRoot"]
        or payload.get("markerSha256") != marker_sha256
        or payload.get("targetVolume") != target_volume
        or payload.get("guardSha256") != guard_sha256
        or payload.get("priorHandoffSha256") != prior_handoff_sha256
        or payload.get("resetIntentSha256") != intent_sha256
        or payload.get("resetCompleteSha256") != reset_complete_sha256
        or payload.get("restoreIntentSha256") != restore_intent_sha256
        or payload.get("verifiedStorageSha256") != verified_storage_sha256
        or not restored_binding_matches
        or not isinstance(payload.get("failure"), dict)
        or payload.get("nativeEligible") is not False
        or payload.get("officialTarget") is not None
    ):
        raise HistoryError("consumed restore failure values differ")


# admit exact guard and prior-handoff custody, including finalization recovery
def admit_consumed_worker(
    fixture_root,
    marker,
    marker_sha256,
    target_volume,
    guard_sha256,
    prior_handoff_sha256,
):
    require_sha256(guard_sha256, "guard sha256")
    require_sha256(prior_handoff_sha256, "prior handoff sha256")
    fixture_root, marker = validate_marker(fixture_root, marker, marker_sha256)
    # derive every permitted target from the trusted marker
    expected_volumes = {
        marker["volumeNamespacePrefix"] + suffix for suffix in VOLUME_SUFFIXES
    }
    # reject caller-selected or out-of-namespace volumes
    if target_volume not in expected_volumes:
        raise HistoryError("target volume is outside the fixed fixture namespace")
    paths = history_paths(fixture_root, guard_sha256)
    guard, guard_raw, actual_guard_sha256 = read_private_json_raw(
        fixture_root / GUARD_NAME, "worker restore guard"
    )
    # bind the actual root guard to the approved digest
    if actual_guard_sha256 != guard_sha256:
        raise HistoryError("worker restore guard sha256 differs")
    guard_created_at = validate_guard(
        guard, marker, target_volume, prior_handoff_sha256
    )
    archived_guard = read_optional_private_json_raw(paths["guard"], "archived guard")
    # reject any differing archived guard bytes
    if archived_guard is not None and archived_guard[1] != guard_raw:
        raise HistoryError("archived guard bytes differ")
    root_handoff, root_handoff_raw, root_handoff_sha256 = read_private_json_raw(
        fixture_root / HANDOFF_NAME, "root restore handoff"
    )
    archived_prior = read_optional_private_json_raw(
        paths["priorHandoff"], "archived prior handoff"
    )
    # recover the prior bytes from current root or their exact archive
    if root_handoff_sha256 == prior_handoff_sha256:
        prior_handoff = root_handoff
        prior_handoff_raw = root_handoff_raw
        root_state = "prior"
        # reject a conflicting prior archive
        if archived_prior is not None and archived_prior[1] != prior_handoff_raw:
            raise HistoryError("archived prior handoff bytes differ")
    else:
        # require exact historical prior evidence after root replacement
        if archived_prior is None or archived_prior[2] != prior_handoff_sha256:
            raise HistoryError("prior restore handoff custody is unavailable")
        prior_handoff, prior_handoff_raw = archived_prior[0], archived_prior[1]
        root_state = "restored"
    prior_completed_at = validate_handoff(
        prior_handoff,
        marker,
        marker_sha256,
        target_volume,
        "prior restore handoff",
    )
    # require the guard to postdate the consumed restore
    if guard_created_at <= prior_completed_at:
        raise HistoryError("worker restore guard does not postdate the prior restore")
    intent_record = read_optional_private_json_raw(paths["resetIntent"], "reset intent")
    complete_record = read_optional_private_json_raw(
        paths["resetComplete"], "reset completion"
    )
    restore_intent_record = read_optional_private_json_raw(
        paths["restoreIntent"], "restore intent"
    )
    verified_storage_record = read_optional_private_json_raw(
        paths["verifiedStorage"], "verified storage seal"
    )
    restored_record = read_optional_private_json_raw(
        paths["restoredHandoff"], "archived restored handoff"
    )
    completion_record = read_optional_private_json_raw(
        paths["completion"], "restore completion"
    )
    failure_record = read_optional_private_json_raw(
        paths["failure"], "consumed restore failure"
    )
    producer_sources = None
    intent_sha256 = None
    complete_sha256 = None
    restore_intent_sha256 = None
    restore_admission_sha256 = None
    verified_storage_sha256 = None
    verified_handoff_raw = None
    restored_sha256 = None
    # validate the reset intent when present
    if intent_record is not None:
        # require both raw predecessor archives before accepting mutation history
        if archived_guard is None or archived_prior is None:
            raise HistoryError("reset intent is missing predecessor archives")
        producer_sources = validate_reset_intent(
            intent_record[0],
            marker,
            marker_sha256,
            target_volume,
            guard_sha256,
            prior_handoff_sha256,
            paths,
        )
        intent_sha256 = intent_record[2]
    # reject later evidence without an intent
    elif any(
        record is not None
        for record in (
            complete_record,
            restore_intent_record,
            verified_storage_record,
            restored_record,
            completion_record,
            failure_record,
        )
    ):
        raise HistoryError("history evidence exists without reset intent")
    # validate the reset completion when present
    if complete_record is not None:
        validate_reset_complete(
            complete_record[0],
            marker,
            marker_sha256,
            target_volume,
            guard_sha256,
            prior_handoff_sha256,
            intent_sha256,
            producer_sources,
        )
        complete_sha256 = complete_record[2]
    # reject restore evidence without completed reset proof
    elif (
        restore_intent_record is not None
        or restored_record is not None
        or completion_record is not None
    ):
        raise HistoryError("restore evidence exists without reset completion")
    # validate the one-way full restore intent when present
    if restore_intent_record is not None:
        restore_admission_sha256 = validate_restore_intent(
            restore_intent_record[0],
            fixture_root,
            marker,
            marker_sha256,
            target_volume,
            guard_sha256,
            prior_handoff_sha256,
            intent_sha256,
            complete_sha256,
            producer_sources,
            paths,
        )
        restore_intent_sha256 = restore_intent_record[2]
    # reject every successful restore artifact without durable restore intent
    elif (
        verified_storage_record is not None
        or restored_record is not None
        or completion_record is not None
    ):
        raise HistoryError("restore evidence exists without restore intent")
    # validate the detached verified-storage seal before any handoff archive
    if verified_storage_record is not None:
        _, verified_handoff_raw = validate_verified_storage(
            verified_storage_record[0],
            marker,
            marker_sha256,
            target_volume,
            guard_sha256,
            prior_handoff_sha256,
            intent_sha256,
            complete_sha256,
            restore_intent_sha256,
            restore_admission_sha256,
            producer_sources,
            prior_handoff,
            guard_created_at,
        )
        verified_storage_sha256 = verified_storage_record[2]
    # reject every raw verified handoff without its prior storage seal
    elif restored_record is not None or completion_record is not None:
        raise HistoryError("restore evidence exists without verified storage seal")
    # validate the fresh restored handoff when present
    if restored_record is not None:
        validate_handoff(
            restored_record[0],
            marker,
            marker_sha256,
            target_volume,
            "archived restored handoff",
        )
        validate_restore_transition(prior_handoff, restored_record[0], guard_created_at)
        # require byte-for-byte equality with the handoff sealed first
        if restored_record[1] != verified_handoff_raw:
            raise HistoryError(
                "restored handoff bytes differ from verified storage seal"
            )
        # bind verified output to the exact admission frozen by restore intent
        if restored_record[0]["admissionReceiptSha256"] != restore_admission_sha256:
            raise HistoryError("restored handoff admission differs from restore intent")
        restored_sha256 = restored_record[2]
        # bind an already replaced root to the archived restored bytes
        if root_state == "restored" and root_handoff_raw != restored_record[1]:
            raise HistoryError("root restored handoff differs from its archive")
    # reject an unarchived replacement or terminal receipt
    elif root_state == "restored" or completion_record is not None:
        raise HistoryError("root handoff was replaced without restored archive")
    failure_sha256 = None
    # validate a terminal failure against the state frozen at failure time
    if failure_record is not None:
        validate_failure(
            failure_record[0],
            marker,
            marker_sha256,
            target_volume,
            guard_sha256,
            prior_handoff_sha256,
            intent_sha256,
            complete_sha256,
            restore_intent_sha256,
            verified_storage_sha256,
            restored_sha256,
        )
        failure_sha256 = failure_record[2]
    # validate terminal completion when present
    if completion_record is not None:
        validate_completion(
            completion_record[0],
            marker,
            marker_sha256,
            target_volume,
            guard_sha256,
            prior_handoff_sha256,
            intent_sha256,
            complete_sha256,
            restore_intent_sha256,
            verified_storage_sha256,
            restored_sha256,
            producer_sources,
        )
        # require installed new bytes before terminal completion
        if root_state != "restored":
            raise HistoryError("restore completion precedes root handoff replacement")
        history_state = "completion-recorded"
    # classify an archived or already installed verified handoff
    elif restored_record is not None:
        history_state = (
            "restored-handoff-installed"
            if root_state == "restored"
            else "restored-handoff-archived"
        )
    # classify detached verification that must finalize without restore replay
    elif verified_storage_record is not None:
        history_state = "verified-storage-recorded"
    # classify a one-way restore that must not be automatically re-entered
    elif restore_intent_record is not None:
        history_state = "restore-intent-recorded"
    # classify a reset that is durably complete
    elif complete_record is not None:
        history_state = "reset-complete"
    # classify a reset that must not be automatically rerun
    elif intent_record is not None:
        history_state = "reset-intent-recorded"
    # classify untouched consumed-worker custody
    else:
        history_state = "guarded"
    # keep failure terminal even while explicit finalization is recoverable
    if failure_record is not None:
        history_state = "failure-recorded"
    return {
        "fixtureRoot": fixture_root,
        "marker": marker,
        "markerSha256": marker_sha256,
        "targetVolume": target_volume,
        "guard": guard,
        "guardRaw": guard_raw,
        "guardSha256": guard_sha256,
        "priorHandoff": prior_handoff,
        "priorHandoffRaw": prior_handoff_raw,
        "priorHandoffSha256": prior_handoff_sha256,
        "rootHandoffState": root_state,
        "restoreIntentSha256": restore_intent_sha256,
        "verifiedStorageSha256": verified_storage_sha256,
        "restoredHandoffSha256": restored_sha256,
        "failureSha256": failure_sha256,
        "producerSourceSha256s": producer_sources,
        "historyState": history_state,
        "historyPaths": paths,
    }


# re-admit one supplied context without trusting its retained paths or bytes
def refresh_context(context):
    require_exact_keys(context, CONTEXT_KEYS, "consumed-worker context")
    return admit_consumed_worker(
        context["fixtureRoot"],
        context["marker"],
        context["markerSha256"],
        context["targetVolume"],
        context["guardSha256"],
        context["priorHandoffSha256"],
    )


# retain exact raw guard and prior handoff bytes before any reset mutation
def archive_consumed_worker(context):
    current = refresh_context(context)
    paths = current["historyPaths"]
    guard_sha256 = create_once_raw(
        paths["guard"], current["guardRaw"], "archived guard"
    )
    prior_sha256 = create_once_raw(
        paths["priorHandoff"],
        current["priorHandoffRaw"],
        "archived prior handoff",
    )
    return {"guard": guard_sha256, "priorHandoff": prior_sha256}


# record one closed reset intent before any destructive reset step
def record_reset_intent(
    context, reset_admission_sha256, cleanup_proof, inventory_proof, producer_sources
):
    current = refresh_context(context)
    # never rerun or automatically resume a reset after intent persistence
    if current["historyState"] != "guarded":
        raise HistoryError("reset intent requires untouched guarded history")
    archive_consumed_worker(current)
    require_sha256(reset_admission_sha256, "reset admission sha256")
    producer_sources = validate_producer_sources(producer_sources)
    validate_json_value(cleanup_proof, "reset cleanup proof")
    validate_json_value(inventory_proof, "reset inventory proof")
    # require object proofs rather than ambiguous scalars
    if not isinstance(cleanup_proof, dict) or not isinstance(inventory_proof, dict):
        raise HistoryError("reset intent proofs must be JSON objects")
    prior_admission = read_private_json_raw(
        current["fixtureRoot"] / ADMISSION_NAME, "prior normal admission"
    )
    reset_admission = read_private_json_raw(
        current["fixtureRoot"] / RESET_ADMISSION_NAME, "reset admission"
    )
    # bind both fixed receipts before either can be replaced later
    if (
        prior_admission[2] != current["priorHandoff"]["admissionReceiptSha256"]
        or reset_admission[2] != reset_admission_sha256
    ):
        raise HistoryError("fixed admission receipt binding differs")
    create_once_raw(
        current["historyPaths"]["priorAdmission"],
        prior_admission[1],
        "archived prior admission",
    )
    create_once_raw(
        current["historyPaths"]["resetAdmission"],
        reset_admission[1],
        "archived reset admission",
    )
    receipt = {
        "contractVersion": SOURCE_CONTRACTS["reset-intent"][CURRENT_SOURCE_VERSION],
        "fixtureId": current["marker"]["fixtureId"],
        "fixtureRoot": str(current["fixtureRoot"]),
        "markerSha256": current["markerSha256"],
        "targetVolume": current["targetVolume"],
        "guardSha256": current["guardSha256"],
        "priorHandoffSha256": current["priorHandoffSha256"],
        "priorAdmissionSha256": prior_admission[2],
        "resetAdmissionSha256": reset_admission_sha256,
        "producerSourceSha256s": producer_sources,
        "cleanupProof": cleanup_proof,
        "inventoryProof": inventory_proof,
        "createdAt": utc_timestamp(),
        "nativeEligible": False,
        "officialTarget": None,
    }
    return create_once_raw(
        current["historyPaths"]["resetIntent"],
        canonical_json(receipt),
        "reset intent",
        allow_existing_exact=False,
    )


# record one durable reset completion bound to its immutable intent
def record_reset_complete(context, intent_sha256, reset_result):
    current = refresh_context(context)
    # accept completion only after exactly one retained reset intent
    if current["historyState"] != "reset-intent-recorded":
        raise HistoryError("reset completion requires one pending reset intent")
    require_sha256(intent_sha256, "reset intent sha256")
    intent = read_private_json_raw(
        current["historyPaths"]["resetIntent"], "reset intent"
    )
    source_version = source_contract_version(
        intent[0].get("contractVersion"), "reset-intent"
    )
    # bind the caller to the retained raw intent bytes
    if intent[2] != intent_sha256:
        raise HistoryError("reset intent sha256 differs")
    validate_json_value(reset_result, "reset result")
    # require a closed proof object
    if not isinstance(reset_result, dict):
        raise HistoryError("reset result must be a JSON object")
    receipt = {
        "contractVersion": SOURCE_CONTRACTS["reset-complete"][source_version],
        "fixtureId": current["marker"]["fixtureId"],
        "fixtureRoot": str(current["fixtureRoot"]),
        "markerSha256": current["markerSha256"],
        "targetVolume": current["targetVolume"],
        "guardSha256": current["guardSha256"],
        "priorHandoffSha256": current["priorHandoffSha256"],
        "resetIntentSha256": intent_sha256,
        "producerSourceSha256s": current["producerSourceSha256s"],
        "resetResult": reset_result,
        "completedAt": utc_timestamp(),
        "nativeEligible": False,
        "officialTarget": None,
    }
    return create_once_raw(
        current["historyPaths"]["resetComplete"],
        canonical_json(receipt),
        "reset completion",
        allow_existing_exact=False,
    )


# record one non-replayable full restore intent before fresh credentials or containers
def record_restore_intent(
    context, admission_sha256, empty_proof, cleanup_proof, producer_sources
):
    current = refresh_context(context)
    # admit full restore exactly once from the completed reset state
    if current["historyState"] != "reset-complete":
        raise HistoryError("restore intent requires one unentered completed reset")
    source_version = context_source_version(current)
    _, reset_complete_sha256 = require_reset_complete(current, producer_sources)
    require_sha256(admission_sha256, "post-reset admission sha256")
    producer_sources = validate_producer_sources(producer_sources, source_version)
    validate_json_value(empty_proof, "restore intent empty proof")
    validate_json_value(cleanup_proof, "restore intent cleanup proof")
    # require closed pre-restore proof objects
    if not isinstance(empty_proof, dict) or not isinstance(cleanup_proof, dict):
        raise HistoryError("restore intent proofs must be JSON objects")
    admission = read_private_json_raw(
        current["fixtureRoot"] / ADMISSION_NAME, "post-reset normal admission"
    )
    reset_intent = read_private_json_raw(
        current["historyPaths"]["resetIntent"], "reset intent"
    )
    # require fresh normal admission distinct from both preserved predecessors
    if (
        admission[2] != admission_sha256
        or admission_sha256 == reset_intent[0]["priorAdmissionSha256"]
        or admission_sha256 == reset_intent[0]["resetAdmissionSha256"]
    ):
        raise HistoryError("post-reset normal admission is not fresh and exact")
    receipt = {
        "contractVersion": SOURCE_CONTRACTS["restore-intent"][source_version],
        "fixtureId": current["marker"]["fixtureId"],
        "fixtureRoot": str(current["fixtureRoot"]),
        "markerSha256": current["markerSha256"],
        "targetVolume": current["targetVolume"],
        "guardSha256": current["guardSha256"],
        "priorHandoffSha256": current["priorHandoffSha256"],
        "resetIntentSha256": reset_intent[2],
        "resetCompleteSha256": reset_complete_sha256,
        "postResetAdmissionSha256": admission_sha256,
        "postResetAdmissionRawBase64": base64.b64encode(admission[1]).decode("ascii"),
        "producerSourceSha256s": producer_sources,
        "emptyProof": empty_proof,
        "cleanupProof": cleanup_proof,
        "createdAt": utc_timestamp(),
        "nativeEligible": False,
        "officialTarget": None,
    }
    return create_once_raw(
        current["historyPaths"]["restoreIntent"],
        canonical_json(receipt),
        "restore intent",
        allow_existing_exact=False,
    )


# freeze one reset or restore failure and prohibit further retry
def record_consumed_failure(context, failure_payload):
    current = refresh_context(context)
    allowed_states = {
        "reset-intent-recorded",
        "reset-complete",
        "restore-intent-recorded",
        "verified-storage-recorded",
        "restored-handoff-archived",
        "restored-handoff-installed",
    }
    # require durable intent and reject failure replay or completed work
    if current["historyState"] not in allowed_states:
        raise HistoryError("failure recording requires one unfinished intended reset")
    validate_json_value(failure_payload, "consumed restore failure payload")
    # require one closed nested proof object
    if not isinstance(failure_payload, dict):
        raise HistoryError("consumed restore failure payload must be a JSON object")
    intent = read_private_json_raw(
        current["historyPaths"]["resetIntent"], "reset intent"
    )
    reset_complete = read_optional_private_json_raw(
        current["historyPaths"]["resetComplete"], "reset completion"
    )
    receipt = {
        "contractVersion": "weather-native-worker-current-restore-failure/v1",
        "fixtureId": current["marker"]["fixtureId"],
        "fixtureRoot": str(current["fixtureRoot"]),
        "markerSha256": current["markerSha256"],
        "targetVolume": current["targetVolume"],
        "guardSha256": current["guardSha256"],
        "priorHandoffSha256": current["priorHandoffSha256"],
        "resetIntentSha256": intent[2],
        "resetCompleteSha256": (
            reset_complete[2] if reset_complete is not None else None
        ),
        "restoreIntentSha256": current["restoreIntentSha256"],
        "verifiedStorageSha256": current["verifiedStorageSha256"],
        "restoredHandoffSha256": current["restoredHandoffSha256"],
        "failure": failure_payload,
        "recordedAt": utc_timestamp(),
        "nativeEligible": False,
        "officialTarget": None,
    }
    return create_once_raw(
        current["historyPaths"]["failure"],
        canonical_json(receipt),
        "consumed restore failure",
        allow_existing_exact=False,
    )


# read the exact durable reset chain with an explicit failure policy
def _require_reset_complete(
    context,
    producer_sources=None,
    allow_failure=False,
    allow_restore_intent=False,
):
    current = refresh_context(context)
    source_version = context_source_version(current)
    allowed_states = {
        "reset-complete",
        "restore-intent-recorded",
        "verified-storage-recorded",
        "restored-handoff-archived",
        "restored-handoff-installed",
        "completion-recorded",
        "failure-recorded",
    }
    # reject incomplete reset history
    if current["historyState"] not in allowed_states:
        raise HistoryError("durable reset completion is unavailable")
    # reserve post-failure chain admission for explicit finalization only
    if current["failureSha256"] is not None and not allow_failure:
        raise HistoryError("reset completion is blocked by retained failure")
    # prevent a fresh restore command from re-entering after durable intent
    if current["restoreIntentSha256"] is not None and not allow_restore_intent:
        raise HistoryError("reset completion is already bound to restore intent")
    # compare the later call's staged producer bytes when supplied
    if (
        producer_sources is not None
        and validate_producer_sources(producer_sources, source_version)
        != current["producerSourceSha256s"]
    ):
        raise HistoryError("producer source bundle changed after reset intent")
    complete = read_optional_private_json_raw(
        current["historyPaths"]["resetComplete"], "reset completion"
    )
    # a reset mutation failure has no complete chain to admit
    if complete is None:
        raise HistoryError("durable reset completion is unavailable")
    return complete[0], complete[2]


# require the exact durable reset chain before a fresh restore
def require_reset_complete(context, producer_sources=None):
    return _require_reset_complete(context, producer_sources)


# write the detached verified-storage seal before raw handoff archival
def record_verified_storage(
    context, new_handoff, detached_storage_proof, producer_sources=None
):
    current = refresh_context(context)
    source_version = context_source_version(current)
    # enter detached verification once without permitting restore replay
    if current["historyState"] != "restore-intent-recorded":
        raise HistoryError("verified storage requires one unsealed restore intent")
    _, reset_complete_sha256 = _require_reset_complete(
        current, producer_sources, allow_restore_intent=True
    )
    restore_intent = read_private_json_raw(
        current["historyPaths"]["restoreIntent"], "restore intent"
    )
    reset_intent = read_private_json_raw(
        current["historyPaths"]["resetIntent"], "reset intent"
    )
    validate_handoff(
        new_handoff,
        current["marker"],
        current["markerSha256"],
        current["targetVolume"],
        "verified storage handoff",
    )
    guard_created_at = parse_timestamp(
        current["guard"]["createdAt"], "guard createdAt", True
    )
    validate_restore_transition(current["priorHandoff"], new_handoff, guard_created_at)
    validate_detached_storage_proof(
        detached_storage_proof, current["marker"], current["targetVolume"]
    )
    # bind the handoff to the exact fresh admission frozen before restore
    if (
        new_handoff["admissionReceiptSha256"]
        != restore_intent[0]["postResetAdmissionSha256"]
    ):
        raise HistoryError("verified storage handoff admission differs from intent")
    raw = canonical_json(new_handoff)
    receipt = {
        "contractVersion": SOURCE_CONTRACTS["verified-storage"][source_version],
        "fixtureId": current["marker"]["fixtureId"],
        "fixtureRoot": str(current["fixtureRoot"]),
        "markerSha256": current["markerSha256"],
        "targetVolume": current["targetVolume"],
        "guardSha256": current["guardSha256"],
        "priorHandoffSha256": current["priorHandoffSha256"],
        "resetIntentSha256": reset_intent[2],
        "resetCompleteSha256": reset_complete_sha256,
        "restoreIntentSha256": restore_intent[2],
        "postResetAdmissionSha256": restore_intent[0]["postResetAdmissionSha256"],
        "newHandoffSha256": bytes_sha256(raw),
        "newHandoffRawBase64": base64.b64encode(raw).decode("ascii"),
        "producerSourceSha256s": current["producerSourceSha256s"],
        "detachedStorageProof": detached_storage_proof,
        "recordedAt": utc_timestamp(),
        "nativeEligible": False,
        "officialTarget": None,
    }
    return create_once_raw(
        current["historyPaths"]["verifiedStorage"],
        canonical_json(receipt),
        "verified storage seal",
        allow_existing_exact=False,
    )


# read the exact handoff embedded in an admitted verified-storage seal
def read_verified_handoff(context, producer_sources=None):
    current = refresh_context(context)
    source_version = context_source_version(current)
    # require durable seal authority without promoting any artifact
    if current["verifiedStorageSha256"] is None:
        raise HistoryError("verified storage seal is unavailable")
    # bind an optionally re-observed fixed producer source bundle
    if (
        producer_sources is not None
        and validate_producer_sources(producer_sources, source_version)
        != current["producerSourceSha256s"]
    ):
        raise HistoryError("producer source bundle changed after verified storage")
    seal = read_private_json_raw(
        current["historyPaths"]["verifiedStorage"], "verified storage seal"
    )
    handoff, raw = decode_verified_handoff(seal[0]["newHandoffRawBase64"])
    # rebind decoded bytes to both seal and admitted context
    if (
        bytes_sha256(raw) != seal[0]["newHandoffSha256"]
        or seal[2] != current["verifiedStorageSha256"]
    ):
        raise HistoryError("verified storage handoff binding differs")
    return handoff, raw, seal[0]["newHandoffSha256"]


# require an exact live detached proof to match the durable storage seal
def require_verified_storage(context, detached_storage_proof, producer_sources=None):
    current = refresh_context(context)
    # require a durable seal before accepting a live finalization observation
    if current["verifiedStorageSha256"] is None:
        raise HistoryError("verified storage seal is unavailable")
    validate_detached_storage_proof(
        detached_storage_proof, current["marker"], current["targetVolume"]
    )
    seal = read_private_json_raw(
        current["historyPaths"]["verifiedStorage"], "verified storage seal"
    )
    # compare proof objects exactly, not by a caller-selected subset
    if seal[0]["detachedStorageProof"] != detached_storage_proof:
        raise HistoryError("live detached storage proof differs from durable seal")
    read_verified_handoff(current, producer_sources)
    return seal[0], seal[2]


# retain the canonical verified fresh handoff before root replacement
def record_verified_restore(context, new_handoff, producer_sources=None):
    current = refresh_context(context)
    # never retry restoration after a retained failure
    if current["failureSha256"] is not None:
        raise HistoryError("verified restore recording is blocked by retained failure")
    # require the storage seal first and forbid archive replay
    if current["historyState"] != "verified-storage-recorded":
        raise HistoryError(
            "verified restore recording requires unarchived storage seal"
        )
    _require_reset_complete(current, producer_sources, allow_restore_intent=True)
    raw = canonical_json(new_handoff)
    _, sealed_raw, sealed_sha256 = read_verified_handoff(current, producer_sources)
    # accept only the exact handoff whose detached storage was sealed first
    if raw != sealed_raw or bytes_sha256(raw) != sealed_sha256:
        raise HistoryError("verified restored handoff differs from storage seal")
    return create_once_raw(
        current["historyPaths"]["restoredHandoff"],
        raw,
        "archived restored handoff",
        allow_existing_exact=False,
    )


# recover exact archive if needed, install it, retain completion, then clear guard
def finalize_verified_restore(context, detached_storage_proof, producer_sources=None):
    current = refresh_context(context)
    source_version = context_source_version(current)
    # require exact live detached storage before any finalization mutation
    _, verified_storage_sha256 = require_verified_storage(
        current, detached_storage_proof, producer_sources
    )
    _, sealed_raw, sealed_handoff_sha256 = read_verified_handoff(
        current, producer_sources
    )
    # recover only the handoff bytes already sealed before the crash
    if current["restoredHandoffSha256"] is None:
        create_once_raw(
            current["historyPaths"]["restoredHandoff"],
            sealed_raw,
            "archived restored handoff",
            allow_existing_exact=False,
        )
        current = refresh_context(current)
    _, reset_complete_sha256 = _require_reset_complete(
        current,
        producer_sources,
        allow_failure=True,
        allow_restore_intent=True,
    )
    restored = read_private_json_raw(
        current["historyPaths"]["restoredHandoff"],
        "archived restored handoff",
    )
    intent = read_private_json_raw(
        current["historyPaths"]["resetIntent"], "reset intent"
    )
    # require archive identity to remain the exact sealed handoff
    if restored[1] != sealed_raw or restored[2] != sealed_handoff_sha256:
        raise HistoryError("archived restored handoff differs from storage seal")
    # install only archived verified bytes over the exact prior handoff
    if current["rootHandoffState"] == "prior":
        replace_exact_raw(
            current["fixtureRoot"] / HANDOFF_NAME,
            current["priorHandoffRaw"],
            restored[1],
            "root restore handoff",
        )
    root = read_private_json_raw(
        current["fixtureRoot"] / HANDOFF_NAME, "root restore handoff"
    )
    # require the installed root to match the archived verified bytes
    if root[1] != restored[1]:
        raise HistoryError("installed root handoff differs from verified archive")
    completion_record = read_optional_private_json_raw(
        current["historyPaths"]["completion"], "restore completion"
    )
    # create terminal evidence only when not already durable
    if completion_record is None:
        receipt = {
            "contractVersion": SOURCE_CONTRACTS["completion"][source_version],
            "fixtureId": current["marker"]["fixtureId"],
            "fixtureRoot": str(current["fixtureRoot"]),
            "markerSha256": current["markerSha256"],
            "targetVolume": current["targetVolume"],
            "guardSha256": current["guardSha256"],
            "priorHandoffSha256": current["priorHandoffSha256"],
            "resetIntentSha256": intent[2],
            "resetCompleteSha256": reset_complete_sha256,
            "restoreIntentSha256": current["restoreIntentSha256"],
            "verifiedStorageSha256": verified_storage_sha256,
            "restoredHandoffSha256": restored[2],
            "producerSourceSha256s": current["producerSourceSha256s"],
            "completedAt": utc_timestamp(),
            "nativeEligible": False,
            "officialTarget": None,
        }
        create_once_raw(
            current["historyPaths"]["completion"],
            canonical_json(receipt),
            "restore completion",
            allow_existing_exact=False,
        )
        completion_record = read_private_json_raw(
            current["historyPaths"]["completion"], "restore completion"
        )
    validate_completion(
        completion_record[0],
        current["marker"],
        current["markerSha256"],
        current["targetVolume"],
        current["guardSha256"],
        current["priorHandoffSha256"],
        intent[2],
        reset_complete_sha256,
        current["restoreIntentSha256"],
        verified_storage_sha256,
        restored[2],
        current["producerSourceSha256s"],
    )
    # revalidate both terminal bytes before clearing the replay guard last
    root = read_private_json_raw(
        current["fixtureRoot"] / HANDOFF_NAME, "root restore handoff"
    )
    guard = read_private_json_raw(
        current["fixtureRoot"] / GUARD_NAME, "worker restore guard"
    )
    # reject any finalization race
    if root[1] != restored[1] or guard[1] != current["guardRaw"]:
        raise HistoryError("terminal fixture authority changed before guard clear")
    unlink_exact_raw(
        current["fixtureRoot"] / GUARD_NAME,
        current["guardRaw"],
        "worker restore guard",
    )
    return completion_record[0], completion_record[2]
