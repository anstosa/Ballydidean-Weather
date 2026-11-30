#!/usr/bin/env python3
"""Prove and reset one consumed disposable benchmark PostgreSQL slot."""

import hashlib
import json
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

DOCKER = "/usr/bin/docker"
SYSTEMCTL = "/usr/bin/systemctl"
RUNTIME_BASE = Path("/run")
CGROUP_ROOT = Path("/sys/fs/cgroup")
MOUNTINFO_PATH = Path("/proc/self/mountinfo")
BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")
DATABASE_OWNER = (999, 999)
FIXTURE_ID = re.compile(r"rust-rewrite-[0-9a-f]{16}")
TOKEN = re.compile(r"[0-9a-f]{32}")
CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
BOOT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
VOLUME_SUFFIXES = tuple(f"slot-{index:02d}" for index in range(1, 6))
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
MAX_COMMAND_OUTPUT_BYTES = 1024 * 1024
MAX_CONTAINER_COUNT = 4096
DEFAULT_MAX_ENTRIES = 2_000_000
DEFAULT_MAX_DEPTH = 128
DEFAULT_MAX_PATH_BYTES = 4096


class ConsumedPgdataResetError(RuntimeError):
    """Report one unsafe or incomplete consumed-slot reset."""


@dataclass(frozen=True, slots=True)
class FileIdentity:
    """Seal one filesystem object identity."""

    device: int
    inode: int
    mode: int
    uid: int
    gid: int
    links: int
    size: int
    allocated_bytes: int
    modified_ns: int
    changed_ns: int


@dataclass(frozen=True, slots=True)
class MountIdentity:
    """Seal one exact kernel mount record."""

    mount_id: str
    parent_id: str
    device: str
    root: str
    mountpoint: str
    filesystem_type: str
    source: str
    line_sha256: str


@dataclass(frozen=True, slots=True)
class InventoryEntry:
    """Seal one descriptor-observed PGDATA descendant."""

    relative_path: str
    kind: str
    identity: FileIdentity


@dataclass(frozen=True, slots=True)
class ConsumedPgdataResetPlan:
    """Retain one immutable descriptor-walk reset authority."""

    schema_version: int
    fixture_id: str
    volume_name: str
    volume_device: str
    marker_identity_sha256: str
    database_uid: int
    database_gid: int
    root_identity: FileIdentity
    parent_identity: FileIdentity
    mount_identity: MountIdentity
    entries: tuple[InventoryEntry, ...]
    inventory_sha256: str
    logical_bytes: int
    allocated_bytes: int
    max_entries: int
    max_depth: int
    max_path_bytes: int
    plan_sha256: str


# reject one unsafe condition
def _require(condition, message):
    # fail closed on every uncertain boundary
    if not condition:
        raise ConsumedPgdataResetError(message)


# produce one canonical json digest
def _json_sha256(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


# read one bounded kernel text file
def _read_bounded_text(path, maximum=MAX_COMMAND_OUTPUT_BYTES):
    with Path(path).open("rb") as handle:
        raw = handle.read(maximum + 1)
    _require(len(raw) <= maximum, f"{path} exceeds its fixed bound")
    try:
        return raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise ConsumedPgdataResetError(f"{path} is not UTF-8") from error


# decode one bounded command result
def _command_text(result, description):
    raw = getattr(result, "stdout", None)
    _require(
        isinstance(raw, bytes) and len(raw) <= MAX_COMMAND_OUTPUT_BYTES,
        f"{description} output is invalid",
    )
    return raw.decode("utf-8", errors="strict").strip()


# run one bounded host command
def _run_command(argv, timeout=60, check=True):
    result = subprocess.run(
        argv,
        capture_output=True,
        check=False,
        timeout=timeout,
    )
    # reject every command failure by default
    if check and result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace")[-4096:].strip()
        raise ConsumedPgdataResetError(
            f"command failed ({Path(argv[0]).name} {argv[1]}): {detail}"
        )
    return result


# require one canonical existing path
def _canonical(path, description):
    value = Path(path)
    try:
        resolved = value.resolve(strict=True)
    except OSError as error:
        raise ConsumedPgdataResetError(f"{description} is unavailable") from error
    _require(
        value.is_absolute() and resolved == value, f"{description} is not canonical"
    )
    return value


# convert one metadata record into a sealed identity
def _file_identity(metadata):
    return FileIdentity(
        device=metadata.st_dev,
        inode=metadata.st_ino,
        mode=metadata.st_mode,
        uid=metadata.st_uid,
        gid=metadata.st_gid,
        links=metadata.st_nlink,
        size=metadata.st_size,
        allocated_bytes=metadata.st_blocks * 512,
        modified_ns=metadata.st_mtime_ns,
        changed_ns=metadata.st_ctime_ns,
    )


# reduce one identity to json data
def _identity_record(identity):
    return {
        "allocatedBytes": identity.allocated_bytes,
        "changedNs": identity.changed_ns,
        "device": str(identity.device),
        "gid": identity.gid,
        "inode": str(identity.inode),
        "links": identity.links,
        "mode": stat.S_IMODE(identity.mode),
        "modifiedNs": identity.modified_ns,
        "size": identity.size,
        "type": stat.S_IFMT(identity.mode),
        "uid": identity.uid,
    }


# reduce one mount identity to json data
def _mount_record(identity):
    return {
        "device": identity.device,
        "filesystemType": identity.filesystem_type,
        "lineSha256": identity.line_sha256,
        "mountId": identity.mount_id,
        "mountpoint": identity.mountpoint,
        "parentId": identity.parent_id,
        "root": identity.root,
        "source": identity.source,
    }


# decode Linux mountinfo path escaping
def _mountinfo_unescape(value):
    # replace only kernel octal escape sequences
    def replace(match):
        return chr(int(match.group(1), 8))

    return re.sub(r"\\([0-7]{3})", replace, value)


# parse all bounded mountinfo records
def _mount_records(path=MOUNTINFO_PATH):
    records = []
    lines = _read_bounded_text(path, 8 * MAX_COMMAND_OUTPUT_BYTES).splitlines()
    # retain every syntactically complete mount record
    for line in lines:
        halves = line.split(" - ")
        _require(len(halves) == 2, "mountinfo contains an invalid record")
        left = halves[0].split(" ")
        right = halves[1].split(" ")
        _require(
            len(left) >= 6 and len(right) >= 3,
            "mountinfo contains an incomplete record",
        )
        records.append(
            MountIdentity(
                mount_id=left[0],
                parent_id=left[1],
                device=left[2],
                root=_mountinfo_unescape(left[3]),
                mountpoint=_mountinfo_unescape(left[4]),
                filesystem_type=right[0],
                source=_mountinfo_unescape(right[1]),
                line_sha256=hashlib.sha256(line.encode("utf-8")).hexdigest(),
            )
        )
    _require(bool(records), "mountinfo is empty")
    return tuple(records)


# select one exact mountpoint record
def _exact_mount(records, path, description):
    matches = [record for record in records if record.mountpoint == str(path)]
    _require(len(matches) == 1, f"{description} mount identity is ambiguous")
    major, separator, minor = matches[0].device.partition(":")
    _require(
        separator == ":" and major.isdecimal() and minor.isdecimal(),
        f"{description} mount device is invalid",
    )
    metadata = os.stat(path, follow_symlinks=False)
    _require(
        os.major(metadata.st_dev) == int(major)
        and os.minor(metadata.st_dev) == int(minor),
        f"{description} mount device differs",
    )
    return matches[0]


# identify one path relationship without filesystem guessing
def _paths_intersect(first, second):
    # accept equality immediately
    if first == second:
        return True
    try:
        first.relative_to(second)
        return True
    except ValueError:
        pass
    try:
        second.relative_to(first)
        return True
    except ValueError:
        return False


# validate one exact fixture marker object
def _validate_marker(marker):
    _require(
        isinstance(marker, dict) and set(marker) == MARKER_KEYS, "marker keys differ"
    )
    fixture_id = marker.get("fixtureId")
    _require(
        marker.get("schemaVersion") == 1
        and marker.get("kind") == "weather-native-rust-rewrite-fixture"
        and isinstance(fixture_id, str)
        and FIXTURE_ID.fullmatch(fixture_id) is not None,
        "marker identity differs",
    )
    fixture_root = Path(marker["fixtureRoot"])
    expected = {
        "backingFile": str(fixture_root / "fixture.ext4"),
        "mountpoint": str(fixture_root / "mnt"),
        "volumeRoot": str(fixture_root / "mnt" / "docker-volumes"),
        "volumeNamespacePrefix": f"weather-native-benchmark-{fixture_id}-",
    }
    # bind every derived marker path
    for key, value in expected.items():
        _require(marker.get(key) == value, f"marker {key} differs")
    return fixture_id


# validate the exact consumed-worker guard object
def _validate_guard(marker, guard):
    _require(isinstance(guard, dict) and set(guard) == GUARD_KEYS, "guard keys differ")
    fixture_id = marker["fixtureId"]
    lifecycle_id = guard.get("lifecycleId")
    expected_volumes = {
        f"{marker['volumeNamespacePrefix']}{suffix}" for suffix in VOLUME_SUFFIXES
    }
    _require(
        guard.get("contractVersion")
        == "weather-native-worker-current-restore-required/v1"
        and guard.get("fixtureId") == fixture_id
        and guard.get("fixtureRoot") == marker["fixtureRoot"]
        and isinstance(lifecycle_id, str)
        and re.fullmatch(re.escape(fixture_id) + r":[0-9a-f]{32}", lifecycle_id)
        is not None
        and isinstance(guard.get("restoreHandoffSha256"), str)
        and re.fullmatch(r"[0-9a-f]{64}", guard["restoreHandoffSha256"]) is not None
        and guard.get("volumeName") in expected_volumes
        and isinstance(guard.get("createdAt"), str)
        and bool(guard["createdAt"])
        and guard.get("nativeEligible") is False
        and guard.get("officialTarget") is None,
        "guard identity differs",
    )
    return lifecycle_id.rsplit(":", 1)[1]


# parse one exact systemd property set
def _systemd_properties(result, unit):
    _require(result.returncode == 0, f"systemd unit {unit} query failed")
    properties = {}
    # retain each unique property
    for line in _command_text(result, f"systemd unit {unit}").splitlines():
        key, separator, value = line.partition("=")
        _require(
            separator == "=" and key not in properties, "systemd properties differ"
        )
        properties[key] = value
    expected = {"ActiveState", "ControlGroup", "LoadState", "SubState", "Transient"}
    _require(set(properties) == expected, f"systemd unit {unit} properties differ")
    _require(
        properties
        == {
            "ActiveState": "inactive",
            "ControlGroup": "",
            "LoadState": "not-found",
            "SubState": "dead",
            "Transient": "no",
        },
        f"systemd unit {unit} remains loaded or active",
    )


# decode one exact docker inspection record
def _docker_record(result, description):
    try:
        payload = json.loads(_command_text(result, description))
    except json.JSONDecodeError as error:
        raise ConsumedPgdataResetError(f"{description} is not JSON") from error
    _require(
        isinstance(payload, list)
        and len(payload) == 1
        and isinstance(payload[0], dict),
        f"{description} did not identify one object",
    )
    return payload[0]


# prove one mounted named volume cannot reach protected fixture storage
def _observe_named_volume(name, mount, protected, command):
    _require(isinstance(name, str) and bool(name), "container volume name is invalid")
    record = _docker_record(
        command([DOCKER, "volume", "inspect", name], timeout=60),
        "mounted volume inspection",
    )
    _require(record.get("Name") == name, "mounted volume identity differs")
    driver = record.get("Driver")
    options = record.get("Options")
    _require(
        driver == "local" and (options is None or isinstance(options, dict)),
        "mounted volume storage boundary cannot be proven",
    )
    source = mount.get("Source")
    _require(isinstance(source, str), "container volume source is invalid")
    canonical_source = _canonical(Path(source), "container volume source")
    _require(
        not any(_paths_intersect(canonical_source, item) for item in protected),
        "a container volume source intersects protected fixture storage",
    )
    # bind-backed local volumes can expose a different host source than Mounts
    if isinstance(options, dict) and "device" in options:
        device = options["device"]
        _require(isinstance(device, str), "mounted volume device is invalid")
        canonical_device = _canonical(Path(device), "mounted volume device")
        _require(
            not any(_paths_intersect(canonical_device, item) for item in protected),
            "a mounted volume device intersects protected fixture storage",
        )


# prove all containers are detached from protected fixture storage
def _observe_all_container_mounts(marker, guard, command, protected_extra=()):
    listed = _command_text(
        command(
            [DOCKER, "container", "ls", "--all", "--quiet", "--no-trunc"],
            timeout=60,
        ),
        "all-container listing",
    ).splitlines()
    _require(
        len(listed) <= MAX_CONTAINER_COUNT, "all-container listing exceeds its bound"
    )
    _require(
        len(set(listed)) == len(listed)
        and all(CONTAINER_ID.fullmatch(item) is not None for item in listed),
        "all-container listing contains an invalid identity",
    )
    protected = tuple(
        _canonical(Path(marker[key]), f"protected {key}")
        for key in ("mountpoint", "volumeRoot")
    ) + (
        _canonical(
            Path(marker["volumeRoot"]) / guard["volumeName"],
            "consumed volume device",
        ),
    )
    # allow an expiry caller to protect the exact outer fixture metadata root as well
    protected += tuple(
        _canonical(Path(value), "additional protected fixture root")
        for value in protected_extra
    )
    fixed_names = {
        f"{marker['volumeNamespacePrefix']}{suffix}" for suffix in VOLUME_SUFFIXES
    }
    # inspect every immutable container id including stopped containers
    for container_id in listed:
        record = _docker_record(
            command([DOCKER, "container", "inspect", container_id], timeout=60),
            "all-container inspection",
        )
        mounts = record.get("Mounts")
        _require(
            record.get("Id") == container_id and isinstance(mounts, list),
            "all-container inspection identity differs",
        )
        # inspect every mounted storage boundary
        for mount in mounts:
            _require(isinstance(mount, dict), "container mount record is invalid")
            mount_type = mount.get("Type")
            # reject every exact fixture named volume
            if mount_type == "volume" and mount.get("Name") in fixed_names:
                raise ConsumedPgdataResetError(
                    "a container remains attached to a fixed fixture volume"
                )
            # prove every other mounted named volume's host boundary
            if mount_type == "volume":
                _observe_named_volume(mount.get("Name"), mount, protected, command)
                continue
            # compare every direct host bind against all protected ancestors
            if mount_type == "bind":
                source = mount.get("Source")
                _require(isinstance(source, str), "container bind source is invalid")
                canonical = _canonical(Path(source), "container bind source")
                _require(
                    not any(_paths_intersect(canonical, item) for item in protected),
                    "a container bind source intersects protected fixture storage",
                )
                continue
            _require(
                mount_type == "tmpfs",
                "container mount storage boundary cannot be proven",
            )
    return {
        "allContainerCount": len(listed),
        "allContainerIdsSha256": _json_sha256(sorted(listed)),
        "protectedStorageSha256": _json_sha256([str(item) for item in protected]),
    }


# prove the consumed fixture runtime is completely absent
def observe_consumed_runtime_cleanup(marker, guard, command=None):
    """Return a read-only absence receipt for one consumed worker lifecycle."""
    # select the fixed production command adapter
    if command is None:
        command = _run_command
    fixture_id = _validate_marker(marker)
    token = _validate_guard(marker, guard)
    runtime_base = _canonical(RUNTIME_BASE, "runtime base")
    runtime_root = runtime_base / f"weather-native-benchmark-{fixture_id}"
    session = runtime_root / "node-api"
    # reject any exact session path including a dangling alias
    if session.exists() or session.is_symlink():
        raise ConsumedPgdataResetError("fixture node-api session remains present")
    # bind a present runtime root before accepting session absence
    if runtime_root.exists() or runtime_root.is_symlink():
        _canonical(runtime_root, "fixture runtime root")
    label = f"label=weather.native-benchmark.fixture-id={fixture_id}"
    containers = _command_text(
        command(
            [
                DOCKER,
                "container",
                "ls",
                "--all",
                "--quiet",
                "--no-trunc",
                "--filter",
                label,
            ],
            timeout=60,
        ),
        "fixture container listing",
    )
    networks = _command_text(
        command(
            [DOCKER, "network", "ls", "--quiet", "--no-trunc", "--filter", label],
            timeout=60,
        ),
        "fixture network listing",
    )
    _require(not containers and not networks, "fixture-labeled Docker runtime remains")
    attachment = _observe_all_container_mounts(marker, guard, command)
    stem = f"docker-workload-weathernative{token}"
    units = (
        f"{stem}.slice",
        f"{stem}-app.slice",
        f"{stem}-db.slice",
    )
    # require every exact transient unit to be fully unloaded
    for unit in units:
        result = command(
            [
                SYSTEMCTL,
                "show",
                unit,
                "--property=ActiveState",
                "--property=ControlGroup",
                "--property=LoadState",
                "--property=SubState",
                "--property=Transient",
            ],
            timeout=30,
            check=False,
        )
        _systemd_properties(result, unit)
    records = _mount_records()
    cgroup_root = _canonical(CGROUP_ROOT, "cgroup root")
    cgroup_mount = _exact_mount(records, cgroup_root, "cgroup root")
    _require(cgroup_mount.filesystem_type == "cgroup2", "cgroup root is not cgroup v2")
    fixed_parent = _canonical(
        cgroup_root / "docker.slice" / "docker-workload.slice",
        "fixed Docker workload parent",
    )
    _require(
        os.stat(fixed_parent).st_dev == os.stat(cgroup_root).st_dev,
        "fixed Docker workload parent crosses the cgroup mount",
    )
    common = fixed_parent / units[0]
    paths = (common, common / units[1], common / units[2])
    # reject an exact residual cgroup path or dangling alias
    for path in paths:
        _require(
            not path.exists() and not path.is_symlink(),
            f"exclusive cgroup path remains: {path}",
        )
    mountpoint = _canonical(Path(marker["mountpoint"]), "fixture mountpoint")
    fixture_mount = _exact_mount(records, mountpoint, "fixture")
    _require(
        fixture_mount.filesystem_type == "ext4",
        "fixture mount is not the dedicated ext4 filesystem",
    )
    boot_id = _read_bounded_text(BOOT_ID_PATH, 128).strip()
    _require(BOOT_ID.fullmatch(boot_id) is not None, "kernel boot identity is invalid")
    return {
        "schemaVersion": 1,
        "kind": "weather-native-consumed-runtime-cleanup",
        "fixtureId": fixture_id,
        "lifecycleId": guard["lifecycleId"],
        "volumeName": guard["volumeName"],
        "nodeApiSession": str(session),
        "nodeApiSessionAbsent": True,
        "fixtureLabeledContainerCount": 0,
        "fixtureLabeledNetworkCount": 0,
        "exclusiveUnits": list(units),
        "exclusiveUnitsAbsent": True,
        "exclusiveCgroupPaths": [str(path) for path in paths],
        "exclusiveCgroupPathsAbsent": True,
        "bootId": boot_id,
        "cgroupMount": _mount_record(cgroup_mount),
        "fixtureMount": _mount_record(fixture_mount),
        **attachment,
    }


# require one safe PGDATA object identity
def _validate_pgdata_identity(identity, owner, kind, description):
    expected_type = stat.S_IFDIR if kind == "directory" else stat.S_IFREG
    _require(stat.S_IFMT(identity.mode) == expected_type, f"{description} type differs")
    _require((identity.uid, identity.gid) == owner, f"{description} ownership differs")
    # reject regular hard links while allowing normal directory link counts
    if kind == "file":
        _require(identity.links == 1, f"{description} is hard-linked")


# scan one directory through already-open descriptors
def _scan_directory(
    descriptor,
    relative,
    owner,
    entries,
    limits,
    depth,
):
    _require(depth <= limits[1], "PGDATA directory depth exceeds its bound")
    try:
        children = sorted(os.scandir(descriptor), key=lambda entry: entry.name)
    except OSError as error:
        raise ConsumedPgdataResetError("PGDATA directory scan failed") from error
    # inspect every direct child without following links
    for child in children:
        name = child.name
        _require(
            name not in {".", ".."} and "/" not in name and "\x00" not in name,
            "PGDATA entry name is invalid",
        )
        child_relative = relative / name
        relative_text = child_relative.as_posix()
        _require(
            len(relative_text.encode("utf-8")) <= limits[2],
            "PGDATA relative path exceeds its bound",
        )
        _require(len(entries) < limits[0], "PGDATA entry count exceeds its bound")
        try:
            metadata = child.stat(follow_symlinks=False)
        except OSError as error:
            raise ConsumedPgdataResetError("PGDATA entry stat failed") from error
        identity = _file_identity(metadata)
        # reject symlinks and every non-file non-directory object
        if stat.S_ISLNK(metadata.st_mode):
            raise ConsumedPgdataResetError(
                f"PGDATA symlink is forbidden: {relative_text}"
            )
        # descend only through descriptor-bound directories
        if stat.S_ISDIR(metadata.st_mode):
            _validate_pgdata_identity(identity, owner, "directory", relative_text)
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
            try:
                child_descriptor = os.open(name, flags, dir_fd=descriptor)
            except OSError as error:
                raise ConsumedPgdataResetError(
                    "PGDATA directory open failed"
                ) from error
            try:
                opened_identity = _file_identity(os.fstat(child_descriptor))
                _require(
                    opened_identity == identity, "PGDATA directory changed during scan"
                )
                entries.append(InventoryEntry(relative_text, "directory", identity))
                _scan_directory(
                    child_descriptor,
                    child_relative,
                    owner,
                    entries,
                    limits,
                    depth + 1,
                )
                _require(
                    _file_identity(os.fstat(child_descriptor)) == identity,
                    "PGDATA directory changed during scan",
                )
            finally:
                os.close(child_descriptor)
            continue
        # admit regular files only
        if stat.S_ISREG(metadata.st_mode):
            _validate_pgdata_identity(identity, owner, "file", relative_text)
            _require(
                relative_text != "postmaster.pid", "PGDATA postmaster.pid is present"
            )
            entries.append(InventoryEntry(relative_text, "file", identity))
            continue
        raise ConsumedPgdataResetError(
            f"PGDATA special file is forbidden: {relative_text}"
        )


# derive the exact digest and byte totals for sealed entries
def _inventory_summary(entries):
    records = [
        {
            "identity": _identity_record(entry.identity),
            "kind": entry.kind,
            "relativePath": entry.relative_path,
        }
        for entry in entries
    ]
    logical = sum(entry.identity.size for entry in entries if entry.kind == "file")
    allocated = sum(
        entry.identity.allocated_bytes for entry in entries if entry.kind == "file"
    )
    return _json_sha256(records), logical, allocated


# scan and seal one already-open PGDATA root
def _inventory(descriptor, owner, limits):
    entries = []
    _scan_directory(
        descriptor,
        PurePosixPath("."),
        owner,
        entries,
        limits,
        0,
    )
    normalized = tuple(sorted(entries, key=lambda entry: entry.relative_path))
    digest, logical, allocated = _inventory_summary(normalized)
    return normalized, digest, logical, allocated


# prove no nested mount or other filesystem view exposes the reset root
def _reject_nested_mounts(records, root, primary):
    nested = []
    aliases = []
    target_fs_root = (
        PurePosixPath(primary.root) / root.relative_to(primary.mountpoint).as_posix()
    )
    # compare every decoded mountpoint and alternate filesystem view
    for record in records:
        mountpoint = Path(record.mountpoint)
        # reject alternate same-device views of the target or its ancestors
        if (
            record != primary
            and record.device == primary.device
            and record.filesystem_type == primary.filesystem_type
            and _paths_intersect(PurePosixPath(record.root), target_fs_root)
        ):
            aliases.append(record.mountpoint)
        # retain equality or descendants including same-device bind mounts
        if mountpoint == root:
            nested.append(record.mountpoint)
            continue
        try:
            mountpoint.relative_to(root)
            nested.append(record.mountpoint)
        except ValueError:
            pass
    _require(not nested, f"PGDATA contains a nested mount: {nested}")
    _require(not aliases, f"PGDATA has an alternate mount alias: {aliases}")


# build the digestable core of one reset plan
def _plan_record(plan, include_plan_sha256=True):
    record = {
        "schemaVersion": plan.schema_version,
        "kind": "weather-native-consumed-pgdata-reset-plan",
        "fixtureId": plan.fixture_id,
        "volumeName": plan.volume_name,
        "volumeDevice": plan.volume_device,
        "markerIdentitySha256": plan.marker_identity_sha256,
        "databaseOwner": {"uid": plan.database_uid, "gid": plan.database_gid},
        "rootIdentity": _identity_record(plan.root_identity),
        "parentIdentity": _identity_record(plan.parent_identity),
        "mountIdentity": _mount_record(plan.mount_identity),
        "inventorySha256": plan.inventory_sha256,
        "entryCount": len(plan.entries),
        "logicalBytes": plan.logical_bytes,
        "allocatedBytes": plan.allocated_bytes,
        "limits": {
            "maxEntries": plan.max_entries,
            "maxDepth": plan.max_depth,
            "maxPathBytes": plan.max_path_bytes,
        },
    }
    # expose the outer seal only after it has been computed
    if include_plan_sha256:
        record["planSha256"] = plan.plan_sha256
    return record


# expose one immutable plan as json receipt data
def describe_consumed_pgdata(plan):
    """Return the closed JSON-compatible schema for one reset plan."""
    _require(isinstance(plan, ConsumedPgdataResetPlan), "reset plan type differs")
    inventory_sha256, logical, allocated = _inventory_summary(plan.entries)
    _require(
        (
            inventory_sha256,
            logical,
            allocated,
        )
        == (
            plan.inventory_sha256,
            plan.logical_bytes,
            plan.allocated_bytes,
        ),
        "reset plan inventory seal differs",
    )
    _require(
        _json_sha256(_plan_record(plan, include_plan_sha256=False)) == plan.plan_sha256,
        "reset plan seal differs",
    )
    return _plan_record(plan)


# inspect one consumed PGDATA tree without mutating it
def inspect_consumed_pgdata(
    volume_device,
    marker,
    *,
    max_entries=DEFAULT_MAX_ENTRIES,
    max_depth=DEFAULT_MAX_DEPTH,
    max_path_bytes=DEFAULT_MAX_PATH_BYTES,
):
    """Return a sealed descriptor-walk plan for one exact consumed slot."""
    fixture_id = _validate_marker(marker)
    database_owner = DATABASE_OWNER
    _require(
        all(
            isinstance(value, int) and not isinstance(value, bool) and value > 0
            for value in (max_entries, max_depth, max_path_bytes)
        ),
        "inventory limits are invalid",
    )
    limits = (max_entries, max_depth, max_path_bytes)
    volume_root = _canonical(Path(marker["volumeRoot"]), "fixture volume root")
    mountpoint = _canonical(Path(marker["mountpoint"]), "fixture mountpoint")
    root = _canonical(Path(volume_device), "consumed volume device")
    expected_names = {
        f"{marker['volumeNamespacePrefix']}{suffix}" for suffix in VOLUME_SUFFIXES
    }
    _require(
        root.parent == volume_root and root.name in expected_names,
        "consumed volume device is outside the fixed slot namespace",
    )
    root_metadata = os.lstat(root)
    root_identity = _file_identity(root_metadata)
    _validate_pgdata_identity(root_identity, database_owner, "directory", "PGDATA root")
    _require(stat.S_IMODE(root_identity.mode) == 0o700, "PGDATA root mode differs")
    parent_identity = _file_identity(os.lstat(volume_root))
    _require(stat.S_ISDIR(parent_identity.mode), "fixture volume root type differs")
    records = _mount_records()
    mount_identity = _exact_mount(records, mountpoint, "fixture")
    _require(
        mount_identity.filesystem_type == "ext4"
        and root_identity.device
        == parent_identity.device
        == os.stat(mountpoint).st_dev,
        "consumed volume device crosses the dedicated mount",
    )
    _reject_nested_mounts(records, root, mount_identity)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        descriptor = os.open(root, flags)
    except OSError as error:
        raise ConsumedPgdataResetError("PGDATA root open failed") from error
    try:
        _require(
            _file_identity(os.fstat(descriptor)) == root_identity, "PGDATA root changed"
        )
        entries, digest, logical, allocated = _inventory(
            descriptor, database_owner, limits
        )
        _require(
            _file_identity(os.fstat(descriptor)) == root_identity, "PGDATA root changed"
        )
    finally:
        os.close(descriptor)
    marker_digest = _json_sha256(marker)
    placeholder = ConsumedPgdataResetPlan(
        schema_version=1,
        fixture_id=fixture_id,
        volume_name=root.name,
        volume_device=str(root),
        marker_identity_sha256=marker_digest,
        database_uid=database_owner[0],
        database_gid=database_owner[1],
        root_identity=root_identity,
        parent_identity=parent_identity,
        mount_identity=mount_identity,
        entries=entries,
        inventory_sha256=digest,
        logical_bytes=logical,
        allocated_bytes=allocated,
        max_entries=max_entries,
        max_depth=max_depth,
        max_path_bytes=max_path_bytes,
        plan_sha256="",
    )
    plan_sha256 = _json_sha256(_plan_record(placeholder, include_plan_sha256=False))
    return ConsumedPgdataResetPlan(
        **{
            field: getattr(placeholder, field)
            for field in placeholder.__dataclass_fields__
            if field != "plan_sha256"
        },
        plan_sha256=plan_sha256,
    )


# open one relative directory chain without following links
def _open_relative_directory(root_descriptor, parts):
    descriptor = os.dup(root_descriptor)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        # open each already-approved direct component
        for part in parts:
            next_descriptor = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


# compare one live deletion target with its sealed type and identity
def _require_deletion_target(parent_descriptor, name, entry):
    try:
        metadata = os.stat(name, dir_fd=parent_descriptor, follow_symlinks=False)
    except OSError as error:
        raise ConsumedPgdataResetError(
            "approved deletion target is unavailable"
        ) from error
    identity = _file_identity(metadata)
    # directory timestamps and link counts change after approved child removals
    if entry.kind == "directory":
        stable = (
            identity.device,
            identity.inode,
            stat.S_IFMT(identity.mode),
            stat.S_IMODE(identity.mode),
            identity.uid,
            identity.gid,
        )
        expected = (
            entry.identity.device,
            entry.identity.inode,
            stat.S_IFMT(entry.identity.mode),
            stat.S_IMODE(entry.identity.mode),
            entry.identity.uid,
            entry.identity.gid,
        )
        _require(stable == expected, "approved directory deletion target changed")
        return
    _require(identity == entry.identity, "approved file deletion target changed")


# report actual filesystem headroom without cleanup credit
def _headroom(path):
    values = os.statvfs(path)
    return {
        "availableBytes": values.f_bavail * values.f_frsize,
        "freeBytes": values.f_bfree * values.f_frsize,
        "totalBytes": values.f_blocks * values.f_frsize,
        "fragmentSize": values.f_frsize,
    }


# reset one previously sealed consumed PGDATA tree
def reset_consumed_pgdata(plan, marker, revalidate):
    """Empty one exact sealed PGDATA root after durable intent revalidation."""
    _require(isinstance(plan, ConsumedPgdataResetPlan), "reset plan type differs")
    _require(callable(revalidate), "reset intent revalidation callback is required")
    describe_consumed_pgdata(plan)
    fixture_id = _validate_marker(marker)
    _require(
        fixture_id == plan.fixture_id
        and _json_sha256(marker) == plan.marker_identity_sha256,
        "reset marker identity differs from the plan",
    )
    root = _canonical(Path(plan.volume_device), "consumed volume device")
    volume_root = _canonical(Path(marker["volumeRoot"]), "fixture volume root")
    mountpoint = _canonical(Path(marker["mountpoint"]), "fixture mountpoint")
    _require(
        root.parent == volume_root and root.name == plan.volume_name,
        "reset root differs",
    )
    records = _mount_records()
    _require(
        _exact_mount(records, mountpoint, "fixture") == plan.mount_identity,
        "fixture mount identity changed after inspection",
    )
    _reject_nested_mounts(records, root, plan.mount_identity)
    _require(
        _file_identity(os.lstat(volume_root)) == plan.parent_identity,
        "fixture volume root identity changed after inspection",
    )
    _require(
        _file_identity(os.lstat(root)) == plan.root_identity,
        "PGDATA root identity changed after inspection",
    )
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        root_descriptor = os.open(root, flags)
    except OSError as error:
        raise ConsumedPgdataResetError(
            "PGDATA root open failed after intent"
        ) from error
    mutation_started = False
    try:
        _require(
            _file_identity(os.fstat(root_descriptor)) == plan.root_identity,
            "PGDATA root changed after intent",
        )
        current = _inventory(
            root_descriptor,
            (plan.database_uid, plan.database_gid),
            (plan.max_entries, plan.max_depth, plan.max_path_bytes),
        )
        _require(
            current
            == (
                plan.entries,
                plan.inventory_sha256,
                plan.logical_bytes,
                plan.allocated_bytes,
            ),
            "PGDATA inventory changed after inspection",
        )
        # revalidate durable authority only after the fresh complete inventory
        intent = revalidate(plan)
        _require(
            intent == {"resetIntentStored": True, "planSha256": plan.plan_sha256},
            "durable reset intent revalidation failed",
        )
        # bind the opened and named root again after external revalidation
        _require(
            _file_identity(os.fstat(root_descriptor)) == plan.root_identity,
            "opened PGDATA root changed after intent",
        )
        _require(
            _file_identity(os.lstat(root)) == plan.root_identity,
            "PGDATA root path changed after intent",
        )
        _require(
            _file_identity(os.lstat(volume_root)) == plan.parent_identity,
            "fixture volume root changed after intent",
        )
        post_intent_mounts = _mount_records()
        _reject_nested_mounts(post_intent_mounts, root, plan.mount_identity)
        _require(
            _exact_mount(post_intent_mounts, mountpoint, "fixture")
            == plan.mount_identity,
            "fixture mount identity changed after intent",
        )
        deletion_order = sorted(
            plan.entries,
            key=lambda entry: (
                -len(PurePosixPath(entry.relative_path).parts),
                entry.kind == "directory",
                entry.relative_path,
            ),
        )
        # remove only exact approved descendants from deepest to shallowest
        for entry in deletion_order:
            relative = PurePosixPath(entry.relative_path)
            parent_descriptor = _open_relative_directory(
                root_descriptor, relative.parts[:-1]
            )
            try:
                name = relative.parts[-1]
                _require_deletion_target(parent_descriptor, name, entry)
                mutation_started = True
                # use the type-specific descriptor-relative removal only
                if entry.kind == "directory":
                    os.rmdir(name, dir_fd=parent_descriptor)
                else:
                    os.unlink(name, dir_fd=parent_descriptor)
                os.fsync(parent_descriptor)
            finally:
                os.close(parent_descriptor)
        remaining, _, _, _ = _inventory(
            root_descriptor,
            (plan.database_uid, plan.database_gid),
            (plan.max_entries, plan.max_depth, plan.max_path_bytes),
        )
        _require(not remaining, "PGDATA reset root is not empty")
        final_root = _file_identity(os.fstat(root_descriptor))
        _require(
            (
                final_root.device,
                final_root.inode,
                final_root.uid,
                final_root.gid,
                stat.S_IFMT(final_root.mode),
                stat.S_IMODE(final_root.mode),
            )
            == (
                plan.root_identity.device,
                plan.root_identity.inode,
                plan.root_identity.uid,
                plan.root_identity.gid,
                stat.S_IFMT(plan.root_identity.mode),
                stat.S_IMODE(plan.root_identity.mode),
            ),
            "PGDATA root identity changed during reset",
        )
        os.fsync(root_descriptor)
    except BaseException as error:
        # never retry or replay a possibly partial mutation
        detail = "consumed PGDATA reset failed"
        if mutation_started:
            detail += "; mutation may be partial and this plan must not be replayed"
        # retain closed reset failures without hiding interrupts
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise ConsumedPgdataResetError(detail) from error
        if isinstance(error, ConsumedPgdataResetError):
            raise ConsumedPgdataResetError(f"{detail}: {error}") from error
        raise ConsumedPgdataResetError(detail) from error
    finally:
        os.close(root_descriptor)
    parent_descriptor = os.open(volume_root, flags)
    try:
        _require(
            _file_identity(os.fstat(parent_descriptor)) == plan.parent_identity,
            "fixture volume root changed during reset",
        )
        os.fsync(parent_descriptor)
    finally:
        os.close(parent_descriptor)
    # reprove the root path and mount boundary before reporting actual headroom
    final_path = _canonical(root, "consumed volume device")
    final_path_identity = _file_identity(os.lstat(final_path))
    _require(
        (
            final_path_identity.device,
            final_path_identity.inode,
            final_path_identity.uid,
            final_path_identity.gid,
            stat.S_IFMT(final_path_identity.mode),
            stat.S_IMODE(final_path_identity.mode),
        )
        == (
            plan.root_identity.device,
            plan.root_identity.inode,
            plan.root_identity.uid,
            plan.root_identity.gid,
            stat.S_IFMT(plan.root_identity.mode),
            stat.S_IMODE(plan.root_identity.mode),
        ),
        "PGDATA root path identity changed during reset",
    )
    final_mounts = _mount_records()
    _reject_nested_mounts(final_mounts, root, plan.mount_identity)
    _require(
        _exact_mount(final_mounts, mountpoint, "fixture") == plan.mount_identity,
        "fixture mount identity changed during reset",
    )
    return {
        "schemaVersion": 1,
        "kind": "weather-native-consumed-pgdata-reset-complete",
        "fixtureId": plan.fixture_id,
        "volumeName": plan.volume_name,
        "volumeDevice": plan.volume_device,
        "planSha256": plan.plan_sha256,
        "inventorySha256": plan.inventory_sha256,
        "deletedEntryCount": len(plan.entries),
        "deletedLogicalBytes": plan.logical_bytes,
        "deletedAllocatedBytes": plan.allocated_bytes,
        "rootPreserved": True,
        "rootEmpty": True,
        "postResetHeadroom": {
            "root": _headroom(Path("/")),
            "fixture": _headroom(mountpoint),
        },
        "prospectiveCleanupCreditBytes": 0,
        "automaticReplayAttempted": False,
    }
