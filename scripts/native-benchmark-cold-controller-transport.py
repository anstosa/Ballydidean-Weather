#!/usr/bin/env python3
"""Move bounded cold-controller JSON frames with durable raw-byte custody."""

import fcntl
import io
import json
import math
import os
import selectors
import stat
import threading
import time
from pathlib import Path

MAX_FRAME_BYTES = 24 * 1024 * 1024
MAX_TOTAL_RAW_BYTES = 64 * 1024 * 1024
MAX_FRAMES = 4096
READ_CHUNK_BYTES = 64 * 1024


class ColdControllerTransportError(RuntimeError):
    """Report one terminal controller transport or custody failure."""


class _ControllerWaitError(RuntimeError):
    """Carry one bounded selector failure to its direction-specific handler."""


class _CustodyError(RuntimeError):
    """Carry one bounded evidence failure without recursive terminal handling."""


# compare one pinned directory identity
def _root_identity(metadata):
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_uid,
        metadata.st_gid,
        metadata.st_nlink,
    )


# compare one published leaf identity
def _leaf_identity(metadata):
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


# reject javascript-style nonfinite constants
def _reject_constant(value):
    raise ValueError(f"nonfinite JSON constant {value}")


# reject finite-looking numbers that overflow a python float
def _finite_float(value):
    parsed = float(value)
    # keep JSON numbers finite across the process boundary
    if not math.isfinite(parsed):
        raise ValueError("nonfinite JSON number")
    return parsed


# reject duplicate members at every object depth
def _object_without_duplicates(pairs):
    value = {}
    # inspect every member before returning the object
    for key, item in pairs:
        # refuse ambiguous member ownership
        if key in value:
            raise ValueError("duplicate JSON member")
        value[key] = item
    return value


# parse one exact LF-terminated strict JSON object
def _parse_frame(raw):
    # require the complete binary frame boundary
    if not raw or not raw.endswith(b"\n") or raw.endswith(b"\r\n") or b"\n" in raw[:-1]:
        raise ValueError("controller frame is not exactly LF-terminated")
    try:
        value = json.loads(
            raw[:-1].decode("utf-8", errors="strict"),
            object_pairs_hook=_object_without_duplicates,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("controller frame is not strict UTF-8 JSON") from error
    # require the protocol's top-level packet object
    if not isinstance(value, dict):
        raise TypeError("controller frame JSON is not an object")
    return value


# encode one compact UTF-8 packet without alternate delimiters
def _encode_frame(packet):
    # require the protocol's top-level packet object before encoding
    if not isinstance(packet, dict):
        raise TypeError("controller packet must be an object")
    try:
        raw = (
            json.dumps(
                packet,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            )
            + "\n"
        ).encode("utf-8", errors="strict")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as error:
        raise ValueError("controller packet is not strict JSON") from error
    # reparse to detect key coercion that produced duplicate JSON members
    _parse_frame(raw)
    return raw


# validate one existing canonical owner-private evidence root
def _open_root(root):
    try:
        path = Path(root)
        # reject relative and symlinked custody roots
        if not path.is_absolute() or path.resolve(strict=True) != path:
            raise ColdControllerTransportError(
                "controller evidence root must be canonical and absolute"
            )
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except (OSError, RuntimeError) as error:
        raise ColdControllerTransportError(
            "controller evidence root could not be pinned"
        ) from error
    try:
        metadata = os.fstat(descriptor)
    except OSError as error:
        os.close(descriptor)
        raise ColdControllerTransportError(
            "controller evidence root could not be inspected"
        ) from error
    # require exact owner-private directory custody
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or stat.S_IMODE(metadata.st_mode) != 0o700
    ):
        os.close(descriptor)
        raise ColdControllerTransportError(
            "controller evidence root must be owner-private 0700"
        )
    return path, descriptor, _root_identity(metadata)


# validate and duplicate one binary subprocess pipe
def _pipe_flags(stream, direction):
    # reject absent and text-wrapped subprocess streams
    if stream is None or isinstance(stream, io.TextIOBase):
        raise ColdControllerTransportError(
            f"controller {direction} must be a binary subprocess pipe"
        )
    try:
        descriptor = stream.fileno()
        metadata = os.fstat(descriptor)
        flags = fcntl.fcntl(descriptor, fcntl.F_GETFL)
    except (AttributeError, OSError, ValueError) as error:
        raise ColdControllerTransportError(
            f"controller {direction} pipe is unavailable"
        ) from error
    # accept only the corresponding end of an operating-system pipe
    if not stat.S_ISFIFO(metadata.st_mode):
        raise ColdControllerTransportError(
            f"controller {direction} is not a subprocess pipe"
        )
    access = flags & os.O_ACCMODE
    # require a writable child stdin endpoint
    if direction == "stdin" and access not in (os.O_WRONLY, os.O_RDWR):
        raise ColdControllerTransportError("controller stdin is not writable")
    # require a readable child stdout endpoint
    if direction == "stdout" and access not in (os.O_RDONLY, os.O_RDWR):
        raise ColdControllerTransportError("controller stdout is not readable")
    try:
        owned = os.dup(descriptor)
    except OSError as error:
        raise ColdControllerTransportError(
            f"controller {direction} pipe could not be duplicated"
        ) from error
    return owned, flags, descriptor


class ColdControllerTransport:
    """Provide one serial, terminal-on-failure controller transport."""

    # pin the caller-owned child pipes and evidence root
    def __init__(self, process, evidence_root):
        self._path, self._root, self._opening = _open_root(evidence_root)
        self._stdin = None
        self._stdout = None
        self._stdin_flags = None
        self._stdout_flags = None
        self._failure = None
        self._closed = False
        self._pending = b""
        self._ordinal = 0
        self._total_raw_bytes = 0
        self._operation = threading.Lock()
        try:
            self._stdin, self._stdin_flags, stdin_source = _pipe_flags(
                process.stdin, "stdin"
            )
            self._stdout, self._stdout_flags, stdout_source = _pipe_flags(
                process.stdout, "stdout"
            )
            # prevent one descriptor from serving both protocol directions
            if stdin_source == stdout_source:
                raise ColdControllerTransportError(
                    "controller subprocess pipes must be distinct"
                )
            fcntl.fcntl(self._stdin, fcntl.F_SETFL, self._stdin_flags | os.O_NONBLOCK)
            fcntl.fcntl(
                self._stdout,
                fcntl.F_SETFL,
                self._stdout_flags | os.O_NONBLOCK,
            )
        except Exception as error:
            # restore any pipe changed before an initialization failure
            self._release_pipe_descriptors()
            os.close(self._root)
            self._root = None
            # preserve already classified construction failures
            if isinstance(error, ColdControllerTransportError):
                raise
            raise ColdControllerTransportError(
                "controller subprocess pipes could not be configured"
            ) from error

    # expose context management without taking child process ownership
    def __enter__(self):
        return self

    # restore the caller-owned descriptors after context use
    def __exit__(self, _error_type, _error, _traceback):
        self.close()
        return False

    # refuse invalid timeout values before entering an I/O loop
    def _deadline(self, timeout):
        # require a finite positive real duration
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            self._raise_terminal("controller timeout is invalid")
        return time.monotonic() + timeout

    # enter one nonconcurrent public operation
    def _begin(self):
        # acquire ownership before observing mutable terminal state
        if not self._operation.acquire(blocking=False):
            raise ColdControllerTransportError(
                "controller transport operation is already active"
            )
        try:
            # make prior failures permanently terminal
            if self._failure is not None:
                raise ColdControllerTransportError(
                    "controller transport is terminal after an earlier failure"
                ) from self._failure
            # refuse use after releasing the pinned evidence descriptor
            if self._closed:
                raise ColdControllerTransportError("controller transport is closed")
        except Exception:
            # never retain the operation lock after rejecting entry
            self._operation.release()
            raise

    # leave one public operation
    def _end(self):
        self._operation.release()

    # preserve the first terminal failure and retain unread observed bytes
    def _raise_terminal(self, message, cause=None):
        # retain one stable terminal classification
        if self._failure is None:
            self._failure = ColdControllerTransportError(message)
        pending = self._pending
        self._pending = b""
        preservation_error = None
        # durably retain bytes already removed from the child pipe
        if pending and self._root is not None:
            try:
                self._publish("inbound-unconsumed", pending)
            except _CustodyError as error:
                preservation_error = error
        # preserve an underlying local exception without exposing child bytes
        if cause is not None:
            raise self._failure from cause
        # expose an otherwise hidden custody failure as the terminal cause
        if preservation_error is not None:
            raise self._failure from preservation_error
        raise self._failure

    # verify the selected path still names the pinned private root
    def _revalidate_root(self):
        try:
            current_path = self._path.resolve(strict=True)
            path_metadata = os.stat(self._path, follow_symlinks=False)
            pinned_metadata = os.fstat(self._root)
        except (OSError, RuntimeError) as error:
            raise _CustodyError(
                "controller evidence root became unavailable"
            ) from error
        # reject replacement, relinking, and permission drift
        if (
            current_path != self._path
            or _root_identity(path_metadata) != self._opening
            or _root_identity(pinned_metadata) != self._opening
        ):
            raise _CustodyError("controller evidence root changed")

    # publish one exact create-once raw frame without terminal recursion
    def _publish(self, kind, raw):
        # bound both member count and aggregate retained bytes
        if self._ordinal >= MAX_FRAMES:
            raise _CustodyError("controller evidence frame count exceeds its bound")
        # prevent custody from crossing the aggregate raw-byte limit
        if len(raw) > MAX_TOTAL_RAW_BYTES - self._total_raw_bytes:
            raise _CustodyError("controller evidence bytes exceed their total bound")
        name = f"controller-{self._ordinal:04d}-{kind}.raw"
        self._revalidate_root()
        try:
            descriptor = os.open(
                name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=self._root,
            )
            try:
                offset = 0
                # write every byte before allowing protocol progress
                while offset < len(raw):
                    written = os.write(descriptor, raw[offset:])
                    # refuse a filesystem write that makes no progress
                    if written <= 0:
                        raise OSError("controller evidence write was incomplete")
                    offset += written
                os.fsync(descriptor)
                metadata = os.fstat(descriptor)
                identity = _leaf_identity(metadata)
                # require an exact private single-link regular file
                if (
                    not stat.S_ISREG(metadata.st_mode)
                    or metadata.st_uid != os.geteuid()
                    or stat.S_IMODE(metadata.st_mode) != 0o600
                    or metadata.st_nlink != 1
                    or metadata.st_size != len(raw)
                ):
                    raise OSError("controller evidence leaf identity differs")
            finally:
                os.close(descriptor)
            os.fsync(self._root)
            published = os.stat(name, dir_fd=self._root, follow_symlinks=False)
            # verify the synchronized name still selects the written inode
            if _leaf_identity(published) != identity:
                raise OSError("controller evidence leaf changed after publication")
        except OSError as error:
            raise _CustodyError(
                "controller evidence frame could not be retained"
            ) from error
        self._revalidate_root()
        self._ordinal += 1
        self._total_raw_bytes += len(raw)

    # retain one raw frame or make its custody failure terminal
    def _retain(self, kind, raw):
        try:
            self._publish(kind, raw)
        except _CustodyError as error:
            self._raise_terminal(str(error), error)

    # wait for one selected pipe until the shared monotonic deadline
    def _wait(self, selector, deadline, operation):
        remaining = deadline - time.monotonic()
        # stop rather than accepting readiness after the deadline
        if remaining <= 0:
            raise _ControllerWaitError(f"controller {operation} timed out")
        try:
            events = selector.select(remaining)
        except OSError as error:
            raise _ControllerWaitError(f"controller {operation} wait failed") from error
        # treat an empty readiness set as the terminal timeout
        if not events:
            raise _ControllerWaitError(f"controller {operation} timed out")
        # enforce the same deadline when readiness races its expiry
        if time.monotonic() > deadline:
            raise _ControllerWaitError(f"controller {operation} timed out")

    # publish one outbound intent and write every byte once
    def send(self, packet, timeout=25):
        self._begin()
        try:
            deadline = self._deadline(timeout)
            try:
                raw = _encode_frame(packet)
            except (TypeError, ValueError) as error:
                self._raise_terminal("controller packet is not strict JSON", error)
            # reject an oversized packet before publishing write intent
            if len(raw) > MAX_FRAME_BYTES:
                self._raise_terminal("controller outbound frame exceeds its byte bound")
            self._retain("outbound", raw)
            offset = 0
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(self._stdin, selectors.EVENT_WRITE)
                    # perform bounded nonblocking writes without retrying the frame
                    while offset < len(raw):
                        self._wait(selector, deadline, "write")
                        try:
                            written = os.write(self._stdin, raw[offset:])
                        except (BlockingIOError, InterruptedError):
                            # retry readiness only within the original deadline
                            continue
                        # refuse an impossible zero-progress pipe write
                        if written <= 0:
                            self._raise_terminal("controller write was incomplete")
                        offset += written
            except _ControllerWaitError as error:
                self._raise_terminal(str(error), error)
            except ColdControllerTransportError:
                raise
            except (BrokenPipeError, OSError, ValueError) as error:
                self._raise_terminal("controller write failed", error)
        finally:
            self._end()

    # retain bounded partial input before one terminal receive failure
    def _fail_receive(self, message, current, cause=None):
        self._retain("inbound-partial", bytes(current))
        self._raise_terminal(message, cause)

    # read, retain, and parse one exact LF-terminated packet
    def receive(self, timeout):
        self._begin()
        try:
            deadline = self._deadline(timeout)
            current = bytearray(self._pending)
            self._pending = b""
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(self._stdout, selectors.EVENT_READ)
                    # read until one complete frame arrives or the call is terminal
                    while b"\n" not in current:
                        # a full undelimited buffer cannot fit its required LF
                        if len(current) >= MAX_FRAME_BYTES:
                            self._fail_receive(
                                "controller inbound frame exceeds its byte bound",
                                current,
                            )
                        total_remaining = (
                            MAX_TOTAL_RAW_BYTES - self._total_raw_bytes - len(current)
                        )
                        # a partial frame with no aggregate space cannot complete
                        if total_remaining <= 0:
                            self._fail_receive(
                                "controller evidence bytes exceed their total bound",
                                current,
                            )
                        read_size = min(
                            READ_CHUNK_BYTES,
                            MAX_FRAME_BYTES - len(current),
                            total_remaining,
                        )
                        self._wait(selector, deadline, "read")
                        try:
                            chunk = os.read(self._stdout, read_size)
                        except (BlockingIOError, InterruptedError):
                            # retry readiness only within the original deadline
                            continue
                        # preserve any partial bytes before classifying EOF
                        if not chunk:
                            self._fail_receive(
                                "controller output ended before a complete frame",
                                current,
                            )
                        current.extend(chunk)
            except _ControllerWaitError as error:
                self._fail_receive(str(error), current, error)
            except ColdControllerTransportError:
                raise
            except (OSError, ValueError) as error:
                self._fail_receive("controller read failed", current, error)
            delimiter = current.index(0x0A)
            raw = bytes(current[: delimiter + 1])
            trailing = bytes(current[delimiter + 1 :])
            self._pending = trailing
            self._retain("inbound", raw)
            # permit at most one fully queued follow-up frame
            if b"\n" in trailing and (
                trailing.count(b"\n") != 1 or not trailing.endswith(b"\n")
            ):
                self._pending = b""
                self._retain("inbound-rejected", trailing)
                self._raise_terminal("controller produced excess queued frames")
            # reject a queued partial that has no room for its delimiter
            if (
                trailing
                and b"\n" not in trailing
                and (
                    len(trailing) >= MAX_FRAME_BYTES
                    or len(trailing) >= MAX_TOTAL_RAW_BYTES - self._total_raw_bytes
                )
            ):
                self._pending = b""
                self._retain("inbound-partial", trailing)
                self._raise_terminal("controller queued frame exceeds its byte bound")
            try:
                return _parse_frame(raw)
            except (TypeError, ValueError) as error:
                self._raise_terminal("controller frame is not strict JSON", error)
        finally:
            self._end()

    # restore one transport-owned duplicate when it is still open
    def _restore_one(self, descriptor, flags):
        # skip descriptors that were never pinned
        if descriptor is None or flags is None:
            return
        try:
            fcntl.fcntl(descriptor, fcntl.F_SETFL, flags)
        except OSError:
            # cleanup must continue after an invalidated transport duplicate
            pass

    # restore both shared pipe status values through owned duplicates
    def _restore_pipe_flags(self):
        self._restore_one(self._stdin, self._stdin_flags)
        self._restore_one(self._stdout, self._stdout_flags)

    # restore and close only transport-owned duplicated pipe descriptors
    def _release_pipe_descriptors(self):
        self._restore_pipe_flags()
        # close each owned duplicate without touching caller descriptor numbers
        for attribute in ("_stdin", "_stdout"):
            descriptor = getattr(self, attribute)
            # skip a direction that was never duplicated or was already released
            if descriptor is None:
                continue
            try:
                os.close(descriptor)
            except OSError:
                # tolerate a descriptor already invalidated during cleanup
                pass
            setattr(self, attribute, None)

    # release local custody state without terminating the caller-owned child
    def close(self):
        # make repeated cleanup harmless
        if self._closed:
            return
        close_failure = None
        with self._operation:
            # recheck after waiting for an active operation
            if self._closed:
                return
            pending = self._pending
            self._pending = b""
            try:
                # retain every byte already removed from the child pipe
                if pending:
                    try:
                        self._retain("inbound-unconsumed", pending)
                    except ColdControllerTransportError as error:
                        close_failure = error
                    # classify successful custody as an explicit close failure
                    if close_failure is None:
                        self._failure = ColdControllerTransportError(
                            "controller transport closed with unconsumed input"
                        )
                        close_failure = self._failure
            finally:
                self._closed = True
                self._release_pipe_descriptors()
                # release only the transport-owned evidence descriptor
                if self._root is not None:
                    os.close(self._root)
                    self._root = None
        # report the unconsumed protocol data after completing local cleanup
        if close_failure is not None:
            raise close_failure
