#!/usr/bin/env python3
"""Renew one exact read-only Blueberry live receipt without retaining phase state."""

import datetime
import hashlib
import json
import math
import os
import resource
import shlex
import stat
import subprocess
import tempfile
from pathlib import Path

CONTRACT_VERSION = "weather-native-cold-live-renewal/v1"
FAILURE_CONTRACT_VERSION = "weather-native-cold-live-renewal-failure/v1"
LIVE_CONTRACT_VERSION = "weather-backend-direct-live-observation/v1"
COLLECTOR_SHA256 = "7c774ed13e101855d4b8269f2aa3e87d2d5cf91c6f4bc5c03943a0b22983bb7e"
GENESIS_SHA256 = "7d912b1d7cbd36cb6d835ae18b72fd13680d7de19c32fb79471dbabd07bd4d44"
SOURCE_RELEASE_COMMIT = "0bccbaf28de39b68a11f24e09661f1edf842c105"
SCHEMA_RELEASE_COMMIT = "7e045d5bc69969e9247440ce3b70744e1f9ef6c4"
SSH_HOST_ALIAS = "blueberry"
SSH_PATH = "/usr/bin/ssh"
REMOTE_PYTHON = "/usr/bin/python3"
REMOTE_SUDO = "/usr/bin/sudo"
SUDO_PASSWORD_FILE = Path.home() / ".config/ansel/host-login.env"
MAX_COLLECTOR_BYTES = 1024 * 1024
MAX_GENESIS_BYTES = 1024 * 1024
MAX_STDOUT_BYTES = 64 * 1024
MAX_STDERR_BYTES = 16 * 1024
MAX_SECRET_BYTES = 4096
COMMAND_TIMEOUT_SECONDS = 120
MAX_RECEIPT_AGE_SECONDS = 600
CAPTURE_FIELDS = {"capturedStartedAt", "capturedCompletedAt"}
ENRICHMENT_FIELDS = {
    "collectorSha256",
    "schemaReleaseCommit",
    "sourceReleaseCommit",
    "sshHostAlias",
}
ORIGINAL_COLLECTOR_KEYS = {
    "allIdentitiesStable",
    "capturedCompletedAt",
    "capturedStartedAt",
    "containers",
    "contractVersion",
    "evidenceClass",
    "host",
    "migrationCount",
    "migrationLedgerSha256",
    "observedReleaseEnvironmentSha256",
    "readOnly",
    "release",
    "releaseImages",
    "schemaRelease",
}
ENRICHED_RECEIPT_KEYS = ORIGINAL_COLLECTOR_KEYS | ENRICHMENT_FIELDS
REMOTE_WRAPPER = """import hashlib,sys
raw=sys.stdin.buffer.read(int(sys.argv[2])+1)
# reject source bytes before compiling them
if not 0 < len(raw) <= int(sys.argv[2]) or hashlib.sha256(raw).hexdigest() != sys.argv[1]:
    raise SystemExit(91)
code=compile(raw,"<pinned-blueberry-live-collector>","exec",dont_inherit=True)
exec(code,{"__name__":"__main__"})
"""


class RenewalError(RuntimeError):
    """Report one fail-closed live-renewal error without secret diagnostics."""

    # retain only an explicitly sanitized failure projection for outer custody
    def __init__(self, message, *, failure=None):
        super().__init__(message)
        self.failure = failure


# reject one renewal invariant consistently
def require(condition, message):
    # fail closed without including remote or secret-controlled values
    if not condition:
        raise RenewalError(message)


# digest one exact byte sequence
def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


# encode one canonical receipt byte sequence
def canonical_bytes(value):
    try:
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
    except (TypeError, ValueError, RecursionError) as error:
        raise RenewalError("live receipt cannot be canonically encoded") from error


# reject duplicate JSON members while decoding independent bytes
def _strict_object(pairs):
    value = {}
    # retain every member exactly once
    for key, member in pairs:
        if key in value:
            raise RenewalError("live receipt contains duplicate JSON members")
        value[key] = member
    return value


# reject nonfinite constants admitted by Python's JSON decoder
def _strict_constant(_value):
    raise RenewalError("live receipt contains a nonfinite number")


# reject finite-overflow floats recursively
def _require_finite(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise RenewalError("live receipt contains a nonfinite number")
    # inspect every array member recursively
    if isinstance(value, list):
        for member in value:
            _require_finite(member)
    # inspect every object value recursively
    elif isinstance(value, dict):
        for member in value.values():
            _require_finite(member)


# parse one bounded strict UTF-8 JSON object
def parse_json_object(raw, maximum_bytes, label):
    require(
        type(raw) is bytes and 0 < len(raw) <= maximum_bytes,
        f"{label} byte boundary differs",
    )
    try:
        text = raw.decode("utf-8", errors="strict")
        value = json.loads(
            text,
            object_pairs_hook=_strict_object,
            parse_constant=_strict_constant,
        )
        _require_finite(value)
    except RenewalError:
        raise
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise RenewalError(f"{label} is not strict UTF-8 JSON") from error
    require(isinstance(value, dict), f"{label} is not one JSON object")
    return value


# parse one timezone-bearing UTC capture timestamp
def parse_timestamp(value, label):
    require(isinstance(value, str), f"{label} timestamp is missing")
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise RenewalError(f"{label} timestamp is invalid") from error
    require(parsed.tzinfo is not None, f"{label} timestamp lacks timezone")
    return parsed.astimezone(datetime.timezone.utc)


# project every identity field except the two fresh capture clocks
def stable_live_identity(receipt):
    require(isinstance(receipt, dict), "live receipt identity is missing")
    return {key: value for key, value in receipt.items() if key not in CAPTURE_FIELDS}


# read one canonical owner-private sudo password without exposing it
def read_sudo_password(path):
    path = Path(path)
    require(
        path == SUDO_PASSWORD_FILE and path.is_absolute(),
        "sudo password path differs",
    )
    try:
        require(
            path.resolve(strict=True) == path, "sudo password path is not canonical"
        )
        parent = path.parent.stat(follow_symlinks=False)
        metadata = path.stat(follow_symlinks=False)
    except OSError as error:
        raise RenewalError("sudo password file is unavailable") from error
    invoking_uid = os.geteuid()
    invoking_gid = os.getegid()
    require(
        stat.S_ISDIR(parent.st_mode)
        and (parent.st_uid, parent.st_gid) == (invoking_uid, invoking_gid)
        and stat.S_IMODE(parent.st_mode) == 0o700,
        "sudo password directory authority differs",
    )
    require(
        stat.S_ISREG(metadata.st_mode)
        and not stat.S_ISLNK(metadata.st_mode)
        and (metadata.st_uid, metadata.st_gid) == (invoking_uid, invoking_gid)
        and stat.S_IMODE(metadata.st_mode) == 0o600
        and metadata.st_nlink == 1
        and 0 < metadata.st_size <= MAX_SECRET_BYTES,
        "sudo password file authority differs",
    )
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        opened = os.fstat(descriptor)
        chunks = []
        remaining = opened.st_size
        # consume the exact pinned file size without following replacements
        while remaining:
            chunk = os.read(descriptor, min(remaining, 4096))
            require(bool(chunk), "sudo password file ended early")
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        final = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    require(
        (
            opened.st_dev,
            opened.st_ino,
            opened.st_mode,
            opened.st_uid,
            opened.st_gid,
            opened.st_nlink,
            opened.st_size,
            opened.st_mtime_ns,
            opened.st_ctime_ns,
        )
        == (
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
        == (
            final.st_dev,
            final.st_ino,
            final.st_mode,
            final.st_uid,
            final.st_gid,
            final.st_nlink,
            final.st_size,
            final.st_mtime_ns,
            final.st_ctime_ns,
        ),
        "sudo password file changed while read",
    )
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise RenewalError("sudo password file encoding differs") from None
    active = [
        line
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    require(
        len(active) == 1 and active[0].startswith("ANSEL_HOST_PASSWORD="),
        "sudo password file schema differs",
    )
    try:
        parts = shlex.split(active[0].split("=", 1)[1], comments=False, posix=True)
    except ValueError as error:
        raise RenewalError("sudo password value encoding differs") from error
    require(len(parts) == 1, "sudo password value encoding differs")
    password = parts[0].encode("utf-8")
    require(
        0 < len(password) <= 1024
        and b"\n" not in password
        and b"\r" not in password
        and b"\x00" not in password,
        "sudo password value boundary differs",
    )
    return password


# construct the only reviewed SSH and remote sudo command
def build_live_renewal_command():
    remote = shlex.join(
        [
            REMOTE_SUDO,
            "-k",
            "-S",
            "-p",
            "",
            "--",
            REMOTE_PYTHON,
            "-c",
            REMOTE_WRAPPER,
            COLLECTOR_SHA256,
            str(MAX_COLLECTOR_BYTES),
        ]
    )
    return (
        SSH_PATH,
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=10",
        SSH_HOST_ALIAS,
        remote,
    )


# execute one fixed bounded SSH subprocess
def execute_live_renewal(argv, input_bytes, timeout_seconds):
    # cap each child output file before the child can emit unbounded bytes
    def limit_output_files():
        resource.setrlimit(
            resource.RLIMIT_FSIZE,
            (MAX_STDOUT_BYTES, MAX_STDOUT_BYTES),
        )

    # recover only the bounded bytes retained before completion or termination
    def retained_bytes(handle):
        handle.seek(0)
        return handle.read(MAX_STDOUT_BYTES + 1)

    with (
        tempfile.TemporaryFile(mode="w+b") as stdout_file,
        tempfile.TemporaryFile(mode="w+b") as stderr_file,
    ):
        try:
            completed = subprocess.run(
                argv,
                input=input_bytes,
                stdout=stdout_file,
                stderr=stderr_file,
                timeout=timeout_seconds,
                check=False,
                preexec_fn=limit_output_files,
            )
        except subprocess.TimeoutExpired:
            stdout = retained_bytes(stdout_file)
            stderr = retained_bytes(stderr_file)
            raise subprocess.TimeoutExpired(
                argv,
                timeout_seconds,
                output=stdout,
                stderr=stderr,
            ) from None
        return subprocess.CompletedProcess(
            argv,
            completed.returncode,
            retained_bytes(stdout_file),
            retained_bytes(stderr_file),
        )


# describe one completed command without retaining secret-derived digests
def command_status(
    argv,
    returncode,
    stdout,
    stderr,
    *,
    timed_out=False,
    stdout_suppressed=False,
    stderr_suppressed=False,
):
    status = {
        "argvSha256": sha256(canonical_bytes(list(argv))),
        "exitCode": returncode,
        "stderrBytes": len(stderr),
        "stderrSha256": None if stderr_suppressed else sha256(stderr),
        "stdoutBytes": len(stdout),
        "stdoutSha256": None if stdout_suppressed else sha256(stdout),
        "timeoutSeconds": COMMAND_TIMEOUT_SECONDS,
    }
    # distinguish an incomplete timeout stream only on typed failures
    if timed_out:
        status["timedOut"] = True
    return status


# retain one bounded secret-safe command failure for create-once outer custody
def command_failure(
    kind, argv, returncode, stdout, stderr, password, *, timed_out=False
):
    require(
        type(stdout) is bytes and type(stderr) is bytes, "command output type differs"
    )
    retained_stdout = stdout[:MAX_STDOUT_BYTES]
    stdout_suppressed = bool(password and password in stdout)
    stderr_suppressed = bool(password and password in stderr)
    # never expose stdout when a remote failure reflected the protected password
    if stdout_suppressed:
        retained_stdout = b""
    status = command_status(
        argv,
        returncode,
        stdout,
        stderr,
        timed_out=timed_out,
        stdout_suppressed=stdout_suppressed,
        stderr_suppressed=stderr_suppressed,
    )
    status.update(
        {
            "stderrSuppressed": stderr_suppressed,
            "stdoutRetainedBytes": len(retained_stdout),
            "stdoutSuppressed": stdout_suppressed,
            "stdoutTruncated": len(stdout) > len(retained_stdout)
            and not stdout_suppressed,
        }
    )
    return {
        "collectorSha256": COLLECTOR_SHA256,
        "commandStatus": status,
        "contractVersion": FAILURE_CONTRACT_VERSION,
        "failureKind": kind,
        "genesisSha256": GENESIS_SHA256,
        "remoteRawStdout": retained_stdout,
        "remoteRawStdoutSha256": (
            None if stdout_suppressed else sha256(retained_stdout)
        ),
        "sshHostAlias": SSH_HOST_ALIAS,
    }


# replace one post-command validation error with a sanitized typed failure
def reject_command_response(message, kind, argv, completed, password):
    failure = command_failure(
        kind,
        argv,
        completed.returncode,
        completed.stdout,
        completed.stderr,
        password,
    )
    raise RenewalError(message, failure=failure) from None


# validate one independently fixed genesis receipt and its source context
def validate_genesis(raw):
    require(sha256(raw) == GENESIS_SHA256, "live genesis digest differs")
    genesis = parse_json_object(raw, MAX_GENESIS_BYTES, "live genesis")
    require(set(genesis) == ENRICHED_RECEIPT_KEYS, "live genesis schema differs")
    require(
        genesis.get("contractVersion") == LIVE_CONTRACT_VERSION
        and genesis.get("evidenceClass") == "actual-read-only-ssh-observation"
        and genesis.get("collectorSha256") == COLLECTOR_SHA256
        and genesis.get("sshHostAlias") == SSH_HOST_ALIAS
        and genesis.get("readOnly") is True
        and genesis.get("allIdentitiesStable") is True
        and genesis.get("sourceReleaseCommit") == SOURCE_RELEASE_COMMIT
        and genesis.get("schemaReleaseCommit") == SCHEMA_RELEASE_COMMIT,
        "live genesis authority differs",
    )
    return genesis


# enrich one exact original collector result from the fixed genesis context
def enrich_collector_receipt(observed, genesis):
    require(set(observed) == ORIGINAL_COLLECTOR_KEYS, "live collector schema differs")
    require(
        observed.get("contractVersion") == LIVE_CONTRACT_VERSION
        and observed.get("evidenceClass") == "actual-read-only-ssh-observation"
        and observed.get("readOnly") is True
        and observed.get("allIdentitiesStable") is True,
        "live collector did not prove read-only stable identity",
    )
    enriched = {
        **observed,
        "collectorSha256": COLLECTOR_SHA256,
        "schemaReleaseCommit": genesis["schemaReleaseCommit"],
        "sourceReleaseCommit": genesis["sourceReleaseCommit"],
        "sshHostAlias": SSH_HOST_ALIAS,
    }
    require(
        stable_live_identity(enriched) == stable_live_identity(genesis),
        "renewed live identity drifted from genesis",
    )
    return enriched


# renew one current Blueberry receipt without writing phase or evidence state
def renew_live_receipt(
    collector_raw,
    genesis_raw,
    sudo_password_file,
    *,
    now=None,
    execute=execute_live_renewal,
):
    require(
        type(collector_raw) is bytes
        and 0 < len(collector_raw) <= MAX_COLLECTOR_BYTES
        and sha256(collector_raw) == COLLECTOR_SHA256,
        "live collector source digest differs",
    )
    genesis = validate_genesis(genesis_raw)
    # defer the physical freshness sample until the remote command has completed
    wall_clock = (
        now
        if callable(now)
        else lambda: now or datetime.datetime.now(datetime.timezone.utc)
    )
    password = read_sudo_password(sudo_password_file)
    argv = build_live_renewal_command()
    stdin_bytes = password + b"\n" + collector_raw
    try:
        try:
            completed = execute(argv, stdin_bytes, COMMAND_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as error:
            stdout = error.stdout if type(error.stdout) is bytes else b""
            stderr = error.stderr if type(error.stderr) is bytes else b""
            failure = command_failure(
                "timeout",
                argv,
                None,
                stdout,
                stderr,
                password,
                timed_out=True,
            )
            raise RenewalError(
                "live renewal command timed out", failure=failure
            ) from None
        except OSError:
            failure = command_failure("start-failed", argv, None, b"", b"", password)
            raise RenewalError(
                "live renewal command could not start", failure=failure
            ) from None
        # retain a typed failure even when an injected or local runner violates its seam
        if not (
            hasattr(completed, "returncode")
            and type(completed.returncode) is int
            and type(completed.stdout) is bytes
            and type(completed.stderr) is bytes
        ):
            safe_stdout = (
                completed.stdout
                if hasattr(completed, "stdout") and type(completed.stdout) is bytes
                else b""
            )
            safe_stderr = (
                completed.stderr
                if hasattr(completed, "stderr") and type(completed.stderr) is bytes
                else b""
            )
            failure = command_failure(
                "invalid-command-result",
                argv,
                None,
                safe_stdout,
                safe_stderr,
                password,
            )
            raise RenewalError(
                "live renewal command result differs", failure=failure
            ) from None
        stdout = completed.stdout
        stderr = completed.stderr
        current_time = wall_clock()
        # reject a malformed clock without discarding the completed raw response
        if not (
            isinstance(current_time, datetime.datetime)
            and current_time.tzinfo is not None
        ):
            reject_command_response(
                "live renewal wall clock lacks timezone",
                "invalid-wall-clock",
                argv,
                completed,
                password,
            )
        current_time = current_time.astimezone(datetime.timezone.utc)
        # retain output-boundary failures before parsing any remote bytes
        if not (
            0 < len(stdout) <= MAX_STDOUT_BYTES and len(stderr) <= MAX_STDERR_BYTES
        ):
            reject_command_response(
                "live renewal command output boundary differs",
                "output-boundary",
                argv,
                completed,
                password,
            )
        # retain nonzero and stderr failures without exposing raw diagnostics
        if completed.returncode != 0 or stderr != b"":
            reject_command_response(
                "live renewal command failed",
                "nonzero-or-stderr",
                argv,
                completed,
                password,
            )
        # suppress any reflected protected password before parsing or custody
        if password in stdout:
            reject_command_response(
                "live renewal response reflected protected input",
                "secret-reflection",
                argv,
                completed,
                password,
            )
        try:
            observed = parse_json_object(
                stdout, MAX_STDOUT_BYTES, "live collector output"
            )
            expected_remote = (
                json.dumps(
                    observed,
                    sort_keys=True,
                    indent=2,
                    ensure_ascii=True,
                    allow_nan=False,
                )
                + "\n"
            ).encode("utf-8")
            require(stdout == expected_remote, "live collector output encoding differs")
        except RenewalError:
            reject_command_response(
                "live collector output is malformed",
                "malformed-output",
                argv,
                completed,
                password,
            )
        try:
            enriched = enrich_collector_receipt(observed, genesis)
        except RenewalError:
            reject_command_response(
                "renewed live identity differs",
                "identity-drift",
                argv,
                completed,
                password,
            )
        try:
            started = parse_timestamp(
                enriched.get("capturedStartedAt"), "live capture start"
            )
            completed_at = parse_timestamp(
                enriched.get("capturedCompletedAt"), "live capture completion"
            )
            require(
                started <= completed_at <= current_time
                and (current_time - completed_at).total_seconds()
                <= MAX_RECEIPT_AGE_SECONDS,
                "renewed live receipt is stale or future-dated",
            )
        except RenewalError:
            reject_command_response(
                "renewed live receipt chronology differs",
                "invalid-chronology",
                argv,
                completed,
                password,
            )
        receipt_raw = canonical_bytes(enriched)
        status = command_status(argv, completed.returncode, stdout, stderr)
        return {
            "collectorSha256": COLLECTOR_SHA256,
            "commandStatus": status,
            "contractVersion": CONTRACT_VERSION,
            "genesisSha256": GENESIS_SHA256,
            "receipt": enriched,
            "receiptRaw": receipt_raw,
            "receiptSha256": sha256(receipt_raw),
            "remoteRawStdout": stdout,
            "remoteRawStdoutSha256": sha256(stdout),
            "sshHostAlias": SSH_HOST_ALIAS,
        }
    finally:
        password = b""
        stdin_bytes = b""
