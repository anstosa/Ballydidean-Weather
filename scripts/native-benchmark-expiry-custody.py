#!/usr/bin/env python3
"""Capture bounded guard/history evidence before future fixture expiry."""

import base64
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
from datetime import datetime, timezone
from pathlib import Path

DESTINATION_BASE = Path("/var/lib/weather-native-benchmark-expiry-evidence")
ADMISSION_NAME = ".expiry-custody-admission.json"
INTENT_NAME = ".expiry-custody-intent.json"
ARCHIVE_NAME = ".expiry-custody-archive.json"
COMPLETION_NAME = ".expiry-custody-completion.json"
FAILURE_NAME = ".expiry-custody-failure.json"
MAX_MEMBER_BYTES = 65536
MAX_CUSTODY_BYTES = 64 * 1024 * 1024
RETENTION_SECONDS = 24 * 60 * 60
SHA256_RE = re.compile(r"[0-9a-f]{64}")
FIXTURE_ID_RE = re.compile(r"rust-rewrite-[0-9a-f]{16}")
RFC3339_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
UUID_RE = re.compile(r"[A-Za-z0-9.-]{1,128}")
LIFECYCLE_ID_RE = re.compile(r"rust-rewrite-[0-9a-f]{16}:[0-9a-f]{32}")
IMAGE_ID_RE = re.compile(r"sha256:[0-9a-f]{64}")
IMAGE_REFERENCE_RE = re.compile(r"[^\s:@/]+(?:/[^\s:@/]+)*@sha256:[0-9a-f]{64}")
SECRET_DIRECTORY_RE = re.compile(r"\.restore-secrets-[0-9a-f]{16}")
VOLUME_SUFFIXES = tuple(f"slot-{index:02d}" for index in range(1, 6))
PRODUCER_SOURCE_NAMES_V1 = {
    "native-benchmark-fixture-restore.py",
    "native-benchmark-consumed-worker-reset.py",
    "native-benchmark-consumed-worker-history.py",
    "native-benchmark-storage-admission.py",
}
PRODUCER_SOURCE_NAMES_V2 = {
    *PRODUCER_SOURCE_NAMES_V1,
    "native-benchmark-retention-extension.py",
}
PHYSICAL_PROOF_KEYS = {
    "contractVersion",
    "fixtureId",
    "fixtureRoot",
    "markerSha256",
    "approvedCapSha256",
    "guardSha256",
    "sourceRootDevice",
    "sourceRootInode",
    "destinationRoot",
    "destinationDevice",
    "destinationInode",
    "destinationFilesystemSource",
    "destinationFilesystemUuid",
    "fixtureLockProof",
    "fixtureLockProofSha256",
    "cleanupProof",
    "cleanupProofSha256",
    "outerTreeSha256",
    "nativeEligible",
    "officialTarget",
}
ADMISSION_KEYS = {
    "contractVersion",
    "fixtureId",
    "fixtureRoot",
    "markerSha256",
    "approvedCapSha256",
    "guardSha256",
    "destinationRoot",
    "destinationDevice",
    "destinationInode",
    "destinationFilesystemSource",
    "destinationFilesystemUuid",
    "physicalProofSha256",
    "maxMemberBytes",
    "maxMemberCount",
    "maxCustodyBytes",
    "destinationReserveBytes",
    "destinationAvailableBytes",
    "destinationTotalBytes",
    "capturedAt",
    "expiresAt",
    "admitted",
    "allocationAuthorized",
    "custodyAuthorized",
    "nativeEligible",
    "officialTarget",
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
STORAGE_ADMISSION_KEYS = {
    "receiptVersion",
    "capturedAt",
    "phase",
    "fixtureId",
    "fixtureRoot",
    "backingFile",
    "mountpoint",
    "volumeRoot",
    "volumeNamespacePrefix",
    "admissionReceiptPath",
    "copyBytes",
    "backingBytes",
    "otherPeakBytes",
    "maxAdditionalBytes",
    "rootReserveBytes",
    "innerReserveBytes",
    "innerRequiredBytes",
    "peakRequiredBytes",
    "rootAvailableBytes",
    "rootTotalBytes",
    "rootFilesystem",
    "markerPath",
    "markerSha256",
    "approvedCapPath",
    "approvedCapSha256",
    "approvedCapExpiresAt",
    "fixtureOuterAllocatedBytes",
    "fixtureOuterEntryCount",
    "fixtureOuterEntriesSha256",
    "backingPresent",
    "backingAllocationRemainingBytes",
    "otherAllocatedBytes",
    "otherRemainingBytes",
    "unmeasuredOtherReserveBytes",
    "externalCleanupCreditBytes",
    "rootAdmissionRequiredBytes",
    "conservativeAdditionalPeakBytes",
    "sourceArchivePresent",
    "sourceArchiveSha256",
    "sourceArchiveLogicalBytes",
    "sourceArchiveAllocatedBytes",
    "fixtureFilesystem",
    "loopBinding",
    "backingLogicalBytes",
    "backingAllocatedBytes",
    "actualAdditionalPeakBytes",
    "innerAvailableBytes",
    "innerTotalBytes",
    "estimatePassed",
    "actualAdmissionRequired",
    "allocationAuthorized",
    "fixtureUseAuthorized",
    "admitted",
}
RESET_ADMISSION_KEYS = STORAGE_ADMISSION_KEYS | {
    "workerRestoreGuardSha256",
    "priorRestoreHandoffSha256",
    "resetPreflightOnly",
}
HISTORY_KEYS = {
    "reset-intent": {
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
    },
    "reset-complete": {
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
    },
    "restore-intent": {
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
    },
    "verified-storage": {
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
    },
    "completion": {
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
    },
    "failure": {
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
    },
}
HISTORY_CONTRACTS = {
    "reset-intent": "weather-native-worker-current-reset-intent/v1",
    "reset-complete": "weather-native-worker-current-reset-complete/v1",
    "restore-intent": "weather-native-worker-current-restore-intent/v1",
    "verified-storage": "weather-native-worker-current-verified-storage/v1",
    "completion": "weather-native-worker-current-restore-completion/v1",
    "failure": "weather-native-worker-current-restore-failure/v1",
}
HISTORY_CONTRACTS_V2 = {
    "reset-intent": "weather-native-worker-current-reset-intent/v2",
    "reset-complete": "weather-native-worker-current-reset-complete/v2",
    "restore-intent": "weather-native-worker-current-restore-intent/v2",
    "verified-storage": "weather-native-worker-current-verified-storage/v2",
    "completion": "weather-native-worker-current-restore-completion/v2",
}
SOURCE_HISTORY_SUFFIXES = frozenset(HISTORY_CONTRACTS_V2)
HISTORY_SUFFIXES = frozenset(
    {
        "guard",
        "prior-handoff",
        "prior-admission",
        "reset-admission",
        "reset-intent",
        "reset-complete",
        "restore-intent",
        "restored-handoff",
        "verified-storage",
        "completion",
        "failure",
    }
)
FORBIDDEN_RAW_KEYS = {
    "error",
    "cleanupErrors",
    "containerLogTail",
    "stderr",
    "stdout",
    "credentials",
    "password",
    "secretValue",
    "accessToken",
}
FAILURE_DETAIL_KEYS = {
    "stage",
    "errorClass",
    "errorSha256",
    "sourceLocations",
    "errno",
    "returnCode",
    "containerLogTailSha256",
    "containerLogTailBytes",
    "cleanupErrorsSha256",
    "cleanupErrorCount",
    "observedArchiveSha256",
}


class ExpiryCustodyError(RuntimeError):
    """Report one fail-closed expiry custody error."""


CUSTODY_EXCEPTIONS = (
    ExpiryCustodyError,
    RuntimeError,
    OSError,
    ValueError,
    TypeError,
    KeyError,
    UnicodeError,
    subprocess.SubprocessError,
)


# hash one byte sequence
def bytes_sha256(raw):
    return hashlib.sha256(raw).hexdigest()


# hash one stable object
def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


# encode one canonical receipt
def canonical_json(payload):
    try:
        return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ExpiryCustodyError("custody receipt is not JSON") from error


# parse one exact utc timestamp
def parse_timestamp(value, description):
    # reject ambiguous timestamps
    if not isinstance(value, str) or RFC3339_RE.fullmatch(value) is None:
        raise ExpiryCustodyError(f"{description} must use YYYY-MM-DDTHH:MM:SSZ")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError as error:
        raise ExpiryCustodyError(f"{description} is invalid") from error


# require one lowercase digest
def require_sha256(value, description, optional=False):
    # permit only an explicitly optional null digest
    if optional and value is None:
        return None
    # reject malformed values
    if not isinstance(value, str) or SHA256_RE.fullmatch(value) is None:
        raise ExpiryCustodyError(f"{description} must be one lowercase sha256")
    return value


# require one private canonical path
def require_private_path(path, description, kind, owner, mode):
    try:
        metadata = path.lstat()
    except OSError as error:
        raise ExpiryCustodyError(f"{description} is unavailable") from error
    expected_type = stat.S_IFDIR if kind == "directory" else stat.S_IFREG
    # bind type ownership permissions and canonical identity
    if (
        stat.S_IFMT(metadata.st_mode) != expected_type
        or stat.S_IMODE(metadata.st_mode) != mode
        or (metadata.st_uid, metadata.st_gid) != owner
        or path.resolve(strict=True) != path
    ):
        raise ExpiryCustodyError(f"{description} identity differs")
    # reject linked authority files
    if kind == "file" and metadata.st_nlink != 1:
        raise ExpiryCustodyError(f"{description} must not be linked")
    return metadata


# read one stable bounded json artifact
def read_private_json_raw(path, description, owner, maximum):
    metadata = require_private_path(path, description, "file", owner, 0o600)
    # reject empty or oversized authority files
    if metadata.st_size <= 0 or metadata.st_size > maximum:
        raise ExpiryCustodyError(f"{description} size differs")
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        opened = os.fstat(descriptor)
        # bind the opened inode
        if (opened.st_dev, opened.st_ino, opened.st_size) != (
            metadata.st_dev,
            metadata.st_ino,
            metadata.st_size,
        ):
            raise ExpiryCustodyError(f"{description} changed during open")
        chunks = []
        remaining = maximum + 1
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
        # reject mutation during the read
        if (
            len(raw) != metadata.st_size
            or len(raw) > maximum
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
            raise ExpiryCustodyError(f"{description} changed during read")
    finally:
        os.close(descriptor)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ExpiryCustodyError(f"{description} is not valid JSON") from error
    # require one object at every custody boundary
    if not isinstance(payload, dict):
        raise ExpiryCustodyError(f"{description} must be a JSON object")
    return payload, raw, bytes_sha256(raw), metadata


# validate bounded source json recursively
def validate_json_value(value, description, depth=0):
    # cap recursive evidence
    if depth > 16:
        raise ExpiryCustodyError(f"{description} is nested too deeply")
    # validate one object
    if isinstance(value, dict):
        # cap width and key shape
        if len(value) > 4096 or any(
            not isinstance(key, str) or not key or len(key) > 128 for key in value
        ):
            raise ExpiryCustodyError(f"{description} keys differ")
        # reject unsafe raw fields
        if FORBIDDEN_RAW_KEYS.intersection(value):
            raise ExpiryCustodyError(f"{description} contains forbidden raw fields")
        # inspect every member
        for key, member in value.items():
            validate_json_value(member, f"{description}.{key}", depth + 1)
        return
    # validate one list
    if isinstance(value, list):
        # cap list width
        if len(value) > 8192:
            raise ExpiryCustodyError(f"{description} has too many entries")
        # inspect every member
        for index, member in enumerate(value):
            validate_json_value(member, f"{description}[{index}]", depth + 1)
        return
    # accept bounded stable scalars
    if value is None or isinstance(value, (bool, int)):
        return
    # cap string fields
    if isinstance(value, str) and len(value) <= MAX_MEMBER_BYTES:
        return
    raise ExpiryCustodyError(f"{description} contains an unsupported value")


# validate the stable physical proof
def validate_physical_proof(proof, source_root, destination_root):
    # require one closed proof schema
    if not isinstance(proof, dict) or set(proof) != PHYSICAL_PROOF_KEYS:
        raise ExpiryCustodyError("physical proof schema differs")
    validate_json_value(proof, "physical proof")
    fixture_id = proof.get("fixtureId")
    guard_sha256 = require_sha256(
        proof.get("guardSha256"), "guard sha256", optional=True
    )
    fixture_lock = proof.get("fixtureLockProof")
    cleanup = proof.get("cleanupProof")
    # bind fixed identity and authority values
    if (
        proof.get("contractVersion") != "weather-native-expiry-physical-proof/v1"
        or not isinstance(fixture_id, str)
        or FIXTURE_ID_RE.fullmatch(fixture_id) is None
        or proof.get("fixtureRoot") != str(source_root)
        or proof.get("destinationRoot") != str(destination_root)
        or any(
            require_sha256(proof.get(key), key) is None
            for key in (
                "markerSha256",
                "approvedCapSha256",
                "fixtureLockProofSha256",
                "cleanupProofSha256",
                "outerTreeSha256",
            )
        )
        or not all(
            isinstance(proof.get(key), str) and proof[key].isdigit()
            for key in (
                "sourceRootDevice",
                "sourceRootInode",
                "destinationDevice",
                "destinationInode",
            )
        )
        or not isinstance(proof.get("destinationFilesystemSource"), str)
        or not proof["destinationFilesystemSource"].startswith("/")
        or not isinstance(proof.get("destinationFilesystemUuid"), str)
        or UUID_RE.fullmatch(proof["destinationFilesystemUuid"]) is None
        or not isinstance(fixture_lock, dict)
        or digest(fixture_lock) != proof["fixtureLockProofSha256"]
        or fixture_lock.get("fixtureRoot") != str(source_root)
        or fixture_lock.get("exclusive") is not True
        or not isinstance(fixture_lock.get("rootIdentity"), dict)
        or fixture_lock["rootIdentity"].get("device") != proof["sourceRootDevice"]
        or fixture_lock["rootIdentity"].get("inode") != proof["sourceRootInode"]
        or not isinstance(cleanup, dict)
        or digest(cleanup) != proof["cleanupProofSha256"]
        or cleanup.get("markerSha256") != proof["markerSha256"]
        or cleanup.get("approvedCapSha256") != proof["approvedCapSha256"]
        or cleanup.get("outerTreeSha256") != proof["outerTreeSha256"]
        or not isinstance(cleanup.get("fixtureFilesystem"), dict)
        or cleanup["fixtureFilesystem"].get("source")
        == proof["destinationFilesystemSource"]
        or not isinstance(cleanup.get("destinationFilesystem"), dict)
        or cleanup["destinationFilesystem"].get("source")
        != proof["destinationFilesystemSource"]
        or cleanup["destinationFilesystem"].get("uuid")
        != proof["destinationFilesystemUuid"]
        or cleanup.get("allocationAuthorized") is not False
        or cleanup.get("dispositionAuthorized") is not False
        or cleanup.get("prospectiveCleanupCreditBytes") != 0
        or proof.get("nativeEligible") is not False
        or proof.get("officialTarget") is not None
    ):
        raise ExpiryCustodyError("physical proof values differ")
    return fixture_id, guard_sha256


# validate destination admission and live capacity
def validate_destination_admission(
    destination_root,
    proof,
    expected_sha256,
    now,
    owner,
    max_member_count,
    minimum_reserve,
):
    require_sha256(expected_sha256, "destination admission sha256")
    admission, raw, actual_sha256, _ = read_private_json_raw(
        destination_root / ADMISSION_NAME,
        "destination admission",
        owner,
        MAX_MEMBER_BYTES,
    )
    # bind the operator-supplied receipt bytes
    if actual_sha256 != expected_sha256 or set(admission) != ADMISSION_KEYS:
        raise ExpiryCustodyError("destination admission identity differs")
    approved_at = parse_timestamp(admission.get("capturedAt"), "admission capturedAt")
    expires_at = parse_timestamp(admission.get("expiresAt"), "admission expiresAt")
    metadata = os.lstat(destination_root)
    space = os.statvfs(destination_root)
    available = space.f_bavail * space.f_frsize
    total = space.f_blocks * space.f_frsize
    reserve = admission.get("destinationReserveBytes")
    # require current separately admitted capacity
    if (
        admission.get("contractVersion")
        != "weather-native-benchmark-expiry-custody-admission/v1"
        or admission.get("fixtureId") != proof["fixtureId"]
        or admission.get("fixtureRoot") != proof["fixtureRoot"]
        or admission.get("markerSha256") != proof["markerSha256"]
        or admission.get("approvedCapSha256") != proof["approvedCapSha256"]
        or admission.get("guardSha256") != proof["guardSha256"]
        or admission.get("destinationRoot") != str(destination_root)
        or admission.get("destinationDevice") != str(metadata.st_dev)
        or admission.get("destinationInode") != str(metadata.st_ino)
        or admission.get("destinationDevice") != proof["destinationDevice"]
        or admission.get("destinationInode") != proof["destinationInode"]
        or admission.get("destinationFilesystemSource")
        != proof["destinationFilesystemSource"]
        or admission.get("destinationFilesystemUuid")
        != proof["destinationFilesystemUuid"]
        or admission.get("physicalProofSha256") != digest(proof)
        or admission.get("maxMemberBytes") != MAX_MEMBER_BYTES
        or admission.get("maxMemberCount") != max_member_count
        or admission.get("maxCustodyBytes") != MAX_CUSTODY_BYTES
        or not isinstance(reserve, int)
        or isinstance(reserve, bool)
        or reserve < minimum_reserve
        or not isinstance(admission.get("destinationAvailableBytes"), int)
        or admission["destinationAvailableBytes"] < MAX_CUSTODY_BYTES + reserve
        or admission.get("destinationTotalBytes") != total
        or available < MAX_CUSTODY_BYTES + reserve
        or expires_at <= approved_at
        or (expires_at - approved_at).total_seconds() != RETENTION_SECONDS
        or now < approved_at
        or now >= expires_at
        or admission.get("admitted") is not True
        or admission.get("allocationAuthorized") is not True
        or admission.get("custodyAuthorized") is not True
        or admission.get("nativeEligible") is not False
        or admission.get("officialTarget") is not None
    ):
        raise ExpiryCustodyError("destination admission values differ")
    return admission, raw, actual_sha256


# read one fresh production time or one deterministic injected time
def current_capture_time(fixed_now):
    observed = fixed_now if fixed_now is not None else datetime.now(timezone.utc)
    # require every capture boundary clock to be aware utc
    if (
        not isinstance(observed, datetime)
        or observed.tzinfo is None
        or observed.utcoffset().total_seconds() != 0
    ):
        raise ExpiryCustodyError("capture clock must be timezone-aware UTC")
    return observed


# re-read the exact admission and its live capacity before one durable write
def require_current_destination_admission(
    destination_root,
    proof,
    expected_sha256,
    expected_raw,
    fixed_now,
    owner,
    max_member_count,
    minimum_reserve,
):
    observed_now = current_capture_time(fixed_now)
    admission, raw, _ = validate_destination_admission(
        destination_root,
        proof,
        expected_sha256,
        observed_now,
        owner,
        max_member_count,
        minimum_reserve,
    )
    # reject even a same-digest admission byte substitution
    if raw != expected_raw:
        raise ExpiryCustodyError("destination admission bytes changed")
    return admission, observed_now


# resolve one source-bearing history contract without shape inference
def history_source_version(suffix, contract_version):
    # retain v1 and admit v2 only under their exact stage contracts
    if suffix in SOURCE_HISTORY_SUFFIXES:
        if contract_version == HISTORY_CONTRACTS[suffix]:
            return 1
        if contract_version == HISTORY_CONTRACTS_V2[suffix]:
            return 2
    raise ExpiryCustodyError(f"{suffix} source contract version differs")


# validate one explicitly versioned producer source bundle
def validate_producer_source_bundle(payload, source_version):
    producer_sources = payload.get("producerSourceSha256s")
    expected_names = (
        PRODUCER_SOURCE_NAMES_V1
        if source_version == 1
        else PRODUCER_SOURCE_NAMES_V2
    )
    # require the exact versioned names and lowercase digests
    if (
        not isinstance(producer_sources, dict)
        or set(producer_sources) != expected_names
        or any(not isinstance(value, str) or SHA256_RE.fullmatch(value) is None
               for value in producer_sources.values())
    ):
        raise ExpiryCustodyError("producer source bundle differs")


# validate one strict source payload
def validate_source_payload(name, suffix, cycle_sha256, payload, proof):
    validate_json_value(payload, f"source member {name}")
    fixture_id = proof["fixtureId"]
    fixture_root = proof["fixtureRoot"]
    expected_volumes = {
        f"weather-native-benchmark-{fixture_id}-{volume_suffix}"
        for volume_suffix in VOLUME_SUFFIXES
    }
    # validate a root or archived guard
    if suffix == "guard":
        lifecycle_id = payload.get("lifecycleId")
        volume_name = payload.get("volumeName")
        if (
            set(payload) != GUARD_KEYS
            or payload.get("contractVersion")
            != "weather-native-worker-current-restore-required/v1"
            or payload.get("fixtureId") != fixture_id
            or payload.get("fixtureRoot") != fixture_root
            or not isinstance(lifecycle_id, str)
            or LIFECYCLE_ID_RE.fullmatch(lifecycle_id) is None
            or not lifecycle_id.startswith(f"{fixture_id}:")
            or volume_name not in expected_volumes
            or require_sha256(
                payload.get("restoreHandoffSha256"), "guard restore handoff sha256"
            )
            is None
            or payload.get("nativeEligible") is not False
            or payload.get("officialTarget") is not None
        ):
            raise ExpiryCustodyError("guard payload differs")
        return
    # validate exact storage receipts
    if suffix in {"prior-admission", "reset-admission"}:
        expected = (
            RESET_ADMISSION_KEYS
            if suffix == "reset-admission"
            else STORAGE_ADMISSION_KEYS
        )
        expected_phase = (
            "consumed-worker-reset-preflight"
            if suffix == "reset-admission"
            else "actual-admission"
        )
        if (
            set(payload) != expected
            or payload.get("receiptVersion") != "weather-native-benchmark-storage/v1"
            or payload.get("fixtureId") != fixture_id
            or payload.get("fixtureRoot") != fixture_root
            or payload.get("markerSha256") != proof["markerSha256"]
            or payload.get("approvedCapSha256") != proof["approvedCapSha256"]
            or payload.get("phase") != expected_phase
            or payload.get("allocationAuthorized") is not False
            or payload.get("actualAdmissionRequired") is not False
            or payload.get("externalCleanupCreditBytes") != 0
            or payload.get("admitted") is not True
            or (
                suffix == "reset-admission"
                and (
                    payload.get("workerRestoreGuardSha256") != cycle_sha256
                    or payload.get("resetPreflightOnly") is not True
                    or payload.get("fixtureUseAuthorized") is not False
                )
            )
            or (
                suffix == "prior-admission"
                and payload.get("fixtureUseAuthorized") is not True
            )
        ):
            raise ExpiryCustodyError(f"{suffix} payload differs")
        return
    # validate exact restore handoffs
    if suffix in {"prior-handoff", "restored-handoff"}:
        volume_name = payload.get("volumeName")
        credential_value = payload.get("credentialDirectory")
        credential = (
            Path(credential_value) if isinstance(credential_value, str) else Path("")
        )
        if (
            set(payload) != HANDOFF_KEYS
            or payload.get("schemaVersion") != 1
            or payload.get("kind") != "weather-native-rust-rewrite-restore"
            or payload.get("fixtureId") != fixture_id
            or payload.get("fixtureRoot") != fixture_root
            or payload.get("markerSha256") != proof["markerSha256"]
            or payload.get("approvedCapSha256") != proof["approvedCapSha256"]
            or not isinstance(volume_name, str)
            or volume_name not in expected_volumes
            or payload.get("volumeDevice")
            != str(Path(fixture_root) / "mnt" / "docker-volumes" / volume_name)
            or payload.get("databaseName") != "weather"
            or not isinstance(payload.get("imageId"), str)
            or IMAGE_ID_RE.fullmatch(payload["imageId"]) is None
            or not isinstance(payload.get("imageRepoDigest"), str)
            or IMAGE_REFERENCE_RE.fullmatch(payload["imageRepoDigest"]) is None
            or credential.parent != Path(fixture_root)
            or SECRET_DIRECTORY_RE.fullmatch(credential.name) is None
        ):
            raise ExpiryCustodyError(f"{suffix} payload differs")
        return
    expected_keys = HISTORY_KEYS.get(suffix)
    target_volume = payload.get("targetVolume")
    contract_version = payload.get("contractVersion")
    expected_contracts = {HISTORY_CONTRACTS[suffix]} if suffix in HISTORY_CONTRACTS else set()
    # admit source-bearing v2 only alongside the preserved v1 contract
    if suffix in SOURCE_HISTORY_SUFFIXES:
        expected_contracts.add(HISTORY_CONTRACTS_V2[suffix])
    # reject unknown history schemas
    if (
        expected_keys is None
        or set(payload) != expected_keys
        or contract_version not in expected_contracts
        or payload.get("fixtureId") != fixture_id
        or payload.get("fixtureRoot") != fixture_root
        or payload.get("markerSha256") != proof["markerSha256"]
        or payload.get("guardSha256") != cycle_sha256
        or target_volume not in expected_volumes
        or payload.get("nativeEligible") is not False
        or payload.get("officialTarget") is not None
    ):
        raise ExpiryCustodyError(f"{suffix} payload differs")
    # bind each source map to its explicit source-bearing contract
    if suffix in SOURCE_HISTORY_SUFFIXES:
        validate_producer_source_bundle(
            payload, history_source_version(suffix, contract_version)
        )
    # keep failure evidence structured and redacted
    if suffix == "failure":
        failure = payload.get("failure")
        # reject raw or unknown failure details
        if (
            not isinstance(failure, dict)
            or not {"stage", "errorClass", "errorSha256"}.issubset(failure)
            or not set(failure).issubset(FAILURE_DETAIL_KEYS)
            or require_sha256(failure.get("errorSha256"), "failure error sha256")
            is None
            or not isinstance(failure.get("stage"), str)
            or not isinstance(failure.get("errorClass"), str)
        ):
            raise ExpiryCustodyError("failure detail schema differs")
    # validate embedded admission bytes instead of trusting a base64 field name
    if suffix == "restore-intent":
        embedded = decode_embedded_json(
            payload.get("postResetAdmissionRawBase64"), "restore intent admission"
        )
        if bytes_sha256(embedded[1]) != payload.get("postResetAdmissionSha256"):
            raise ExpiryCustodyError("restore intent admission digest differs")
        validate_source_payload(
            name, "prior-admission", cycle_sha256, embedded[0], proof
        )
    # validate embedded handoff bytes before admitting verified storage
    if suffix == "verified-storage":
        embedded = decode_embedded_json(
            payload.get("newHandoffRawBase64"), "verified storage handoff"
        )
        if bytes_sha256(embedded[1]) != payload.get("newHandoffSha256"):
            raise ExpiryCustodyError("verified storage handoff digest differs")
        validate_source_payload(
            name, "restored-handoff", cycle_sha256, embedded[0], proof
        )


# decode one bounded embedded json object
def decode_embedded_json(value, description):
    if not isinstance(value, str) or len(value) > MAX_MEMBER_BYTES * 2:
        raise ExpiryCustodyError(f"{description} encoding differs")
    try:
        raw = base64.b64decode(value.encode("ascii"), validate=True)
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError, json.JSONDecodeError) as error:
        raise ExpiryCustodyError(f"{description} encoding differs") from error
    # require exact bounded object bytes
    if not isinstance(payload, dict) or not 0 < len(raw) <= MAX_MEMBER_BYTES:
        raise ExpiryCustodyError(f"{description} values differ")
    return payload, raw


# read one stable source member
def read_source_member(path, kind, suffix, cycle_sha256, proof, owner):
    payload, raw, sha256, metadata = read_private_json_raw(
        path,
        f"expiry source {path.name}",
        owner,
        MAX_MEMBER_BYTES,
    )
    validate_source_payload(path.name, suffix, cycle_sha256, payload, proof)
    return {
        "sourceName": path.name,
        "kind": kind,
        "cycleSha256": cycle_sha256,
        "suffix": suffix,
        "rawSha256": sha256,
        "rawBytes": len(raw),
        "identity": {
            "device": str(metadata.st_dev),
            "inode": str(metadata.st_ino),
            "mode": stat.S_IMODE(metadata.st_mode),
            "uid": metadata.st_uid,
            "gid": metadata.st_gid,
            "links": metadata.st_nlink,
            "modifiedNs": metadata.st_mtime_ns,
            "changedNs": metadata.st_ctime_ns,
        },
        "raw": raw,
    }


# parse one already bounded source member
def member_payload(member):
    try:
        payload = json.loads(member["raw"].decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ExpiryCustodyError("retained member payload changed") from error
    # retain only the previously validated object form
    if not isinstance(payload, dict):
        raise ExpiryCustodyError("retained member payload differs")
    return payload


# require one raw digest link when both artifacts exist
def require_member_link(payload, key, member, description):
    # preserve a missing target as an incomplete subset
    if member is None:
        return
    # reject a present target whose predecessor link differs
    if payload.get(key) != member["rawSha256"]:
        raise ExpiryCustodyError(f"{description} digest link differs")


# require all retained references to one logical artifact to agree
def require_reference_agreement(values, description):
    retained = {value for value in values if value is not None}
    # reject contradictory references without requiring a missing artifact
    if len(retained) > 1:
        raise ExpiryCustodyError(f"{description} references differ")


# require one failure's claimed later stages to retain their exact artifacts
def failure_references_complete(payload, history):
    required = set()
    # require each referenced stage and every earlier stage needed to link it
    for key, suffixes in (
        ("resetCompleteSha256", {"reset-complete"}),
        ("restoreIntentSha256", {"reset-complete", "restore-intent"}),
        (
            "verifiedStorageSha256",
            {"reset-complete", "restore-intent", "verified-storage"},
        ),
        (
            "restoredHandoffSha256",
            {
                "reset-complete",
                "restore-intent",
                "verified-storage",
                "restored-handoff",
            },
        ),
    ):
        # preserve an absent or partial referenced chain as incomplete
        if payload.get(key) is not None:
            required.update(suffixes)
    return required.issubset(history)


# validate one cycle's present raw digest links
def validate_cycle_links(cycle, entry):
    history = entry["history"]
    root_guard = entry["rootGuard"]
    root_reset = entry["rootReset"]
    archived_guard = history.get("guard")
    guard = archived_guard or root_guard
    # require root and archived aliases to retain identical bytes
    if (
        root_guard is not None
        and archived_guard is not None
        and root_guard["raw"] != archived_guard["raw"]
    ):
        raise ExpiryCustodyError("root and archived guard bytes differ")
    archived_reset = history.get("reset-admission")
    # require root and archived reset admissions to retain identical bytes
    if (
        root_reset is not None
        and archived_reset is not None
        and root_reset["raw"] != archived_reset["raw"]
    ):
        raise ExpiryCustodyError("root and archived reset admission bytes differ")
    payloads = {suffix: member_payload(member) for suffix, member in history.items()}
    guard_payload = member_payload(guard) if guard is not None else None
    # bind every retained guard to the exact cycle identity
    if guard is not None and guard["rawSha256"] != cycle:
        raise ExpiryCustodyError("cycle guard digest differs")
    prior = history.get("prior-handoff")
    prior_payload = payloads.get("prior-handoff")
    prior_admission = history.get("prior-admission")
    reset_admission = archived_reset
    reset_payload = payloads.get("reset-admission")
    reset_intent = history.get("reset-intent")
    reset_intent_payload = payloads.get("reset-intent")
    reset_complete = history.get("reset-complete")
    reset_complete_payload = payloads.get("reset-complete")
    restore_intent = history.get("restore-intent")
    restore_intent_payload = payloads.get("restore-intent")
    verified = history.get("verified-storage")
    verified_payload = payloads.get("verified-storage")
    restored = history.get("restored-handoff")
    restored_payload = payloads.get("restored-handoff")
    completion_payload = payloads.get("completion")
    failure_payload = payloads.get("failure")
    # validate every present direct predecessor edge
    if guard_payload is not None:
        require_member_link(
            guard_payload, "restoreHandoffSha256", prior, "guard to prior handoff"
        )
    if prior_payload is not None:
        require_member_link(
            prior_payload,
            "admissionReceiptSha256",
            prior_admission,
            "prior handoff to admission",
        )
    if reset_payload is not None:
        require_member_link(
            reset_payload,
            "priorRestoreHandoffSha256",
            prior,
            "reset admission to prior handoff",
        )
    if reset_intent_payload is not None:
        require_member_link(
            reset_intent_payload,
            "priorHandoffSha256",
            prior,
            "reset intent to prior handoff",
        )
        require_member_link(
            reset_intent_payload,
            "priorAdmissionSha256",
            prior_admission,
            "reset intent to prior admission",
        )
        require_member_link(
            reset_intent_payload,
            "resetAdmissionSha256",
            reset_admission,
            "reset intent to reset admission",
        )
    if reset_complete_payload is not None:
        require_member_link(
            reset_complete_payload,
            "resetIntentSha256",
            reset_intent,
            "reset completion to intent",
        )
    if restore_intent_payload is not None:
        require_member_link(
            restore_intent_payload,
            "resetIntentSha256",
            reset_intent,
            "restore intent to reset intent",
        )
        require_member_link(
            restore_intent_payload,
            "resetCompleteSha256",
            reset_complete,
            "restore intent to reset completion",
        )
    if verified_payload is not None:
        require_member_link(
            verified_payload,
            "resetIntentSha256",
            reset_intent,
            "verified storage to reset intent",
        )
        require_member_link(
            verified_payload,
            "resetCompleteSha256",
            reset_complete,
            "verified storage to reset completion",
        )
        require_member_link(
            verified_payload,
            "restoreIntentSha256",
            restore_intent,
            "verified storage to restore intent",
        )
    if restored_payload is not None and verified_payload is not None:
        embedded = decode_embedded_json(
            verified_payload["newHandoffRawBase64"], "verified storage handoff"
        )
        # require exact sealed handoff bytes, not only their digest
        if restored["raw"] != embedded[1]:
            raise ExpiryCustodyError("restored handoff bytes differ from seal")
    if completion_payload is not None:
        for key, target, description in (
            ("resetIntentSha256", reset_intent, "completion to reset intent"),
            ("resetCompleteSha256", reset_complete, "completion to reset completion"),
            ("restoreIntentSha256", restore_intent, "completion to restore intent"),
            ("verifiedStorageSha256", verified, "completion to verified storage"),
            ("restoredHandoffSha256", restored, "completion to restored handoff"),
        ):
            require_member_link(completion_payload, key, target, description)
    if failure_payload is not None:
        for key, target, description in (
            ("resetIntentSha256", reset_intent, "failure to reset intent"),
            ("resetCompleteSha256", reset_complete, "failure to reset completion"),
            ("restoreIntentSha256", restore_intent, "failure to restore intent"),
            ("verifiedStorageSha256", verified, "failure to verified storage"),
            ("restoredHandoffSha256", restored, "failure to restored handoff"),
        ):
            require_member_link(failure_payload, key, target, description)
    # require all independent target-volume observations to agree
    target_values = []
    if guard_payload is not None:
        target_values.append(guard_payload.get("volumeName"))
    for payload in payloads.values():
        # include handoff and lifecycle target fields under their exact names
        target_values.append(payload.get("volumeName") or payload.get("targetVolume"))
    require_reference_agreement(target_values, "cycle target volume")
    # require every prior-handoff observation to agree even if its file is missing
    require_reference_agreement(
        [
            guard_payload.get("restoreHandoffSha256") if guard_payload else None,
            reset_payload.get("priorRestoreHandoffSha256") if reset_payload else None,
            *[
                payload.get("priorHandoffSha256")
                for payload in payloads.values()
                if "priorHandoffSha256" in payload
            ],
        ],
        "prior handoff",
    )
    # bind the post-reset admission through intent, verification, and handoff
    require_reference_agreement(
        [
            restore_intent_payload.get("postResetAdmissionSha256")
            if restore_intent_payload
            else None,
            verified_payload.get("postResetAdmissionSha256")
            if verified_payload
            else None,
            restored_payload.get("admissionReceiptSha256")
            if restored_payload
            else None,
        ],
        "post-reset admission",
    )
    # require every later-stage reference to agree across retained subsets
    for key, description in (
        ("resetIntentSha256", "reset intent"),
        ("resetCompleteSha256", "reset completion"),
        ("restoreIntentSha256", "restore intent"),
        ("verifiedStorageSha256", "verified storage"),
        ("restoredHandoffSha256", "restored handoff"),
    ):
        require_reference_agreement(
            [payload.get(key) for payload in payloads.values() if key in payload],
            description,
        )
    # reject mixed v1/v2 producer schemas even when caller-chosen values overlap
    require_reference_agreement(
        [
            history_source_version(suffix, payload.get("contractVersion"))
            for suffix, payload in payloads.items()
            if suffix in SOURCE_HISTORY_SUFFIXES
        ],
        "producer source schema version",
    )
    # require producer bundle identity to remain stable across linked stages
    require_reference_agreement(
        [
            digest(payload["producerSourceSha256s"])
            for payload in payloads.values()
            if isinstance(payload.get("producerSourceSha256s"), dict)
        ],
        "producer source bundle",
    )
    required_completion = {
        "guard",
        "prior-handoff",
        "prior-admission",
        "reset-admission",
        "reset-intent",
        "reset-complete",
        "restore-intent",
        "verified-storage",
        "restored-handoff",
        "completion",
    }
    required_failure = {
        "guard",
        "prior-handoff",
        "prior-admission",
        "reset-admission",
        "reset-intent",
        "failure",
    }
    present = set(history)
    failure_complete = required_failure.issubset(present)
    # do not promote a failure with a claimed but absent later-stage artifact
    if failure_complete:
        failure_complete = failure_references_complete(failure_payload, present)
    return required_completion.issubset(present), failure_complete


# classify all retained lifecycle subsets
def classify_cycles(members, active_guard_sha256):
    cycles = {}
    # collect each cycle's retained suffixes
    for member in members:
        cycle = member["cycleSha256"]
        entry = cycles.setdefault(
            cycle,
            {"rootGuard": None, "rootReset": None, "history": {}},
        )
        # classify the two fixed root members
        if member["kind"] == "root-guard":
            entry["rootGuard"] = member
        elif member["kind"] == "root-reset-admission":
            entry["rootReset"] = member
        else:
            # reject duplicate suffix artifacts inside one cycle
            if member["suffix"] in entry["history"]:
                raise ExpiryCustodyError("history cycle contains duplicate suffixes")
            entry["history"][member["suffix"]] = member
    result = []
    # classify every independently retained cycle
    for cycle, entry in sorted(cycles.items()):
        suffixes = sorted(entry["history"])
        completion_chain, failure_chain = validate_cycle_links(cycle, entry)
        guard_at_root = entry["rootGuard"] is not None
        reset_at_root = entry["rootReset"] is not None
        # promote only a complete, linked, finalized producer chain
        if completion_chain and "failure" in suffixes and cycle != active_guard_sha256:
            state = "completed-after-failure"
        elif failure_chain:
            state = "failed"
        elif completion_chain and cycle != active_guard_sha256:
            state = "completed"
        elif guard_at_root and not suffixes:
            state = "entered"
        else:
            state = "incomplete"
        result.append(
            {
                "guardSha256": cycle,
                "state": state,
                "guardAtRoot": guard_at_root,
                "resetAdmissionAtRoot": reset_at_root,
                "suffixes": suffixes,
                "completionChainComplete": completion_chain,
                "failureChainComplete": failure_chain,
            }
        )
    # classify the source as a whole
    if active_guard_sha256 is not None:
        active = next(
            item for item in result if item["guardSha256"] == active_guard_sha256
        )
        overall = active["state"]
    elif result and all(item["state"].startswith("completed") for item in result):
        overall = "completed"
    elif any(item["state"] == "failed" for item in result):
        overall = "failed"
    else:
        overall = "incomplete"
    return result, overall


# snapshot every allowlisted historical cycle
def snapshot_source(source_root, proof, storage, owner):
    outer = storage.validate_outer_tree(
        source_root,
        Path(proof["fixtureRoot"]) / "mnt",
        owner_uid=owner[0],
    )
    # bind the storage validator observation
    if outer.get("entriesSha256") != proof["outerTreeSha256"]:
        raise ExpiryCustodyError("source outer-tree proof differs")
    guard_name = storage.WORKER_RESTORE_GUARD_NAME
    reset_name = storage.RESET_ADMISSION_NAME
    guard_path = source_root / guard_name
    reset_path = source_root / reset_name
    guard_present = guard_path.exists() or guard_path.is_symlink()
    reset_present = reset_path.exists() or reset_path.is_symlink()
    members = []
    active_guard_sha256 = proof["guardSha256"]
    # bind root-guard presence to physical proof
    if guard_present != (active_guard_sha256 is not None):
        raise ExpiryCustodyError("root guard presence differs from physical proof")
    # capture an active root guard
    if guard_present:
        member = read_source_member(
            guard_path, "root-guard", "guard", active_guard_sha256, proof, owner
        )
        # bind the raw guard digest
        if member["rawSha256"] != active_guard_sha256:
            raise ExpiryCustodyError("root guard digest differs")
        members.append(member)
    # capture a present fixed reset admission
    if reset_present:
        payload, _, _, _ = read_private_json_raw(
            reset_path, "root reset admission", owner, MAX_MEMBER_BYTES
        )
        reset_cycle = require_sha256(
            payload.get("workerRestoreGuardSha256"), "reset admission guard sha256"
        )
        members.append(
            read_source_member(
                reset_path,
                "root-reset-admission",
                "reset-admission",
                reset_cycle,
                proof,
                owner,
            )
        )
    seen_names = set()
    # capture every recognized cycle without dropping partial history
    for child in sorted(source_root.iterdir(), key=lambda value: value.name):
        match = storage.RESTORE_HISTORY_PATTERN.fullmatch(child.name)
        # skip fixed non-history members
        if match is None:
            continue
        cycle_sha256, suffix = match.groups()
        # reject duplicate or drifted closed names
        if child.name in seen_names or suffix not in HISTORY_SUFFIXES:
            raise ExpiryCustodyError("history member identity differs")
        seen_names.add(child.name)
        member = read_source_member(
            child, "history", suffix, cycle_sha256, proof, owner
        )
        # bind archived guard bytes to its filename digest
        if suffix == "guard" and member["rawSha256"] != cycle_sha256:
            raise ExpiryCustodyError("archived guard digest differs")
        members.append(member)
    max_members = storage.MAX_RESTORE_HISTORY_MEMBERS + 2
    # enforce the shared count and aggregate source bound
    if (
        not members
        or len(members) > max_members
        or sum(member["rawBytes"] for member in members) > MAX_CUSTODY_BYTES
    ):
        raise ExpiryCustodyError("source custody exceeds its fixed bound")
    cycles, state = classify_cycles(members, active_guard_sha256)
    return members, cycles, state, outer


# strip raw bytes for one manifest
def manifest_members(members):
    result = []
    # retain identities without duplicating raw bytes
    for member in members:
        result.append({key: value for key, value in member.items() if key != "raw"})
    return result


# stage one private artifact
def stage_private_raw(path, raw):
    temporary = (
        path.parent / f".expiry-custody-tmp-{os.getpid()}-{secrets.token_hex(8)}"
    )
    descriptor = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW,
        0o600,
    )
    succeeded = False
    try:
        offset = 0
        # complete every write
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            # reject stalled storage
            if written <= 0:
                raise ExpiryCustodyError("custody artifact write made no progress")
            offset += written
        os.fsync(descriptor)
        succeeded = True
    finally:
        os.close(descriptor)
        # remove only an incomplete staging artifact
        if not succeeded:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
    return temporary


# publish one immutable private artifact
def create_once_raw(path, raw, description, owner):
    # reject oversized receipts before allocating any destination blocks
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_CUSTODY_BYTES:
        raise ExpiryCustodyError(f"{description} exceeds the custody bound")
    # forbid every replay or overwrite
    if path.exists() or path.is_symlink():
        raise ExpiryCustodyError(f"{description} already exists")
    temporary = stage_private_raw(path, raw)
    try:
        os.link(temporary, path, follow_symlinks=False)
        temporary.unlink()
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        # remove only this invocation staging path
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise
    retained = read_private_json_raw(path, description, owner, MAX_CUSTODY_BYTES)
    # require exact retained bytes
    if retained[1] != raw:
        raise ExpiryCustodyError(f"{description} changed after creation")
    return retained


# account actual custody artifact blocks
def validate_destination_budget(destination_root, admission, owner):
    permitted = {
        ADMISSION_NAME,
        INTENT_NAME,
        ARCHIVE_NAME,
        COMPLETION_NAME,
        FAILURE_NAME,
    }
    allocated = 0
    # reject every unexpected destination member
    for child in destination_root.iterdir():
        if child.name not in permitted:
            raise ExpiryCustodyError("destination contains an unexpected member")
        metadata = child.lstat()
        # require direct private evidence files
        if (
            not stat.S_ISREG(metadata.st_mode)
            or stat.S_IMODE(metadata.st_mode) != 0o600
            or (metadata.st_uid, metadata.st_gid) != owner
            or metadata.st_nlink != 1
            or child.resolve(strict=True) != child
        ):
            raise ExpiryCustodyError("destination evidence identity differs")
        # charge custody artifacts except prior admission
        if child.name != ADMISSION_NAME:
            allocated += metadata.st_blocks * 512
    space = os.statvfs(destination_root)
    available = space.f_bavail * space.f_frsize
    remaining = MAX_CUSTODY_BYTES - allocated
    # preserve the complete admitted budget and reserve
    if allocated > MAX_CUSTODY_BYTES or available < admission[
        "destinationReserveBytes"
    ] + max(remaining, 0):
        raise ExpiryCustodyError("destination custody budget is unavailable")
    return allocated


# reserve actual blocks before one immutable write
def require_write_budget(destination_root, admission, raw, owner):
    allocated = validate_destination_budget(destination_root, admission, owner)
    space = os.statvfs(destination_root)
    fragment = space.f_frsize
    projected = ((len(raw) + fragment - 1) // fragment) * fragment
    # reject a write that could cross the admitted aggregate cap
    if allocated + projected > MAX_CUSTODY_BYTES:
        raise ExpiryCustodyError("custody artifact exceeds aggregate budget")


# require one exact stable revalidation
def require_revalidation(revalidate, stage, expected):
    try:
        observed = revalidate(stage)
    except CUSTODY_EXCEPTIONS:
        raise ExpiryCustodyError("physical custody revalidation failed") from None
    # reject time-varying or changed proof
    if observed != expected:
        raise ExpiryCustodyError("physical custody proof changed")


# write one redacted failure after intent
def record_failure(destination_root, admission, admission_raw, stage, error, owner):
    failure = {
        "contractVersion": "weather-native-benchmark-expiry-custody-failure/v1",
        "stage": stage,
        "errorClass": type(error).__name__,
        "errorSha256": bytes_sha256(str(error).encode("utf-8", errors="replace")),
        "errno": error.errno if isinstance(error, OSError) else None,
        "admissionSha256": bytes_sha256(admission_raw),
        "nativeEligible": False,
        "officialTarget": None,
    }
    raw = canonical_json(failure)
    require_write_budget(destination_root, admission, raw, owner)
    return create_once_raw(
        destination_root / FAILURE_NAME,
        raw,
        "custody failure",
        owner,
    )


# validate fixed roots and physical directory identities
def validate_roots(
    source_root,
    destination_root,
    destination_base,
    physical_proof,
    owner,
):
    source_metadata = require_private_path(
        source_root, "source fixture root", "directory", owner, 0o700
    )
    require_private_path(
        destination_base, "custody destination base", "directory", owner, 0o700
    )
    destination_metadata = require_private_path(
        destination_root, "custody destination root", "directory", owner, 0o700
    )
    # bind the disjoint fixed destination namespace
    if (
        destination_root.parent != destination_base
        or destination_root.name != source_root.name
        or destination_root == source_root
        or source_root in destination_root.parents
        or destination_root in source_root.parents
    ):
        raise ExpiryCustodyError("custody destination namespace differs")
    fixture_id, guard_sha256 = validate_physical_proof(
        physical_proof, source_root, destination_root
    )
    # bind live directory identities to the stable proof
    if (
        source_root.name != fixture_id
        or str(source_metadata.st_dev) != physical_proof["sourceRootDevice"]
        or str(source_metadata.st_ino) != physical_proof["sourceRootInode"]
        or str(destination_metadata.st_dev) != physical_proof["destinationDevice"]
        or str(destination_metadata.st_ino) != physical_proof["destinationInode"]
    ):
        raise ExpiryCustodyError("custody root identity differs")
    return guard_sha256


# validate the captured intent schema
def validate_intent(intent, proof, admission_sha256, manifest, cycles, state, outer):
    expected_keys = {
        "contractVersion",
        "fixtureId",
        "fixtureRoot",
        "markerSha256",
        "approvedCapSha256",
        "activeGuardSha256",
        "destinationRoot",
        "destinationAdmissionSha256",
        "physicalProofSha256",
        "physicalProof",
        "sourceOuterTree",
        "sourceState",
        "sourceCycles",
        "sourceMemberCount",
        "sourceRawBytes",
        "sourceManifestSha256",
        "sourceMembers",
        "createdAt",
        "dispositionAuthorized",
        "nativeEligible",
        "officialTarget",
    }
    # require every immutable intent binding
    if (
        set(intent) != expected_keys
        or intent.get("contractVersion")
        != "weather-native-benchmark-expiry-custody-intent/v1"
        or intent.get("fixtureId") != proof["fixtureId"]
        or intent.get("fixtureRoot") != proof["fixtureRoot"]
        or intent.get("markerSha256") != proof["markerSha256"]
        or intent.get("approvedCapSha256") != proof["approvedCapSha256"]
        or intent.get("activeGuardSha256") != proof["guardSha256"]
        or intent.get("destinationRoot") != proof["destinationRoot"]
        or intent.get("destinationAdmissionSha256") != admission_sha256
        or intent.get("physicalProofSha256") != digest(proof)
        or intent.get("physicalProof") != proof
        or intent.get("sourceOuterTree") != outer
        or intent.get("sourceState") != state
        or intent.get("sourceCycles") != cycles
        or intent.get("sourceMemberCount") != len(manifest)
        or intent.get("sourceRawBytes") != sum(item["rawBytes"] for item in manifest)
        or intent.get("sourceManifestSha256") != digest(manifest)
        or intent.get("sourceMembers") != manifest
        or intent.get("dispositionAuthorized") is not False
        or intent.get("nativeEligible") is not False
        or intent.get("officialTarget") is not None
    ):
        raise ExpiryCustodyError("custody intent values differ")


# decode and verify exact archived members
def decode_archive_members(archive_members):
    if not isinstance(archive_members, list):
        raise ExpiryCustodyError("custody archive members differ")
    result = []
    # decode every exact member without normalizing source bytes
    for archived in archive_members:
        if not isinstance(archived, dict) or "rawBase64" not in archived:
            raise ExpiryCustodyError("custody archive member schema differs")
        manifest = {key: value for key, value in archived.items() if key != "rawBase64"}
        try:
            raw = base64.b64decode(archived["rawBase64"].encode("ascii"), validate=True)
        except (UnicodeError, ValueError) as error:
            raise ExpiryCustodyError(
                "custody archive member encoding differs"
            ) from error
        # bind decoded bytes to manifest
        if (
            len(raw) != manifest.get("rawBytes")
            or len(raw) > MAX_MEMBER_BYTES
            or bytes_sha256(raw) != manifest.get("rawSha256")
        ):
            raise ExpiryCustodyError("custody archive member bytes differ")
        result.append({**manifest, "raw": raw})
    return result


# validate the retained archive schema and bytes
def validate_archive(
    archive, archive_raw, intent_sha256, manifest, members, cycles, state, proof
):
    expected_keys = {
        "contractVersion",
        "fixtureId",
        "activeGuardSha256",
        "intentSha256",
        "sourceState",
        "sourceCycles",
        "sourceManifestSha256",
        "members",
        "nativeEligible",
        "officialTarget",
    }
    decoded = decode_archive_members(archive.get("members"))
    # require exact source bytes and chain
    if (
        set(archive) != expected_keys
        or archive.get("contractVersion")
        != "weather-native-benchmark-expiry-custody-archive/v1"
        or archive.get("fixtureId") != proof["fixtureId"]
        or archive.get("activeGuardSha256") != proof["guardSha256"]
        or archive.get("intentSha256") != intent_sha256
        or archive.get("sourceState") != state
        or archive.get("sourceCycles") != cycles
        or archive.get("sourceManifestSha256") != digest(manifest)
        or manifest_members(decoded) != manifest
        or decoded != members
        or len(archive_raw) > MAX_CUSTODY_BYTES
        or archive.get("nativeEligible") is not False
        or archive.get("officialTarget") is not None
    ):
        raise ExpiryCustodyError("custody archive values differ")


# validate the retained completion chain
def validate_completion(
    completion,
    completion_sha256,
    expected_completion_sha256,
    proof,
    admission_sha256,
    intent_sha256,
    archive_sha256,
    manifest,
    cycles,
    state,
):
    expected_keys = {
        "contractVersion",
        "fixtureId",
        "fixtureRoot",
        "activeGuardSha256",
        "destinationAdmissionSha256",
        "intentSha256",
        "archiveSha256",
        "sourceState",
        "sourceCycles",
        "sourceManifestSha256",
        "sourceMemberCount",
        "sourceRawBytes",
        "completedAt",
        "dispositionAuthorized",
        "nativeEligible",
        "officialTarget",
    }
    # require exact terminal authority and nonauthorization
    if (
        completion_sha256 != expected_completion_sha256
        or set(completion) != expected_keys
        or completion.get("contractVersion")
        != "weather-native-benchmark-expiry-custody-completion/v1"
        or completion.get("fixtureId") != proof["fixtureId"]
        or completion.get("fixtureRoot") != proof["fixtureRoot"]
        or completion.get("activeGuardSha256") != proof["guardSha256"]
        or completion.get("destinationAdmissionSha256") != admission_sha256
        or completion.get("intentSha256") != intent_sha256
        or completion.get("archiveSha256") != archive_sha256
        or completion.get("sourceState") != state
        or completion.get("sourceCycles") != cycles
        or completion.get("sourceManifestSha256") != digest(manifest)
        or completion.get("sourceMemberCount") != len(manifest)
        or completion.get("sourceRawBytes")
        != sum(item["rawBytes"] for item in manifest)
        or completion.get("dispositionAuthorized") is not False
        or completion.get("nativeEligible") is not False
        or completion.get("officialTarget") is not None
    ):
        raise ExpiryCustodyError("custody completion values differ")


# read and verify a complete immutable custody chain
def verify_expiry_custody(
    source_root,
    destination_root,
    physical_proof,
    expected_admission_sha256,
    expected_completion_sha256,
    storage,
    *,
    now=None,
    authority_owner=(0, 0),
    destination_base=DESTINATION_BASE,
):
    source_root = Path(source_root)
    destination_root = Path(destination_root)
    destination_base = Path(destination_base)
    captured_now = now or datetime.now(timezone.utc)
    # require an aware utc clock
    if (
        not isinstance(captured_now, datetime)
        or captured_now.tzinfo is None
        or captured_now.utcoffset().total_seconds() != 0
    ):
        raise ExpiryCustodyError("verification clock must be timezone-aware UTC")
    validate_roots(
        source_root, destination_root, destination_base, physical_proof, authority_owner
    )
    max_member_count = storage.MAX_RESTORE_HISTORY_MEMBERS + 2
    admission, _, admission_sha256 = validate_destination_admission(
        destination_root,
        physical_proof,
        expected_admission_sha256,
        captured_now,
        authority_owner,
        max_member_count,
        storage.ROOT_RESERVE_BYTES,
    )
    # require exactly one complete custody chain and no failure artifact
    if {child.name for child in destination_root.iterdir()} != {
        ADMISSION_NAME,
        INTENT_NAME,
        ARCHIVE_NAME,
        COMPLETION_NAME,
    }:
        raise ExpiryCustodyError("terminal custody destination members differ")
    validate_destination_budget(destination_root, admission, authority_owner)
    members, cycles, state, outer = snapshot_source(
        source_root, physical_proof, storage, authority_owner
    )
    manifest = manifest_members(members)
    intent, _, intent_sha256, _ = read_private_json_raw(
        destination_root / INTENT_NAME,
        "custody intent",
        authority_owner,
        MAX_CUSTODY_BYTES,
    )
    validate_intent(
        intent, physical_proof, admission_sha256, manifest, cycles, state, outer
    )
    archive, archive_raw, archive_sha256, _ = read_private_json_raw(
        destination_root / ARCHIVE_NAME,
        "custody archive",
        authority_owner,
        MAX_CUSTODY_BYTES,
    )
    validate_archive(
        archive,
        archive_raw,
        intent_sha256,
        manifest,
        members,
        cycles,
        state,
        physical_proof,
    )
    completion, _, completion_sha256, _ = read_private_json_raw(
        destination_root / COMPLETION_NAME,
        "custody completion",
        authority_owner,
        MAX_CUSTODY_BYTES,
    )
    require_sha256(expected_completion_sha256, "expected completion sha256")
    validate_completion(
        completion,
        completion_sha256,
        expected_completion_sha256,
        physical_proof,
        admission_sha256,
        intent_sha256,
        archive_sha256,
        manifest,
        cycles,
        state,
    )
    return {
        "contractVersion": "weather-native-benchmark-expiry-custody-verification/v1",
        "fixtureId": physical_proof["fixtureId"],
        "completionSha256": completion_sha256,
        "sourceState": state,
        "sourceCycles": cycles,
        "sourceMembers": manifest,
        "sourceMemberCount": len(manifest),
        "dispositionAuthorized": False,
        "nativeEligible": False,
        "officialTarget": None,
    }


# capture exact source evidence without authorizing disposition
def capture_expiry_custody(
    source_root,
    destination_root,
    physical_proof,
    expected_admission_sha256,
    revalidate,
    storage,
    *,
    now=None,
    authority_owner=(0, 0),
    destination_base=DESTINATION_BASE,
):
    source_root = Path(source_root)
    destination_root = Path(destination_root)
    destination_base = Path(destination_base)
    captured_now = current_capture_time(now)
    validate_roots(
        source_root, destination_root, destination_base, physical_proof, authority_owner
    )
    max_member_count = storage.MAX_RESTORE_HISTORY_MEMBERS + 2
    admission, admission_raw, admission_sha256 = validate_destination_admission(
        destination_root,
        physical_proof,
        expected_admission_sha256,
        captured_now,
        authority_owner,
        max_member_count,
        storage.ROOT_RESERVE_BYTES,
    )
    # require an unentered destination
    if {child.name for child in destination_root.iterdir()} != {ADMISSION_NAME}:
        raise ExpiryCustodyError("custody destination was already entered")
    validate_destination_budget(destination_root, admission, authority_owner)
    require_revalidation(revalidate, "before-intent", physical_proof)
    members, cycles, state, outer = snapshot_source(
        source_root, physical_proof, storage, authority_owner
    )
    manifest = manifest_members(members)
    intent = {
        "contractVersion": "weather-native-benchmark-expiry-custody-intent/v1",
        "fixtureId": physical_proof["fixtureId"],
        "fixtureRoot": physical_proof["fixtureRoot"],
        "markerSha256": physical_proof["markerSha256"],
        "approvedCapSha256": physical_proof["approvedCapSha256"],
        "activeGuardSha256": physical_proof["guardSha256"],
        "destinationRoot": str(destination_root),
        "destinationAdmissionSha256": admission_sha256,
        "physicalProofSha256": digest(physical_proof),
        "physicalProof": physical_proof,
        "sourceOuterTree": outer,
        "sourceState": state,
        "sourceCycles": cycles,
        "sourceMemberCount": len(members),
        "sourceRawBytes": sum(member["rawBytes"] for member in members),
        "sourceManifestSha256": digest(manifest),
        "sourceMembers": manifest,
        "createdAt": captured_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dispositionAuthorized": False,
        "nativeEligible": False,
        "officialTarget": None,
    }
    stage = "intent"
    try:
        intent_raw = canonical_json(intent)
        admission, _ = require_current_destination_admission(
            destination_root,
            physical_proof,
            admission_sha256,
            admission_raw,
            now,
            authority_owner,
            max_member_count,
            storage.ROOT_RESERVE_BYTES,
        )
        require_write_budget(destination_root, admission, intent_raw, authority_owner)
        intent_record = create_once_raw(
            destination_root / INTENT_NAME,
            intent_raw,
            "custody intent",
            authority_owner,
        )
        stage = "after-intent"
        validate_destination_budget(destination_root, admission, authority_owner)
        require_revalidation(revalidate, stage, physical_proof)
        current_members, current_cycles, current_state, current_outer = snapshot_source(
            source_root, physical_proof, storage, authority_owner
        )
        # require exact source bytes and identities after durable intent
        if (
            current_state != state
            or current_cycles != cycles
            or current_outer != outer
            or current_members != members
        ):
            raise ExpiryCustodyError("source custody changed after intent")
        archive_members = []
        # encode exact source bytes only inside the private archive
        for member in members:
            archive_members.append(
                {
                    **{key: value for key, value in member.items() if key != "raw"},
                    "rawBase64": base64.b64encode(member["raw"]).decode("ascii"),
                }
            )
        archive = {
            "contractVersion": "weather-native-benchmark-expiry-custody-archive/v1",
            "fixtureId": physical_proof["fixtureId"],
            "activeGuardSha256": physical_proof["guardSha256"],
            "intentSha256": intent_record[2],
            "sourceState": state,
            "sourceCycles": cycles,
            "sourceManifestSha256": digest(manifest),
            "members": archive_members,
            "nativeEligible": False,
            "officialTarget": None,
        }
        archive_raw = canonical_json(archive)
        # enforce the complete archive cap before writing
        if len(archive_raw) > MAX_CUSTODY_BYTES:
            raise ExpiryCustodyError("custody archive exceeds its fixed bound")
        stage = "archive"
        admission, _ = require_current_destination_admission(
            destination_root,
            physical_proof,
            admission_sha256,
            admission_raw,
            now,
            authority_owner,
            max_member_count,
            storage.ROOT_RESERVE_BYTES,
        )
        require_write_budget(destination_root, admission, archive_raw, authority_owner)
        archive_record = create_once_raw(
            destination_root / ARCHIVE_NAME,
            archive_raw,
            "custody archive",
            authority_owner,
        )
        stage = "after-archive"
        validate_destination_budget(destination_root, admission, authority_owner)
        require_revalidation(revalidate, "before-completion", physical_proof)
        final_members, final_cycles, final_state, final_outer = snapshot_source(
            source_root, physical_proof, storage, authority_owner
        )
        # require exact source persistence through archival
        if (
            final_state != state
            or final_cycles != cycles
            or final_outer != outer
            or final_members != members
            or archive_record[1] != archive_raw
        ):
            raise ExpiryCustodyError("source custody changed before completion")
        admission, completion_now = require_current_destination_admission(
            destination_root,
            physical_proof,
            admission_sha256,
            admission_raw,
            now,
            authority_owner,
            max_member_count,
            storage.ROOT_RESERVE_BYTES,
        )
        completion = {
            "contractVersion": "weather-native-benchmark-expiry-custody-completion/v1",
            "fixtureId": physical_proof["fixtureId"],
            "fixtureRoot": physical_proof["fixtureRoot"],
            "activeGuardSha256": physical_proof["guardSha256"],
            "destinationAdmissionSha256": admission_sha256,
            "intentSha256": intent_record[2],
            "archiveSha256": archive_record[2],
            "sourceState": state,
            "sourceCycles": cycles,
            "sourceManifestSha256": digest(manifest),
            "sourceMemberCount": len(members),
            "sourceRawBytes": sum(member["rawBytes"] for member in members),
            "completedAt": completion_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "dispositionAuthorized": False,
            "nativeEligible": False,
            "officialTarget": None,
        }
        completion_raw = canonical_json(completion)
        stage = "completion"
        require_write_budget(
            destination_root, admission, completion_raw, authority_owner
        )
        completion_record = create_once_raw(
            destination_root / COMPLETION_NAME,
            completion_raw,
            "custody completion",
            authority_owner,
        )
        validate_destination_budget(destination_root, admission, authority_owner)
        # use the pure reader as the final exact verification
        verification_now = current_capture_time(now)
        result = verify_expiry_custody(
            source_root,
            destination_root,
            physical_proof,
            admission_sha256,
            completion_record[2],
            storage,
            now=verification_now,
            authority_owner=authority_owner,
            destination_base=destination_base,
        )
        return result, completion_record[2]
    except CUSTODY_EXCEPTIONS as error:
        intent_path = destination_root / INTENT_NAME
        # do not create failure evidence before a durable lifecycle intent
        if not intent_path.exists() and not intent_path.is_symlink():
            raise ExpiryCustodyError("expiry custody failed before intent") from None
        # retain only redacted failure evidence after durable intent
        try:
            admission, _ = require_current_destination_admission(
                destination_root,
                physical_proof,
                admission_sha256,
                admission_raw,
                now,
                authority_owner,
                max_member_count,
                storage.ROOT_RESERVE_BYTES,
            )
            validate_destination_budget(destination_root, admission, authority_owner)
            record_failure(
                destination_root,
                admission,
                admission_raw,
                stage,
                error,
                authority_owner,
            )
        except CUSTODY_EXCEPTIONS:
            raise ExpiryCustodyError(
                "expiry custody failed; failure evidence persistence failed"
            ) from None
        raise ExpiryCustodyError("expiry custody failed; evidence retained") from None
