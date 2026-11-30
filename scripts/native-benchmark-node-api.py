#!/usr/bin/env python3
"""Run isolated Node fixture operations against a restored benchmark slot.

The base helper never runs migrations or workers. It starts one PostgreSQL container
from an already verified restored volume and one API container from the exact
currently installed release. Both containers use a fixture-only internal
network. The API keeps a loopback publication request, while the handoff uses
its separately verified internal bridge endpoint.

Explicit exclusive resource v2 mode adds fresh disposable cgroup parents and
read-only resource packets. It does not admit native performance targets.
The separately selected worker-current mode runs only the fixed one-shot
disposable Open-Meteo scenario and requires full restore before reuse.
"""

import argparse
import fcntl
import hashlib
import http.client
import ipaddress
import json
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import types
from datetime import datetime, timezone
from pathlib import Path

# execute the retained adjacent helper bytes and expose their exact identity
_RETENTION_PATH = (
    Path(__file__).resolve().with_name("native-benchmark-retention-extension.py")
)
with _RETENTION_PATH.open("rb") as _retention_file:
    _RETENTION_RAW = _retention_file.read(1024 * 1024 + 1)
# reject an empty or oversized staged helper before execution
if not 0 < len(_RETENTION_RAW) <= 1024 * 1024:
    raise RuntimeError("retention helper source size differs")
RETENTION_HELPER_SHA256 = hashlib.sha256(_RETENTION_RAW).hexdigest()
retention_extension = types.ModuleType("native_benchmark_retention_extension")
retention_extension.__file__ = str(_RETENTION_PATH)
exec(  # noqa: S102 - fixed adjacent source bytes
    compile(_RETENTION_RAW, str(_RETENTION_PATH), "exec"), retention_extension.__dict__
)

DOCKER = "/usr/bin/docker"
FIXTURE_BASE = Path("/var/lib/weather-native-benchmark")
INSTALLED_ROOT = Path("/opt/weather/current")
RUNTIME_BASE = Path("/run")
MARKER_NAME = ".fixture-marker.json"
APPROVAL_NAME = ".approved-cap.json"
WORKER_RESTORE_GUARD_NAME = ".worker-current-restore-required.json"
ADMISSION_NAME = ".storage-admission.json"
RESTORE_HANDOFF_NAME = ".restore-handoff.json"
SESSION_DIRECTORY_NAME = "node-api"
JOURNAL_NAME = "journal.json"
HANDOFF_NAME = "handoff.json"
KIND = "rust-rewrite"
VOLUME_KIND = "rust-rewrite"
SESSION_KIND = "weather-native-node-api/v1"
PROFILE_API_ONLY = "api-only"
PROFILE_API_WEB = "api-web"
EXCLUSIVE_PACKET_VERSION = "weather-native-exclusive-parent-resource-packet/v2"
MAX_EXCLUSIVE_WAVES = 4096
MAX_EXCLUSIVE_JOURNAL_BYTES = 1024 * 1024
MAX_EXCLUSIVE_RAW_OUTPUT_BYTES = 1024 * 1024
MAX_EXCLUSIVE_RAW_OUTPUT_TOTAL_BYTES = 64 * 1024 * 1024
EXCLUSIVE_HTTP_RAW_CUSTODY_VERSION = "weather-native-exclusive-http-raw-custody/v1"
EXCLUSIVE_HTTP_PRESTART_RAW_VERSION = (
    "weather-native-exclusive-http-prestart-raw-projection/v1"
)
EXCLUSIVE_PRESTART_PROOF_VERSION = "weather-backend-native-exclusive-prestart-proof/v1"
EXCLUSIVE_PROCESS_IDENTITY_VERSION = "weather-native-exclusive-http-process-identity/v1"
EXCLUSIVE_PRESTART_OBSERVATION_VERSION = (
    "weather-native-exclusive-http-prestart-observation/v1"
)
MIN_WORKER_LAUNCH_LEAD_SECONDS = 30
WORKER_HELD_OBSERVATION_SECONDS = 4
EXCLUSIVE_SOURCE_FILES = (
    "native-benchmark-node-api.py",
    "native-benchmark-exclusive-parent-slices.py",
    "native-benchmark-exclusive-parent-resources.py",
    "native-benchmark-service-resources.py",
    "native-benchmark-live-observation.py",
    "native-benchmark-retention-extension.py",
)
EXCLUSIVE_WORKER_SOURCE_FILES = (
    "native-benchmark-exclusive-worker-current.py",
    "native-benchmark-worker-current-db.py",
    "native-benchmark-open-meteo-current-cassette.mjs",
)
FIXTURE_ID_RE = re.compile(r"rust-rewrite-[0-9a-f]{16}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
IMAGE_ID_RE = re.compile(r"sha256:[0-9a-f]{64}")
IMAGE_REFERENCE_RE = re.compile(
    r"[^\s:@/]+(?:/[^\s:@/]+)*@sha256:[0-9a-f]{64}",
)
RELEASE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
ENVIRONMENT_NAME_RE = re.compile(r"[A-Z][A-Z0-9_]*")
VOLUME_SUFFIXES = tuple(f"slot-{index:02d}" for index in range(1, 6))
SECRET_NAMES = (
    "weather_admin_password",
    "weather_owner_password",
    "weather_api_password",
    "weather_ingest_password",
    "weather_training_export_password",
)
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
EXCLUSIVE_HTTP_START_KEYS = {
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
EXCLUSIVE_HTTP_START_RESOURCE_KEYS = {
    "lifecycleId",
    "nativeEligible",
    "officialTarget",
    "packets",
    "parentAdmission",
    "sourceBinding",
    "workerIncluded",
}
EXCLUSIVE_HTTP_STOP_KEYS = {
    "contractVersion",
    "exclusiveResourceV2",
    "fixtureId",
    "status",
    "stoppedAt",
}
EXCLUSIVE_HTTP_STOP_RESOURCE_KEYS = {
    "captureError",
    "nativeEligible",
    "officialTarget",
    "parentCleanup",
    "terminalPacket",
    "workerIncluded",
}
EXCLUSIVE_HTTP_SOURCE_OUTER_FIELDS = {
    "candidateCatalogSha256",
    "captureEpochSha256",
    "currentReleaseStateSha256",
    "deploymentEnvironmentSha256",
    "postgresImage",
    "postgresImageId",
    "release",
    "restoreHandoffSha256",
    "serverImage",
    "serverImageId",
    "webImage",
    "webImageId",
}
EXCLUSIVE_HTTP_SOURCE_BINDING_KEYS = EXCLUSIVE_HTTP_SOURCE_OUTER_FIELDS | {
    "markerSha256",
    "producerSourceSha256s",
}
EXCLUSIVE_COLD_OPERATIONS = {
    "application-cache-cold": {
        1121: "edge.viewer-context",
        1122: "edge.forecast-observations",
        1123: "edge.solar-cloud-evidence",
    },
    "process-pool-cold": {
        1124: "page.home",
        1125: "page.logs",
        1126: "page.map",
        1127: "page.forecast",
        1128: "page.trends",
        1129: "page.settings",
        1130: "page.privacy",
        1131: "api.sites",
        1132: "api.health",
        1133: "api.current",
        1134: "api.daily-precipitation",
        1135: "api.history-25",
        1136: "api.forecast-default",
        1137: "api.forecast-1d",
        1138: "api.forecast-5d",
        1139: "api.forecast-10d",
        1140: "api.forecast-overnight",
        1141: "api.rain-collection",
        1142: "api.trends",
        1143: "api.tides",
        1144: "edge.viewer-context",
        1145: "edge.property-sensor-layout",
        1146: "edge.forecast-adjustment-settings",
        1147: "edge.widget-forecast-v1",
        1148: "edge.widget-forecast-v2",
        1149: "edge.widget-forecast-v3",
        1150: "edge.forecast-observations",
        1151: "edge.solar-cloud-evidence",
    },
}


class FixtureError(RuntimeError):
    """Report one bounded fixture lifecycle failure."""


# build the exact fixture-owned label namespace
def fixture_labels(marker, role):
    return {
        "weather.native-benchmark.fixture-id": marker["fixtureId"],
        "weather.native-benchmark.kind": KIND,
        "weather.native-benchmark.role": role,
    }


# return one current utc instant
def utc_now():
    return datetime.now(timezone.utc)


# hash one byte sequence
def bytes_sha256(value):
    return hashlib.sha256(value).hexdigest()


# encode the stable packet digest independently of transport formatting
def exclusive_packet_sha256(value):
    raw = (
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    ).encode("utf-8")
    return bytes_sha256(raw)


# read one exact root-private staged source without bytecode ambiguity
def read_exclusive_source(filename):
    # admit only the closed producer source bundle
    if filename not in EXCLUSIVE_SOURCE_FILES + EXCLUSIVE_WORKER_SOURCE_FILES:
        raise FixtureError("exclusive resource source member differs")
    directory = Path(__file__).resolve().parent
    require_path(
        directory, "exclusive source directory", "directory", owner=(0, 0), mode=0o700
    )
    require_canonical(directory, "exclusive source directory")
    cache = directory / "__pycache__"
    # nested standard source imports must not reuse staged bytecode
    if sys.pycache_prefix is not None or cache.exists() or cache.is_symlink():
        raise FixtureError("exclusive resource source must be staged without bytecode")
    path = directory / filename
    return read_regular_bytes(
        path, "exclusive producer source", 1024 * 1024, owner=(0, 0)
    )


# select the exact staged source set for the explicit fixture profile
def exclusive_source_files(worker_current=False):
    return EXCLUSIVE_SOURCE_FILES + (
        EXCLUSIVE_WORKER_SOURCE_FILES if worker_current else ()
    )


# capture one closed bundle of actual staged source bytes
def exclusive_source_bundle(worker_current=False):
    bundle = {
        filename: bytes_sha256(read_exclusive_source(filename))
        for filename in exclusive_source_files(worker_current)
    }
    # bind the staged source receipt to the exact helper bytes already executing
    if bundle["native-benchmark-retention-extension.py"] != RETENTION_HELPER_SHA256:
        raise FixtureError("exclusive retention helper source changed after loading")
    return bundle


# admit the same staged producer before a separate lifecycle action
def validate_exclusive_source_bundle(journal):
    source_binding = journal.get("exclusiveSourceBinding")
    expected = (
        source_binding.get("producerSourceSha256s")
        if isinstance(source_binding, dict)
        else None
    )
    observed = exclusive_source_bundle(journal.get("exclusiveWorkerCurrent") is True)
    # reject source changes before any capture or slice cleanup
    if expected != observed:
        raise FixtureError("exclusive resource producer source bundle changed")
    return observed


# execute the exact verified bytes of one fixed adjacent helper
def exclusive_helper(filename, name, expected_sha256):
    raw = read_exclusive_source(filename)
    # reject any helper byte changes after bundle admission
    if bytes_sha256(raw) != expected_sha256:
        raise FixtureError(f"exclusive resource helper {filename} changed")
    path = Path(__file__).resolve().with_name(filename)
    module = types.ModuleType(name)
    module.__file__ = str(path)
    sys.dont_write_bytecode = True
    exec(compile(raw, str(path), "exec"), module.__dict__)  # noqa: S102 - fixed private digest-bound source
    return module


# load disposable parent lifecycle operations
def exclusive_parent_module(expected_sha256):
    return exclusive_helper(
        "native-benchmark-exclusive-parent-slices.py",
        "native_benchmark_exclusive_parent_slices",
        expected_sha256,
    )


# load the read-only exclusive resource producer
def exclusive_resources_module(expected_sha256):
    return exclusive_helper(
        "native-benchmark-exclusive-parent-resources.py",
        "native_benchmark_exclusive_parent_resources",
        expected_sha256,
    )


# constrain the selected create command to its admitted disposable parent
def exclusive_create_command(command_args, slice_record, role):
    # preserve the existing v1 command byte for byte
    if slice_record is None:
        return command_args
    # never accept a caller-selected cgroup path or an existing override
    if (
        role not in {"application", "database"}
        or command_args[:2] != [DOCKER, "create"]
        or "--cgroup-parent" in command_args
        or slice_record.get("state") != "active"
    ):
        raise FixtureError("exclusive parent create command differs")
    unit = slice_record["parents"][role]["unit"]
    return [*command_args[:2], "--cgroup-parent", unit, *command_args[2:]]


# lock the exact session directory without creating extra persistent state
def lock_runtime_session(session_directory):
    before = require_path(
        session_directory,
        "node API session directory",
        "directory",
        owner=(0, 0),
        mode=0o700,
    )
    descriptor = os.open(
        session_directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        opened = os.fstat(descriptor)
        current = session_directory.lstat()
        # reject path replacement and competing lifecycle operations
        if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino) or (
            current.st_dev,
            current.st_ino,
        ) != (opened.st_dev, opened.st_ino):
            raise FixtureError("node API runtime session changed during lock")
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


# lock the exact fixture root across every lifecycle action
def lock_fixture_root(fixture_root):
    before = require_path(
        fixture_root,
        "fixture root",
        "directory",
        owner=(0, 0),
        mode=0o700,
    )
    require_canonical(fixture_root, "fixture root")
    descriptor = os.open(fixture_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        opened = os.fstat(descriptor)
        current = fixture_root.lstat()
        # reject replacement of the locked fixture namespace
        if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino) or (
            current.st_dev,
            current.st_ino,
        ) != (opened.st_dev, opened.st_ino):
            raise FixtureError("fixture root changed during lock")
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


# run one bounded command without a shell
def run_command(argv, timeout=60, check=True, input_bytes=None):
    result = subprocess.run(
        argv,
        input=input_bytes,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    # fail with bounded diagnostics
    if check and result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace")[-4096:].strip()
        raise FixtureError(f"command failed ({Path(argv[0]).name}): {detail}")
    return result


# require one exact path type ownership and mode
def require_path(path, description, kind, owner=None, mode=None):
    try:
        metadata = path.lstat()
    except OSError as error:
        raise FixtureError(f"{description} is unavailable") from error
    # reject path aliases
    if stat.S_ISLNK(metadata.st_mode):
        raise FixtureError(f"{description} must not be a symlink")
    # require one directory
    if kind == "directory" and not stat.S_ISDIR(metadata.st_mode):
        raise FixtureError(f"{description} must be a directory")
    # require one regular file
    if kind == "file" and not stat.S_ISREG(metadata.st_mode):
        raise FixtureError(f"{description} must be a regular file")
    # bind requested ownership
    if owner is not None and (metadata.st_uid, metadata.st_gid) != owner:
        raise FixtureError(f"{description} ownership differs")
    # bind requested permission bits
    if mode is not None and stat.S_IMODE(metadata.st_mode) != mode:
        raise FixtureError(f"{description} mode differs")
    return metadata


# require one canonical absolute path
def require_canonical(path, description):
    # reject relative paths and aliases
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise FixtureError(f"{description} must be a canonical absolute path")
    return path


# read one bounded regular file without following aliases
def read_regular_bytes(path, description, maximum_bytes, owner=None):
    metadata = require_path(path, description, "file", owner=owner)
    require_canonical(path, description)
    # reject shared mutation authority and oversized inputs
    if (
        metadata.st_mode & 0o022
        or metadata.st_nlink != 1
        or metadata.st_size > maximum_bytes
    ):
        raise FixtureError(f"{description} permissions or size differ")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        opened = os.fstat(descriptor)
        raw = os.read(descriptor, maximum_bytes + 1)
        final = os.fstat(descriptor)
        # reject substitution or concurrent mutation
        if (
            (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns)
            != (
                metadata.st_dev,
                metadata.st_ino,
                metadata.st_size,
                metadata.st_mtime_ns,
            )
            or (final.st_dev, final.st_ino, final.st_size, final.st_mtime_ns)
            != (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns)
            or len(raw) != metadata.st_size
        ):
            raise FixtureError(f"{description} changed during validation")
    finally:
        os.close(descriptor)
    return raw


# read one bounded private json object
def read_json(path, description, maximum_bytes=65536, owner=None, mode=None):
    raw = read_regular_bytes(path, description, maximum_bytes, owner)
    # bind exact private permission when requested
    if mode is not None and stat.S_IMODE(path.stat().st_mode) != mode:
        raise FixtureError(f"{description} mode differs")
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise FixtureError(f"{description} is not valid JSON") from error
    # require one object
    if not isinstance(value, dict):
        raise FixtureError(f"{description} must be a JSON object")
    return value, bytes_sha256(raw)


# write one private crash-safe json object
def write_private_json(path, value):
    raw = (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf-8")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        offset = 0
        # complete every bounded write
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            # reject a stalled write
            if written <= 0:
                raise FixtureError("private json write made no progress")
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    try:
        # never overwrite lifecycle authority
        if path.exists() or path.is_symlink():
            raise FixtureError(f"{path.name} already exists")
        temporary.replace(path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        # remove only the owned temporary file
        if temporary.exists():
            temporary.unlink()
        raise


# replace one owned journal atomically
def replace_private_json(path, value):
    temporary = path.with_name(f".{path.name}.next")
    # reject a stale temporary journal
    if temporary.exists() or temporary.is_symlink():
        raise FixtureError("temporary lifecycle journal already exists")
    write_private_json(temporary, value)
    temporary.replace(path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


# validate one fixed fixture marker
def validate_marker(fixture_root, fixture_base=FIXTURE_BASE, owner=(0, 0)):
    require_path(fixture_base, "fixture base", "directory", owner=owner, mode=0o700)
    require_canonical(fixture_base, "fixture base")
    require_path(fixture_root, "fixture root", "directory", owner=owner, mode=0o700)
    require_canonical(fixture_root, "fixture root")
    # bind one direct fixture descendant
    if fixture_root.parent != fixture_base or not FIXTURE_ID_RE.fullmatch(
        fixture_root.name
    ):
        raise FixtureError("fixture root is outside the approved namespace")
    marker, marker_sha256 = read_json(
        fixture_root / MARKER_NAME,
        "fixture marker",
        owner=owner,
        mode=0o600,
    )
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
    # require the exact marker contract
    if marker != expected:
        raise FixtureError("fixture marker values differ")
    mountpoint = Path(marker["mountpoint"])
    volume_root = Path(marker["volumeRoot"])
    require_path(mountpoint, "fixture mountpoint", "directory", owner=owner, mode=0o700)
    require_path(
        volume_root, "fixture volume root", "directory", owner=owner, mode=0o700
    )
    require_canonical(mountpoint, "fixture mountpoint")
    require_canonical(volume_root, "fixture volume root")
    # bind the dedicated filesystem boundary
    if (
        volume_root.parent != mountpoint
        or os.stat(volume_root).st_dev != os.stat(mountpoint).st_dev
    ):
        raise FixtureError("fixture volume root escapes its mountpoint")
    return marker, marker_sha256


# validate current approval reserves and restored handoff
def validate_restore_handoff(
    fixture_root, marker, marker_sha256, owner=(0, 0), now=None
):
    approval, approval_sha256 = read_json(
        fixture_root / APPROVAL_NAME,
        "approved storage cap",
        owner=owner,
        mode=0o600,
    )
    admission, admission_sha256 = read_json(
        fixture_root / ADMISSION_NAME,
        "storage admission receipt",
        owner=owner,
        mode=0o600,
    )
    handoff, handoff_sha256 = read_json(
        fixture_root / RESTORE_HANDOFF_NAME,
        "restore handoff",
        owner=owner,
        mode=0o600,
    )
    # require the closed restore handoff schema
    if set(handoff) != HANDOFF_KEYS:
        raise FixtureError("restore handoff keys differ")
    current = now or utc_now()
    try:
        expires_at = datetime.strptime(
            handoff["approvedCapExpiresAt"],
            "%Y-%m-%dT%H:%M:%SZ",
        ).replace(tzinfo=timezone.utc)
        approved_at = datetime.strptime(
            approval.get("approvedAt"), "%Y-%m-%dT%H:%M:%SZ"
        ).replace(tzinfo=timezone.utc)
        effective_expiry = retention_extension.effective_retention_expiry(
            marker["fixtureId"],
            fixture_root,
            marker_sha256,
            approval_sha256,
            approved_at,
            expires_at,
            runtime_base=RUNTIME_BASE,
            authority_owner=owner,
        )
    except (
        TypeError,
        ValueError,
        retention_extension.RetentionExtensionError,
    ) as error:
        raise FixtureError("restore handoff expiry is invalid") from error
    # bind original approval identity and separately approved retention authority
    if (
        current < approved_at
        or current >= effective_expiry
        or approval.get("schemaVersion") != 1
        or approval.get("kind") != "weather-native-rust-rewrite-storage-approval"
        or approval.get("approvalAuthority") != "ansel"
        or approval.get("fixtureId") != marker["fixtureId"]
        or approval.get("fixtureRoot") != marker["fixtureRoot"]
        or admission.get("receiptVersion") != "weather-native-benchmark-storage/v1"
        or admission.get("phase") != "actual-admission"
        or admission.get("fixtureId") != marker["fixtureId"]
        or admission.get("fixtureRoot") != marker["fixtureRoot"]
        or admission.get("fixtureUseAuthorized") is not True
        or admission.get("admitted") is not True
        or approval.get("expiresAt") != handoff["approvedCapExpiresAt"]
        or approval.get("rootReserveBytes") != 8 * 1024**3
        or approval.get("innerReserveBytes") != 4 * 1024**3
        or handoff.get("schemaVersion") != 1
        or handoff.get("kind") != "weather-native-rust-rewrite-restore"
        or handoff.get("fixtureId") != marker["fixtureId"]
        or handoff.get("fixtureRoot") != marker["fixtureRoot"]
        or handoff.get("markerSha256") != marker_sha256
        or handoff.get("approvedCapSha256") != approval_sha256
        or handoff.get("admissionReceiptSha256") != admission_sha256
    ):
        raise FixtureError("restore handoff authority differs or expired")
    # bind the retained database identity
    if (
        handoff.get("databaseName") != "weather"
        or not IMAGE_ID_RE.fullmatch(handoff.get("imageId", ""))
        or not IMAGE_REFERENCE_RE.fullmatch(handoff.get("imageRepoDigest", ""))
        or not SHA256_RE.fullmatch(handoff.get("archiveSha256", ""))
        or not SHA256_RE.fullmatch(handoff.get("sourceArchiveCiphertextSha256", ""))
        or not SHA256_RE.fullmatch(handoff.get("expectationSha256", ""))
        or not SHA256_RE.fullmatch(handoff.get("credentialManifestSha256", ""))
        or not SHA256_RE.fullmatch(handoff.get("actualLedgerSha256", ""))
        or handoff.get("actualLedgerSha256") != handoff.get("expectedLedgerSha256")
        or re.fullmatch(r"[0-9a-f]{32}", handoff.get("sampleHash", "")) is None
        or not isinstance(handoff.get("serverVersionNum"), int)
        or handoff["serverVersionNum"] < 170000
        or not isinstance(handoff.get("counts"), dict)
        or set(handoff["counts"]) != {"sites", "sources", "runs", "records"}
        or any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0
            for value in handoff["counts"].values()
        )
        or not isinstance(handoff.get("configSha256"), dict)
        or set(handoff["configSha256"])
        != {"entrypointSha256", "rolesInitSha256", "runtimeAclSha256"}
        or any(
            SHA256_RE.fullmatch(value) is None
            for value in handoff["configSha256"].values()
        )
    ):
        raise FixtureError("restore handoff database identity differs")
    root_space = os.statvfs(fixture_root)
    inner_space = os.statvfs(marker["mountpoint"])
    root_available = root_space.f_bavail * root_space.f_frsize
    inner_available = inner_space.f_bavail * inner_space.f_frsize
    # preserve both approved reserves before runtime creation
    if (
        root_available < approval["rootReserveBytes"]
        or inner_available < approval["innerReserveBytes"]
    ):
        raise FixtureError("fixture disk reserve is unavailable")
    return handoff, handoff_sha256


# validate all retained fixture-only credentials without exposing values
def validate_credentials(handoff, fixture_root):
    directory = Path(handoff["credentialDirectory"])
    require_path(
        directory, "fixture credential directory", "directory", owner=(0, 0), mode=0o700
    )
    require_canonical(directory, "fixture credential directory")
    # bind one retained fixture credential directory
    if (
        directory.parent != fixture_root
        or re.fullmatch(r"\.restore-secrets-[0-9a-f]{16}", directory.name) is None
    ):
        raise FixtureError(
            "fixture credential directory is outside the restored fixture"
        )
    # require the complete credential set
    if {path.name for path in directory.iterdir()} != set(SECRET_NAMES):
        raise FixtureError("fixture credential set differs")
    digests = {}
    # hash each credential through a bounded regular-file read
    for name in SECRET_NAMES:
        path = directory / name
        raw = read_regular_bytes(
            path, f"fixture credential {name}", 1024, owner=(999, 999)
        )
        # bind database-user-only secret permissions and content shape
        if (
            stat.S_IMODE(path.stat().st_mode) != 0o400
            or not raw.endswith(b"\n")
            or b"\n" in raw[:-1]
        ):
            raise FixtureError(f"fixture credential {name} differs")
        digests[name] = bytes_sha256(raw)
    manifest = "".join(f"{name}|{digests[name]}\n" for name in sorted(digests))
    # bind the value-free restore manifest
    if bytes_sha256(manifest.encode("ascii")) != handoff["credentialManifestSha256"]:
        raise FixtureError("fixture credential manifest differs")
    return directory


# parse one root-owned installed environment file
def read_deployment_environment(path):
    raw = read_regular_bytes(path, "deployment environment", 65536, owner=(0, 0))
    try:
        text = raw.decode("utf-8")
    except UnicodeError as error:
        raise FixtureError("deployment environment is not utf-8") from error
    values = {}
    # parse every simple deployment assignment once
    for line in text.splitlines():
        stripped = line.strip()
        # ignore comments and empty lines
        if not stripped or stripped.startswith("#"):
            continue
        name, separator, value = stripped.partition("=")
        # reject shell syntax and duplicate keys
        if (
            separator != "="
            or ENVIRONMENT_NAME_RE.fullmatch(name) is None
            or name in values
            or any(character in value for character in "\r\n\x00")
        ):
            raise FixtureError("deployment environment syntax differs")
        values[name] = value
    required = {"WEATHER_RELEASE", "WEATHER_SERVER_IMAGE", "POSTGRES_IMAGE"}
    # require the installed runtime identity
    if not required.issubset(values):
        raise FixtureError("deployment environment lacks runtime identity")
    release = values["WEATHER_RELEASE"]
    # require digest-only images and a bounded release
    if (
        RELEASE_RE.fullmatch(release) is None
        or IMAGE_REFERENCE_RE.fullmatch(values["WEATHER_SERVER_IMAGE"]) is None
        or IMAGE_REFERENCE_RE.fullmatch(values["POSTGRES_IMAGE"]) is None
    ):
        raise FixtureError("deployment runtime identity is invalid")
    database_name = values.get("WEATHER_DATABASE_NAME", "weather")
    # retain only the restored database name
    if database_name != "weather":
        raise FixtureError("installed database name differs from restored fixture")
    return values, bytes_sha256(raw)


# validate the exact current immutable deployment root
def validate_deployment_root(deployment_root, installed_root=INSTALLED_ROOT):
    require_path(deployment_root, "deployment root", "directory", owner=(0, 0))
    require_canonical(deployment_root, "deployment root")
    # bind the fixed root-owned installed tree
    if deployment_root != installed_root or deployment_root.stat().st_mode & 0o002:
        raise FixtureError("deployment root is not the exact installed tree")
    release_state_path = deployment_root / "deploy" / "state" / "current-release"
    release_state = read_regular_bytes(
        release_state_path,
        "current release state",
        256,
        owner=(0, 0),
    )
    try:
        release = release_state.decode("ascii").removesuffix("\n")
    except UnicodeError as error:
        raise FixtureError("current release state is not ascii") from error
    # require one newline-terminated release identity
    if (
        release_state != f"{release}\n".encode("ascii")
        or RELEASE_RE.fullmatch(release) is None
    ):
        raise FixtureError("current release state is invalid")
    environment_path = deployment_root / "deploy" / "releases" / f"{release}.env"
    active_environment = deployment_root / "deploy" / "state" / "active.env"
    try:
        active_metadata = active_environment.lstat()
        active_target = os.readlink(active_environment)
    except OSError as error:
        raise FixtureError("active release environment is unavailable") from error
    # bind the installed active symlink to the selected release environment
    if (
        not stat.S_ISLNK(active_metadata.st_mode)
        or active_target != f"../releases/{release}.env"
        or active_environment.resolve(strict=True) != environment_path
    ):
        raise FixtureError("active release environment differs from current release")
    environment, environment_sha256 = read_deployment_environment(environment_path)
    # bind the environment to the selected current release
    if environment["WEATHER_RELEASE"] != release:
        raise FixtureError("current release environment identity differs")
    state_paths = {
        "candidateCatalog": deployment_root
        / "deploy"
        / "state"
        / "adjustment-candidate-catalog.json",
        "captureEpoch": deployment_root
        / "deploy"
        / "state"
        / "adjustment-capture-epoch.json",
    }
    state = {}
    state["currentRelease"] = {
        "bytes": release_state,
        "path": release_state_path,
        "sha256": bytes_sha256(release_state),
    }
    state["activeEnvironment"] = {
        "path": active_environment,
        "target": active_target,
    }
    # snapshot both installed non-secret state inputs
    for name, path in state_paths.items():
        raw = read_regular_bytes(path, f"installed {name}", 1024 * 1024, owner=(0, 0))
        state[name] = {"bytes": raw, "path": path, "sha256": bytes_sha256(raw)}
    return environment, environment_sha256, state


# parse one docker inspection response
def one_docker_record(result, description):
    try:
        payload = json.loads(result.stdout.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise FixtureError(f"{description} returned invalid JSON") from error
    # require one exact object
    if (
        not isinstance(payload, list)
        or len(payload) != 1
        or not isinstance(payload[0], dict)
    ):
        raise FixtureError(f"{description} did not identify one object")
    return payload[0]


# validate one local immutable arm64 image
def inspect_image(image_reference, command=run_command):
    # reject tags and mutable references
    if IMAGE_REFERENCE_RE.fullmatch(image_reference) is None:
        raise FixtureError("container image must be an exact sha256 repository digest")
    result = command([DOCKER, "image", "inspect", image_reference], timeout=60)
    record = one_docker_record(result, "image inspection")
    repo_digests = record.get("RepoDigests")
    # bind image id platform and repository digest
    if (
        not IMAGE_ID_RE.fullmatch(record.get("Id", ""))
        or record.get("Os") != "linux"
        or record.get("Architecture") != "arm64"
        or not isinstance(repo_digests, list)
        or image_reference not in repo_digests
    ):
        raise FixtureError("local image identity or ARM64 platform differs")
    return record


# bind one production container to the selected installed image without mutation
def inspect_production_container(name, image_reference, image_id, command=run_command):
    record = one_docker_record(
        command([DOCKER, "container", "inspect", name], timeout=60),
        "production container inspection",
    )
    state = record.get("State")
    # require the exact running healthy installed container identity
    if (
        record.get("Name") != f"/{name}"
        or record.get("Image") != image_id
        or record.get("Config", {}).get("Image") != image_reference
        or not isinstance(state, dict)
        or state.get("Running") is not True
        or state.get("Health", {}).get("Status") != "healthy"
    ):
        raise FixtureError("production container differs from installed image identity")
    return record


# validate the complete detached five-slot fixture set
def inspect_volume_set(marker, handoff, command=run_command):
    prefix = marker["volumeNamespacePrefix"]
    expected_names = [f"{prefix}{suffix}" for suffix in VOLUME_SUFFIXES]
    target = handoff["volumeName"]
    # bind the restored target to one fixed slot
    if target not in expected_names:
        raise FixtureError("restore handoff volume is outside the five-slot set")
    listed = (
        command(
            [
                DOCKER,
                "volume",
                "ls",
                "--quiet",
                "--filter",
                f"label=weather.native-benchmark.fixture-id={marker['fixtureId']}",
                "--filter",
                f"label=weather.native-benchmark.kind={VOLUME_KIND}",
            ],
            timeout=60,
        )
        .stdout.decode("utf-8", errors="strict")
        .splitlines()
    )
    # require exactly the expected five volumes
    if len(listed) != 5 or set(listed) != set(expected_names):
        raise FixtureError("fixture must contain exactly five fixed volumes")
    target_device = None
    # inspect each volume and prove it detached
    for name in expected_names:
        device = Path(marker["volumeRoot"]) / name
        require_path(device, f"fixture volume {name}", "directory")
        require_canonical(device, f"fixture volume {name}")
        # bind every volume to the dedicated filesystem
        if (
            device.parent != Path(marker["volumeRoot"])
            or os.stat(device).st_dev != os.stat(marker["mountpoint"]).st_dev
        ):
            raise FixtureError("fixture volume crosses the dedicated filesystem")
        result = command([DOCKER, "volume", "inspect", name], timeout=60)
        record = one_docker_record(result, "fixture volume inspection")
        expected_labels = {
            "weather.native-benchmark.fixture-id": marker["fixtureId"],
            "weather.native-benchmark.kind": VOLUME_KIND,
        }
        expected_options = {"type": "none", "o": "bind", "device": str(device)}
        # bind labels and the exact host directory
        if (
            record.get("Name") != name
            or record.get("Driver") != "local"
            or record.get("Scope") != "local"
            or record.get("Labels") != expected_labels
            or record.get("Options") != expected_options
        ):
            raise FixtureError("fixture volume identity differs")
        attached = (
            command(
                [
                    DOCKER,
                    "container",
                    "ls",
                    "--all",
                    "--quiet",
                    "--filter",
                    f"volume={name}",
                ],
                timeout=60,
            )
            .stdout.decode("utf-8", errors="strict")
            .strip()
        )
        # require every slot detached before startup
        if attached:
            raise FixtureError("fixture volume is already attached")
        # retain only the restored target
        if name == target:
            target_device = device
        # require every non-target slot empty
        if name != target and any(device.iterdir()):
            raise FixtureError("unused fixture volume is not empty")
    # require one stopped initialized cluster
    if (
        target_device is None
        or str(target_device) != handoff["volumeDevice"]
        or not (target_device / "PG_VERSION").is_file()
        or (target_device / "postmaster.pid").exists()
        or (target_device / "postmaster.pid").is_symlink()
    ):
        raise FixtureError("restored target is not one stopped PostgreSQL cluster")
    return target_device


# ensure one fixture has no runtime objects before startup
def require_empty_runtime(marker, network_name, command=run_command):
    containers = (
        command(
            [
                DOCKER,
                "container",
                "ls",
                "--all",
                "--quiet",
                "--filter",
                f"label=weather.native-benchmark.fixture-id={marker['fixtureId']}",
            ],
            timeout=60,
        )
        .stdout.decode("utf-8", errors="strict")
        .strip()
    )
    networks = (
        command(
            [
                DOCKER,
                "network",
                "ls",
                "--quiet",
                "--filter",
                f"name=^{network_name}$",
            ],
            timeout=60,
        )
        .stdout.decode("utf-8", errors="strict")
        .strip()
    )
    # reject any stale or concurrent fixture runtime
    if containers or networks:
        raise FixtureError("fixture runtime is not empty")


# create one API-readable copy without retaining production mounts
def write_snapshot(path, raw, uid, gid):
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400
    )
    try:
        offset = 0
        # complete every bounded snapshot write
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            # reject a stalled snapshot write
            if written <= 0:
                raise FixtureError("snapshot write made no progress")
            offset += written
        os.fsync(descriptor)
        os.fchown(descriptor, uid, gid)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


# build one constrained PostgreSQL create command
def build_postgres_command(marker, handoff, image, network_name, container_name):
    labels = [
        "--label",
        f"weather.native-benchmark.fixture-id={marker['fixtureId']}",
        "--label",
        f"weather.native-benchmark.kind={KIND}",
        "--label",
        "weather.native-benchmark.role=node-baseline-postgres",
    ]
    return [
        DOCKER,
        "create",
        "--pull",
        "never",
        "--name",
        container_name,
        *labels,
        "--network",
        network_name,
        "--network-alias",
        "postgres",
        "--restart",
        "no",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "128",
        "--memory",
        "512m",
        "--cpus",
        "1",
        "--user",
        "999:999",
        "--log-driver",
        "json-file",
        "--log-opt",
        "max-file=3",
        "--log-opt",
        "max-size=10m",
        "--tmpfs",
        "/tmp:size=64m,mode=1777",
        "--tmpfs",
        "/var/run/postgresql:size=16m,mode=0755,uid=999,gid=999",
        "--mount",
        f"type=volume,src={handoff['volumeName']},dst=/var/lib/postgresql/data,volume-nocopy",
        "--env",
        f"POSTGRES_DB={handoff['databaseName']}",
        "--env",
        "POSTGRES_USER=postgres",
        "--env",
        "PGDATA=/var/lib/postgresql/data",
        "--entrypoint",
        "/usr/local/bin/docker-entrypoint.sh",
        image,
        "postgres",
        "-c",
        "listen_addresses=*",
    ]


# build one constrained read-only API create command
def build_api_command(
    marker,
    handoff,
    environment,
    image,
    network_name,
    container_name,
    host_port,
    api_secret,
    catalog,
    capture,
):
    variables = {
        "WEATHER_API_PORT": "3001",
        "WEATHER_DATABASE_APPLICATION_NAME": "weather-native-node-baseline-api",
        "WEATHER_DATABASE_HOST": "postgres",
        "WEATHER_DATABASE_PORT": "5432",
        "WEATHER_DATABASE_NAME": handoff["databaseName"],
        "WEATHER_DATABASE_SSL": "false",
        "WEATHER_DATABASE_LOCK_TIMEOUT_MS": "10000",
        "WEATHER_DATABASE_STATEMENT_TIMEOUT_MS": "30000",
        "WEATHER_DATABASE_USER": "weather_api",
        "WEATHER_DATABASE_PASSWORD_FILE": "/run/secrets/weather_api_password",
        "WEATHER_FORECAST_ADJUSTMENT_TEMPERATURE_CANARY_KILL_SWITCH": environment.get(
            "WEATHER_FORECAST_ADJUSTMENT_TEMPERATURE_CANARY_KILL_SWITCH",
            "1",
        ),
        "WEATHER_FORECAST_ADJUSTMENT_WIND_CANARY_KILL_SWITCH": environment.get(
            "WEATHER_FORECAST_ADJUSTMENT_WIND_CANARY_KILL_SWITCH",
            "0",
        ),
        "WEATHER_MIGRATION_AUTHORIZATION_HISTORY_SHA256": environment.get(
            "WEATHER_MIGRATION_AUTHORIZATION_HISTORY_SHA256",
            "",
        ),
        "WEATHER_MIGRATION_AUTHORIZATION_RELEASE": environment.get(
            "WEATHER_MIGRATION_AUTHORIZATION_RELEASE",
            "",
        ),
        "WEATHER_PUBLIC_STATIONS_CONFIG_PATH": "/opt/weather/config/public-stations/stations.json",
        "WEATHER_RELEASE": environment["WEATHER_RELEASE"],
    }
    command = [
        DOCKER,
        "create",
        "--pull",
        "never",
        "--name",
        container_name,
        "--label",
        f"weather.native-benchmark.fixture-id={marker['fixtureId']}",
        "--label",
        f"weather.native-benchmark.kind={KIND}",
        "--label",
        "weather.native-benchmark.role=node-baseline-api",
        "--network",
        network_name,
        "--network-alias",
        "api",
        "--restart",
        "no",
        "--read-only",
        "--init",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "96",
        "--memory",
        "256m",
        "--cpus",
        "0.5",
        "--user",
        "10002:10002",
        "--log-driver",
        "json-file",
        "--log-opt",
        "max-file=3",
        "--log-opt",
        "max-size=10m",
        "--tmpfs",
        "/tmp:size=32m,mode=1777",
        "--publish",
        f"127.0.0.1:{host_port}:3001",
        "--mount",
        f"type=bind,src={api_secret},dst=/run/secrets/weather_api_password,readonly",
        "--mount",
        f"type=bind,src={catalog},dst=/run/weather/adjustment-candidate-catalog.json,readonly",
        "--mount",
        f"type=bind,src={capture},dst=/run/weather/adjustment-capture-epoch.json,readonly",
    ]
    # append the closed environment in stable order
    for name in sorted(variables):
        command.extend(["--env", f"{name}={variables[name]}"])
    command.extend([image, "node", "apps/api/dist/main.js"])
    return command


# build one constrained credential-free Node web create command
def build_web_command(marker, environment, image, network_name, container_name):
    variables = {
        "HOST": "0.0.0.0",
        "PORT": "3000",
        "WEATHER_ADJUSTMENT_EVIDENCE_ROOT": (
            "/run/weather-web-state/adjustment-evidence"
        ),
        "WEATHER_ADMIN_AUTH_PATH": "/run/weather-web-state/admin-auth.json",
        "WEATHER_ADMIN_BOOTSTRAP_TOKEN_PATH": (
            "/run/weather-web-state/admin-bootstrap-disabled"
        ),
        "WEATHER_API_ORIGIN": "http://api:3001",
        "WEATHER_PROPERTY_SENSOR_LAYOUT_PATH": (
            "/run/weather-web-state/property-sensor-layout.json"
        ),
        "WEATHER_RELEASE": environment["WEATHER_RELEASE"],
        "WEATHER_SITE_CONFIG_PATH": "/opt/weather/config/sites/ballydidean.json",
        "WEATHER_XWEATHER_CLIENT_ID_FILE": (
            "/run/weather-web-state/xweather-client-id-disabled"
        ),
        "WEATHER_XWEATHER_CLIENT_SECRET_FILE": (
            "/run/weather-web-state/xweather-client-secret-disabled"
        ),
        "WEATHER_XWEATHER_MAP_ORIGIN": "http://127.0.0.1:9",
        "WEATHER_XWEATHER_USAGE_PATH": "/run/weather-web-state/xweather-usage.json",
    }
    command = [
        DOCKER,
        "create",
        "--pull",
        "never",
        "--name",
        container_name,
        "--label",
        f"weather.native-benchmark.fixture-id={marker['fixtureId']}",
        "--label",
        f"weather.native-benchmark.kind={KIND}",
        "--label",
        "weather.native-benchmark.role=node-baseline-web",
        "--network",
        network_name,
        "--restart",
        "no",
        "--read-only",
        "--init",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "64",
        "--memory",
        "384m",
        "--memory-reservation",
        "64m",
        "--cpus",
        "0.25",
        "--user",
        "10002:10002",
        "--log-driver",
        "json-file",
        "--log-opt",
        "max-file=3",
        "--log-opt",
        "max-size=10m",
        "--tmpfs",
        "/tmp:size=16m,mode=1777",
        "--tmpfs",
        "/run/weather-web-state:size=16m,mode=0700,uid=10002,gid=10002",
    ]
    # append the closed credential-free environment in stable order
    for name in sorted(variables):
        command.extend(["--env", f"{name}={variables[name]}"])
    command.extend([image, "node", "deploy/scripts/web-server.mjs"])
    return command


# bind image production and fixture web command inheritance before creation
def validate_web_launch_identity(
    image_record, production_record, create_command, image_reference
):
    expected_command = ["node", "deploy/scripts/web-server.mjs"]
    image_config = (
        image_record.get("Config") if isinstance(image_record, dict) else None
    )
    production_config = (
        production_record.get("Config") if isinstance(production_record, dict) else None
    )
    image_config_record = image_config if isinstance(image_config, dict) else {}
    production_config_record = (
        production_config if isinstance(production_config, dict) else {}
    )
    image_entrypoint = image_config_record.get("Entrypoint")
    # require one concrete immutable image entrypoint to inherit
    if (
        not isinstance(image_entrypoint, list)
        or not image_entrypoint
        or any(not isinstance(value, str) or not value for value in image_entrypoint)
    ):
        raise FixtureError("installed web image entrypoint identity differs")
    require_fixed_controls(
        "fixture web launch identity differs",
        (
            ("Image.Config.Cmd", image_config_record.get("Cmd"), (expected_command,)),
            (
                "Production.Config.Cmd",
                production_config_record.get("Cmd"),
                (expected_command,),
            ),
            (
                "Production.Config.Entrypoint",
                production_config_record.get("Entrypoint"),
                (image_entrypoint,),
            ),
            (
                "Fixture.CommandTail",
                create_command[-3:],
                ([image_reference, *expected_command],),
            ),
            ("Fixture.EntrypointOverride", "--entrypoint" in create_command, (False,)),
        ),
    )
    return image_entrypoint


# validate one fixture container inspection record
def validate_container_record(record, container_id, name, marker, image_id, role):
    expected_labels = fixture_labels(marker, role)
    labels = record.get("Config", {}).get("Labels")
    benchmark_labels = (
        {
            label: value
            for label, value in labels.items()
            if label.startswith("weather.native-benchmark.")
        }
        if isinstance(labels, dict)
        else None
    )
    # bind immutable ownership before lifecycle actions
    if (
        record.get("Id") != container_id
        or record.get("Name") != f"/{name}"
        or record.get("Image") != image_id
        or benchmark_labels != expected_labels
    ):
        raise FixtureError("fixture container ownership proof differs")
    return record


# validate one created fixture container identity
def inspect_container(container_id, name, marker, image_id, role, command=run_command):
    # require one immutable container id
    if re.fullmatch(r"[0-9a-f]{64}", container_id) is None:
        raise FixtureError("created container id is invalid")
    record = one_docker_record(
        command([DOCKER, "container", "inspect", container_id], timeout=60),
        "fixture container inspection",
    )
    return validate_container_record(record, container_id, name, marker, image_id, role)


# require exact values for a closed set of nonsecret controls
def require_fixed_controls(message, controls):
    mismatches = {}
    # report only explicitly named fixed controls that differ
    for field, observed, accepted in controls:
        # retain every documented exact equivalent for diagnostics
        if not any(observed == expected for expected in accepted):
            expected = accepted[0] if len(accepted) == 1 else {"oneOf": accepted}
            mismatches[field] = {"expected": expected, "observed": observed}
    # fail with one stable machine-readable difference object
    if mismatches:
        raise FixtureError(
            f"{message}: {json.dumps(mismatches, sort_keys=True, separators=(',', ':'))}"
        )


# require one constrained container host configuration
def validate_host_constraints(
    record, network_name, memory_bytes, nano_cpus, pids_limit
):
    host = record.get("HostConfig")
    # diagnose an invalid host object without exposing the inspection record
    if not isinstance(host, dict):
        raise FixtureError(
            "fixture container isolation or resource limits differ: "
            + json.dumps(
                {
                    "HostConfig": {
                        "expected": "object",
                        "observed": type(host).__name__,
                    }
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        )
    expected_log = {
        "Type": "json-file",
        "Config": {"max-file": "3", "max-size": "10m"},
    }
    security_equivalents = (
        ["no-new-privileges"],
        ["no-new-privileges=true"],
        ["no-new-privileges:true"],
    )
    require_fixed_controls(
        "fixture container isolation or resource limits differ",
        (
            ("HostConfig.CapDrop", host.get("CapDrop"), (["ALL"],)),
            ("HostConfig.LogConfig", host.get("LogConfig"), (expected_log,)),
            ("HostConfig.Memory", host.get("Memory"), (memory_bytes,)),
            ("HostConfig.NanoCpus", host.get("NanoCpus"), (nano_cpus,)),
            ("HostConfig.NetworkMode", host.get("NetworkMode"), (network_name,)),
            ("HostConfig.PidsLimit", host.get("PidsLimit"), (pids_limit,)),
            ("HostConfig.ReadonlyRootfs", host.get("ReadonlyRootfs"), (True,)),
            (
                "HostConfig.RestartPolicy",
                host.get("RestartPolicy"),
                ({"Name": "no", "MaximumRetryCount": 0},),
            ),
            ("HostConfig.SecurityOpt", host.get("SecurityOpt"), security_equivalents),
        ),
    )
    return host


# require the created PostgreSQL container to expose only its restored volume
def validate_postgres_container(record, network_name, volume_name):
    host = validate_host_constraints(
        record,
        network_name,
        512 * 1024**2,
        1_000_000_000,
        128,
    )
    mounts = record.get("Mounts")
    mount = mounts[0] if isinstance(mounts, list) and mounts else None
    mount_record = mount if isinstance(mount, dict) else {}
    config = record.get("Config")
    config_record = config if isinstance(config, dict) else {}
    require_fixed_controls(
        "fixture PostgreSQL mounts or command differ",
        (
            ("Args", record.get("Args"), (["postgres", "-c", "listen_addresses=*"],)),
            ("Config.User", config_record.get("User"), ("999:999",)),
            ("HostConfig.PortBindings", host.get("PortBindings"), ({}, None)),
            (
                "Mounts.count",
                len(mounts) if isinstance(mounts, list) else type(mounts).__name__,
                (1,),
            ),
            (
                "Mounts[0].Destination",
                mount_record.get("Destination"),
                ("/var/lib/postgresql/data",),
            ),
            ("Mounts[0].Name", mount_record.get("Name"), (volume_name,)),
            ("Mounts[0].RW", mount_record.get("RW"), (True,)),
            ("Mounts[0].Type", mount_record.get("Type"), ("volume",)),
            ("Path", record.get("Path"), ("/usr/local/bin/docker-entrypoint.sh",)),
        ),
    )


# require the created API container to expose only loopback and snapshots
def validate_api_container(
    record, network_name, host_port, api_secret, catalog, capture
):
    host = validate_host_constraints(
        record,
        network_name,
        256 * 1024**2,
        500_000_000,
        96,
    )
    expected_ports = {
        "3001/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(host_port)}],
    }
    expected_mounts = [
        {
            "Destination": "/run/secrets/weather_api_password",
            "RW": False,
            "Source": str(api_secret),
            "Type": "bind",
        },
        {
            "Destination": "/run/weather/adjustment-candidate-catalog.json",
            "RW": False,
            "Source": str(catalog),
            "Type": "bind",
        },
        {
            "Destination": "/run/weather/adjustment-capture-epoch.json",
            "RW": False,
            "Source": str(capture),
            "Type": "bind",
        },
    ]
    mounts = record.get("Mounts")
    observed_mounts = []
    # retain only fixed nonsecret mount-control fields for diagnostics
    if isinstance(mounts, list):
        # normalize every mount without exposing any mounted content
        for mount in mounts:
            # report an invalid mount element by type only
            if not isinstance(mount, dict):
                observed_mounts.append({"InvalidType": type(mount).__name__})
                continue
            observed_mounts.append(
                {
                    "Destination": mount.get("Destination"),
                    "RW": mount.get("RW"),
                    "Source": mount.get("Source"),
                    "Type": mount.get("Type"),
                }
            )
    config = record.get("Config")
    config_record = config if isinstance(config, dict) else {}
    environment = config_record.get("Env")
    forbidden_environment = []
    # expose names only for prohibited write-side listener controls
    if isinstance(environment, list):
        # inspect only string environment assignments
        for value in environment:
            # retain prohibited variable names without their values
            if isinstance(value, str) and value.startswith(
                (
                    "WEATHER_ADJUSTMENT_MAINTENANCE_INTERNAL_PORT=",
                    "WEATHER_ADJUSTMENT_MAINTENANCE_ARCHIVE_ORIGIN=",
                )
            ):
                forbidden_environment.append(value.split("=", 1)[0])
    require_fixed_controls(
        "fixture API publication mounts or command differ",
        (
            (
                "Config.Cmd",
                config_record.get("Cmd"),
                (["node", "apps/api/dist/main.js"],),
            ),
            ("Config.Env.type", type(environment).__name__, ("list",)),
            (
                "Config.Env.writeSideControls",
                sorted(forbidden_environment),
                ([],),
            ),
            ("Config.User", config_record.get("User"), ("10002:10002",)),
            ("HostConfig.Init", host.get("Init"), (True,)),
            ("HostConfig.PortBindings", host.get("PortBindings"), (expected_ports,)),
            (
                "Mounts.controls",
                sorted(
                    observed_mounts, key=lambda item: json.dumps(item, sort_keys=True)
                ),
                (
                    sorted(
                        expected_mounts,
                        key=lambda item: json.dumps(item, sort_keys=True),
                    ),
                ),
            ),
            (
                "Mounts.count",
                len(mounts) if isinstance(mounts, list) else type(mounts).__name__,
                (3,),
            ),
        ),
    )


# require the Node web fixture to remain credential-free and tmpfs-only
def validate_web_container(record, network_name, environment):
    host = validate_host_constraints(
        record,
        network_name,
        384 * 1024**2,
        250_000_000,
        64,
    )
    expected_environment = {
        "WEATHER_ADJUSTMENT_EVIDENCE_ROOT": (
            "/run/weather-web-state/adjustment-evidence"
        ),
        "WEATHER_ADMIN_AUTH_PATH": "/run/weather-web-state/admin-auth.json",
        "WEATHER_ADMIN_BOOTSTRAP_TOKEN_PATH": (
            "/run/weather-web-state/admin-bootstrap-disabled"
        ),
        "WEATHER_API_ORIGIN": "http://api:3001",
        "WEATHER_PROPERTY_SENSOR_LAYOUT_PATH": (
            "/run/weather-web-state/property-sensor-layout.json"
        ),
        "WEATHER_RELEASE": environment["WEATHER_RELEASE"],
        "WEATHER_SITE_CONFIG_PATH": "/opt/weather/config/sites/ballydidean.json",
        "WEATHER_XWEATHER_CLIENT_ID_FILE": (
            "/run/weather-web-state/xweather-client-id-disabled"
        ),
        "WEATHER_XWEATHER_CLIENT_SECRET_FILE": (
            "/run/weather-web-state/xweather-client-secret-disabled"
        ),
        "WEATHER_XWEATHER_MAP_ORIGIN": "http://127.0.0.1:9",
        "WEATHER_XWEATHER_USAGE_PATH": "/run/weather-web-state/xweather-usage.json",
    }
    config = record.get("Config")
    config_record = config if isinstance(config, dict) else {}
    assignments = config_record.get("Env")
    weather_environment = {}
    runtime_environment = {}
    # retain only nonsecret Weather configuration for exact comparison
    if isinstance(assignments, list):
        # parse every well-formed Weather assignment once
        for assignment in assignments:
            # ignore malformed entries before selecting fixed runtime names
            if not isinstance(assignment, str):
                continue
            name, separator, value = assignment.partition("=")
            # retain the listener and production-mode controls separately
            if name in {"HOST", "NODE_ENV", "PORT"} and separator == "=":
                runtime_environment[name] = value
            # ignore image runtime variables outside the Weather namespace
            if not name.startswith("WEATHER_"):
                continue
            # make malformed or duplicate Weather variables fail comparison
            if separator != "=" or name in weather_environment:
                weather_environment[name] = None
                continue
            weather_environment[name] = value
    revision = weather_environment.pop("WEATHER_WEB_REVISION", None)
    revision_valid = revision == "development" or (
        isinstance(revision, str)
        and re.fullmatch(r"[0-9a-f]{40}", revision) is not None
    )
    mounts = record.get("Mounts")
    expected_tmpfs = {
        "/run/weather-web-state": ("size=16m,mode=0700,uid=10002,gid=10002"),
        "/tmp": "size=16m,mode=1777",
    }
    # allow only Docker's optional explicit read-write tmpfs normalization
    expected_tmpfs_rw = {
        path: f"rw,{options}" for path, options in expected_tmpfs.items()
    }
    require_fixed_controls(
        "fixture web isolation mounts or command differ",
        (
            (
                "Config.Cmd",
                config_record.get("Cmd"),
                (["node", "deploy/scripts/web-server.mjs"],),
            ),
            ("Config.Env.fixtureWeather", weather_environment, (expected_environment,)),
            (
                "Config.Env.runtime",
                runtime_environment,
                ({"HOST": "0.0.0.0", "NODE_ENV": "production", "PORT": "3000"},),
            ),
            ("Config.Env.type", type(assignments).__name__, ("list",)),
            ("Config.Env.webRevisionValid", revision_valid, (True,)),
            ("Config.User", config_record.get("User"), ("10002:10002",)),
            ("HostConfig.Init", host.get("Init"), (True,)),
            (
                "HostConfig.MemoryReservation",
                host.get("MemoryReservation"),
                (64 * 1024**2,),
            ),
            ("HostConfig.PortBindings", host.get("PortBindings"), ({}, None)),
            (
                "HostConfig.Tmpfs",
                host.get("Tmpfs"),
                (expected_tmpfs, expected_tmpfs_rw),
            ),
            ("Mounts", mounts, ([],)),
        ),
    )


# validate one created fixture network identity
def inspect_network(network_id, network_name, fixture_id, command=run_command):
    # require one immutable network id
    if re.fullmatch(r"[0-9a-f]{64}", network_id) is None:
        raise FixtureError("created network id is invalid")
    record = one_docker_record(
        command([DOCKER, "network", "inspect", network_id], timeout=60),
        "fixture network inspection",
    )
    expected_labels = {
        "weather.native-benchmark.fixture-id": fixture_id,
        "weather.native-benchmark.kind": KIND,
        "weather.native-benchmark.role": "node-baseline-network",
    }
    # bind an internal local bridge with exact labels
    if (
        record.get("Id") != network_id
        or record.get("Name") != network_name
        or record.get("Driver") != "bridge"
        or record.get("Scope") != "local"
        or record.get("Internal") is not True
        or record.get("Labels") != expected_labels
    ):
        raise FixtureError("fixture network ownership proof differs")
    return record


# wait for the final PostgreSQL server
def wait_postgres(
    container_id,
    timeout_seconds,
    command=run_command,
    monotonic=time.monotonic,
    sleeper=time.sleep,
):
    deadline = monotonic() + timeout_seconds
    # poll only the owned container socket
    while monotonic() < deadline:
        result = command(
            [
                DOCKER,
                "exec",
                container_id,
                "sh",
                "-c",
                'test "$(cat /proc/1/comm)" = postgres && exec pg_isready "$@"',
                "fixture-readiness",
                "--host",
                "/var/run/postgresql",
                "--username",
                "postgres",
                "--dbname",
                "weather",
            ],
            timeout=10,
            check=False,
        )
        # accept only the final ready postmaster
        if result.returncode == 0:
            return
        sleeper(0.5)
    raise FixtureError("fixture PostgreSQL did not become ready")


# wait for API readiness backed by the restored database
def wait_api(
    container_id,
    timeout_seconds,
    command=run_command,
    monotonic=time.monotonic,
    sleeper=time.sleep,
):
    probe = (
        "fetch('http://127.0.0.1:3001/api/v1/health')"
        ".then(async r=>{const j=await r.json();"
        "if(j?.data?.database!=='ready'||j?.data?.migration?.status!=='current')process.exit(2)})"
        ".catch(()=>process.exit(3))"
    )
    deadline = monotonic() + timeout_seconds
    # poll only the owned API listener
    while monotonic() < deadline:
        result = command(
            [DOCKER, "exec", container_id, "node", "-e", probe],
            timeout=10,
            check=False,
        )
        # accept only a database-backed ready API
        if result.returncode == 0:
            return
        sleeper(0.5)
    raise FixtureError("fixture Node API did not become database-ready")


# validate one running container endpoint on the exact owned bridge
def validate_internal_endpoint(
    record,
    container_id,
    container_name,
    port,
    network_record,
    network_id,
    network_name,
    expected_members,
    required_alias=None,
):
    networks = record.get("NetworkSettings", {}).get("Networks")
    # require the running container to join only the owned fixture network
    if (
        record.get("State", {}).get("Running") is not True
        or not isinstance(networks, dict)
        or set(networks) != {network_name}
        or not isinstance(networks.get(network_name), dict)
    ):
        raise FixtureError("fixture internal network attachment differs")
    endpoint = networks[network_name]
    address_text = endpoint.get("IPAddress")
    prefix_length = endpoint.get("IPPrefixLen")
    endpoint_id = endpoint.get("EndpointID")
    aliases = endpoint.get("Aliases")
    # parse only one concrete Docker-assigned IPv4 endpoint
    try:
        address = ipaddress.ip_address(address_text)
    except ValueError as error:
        raise FixtureError("fixture internal IPv4 address is invalid") from error
    # bind the endpoint to the inspected immutable network
    if (
        address.version != 4
        or endpoint.get("NetworkID") != network_id
        or not isinstance(prefix_length, int)
        or not 0 <= prefix_length <= 32
        or re.fullmatch(r"[0-9a-f]{64}", endpoint_id or "") is None
        or (
            required_alias is not None
            and (not isinstance(aliases, list) or required_alias not in aliases)
        )
    ):
        raise FixtureError("fixture internal network endpoint differs")
    ipam = network_record.get("IPAM")
    configurations = ipam.get("Config") if isinstance(ipam, dict) else None
    matching_subnets = []
    # parse only explicit IPv4 subnets from the owned bridge IPAM record
    if isinstance(configurations, list):
        # test every declared IPAM subnet for the exact endpoint address
        for configuration in configurations:
            # ignore malformed entries so the closed match count fails
            if not isinstance(configuration, dict):
                continue
            subnet_text = configuration.get("Subnet")
            # ignore absent or non-string subnet controls
            if not isinstance(subnet_text, str):
                continue
            try:
                subnet = ipaddress.ip_network(subnet_text, strict=True)
            except ValueError:
                continue
            # retain only the matching IPv4 allocation subnet
            if subnet.version == 4 and address in subnet:
                matching_subnets.append(subnet)
    # require one unambiguous subnet whose prefix matches the endpoint
    if len(matching_subnets) != 1 or matching_subnets[0].prefixlen != prefix_length:
        raise FixtureError("fixture address is outside exact bridge IPAM subnet")
    containers = network_record.get("Containers")
    # require only the expected immutable services on the fixture bridge
    if not isinstance(containers, dict) or set(containers) != set(expected_members):
        raise FixtureError("fixture internal network membership differs")
    member = containers.get(container_id)
    expected_cidr = f"{address}/{prefix_length}"
    # bind every immutable member name and this address to network inspection
    if (
        not isinstance(member, dict)
        or member.get("Name") != container_name
        or member.get("IPv4Address") != expected_cidr
        or any(
            not isinstance(containers.get(identity), dict)
            or containers[identity].get("Name") != name
            for identity, name in expected_members.items()
        )
    ):
        raise FixtureError("fixture internal network member identity differs")
    return {
        "endpointId": endpoint_id,
        "ipv4": str(address),
        "port": port,
        "subnet": str(matching_subnets[0]),
    }


# prove the running API has one exact internal bridge endpoint
def inspect_api_internal_endpoint(
    api_id,
    api_name,
    postgres_id,
    postgres_name,
    marker,
    image_id,
    network_id,
    network_name,
    command=run_command,
):
    api_record = inspect_container(
        api_id,
        api_name,
        marker,
        image_id,
        "node-baseline-api",
        command,
    )
    network_record = inspect_network(
        network_id, network_name, marker["fixtureId"], command
    )
    return validate_internal_endpoint(
        api_record,
        api_id,
        api_name,
        3001,
        network_record,
        network_id,
        network_name,
        {api_id: api_name, postgres_id: postgres_name},
        required_alias="api",
    )


# prove the running web and API have exact internal bridge endpoints
def inspect_web_internal_endpoint(
    web_id,
    web_name,
    web_image_id,
    api_id,
    api_name,
    api_image_id,
    postgres_id,
    postgres_name,
    marker,
    network_id,
    network_name,
    command=run_command,
):
    web_record = inspect_container(
        web_id,
        web_name,
        marker,
        web_image_id,
        "node-baseline-web",
        command,
    )
    api_record = inspect_container(
        api_id,
        api_name,
        marker,
        api_image_id,
        "node-baseline-api",
        command,
    )
    network_record = inspect_network(
        network_id, network_name, marker["fixtureId"], command
    )
    members = {
        api_id: api_name,
        postgres_id: postgres_name,
        web_id: web_name,
    }
    validate_internal_endpoint(
        api_record,
        api_id,
        api_name,
        3001,
        network_record,
        network_id,
        network_name,
        members,
        required_alias="api",
    )
    return validate_internal_endpoint(
        web_record,
        web_id,
        web_name,
        3000,
        network_record,
        network_id,
        network_name,
        members,
    )


# prove the host can read the database-backed API over its internal IPv4
def probe_internal_api_from_host(
    address, connection_factory=http.client.HTTPConnection
):
    connection = connection_factory(address, 3001, timeout=5)
    try:
        connection.request(
            "GET",
            "/api/v1/health",
            headers={"Accept": "application/json", "Connection": "close"},
        )
        response = connection.getresponse()
        raw = response.read(65537)
    except (OSError, http.client.HTTPException) as error:
        raise FixtureError("fixture API internal host health probe failed") from error
    finally:
        connection.close()
    # reject unbounded or malformed health responses
    if len(raw) > 65536:
        raise FixtureError("fixture API internal host health response is too large")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FixtureError(
            "fixture API internal host health response is invalid"
        ) from error
    data = payload.get("data") if isinstance(payload, dict) else None
    migration = data.get("migration") if isinstance(data, dict) else None
    # require the same database-backed readiness contract as the in-container probe
    if (
        response.status != 200
        or not isinstance(data, dict)
        or data.get("database") != "ready"
        or not isinstance(migration, dict)
        or migration.get("status") != "current"
    ):
        raise FixtureError("fixture API internal host health is not ready")
    return {
        "database": "ready",
        "migrationStatus": "current",
        "path": "/api/v1/health",
        "status": response.status,
    }


# read one bounded internal web response without proxy or DNS resolution
def read_internal_web_response(
    address, path, maximum_bytes, connection_factory=http.client.HTTPConnection
):
    connection = connection_factory(address, 3000, timeout=5)
    try:
        connection.request(
            "GET",
            path,
            headers={"Accept": "*/*", "Connection": "close"},
        )
        response = connection.getresponse()
        raw = response.read(maximum_bytes + 1)
        content_type = response.getheader("Content-Type")
    except (OSError, http.client.HTTPException) as error:
        raise FixtureError("fixture web internal host probe failed") from error
    finally:
        connection.close()
    # reject every response beyond its fixed public-read ceiling
    if len(raw) > maximum_bytes:
        raise FixtureError("fixture web internal host response is too large")
    return response.status, content_type, raw


# prove the API edge GET without warming any ordinary page target
def probe_internal_web_from_host(
    address, connection_factory=http.client.HTTPConnection
):
    edge_status, edge_content_type, edge_raw = read_internal_web_response(
        address, "/api/v1/health", 65536, connection_factory
    )
    try:
        edge_payload = json.loads(edge_raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FixtureError("fixture web API edge response is invalid") from error
    edge_data = edge_payload.get("data") if isinstance(edge_payload, dict) else None
    edge_migration = edge_data.get("migration") if isinstance(edge_data, dict) else None
    # require the edge GET to reach the fixture API alias and restored database
    if (
        edge_status != 200
        or edge_content_type != "application/json; charset=utf-8"
        or not isinstance(edge_data, dict)
        or edge_data.get("database") != "ready"
        or not isinstance(edge_migration, dict)
        or edge_migration.get("status") != "current"
    ):
        raise FixtureError("fixture web API edge is not ready")
    return {
        "apiEdgePath": "/api/v1/health",
        "apiEdgeStatus": edge_status,
        "database": "ready",
        "migrationStatus": "current",
    }


# wait boundedly for only the credential-free API edge surface
def wait_internal_web_from_host(
    address,
    timeout_seconds,
    connection_factory=http.client.HTTPConnection,
    monotonic=time.monotonic,
    sleeper=time.sleep,
):
    deadline = monotonic() + timeout_seconds
    last_error = None
    # poll only the verified internal web IPv4
    while monotonic() < deadline:
        try:
            return probe_internal_web_from_host(address, connection_factory)
        except FixtureError as error:
            last_error = error
        sleeper(0.5)
    raise FixtureError("fixture web did not become publicly readable") from last_error


# stop and remove one proven owned container
def remove_container(
    container_id, name, marker, image_id, role, stop_seconds, command=run_command
):
    record = inspect_container(container_id, name, marker, image_id, role, command)
    # stop only a running owned container
    if record.get("State", {}).get("Running") is True:
        command(
            [DOCKER, "stop", "--time", str(stop_seconds), container_id],
            timeout=stop_seconds + 30,
        )
    stopped = inspect_container(container_id, name, marker, image_id, role, command)
    # require a stopped container before removal
    if stopped.get("State", {}).get("Running") is not False:
        raise FixtureError("fixture container did not stop")
    command([DOCKER, "rm", container_id], timeout=60)


# resolve one planned or created fixture container to its immutable id
def resolve_container_resource(resource, marker, expected_role, command=run_command):
    role_suffixes = {
        "node-baseline-api": "api",
        "node-baseline-postgres": "postgres",
        "node-baseline-web": "web",
        "node-baseline-worker": "worker",
        "node-baseline-worker-cassette": "cassette",
    }
    suffix = role_suffixes.get(expected_role)
    # reject every role outside the fixed lifecycle set
    if suffix is None:
        raise FixtureError("fixture container journal role is unsupported")
    expected_name = f"weather-native-{marker['fixtureId']}-{suffix}"
    expected_keys = {"state", "name", "imageId", "labels", "role"}
    # require one closed planned or created journal record
    if (
        not isinstance(resource, dict)
        or resource.get("state") not in {"planned", "created"}
        or resource.get("name") != expected_name
        or resource.get("role") != expected_role
        or resource.get("labels") != fixture_labels(marker, expected_role)
        or IMAGE_ID_RE.fullmatch(resource.get("imageId", "")) is None
        or set(resource) not in (expected_keys, expected_keys | {"id"})
        or (resource["state"] == "planned" and "id" in resource)
        or (resource["state"] == "created" and set(resource) != expected_keys | {"id"})
    ):
        raise FixtureError("fixture container journal identity differs")
    # use the returned immutable id when create completed normally
    if resource["state"] == "created":
        inspect_container(
            resource["id"],
            resource["name"],
            marker,
            resource["imageId"],
            expected_role,
            command,
        )
        return resource["id"]
    listed = (
        command(
            [
                DOCKER,
                "container",
                "ls",
                "--all",
                "--quiet",
                "--no-trunc",
                "--filter",
                f"name=^/{resource['name']}$",
            ],
            timeout=60,
        )
        .stdout.decode("ascii", errors="strict")
        .splitlines()
    )
    # accept genuine absence after a create failure
    if not listed:
        return None
    # reject ambiguous or malformed deterministic-name matches
    if len(listed) != 1 or re.fullmatch(r"[0-9a-f]{64}", listed[0]) is None:
        raise FixtureError("planned fixture container lookup is ambiguous")
    record = one_docker_record(
        command([DOCKER, "container", "inspect", listed[0]], timeout=60),
        "planned fixture container inspection",
    )
    validate_container_record(
        record,
        listed[0],
        resource["name"],
        marker,
        resource["imageId"],
        expected_role,
    )
    return listed[0]


# resolve one planned or created fixture network to its immutable id
def resolve_network_resource(resource, marker, command=run_command):
    expected_name = f"weather-native-benchmark-{marker['fixtureId']}-node-api"
    expected_keys = {"state", "name", "labels", "role"}
    # require one closed planned or created journal record
    if (
        not isinstance(resource, dict)
        or resource.get("state") not in {"planned", "created"}
        or resource.get("name") != expected_name
        or resource.get("role") != "node-baseline-network"
        or resource.get("labels") != fixture_labels(marker, "node-baseline-network")
        or set(resource) not in (expected_keys, expected_keys | {"id"})
        or (resource["state"] == "planned" and "id" in resource)
        or (resource["state"] == "created" and set(resource) != expected_keys | {"id"})
    ):
        raise FixtureError("fixture network journal identity differs")
    # use the returned immutable id when create completed normally
    if resource["state"] == "created":
        inspect_network(resource["id"], resource["name"], marker["fixtureId"], command)
        return resource["id"]
    listed = (
        command(
            [
                DOCKER,
                "network",
                "ls",
                "--quiet",
                "--no-trunc",
                "--filter",
                f"name=^{resource['name']}$",
            ],
            timeout=60,
        )
        .stdout.decode("ascii", errors="strict")
        .splitlines()
    )
    # accept genuine absence after a create failure
    if not listed:
        return None
    # reject ambiguous or malformed deterministic-name matches
    if len(listed) != 1 or re.fullmatch(r"[0-9a-f]{64}", listed[0]) is None:
        raise FixtureError("planned fixture network lookup is ambiguous")
    inspect_network(listed[0], resource["name"], marker["fixtureId"], command)
    return listed[0]


# remove the exact owned runtime objects in dependency order
def cleanup_runtime(journal, marker, command=run_command):
    errors = []
    resources = journal.get("resources", {})
    web = resources.get("web")
    api = resources.get("api")
    postgres = resources.get("postgres")
    network = resources.get("network")
    # remove the web edge before its API upstream
    if isinstance(web, dict):
        try:
            web_id = resolve_container_resource(
                web, marker, "node-baseline-web", command
            )
            # remove only a proven present web object
            if web_id is not None:
                remove_container(
                    web_id,
                    web["name"],
                    marker,
                    web["imageId"],
                    "node-baseline-web",
                    30,
                    command,
                )
        except (KeyError, OSError, subprocess.SubprocessError, FixtureError) as error:
            errors.append(f"web cleanup: {error}")
    # remove the API before its database
    if isinstance(api, dict):
        try:
            api_id = resolve_container_resource(
                api, marker, "node-baseline-api", command
            )
            # remove only a proven present API object
            if api_id is not None:
                remove_container(
                    api_id,
                    api["name"],
                    marker,
                    api["imageId"],
                    "node-baseline-api",
                    45,
                    command,
                )
        except (KeyError, OSError, subprocess.SubprocessError, FixtureError) as error:
            errors.append(f"api cleanup: {error}")
    # remove PostgreSQL after the API is gone
    if isinstance(postgres, dict):
        try:
            postgres_id = resolve_container_resource(
                postgres, marker, "node-baseline-postgres", command
            )
            # remove only a proven present PostgreSQL object
            if postgres_id is not None:
                remove_container(
                    postgres_id,
                    postgres["name"],
                    marker,
                    postgres["imageId"],
                    "node-baseline-postgres",
                    60,
                    command,
                )
        except (KeyError, OSError, subprocess.SubprocessError, FixtureError) as error:
            errors.append(f"postgres cleanup: {error}")
    # remove only the proven fixture network
    if isinstance(network, dict):
        try:
            network_id = resolve_network_resource(network, marker, command)
            # remove only a proven present network object
            if network_id is not None:
                command([DOCKER, "network", "rm", network_id], timeout=60)
        except (KeyError, OSError, subprocess.SubprocessError, FixtureError) as error:
            errors.append(f"network cleanup: {error}")
    return errors


# clean child containers before releasing any exclusive parent ownership
def cleanup_exclusive_runtime(journal, marker, journal_path, command=run_command):
    # remove the journaled one-shot worker and harness before their upstreams
    if journal.get("exclusiveWorkerCurrent") is True:
        try:
            cleanup_worker_child(journal, marker, "worker", journal_path, command)
            cleanup_worker_child(journal, marker, "cassette", journal_path, command)
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
            return [f"exclusive worker cleanup: {error}"]
    errors = cleanup_runtime(journal, marker, command)
    # preserve all slice identities when any child cleanup is uncertain
    if not errors and "exclusiveParentSlices" in journal:
        try:
            expected = journal.get("exclusiveSourceBinding", {}).get(
                "producerSourceSha256s", {}
            )
            exclusive_parent_module(
                expected.get("native-benchmark-exclusive-parent-slices.py")
            ).cleanup_slices(
                marker["fixtureId"],
                journal,
                # persist each parent cleanup transition before proceeding
                lambda: replace_private_json(journal_path, journal),
                command,
            )
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
            errors.append(f"exclusive parent cleanup: {error}")
    return errors


# query exact deterministic container identities without mutating anything
def worker_container_matches(filter_value, command):
    output = (
        command(
            [
                DOCKER,
                "container",
                "ls",
                "--all",
                "--quiet",
                "--no-trunc",
                "--filter",
                filter_value,
            ],
            timeout=30,
        )
        .stdout.decode("ascii", errors="strict")
        .splitlines()
    )
    # reject ambiguous or malformed container identities
    if len(output) > 1 or any(
        re.fullmatch(r"[0-9a-f]{64}", value) is None for value in output
    ):
        raise FixtureError("exclusive worker container lookup is ambiguous")
    return output


# remove one journaled ephemeral container with crash-safe absence reconciliation
def cleanup_worker_child(journal, marker, suffix, journal_path, command):
    role = {
        "worker": "node-baseline-worker",
        "cassette": "node-baseline-worker-cassette",
    }.get(suffix)
    # allow only the closed disposable worker child roles
    if role is None:
        raise FixtureError("exclusive worker cleanup role differs")
    resources = journal["resources"]
    resource = resources.get(suffix)
    # no mutation is needed for a never-entered or already reconciled child
    if resource is None:
        return
    name = f"weather-native-{marker['fixtureId']}-{suffix}"
    if resource.get("state") == "removing":
        # verify a persisted removal record before admitting absence
        if (
            set(resource) != {"state", "name", "imageId", "labels", "role", "id"}
            or resource.get("name") != name
            or resource.get("role") != role
            or resource.get("labels") != fixture_labels(marker, role)
            or IMAGE_ID_RE.fullmatch(resource.get("imageId", "")) is None
            or re.fullmatch(r"[0-9a-f]{64}", resource.get("id", "")) is None
        ):
            raise FixtureError("exclusive worker removal record differs")
        container_id = resource["id"]
    else:
        container_id = resolve_container_resource(resource, marker, role, command)
        # reconcile a never-created planned child
        if container_id is None:
            del resources[suffix]
            replace_private_json(journal_path, journal)
            return
        resource = {**resource, "id": container_id, "state": "removing"}
        resources[suffix] = resource
        replace_private_json(journal_path, journal)
    by_name = worker_container_matches(f"name=^/{name}$", command)
    by_id = worker_container_matches(f"id={container_id}", command)
    # refuse a replaced name or inconsistent absence
    if by_name != by_id or (by_id and by_id != [container_id]):
        raise FixtureError("exclusive worker removal identity changed")
    # remove only the exact present journal-owned child
    if by_id:
        remove_container(
            container_id, name, marker, resource["imageId"], role, 0, command
        )
        # verify both immutable and deterministic names are truly absent
        if worker_container_matches(
            f"name=^/{name}$", command
        ) or worker_container_matches(f"id={container_id}", command):
            raise FixtureError("exclusive worker container remained after removal")
    del resources[suffix]
    replace_private_json(journal_path, journal)


# bind each resource capture to the current owned fixture container identity
def exclusive_container_records(journal, marker, phase, command):
    resources = journal["resources"]
    roles = ("postgres", "api", "web")
    # include the ephemeral worker only at its explicit observed-running boundary
    if phase == "worker-running":
        roles += ("worker",)
    # opening must precede every container creation
    if phase == "opening":
        if any(role in resources for role in roles):
            raise FixtureError("exclusive opening must precede all fixture containers")
        return {}
    records = {}
    # capture only the three admitted v2 read-only fixture roles
    for role in roles:
        resource = resources.get(role)
        label_role = f"node-baseline-{role}"
        expected_name = f"weather-native-{marker['fixtureId']}-{role}"
        # reject partial ownership and arbitrary resource identities
        if (
            not isinstance(resource, dict)
            or resource.get("state") != "created"
            or resource.get("role") != label_role
            or resource.get("name") != expected_name
            or resource.get("labels") != fixture_labels(marker, label_role)
            or not isinstance(resource.get("id"), str)
            or re.fullmatch(r"[0-9a-f]{64}", resource["id"]) is None
            or not isinstance(resource.get("imageId"), str)
            or IMAGE_ID_RE.fullmatch(resource["imageId"]) is None
        ):
            raise FixtureError(f"exclusive resource capture lacks owned {role}")
        records[role] = inspect_container(
            resource["id"],
            expected_name,
            marker,
            resource["imageId"],
            label_role,
            command,
        )
    return records


# verify the exact retained prior packet rather than trusting journal indexes
def validate_exclusive_packet_chain(
    chain, fixture_id, lifecycle_id, source_binding_sha256
):
    # admit only one packet and its canonical content identity
    if not isinstance(chain, dict) or set(chain) != {"lastPacket", "lastPacketSha256"}:
        raise FixtureError("exclusive resource packet chain differs")
    packet = chain["lastPacket"]
    packet_sha256 = chain["lastPacketSha256"]
    # reject any shape or digest drift before deriving chronology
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
        or not isinstance(packet_sha256, str)
        or SHA256_RE.fullmatch(packet_sha256) is None
        or exclusive_packet_sha256(packet) != packet_sha256
        or packet["contractVersion"] != EXCLUSIVE_PACKET_VERSION
        or packet["fixtureId"] != fixture_id
        or packet["lifecycleId"] != lifecycle_id
        or packet["nativeEligible"] is not False
        or packet["officialTarget"] is not None
        or not isinstance(packet["phase"], str)
        or type(packet["ordinal"]) is not int
        or not 0 <= packet["ordinal"] < MAX_EXCLUSIVE_WAVES
        or not isinstance(packet["wave"], dict)
        or packet["wave"].get("phase") != packet["phase"]
    ):
        raise FixtureError("exclusive resource packet chain differs")
    phase = packet["phase"]
    ordinal = packet["ordinal"]
    predecessor = packet["previousPacketSha256"]
    # require the fixed initial and later ordinal/predecessor relationships
    if not (
        (phase == "opening" and ordinal == 0 and predecessor is None)
        or (
            isinstance(predecessor, str)
            and SHA256_RE.fullmatch(predecessor) is not None
            and (
                (phase == "ready" and ordinal == 1)
                or (
                    phase in {"workload", "worker-running", "post-worker", "terminal"}
                    and ordinal >= 2
                )
            )
        )
    ):
        raise FixtureError("exclusive resource packet phase differs")
    # preserve the exact opening source binding for the entire resource chain
    if packet["sourceBindingSha256"] != source_binding_sha256:
        raise FixtureError("exclusive resource source binding changed")
    return packet, packet_sha256


# validate an entire retained packet chain against separately supplied source identities
def validate_exclusive_packet_transcript(
    packets,
    fixture_id,
    lifecycle_id,
    source_binding,
    expected_phases,
    *,
    worker_current,
):
    expected_sources = (
        source_binding.get("producerSourceSha256s")
        if isinstance(source_binding, dict)
        else None
    )
    # reject missing or widened producer identity before deriving packet digests
    if (
        not isinstance(expected_sources, dict)
        or set(expected_sources) != set(exclusive_source_files(worker_current))
        or any(
            not isinstance(value, str) or SHA256_RE.fullmatch(value) is None
            for value in expected_sources.values()
        )
        or not isinstance(packets, list)
        or not 2 <= len(packets) <= MAX_EXCLUSIVE_WAVES
        or len(packets) != len(expected_phases)
    ):
        raise FixtureError("exclusive resource transcript envelope differs")
    source_sha256 = exclusive_packet_sha256(source_binding)
    collector_bindings = {
        "exclusiveCollectorSha256": expected_sources[
            "native-benchmark-exclusive-parent-resources.py"
        ],
        "ambientPrimitiveSha256": expected_sources[
            "native-benchmark-service-resources.py"
        ],
        "liveObservationHelperSha256": expected_sources[
            "native-benchmark-live-observation.py"
        ],
    }
    previous_sha256 = None
    waves = []
    # bind every consecutive packet and raw wave to the same independent source
    for ordinal, (item, phase) in enumerate(zip(packets, expected_phases, strict=True)):
        if not isinstance(item, dict) or set(item) != {"packet", "packetSha256"}:
            raise FixtureError("exclusive resource transcript packet differs")
        packet, digest = validate_exclusive_packet_chain(
            {"lastPacket": item["packet"], "lastPacketSha256": item["packetSha256"]},
            fixture_id,
            lifecycle_id,
            source_sha256,
        )
        wave = packet["wave"]
        # reject rehashed discontinuities and cross-fixture or collector substitutions
        if (
            packet["ordinal"] != ordinal
            or packet["phase"] != phase
            or packet["previousPacketSha256"] != previous_sha256
            or wave.get("fixtureId") != fixture_id
            or wave.get("lifecycleId") != lifecycle_id
            or wave.get("collectorBindings") != collector_bindings
            or not isinstance(wave.get("authority"), dict)
            or wave["authority"].get("physicalCapture") is not True
        ):
            raise FixtureError("exclusive resource transcript continuity differs")
        waves.append(wave)
        previous_sha256 = digest
    return waves


# reject duplicate object members while decoding retained controller output
def _exclusive_raw_object(pairs):
    value = {}
    # retain every member exactly once
    for key, member in pairs:
        if key in value:
            raise FixtureError(
                "exclusive HTTP raw output contains duplicate JSON members"
            )
        value[key] = member
    return value


# reject JavaScript-style nonfinite constants accepted by Python's JSON decoder
def _exclusive_raw_constant(_value):
    raise FixtureError("exclusive HTTP raw output contains a nonfinite number")


# reject finite-overflow floats that do not use an explicit JSON constant token
def _require_exclusive_raw_finite(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise FixtureError("exclusive HTTP raw output contains a nonfinite number")
    if isinstance(value, list):
        # inspect every array member recursively
        for member in value:
            _require_exclusive_raw_finite(member)
    elif isinstance(value, dict):
        # inspect every object value recursively
        for member in value.values():
            _require_exclusive_raw_finite(member)


# recognize the exact second-resolution UTC format emitted by start and stop
def _exclusive_raw_timestamp(value):
    if (
        not isinstance(value, str)
        or re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value
        )
        is None
    ):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") == value else None


# validate the fixed installed-source record bound before the first raw packet
def _validate_exclusive_http_source_binding(value):
    digest_fields = {
        "candidateCatalogSha256",
        "captureEpochSha256",
        "currentReleaseStateSha256",
        "deploymentEnvironmentSha256",
        "markerSha256",
        "restoreHandoffSha256",
    }
    return (
        isinstance(value, dict)
        and set(value) == EXCLUSIVE_HTTP_SOURCE_BINDING_KEYS
        and all(
            isinstance(value.get(field), str)
            and SHA256_RE.fullmatch(value[field]) is not None
            for field in digest_fields
        )
        and isinstance(value.get("release"), str)
        and RELEASE_RE.fullmatch(value["release"]) is not None
        and all(
            isinstance(value.get(field), str)
            and IMAGE_REFERENCE_RE.fullmatch(value[field]) is not None
            for field in ("postgresImage", "serverImage", "webImage")
        )
        and all(
            isinstance(value.get(field), str)
            and IMAGE_ID_RE.fullmatch(value[field]) is not None
            for field in ("postgresImageId", "serverImageId", "webImageId")
        )
    )


# decode one exact controller stdout document and preserve its producer formatting
def _parse_exclusive_raw_output(raw, expected_sha256, *, indented):
    if (
        type(raw) is not bytes
        or not 0 < len(raw) <= MAX_EXCLUSIVE_RAW_OUTPUT_BYTES
        or not isinstance(expected_sha256, str)
        or SHA256_RE.fullmatch(expected_sha256) is None
        or bytes_sha256(raw) != expected_sha256
    ):
        raise FixtureError("exclusive HTTP raw output identity differs")
    try:
        text = raw.decode("utf-8", errors="strict")
        value = json.loads(
            text,
            object_pairs_hook=_exclusive_raw_object,
            parse_constant=_exclusive_raw_constant,
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise FixtureError("exclusive HTTP raw output is not exact JSON") from error
    try:
        _require_exclusive_raw_finite(value)
        # match actual start/sample pretty output or compact stop output byte for byte
        expected = (
            json.dumps(value, sort_keys=True, indent=2)
            if indented
            else json.dumps(value, sort_keys=True)
        ) + "\n"
    except RecursionError as error:
        raise FixtureError(
            "exclusive HTTP raw output nesting exceeds its bound"
        ) from error
    if text != expected:
        raise FixtureError("exclusive HTTP raw output encoding differs")
    return value


# replay a complete ordinary HTTP lifecycle without issuing requests or reading counters
def validate_exclusive_http_transcript(
    packets,
    fixture_id,
    lifecycle_id,
    source_binding,
    *,
    parent_admission=None,
    parent_cleanup=None,
):
    # require terminal custody and leave no room for omitted initial boundaries
    if not isinstance(packets, list) or not 3 <= len(packets) <= MAX_EXCLUSIVE_WAVES:
        raise FixtureError("exclusive HTTP resource transcript count differs")
    phases = ["opening", "ready", *(["workload"] * (len(packets) - 3)), "terminal"]
    waves = validate_exclusive_packet_transcript(
        packets, fixture_id, lifecycle_id, source_binding, phases, worker_current=False
    )
    # load only the exact staged producer bundle bound by the retained transcript
    bundle = validate_exclusive_source_bundle(
        {"exclusiveSourceBinding": source_binding}
    )
    producer = exclusive_resources_module(
        bundle["native-benchmark-exclusive-parent-resources.py"]
    )
    # require opening and cleanup custody together when externally retained raw output is supplied
    if (parent_admission is None) != (parent_cleanup is None):
        raise FixtureError("exclusive HTTP parent lifecycle custody is incomplete")
    if parent_admission is not None:
        active = producer.validate_removed_slice_record(
            parent_admission, parent_cleanup
        )
        active_sha256 = producer.canonical_sha256(active)
        # bind every raw counter wave to the exact pre-start active parent record
        if any(wave.get("sliceRecordSha256") != active_sha256 for wave in waves):
            raise FixtureError("exclusive HTTP resource slice identity differs")
    return producer.validate_wave_sequence(
        waves[0], waves[1], waves[-1], workload_waves=waves[2:-1]
    )


# validate one exact raw API-plus-web start document without changing runtime state
def _validate_exclusive_http_raw_start(start, fixture_id, lifecycle_id, source_binding):
    if not isinstance(start, dict) or set(start) != EXCLUSIVE_HTTP_START_KEYS:
        raise FixtureError("exclusive HTTP raw start schema differs")
    start_resource = start.get("exclusiveResourceV2")
    # require the complete non-worker pre-traffic handoff
    if (
        start.get("contractVersion") != SESSION_KIND
        or start.get("fixtureId") != fixture_id
        or start.get("profile") != PROFILE_API_WEB
        or start.get("hostLoopbackPublicationVerified") is not False
        or start.get("maintenanceListenerConfigured") is not False
        or start.get("migrationExecuted") is not False
        or start.get("workerExecuted") is not False
        or start.get("webMapProviderAvailable") is not False
        or start.get("webMapProviderStatus") != "unavailable-no-credentials-or-egress"
        or start.get("webOrdinaryPagePrefetched") is not False
        or start.get("webProductionMountsUsed") is not False
        or start.get("webReadinessPaths") != ["/api/v1/health"]
        or _exclusive_raw_timestamp(start.get("startedAt")) is None
        or not isinstance(start_resource, dict)
        or set(start_resource) != EXCLUSIVE_HTTP_START_RESOURCE_KEYS
        or start_resource.get("lifecycleId") != lifecycle_id
        or start_resource.get("nativeEligible") is not False
        or start_resource.get("officialTarget") is not None
        or start_resource.get("workerIncluded") is not False
        or start_resource.get("sourceBinding") != source_binding
        or not isinstance(start_resource.get("parentAdmission"), dict)
        or start_resource["parentAdmission"].get("state") != "active"
        or not isinstance(start_resource.get("packets"), list)
        or len(start_resource["packets"]) != 2
    ):
        raise FixtureError("exclusive HTTP raw start authority differs")
    # bind every duplicated installed-source identity to its independent owner
    for field in EXCLUSIVE_HTTP_SOURCE_OUTER_FIELDS:
        if start.get(field) != source_binding.get(field):
            raise FixtureError("exclusive HTTP raw start source identity differs")
    return start_resource


# bind separately captured raw start/sample/stop output to one closed ordinary lifecycle
def validate_exclusive_http_raw_outputs(
    raw_outputs,
    expected_raw_sha256s,
    fixture_id,
    lifecycle_id,
    source_binding,
):
    if (
        not isinstance(raw_outputs, (list, tuple))
        or not isinstance(expected_raw_sha256s, (list, tuple))
        or not 2 <= len(raw_outputs) <= MAX_EXCLUSIVE_WAVES - 1
        or len(raw_outputs) != len(expected_raw_sha256s)
        or any(type(raw) is not bytes for raw in raw_outputs)
        or any(
            not isinstance(digest, str) or SHA256_RE.fullmatch(digest) is None
            for digest in expected_raw_sha256s
        )
        or sum(len(raw) for raw in raw_outputs) > MAX_EXCLUSIVE_RAW_OUTPUT_TOTAL_BYTES
        or not _validate_exclusive_http_source_binding(source_binding)
        or not isinstance(fixture_id, str)
        or FIXTURE_ID_RE.fullmatch(fixture_id) is None
        or not isinstance(lifecycle_id, str)
        or re.fullmatch(re.escape(fixture_id) + r":[0-9a-f]{32}", lifecycle_id) is None
    ):
        raise FixtureError("exclusive HTTP raw output sequence differs")
    # require independent source identities for every distinct controller output
    if len(set(expected_raw_sha256s)) != len(expected_raw_sha256s) or len(
        set(raw_outputs)
    ) != len(raw_outputs):
        raise FixtureError("exclusive HTTP raw output sequence contains duplicates")
    documents = [
        # start and samples use pretty output while stop is one compact line
        _parse_exclusive_raw_output(raw, digest, indented=index < len(raw_outputs) - 1)
        for index, (raw, digest) in enumerate(
            zip(raw_outputs, expected_raw_sha256s, strict=True)
        )
    ]
    start = documents[0]
    stop = documents[-1]
    start_resource = _validate_exclusive_http_raw_start(
        start, fixture_id, lifecycle_id, source_binding
    )
    if not isinstance(stop, dict) or set(stop) != EXCLUSIVE_HTTP_STOP_KEYS:
        raise FixtureError("exclusive HTTP raw stop schema differs")
    stop_resource = stop.get("exclusiveResourceV2")
    if (
        stop.get("contractVersion") != SESSION_KIND
        or stop.get("fixtureId") != fixture_id
        or stop.get("status") != "stopped"
        or _exclusive_raw_timestamp(stop.get("stoppedAt")) is None
        or not isinstance(stop_resource, dict)
        or set(stop_resource) != EXCLUSIVE_HTTP_STOP_RESOURCE_KEYS
        or stop_resource.get("captureError") is not None
        or stop_resource.get("nativeEligible") is not False
        or stop_resource.get("officialTarget") is not None
        or stop_resource.get("workerIncluded") is not False
        or not isinstance(stop_resource.get("parentCleanup"), dict)
        or stop_resource["parentCleanup"].get("state") != "removed"
        or not isinstance(stop_resource.get("terminalPacket"), dict)
    ):
        raise FixtureError("exclusive HTTP raw stop authority differs")
    packets = [
        *start_resource["packets"],
        *documents[1:-1],
        stop_resource["terminalPacket"],
    ]
    resource_sequence = validate_exclusive_http_transcript(
        packets,
        fixture_id,
        lifecycle_id,
        source_binding,
        parent_admission=start_resource["parentAdmission"],
        parent_cleanup=stop_resource["parentCleanup"],
    )
    authority = (
        resource_sequence.get("authority")
        if isinstance(resource_sequence, dict)
        else None
    )
    if (
        not isinstance(authority, dict)
        or authority.get("nativeEligible") is not False
        or authority.get("promotable") is not False
    ):
        raise FixtureError("exclusive HTTP raw resource authority is promotable")
    try:
        ready_closed = datetime.fromisoformat(
            packets[1]["packet"]["wave"]["closed"]["utc"]
        )
        terminal_closed = datetime.fromisoformat(
            packets[-1]["packet"]["wave"]["closed"]["utc"]
        )
    except (KeyError, TypeError, ValueError) as error:
        raise FixtureError("exclusive HTTP raw output clock custody differs") from error
    started_at = _exclusive_raw_timestamp(start["startedAt"])
    stopped_at = _exclusive_raw_timestamp(stop["stoppedAt"])
    # start/stop seconds may truncate subsecond resource clocks but never cross seconds
    if not (
        ready_closed.tzinfo is not None
        and terminal_closed.tzinfo is not None
        and ready_closed.replace(microsecond=0) <= started_at <= stopped_at
        and started_at <= terminal_closed.replace(microsecond=0)
        and terminal_closed.replace(microsecond=0) <= stopped_at
    ):
        raise FixtureError("exclusive HTTP raw output chronology differs")
    return {
        "contractVersion": EXCLUSIVE_HTTP_RAW_CUSTODY_VERSION,
        "fixtureId": fixture_id,
        "lifecycleId": lifecycle_id,
        "nativeEligible": False,
        "officialTarget": None,
        "rawOutputSha256s": list(expected_raw_sha256s),
        "resourceSequence": resource_sequence,
        "sourceBindingSha256": exclusive_packet_sha256(source_binding),
    }


# parse one canonical source attempt from the closed v4 cold schedule
def _exclusive_prestart_attempt(attempt_id, stratum):
    match = (
        re.fullmatch(
            r"planned-functional-v4-r2:run-slot-(0[1-5]):([0-9]{4}):"
            r"([a-z0-9.-]+):(application-cache-cold|process-pool-cold)",
            attempt_id,
        )
        if isinstance(attempt_id, str)
        else None
    )
    # reject aliases and cross-stratum operation identities
    if (
        stratum not in EXCLUSIVE_COLD_OPERATIONS
        or match is None
        or match.group(4) != stratum
        or EXCLUSIVE_COLD_OPERATIONS[stratum].get(int(match.group(2))) != match.group(3)
    ):
        raise FixtureError("exclusive HTTP prestart attempt identity differs")
    return match.group(3)


# parse one physical UTC observation without accepting a naive clock
def _exclusive_observed_timestamp(value, label):
    if not isinstance(value, str):
        raise FixtureError(f"{label} timestamp differs")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise FixtureError(f"{label} timestamp differs") from error
    # require a real UTC instant rather than a local or offset observation
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise FixtureError(f"{label} timestamp differs")
    return parsed


# render one JavaScript-canonical millisecond UTC timestamp
def _exclusive_javascript_timestamp(value):
    return (
        value.astimezone(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


# recognize only the private IPv4 ranges admitted by the JS tunnel client
def _exclusive_private_bridge_ipv4(value):
    if not isinstance(value, ipaddress.IPv4Address):
        return False
    octets = value.packed
    return (
        octets[0] == 10
        or (octets[0] == 172 and 16 <= octets[1] <= 31)
        or (octets[0] == 192 and octets[1] == 168)
    )


# observe both current direct endpoints without issuing application traffic
def _exclusive_prestart_endpoints(records, start, fixture_id, command):
    network_record = inspect_network(
        start["networkId"], start["networkName"], fixture_id, command
    )
    network_members = {
        start["apiContainerId"]: start["apiContainerName"],
        start["postgresContainerId"]: start["postgresContainerName"],
        start["webContainerId"]: start["webContainerName"],
    }
    current = {
        "api": validate_internal_endpoint(
            records["api"],
            start["apiContainerId"],
            start["apiContainerName"],
            3001,
            network_record,
            start["networkId"],
            start["networkName"],
            network_members,
            required_alias="api",
        ),
        "web": validate_internal_endpoint(
            records["web"],
            start["webContainerId"],
            start["webContainerName"],
            3000,
            network_record,
            start["networkId"],
            start["networkName"],
            network_members,
        ),
    }
    # require both retained direct endpoints to equal current Docker state
    for endpoint_role, endpoint in current.items():
        if endpoint != {
            "endpointId": start[f"{endpoint_role}InternalNetworkEndpointId"],
            "ipv4": start[f"{endpoint_role}InternalIPv4"],
            "port": start[f"{endpoint_role}InternalPort"],
            "subnet": start[f"{endpoint_role}InternalSubnet"],
        }:
            raise FixtureError(
                f"exclusive HTTP prestart {endpoint_role} endpoint differs"
            )
    return current


# locate one exact prestart session while its fixture-root lock is held
def _exclusive_prestart_session(
    fixture_root, fixture_base, runtime_base, start, source_binding
):
    marker, marker_sha256 = validate_marker(fixture_root, fixture_base=fixture_base)
    # bind the retained output to the currently locked fixture root
    if (
        start.get("fixtureRoot") != str(fixture_root)
        or source_binding.get("markerSha256") != marker_sha256
    ):
        raise FixtureError("exclusive HTTP prestart fixture source differs")
    runtime_root = runtime_base / f"weather-native-benchmark-{fixture_root.name}"
    require_path(
        runtime_root,
        "fixture runtime root",
        "directory",
        owner=(0, 0),
        mode=0o700,
    )
    require_canonical(runtime_root, "fixture runtime root")
    session_directory = runtime_root / SESSION_DIRECTORY_NAME
    require_path(
        session_directory,
        "node API session directory",
        "directory",
        owner=(0, 0),
        mode=0o700,
    )
    return marker, session_directory


# project one independently retained live pre-traffic handoff without mutation
def validate_exclusive_http_prestart_raw(
    raw_start,
    expected_raw_sha256,
    fixture_id,
    lifecycle_id,
    source_binding,
    attempt_id,
    stratum,
    source_receipt_sha256,
    *,
    command=run_command,
    fixture_base=FIXTURE_BASE,
    runtime_base=RUNTIME_BASE,
):
    operation_id = _exclusive_prestart_attempt(attempt_id, stratum)
    # reject unbound source or lifecycle identities before reading live state
    if (
        not _validate_exclusive_http_source_binding(source_binding)
        or not isinstance(fixture_id, str)
        or FIXTURE_ID_RE.fullmatch(fixture_id) is None
        or not isinstance(lifecycle_id, str)
        or re.fullmatch(re.escape(fixture_id) + r":[0-9a-f]{32}", lifecycle_id) is None
        or not isinstance(source_receipt_sha256, str)
        or SHA256_RE.fullmatch(source_receipt_sha256) is None
    ):
        raise FixtureError("exclusive HTTP prestart source identity differs")
    start = _parse_exclusive_raw_output(raw_start, expected_raw_sha256, indented=True)
    start_resource = _validate_exclusive_http_raw_start(
        start, fixture_id, lifecycle_id, source_binding
    )
    packets = start_resource["packets"]
    waves = validate_exclusive_packet_transcript(
        packets,
        fixture_id,
        lifecycle_id,
        source_binding,
        ("opening", "ready"),
        worker_current=False,
    )
    fixture_base = Path(fixture_base)
    runtime_base = Path(runtime_base)
    fixture_root = fixture_base / fixture_id
    fixture_lock_descriptor = lock_fixture_root(fixture_root)
    try:
        marker, session_directory = _exclusive_prestart_session(
            fixture_root, fixture_base, runtime_base, start, source_binding
        )
        session_lock_descriptor = lock_runtime_session(session_directory)
    except BaseException:
        os.close(fixture_lock_descriptor)
        raise
    try:
        handoff_path = session_directory / HANDOFF_NAME
        require_path(
            handoff_path,
            "node API handoff",
            "file",
            owner=(0, 0),
            mode=0o600,
        )
        current_handoff_raw = read_regular_bytes(
            handoff_path,
            "node API handoff",
            MAX_EXCLUSIVE_RAW_OUTPUT_BYTES,
            owner=(0, 0),
        )
        # require the independently retained bytes to equal the live locked handoff
        if current_handoff_raw != raw_start:
            raise FixtureError("exclusive HTTP prestart live handoff differs")
        journal, journal_sha256 = read_json(
            session_directory / JOURNAL_NAME,
            "node API lifecycle journal",
            maximum_bytes=MAX_EXCLUSIVE_JOURNAL_BYTES,
            owner=(0, 0),
            mode=0o600,
        )
        expected_journal_keys = {
            "contractVersion",
            "exclusiveParentSlices",
            "exclusiveResourceChain",
            "exclusiveResourceV2",
            "exclusiveSourceBinding",
            "fixtureId",
            "fixtureRoot",
            "profile",
            "resources",
            "state",
        }
        # require the exact untouched opening-to-ready journal state
        if (
            set(journal) != expected_journal_keys
            or journal.get("contractVersion") != SESSION_KIND
            or journal.get("fixtureId") != fixture_id
            or journal.get("fixtureRoot") != str(fixture_root)
            or journal.get("profile") != PROFILE_API_WEB
            or journal.get("state") != "running"
            or journal.get("exclusiveResourceV2") is not True
            or journal.get("exclusiveSourceBinding") != source_binding
            or journal.get("exclusiveParentSlices") != start_resource["parentAdmission"]
            or journal.get("exclusiveResourceChain")
            != {
                "lastPacket": packets[1]["packet"],
                "lastPacketSha256": packets[1]["packetSha256"],
            }
            or not isinstance(journal.get("resources"), dict)
            or set(journal["resources"]) != {"api", "network", "postgres", "web"}
        ):
            raise FixtureError("exclusive HTTP prestart live journal differs")
        network_resource = journal["resources"]["network"]
        # bind the exact deterministic network before deriving cleanup authority
        if (
            not isinstance(network_resource, dict)
            or set(network_resource) != {"id", "labels", "name", "role", "state"}
            or network_resource.get("id") != start.get("networkId")
            or network_resource.get("name") != start.get("networkName")
            or network_resource.get("role") != "node-baseline-network"
            or network_resource.get("state") != "created"
            or network_resource.get("labels")
            != fixture_labels(marker, "node-baseline-network")
        ):
            raise FixtureError("exclusive HTTP prestart network identity differs")
        expected_sources = validate_exclusive_source_bundle(journal)
        # retain only the exact staged producer admitted by the raw source binding
        if expected_sources != source_binding["producerSourceSha256s"]:
            raise FixtureError("exclusive HTTP prestart staged source differs")
        producer = exclusive_resources_module(
            expected_sources["native-benchmark-exclusive-parent-resources.py"]
        )
        try:
            active_parent = producer.validate_slice_record(
                start_resource["parentAdmission"]
            )
            slice_record_sha256 = producer.canonical_sha256(active_parent)
            producer.validate_wave_pair(waves[0], waves[1])
        except (RuntimeError, ValueError, OSError) as error:
            raise FixtureError(
                "exclusive HTTP prestart physical source differs"
            ) from error
        # bind both packets to the same current active parent identity
        if active_parent != journal["exclusiveParentSlices"] or any(
            wave.get("sliceRecordSha256") != slice_record_sha256 for wave in waves
        ):
            raise FixtureError("exclusive HTTP prestart active parent differs")
        records = exclusive_container_records(journal, marker, "ready", command)
        ready_bindings = waves[1].get("containers")
        # require the physical producer's exact current API web and database bindings
        if not isinstance(ready_bindings, dict) or set(ready_bindings) != {
            "api",
            "postgres",
            "web",
        }:
            raise FixtureError("exclusive HTTP prestart ready bindings differ")
        current_endpoints = _exclusive_prestart_endpoints(
            records, start, fixture_id, command
        )
        started_times = {}
        process_roles = {}
        container_runtime_identities = {}
        role_fields = {
            "api": ("apiContainerId", "apiContainerName", "serverImageId"),
            "postgres": (
                "postgresContainerId",
                "postgresContainerName",
                "postgresImageId",
            ),
            "web": ("webContainerId", "webContainerName", "webImageId"),
        }
        # inspect every immutable role without retaining the full Docker record
        for role in ("api", "postgres", "web"):
            id_field, name_field, image_field = role_fields[role]
            record = records[role]
            state = record.get("State") if isinstance(record, dict) else None
            if (
                record.get("Id") != start.get(id_field)
                or record.get("Name") != f"/{start.get(name_field)}"
                or record.get("Image") != start.get(image_field)
                or not isinstance(state, dict)
                or state.get("Running") is not True
                or type(state.get("Pid")) is not int
                or state["Pid"] <= 0
            ):
                raise FixtureError(
                    f"exclusive HTTP prestart {role} container identity differs"
                )
            started = _exclusive_observed_timestamp(
                state.get("StartedAt"), f"exclusive HTTP prestart {role}"
            )
            started_times[role] = started
            container_runtime_identities[role] = {
                "containerId": record["Id"],
                "imageId": record["Image"],
                "name": start[name_field],
                "pid": state["Pid"],
                "running": True,
                "startedAt": _exclusive_javascript_timestamp(started),
            }
        try:
            current_wave = producer.capture_wave(
                active_parent, records, "workload", command
            )
            producer.validate_wave_pair(waves[1], current_wave)
            current_wave_sha256 = producer.canonical_sha256(current_wave)
        except (RuntimeError, ValueError, OSError, KeyError) as error:
            raise FixtureError(
                "exclusive HTTP prestart current parent topology differs"
            ) from error
        current_bindings = current_wave.get("containers")
        # retain only the staged producer's fully validated current bindings
        if (
            current_wave.get("phase") != "workload"
            or not isinstance(current_bindings, dict)
            or current_bindings != ready_bindings
        ):
            raise FixtureError(
                "exclusive HTTP prestart current container bindings differ"
            )
        later_records = exclusive_container_records(journal, marker, "ready", command)
        later_endpoints = _exclusive_prestart_endpoints(
            later_records, start, fixture_id, command
        )
        later_runtime_identities = {}
        # bracket the physical observation with the same immutable live processes
        for role in ("api", "postgres", "web"):
            later_record = later_records[role]
            later_state = later_record.get("State", {})
            later_runtime_identities[role] = {
                "containerId": later_record.get("Id"),
                "imageId": later_record.get("Image"),
                "name": later_record.get("Name", "").removeprefix("/"),
                "pid": later_state.get("Pid"),
                "running": later_state.get("Running"),
                "startedAt": _exclusive_javascript_timestamp(
                    _exclusive_observed_timestamp(
                        later_state.get("StartedAt"),
                        f"exclusive HTTP prestart later {role}",
                    )
                ),
            }
        if (
            later_endpoints != current_endpoints
            or later_runtime_identities != container_runtime_identities
        ):
            raise FixtureError("exclusive HTTP prestart live identity drifted")
        # retain only sanitized identities from the validated physical wave
        for role in ("api", "postgres", "web"):
            process_roles[role] = {
                "binding": current_bindings[role],
                **container_runtime_identities[role],
            }
        opening_closed = _exclusive_observed_timestamp(
            waves[0].get("closed", {}).get("utc"),
            "exclusive HTTP prestart opening closed",
        )
        ready_opened = _exclusive_observed_timestamp(
            waves[1].get("opened", {}).get("utc"),
            "exclusive HTTP prestart ready opened",
        )
        ready_closed = _exclusive_observed_timestamp(
            waves[1].get("closed", {}).get("utc"),
            "exclusive HTTP prestart ready closed",
        )
        observation_opened = _exclusive_observed_timestamp(
            current_wave.get("opened", {}).get("utc"),
            "exclusive HTTP prestart observation opened",
        )
        observation_closed = _exclusive_observed_timestamp(
            current_wave.get("closed", {}).get("utc"),
            "exclusive HTTP prestart observation closed",
        )
        handoff_started = _exclusive_raw_timestamp(start["startedAt"])
        # require physical container starts after opening and before ready observation
        if (
            not opening_closed < min(started_times.values())
            or max(started_times.values()) > ready_opened
            or ready_opened > ready_closed
            or ready_closed.replace(microsecond=0) > handoff_started
        ):
            raise FixtureError("exclusive HTTP prestart physical chronology differs")
        lifecycle_started = min(started_times["api"], started_times["web"])
        process_identity = {
            "contractVersion": EXCLUSIVE_PROCESS_IDENTITY_VERSION,
            "fixtureId": fixture_id,
            "lifecycleId": lifecycle_id,
            "prestartObservationSha256": current_wave_sha256,
            "roles": process_roles,
        }
        process_identity_sha256 = exclusive_packet_sha256(process_identity)
        cleanup_identity = {
            field: start[field]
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
        cleanup_identity_sha256 = bytes_sha256(
            json.dumps(cleanup_identity, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        )
        endpoint_prefix = "api" if operation_id.startswith("api.") else "web"
        endpoint_port = 3001 if endpoint_prefix == "api" else 3000
        endpoint_address = ipaddress.ip_address(
            current_endpoints[endpoint_prefix]["ipv4"]
        )
        endpoint_subnet = ipaddress.ip_network(
            current_endpoints[endpoint_prefix]["subnet"]
        )
        # accept only the reviewed private bridge endpoint and fixed service port
        if (
            not _exclusive_private_bridge_ipv4(endpoint_address)
            or not isinstance(endpoint_subnet, ipaddress.IPv4Network)
            or endpoint_address not in endpoint_subnet
            or start.get(f"{endpoint_prefix}InternalPort") != endpoint_port
            or re.fullmatch(r"[0-9a-f]{64}", start.get("networkId", "")) is None
            or re.fullmatch(
                r"[0-9a-f]{64}",
                start.get(f"{endpoint_prefix}InternalNetworkEndpointId", ""),
            )
            is None
        ):
            raise FixtureError("exclusive HTTP prestart endpoint differs")
        completed_at = _exclusive_javascript_timestamp(opening_closed)
        started_at = _exclusive_javascript_timestamp(lifecycle_started)
        ready_at = _exclusive_javascript_timestamp(ready_closed)
        source_binding_sha256 = exclusive_packet_sha256(source_binding)
        prestart_observation = {
            "closedAt": _exclusive_javascript_timestamp(observation_closed),
            "contractVersion": EXCLUSIVE_PRESTART_OBSERVATION_VERSION,
            "openedAt": _exclusive_javascript_timestamp(observation_opened),
            "phase": "workload",
            "sliceRecordSha256": slice_record_sha256,
            "waveSha256": current_wave_sha256,
        }
        prestart_proof = {
            "attemptId": attempt_id,
            "cleanupIdentitySha256": cleanup_identity_sha256,
            "completedAt": completed_at,
            "contractVersion": EXCLUSIVE_PRESTART_PROOF_VERSION,
            "fixtureId": fixture_id,
            "openingPacketSha256": packets[0]["packetSha256"],
            "processIdentitySha256": process_identity_sha256,
            "profile": PROFILE_API_WEB,
            "rawStartSha256": expected_raw_sha256,
            "readyPacketSha256": packets[1]["packetSha256"],
            "sliceRecordSha256": slice_record_sha256,
            "sourceBindingSha256": source_binding_sha256,
            "sourceReceiptSha256": source_receipt_sha256,
            "stratum": stratum,
            "webOrdinaryPagePrefetched": False,
            "webProductionMountsUsed": False,
            "webReadinessPaths": ["/api/v1/health"],
        }
        return {
            "api": {
                "bridgeIpv4": str(endpoint_address),
                "cleanupIdentitySha256": cleanup_identity_sha256,
                "endpointIdSha256": bytes_sha256(
                    start[f"{endpoint_prefix}InternalNetworkEndpointId"].encode("utf-8")
                ),
                "networkIdSha256": bytes_sha256(start["networkId"].encode("utf-8")),
                "port": endpoint_port,
                "processIdentitySha256": process_identity_sha256,
                "readyAt": ready_at,
                "startedAt": started_at,
            },
            "attemptId": attempt_id,
            "authority": {
                "nativeEligible": False,
                "officialTarget": None,
                "promotable": False,
                "reason": "prestart custody is not workload receipt authority",
            },
            "cleanupIdentity": cleanup_identity,
            "containerIdentities": process_identity,
            "contractVersion": EXCLUSIVE_HTTP_PRESTART_RAW_VERSION,
            "custody": {
                "handoffSha256": expected_raw_sha256,
                "journalSha256": journal_sha256,
                "openingPacketSha256": packets[0]["packetSha256"],
                "readyPacketSha256": packets[1]["packetSha256"],
                "sliceRecordSha256": slice_record_sha256,
                "sourceBindingSha256": source_binding_sha256,
            },
            "fixtureId": fixture_id,
            "lifecycleId": lifecycle_id,
            "prestartObservation": prestart_observation,
            "prestartProof": prestart_proof,
            "stratum": stratum,
        }
    finally:
        # release the nested session before its owning fixture namespace
        try:
            os.close(session_lock_descriptor)
        finally:
            os.close(fixture_lock_descriptor)


# capture and durably link one target-side resource packet
def capture_exclusive_packet(journal, marker, phase, journal_path, command=run_command):
    # require explicit resource-mode admission
    if journal.get("exclusiveResourceV2") is not True:
        raise FixtureError("exclusive resource capture was not admitted")
    chain = journal.get("exclusiveResourceChain")
    slice_record = journal.get("exclusiveParentSlices")
    # interrupted startup may not have admitted a parent record yet
    if not isinstance(slice_record, dict) or not isinstance(
        slice_record.get("lifecycleId"), str
    ):
        raise FixtureError("exclusive parent resource capture lacks a lifecycle")
    source_binding = journal.get("exclusiveSourceBinding")
    # tie each packet to the exact source and restored state selected at startup
    if not isinstance(source_binding, dict) or not source_binding:
        raise FixtureError("exclusive resource source binding is unavailable")
    expected = source_binding.get("producerSourceSha256s")
    # require the closed staged producer bundle for every target-side packet
    if (
        not isinstance(expected, dict)
        or set(expected)
        != set(exclusive_source_files(journal.get("exclusiveWorkerCurrent") is True))
        or any(
            not isinstance(value, str) or SHA256_RE.fullmatch(value) is None
            for value in expected.values()
        )
    ):
        raise FixtureError("exclusive resource producer source bundle differs")
    source_binding_sha256 = exclusive_packet_sha256(source_binding)
    previous = None
    previous_sha256 = None
    # rederive exact previous packet integrity before admitting any new observation
    if chain is not None:
        previous, previous_sha256 = validate_exclusive_packet_chain(
            chain,
            marker["fixtureId"],
            slice_record["lifecycleId"],
            source_binding_sha256,
        )
    state = journal.get("state")
    previous_phase = previous["phase"] if previous is not None else None
    transitions = {
        "opening": ("starting", {None}),
        "ready": ("starting", {"opening"}),
        "workload": ("running", {"ready", "workload"}),
        "terminal": ("running", {"ready", "workload"}),
    }
    # admit worker membership changes only in the explicitly selected source profile
    if journal.get("exclusiveWorkerCurrent") is True:
        transitions["worker-running"] = ("running", {"ready", "workload"})
        transitions["post-worker"] = ("running", {"worker-running"})
        transitions["terminal"] = ("running", {"ready", "workload", "post-worker"})
        attempt = journal.get("workerCurrentAttempt", {})
        worker_state = attempt.get("state") if isinstance(attempt, dict) else None
        # bind both worker boundaries to the journaled one-shot lifecycle
        if (
            (phase == "worker-running" and worker_state != "worker-running")
            or (phase == "post-worker" and worker_state != "worker-removed")
            or (phase == "workload" and worker_state is not None)
        ):
            raise FixtureError("exclusive worker resource phase differs")
    # enforce the fixed resource chronology and reject duplicate terminal packets
    if (
        phase not in transitions
        or state != transitions[phase][0]
        or previous_phase not in transitions[phase][1]
    ):
        raise FixtureError("exclusive resource packet phase differs")
    ordinal = previous["ordinal"] + 1 if previous is not None else 0
    # reserve capacity for the terminal capture
    if (
        type(ordinal) is not int
        or ordinal < 0
        or ordinal >= MAX_EXCLUSIVE_WAVES
        or (phase == "workload" and ordinal == MAX_EXCLUSIVE_WAVES - 1)
    ):
        raise FixtureError("exclusive resource packet count exceeds its bound")
    records = exclusive_container_records(journal, marker, phase, command)
    producer = exclusive_resources_module(
        expected.get("native-benchmark-exclusive-parent-resources.py")
    )
    try:
        wave = producer.capture_wave(slice_record, records, phase, command)
        # bind every actual capture dependency to the source bundle frozen at startup
        if (
            not isinstance(wave, dict)
            or not isinstance(wave.get("authority"), dict)
            or wave["authority"].get("physicalCapture") is not True
            or wave.get("phase") != phase
            or wave.get("fixtureId") != marker["fixtureId"]
            or wave.get("lifecycleId") != slice_record["lifecycleId"]
            or wave.get("collectorBindings")
            != {
                "exclusiveCollectorSha256": expected[
                    "native-benchmark-exclusive-parent-resources.py"
                ],
                "ambientPrimitiveSha256": expected[
                    "native-benchmark-service-resources.py"
                ],
                "liveObservationHelperSha256": expected[
                    "native-benchmark-live-observation.py"
                ],
            }
        ):
            raise FixtureError("exclusive resource collector source bundle differs")
        # validate the adjacent raw counter interval before retaining a new packet
        if previous is not None:
            producer.validate_wave_pair(previous["wave"], wave)
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        raise FixtureError(f"exclusive resource capture failed: {error}") from error
    packet = {
        "contractVersion": EXCLUSIVE_PACKET_VERSION,
        "fixtureId": marker["fixtureId"],
        "lifecycleId": slice_record["lifecycleId"],
        "nativeEligible": False,
        "officialTarget": None,
        "ordinal": ordinal,
        "phase": phase,
        "previousPacketSha256": previous_sha256,
        "sourceBindingSha256": source_binding_sha256,
        "wave": wave,
    }
    packet_sha256 = exclusive_packet_sha256(packet)
    next_chain = {
        "lastPacket": packet,
        "lastPacketSha256": packet_sha256,
    }
    # bound the private journal so stop can always load it
    updated = {**journal, "exclusiveResourceChain": next_chain}
    if (
        len((json.dumps(updated, sort_keys=True, indent=2) + "\n").encode("utf-8"))
        > MAX_EXCLUSIVE_JOURNAL_BYTES
    ):
        raise FixtureError("exclusive resource journal exceeds its bound")
    replace_private_json(journal_path, updated)
    journal["exclusiveResourceChain"] = next_chain
    return {"packet": packet, "packetSha256": packet_sha256}


# remove one owned session directory after runtime cleanup
def remove_session_directory(session_directory):
    require_path(
        session_directory,
        "node API session directory",
        "directory",
        owner=(0, 0),
        mode=0o700,
    )
    # reject nested directories and unexpected files
    allowed = {
        JOURNAL_NAME,
        HANDOFF_NAME,
        "weather_api_password",
        "adjustment-candidate-catalog.json",
        "adjustment-capture-epoch.json",
        "weather_ingest_password",
        "worker-current-cassette.mjs",
        "worker-current-cassette.json",
    }
    # refuse every path outside the closed session file set
    if any(
        path.is_dir() or path.name not in allowed
        for path in session_directory.iterdir()
    ):
        raise FixtureError("node API session contents differ; refusing cleanup")
    # remove only the closed session file set
    for path in list(session_directory.iterdir()):
        require_path(path, "node API session file", "file")
        path.unlink()
    session_directory.rmdir()


# start one isolated fixture runtime
def start(args, command=run_command):
    # require root for Docker and credential custody
    if os.geteuid() != 0:
        raise FixtureError("root is required for fixture lifecycle operations")
    fixture_root = Path(args.fixture_root)
    deployment_root = Path(args.deployment_root)
    profile = args.profile
    exclusive_v2 = getattr(args, "exclusive_resource_v2", False)
    worker_current = getattr(args, "exclusive_worker_current", False)
    # accept only the closed API-only or API-plus-web lifecycle profiles
    if profile not in {PROFILE_API_ONLY, PROFILE_API_WEB}:
        raise FixtureError("fixture runtime profile is unsupported")
    # require the full read-only API and web topology for the new resource lane
    if exclusive_v2 and profile != PROFILE_API_WEB:
        raise FixtureError("exclusive resource v2 requires api-web profile")
    # require a separately admitted full isolated worker scenario
    if worker_current and not exclusive_v2:
        raise FixtureError("exclusive worker current requires exclusive resource v2")
    marker, marker_sha256 = validate_marker(fixture_root)
    # never restart a fixture database consumed by a stateful worker operation
    guard = fixture_root / WORKER_RESTORE_GUARD_NAME
    if guard.exists() or guard.is_symlink():
        raise FixtureError(
            "fixture worker state requires a verified full restore before reuse"
        )
    handoff, restore_handoff_sha256 = validate_restore_handoff(
        fixture_root,
        marker,
        marker_sha256,
    )
    credential_directory = validate_credentials(handoff, fixture_root)
    target_device = inspect_volume_set(marker, handoff, command)
    environment, environment_sha256, installed_state = validate_deployment_root(
        deployment_root
    )
    # require the restored PostgreSQL image to equal the installed image
    if handoff["imageRepoDigest"] != environment["POSTGRES_IMAGE"]:
        raise FixtureError(
            "restored PostgreSQL image differs from the installed release"
        )
    postgres_image = inspect_image(environment["POSTGRES_IMAGE"], command)
    server_image = inspect_image(environment["WEATHER_SERVER_IMAGE"], command)
    web_image = None
    web_production_record = None
    # bind the optional web profile to the installed digest-only image
    if profile == PROFILE_API_WEB:
        web_reference = environment.get("WEATHER_WEB_IMAGE")
        # refuse a tag or missing installed web identity
        if (
            not isinstance(web_reference, str)
            or IMAGE_REFERENCE_RE.fullmatch(web_reference) is None
        ):
            raise FixtureError("deployment web image identity is invalid")
        web_image = inspect_image(web_reference, command)
    # bind the restored image config id
    if postgres_image["Id"] != handoff["imageId"]:
        raise FixtureError("restored PostgreSQL image id differs")
    inspect_production_container(
        "weather-postgres-1",
        environment["POSTGRES_IMAGE"],
        postgres_image["Id"],
        command,
    )
    inspect_production_container(
        "weather-api-1",
        environment["WEATHER_SERVER_IMAGE"],
        server_image["Id"],
        command,
    )
    # bind the optional profile to the exact healthy deployed Node web image
    if web_image is not None:
        web_production_record = inspect_production_container(
            "weather-web-1",
            environment["WEATHER_WEB_IMAGE"],
            web_image["Id"],
            command,
        )
    runtime_root = RUNTIME_BASE / f"weather-native-benchmark-{marker['fixtureId']}"
    require_path(
        runtime_root, "fixture runtime root", "directory", owner=(0, 0), mode=0o700
    )
    require_canonical(runtime_root, "fixture runtime root")
    # bind the entire producer bundle before any v2 fixture mutation
    producer_sources = exclusive_source_bundle(worker_current) if exclusive_v2 else None
    session_directory = runtime_root / SESSION_DIRECTORY_NAME
    # refuse to overwrite any prior session evidence
    if session_directory.exists() or session_directory.is_symlink():
        raise FixtureError("node API session already exists")
    network_name = f"weather-native-benchmark-{marker['fixtureId']}-node-api"
    postgres_name = f"weather-native-{marker['fixtureId']}-postgres"
    api_name = f"weather-native-{marker['fixtureId']}-api"
    web_name = f"weather-native-{marker['fixtureId']}-web"
    require_empty_runtime(marker, network_name, command)
    session_directory.mkdir(mode=0o700)
    journal_path = session_directory / JOURNAL_NAME
    journal = {
        "contractVersion": SESSION_KIND,
        "fixtureId": marker["fixtureId"],
        "fixtureRoot": str(fixture_root),
        "profile": profile,
        "resources": {},
        "state": "starting",
    }
    lock_descriptor = None
    # serialize the v2 start against resource sampling and teardown
    if exclusive_v2:
        journal["exclusiveResourceV2"] = True
        # keep the worker source profile explicit and immutable
        if worker_current:
            journal["exclusiveWorkerCurrent"] = True
        journal["exclusiveSourceBinding"] = {
            "markerSha256": marker_sha256,
            "restoreHandoffSha256": restore_handoff_sha256,
            "deploymentEnvironmentSha256": environment_sha256,
            "currentReleaseStateSha256": installed_state["currentRelease"]["sha256"],
            "release": environment["WEATHER_RELEASE"],
            "candidateCatalogSha256": installed_state["candidateCatalog"]["sha256"],
            "captureEpochSha256": installed_state["captureEpoch"]["sha256"],
            "postgresImage": environment["POSTGRES_IMAGE"],
            "postgresImageId": postgres_image["Id"],
            "serverImage": environment["WEATHER_SERVER_IMAGE"],
            "serverImageId": server_image["Id"],
            "webImage": environment["WEATHER_WEB_IMAGE"],
            "webImageId": web_image["Id"],
            "producerSourceSha256s": producer_sources,
        }
        lock_descriptor = lock_runtime_session(session_directory)
    try:
        write_private_json(journal_path, journal)
    except BaseException:
        # release the session lock if initial custody could not be established
        if lock_descriptor is not None:
            os.close(lock_descriptor)
        raise
    try:
        slice_record = None
        exclusive_packets = []
        parent_module = None
        # establish the fresh app and database parents before any child creation
        if exclusive_v2:
            parent_module = exclusive_parent_module(
                producer_sources["native-benchmark-exclusive-parent-slices.py"]
            )
            slice_record = parent_module.open_slices(
                marker["fixtureId"],
                journal,
                # persist each planned and created slice before further mutation
                lambda: replace_private_json(journal_path, journal),
                command,
            )
            exclusive_packets.append(
                capture_exclusive_packet(
                    journal, marker, "opening", journal_path, command
                )
            )
        api_secret = session_directory / "weather_api_password"
        catalog = session_directory / "adjustment-candidate-catalog.json"
        capture = session_directory / "adjustment-capture-epoch.json"
        write_snapshot(
            api_secret,
            read_regular_bytes(
                credential_directory / "weather_api_password",
                "fixture API credential",
                1024,
                owner=(999, 999),
            ),
            10002,
            10002,
        )
        write_snapshot(
            catalog, installed_state["candidateCatalog"]["bytes"], 10002, 10002
        )
        write_snapshot(capture, installed_state["captureEpoch"]["bytes"], 10002, 10002)
        journal["resources"]["network"] = {
            "labels": fixture_labels(marker, "node-baseline-network"),
            "name": network_name,
            "role": "node-baseline-network",
            "state": "planned",
        }
        replace_private_json(journal_path, journal)
        network_result = command(
            [
                DOCKER,
                "network",
                "create",
                "--driver",
                "bridge",
                "--internal",
                "--label",
                f"weather.native-benchmark.fixture-id={marker['fixtureId']}",
                "--label",
                f"weather.native-benchmark.kind={KIND}",
                "--label",
                "weather.native-benchmark.role=node-baseline-network",
                network_name,
            ],
            timeout=60,
        )
        network_id = network_result.stdout.decode("ascii", errors="strict").strip()
        journal["resources"]["network"] = {
            "id": network_id,
            "labels": fixture_labels(marker, "node-baseline-network"),
            "name": network_name,
            "role": "node-baseline-network",
            "state": "created",
        }
        replace_private_json(journal_path, journal)
        inspect_network(network_id, network_name, marker["fixtureId"], command)
        journal["resources"]["postgres"] = {
            "imageId": postgres_image["Id"],
            "labels": fixture_labels(marker, "node-baseline-postgres"),
            "name": postgres_name,
            "role": "node-baseline-postgres",
            "state": "planned",
        }
        replace_private_json(journal_path, journal)
        postgres_result = command(
            exclusive_create_command(
                build_postgres_command(
                    marker,
                    handoff,
                    environment["POSTGRES_IMAGE"],
                    network_name,
                    postgres_name,
                ),
                slice_record,
                "database",
            ),
            timeout=120,
        )
        postgres_id = postgres_result.stdout.decode("ascii", errors="strict").strip()
        journal["resources"]["postgres"] = {
            "id": postgres_id,
            "imageId": postgres_image["Id"],
            "labels": fixture_labels(marker, "node-baseline-postgres"),
            "name": postgres_name,
            "role": "node-baseline-postgres",
            "state": "created",
        }
        replace_private_json(journal_path, journal)
        postgres_record = inspect_container(
            postgres_id,
            postgres_name,
            marker,
            postgres_image["Id"],
            "node-baseline-postgres",
            command,
        )
        validate_postgres_container(
            postgres_record, network_name, handoff["volumeName"]
        )
        # require Docker to retain the exact admitted database parent
        if parent_module is not None:
            parent_module.require_parent(slice_record, "database", postgres_record)
        command([DOCKER, "start", postgres_id], timeout=120)
        wait_postgres(postgres_id, args.ready_timeout_seconds, command)
        journal["resources"]["api"] = {
            "imageId": server_image["Id"],
            "labels": fixture_labels(marker, "node-baseline-api"),
            "name": api_name,
            "role": "node-baseline-api",
            "state": "planned",
        }
        replace_private_json(journal_path, journal)
        api_result = command(
            exclusive_create_command(
                build_api_command(
                    marker,
                    handoff,
                    environment,
                    environment["WEATHER_SERVER_IMAGE"],
                    network_name,
                    api_name,
                    args.listen_port,
                    api_secret,
                    catalog,
                    capture,
                ),
                slice_record,
                "application",
            ),
            timeout=120,
        )
        api_id = api_result.stdout.decode("ascii", errors="strict").strip()
        journal["resources"]["api"] = {
            "id": api_id,
            "imageId": server_image["Id"],
            "labels": fixture_labels(marker, "node-baseline-api"),
            "name": api_name,
            "role": "node-baseline-api",
            "state": "created",
        }
        replace_private_json(journal_path, journal)
        api_record = inspect_container(
            api_id,
            api_name,
            marker,
            server_image["Id"],
            "node-baseline-api",
            command,
        )
        validate_api_container(
            api_record,
            network_name,
            args.listen_port,
            api_secret,
            catalog,
            capture,
        )
        # require Docker to retain the exact admitted application parent
        if parent_module is not None:
            parent_module.require_parent(slice_record, "application", api_record)
        command([DOCKER, "start", api_id], timeout=120)
        wait_api(api_id, args.ready_timeout_seconds, command)
        internal_endpoint = inspect_api_internal_endpoint(
            api_id,
            api_name,
            postgres_id,
            postgres_name,
            marker,
            server_image["Id"],
            network_id,
            network_name,
            command,
        )
        internal_health = probe_internal_api_from_host(internal_endpoint["ipv4"])
        web_endpoint = None
        web_health = None
        web_id = None
        # add the optional credential-free web edge only after API readiness
        if web_image is not None:
            web_command = build_web_command(
                marker,
                environment,
                environment["WEATHER_WEB_IMAGE"],
                network_name,
                web_name,
            )
            validate_web_launch_identity(
                web_image,
                web_production_record,
                web_command,
                environment["WEATHER_WEB_IMAGE"],
            )
            journal["resources"]["web"] = {
                "imageId": web_image["Id"],
                "labels": fixture_labels(marker, "node-baseline-web"),
                "name": web_name,
                "role": "node-baseline-web",
                "state": "planned",
            }
            replace_private_json(journal_path, journal)
            web_result = command(
                exclusive_create_command(web_command, slice_record, "application"),
                timeout=120,
            )
            web_id = web_result.stdout.decode("ascii", errors="strict").strip()
            journal["resources"]["web"] = {
                "id": web_id,
                "imageId": web_image["Id"],
                "labels": fixture_labels(marker, "node-baseline-web"),
                "name": web_name,
                "role": "node-baseline-web",
                "state": "created",
            }
            replace_private_json(journal_path, journal)
            web_record = inspect_container(
                web_id,
                web_name,
                marker,
                web_image["Id"],
                "node-baseline-web",
                command,
            )
            validate_web_container(web_record, network_name, environment)
            # bind the web edge to the same exclusive application parent
            if parent_module is not None:
                parent_module.require_parent(slice_record, "application", web_record)
            command([DOCKER, "start", web_id], timeout=120)
            web_endpoint = inspect_web_internal_endpoint(
                web_id,
                web_name,
                web_image["Id"],
                api_id,
                api_name,
                server_image["Id"],
                postgres_id,
                postgres_name,
                marker,
                network_id,
                network_name,
                command,
            )
            web_health = wait_internal_web_from_host(
                web_endpoint["ipv4"],
                args.ready_timeout_seconds,
            )
        # recheck the selected installed release and state after startup
        if (
            os.readlink(installed_state["activeEnvironment"]["path"])
            != installed_state["activeEnvironment"]["target"]
            or installed_state["activeEnvironment"]["path"].resolve(strict=True)
            != deployment_root
            / "deploy"
            / "releases"
            / f"{environment['WEATHER_RELEASE']}.env"
            or bytes_sha256(
                read_regular_bytes(
                    installed_state["currentRelease"]["path"],
                    "current release state",
                    256,
                    owner=(0, 0),
                )
            )
            != installed_state["currentRelease"]["sha256"]
            or bytes_sha256(
                read_regular_bytes(
                    deployment_root
                    / "deploy"
                    / "releases"
                    / f"{environment['WEATHER_RELEASE']}.env",
                    "deployment environment",
                    65536,
                    owner=(0, 0),
                )
            )
            != environment_sha256
            or bytes_sha256(
                read_regular_bytes(
                    installed_state["candidateCatalog"]["path"],
                    "installed candidate catalog",
                    1024 * 1024,
                    owner=(0, 0),
                )
            )
            != installed_state["candidateCatalog"]["sha256"]
            or bytes_sha256(
                read_regular_bytes(
                    installed_state["captureEpoch"]["path"],
                    "installed capture epoch",
                    1024 * 1024,
                    owner=(0, 0),
                )
            )
            != installed_state["captureEpoch"]["sha256"]
        ):
            raise FixtureError("installed release changed during fixture startup")
        # retain a fresh ready wave after all exact roles and installed bytes are confirmed
        if exclusive_v2:
            exclusive_packets.append(
                capture_exclusive_packet(
                    journal, marker, "ready", journal_path, command
                )
            )
        handoff_output = {
            "contractVersion": SESSION_KIND,
            "fixtureId": marker["fixtureId"],
            "fixtureRoot": str(fixture_root),
            "profile": profile,
            "volumeName": handoff["volumeName"],
            "volumeDevice": str(target_device),
            "restoreHandoffSha256": restore_handoff_sha256,
            "deploymentRoot": str(deployment_root),
            "currentReleaseStateSha256": installed_state["currentRelease"]["sha256"],
            "deploymentEnvironmentSha256": environment_sha256,
            "activeEnvironmentTarget": installed_state["activeEnvironment"]["target"],
            "release": environment["WEATHER_RELEASE"],
            "postgresImage": environment["POSTGRES_IMAGE"],
            "postgresImageId": postgres_image["Id"],
            "serverImage": environment["WEATHER_SERVER_IMAGE"],
            "serverImageId": server_image["Id"],
            "candidateCatalogSha256": installed_state["candidateCatalog"]["sha256"],
            "captureEpochSha256": installed_state["captureEpoch"]["sha256"],
            "hostLoopbackOrigin": f"http://127.0.0.1:{args.listen_port}",
            "hostLoopbackPublicationVerified": False,
            "networkId": network_id,
            "networkName": network_name,
            "postgresContainerId": postgres_id,
            "postgresContainerName": postgres_name,
            "apiContainerId": api_id,
            "apiContainerName": api_name,
            "apiInternalHostHealth": internal_health,
            "apiInternalIPv4": internal_endpoint["ipv4"],
            "apiInternalNetworkEndpointId": internal_endpoint["endpointId"],
            "apiInternalOrigin": (
                f"http://{internal_endpoint['ipv4']}:{internal_endpoint['port']}"
            ),
            "apiInternalPort": internal_endpoint["port"],
            "apiInternalSubnet": internal_endpoint["subnet"],
            "maintenanceListenerConfigured": False,
            "migrationExecuted": False,
            "workerExecuted": False,
            "startedAt": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        # expose optional web evidence only when that profile was admitted
        if (
            web_image is not None
            and web_endpoint is not None
            and web_health is not None
        ):
            handoff_output.update(
                {
                    "webContainerId": web_id,
                    "webContainerName": web_name,
                    "webImage": environment["WEATHER_WEB_IMAGE"],
                    "webImageId": web_image["Id"],
                    "webInternalHostHealth": web_health,
                    "webInternalIPv4": web_endpoint["ipv4"],
                    "webInternalNetworkEndpointId": web_endpoint["endpointId"],
                    "webInternalOrigin": (
                        f"http://{web_endpoint['ipv4']}:{web_endpoint['port']}"
                    ),
                    "webInternalPort": web_endpoint["port"],
                    "webInternalSubnet": web_endpoint["subnet"],
                    "webMapProviderAvailable": False,
                    "webMapProviderStatus": "unavailable-no-credentials-or-egress",
                    "webOrdinaryPagePrefetched": False,
                    "webProductionMountsUsed": False,
                    "webReadinessPaths": ["/api/v1/health"],
                }
            )
        # retain the complete opening and pre-traffic packets without promoting eligibility
        if exclusive_v2:
            handoff_output["exclusiveResourceV2"] = {
                "lifecycleId": slice_record["lifecycleId"],
                "nativeEligible": False,
                "officialTarget": None,
                "parentAdmission": slice_record,
                "packets": exclusive_packets,
                "sourceBinding": journal["exclusiveSourceBinding"],
                "workerIncluded": False,
            }
            # identify the separately admitted one-shot worker profile
            if worker_current:
                handoff_output["exclusiveResourceV2"]["workerCurrentAdmitted"] = True
        write_private_json(session_directory / HANDOFF_NAME, handoff_output)
        journal["state"] = "running"
        replace_private_json(journal_path, journal)
        print(json.dumps(handoff_output, sort_keys=True, indent=2), flush=True)
        return 0
    except BaseException as error:
        cleanup_errors = cleanup_exclusive_runtime(
            journal, marker, journal_path, command
        )
        # remove the session only after complete resource cleanup
        if not cleanup_errors:
            journal["resources"] = {}
            journal["state"] = "cleanup-complete"
            replace_private_json(journal_path, journal)
            remove_session_directory(session_directory)
        detail = f"{error}"
        # retain exact cleanup failures
        if cleanup_errors:
            detail += f"; cleanupErrors={cleanup_errors}"
        raise FixtureError(detail) from error
    finally:
        # keep the v2 directory locked through readiness or exact failure cleanup
        if lock_descriptor is not None:
            os.close(lock_descriptor)


# locate the exact owned runtime session for sampling or teardown
def locate_runtime_session(args):
    # require root for exact lifecycle custody
    if os.geteuid() != 0:
        raise FixtureError("root is required for fixture lifecycle operations")
    fixture_root = Path(args.fixture_root)
    marker, _ = validate_marker(fixture_root)
    runtime_root = RUNTIME_BASE / f"weather-native-benchmark-{marker['fixtureId']}"
    require_path(
        runtime_root, "fixture runtime root", "directory", owner=(0, 0), mode=0o700
    )
    session_directory = runtime_root / SESSION_DIRECTORY_NAME
    require_path(
        session_directory,
        "node API session directory",
        "directory",
        owner=(0, 0),
        mode=0o700,
    )
    return fixture_root, marker, session_directory


# read the bounded private journal under the session lock
def read_runtime_journal(fixture_root, marker, session_directory):
    journal_path = session_directory / JOURNAL_NAME
    journal, _ = read_json(
        journal_path,
        "node API lifecycle journal",
        maximum_bytes=MAX_EXCLUSIVE_JOURNAL_BYTES,
        owner=(0, 0),
        mode=0o600,
    )
    # bind the journal to this exact fixture
    if (
        journal.get("contractVersion") != SESSION_KIND
        or journal.get("fixtureId") != marker["fixtureId"]
        or journal.get("fixtureRoot") != str(fixture_root)
        or not isinstance(journal.get("resources"), dict)
    ):
        raise FixtureError("node API lifecycle journal identity differs")
    return journal_path, journal


# re-admit the exact running disposable fixture before any worker state change
def admit_worker_current(fixture_root, marker, session_directory, journal, command):
    _, marker_sha256 = validate_marker(fixture_root)
    restore, restore_sha256 = validate_restore_handoff(
        fixture_root, marker, marker_sha256
    )
    credentials = validate_credentials(restore, fixture_root)
    handoff, _ = read_json(
        session_directory / HANDOFF_NAME,
        "node API handoff",
        maximum_bytes=MAX_EXCLUSIVE_JOURNAL_BYTES,
        owner=(0, 0),
        mode=0o600,
    )
    binding = journal["exclusiveSourceBinding"]
    evidence = handoff.get("exclusiveResourceV2", {})
    # require the same admitted source, fixture, and current runtime identity
    if (
        handoff.get("contractVersion") != SESSION_KIND
        or handoff.get("fixtureId") != marker["fixtureId"]
        or handoff.get("fixtureRoot") != str(fixture_root)
        or handoff.get("profile") != PROFILE_API_WEB
        or evidence.get("workerCurrentAdmitted") is not True
        or evidence.get("sourceBinding") != binding
        or evidence.get("parentAdmission") != journal["exclusiveParentSlices"]
        or binding.get("markerSha256") != marker_sha256
        or binding.get("restoreHandoffSha256") != restore_sha256
        or handoff.get("restoreHandoffSha256") != restore_sha256
        or handoff.get("volumeName") != restore["volumeName"]
    ):
        raise FixtureError("exclusive worker fixture handoff changed")
    packets = evidence.get("packets")
    # bind the original fresh-parent and ready observations to the retained journal
    if not isinstance(packets, list) or len(packets) != 2:
        raise FixtureError("exclusive worker opening and ready packet custody differs")
    lifecycle_id = journal["exclusiveParentSlices"]["lifecycleId"]
    waves = validate_exclusive_packet_transcript(
        packets,
        marker["fixtureId"],
        lifecycle_id,
        binding,
        ("opening", "ready"),
        worker_current=True,
    )
    # require the admitted prefix to end at the exact retained journal packet
    if journal["exclusiveResourceChain"] != {
        "lastPacket": packets[1]["packet"],
        "lastPacketSha256": packets[1]["packetSha256"],
    }:
        raise FixtureError("exclusive worker original resource packet chain differs")
    # independently replay the fresh-to-ready raw counter transition before any DB mutation
    producer = exclusive_resources_module(
        binding["producerSourceSha256s"][
            "native-benchmark-exclusive-parent-resources.py"
        ]
    )
    producer.validate_wave_pair(*waves)
    deployment_root = Path(handoff["deploymentRoot"])
    environment, environment_sha256, installed = validate_deployment_root(
        deployment_root
    )
    # bind the still-installed release and exact mounted source configuration
    if (
        binding.get("release") != environment["WEATHER_RELEASE"]
        or binding.get("deploymentEnvironmentSha256") != environment_sha256
        or binding.get("currentReleaseStateSha256")
        != installed["currentRelease"]["sha256"]
        or binding.get("candidateCatalogSha256")
        != installed["candidateCatalog"]["sha256"]
        or binding.get("captureEpochSha256") != installed["captureEpoch"]["sha256"]
        or binding.get("serverImage") != environment["WEATHER_SERVER_IMAGE"]
        or binding.get("postgresImage") != environment["POSTGRES_IMAGE"]
        or binding.get("webImage") != environment["WEATHER_WEB_IMAGE"]
    ):
        raise FixtureError("exclusive worker installed source changed")
    # the worker reuses only unchanged fixture-local source metadata snapshots
    for filename, digest_key in (
        ("adjustment-candidate-catalog.json", "candidateCatalogSha256"),
        ("adjustment-capture-epoch.json", "captureEpochSha256"),
    ):
        if (
            bytes_sha256(
                read_regular_bytes(
                    session_directory / filename,
                    "fixture installed state snapshot",
                    1024 * 1024,
                    owner=(10002, 10002),
                )
            )
            != binding[digest_key]
        ):
            raise FixtureError("exclusive worker fixture source snapshot changed")
    image = inspect_image(binding["serverImage"], command)
    production_worker = inspect_production_container(
        "weather-worker-1", binding["serverImage"], image["Id"], command
    )
    # preserve the exact installed Node worker entrypoint
    if (
        image["Id"] != binding["serverImageId"]
        or production_worker.get("Config", {}).get("Cmd")
        != ["node", "apps/worker/dist/worker.js"]
        or production_worker.get("Config", {}).get("Entrypoint")
        != image.get("Config", {}).get("Entrypoint")
    ):
        raise FixtureError("exclusive worker installed command differs")
    records = exclusive_container_records(journal, marker, "ready", command)
    network = journal["resources"].get("network", {})
    if (
        network.get("state") != "created"
        or network.get("name") != handoff.get("networkName")
        or network.get("id") != handoff.get("networkId")
        or records["postgres"]["Id"] != handoff.get("postgresContainerId")
        or records["api"]["Id"] != handoff.get("apiContainerId")
        or records["web"]["Id"] != handoff.get("webContainerId")
        or records["postgres"]["Image"] != binding["postgresImageId"]
    ):
        raise FixtureError("exclusive worker runtime identity changed")
    validate_postgres_container(
        records["postgres"], network["name"], restore["volumeName"]
    )
    # reprove the exact isolated internal network before admitting any new child
    network_record = inspect_network(
        network["id"], network["name"], marker["fixtureId"], command
    )
    return {
        "binding": binding,
        "credentials": credentials,
        "environment": environment,
        "image": image,
        "network": network,
        "networkRecord": network_record,
        "records": records,
        "restore": restore,
        "restoreSha256": restore_sha256,
        "openingReadyPackets": packets,
    }


# create a disposable worker replay guard before the first checkpoint mutation
def require_worker_restore(fixture_root, marker, journal, admitted):
    path = fixture_root / WORKER_RESTORE_GUARD_NAME
    guard = {
        "contractVersion": "weather-native-worker-current-restore-required/v1",
        "fixtureId": marker["fixtureId"],
        "fixtureRoot": str(fixture_root),
        "lifecycleId": journal["exclusiveParentSlices"]["lifecycleId"],
        "restoreHandoffSha256": admitted["restoreSha256"],
        "volumeName": admitted["restore"]["volumeName"],
        "createdAt": utc_now().isoformat(),
        "nativeEligible": False,
        "officialTarget": None,
    }
    # create once and never clear it from a benchmark action
    write_private_json(path, guard)
    return guard


# create one exact journaled worker or cassette container without starting it
def create_worker_child(
    journal, marker, suffix, spec, image, worker_module, journal_path, command
):
    resources = journal["resources"]
    # forbid replacing any prior or uncertain child
    if suffix in resources:
        raise FixtureError("exclusive worker child already entered")
    planned = {
        "imageId": image["Id"],
        "labels": spec["labels"],
        "name": spec["name"],
        "role": spec["role"],
        "state": "planned",
    }
    resources[suffix] = planned
    replace_private_json(journal_path, journal)
    result = command(spec["argv"], timeout=120)
    container_id = result.stdout.decode("ascii", errors="strict").strip()
    # require a returned immutable id before any child startup
    if re.fullmatch(r"[0-9a-f]{64}", container_id) is None:
        raise FixtureError("exclusive worker child create identity differs")
    resources[suffix] = {**planned, "id": container_id, "state": "created"}
    replace_private_json(journal_path, journal)
    record = inspect_container(
        container_id, spec["name"], marker, image["Id"], spec["role"], command
    )
    worker_module.validate_container(
        spec,
        record,
        image,
        types.SimpleNamespace(validate_host_constraints=validate_host_constraints),
    )
    return container_id


# re-inspect one exact current child before a controller action
def inspect_worker_child(journal, marker, suffix, command):
    resource = journal["resources"].get(suffix)
    # require a normally created resource with exact durable ownership
    if not isinstance(resource, dict) or resource.get("state") != "created":
        raise FixtureError("exclusive worker child identity is unavailable")
    return inspect_container(
        resource["id"],
        resource["name"],
        marker,
        resource["imageId"],
        resource["role"],
        command,
    )


# read a bounded complete cassette log prefix with no error stream
def cassette_transcript(journal, marker, config, worker_module, command):
    record = inspect_worker_child(journal, marker, "cassette", command)
    result = command([DOCKER, "logs", "--tail", "10", record["Id"]], timeout=10)
    # the strict harness writes only structured stdout events
    if result.stderr:
        raise FixtureError("exclusive cassette emitted an unexpected error stream")
    return worker_module.parse_cassette_transcript(result.stdout, config), record


# bind every child command to one absolute operation deadline
def deadline_bound_command(command, deadline, label):
    # cap every child process by the remaining admitted operation time
    def bounded_command(argv, timeout=60, **kwargs):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise FixtureError(f"{label} deadline expired")
        return command(argv, timeout=min(timeout, remaining), **kwargs)

    return bounded_command


# wait for one exact cassette prefix without generating probe traffic
def wait_cassette_prefix(
    journal, marker, config, worker_module, count, deadline, command
):
    previous = []
    bounded_command = deadline_bound_command(
        command, deadline, "exclusive cassette event"
    )
    while time.monotonic() < deadline:
        transcript, record = cassette_transcript(
            journal, marker, config, worker_module, bounded_command
        )
        events = transcript["events"]
        # reject reordered or changed observations rather than retrying the request
        if events[: len(previous)] != previous or len(events) > count:
            raise FixtureError("exclusive cassette transcript advanced unexpectedly")
        if len(events) == count:
            return transcript
        previous = events
        # stop immediately if the harness or admitted worker terminated before completion
        if record.get("State", {}).get("Running") is not True:
            raise FixtureError("exclusive cassette exited before its expected event")
        if count == 2:
            worker_record = inspect_worker_child(
                journal, marker, "worker", bounded_command
            )
            if worker_record.get("State", {}).get("Running") is not True:
                raise FixtureError(
                    "exclusive worker exited before accepting its request"
                )
        time.sleep(0.05)
    raise FixtureError("exclusive cassette event deadline expired")


# verify the actual one-shot process completed without restarting it
def wait_worker_exit(journal, marker, suffix, deadline, command):
    bounded_command = deadline_bound_command(
        command, deadline, "exclusive worker process"
    )
    record = inspect_worker_child(journal, marker, suffix, bounded_command)
    remaining = deadline - time.monotonic()
    # never extend the fixed measured attempt deadline
    if remaining <= 0:
        raise FixtureError("exclusive worker process deadline expired")
    outcome = bounded_command([DOCKER, "wait", record["Id"]], timeout=remaining)
    stopped = inspect_worker_child(journal, marker, suffix, bounded_command)
    state = stopped.get("State", {})
    # bind the process exit to the exact immutable owned container
    if (
        outcome.stdout != b"0\n"
        or state.get("Running") is not False
        or type(state.get("ExitCode")) is not int
        or state["ExitCode"] != 0
        or state.get("OOMKilled") is not False
        or state.get("Error") != ""
        or not isinstance(state.get("FinishedAt"), str)
    ):
        raise FixtureError("exclusive worker process did not complete successfully")
    return {
        "containerId": stopped["Id"],
        "exitCode": 0,
        "finishedAt": state["FinishedAt"],
        "oomKilled": False,
        "startedAt": state.get("StartedAt"),
    }


# enforce the same bounded database due-set horizon at the actual launch edge
def require_worker_launch_deadline(prestate, launch, now):
    value = launch.get("launchNotAfter") if isinstance(launch, dict) else None
    # reject missing or drifting launch authority rather than interpreting a different clock
    if (
        not isinstance(value, str)
        or re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z", value
        )
        is None
        or prestate.get("launchNotAfter") != value
    ):
        raise FixtureError("exclusive worker staged launch deadline differs")
    deadline = datetime.fromisoformat(value.replace("Z", "+00:00"))
    # fail before starting the worker if the staged due-source horizon expired
    if (deadline - now).total_seconds() < MIN_WORKER_LAUNCH_LEAD_SECONDS:
        raise FixtureError(
            "exclusive worker staged launch deadline expired or too near"
        )


# execute the first exact stateful worker scenario under one admitted session lock
def run_worker_current(
    fixture_root, marker, session_directory, journal_path, journal, command
):
    # only the explicitly prepared worker topology can enter this one-shot operation
    if (
        journal.get("exclusiveResourceV2") is not True
        or journal.get("exclusiveWorkerCurrent") is not True
        or journal.get("state") != "running"
        or "workerCurrentAttempt" in journal
        or journal.get("exclusiveResourceChain", {}).get("lastPacket", {}).get("phase")
        != "ready"
    ):
        raise FixtureError("exclusive worker current scenario was not admitted")
    bundle = validate_exclusive_source_bundle(journal)
    # validate the exact retained ready packet before any stateful operation enters
    validate_exclusive_packet_chain(
        journal["exclusiveResourceChain"],
        marker["fixtureId"],
        journal["exclusiveParentSlices"]["lifecycleId"],
        exclusive_packet_sha256(journal["exclusiveSourceBinding"]),
    )
    worker_module = exclusive_helper(
        "native-benchmark-exclusive-worker-current.py",
        "native_benchmark_exclusive_worker_current",
        bundle["native-benchmark-exclusive-worker-current.py"],
    )
    db_module = exclusive_helper(
        "native-benchmark-worker-current-db.py",
        "native_benchmark_worker_current_db",
        bundle["native-benchmark-worker-current-db.py"],
    )
    admitted = admit_worker_current(
        fixture_root, marker, session_directory, journal, command
    )
    worker_module.validate_retained_node_binding(admitted["binding"])
    persistent_ids = [record["Id"] for record in admitted["records"].values()]
    worker_module.validate_network_members(admitted["networkRecord"], persistent_ids)
    # prove every existing fixture role has only the admitted internal network
    for record in admitted["records"].values():
        worker_module.validate_network_attachment(
            record, admitted["network"]["name"], admitted["network"]["id"]
        )
    slice_record = journal["exclusiveParentSlices"]
    instance = f"native-current-{slice_record['token']}"
    fixture_id = marker["fixtureId"]
    database_name = admitted["restore"]["databaseName"]
    network = admitted["network"]
    image = admitted["image"]
    # retain a create-once replay barrier before any stateful operation can enter
    guard = require_worker_restore(fixture_root, marker, journal, admitted)
    attempt = {
        "contractVersion": "weather-native-worker-current-attempt/v1",
        "scenario": worker_module.SCENARIO,
        "state": "entered",
        "workerInstance": instance,
        "restoreGuardSha256": exclusive_packet_sha256(guard),
        "enteredAt": utc_now().isoformat(),
    }
    journal["workerCurrentAttempt"] = attempt
    receipt = {
        "contractVersion": "weather-native-worker-current-operation/v1",
        "fixtureId": fixture_id,
        "lifecycleId": slice_record["lifecycleId"],
        "nativeEligible": False,
        "officialTarget": None,
        "scenario": worker_module.SCENARIO,
        "restoreRequired": True,
        "restoreGuard": guard,
        "sourceBindingSha256": exclusive_packet_sha256(admitted["binding"]),
        "workerInstance": instance,
        "status": "entered-incomplete",
        "prestate": None,
        "cassetteTranscript": None,
        "workerRunningPacket": None,
        "postWorkerPacket": None,
        "terminalPacket": None,
        "workerExit": None,
        "cassetteExit": None,
        "databaseVerification": None,
        "launchVerification": None,
        "resourceSequence": None,
        "instrumentedElapsedNanoseconds": None,
        "error": None,
        "cleanupErrors": None,
        "failureCassetteEvidence": None,
    }
    config = None
    try:
        replace_private_json(journal_path, journal)
        # stage only the admitted disposable checkpoint state before any worker is launched
        prestate = db_module.prepare_current_scenario(
            admitted["records"]["postgres"],
            fixture_id,
            database_name,
            instance,
            command,
        )
        receipt["prestate"] = prestate
        attempt["prestateSha256"] = prestate["prestateSha256"]
        attempt["state"] = "prestate-staged"
        replace_private_json(journal_path, journal)
        config = {
            "contractVersion": worker_module.CASSETTE_CONFIG_CONTRACT,
            "fixtureId": fixture_id,
            "lifecycleId": slice_record["lifecycleId"],
            "sourceId": prestate["sourceId"],
            "latitude": prestate["latitude"],
            "longitude": prestate["longitude"],
            "timezone": prestate["timezone"],
            "validAt": prestate["validAt"],
        }
        cassette_source = read_exclusive_source(
            "native-benchmark-open-meteo-current-cassette.mjs"
        )
        if (
            bytes_sha256(cassette_source)
            != bundle["native-benchmark-open-meteo-current-cassette.mjs"]
        ):
            raise FixtureError("exclusive cassette source changed")
        write_snapshot(
            session_directory / "worker-current-cassette.mjs",
            cassette_source,
            10002,
            10002,
        )
        write_snapshot(
            session_directory / "worker-current-cassette.json",
            worker_module.canonical_bytes(config),
            10002,
            10002,
        )
        write_snapshot(
            session_directory / "weather_ingest_password",
            read_regular_bytes(
                admitted["credentials"] / "weather_ingest_password",
                "fixture ingestion credential",
                1024,
                owner=(999, 999),
            ),
            10002,
            10002,
        )
        cassette_spec = worker_module.build_cassette_spec(
            fixture_id,
            network["name"],
            admitted["binding"]["serverImage"],
            session_directory,
        )
        cassette_id = create_worker_child(
            journal,
            marker,
            "cassette",
            cassette_spec,
            image,
            worker_module,
            journal_path,
            command,
        )
        command([DOCKER, "start", cassette_id], timeout=120)
        ready = wait_cassette_prefix(
            journal, marker, config, worker_module, 1, time.monotonic() + 30, command
        )
        receipt["cassetteTranscript"] = ready
        worker_module.validate_network_attachment(
            inspect_worker_child(journal, marker, "cassette", command),
            network["name"],
            network["id"],
        )
        worker_module.validate_network_members(
            inspect_network(network["id"], network["name"], fixture_id, command),
            [*persistent_ids, cassette_id],
        )
        worker_spec = worker_module.build_worker_spec(
            fixture_id,
            network["name"],
            admitted["binding"]["serverImage"],
            slice_record["parents"]["application"]["unit"],
            session_directory,
            database_name,
            instance,
            admitted["environment"],
        )
        worker_id = create_worker_child(
            journal,
            marker,
            "worker",
            worker_spec,
            image,
            worker_module,
            journal_path,
            command,
        )
        # bind the measured worker to the exact exclusive application parent before start
        exclusive_parent_module(
            bundle["native-benchmark-exclusive-parent-slices.py"]
        ).require_parent(
            slice_record,
            "application",
            inspect_worker_child(journal, marker, "worker", command),
        )
        attempt["state"] = "worker-starting"
        replace_private_json(journal_path, journal)
        # recheck the real due-source set and window immediately before process launch
        launch = db_module.validate_launch_current_scenario(
            admitted["records"]["postgres"],
            fixture_id,
            database_name,
            prestate,
            instance,
            command,
        )
        receipt["launchVerification"] = launch
        attempt["launchVerificationSha256"] = exclusive_packet_sha256(launch)
        replace_private_json(journal_path, journal)
        require_worker_launch_deadline(prestate, launch, utc_now())
        started = time.monotonic_ns()
        deadline = time.monotonic() + 150
        command([DOCKER, "start", worker_id], timeout=10)
        held = wait_cassette_prefix(
            journal, marker, config, worker_module, 2, deadline, command
        )
        # retain the same ready prefix and exact single accepted request
        if held["events"][:1] != ready["events"]:
            raise FixtureError("exclusive cassette ready transcript changed")
        receipt["cassetteTranscript"] = held
        # leave a bounded margin inside the cassette's fixed five-second hold
        held_command = deadline_bound_command(
            command,
            min(deadline, time.monotonic() + WORKER_HELD_OBSERVATION_SECONDS),
            "exclusive worker held observation",
        )
        # verify both live children are confined before observing or releasing the response
        for suffix in ("worker", "cassette"):
            worker_module.validate_network_attachment(
                inspect_worker_child(journal, marker, suffix, held_command),
                network["name"],
                network["id"],
            )
        worker_module.validate_network_members(
            inspect_network(network["id"], network["name"], fixture_id, held_command),
            [*persistent_ids, cassette_id, worker_id],
        )
        attempt["state"] = "worker-running"
        replace_private_json(journal_path, journal)
        running = capture_exclusive_packet(
            journal, marker, "worker-running", journal_path, held_command
        )
        receipt["workerRunningPacket"] = running
        attempt["workerRunningPacketSha256"] = running["packetSha256"]
        replace_private_json(journal_path, journal)
        # release only the still-held exact request after observing the live worker scope
        held_check, cassette_record = cassette_transcript(
            journal, marker, config, worker_module, held_command
        )
        if (
            held_check["events"] != held["events"]
            or cassette_record.get("State", {}).get("Running") is not True
        ):
            raise FixtureError(
                "exclusive cassette no longer holds the admitted request"
            )
        worker_module.validate_network_attachment(
            cassette_record, network["name"], network["id"]
        )
        worker_module.validate_network_attachment(
            inspect_worker_child(journal, marker, "worker", held_command),
            network["name"],
            network["id"],
        )
        held_command([DOCKER, "kill", "--signal=USR2", cassette_id], timeout=5)
        complete = wait_cassette_prefix(
            journal, marker, config, worker_module, 5, deadline, command
        )
        if complete["events"][:2] != held["events"]:
            raise FixtureError("exclusive cassette held transcript changed")
        receipt["cassetteTranscript"] = complete
        receipt["workerExit"] = wait_worker_exit(
            journal, marker, "worker", deadline, command
        )
        receipt["instrumentedElapsedNanoseconds"] = time.monotonic_ns() - started
        receipt["cassetteExit"] = wait_worker_exit(
            journal, marker, "cassette", deadline, command
        )
        cleanup_worker_child(journal, marker, "worker", journal_path, command)
        cleanup_worker_child(journal, marker, "cassette", journal_path, command)
        attempt["state"] = "worker-removed"
        replace_private_json(journal_path, journal)
        receipt["postWorkerPacket"] = capture_exclusive_packet(
            journal, marker, "post-worker", journal_path, command
        )
        worker_module.validate_network_members(
            inspect_network(network["id"], network["name"], fixture_id, command),
            persistent_ids,
        )
        terminal_receipt = complete["events"][-1]["receipt"]
        # require the real database transaction effects, not merely exit code zero
        verification = db_module.verify_current_scenario(
            exclusive_container_records(journal, marker, "post-worker", command)[
                "postgres"
            ],
            fixture_id,
            database_name,
            prestate,
            terminal_receipt,
            instance,
            command,
        )
        heartbeat = verification["databaseReceipt"]["benchmarkHeartbeat"]
        if heartbeat.get("workerVersion") != admitted["binding"]["release"]:
            raise FixtureError("exclusive worker heartbeat release differs")
        receipt["databaseVerification"] = verification
        receipt["terminalPacket"] = capture_exclusive_packet(
            journal, marker, "terminal", journal_path, command
        )
        # reduce the actual fresh app parent across the exact five-boundary worker lifetime
        opening, ready_packet = admitted["openingReadyPackets"]
        reducer = exclusive_resources_module(
            bundle["native-benchmark-exclusive-parent-resources.py"]
        )
        receipt["resourceSequence"] = reducer.validate_worker_wave_sequence(
            opening["packet"]["wave"],
            ready_packet["packet"]["wave"],
            receipt["workerRunningPacket"]["packet"]["wave"],
            receipt["postWorkerPacket"]["packet"]["wave"],
            receipt["terminalPacket"]["packet"]["wave"],
        )
        attempt["state"] = "verified-requires-restore"
        receipt["status"] = "scoped-verified-requires-restore"
        replace_private_json(journal_path, journal)
    except BaseException as error:  # noqa: BLE001 - preserve cleanup on an interrupted stateful attempt
        # retain partial evidence and stop the entire fixture immediately
        attempt["state"] = "failed-requires-restore"
        receipt["status"] = "entered-incomplete"
        receipt["error"] = str(error)[:1024]
        # terminate the exact worker before diagnostic reads can delay failure cleanup
        try:
            cleanup_worker_child(journal, marker, "worker", journal_path, command)
        except (
            RuntimeError,
            ValueError,
            OSError,
            subprocess.SubprocessError,
        ) as worker_cleanup_error:
            receipt["error"] += f"; worker cleanup: {str(worker_cleanup_error)[:256]}"
        try:
            replace_private_json(journal_path, journal)
        except (RuntimeError, OSError) as persistence_error:
            receipt["error"] += f"; journal failure: {str(persistence_error)[:256]}"
        # retain only bounded digests of unvalidated failure logs
        try:
            if (
                config is not None
                and journal["resources"].get("cassette", {}).get("state") == "created"
            ):
                record = inspect_worker_child(journal, marker, "cassette", command)
                failed_logs = command(
                    [DOCKER, "logs", "--tail", "10", record["Id"]], timeout=5
                )
                if (
                    len(failed_logs.stdout) <= 64 * 1024
                    and len(failed_logs.stderr) <= 64 * 1024
                ):
                    receipt["failureCassetteEvidence"] = {
                        "stdoutBytes": len(failed_logs.stdout),
                        "stdoutSha256": bytes_sha256(failed_logs.stdout),
                        "stderrBytes": len(failed_logs.stderr),
                        "stderrSha256": bytes_sha256(failed_logs.stderr),
                    }
        except (RuntimeError, OSError, subprocess.SubprocessError):
            # cleanup remains mandatory if failure evidence cannot be collected
            pass
    cleanup_errors = cleanup_exclusive_runtime(journal, marker, journal_path, command)
    receipt["cleanupErrors"] = cleanup_errors
    receipt["parentCleanup"] = journal.get("exclusiveParentSlices")
    # preserve the journal for exact recovery whenever any cleanup is uncertain
    if not cleanup_errors:
        journal["resources"] = {}
        journal["state"] = "cleanup-complete"
        replace_private_json(journal_path, journal)
        remove_session_directory(session_directory)
    else:
        receipt["status"] = "entered-incomplete"
        attempt["state"] = "cleanup-incomplete-requires-restore"
        attempt["cleanupErrors"] = [str(error)[:1024] for error in cleanup_errors]
        replace_private_json(journal_path, journal)
    return receipt


# run one fixed isolated worker current operation without a replay path
def worker_current(args, command=run_command):
    fixture_root, marker, session_directory = locate_runtime_session(args)
    descriptor = lock_runtime_session(session_directory)
    try:
        journal_path, journal = read_runtime_journal(
            fixture_root, marker, session_directory
        )
        receipt = run_worker_current(
            fixture_root, marker, session_directory, journal_path, journal, command
        )
        print(json.dumps(receipt, sort_keys=True, indent=2), flush=True)
        return 0 if receipt["status"] == "scoped-verified-requires-restore" else 1
    except (RuntimeError, ValueError) as error:
        raise FixtureError(f"exclusive worker current failed: {error}") from error
    finally:
        os.close(descriptor)


# capture one workload wave only in an admitted running v2 session
def sample(args, command=run_command):
    fixture_root, marker, session_directory = locate_runtime_session(args)
    descriptor = lock_runtime_session(session_directory)
    try:
        journal_path, journal = read_runtime_journal(
            fixture_root, marker, session_directory
        )
        # v1 sessions never acquire producer evidence authority
        if journal.get("exclusiveResourceV2") is not True:
            raise FixtureError("exclusive resource capture was not admitted")
        validate_exclusive_source_bundle(journal)
        packet = capture_exclusive_packet(
            journal, marker, "workload", journal_path, command
        )
        print(json.dumps(packet, sort_keys=True, indent=2), flush=True)
        return 0
    finally:
        os.close(descriptor)


# stop one locked isolated fixture runtime
def stop_runtime(fixture_root, marker, session_directory, command):
    journal_path, journal = read_runtime_journal(
        fixture_root, marker, session_directory
    )
    exclusive_v2 = journal.get("exclusiveResourceV2") is True
    terminal_packet = None
    capture_error = None
    # capture before stopping any child without blocking cleanup on an incomplete read
    if exclusive_v2:
        try:
            validate_exclusive_source_bundle(journal)
            terminal_packet = capture_exclusive_packet(
                journal, marker, "terminal", journal_path, command
            )
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
            capture_error = str(error)
    errors = cleanup_exclusive_runtime(journal, marker, journal_path, command)
    # preserve the journal for a safe retry after any cleanup failure
    if errors:
        raise FixtureError(f"fixture runtime cleanup failed: {errors}")
    journal["resources"] = {}
    journal["state"] = "cleanup-complete"
    replace_private_json(journal_path, journal)
    output = {
        "contractVersion": SESSION_KIND,
        "fixtureId": marker["fixtureId"],
        "status": "stopped",
        "stoppedAt": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    # distinguish partial resource evidence from ordinary successful fixture teardown
    if exclusive_v2:
        output["exclusiveResourceV2"] = {
            "captureError": capture_error,
            "nativeEligible": False,
            "officialTarget": None,
            "parentCleanup": journal.get("exclusiveParentSlices"),
            "terminalPacket": terminal_packet,
            "workerIncluded": False,
        }
    remove_session_directory(session_directory)
    print(json.dumps(output, sort_keys=True), flush=True)
    return 1 if capture_error is not None else 0


# stop one isolated fixture runtime under the same lock used by sampling
def stop(args, command=run_command):
    fixture_root, marker, session_directory = locate_runtime_session(args)
    descriptor = lock_runtime_session(session_directory)
    try:
        return stop_runtime(fixture_root, marker, session_directory, command)
    finally:
        os.close(descriptor)


# parse the closed lifecycle command line
def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="action", required=True)
    start_parser = subparsers.add_parser("start")
    start_parser.add_argument("--fixture-root", required=True)
    start_parser.add_argument("--deployment-root", required=True)
    start_parser.add_argument("--listen-port", required=True, type=int)
    start_parser.add_argument("--ready-timeout-seconds", type=int, default=180)
    start_parser.add_argument(
        "--profile",
        choices=(PROFILE_API_ONLY, PROFILE_API_WEB),
        default=PROFILE_API_ONLY,
    )
    start_parser.add_argument("--exclusive-resource-v2", action="store_true")
    start_parser.add_argument("--exclusive-worker-current", action="store_true")
    sample_parser = subparsers.add_parser("sample")
    sample_parser.add_argument("--fixture-root", required=True)
    worker_parser = subparsers.add_parser("worker-current")
    worker_parser.add_argument("--fixture-root", required=True)
    stop_parser = subparsers.add_parser("stop")
    stop_parser.add_argument("--fixture-root", required=True)
    return parser.parse_args(argv)


# execute one closed lifecycle action
def main(argv=None):
    args = parse_args(argv)
    # restrict the loopback publication and readiness bound
    if args.action == "start" and (
        not 1024 <= args.listen_port <= 65535
        or not 30 <= args.ready_timeout_seconds <= 600
    ):
        raise FixtureError(
            "listen port or readiness timeout is outside supported bounds"
        )
    # reject an incomplete v2 topology before the lifecycle dispatcher
    if (
        args.action == "start"
        and args.exclusive_resource_v2
        and args.profile != PROFILE_API_WEB
    ):
        raise FixtureError("exclusive resource v2 requires api-web profile")
    # reject worker source mode without exact isolated resource custody
    if (
        args.action == "start"
        and args.exclusive_worker_current
        and not args.exclusive_resource_v2
    ):
        raise FixtureError("exclusive worker current requires exclusive resource v2")
    fixture_root = Path(args.fixture_root)
    descriptor = lock_fixture_root(fixture_root)
    try:
        # dispatch one exact action while expiry and restore remain excluded
        if args.action == "start":
            return start(args)
        # admit only the fixed workload sample action
        if args.action == "sample":
            return sample(args)
        # admit only the fixed one-shot worker scenario
        if args.action == "worker-current":
            return worker_current(args)
        return stop(args)
    finally:
        os.close(descriptor)


# emit only bounded lifecycle failures
if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FixtureError, OSError, subprocess.SubprocessError) as error:
        print(f"native Node API fixture failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
