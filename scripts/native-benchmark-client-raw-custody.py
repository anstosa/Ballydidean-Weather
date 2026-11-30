#!/usr/bin/env python3
"""Retain master-side benchmark-controller stdout before interpreting it."""

import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path

CONTRACT = "weather-native-benchmark-client-raw-custody/v1"
MANIFEST = "weather-native-benchmark-client-raw-manifest/v1"
INTENT = "weather-native-benchmark-client-raw-intent/v1"
RESULT = "weather-native-benchmark-client-raw-result/v1"
MAX_OUTPUTS = 4095
MAX_RAW_BYTES = 1024 * 1024
MAX_TOTAL_RAW_BYTES = 64 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024
IDENTITY_KEYS = {
    "captureId",
    "fixtureId",
    "sourceBindingSha256",
    "clientReceiptSha256",
    "controllerSha256",
}
DIGEST = re.compile(r"[0-9a-f]{64}")
CAPTURE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
FIXTURE_ID = re.compile(r"rust-rewrite-[0-9a-f]{16}")


class RawCustodyError(RuntimeError):
    """Report one unsafe, incomplete, or inconsistent capture."""


# encode one canonical document
def canonical_bytes(value):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


# compute one byte identity
def sha256(value):
    return hashlib.sha256(value).hexdigest()


# validate the closed capture identity
def validate_identity(value):
    if (
        not isinstance(value, dict)
        or set(value) != IDENTITY_KEYS
        or not isinstance(value.get("captureId"), str)
        or CAPTURE_ID.fullmatch(value["captureId"]) is None
        or not isinstance(value.get("fixtureId"), str)
        or FIXTURE_ID.fullmatch(value["fixtureId"]) is None
        or any(
            not isinstance(value.get(key), str) or DIGEST.fullmatch(value[key]) is None
            for key in (
                "sourceBindingSha256",
                "clientReceiptSha256",
                "controllerSha256",
            )
        )
    ):
        raise RawCustodyError("raw custody identity differs")
    return dict(value)


# compare one pinned root identity
def root_identity(metadata):
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_uid,
        metadata.st_gid,
        metadata.st_nlink,
    )


# compare one immutable leaf identity without read-side access time
def leaf_identity(metadata):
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


# pin one existing canonical owner-private root
def open_root(root):
    path = Path(root)
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise RawCustodyError("raw custody root must be canonical and absolute")
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    metadata = os.fstat(descriptor)
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or stat.S_IMODE(metadata.st_mode) != 0o700
    ):
        os.close(descriptor)
        raise RawCustodyError("raw custody root must be owner-private 0700")
    return path, descriptor, root_identity(metadata)


# revalidate both the selected path and pinned descriptor
def revalidate_root(path, descriptor, opening):
    if (
        path.resolve(strict=True) != path
        or root_identity(os.stat(path, follow_symlinks=False)) != opening
        or root_identity(os.fstat(descriptor)) != opening
    ):
        raise RawCustodyError("raw custody root changed during operation")


# publish one create-once private leaf and synchronize membership
def create_once(descriptor, name, value):
    leaf = os.open(
        name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
        dir_fd=descriptor,
    )
    try:
        offset = 0
        # write every byte before making later records possible
        while offset < len(value):
            written = os.write(leaf, value[offset:])
            # stop rather than spin on an incomplete filesystem write
            if written <= 0:
                raise RawCustodyError("raw custody leaf write was incomplete")
            offset += written
        os.fsync(leaf)
        metadata = os.fstat(leaf)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != os.geteuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600
            or metadata.st_nlink != 1
            or metadata.st_size != len(value)
        ):
            raise RawCustodyError("raw custody leaf identity differs")
    finally:
        os.close(leaf)
    os.fsync(descriptor)


# read one stable bounded private leaf
def read_leaf(descriptor, name, maximum):
    leaf = os.open(
        name,
        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY,
        dir_fd=descriptor,
    )
    try:
        before = os.fstat(leaf)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.geteuid()
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_nlink != 1
            or not 0 < before.st_size <= maximum
        ):
            raise RawCustodyError(f"raw custody leaf {name} is unsafe")
        chunks = []
        remaining = maximum + 1
        # never allocate beyond the selected cap plus one byte
        while remaining > 0:
            chunk = os.read(leaf, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        value = b"".join(chunks)
        if (
            leaf_identity(os.fstat(leaf)) != leaf_identity(before)
            or leaf_identity(os.stat(name, dir_fd=descriptor, follow_symlinks=False))
            != leaf_identity(before)
            or len(value) != before.st_size
            or len(value) > maximum
        ):
            raise RawCustodyError(f"raw custody leaf {name} changed while read")
        return value
    finally:
        os.close(leaf)


# parse one exact canonical JSON leaf
def read_json(descriptor, name):
    raw = read_leaf(descriptor, name, MAX_JSON_BYTES)
    try:
        value = json.loads(raw)
        canonical = canonical_bytes(value)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise RawCustodyError(f"raw custody leaf {name} is not JSON") from error
    # reject alternate or duplicate-member encodings
    if canonical != raw:
        raise RawCustodyError(f"raw custody leaf {name} is not canonical")
    return value, raw


# derive all fixed names for one output ordinal
def names(ordinal):
    prefix = f"{ordinal:04d}"
    return f"{prefix}.intent.json", f"{prefix}.raw.bin", f"{prefix}.result.json"


# validate all prior records and exact directory membership
def inspect(descriptor, identity):
    members = set(os.listdir(descriptor))
    if len(members) > 1 + (3 * MAX_OUTPUTS):
        raise RawCustodyError("raw custody root exceeds its member bound")
    if "manifest.json" not in members:
        if members:
            raise RawCustodyError("raw custody root has foreign members")
        return {"records": [], "totalRawBytes": 0}
    manifest, _ = read_json(descriptor, "manifest.json")
    if manifest != {"contractVersion": MANIFEST, **identity}:
        raise RawCustodyError("raw custody manifest identity differs")
    expected = {"manifest.json"}
    records = []
    total = 0
    previous = None
    ordinal = 0
    # replay one exact linked prefix
    while True:
        if ordinal >= MAX_OUTPUTS:
            if names(ordinal)[0] in members:
                raise RawCustodyError("raw custody output count exceeds its bound")
            break
        intent_name, raw_name, result_name = names(ordinal)
        if intent_name not in members:
            break
        expected.add(intent_name)
        intent, intent_raw = read_json(descriptor, intent_name)
        if (
            not isinstance(intent, dict)
            or type(intent.get("ordinal")) is not int
            or intent
            != {
                "contractVersion": INTENT,
                "identitySha256": sha256(canonical_bytes(identity)),
                "ordinal": ordinal,
                "phase": intent.get("phase"),
                "previousResultSha256": previous,
            }
            or intent.get("phase") not in ("start", "sample", "stop")
        ):
            raise RawCustodyError("raw custody intent differs")
        # apply the same phase and incomplete-stop gate to every retained record
        require_next(records, intent["phase"])
        # a crash after stdout publication still leaves an unmatched intent
        if result_name not in members:
            if raw_name in members:
                read_leaf(descriptor, raw_name, MAX_RAW_BYTES)
                expected.add(raw_name)
            if members != expected:
                raise RawCustodyError(
                    "raw custody unmatched intent has foreign members"
                )
            return {"records": records, "totalRawBytes": total, "unmatched": True}
        expected.add(result_name)
        result, result_raw = read_json(descriptor, result_name)
        required = {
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
        if (
            not isinstance(result, dict)
            or set(result) != required
            or result["contractVersion"] != RESULT
            or result["intentSha256"] != sha256(intent_raw)
            or type(result["ordinal"]) is not int
            or result["ordinal"] != ordinal
            or result["phase"] != intent["phase"]
            or result["previousResultSha256"] != previous
            or type(result["completed"]) is not bool
            or type(result["rawStored"]) is not bool
            or type(result["rawBytes"]) is not int
            or result["rawBytes"] < 0
            or not isinstance(result["rawSha256"], str)
            or DIGEST.fullmatch(result["rawSha256"]) is None
            or not isinstance(result["stderrSha256"], str)
            or DIGEST.fullmatch(result["stderrSha256"]) is None
            or result["status"]
            not in ("success", "failed", "timeout", "limit-exceeded")
            or (result["exitCode"] is not None and type(result["exitCode"]) is not int)
            or result["completed"] != (result["status"] == "success")
        ):
            raise RawCustodyError("raw custody result differs")
        limited = result["rawBytes"] > MAX_RAW_BYTES or (
            total + result["rawBytes"] > MAX_TOTAL_RAW_BYTES
        )
        # replay the exact storage and terminal classification policy
        if (
            result["rawStored"] != (result["rawBytes"] > 0 and not limited)
            or (result["status"] == "limit-exceeded") != limited
            or (result["status"] == "timeout" and result["exitCode"] is not None)
            or (result["status"] == "failed" and result["exitCode"] is None)
            or (result["rawBytes"] == 0 and result["rawSha256"] != sha256(b""))
        ):
            raise RawCustodyError("raw custody storage classification differs")
        # reopen each retained raw output through the pinned directory
        if result["rawStored"]:
            expected.add(raw_name)
            raw = read_leaf(descriptor, raw_name, MAX_RAW_BYTES)
            if len(raw) != result["rawBytes"] or sha256(raw) != result["rawSha256"]:
                raise RawCustodyError("raw custody stdout digest differs")
            total += len(raw)
            if total > MAX_TOTAL_RAW_BYTES:
                raise RawCustodyError("raw custody aggregate stdout exceeds its bound")
        elif raw_name in members:
            raise RawCustodyError("raw custody unexpected stdout leaf")
        if result["completed"] != (
            result["exitCode"] == 0
            and result["rawStored"]
            and result["rawBytes"] > 0
            and result["stderrSha256"] == sha256(b"")
        ):
            raise RawCustodyError("raw custody completion classification differs")
        previous = sha256(result_raw)
        records.append({"result": result, "resultSha256": previous})
        ordinal += 1
    if members != expected:
        raise RawCustodyError("raw custody root has foreign members")
    return {"records": records, "totalRawBytes": total}


# require the only admitted phase progression
def require_next(records, phase):
    if (
        phase not in ("start", "sample", "stop")
        or len(records) >= MAX_OUTPUTS
        or (phase != "stop" and len(records) == MAX_OUTPUTS - 1)
    ):
        raise RawCustodyError("raw custody phase or count differs")
    if not records:
        if phase != "start":
            raise RawCustodyError("raw custody first phase must be start")
        return
    last = records[-1]["result"]
    if not last["completed"]:
        raise RawCustodyError("raw custody prior output is incomplete")
    if last["phase"] == "stop":
        raise RawCustodyError("raw custody capture is already terminal")
    if phase == "start":
        raise RawCustodyError("raw custody phase progression differs")


# normalize one controller adapter result
def execute_once(execute):
    try:
        output = execute()
    except subprocess.TimeoutExpired as error:
        stdout = b"" if error.stdout is None else error.stdout
        stderr = b"" if error.stderr is None else error.stderr
        # preserve only exact byte captures on timeout
        if type(stdout) is not bytes or type(stderr) is not bytes:
            raise RawCustodyError("controller timeout bytes differ") from error
        return stdout, stderr, None, "timeout"
    # admit exactly one completed subprocess result and integer exit status
    if (
        type(output) is not subprocess.CompletedProcess
        or type(output.returncode) is not int
    ):
        raise RawCustodyError("controller execution result differs")
    if type(output.stdout) is not bytes or type(output.stderr) is not bytes:
        raise RawCustodyError("controller execution bytes differ")
    return output.stdout, output.stderr, output.returncode, "completed"


# acquire the cooperative directory lock without waiting behind another execution
def lock_root(descriptor, operation):
    try:
        fcntl.flock(descriptor, operation | fcntl.LOCK_NB)
    except BlockingIOError as error:
        raise RawCustodyError("raw custody root is busy") from error


# retain one exact response before its caller interprets it
def record_controller_output(root, identity, phase, execute):
    identity = validate_identity(identity)
    if not callable(execute):
        raise RawCustodyError("controller execute adapter must be callable")
    path, descriptor, opening = open_root(root)
    try:
        lock_root(descriptor, fcntl.LOCK_EX)
        revalidate_root(path, descriptor, opening)
        state = inspect(descriptor, identity)
        if state.get("unmatched"):
            raise RawCustodyError("raw custody has an unmatched intent")
        require_next(state["records"], phase)
        # bind the exact first capture before any execution
        if not state["records"] and "manifest.json" not in os.listdir(descriptor):
            create_once(
                descriptor,
                "manifest.json",
                canonical_bytes({"contractVersion": MANIFEST, **identity}),
            )
            state = inspect(descriptor, identity)
        require_next(state["records"], phase)
        ordinal = len(state["records"])
        intent_name, raw_name, result_name = names(ordinal)
        previous = state["records"][-1]["resultSha256"] if state["records"] else None
        intent = {
            "contractVersion": INTENT,
            "identitySha256": sha256(canonical_bytes(identity)),
            "ordinal": ordinal,
            "phase": phase,
            "previousResultSha256": previous,
        }
        intent_raw = canonical_bytes(intent)
        create_once(descriptor, intent_name, intent_raw)
        revalidate_root(path, descriptor, opening)
        # an unclassified callback failure intentionally leaves the durable intent unmatched
        try:
            stdout, stderr, exit_code, execution_status = execute_once(execute)
        except BaseException:
            # preserve the unmatched intent while still detecting root replacement
            revalidate_root(path, descriptor, opening)
            raise
        # re-admit the exact incomplete prefix before publishing any captured bytes
        revalidate_root(path, descriptor, opening)
        interim = inspect(descriptor, identity)
        if interim != {**state, "unmatched": True}:
            raise RawCustodyError("raw custody prefix changed during execution")
        raw_stored = (
            0 < len(stdout) <= MAX_RAW_BYTES
            and state["totalRawBytes"] + len(stdout) <= MAX_TOTAL_RAW_BYTES
        )
        if raw_stored:
            create_once(descriptor, raw_name, stdout)
        limited = len(stdout) > MAX_RAW_BYTES or (
            state["totalRawBytes"] + len(stdout) > MAX_TOTAL_RAW_BYTES
        )
        completed = (
            execution_status == "completed"
            and exit_code == 0
            and raw_stored
            and stderr == b""
        )
        status = (
            "success"
            if completed
            else "limit-exceeded"
            if limited
            else "timeout"
            if execution_status == "timeout"
            else "failed"
        )
        result = {
            "completed": completed,
            "contractVersion": RESULT,
            "exitCode": exit_code,
            "intentSha256": sha256(intent_raw),
            "ordinal": ordinal,
            "phase": phase,
            "previousResultSha256": previous,
            "rawBytes": len(stdout),
            "rawSha256": sha256(stdout),
            "rawStored": raw_stored,
            "status": status,
            "stderrSha256": sha256(stderr),
        }
        result_raw = canonical_bytes(result)
        create_once(descriptor, result_name, result_raw)
        revalidate_root(path, descriptor, opening)
        final = inspect(descriptor, identity)
        # prove the exact published tail and unchanged prior result chain
        if final["records"] != [
            *state["records"],
            {"result": result, "resultSha256": sha256(result_raw)},
        ]:
            raise RawCustodyError("raw custody chain changed during publication")
        return {
            "contractVersion": CONTRACT,
            "nativeEligible": False,
            "officialTarget": None,
            "result": result,
            "rawOutput": stdout if raw_stored else None,
        }
    finally:
        os.close(descriptor)


# return exact raw responses only after one clean terminal stop
def read_completed_controller_outputs(root, identity):
    identity = validate_identity(identity)
    path, descriptor, opening = open_root(root)
    try:
        lock_root(descriptor, fcntl.LOCK_SH)
        revalidate_root(path, descriptor, opening)
        state = inspect(descriptor, identity)
        records = state["records"]
        if (
            state.get("unmatched")
            or not records
            or records[-1]["result"]["phase"] != "stop"
            or not all(record["result"]["completed"] for record in records)
        ):
            raise RawCustodyError("raw custody capture is not complete")
        outputs = []
        digests = []
        # reopen exact raw leaves after validating their complete linked chain
        for ordinal, record in enumerate(records):
            raw = read_leaf(descriptor, names(ordinal)[1], MAX_RAW_BYTES)
            digest = record["result"]["rawSha256"]
            # verify the second read against the independent retained result
            if len(raw) != record["result"]["rawBytes"] or sha256(raw) != digest:
                raise RawCustodyError("raw custody stdout changed after replay")
            outputs.append(raw)
            digests.append(digest)
        # refuse any result chain or membership drift during the closing read
        if inspect(descriptor, identity) != state:
            raise RawCustodyError("raw custody chain changed after replay")
        revalidate_root(path, descriptor, opening)
        return {
            "contractVersion": CONTRACT,
            "nativeEligible": False,
            "officialTarget": None,
            "rawOutputs": outputs,
            "rawOutputSha256s": digests,
        }
    finally:
        os.close(descriptor)
