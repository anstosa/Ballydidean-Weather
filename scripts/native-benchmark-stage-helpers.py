#!/usr/bin/env python3
"""Stage one exact helper source bundle without authorizing native promotion."""

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import stat
import sys
import tarfile
from pathlib import Path

CONTRACT_VERSION = "weather-native-benchmark-helper-stage-bundle/v1"
RESULT_VERSION = "weather-native-benchmark-helper-stage-result/v1"
FIXTURE_BASE = Path("/var/lib/weather-native-benchmark")
RUNTIME_BASE = Path("/run")
RUNTIME_PREFIX = "weather-native-benchmark-"
BUNDLE_MANIFEST_NAME = "stage-manifest.json"
STAGE_RESULT_NAME = "helper-stage.json"
MARKER_NAME = ".fixture-marker.json"
APPROVED_CAP_NAME = ".approved-cap.json"
RETENTION_EXTENSION_NAME = "retention-extension.json"
NODE_API_NAME = "native-benchmark-node-api.py"
NODE_API_TEMP_NAME = ".native-benchmark-node-api.py.stage"
PARENT_SLICES_NAME = "native-benchmark-exclusive-parent-slices.py"
PARENT_SLICES_TEMP = f".{PARENT_SLICES_NAME}.stage"
PARENT_STAGE_PREDECESSOR = ".helper-stage.before-parent-slices.json"
PARENT_STAGE_INTENT = ".helper-stage.parent-slices-intent.json"
PARENT_STAGE_RESULT_TEMP = ".helper-stage.parent-slices-result"
SESSION_DIRECTORY_NAME = "node-api"
MAX_BUNDLE_BYTES = 4 * 1024 * 1024
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_AUTHORITY_BYTES = 64 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
FIXTURE_ID_PATTERN = re.compile(r"rust-rewrite-[0-9a-f]{16}")
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
SOURCE_NAMES = (
    "native-benchmark-node-api.py",
    "native-benchmark-retention-extension.py",
    "native-benchmark-cold-proof.py",
    "native-benchmark-storage-admission.py",
    "native-benchmark-fixture-restore.py",
    "native-benchmark-exclusive-parent-slices.py",
    "native-benchmark-exclusive-parent-resources.py",
    "native-benchmark-service-resources.py",
    "native-benchmark-live-observation.py",
    "native-benchmark-exclusive-worker-current.py",
    "native-benchmark-worker-current-db.py",
    "native-benchmark-open-meteo-current-cassette.mjs",
    "native-benchmark-consumed-worker-reset.py",
    "native-benchmark-consumed-worker-history.py",
    "native-benchmark-expiry-admission.py",
    "native-benchmark-expiry-custody.py",
)
MANIFEST_KEYS = {
    "contractVersion",
    "fixtureId",
    "fixtureRoot",
    "fixtureMarkerSha256",
    "approvedCapSha256",
    "retentionExtensionSha256",
    "predecessorNodeApiSha256",
    "nativePromotionAuthorized",
    "sources",
}
SOURCE_RECORD_KEYS = {"sha256", "size"}


class HelperStageError(RuntimeError):
    """Report one unsafe or inconsistent helper staging attempt."""


# raise one consistent fail-closed error
def _fail(message):
    raise HelperStageError(message)


# encode one unambiguous persisted document
def _canonical_bytes(value):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


# compute one raw byte identity
def _sha256(value):
    return hashlib.sha256(value).hexdigest()


# require one lowercase sha-256 identity
def _validated_sha256(value, label):
    # reject alternate digest spellings
    if not isinstance(value, str) or SHA256_PATTERN.fullmatch(value) is None:
        _fail(f"{label} must be a lowercase SHA-256 digest")
    return value


# require the fixed fixture identifier grammar
def _validated_fixture_id(value):
    # reject paths and unrelated fixture identifiers
    if not isinstance(value, str) or FIXTURE_ID_PATTERN.fullmatch(value) is None:
        _fail("fixture_id differs")
    return value


# capture mutation-sensitive filesystem identity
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


# pin shared base identity without depending on unrelated sibling membership
def _base_identity(metadata):
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_uid,
        metadata.st_gid,
    )


# capture one directory identity that survives intended child writes
def _directory_identity(metadata):
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_uid,
        metadata.st_gid,
        metadata.st_nlink,
    )


# validate one explicit authority owner
def _validated_owner(owner):
    # require one exact uid and gid pair
    if not isinstance(owner, tuple) or len(owner) != 2:
        _fail("authority_owner must be a (uid, gid) tuple")
    uid, gid = owner
    # reject booleans and invalid identifiers
    if type(uid) is not int or type(gid) is not int or uid < 0 or gid < 0:
        _fail("authority_owner contains an invalid identifier")
    return uid, gid


# open and pin one canonical existing base directory
def _open_base(path, label):
    # accept only explicit absolute Path instances
    if not isinstance(path, Path) or not path.is_absolute():
        _fail(f"{label} must be an absolute Path")
    try:
        resolved = path.resolve(strict=True)
        before = os.stat(path, follow_symlinks=False)
        descriptor = os.open(
            path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
        )
    except OSError as error:
        raise HelperStageError(f"cannot securely open {label}") from error
    opened = os.fstat(descriptor)
    # reject aliases, non-directories, and open-time replacement
    if (
        resolved != path
        or not stat.S_ISDIR(before.st_mode)
        or _base_identity(before) != _base_identity(opened)
    ):
        os.close(descriptor)
        _fail(f"{label} identity differs")
    return descriptor, before


# open and exclusively lock one exact private child directory
def _open_locked_private_child(base_fd, name, owner, label):
    try:
        before = os.stat(name, dir_fd=base_fd, follow_symlinks=False)
        descriptor = os.open(
            name,
            os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW,
            dir_fd=base_fd,
        )
    except OSError as error:
        raise HelperStageError(f"cannot securely open {label}") from error
    opened = os.fstat(descriptor)
    # require the exact owner-private namespace
    if (
        not stat.S_ISDIR(before.st_mode)
        or stat.S_IMODE(before.st_mode) != 0o700
        or (before.st_uid, before.st_gid) != owner
        or _identity(before) != _identity(opened)
    ):
        os.close(descriptor)
        _fail(f"{label} must be owner-private 0700")
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        os.close(descriptor)
        raise HelperStageError(f"{label} is active") from error
    return descriptor, before


# revalidate one pinned child name and descriptor
def _revalidate_child(base_fd, name, descriptor, before, label):
    try:
        named = os.stat(name, dir_fd=base_fd, follow_symlinks=False)
        opened = os.fstat(descriptor)
    except OSError as error:
        raise HelperStageError(f"{label} changed during staging") from error
    # reject replacement or mutation of the pinned directory
    if _directory_identity(named) != _directory_identity(before) or _directory_identity(
        opened
    ) != _directory_identity(before):
        _fail(f"{label} changed during staging")


# close one descriptor after validating its base path
def _close_base(path, descriptor, before, label):
    try:
        named = os.stat(path, follow_symlinks=False)
        opened = os.fstat(descriptor)
        # reject replacement or changed authority, not unrelated service activity
        if (
            path.resolve(strict=True) != path
            or _base_identity(named) != _base_identity(before)
            or _base_identity(opened) != _base_identity(before)
        ):
            _fail(f"{label} changed during staging")
    except OSError as error:
        raise HelperStageError(f"{label} changed during staging") from error
    finally:
        os.close(descriptor)


# read one bounded stable owner-private regular file
def _read_private_file(directory_fd, name, maximum, owner, label):
    try:
        before = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        descriptor = os.open(
            name,
            os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=directory_fd,
        )
    except OSError as error:
        raise HelperStageError(f"cannot securely read {label}") from error
    try:
        opened = os.fstat(descriptor)
        # require one exact root-private source or authority leaf
        if (
            not stat.S_ISREG(before.st_mode)
            or stat.S_IMODE(before.st_mode) != 0o600
            or (before.st_uid, before.st_gid) != owner
            or before.st_nlink != 1
            or not 0 < before.st_size <= maximum
            or _identity(before) != _identity(opened)
        ):
            _fail(f"{label} must be an owner-private 0600 single-link file")
        chunks = []
        remaining = maximum + 1
        # bound reads even when the file changes concurrently
        while remaining > 0:
            chunk = os.read(descriptor, min(65536, remaining))
            # finish only at the real end of file
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        current = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        # reject short reads and any identity drift
        if (
            len(raw) != before.st_size
            or len(raw) > maximum
            or _identity(os.fstat(descriptor)) != _identity(before)
            or _identity(current) != _identity(before)
        ):
            _fail(f"{label} changed while read")
        return raw
    finally:
        os.close(descriptor)


# inspect one optional private target without accepting drift
def _read_optional_target(directory_fd, name, maximum, owner, label):
    try:
        os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise HelperStageError(f"cannot inspect {label}") from error
    return _read_private_file(directory_fd, name, maximum, owner, label)


# write and verify all bytes on a newly created descriptor
def _write_synced_private_leaf(descriptor, raw, owner, label, links):
    offset = 0
    # complete the exact bounded write
    while offset < len(raw):
        written = os.write(descriptor, raw[offset:])
        # fail rather than spin on a broken write
        if written <= 0:
            _fail(f"{label} write was incomplete")
        offset += written
    os.fsync(descriptor)
    metadata = os.fstat(descriptor)
    # verify the created leaf before later state becomes possible
    if (
        not stat.S_ISREG(metadata.st_mode)
        or stat.S_IMODE(metadata.st_mode) != 0o600
        or (metadata.st_uid, metadata.st_gid) != owner
        or metadata.st_nlink != links
        or metadata.st_size != len(raw)
    ):
        _fail(f"{label} created identity differs")


# publish one new immutable private leaf and synchronize membership
def _create_once(directory_fd, name, raw, owner, label):
    try:
        descriptor = os.open(
            name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory_fd,
        )
    except FileExistsError:
        existing = _read_private_file(directory_fd, name, len(raw), owner, label)
        # allow only an exact prior partial-stage result
        if existing != raw:
            _fail(f"{label} already exists with different bytes")
        return
    except OSError as error:
        raise HelperStageError(f"cannot create {label}") from error
    try:
        _write_synced_private_leaf(descriptor, raw, owner, label, links=1)
    finally:
        os.close(descriptor)
    os.fsync(directory_fd)


# publish an already complete successor leaf without exposing partial bytes
def _create_successor_leaf(directory_fd, name, raw, owner, label):
    existing = _read_optional_target(directory_fd, name, len(raw), owner, label)
    # resume only from an exact earlier publication
    if existing is not None:
        # reject any mismatch without replacing it
        if existing != raw:
            _fail(f"{label} already exists with different bytes")
        os.fsync(directory_fd)
        return
    try:
        anonymous = os.open(
            ".", os.O_WRONLY | os.O_TMPFILE | os.O_CLOEXEC, 0o600, dir_fd=directory_fd
        )
        try:
            _write_synced_private_leaf(anonymous, raw, owner, label, links=0)
            descriptors = os.open(
                "/proc/self/fd", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
            )
            try:
                # link the completed descriptor without replacing a named leaf
                os.link(
                    str(anonymous),
                    name,
                    src_dir_fd=descriptors,
                    dst_dir_fd=directory_fd,
                    follow_symlinks=True,
                )
            finally:
                os.close(descriptors)
            os.fsync(directory_fd)
        finally:
            os.close(anonymous)
    except OSError as error:
        raise HelperStageError(f"cannot publish {label}") from error


# validate the exact closed canonical bundle manifest
def _validate_manifest(
    raw,
    fixture_id,
    fixture_root,
    marker_sha256,
    approved_cap_sha256,
    retention_extension_sha256,
    predecessor_sha256,
):
    # keep authority parsing bounded
    if not 0 < len(raw) <= MAX_MANIFEST_BYTES:
        _fail("bundle manifest size differs")
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise HelperStageError("bundle manifest is not JSON") from error
    # reject duplicate, alternate, or noncanonical JSON encodings
    if not isinstance(value, dict) or _canonical_bytes(value) != raw:
        _fail("bundle manifest must be canonical JSON")
    # require the closed top-level authority schema
    if set(value) != MANIFEST_KEYS:
        _fail("bundle manifest fields differ")
    expected_identity = {
        "contractVersion": CONTRACT_VERSION,
        "fixtureId": fixture_id,
        "fixtureRoot": str(fixture_root),
        "fixtureMarkerSha256": marker_sha256,
        "approvedCapSha256": approved_cap_sha256,
        "retentionExtensionSha256": retention_extension_sha256,
        "predecessorNodeApiSha256": predecessor_sha256,
        "nativePromotionAuthorized": False,
    }
    # bind every external authority value
    for key, expected in expected_identity.items():
        # reject any caller-to-manifest identity drift
        if value.get(key) != expected:
            _fail(f"bundle manifest {key} differs")
    # reject integer aliases for the no-promotion boolean
    if value["nativePromotionAuthorized"] is not False:
        _fail("bundle manifest nativePromotionAuthorized differs")
    sources = value.get("sources")
    # require every fixed helper exactly once
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_NAMES):
        _fail("bundle source membership differs")
    total = 0
    # validate every fixed member claim before reading payloads
    for name in SOURCE_NAMES:
        record = sources[name]
        # require the closed source record schema
        if not isinstance(record, dict) or set(record) != SOURCE_RECORD_KEYS:
            _fail(f"bundle source record {name} differs")
        _validated_sha256(record.get("sha256"), f"source {name} sha256")
        size = record.get("size")
        # require one bounded positive source size
        if type(size) is not int or not 0 < size <= MAX_SOURCE_BYTES:
            _fail(f"bundle source {name} size differs")
        total += size
    # keep aggregate source bytes beneath the bundle limit
    if total > MAX_BUNDLE_BYTES:
        _fail("bundle source total exceeds its bound")
    # require a real node-api replacement
    if sources[NODE_API_NAME]["sha256"] == predecessor_sha256:
        _fail("node API replacement matches its predecessor")
    return value


# parse one bounded tar without extracting any member
def _read_bundle(bundle_raw, expected_manifest_sha256, manifest_context):
    # reject empty, oversized, or structurally partial archives
    if (
        not isinstance(bundle_raw, bytes)
        or not 0 < len(bundle_raw) <= MAX_BUNDLE_BYTES
        or len(bundle_raw) % tarfile.BLOCKSIZE != 0
    ):
        _fail("helper bundle size or alignment differs")
    try:
        with tarfile.open(fileobj=io.BytesIO(bundle_raw), mode="r:") as archive:
            members = archive.getmembers()
            expected_names = {BUNDLE_MANIFEST_NAME, *SOURCE_NAMES}
            names = [member.name for member in members]
            # reject duplicate, missing, nested, or extra members
            if len(names) != len(expected_names) or set(names) != expected_names:
                _fail("helper bundle membership differs")
            payloads = {}
            # read fixed regular members without extraction
            for member in members:
                # accept only flat bounded regular members
                if (
                    member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
                    or member.name != Path(member.name).name
                    or member.size <= 0
                    or member.size
                    > (
                        MAX_MANIFEST_BYTES
                        if member.name == BUNDLE_MANIFEST_NAME
                        else MAX_SOURCE_BYTES
                    )
                ):
                    _fail(f"helper bundle member {member.name} differs")
                handle = archive.extractfile(member)
                # require one readable regular payload
                if handle is None:
                    _fail(f"helper bundle member {member.name} is unreadable")
                raw = handle.read(member.size + 1)
                # reject truncation and declared-size drift
                if len(raw) != member.size:
                    _fail(f"helper bundle member {member.name} size differs")
                payloads[member.name] = raw
            # reject appended nonzero data after the logical archive
            if any(bundle_raw[archive.offset :]):
                _fail("helper bundle has trailing data")
    except (tarfile.TarError, OSError) as error:
        raise HelperStageError("helper bundle is not an uncompressed tar") from error
    manifest_raw = payloads[BUNDLE_MANIFEST_NAME]
    # bind the tar to an independently supplied manifest identity
    if _sha256(manifest_raw) != expected_manifest_sha256:
        _fail("bundle manifest digest differs")
    manifest = _validate_manifest(manifest_raw, *manifest_context)
    # validate all source sizes and hashes before any filesystem mutation
    for name in SOURCE_NAMES:
        raw = payloads[name]
        record = manifest["sources"][name]
        # bind the actual raw source to its closed manifest claim
        if len(raw) != record["size"] or _sha256(raw) != record["sha256"]:
            _fail(f"bundle source {name} differs from its claim")
    return manifest, manifest_raw, {name: payloads[name] for name in SOURCE_NAMES}


# reject a live session or bytecode namespace
def _require_inactive_runtime(runtime_fd):
    # fail on either a real entry or a dangling symlink
    for name in (SESSION_DIRECTORY_NAME, "__pycache__"):
        try:
            os.stat(name, dir_fd=runtime_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        except OSError as error:
            raise HelperStageError(f"cannot inspect runtime {name}") from error
        _fail(f"runtime {name} must be absent")
    try:
        members = os.listdir(runtime_fd)
    except OSError as error:
        raise HelperStageError("cannot inspect runtime bytecode members") from error
    # prohibit top-level bytecode artifacts too
    for name in members:
        # reject either supported Python bytecode suffix
        if name.endswith((".pyc", ".pyo")):
            _fail("runtime bytecode must be absent")


# validate all existing targets before creating any new source
def _inspect_targets(runtime_fd, sources, owner, predecessor_sha256):
    existing = {}
    # inspect every source name under the pinned runtime directory
    for name in SOURCE_NAMES:
        raw = _read_optional_target(
            runtime_fd, name, MAX_SOURCE_BYTES, owner, f"staged source {name}"
        )
        existing[name] = raw
        # accept exact resume bytes for non-node sources only
        if name != NODE_API_NAME and raw is not None and raw != sources[name]:
            _fail(f"staged source {name} already exists with different bytes")
    node_raw = existing[NODE_API_NAME]
    # require either the exact predecessor or the exact post-replacement bytes
    if node_raw is None or (
        _sha256(node_raw) != predecessor_sha256 and node_raw != sources[NODE_API_NAME]
    ):
        _fail("node API predecessor differs")
    temporary = _read_optional_target(
        runtime_fd,
        NODE_API_TEMP_NAME,
        MAX_SOURCE_BYTES,
        owner,
        "node API staging temporary",
    )
    # accept only an exact crash-resume temporary
    if temporary is not None and temporary != sources[NODE_API_NAME]:
        _fail("node API staging temporary differs")
    return existing


# replace only the exact admitted node-api predecessor
def _replace_node_api(runtime_fd, source_raw, owner, predecessor_sha256):
    current = _read_private_file(
        runtime_fd, NODE_API_NAME, MAX_SOURCE_BYTES, owner, "node API source"
    )
    # treat the exact new bytes as an already completed partial resume
    if current == source_raw:
        return
    # refuse replacement after predecessor drift
    if _sha256(current) != predecessor_sha256:
        _fail("node API predecessor changed before replacement")
    _create_once(
        runtime_fd,
        NODE_API_TEMP_NAME,
        source_raw,
        owner,
        "node API staging temporary",
    )
    # recheck predecessor immediately before the sole replacement
    if (
        _sha256(
            _read_private_file(
                runtime_fd, NODE_API_NAME, MAX_SOURCE_BYTES, owner, "node API source"
            )
        )
        != predecessor_sha256
    ):
        _fail("node API predecessor changed before replacement")
    try:
        os.replace(
            NODE_API_TEMP_NAME,
            NODE_API_NAME,
            src_dir_fd=runtime_fd,
            dst_dir_fd=runtime_fd,
        )
        os.fsync(runtime_fd)
    except OSError as error:
        raise HelperStageError("cannot replace node API predecessor") from error


# construct the exact terminal no-promotion record
def _result_record(manifest, manifest_raw):
    return {
        "contractVersion": RESULT_VERSION,
        "fixtureId": manifest["fixtureId"],
        "fixtureRoot": manifest["fixtureRoot"],
        "bundleManifestSha256": _sha256(manifest_raw),
        "fixtureMarkerSha256": manifest["fixtureMarkerSha256"],
        "approvedCapSha256": manifest["approvedCapSha256"],
        "retentionExtensionSha256": manifest["retentionExtensionSha256"],
        "predecessorNodeApiSha256": manifest["predecessorNodeApiSha256"],
        "postStageSourceSha256": {
            name: manifest["sources"][name]["sha256"] for name in SOURCE_NAMES
        },
        "nativePromotionAuthorized": False,
        "status": "staged-no-native-promotion",
    }


# publish one privately prepared leaf after caller validation under the staging locks
def _rename_staged_leaf(runtime_fd, temporary, name):
    try:
        os.replace(temporary, name, src_dir_fd=runtime_fd, dst_dir_fd=runtime_fd)
        os.fsync(runtime_fd)
    except OSError as error:
        raise HelperStageError(f"cannot publish {name} succession") from error


# validate the exact set of archived proofs without admitting active owner files
def _retained_cold_proofs(runtime_fd, owner, expected):
    known = expected or {}
    members = set()
    for name in os.listdir(runtime_fd):
        if name.startswith(("node-api-owner-", "cold-proof-owner-")):
            _fail("runtime has retained benchmark lifecycle ownership")
        if name.startswith("cold-proof-"):
            members.add(name)
    if members != known.keys() or len(members) > 128:
        _fail("runtime cold proof set differs from retained local copies")
    for name in members:
        if not re.fullmatch(
            r"cold-proof-slot-01-(?:11[0-9]{2}|v[1-4]|fsync-preflight)\.json", name
        ):
            _fail("retained cold proof name differs")
        digest = _validated_sha256(known[name], "retained cold proof")
        raw = _read_private_file(
            runtime_fd, name, MAX_AUTHORITY_BYTES, owner, "retained cold proof"
        )
        if _sha256(raw) != digest:
            _fail("retained cold proof digest differs")
    return known


# advance only the parent-slice helper and its receipt after an exact earlier stage
def _stage_parent_slices_successor(
    runtime_fd, sources, owner, result, prior_sha256, retained_proofs
):
    retained = _retained_cold_proofs(runtime_fd, owner, retained_proofs)
    raw = _canonical_bytes(result)
    current = _read_optional_target(
        runtime_fd, STAGE_RESULT_NAME, MAX_MANIFEST_BYTES, owner, "helper stage result"
    )
    archive = _read_optional_target(
        runtime_fd,
        PARENT_STAGE_PREDECESSOR,
        MAX_MANIFEST_BYTES,
        owner,
        "prior stage result",
    )
    prior_raw = archive if archive is not None else current
    # bind predecessor bytes to the separately supplied seal
    if prior_raw is None or _sha256(prior_raw) != prior_sha256:
        _fail("exact prior helper stage result is unavailable")
    try:
        prior = json.loads(prior_raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise HelperStageError("prior helper stage result is invalid") from error
    # accept only the stager's exact encoding
    if not isinstance(prior, dict) or _canonical_bytes(prior) != prior_raw:
        _fail("prior helper stage result must be canonical JSON")
    prior_sources = prior.get("postStageSourceSha256")
    result_sources = result["postStageSourceSha256"]
    # require a digest for every fixed source
    if (
        not isinstance(prior_sources, dict)
        or prior_sources.keys() != result_sources.keys()
    ):
        _fail("prior helper stage source set differs")
    prior_helper = _validated_sha256(
        prior_sources[PARENT_SLICES_NAME], "prior parent slice helper"
    )
    prior_manifest = _validated_sha256(
        prior.get("bundleManifestSha256"), "prior stage manifest"
    )
    # require identical fixture authority and precisely one changed source
    if (
        prior_helper == result_sources[PARENT_SLICES_NAME]
        or prior_manifest == result["bundleManifestSha256"]
        or _canonical_bytes(
            {
                **result,
                "bundleManifestSha256": prior_manifest,
                "postStageSourceSha256": {
                    **result_sources,
                    PARENT_SLICES_NAME: prior_helper,
                },
            }
        )
        != prior_raw
    ):
        _fail("successor must change only the parent slice helper")
    # accept only the expected publication states
    if current not in (None, prior_raw, raw):
        _fail("published helper stage result differs")
    intent = _canonical_bytes(
        {
            "contractVersion": "weather-native-benchmark-parent-slices-stage-intent/v1",
            "priorStageSha256": prior_sha256,
            "successorStageSha256": _sha256(raw),
            **({"retainedProofSha256s": retained} if retained else {}),
        }
    )
    admitted_intent = _read_optional_target(
        runtime_fd,
        PARENT_STAGE_INTENT,
        MAX_MANIFEST_BYTES,
        owner,
        "parent slice stage intent",
    )
    # reject a competing transition
    if admitted_intent not in (None, intent):
        _fail("prior parent slice stage intent differs")
    # require durable ancestry once the old publication is gone
    if current != prior_raw and (archive is None or admitted_intent != intent):
        _fail("interrupted parent slice stage lacks exact ancestry")
    # refuse missing or unrelated installed sources before any write
    for name, expected_bytes in sources.items():
        installed = _read_private_file(
            runtime_fd, name, MAX_SOURCE_BYTES, owner, f"staged {name}"
        )
        # admit parent bytes consistent with the publication state
        if name == PARENT_SLICES_NAME:
            pinned = (
                {prior_helper}
                if current == prior_raw
                else {result_sources[name]}
                if current == raw
                else {prior_helper, result_sources[name]}
            )
            # reject any other installed version
            if _sha256(installed) not in pinned:
                _fail("installed parent slice helper differs")
        # leave unrelated sources byte-identical
        elif installed != expected_bytes:
            _fail(f"unrelated staged source {name} differs")
    # accept only exact resumable temporaries
    for leaf, payload in (
        (PARENT_SLICES_TEMP, sources[PARENT_SLICES_NAME]),
        (PARENT_STAGE_RESULT_TEMP, raw),
    ):
        pending = _read_optional_target(runtime_fd, leaf, len(payload), owner, leaf)
        # do not replace unexpected temporary bytes
        if pending is not None and pending != payload:
            _fail(f"temporary {leaf} differs")
    # an exact completed stage needs no writes
    if current == raw:
        return
    # preserve exact predecessor ancestry and pin recovery before disabling launches
    _create_successor_leaf(
        runtime_fd, PARENT_STAGE_PREDECESSOR, prior_raw, owner, "prior stage result"
    )
    _create_successor_leaf(
        runtime_fd, PARENT_STAGE_INTENT, intent, owner, "parent slice stage intent"
    )
    # withdraw the old receipt before updating the helper
    if current == prior_raw:
        # confirm the exact publication before removing it
        if (
            _read_private_file(
                runtime_fd,
                STAGE_RESULT_NAME,
                MAX_MANIFEST_BYTES,
                owner,
                "helper stage result",
            )
            != prior_raw
        ):
            _fail("published helper stage result changed before succession")
        os.unlink(STAGE_RESULT_NAME, dir_fd=runtime_fd)
        os.fsync(runtime_fd)
    # keep the helper inode on an exact resume
    if (
        _read_private_file(
            runtime_fd,
            PARENT_SLICES_NAME,
            MAX_SOURCE_BYTES,
            owner,
            "parent slice helper",
        )
        != sources[PARENT_SLICES_NAME]
    ):
        _create_successor_leaf(
            runtime_fd,
            PARENT_SLICES_TEMP,
            sources[PARENT_SLICES_NAME],
            owner,
            "parent slice helper temporary",
        )
        _rename_staged_leaf(runtime_fd, PARENT_SLICES_TEMP, PARENT_SLICES_NAME)
    # publish the successor receipt only after every resulting source still matches
    for name, expected_bytes in sources.items():
        # stop if a final source does not match
        if (
            _read_private_file(
                runtime_fd, name, MAX_SOURCE_BYTES, owner, f"final staged {name}"
            )
            != expected_bytes
        ):
            _fail(f"final staged source {name} differs")
    _create_successor_leaf(
        runtime_fd,
        PARENT_STAGE_RESULT_TEMP,
        raw,
        owner,
        "successor stage result temporary",
    )
    # do not overwrite a newly appeared publication
    if (
        _read_optional_target(
            runtime_fd,
            STAGE_RESULT_NAME,
            MAX_MANIFEST_BYTES,
            owner,
            "helper stage result",
        )
        is not None
    ):
        _fail("published helper stage result appeared during succession")
    _rename_staged_leaf(runtime_fd, PARENT_STAGE_RESULT_TEMP, STAGE_RESULT_NAME)


# stage one exact fixture-only helper source bundle
def stage_helper_bundle(
    bundle_raw,
    *,
    fixture_id,
    fixture_marker_sha256,
    approved_cap_sha256,
    retention_extension_sha256,
    predecessor_node_api_sha256,
    retained_predecessor_sha256,
    manifest_sha256,
    prior_stage_result_sha256=None,
    retained_proofs=None,
    fixture_base=FIXTURE_BASE,
    runtime_base=RUNTIME_BASE,
    authority_owner=(0, 0),
):
    owner = _validated_owner(authority_owner)
    fixture_id = _validated_fixture_id(fixture_id)
    marker_sha256 = _validated_sha256(fixture_marker_sha256, "fixture_marker_sha256")
    cap_sha256 = _validated_sha256(approved_cap_sha256, "approved_cap_sha256")
    extension_sha256 = _validated_sha256(
        retention_extension_sha256, "retention_extension_sha256"
    )
    predecessor_sha256 = _validated_sha256(
        predecessor_node_api_sha256, "predecessor_node_api_sha256"
    )
    retained_sha256 = _validated_sha256(
        retained_predecessor_sha256, "retained_predecessor_sha256"
    )
    expected_manifest_sha256 = _validated_sha256(manifest_sha256, "manifest_sha256")
    # validate the optional successor authority before opening paths
    if prior_stage_result_sha256 is not None:
        _validated_sha256(prior_stage_result_sha256, "prior_stage_result_sha256")
    # proofs may only accompany the exact successor stage
    if retained_proofs and prior_stage_result_sha256 is None:
        _fail("retained cold proofs require a prior stage result")
    # require the caller's external predecessor custody identity
    if retained_sha256 != predecessor_sha256:
        _fail("retained predecessor identity differs")
    fixture_root = fixture_base / fixture_id
    runtime_name = RUNTIME_PREFIX + fixture_id
    manifest_context = (
        fixture_id,
        fixture_root,
        marker_sha256,
        cap_sha256,
        extension_sha256,
        predecessor_sha256,
    )
    manifest, manifest_raw, sources = _read_bundle(
        bundle_raw, expected_manifest_sha256, manifest_context
    )
    fixture_base_fd, fixture_base_before = _open_base(fixture_base, "fixture_base")
    runtime_base_fd = None
    fixture_fd = None
    runtime_fd = None
    try:
        runtime_base_fd, runtime_base_before = _open_base(runtime_base, "runtime_base")
        fixture_fd, fixture_before = _open_locked_private_child(
            fixture_base_fd, fixture_id, owner, "fixture root"
        )
        runtime_fd, runtime_before = _open_locked_private_child(
            runtime_base_fd, runtime_name, owner, "runtime directory"
        )
        _require_inactive_runtime(runtime_fd)
        authority_files = (
            (fixture_fd, MARKER_NAME, marker_sha256, "fixture marker"),
            (fixture_fd, APPROVED_CAP_NAME, cap_sha256, "approved cap"),
            (
                runtime_fd,
                RETENTION_EXTENSION_NAME,
                extension_sha256,
                "retention extension",
            ),
        )
        # bind all source mutation to the approved raw authority bytes
        for directory_fd, name, expected_sha256, label in authority_files:
            raw = _read_private_file(
                directory_fd, name, MAX_AUTHORITY_BYTES, owner, label
            )
            # reject any authority byte drift
            if _sha256(raw) != expected_sha256:
                _fail(f"{label} digest differs")
        result = _result_record(manifest, manifest_raw)
        # route only an explicit prior receipt to successor staging
        if prior_stage_result_sha256 is not None:
            _stage_parent_slices_successor(
                runtime_fd,
                sources,
                owner,
                result,
                prior_stage_result_sha256,
                retained_proofs,
            )
            _revalidate_child(
                runtime_base_fd,
                runtime_name,
                runtime_fd,
                runtime_before,
                "runtime directory",
            )
            _revalidate_child(
                fixture_base_fd, fixture_id, fixture_fd, fixture_before, "fixture root"
            )
            return result
        # the initial-stage path cannot restore the old publication during succession
        if (
            _read_optional_target(
                runtime_fd,
                PARENT_STAGE_INTENT,
                MAX_MANIFEST_BYTES,
                owner,
                "parent slice stage intent",
            )
            is not None
        ):
            _fail("helper stage has a parent slice successor")
        _inspect_targets(runtime_fd, sources, owner, predecessor_sha256)
        result_raw = _canonical_bytes(result)
        existing_result = _read_optional_target(
            runtime_fd,
            STAGE_RESULT_NAME,
            MAX_MANIFEST_BYTES,
            owner,
            "helper stage result",
        )
        # reject a prior stage with any different authority or output
        if existing_result is not None and existing_result != result_raw:
            _fail("helper stage result already exists with different bytes")
        # create every non-replacing source first
        for name in SOURCE_NAMES:
            # defer the sole replacement target
            if name == NODE_API_NAME:
                continue
            _create_once(
                runtime_fd, name, sources[name], owner, f"staged source {name}"
            )
        # re-read every new source before permitting predecessor replacement
        for name in SOURCE_NAMES:
            # defer the still-unreplaced node source
            if name == NODE_API_NAME:
                continue
            # reject any post-create byte drift
            if (
                _read_private_file(
                    runtime_fd,
                    name,
                    MAX_SOURCE_BYTES,
                    owner,
                    f"staged source {name}",
                )
                != sources[name]
            ):
                _fail(f"staged source {name} changed before node API replacement")
        _replace_node_api(runtime_fd, sources[NODE_API_NAME], owner, predecessor_sha256)
        # verify the exact terminal source hashes
        for name in SOURCE_NAMES:
            raw = _read_private_file(
                runtime_fd, name, MAX_SOURCE_BYTES, owner, f"staged source {name}"
            )
            # bind each terminal file to the persisted result record
            if _sha256(raw) != result["postStageSourceSha256"][name]:
                _fail(f"post-stage source {name} digest differs")
        _create_once(
            runtime_fd,
            STAGE_RESULT_NAME,
            result_raw,
            owner,
            "helper stage result",
        )
        _revalidate_child(
            runtime_base_fd,
            runtime_name,
            runtime_fd,
            runtime_before,
            "runtime directory",
        )
        _revalidate_child(
            fixture_base_fd,
            fixture_id,
            fixture_fd,
            fixture_before,
            "fixture root",
        )
        return result
    finally:
        # release child locks before closing their pinned bases
        if runtime_fd is not None:
            os.close(runtime_fd)
        # release the fixture lifecycle lock
        if fixture_fd is not None:
            os.close(fixture_fd)
        # validate and release the runtime base when it opened
        if runtime_base_fd is not None:
            _close_base(
                runtime_base,
                runtime_base_fd,
                runtime_base_before,
                "runtime_base",
            )
        _close_base(
            fixture_base,
            fixture_base_fd,
            fixture_base_before,
            "fixture_base",
        )


# parse the fixed production staging command
def _parser():
    parser = argparse.ArgumentParser(
        description="Stage one exact fixture helper bundle without native promotion."
    )
    parser.add_argument("--fixture-id", required=True)
    parser.add_argument("--fixture-marker-sha256", required=True)
    parser.add_argument("--approved-cap-sha256", required=True)
    parser.add_argument("--retention-extension-sha256", required=True)
    parser.add_argument("--predecessor-node-api-sha256", required=True)
    parser.add_argument("--retained-predecessor-sha256", required=True)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--prior-stage-result-sha256")
    parser.add_argument("--retained-cold-proof", action="append", default=[])
    return parser


# read one bounded stdin archive
def _read_stdin():
    raw = sys.stdin.buffer.read(MAX_BUNDLE_BYTES + 1)
    # reject input growth before parsing
    if len(raw) > MAX_BUNDLE_BYTES:
        _fail("helper bundle exceeds its byte bound")
    return raw


# run the root-only fixed-path command
def main(argv=None):
    arguments = _parser().parse_args(argv)
    try:
        retained = {}
        # bind one unique explicit digest to each independently retained proof
        for entry in arguments.retained_cold_proof:
            name, separator, digest = entry.partition("=")
            if not separator or name in retained:
                _fail("retained cold proof argument differs")
            retained[name] = _validated_sha256(digest, "retained cold proof")
        result = stage_helper_bundle(
            _read_stdin(),
            fixture_id=arguments.fixture_id,
            fixture_marker_sha256=arguments.fixture_marker_sha256,
            approved_cap_sha256=arguments.approved_cap_sha256,
            retention_extension_sha256=arguments.retention_extension_sha256,
            predecessor_node_api_sha256=arguments.predecessor_node_api_sha256,
            retained_predecessor_sha256=arguments.retained_predecessor_sha256,
            manifest_sha256=arguments.manifest_sha256,
            prior_stage_result_sha256=arguments.prior_stage_result_sha256,
            retained_proofs=retained,
        )
    except HelperStageError as error:
        print(f"native benchmark helper stage refused: {error}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(_canonical_bytes(result))
    return 0


# expose one direct executable entrypoint
if __name__ == "__main__":
    raise SystemExit(main())
