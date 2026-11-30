#!/usr/bin/env python3
"""Resolve an approved native benchmark fixture retention extension."""

import json
import os
import re
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

KIND = "weather-native-rust-rewrite-retention-extension"
RUNTIME_DIRECTORY_PREFIX = "weather-native-benchmark-"
SIDECAR_NAME = "retention-extension.json"
ORIGINAL_RETENTION_SECONDS = 24 * 60 * 60
EXTENSION_SECONDS = 48 * 60 * 60
MAX_SIDECAR_BYTES = 16 * 1024
STORAGE_CHANGE = "retention-only-no-growth"
_FIXTURE_ID_PATTERN = re.compile(r"rust-rewrite-[0-9a-f]{16}")
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
_TIMESTAMP_PATTERN = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
)
_EXPECTED_KEYS = {
    "approvalAuthority",
    "approvedAt",
    "expiresAt",
    "expiryTimerName",
    "extensionSeconds",
    "fixtureId",
    "fixtureRoot",
    "kind",
    "markerSha256",
    "previousApprovedCapSha256",
    "previousExpiresAt",
    "schemaVersion",
    "storageChange",
}


class RetentionExtensionError(RuntimeError):
    """Report a retention sidecar that cannot safely authorize an extension."""


def _fail(message):
    # keep one fail-closed error type
    raise RetentionExtensionError(message)


def _utc_datetime(value, label):
    # require an aware datetime
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        _fail(f"{label} must be a timezone-aware datetime")
    normalized = value.astimezone(timezone.utc)
    # require canonical second precision
    if normalized.microsecond != 0:
        _fail(f"{label} must use whole-second precision")
    return normalized


def _format_timestamp(value):
    # render the contract timestamp
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_timestamp(value, label):
    # require the canonical UTC spelling
    if not isinstance(value, str) or _TIMESTAMP_PATTERN.fullmatch(value) is None:
        _fail(f"{label} must be a canonical UTC timestamp")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError as error:
        raise RetentionExtensionError(
            f"{label} is not a valid UTC timestamp"
        ) from error


def _validated_owner(authority_owner):
    # require one explicit uid and gid
    if not isinstance(authority_owner, tuple) or len(authority_owner) != 2:
        _fail("authority_owner must be a (uid, gid) tuple")
    uid, gid = authority_owner
    # reject booleans and invalid ids
    if type(uid) is not int or type(gid) is not int or uid < 0 or gid < 0:
        _fail("authority_owner must contain non-negative integer ids")
    return uid, gid


def _validated_sha256(value, label):
    # require one lowercase digest
    if not isinstance(value, str) or _SHA256_PATTERN.fullmatch(value) is None:
        _fail(f"{label} must be a lowercase SHA-256 digest")
    return value


def _validated_fixture_root(fixture_root):
    # require an absolute lexical path
    if not isinstance(fixture_root, Path) or not fixture_root.is_absolute():
        _fail("fixture_root must be an absolute Path")
    # reject lexical traversal
    if Path(os.path.normpath(os.fspath(fixture_root))) != fixture_root:
        _fail("fixture_root must be normalized")
    return fixture_root


def _stat_signature(metadata):
    # capture identity and mutation-sensitive fields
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


def _same_stat(left, right, label):
    # reject replacement or mutation
    if _stat_signature(left) != _stat_signature(right):
        _fail(f"{label} changed while it was being validated")


def _open_directory(path, *, dir_fd=None):
    # open without following the final path component
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        return os.open(path, flags, dir_fd=dir_fd)
    except OSError as error:
        raise RetentionExtensionError(
            f"cannot securely open directory {path!s}"
        ) from error


def _validated_runtime_base(runtime_base):
    # require an absolute Path
    if not isinstance(runtime_base, Path) or not runtime_base.is_absolute():
        _fail("runtime_base must be an absolute Path")
    try:
        resolved = runtime_base.resolve(strict=True)
        metadata = os.stat(runtime_base, follow_symlinks=False)
    except OSError as error:
        raise RetentionExtensionError(
            "runtime_base must be an existing canonical directory"
        ) from error
    # reject aliases and non-directories
    if resolved != runtime_base or not stat.S_ISDIR(metadata.st_mode):
        _fail("runtime_base must be an existing canonical directory")
    descriptor = _open_directory(runtime_base)
    opened = os.fstat(descriptor)
    try:
        _same_stat(metadata, opened, "runtime_base")
    except RetentionExtensionError:
        os.close(descriptor)
        raise
    return descriptor, opened


def _close_validated_runtime_base(descriptor, before, runtime_base):
    # revalidate both the handle and its canonical name
    try:
        after_handle = os.fstat(descriptor)
        after_name = os.stat(runtime_base, follow_symlinks=False)
        _same_stat(before, after_handle, "runtime_base")
        _same_stat(before, after_name, "runtime_base")
    except OSError as error:
        raise RetentionExtensionError(
            "runtime_base changed during validation"
        ) from error
    finally:
        # close the trusted base handle
        os.close(descriptor)


def _validated_runtime_directory(base_fd, name, owner):
    # inspect without following a directory symlink
    try:
        before = os.stat(name, dir_fd=base_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise RetentionExtensionError(
            "cannot inspect retention runtime directory"
        ) from error
    # require one private directory
    if not stat.S_ISDIR(before.st_mode):
        _fail("retention runtime path must be a directory without symlinks")
    if stat.S_IMODE(before.st_mode) != 0o700 or (before.st_uid, before.st_gid) != owner:
        _fail("retention runtime directory must be mode 0700 with the authority owner")
    descriptor = _open_directory(name, dir_fd=base_fd)
    opened = os.fstat(descriptor)
    try:
        _same_stat(before, opened, "retention runtime directory")
    except RetentionExtensionError:
        os.close(descriptor)
        raise
    return descriptor, before


def _validated_file_metadata(metadata, owner):
    # require a private single-link regular file
    if not stat.S_ISREG(metadata.st_mode):
        _fail("retention extension sidecar must be a regular file without symlinks")
    if (
        stat.S_IMODE(metadata.st_mode) != 0o600
        or (metadata.st_uid, metadata.st_gid) != owner
    ):
        _fail("retention extension sidecar must be mode 0600 with the authority owner")
    if metadata.st_nlink != 1:
        _fail("retention extension sidecar must have exactly one link")
    # bound the authority document
    if metadata.st_size <= 0 or metadata.st_size > MAX_SIDECAR_BYTES:
        _fail("retention extension sidecar has an invalid size")


def _read_bounded(descriptor):
    # read at most one byte beyond the contract limit
    chunks = []
    remaining = MAX_SIDECAR_BYTES + 1
    while remaining > 0:
        chunk = os.read(descriptor, min(4096, remaining))
        # stop only at regular-file eof
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    payload = b"".join(chunks)
    # reject concurrent growth
    if len(payload) > MAX_SIDECAR_BYTES:
        _fail("retention extension sidecar exceeds its size limit")
    return payload


def _read_stable_sidecar(runtime_fd, owner):
    # inspect without following a sidecar symlink
    try:
        before = os.stat(SIDECAR_NAME, dir_fd=runtime_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise RetentionExtensionError(
            "cannot inspect retention extension sidecar"
        ) from error
    _validated_file_metadata(before, owner)
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(SIDECAR_NAME, flags, dir_fd=runtime_fd)
    except OSError as error:
        raise RetentionExtensionError(
            "cannot securely open retention extension sidecar"
        ) from error
    try:
        opened = os.fstat(descriptor)
        _same_stat(before, opened, "retention extension sidecar")
        payload = _read_bounded(descriptor)
        after_read = os.fstat(descriptor)
        _same_stat(opened, after_read, "retention extension sidecar")
    finally:
        # close the nofollow handle
        os.close(descriptor)
    try:
        after_name = os.stat(SIDECAR_NAME, dir_fd=runtime_fd, follow_symlinks=False)
    except OSError as error:
        raise RetentionExtensionError(
            "retention extension sidecar disappeared"
        ) from error
    _same_stat(before, after_name, "retention extension sidecar")
    return payload


def _reject_constant(value):
    # reject non-standard json numbers
    _fail(f"retention extension sidecar contains invalid number {value}")


def _object_without_duplicates(pairs):
    # build each object exactly once
    result = {}
    for key, value in pairs:
        # reject ambiguous duplicate authority
        if key in result:
            _fail(f"retention extension sidecar repeats key {key!r}")
        result[key] = value
    return result


def _parse_canonical_json(raw):
    # require utf-8 json with closed duplicate handling
    try:
        payload = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_object_without_duplicates,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RetentionExtensionError(
            "retention extension sidecar is not valid JSON"
        ) from error
    # require one top-level object
    if not isinstance(payload, dict):
        _fail("retention extension sidecar must be a JSON object")
    canonical = (
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        + b"\n"
    )
    # reject alternate encodings of the authority record
    if raw != canonical:
        _fail("retention extension sidecar must use canonical JSON encoding")
    return payload


def _validate_contract(
    payload,
    fixture_id,
    fixture_root,
    marker_sha256,
    approval_sha256,
    approved_at,
    original_expiry,
):
    # require the closed authority schema
    if set(payload) != _EXPECTED_KEYS:
        _fail("retention extension sidecar does not use the exact closed schema")
    expected_timer = f"weather-native-fixture-expiry-{fixture_id}-extension48h.timer"
    expected_expiry = original_expiry + timedelta(seconds=EXTENSION_SECONDS)
    expected_values = {
        "approvalAuthority": "ansel",
        "approvedAt": payload["approvedAt"],
        "expiresAt": _format_timestamp(expected_expiry),
        "expiryTimerName": expected_timer,
        "extensionSeconds": EXTENSION_SECONDS,
        "fixtureId": fixture_id,
        "fixtureRoot": str(fixture_root),
        "kind": KIND,
        "markerSha256": marker_sha256,
        "previousApprovedCapSha256": approval_sha256,
        "previousExpiresAt": _format_timestamp(original_expiry),
        "schemaVersion": 1,
        "storageChange": STORAGE_CHANGE,
    }
    # require exact json scalar types
    for field, expected in expected_values.items():
        # reject bool-as-int and other type coercions
        if type(payload[field]) is not type(expected):
            _fail(f"retention extension field {field!r} has the wrong JSON type")
    # reject any changed identity or authority field
    if payload != expected_values:
        _fail("retention extension sidecar does not match the exact approved authority")
    parsed_approved = _parse_timestamp(payload["approvedAt"], "approvedAt")
    parsed_previous_expiry = _parse_timestamp(
        payload["previousExpiresAt"], "previousExpiresAt"
    )
    parsed_expiry = _parse_timestamp(payload["expiresAt"], "expiresAt")
    # require extension approval during the original retention window
    if not approved_at <= parsed_approved < original_expiry:
        _fail("retention extension approval is outside the original 24-hour window")
    # independently preserve exact duration semantics
    if (
        parsed_previous_expiry != original_expiry
        or parsed_expiry - original_expiry != timedelta(seconds=EXTENSION_SECONDS)
    ):
        _fail(
            "retention extension expiry does not preserve the approved 48-hour duration"
        )
    return parsed_expiry


def read_retention_authority(
    fixture_id,
    fixture_root,
    marker_sha256,
    approval_sha256,
    approved_at,
    original_expiry,
    *,
    runtime_base=Path("/run"),
    authority_owner=(0, 0),
):
    """Return the effective expiry and exact optional retained sidecar bytes."""
    # validate caller identity before consulting ambient state
    if (
        not isinstance(fixture_id, str)
        or _FIXTURE_ID_PATTERN.fullmatch(fixture_id) is None
    ):
        _fail("fixture_id must use the rust rewrite fixture identity format")
    fixture_root = _validated_fixture_root(fixture_root)
    marker_sha256 = _validated_sha256(marker_sha256, "marker_sha256")
    approval_sha256 = _validated_sha256(approval_sha256, "approval_sha256")
    approved_at = _utc_datetime(approved_at, "approved_at")
    original_expiry = _utc_datetime(original_expiry, "original_expiry")
    owner = _validated_owner(authority_owner)
    # require the exact original 24-hour cap window
    if original_expiry - approved_at != timedelta(seconds=ORIGINAL_RETENTION_SECONDS):
        _fail("approved_at and original_expiry must define the original 24-hour window")
    base_fd, base_before = _validated_runtime_base(runtime_base)
    runtime_name = f"{RUNTIME_DIRECTORY_PREFIX}{fixture_id}"
    runtime_fd = None
    try:
        runtime = _validated_runtime_directory(base_fd, runtime_name, owner)
        # preserve the original expiry when no runtime authority exists
        if runtime is None:
            return original_expiry, None
        runtime_fd, runtime_before = runtime
        raw = _read_stable_sidecar(runtime_fd, owner)
        runtime_after = os.fstat(runtime_fd)
        _same_stat(runtime_before, runtime_after, "retention runtime directory")
        runtime_named_after = os.stat(
            runtime_name, dir_fd=base_fd, follow_symlinks=False
        )
        _same_stat(runtime_before, runtime_named_after, "retention runtime directory")
        # preserve the original expiry when the sidecar is stably absent
        if raw is None:
            return original_expiry, None
        payload = _parse_canonical_json(raw)
        effective = _validate_contract(
            payload,
            fixture_id,
            fixture_root,
            marker_sha256,
            approval_sha256,
            approved_at,
            original_expiry,
        )
        return effective, raw
    except OSError as error:
        raise RetentionExtensionError(
            "retention extension authority changed during validation"
        ) from error
    finally:
        # close trusted directory handles
        if runtime_fd is not None:
            os.close(runtime_fd)
        _close_validated_runtime_base(base_fd, base_before, runtime_base)


# expose the expiry alone to existing authority gate consumers
def effective_retention_expiry(
    fixture_id,
    fixture_root,
    marker_sha256,
    approval_sha256,
    approved_at,
    original_expiry,
    *,
    runtime_base=Path("/run"),
    authority_owner=(0, 0),
):
    expiry, _ = read_retention_authority(
        fixture_id,
        fixture_root,
        marker_sha256,
        approval_sha256,
        approved_at,
        original_expiry,
        runtime_base=runtime_base,
        authority_owner=authority_owner,
    )
    return expiry
