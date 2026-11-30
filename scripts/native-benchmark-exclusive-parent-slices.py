#!/usr/bin/env python3
"""Own fresh systemd slice parents for one disposable benchmark lifecycle."""

import hashlib
import json
import os
import platform
import re
import secrets
import stat
import time
from pathlib import Path

CONTRACT = "weather-native-exclusive-parent-slices/v1"
DOCKER = "/usr/bin/docker"
SYSTEMCTL = "/usr/bin/systemctl"
BUSCTL = "/usr/bin/busctl"
CGROUP_ROOT = Path("/sys/fs/cgroup")
FIXED_PARENT = CGROUP_ROOT / "docker.slice" / "docker-workload.slice"
FIXTURE_ID = re.compile(r"rust-rewrite-[0-9a-f]{16}")
TOKEN = re.compile(r"[0-9a-f]{32}")
DECIMAL = re.compile(r"(?:0|[1-9][0-9]*)")
UNIT = re.compile(r"docker-workload-weathernative[0-9a-f]{32}(?:-(?:app|db))?\.slice")
SHA256 = re.compile(r"[0-9a-f]{64}")
BOOT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
JOB = re.compile(r'o "/org/freedesktop/systemd1/job/[1-9][0-9]*"')
TOP_KEYS = {
    "cgroupMount",
    "contractVersion",
    "fixtureId",
    "host",
    "lifecycleId",
    "parents",
    "state",
    "token",
}
PARENT_KEYS = {
    "controlGroup",
    "description",
    "device",
    "inode",
    "opening",
    "path",
    "role",
    "state",
    "unit",
}
OPENING_KEYS = {
    "cgroupEvents",
    "cgroupProcs",
    "children",
    "memoryCurrent",
    "memoryPeak",
}
PARENT_ROLES = ("common", "application", "database")
DOCKER_ROLES = {
    "api": "application",
    "application": "application",
    "web": "application",
    "worker": "application",
    "database": "database",
    "postgres": "database",
}
SYSTEMD_JOB_TIMEOUT_SECONDS = 30.0
SYSTEMD_QUERY_TIMEOUT_SECONDS = 5.0
SYSTEMD_POLL_SECONDS = 0.1


class ExclusiveParentSliceError(RuntimeError):
    """Report one unsafe or incomplete exclusive-parent lifecycle."""


# enforce one slice invariant
def require(condition, message):
    # reject unsafe slice evidence
    if not condition:
        raise ExclusiveParentSliceError(message)


# decode one bounded command output
def _command_text(result, label):
    raw = result.stdout
    require(
        isinstance(raw, bytes) and len(raw) <= 1024 * 1024, f"{label} output is invalid"
    )
    try:
        return raw.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError as error:
        raise ExclusiveParentSliceError(f"{label} output is not UTF-8") from error


# read one bounded kernel control file
def _read_text(path, maximum=1024 * 1024):
    with Path(path).open("rb") as handle:
        data = handle.read(maximum + 1)
    require(len(data) <= maximum, f"{path} exceeds its fixed bound")
    try:
        return data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise ExclusiveParentSliceError(f"{path} is not UTF-8") from error


# retain one canonical filesystem path
def _canonical(path):
    value = Path(path)
    require(value.resolve(strict=True) == value, f"{value} is not canonical")
    return value


# list direct cgroup directories only
def _child_directories(path):
    return sorted(
        entry.name
        # retain only direct cgroup children
        for entry in Path(path).iterdir()
        if entry.is_dir()
    )


# parse one canonical key-value counter file
def _named_counters(raw, label):
    result = {}
    # retain each unique kernel counter
    for line in raw.splitlines():
        fields = line.split(" ")
        require(
            len(fields) == 2
            and fields[0] not in result
            and DECIMAL.fullmatch(fields[1]) is not None,
            f"{label} contains an invalid counter",
        )
        result[fields[0]] = fields[1]
    require(bool(result), f"{label} is empty")
    return result


# prove one canonical cgroup v2 mount and fixed Docker hierarchy
def _cgroup_mount():
    root = _canonical(CGROUP_ROOT)
    lines = _read_text("/proc/self/mountinfo").splitlines()
    matches = []
    # retain exact cgroup root mounts only
    for line in lines:
        halves = line.split(" - ")
        fields = halves[0].split(" ") if len(halves) == 2 else []
        kind = halves[1].split(" ")[0] if len(halves) == 2 else ""
        # retain one exact unified mount
        if len(fields) >= 6 and fields[4] == str(CGROUP_ROOT):
            matches.append((kind, line))
    require(
        len(matches) == 1 and matches[0][0] == "cgroup2",
        "exactly one cgroup v2 root mount is required",
    )
    root_stat = root.stat()
    parent = _canonical(FIXED_PARENT)
    parent_stat = parent.stat()
    require(
        stat.S_ISDIR(root_stat.st_mode)
        and stat.S_ISDIR(parent_stat.st_mode)
        and root_stat.st_dev == parent_stat.st_dev,
        "fixed Docker workload parent is not on the cgroup mount",
    )
    return {
        "device": str(root_stat.st_dev),
        "inode": str(root_stat.st_ino),
        "mountLineSha256": hashlib.sha256(matches[0][1].encode()).hexdigest(),
        "path": str(root),
    }


# require the exact physical host and Docker cgroup runtime
def _host_identity(command):
    require(os.geteuid() == 0, "root is required for exclusive slice ownership")
    info_result = command([DOCKER, "info", "--format", "{{json .}}"], timeout=30)
    try:
        info = json.loads(_command_text(info_result, "docker info"))
    except json.JSONDecodeError as error:
        raise ExclusiveParentSliceError("docker info is not JSON") from error
    require(isinstance(info, dict), "docker info is not an object")
    hostname = info.get("Name")
    architecture = info.get("Architecture")
    cgroup_driver = info.get("CgroupDriver")
    cgroup_version = str(info.get("CgroupVersion"))
    require(
        hostname == "blueberry"
        and architecture in {"aarch64", "arm64"}
        and cgroup_driver == "systemd"
        and cgroup_version == "2",
        "Blueberry ARM64 Docker systemd cgroup v2 is required",
    )
    require(
        platform.node() == "blueberry" and platform.machine() in {"aarch64", "arm64"},
        "kernel host differs from Blueberry ARM64",
    )
    boot_id = _read_text("/proc/sys/kernel/random/boot_id", 128).strip()
    require(BOOT_ID.fullmatch(boot_id) is not None, "kernel boot identity is invalid")
    return {
        "architecture": "aarch64",
        "bootId": boot_id,
        "cgroupDriver": cgroup_driver,
        "cgroupVersion": cgroup_version,
        "hostname": hostname,
    }


_UNIT_PROPERTIES = (
    "ActiveState",
    "ControlGroup",
    "Description",
    "DropInPaths",
    "FragmentPath",
    "Job",
    "LoadState",
    "SourcePath",
    "SubState",
    "Transient",
    "UnitFileState",
)


# read the exact systemd ownership properties for one unit
def _unit_properties(unit, command, timeout=SYSTEMD_QUERY_TIMEOUT_SECONDS):
    result = command(
        [
            SYSTEMCTL,
            "show",
            unit,
            "--all",
            # query even empty source and job fields
            *(f"--property={key}" for key in _UNIT_PROPERTIES),
        ],
        timeout=timeout,
        check=False,
    )
    text = _command_text(result, f"systemd unit {unit}")
    properties = {}
    # parse each unique requested property
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        require(
            separator == "=" and key not in properties,
            f"systemd unit {unit} properties are invalid",
        )
        properties[key] = value
    require(
        set(properties) == set(_UNIT_PROPERTIES),
        f"systemd unit {unit} property set differs",
    )
    return properties


# distinguish a fileless inactive slice name from a configured or running unit
def _unit_absent(properties):
    return (
        properties["LoadState"] in {"not-found", "loaded"}
        and properties["ActiveState"] == "inactive"
        and properties["SubState"] == "dead"
        and properties["Transient"] == "no"
        and all(
            properties[key] == ""
            for key in (
                "ControlGroup",
                "DropInPaths",
                "FragmentPath",
                "Job",
                "SourcePath",
                "UnitFileState",
            )
        )
    )


# build one exact transient-slice D-Bus call
def _start_command(unit, description):
    return [
        BUSCTL,
        "call",
        "--system",
        "org.freedesktop.systemd1",
        "/org/freedesktop/systemd1",
        "org.freedesktop.systemd1.Manager",
        "StartTransientUnit",
        "ssa(sv)a(sa(sv))",
        unit,
        "fail",
        "5",
        "Description",
        "s",
        description,
        "CPUAccounting",
        "b",
        "true",
        # the default weight enables child cpu.max on cgroup v2 without setting a quota
        "CPUWeight",
        "t",
        "100",
        "MemoryAccounting",
        "b",
        "true",
        "TasksAccounting",
        "b",
        "true",
        "0",
    ]


# build one exact transient-unit stop call
def _stop_command(unit):
    return [
        BUSCTL,
        "call",
        "--system",
        "org.freedesktop.systemd1",
        "/org/freedesktop/systemd1",
        "org.freedesktop.systemd1.Manager",
        "StopUnit",
        "ss",
        unit,
        "fail",
    ]


# validate one accepted systemd asynchronous job
def _unit_job(result, label):
    value = _command_text(result, label)
    require(JOB.fullmatch(value) is not None, f"{label} job identity is invalid")
    return value


# derive one exact role path from journal-owned unit names
def _derived_path(parents, role):
    require(
        isinstance(parents, dict)
        and set(parents) == set(PARENT_ROLES)
        and role in PARENT_ROLES,
        "exclusive parent path input differs",
    )
    common = FIXED_PARENT / parents["common"]["unit"]
    # place the common parent directly below the fixed Docker workload slice
    if role == "common":
        return common
    return common / parents[role]["unit"]


# identify a completely absent cgroup path
def _path_absent(path):
    value = Path(path)
    return not value.exists() and not value.is_symlink()


# capture one empty fresh slice opening
def _opening(path):
    events_raw = _read_text(path / "cgroup.events")
    procs_raw = _read_text(path / "cgroup.procs")
    current_raw = _read_text(path / "memory.current").strip()
    peak_raw = _read_text(path / "memory.peak").strip()
    events = _named_counters(events_raw, "cgroup.events")
    children = _child_directories(path)
    require(
        events.get("populated") == "0"
        and procs_raw.strip() == ""
        and children == []
        and current_raw == "0"
        and peak_raw == "0",
        "new transient slice is not fresh and empty",
    )
    return {
        "cgroupEvents": events_raw,
        "cgroupProcs": procs_raw,
        "children": children,
        "memoryCurrent": current_raw,
        "memoryPeak": peak_raw,
    }


# wait for one asynchronous systemd activation job
def _wait_active(planned, command):
    deadline = time.monotonic() + SYSTEMD_JOB_TIMEOUT_SECONDS
    # observe one bounded job completion without retrying the mutation
    for _attempt in range(50):
        remaining = deadline - time.monotonic()
        # stop before starting a command beyond the monotonic deadline
        if remaining <= 0:
            break
        properties = _unit_properties(
            planned["unit"], command, min(SYSTEMD_QUERY_TIMEOUT_SECONDS, remaining)
        )
        # inactive fileless slices can have a generated description
        if not _unit_absent(properties) and properties["Description"]:
            require(
                properties["Description"] == planned["description"],
                f"transient slice {planned['unit']} ownership differs",
            )
        # accept only the complete transient active state
        if (
            properties["LoadState"] == "loaded"
            and properties["ActiveState"] == "active"
            and properties["SubState"] == "active"
            and properties["Transient"] == "yes"
        ):
            return properties
        time.sleep(min(SYSTEMD_POLL_SECONDS, max(0.0, deadline - time.monotonic())))
    raise ExclusiveParentSliceError(
        f"transient slice {planned['unit']} did not activate"
    )


# validate one active owned transient slice
def _active_parent(planned, common, mount, properties):
    require(
        properties["LoadState"] == "loaded"
        and properties["ActiveState"] == "active"
        and properties["SubState"] == "active"
        and properties["Transient"] == "yes"
        and properties["Description"] == planned["description"],
        f"transient slice {planned['unit']} ownership differs",
    )
    control_group = properties["ControlGroup"]
    require(
        control_group.startswith("/docker.slice/docker-workload.slice/"),
        "transient slice left the fixed Docker workload hierarchy",
    )
    path = CGROUP_ROOT / control_group.removeprefix("/")
    canonical = _canonical(path)
    metadata = canonical.stat()
    require(
        stat.S_ISDIR(metadata.st_mode) and str(metadata.st_dev) == mount["device"],
        "transient slice is not on the admitted cgroup mount",
    )
    # require the common parent directly under the fixed workload slice
    if common is None:
        expected = FIXED_PARENT / planned["unit"]
        require(
            canonical == expected, "common slice is not a direct Docker workload child"
        )
    else:
        expected = Path(common["path"]) / planned["unit"]
        # require exact direct child placement and basename
        require(
            canonical == expected,
            "application or database slice is not a direct common child",
        )
    return {
        "controlGroup": control_group,
        "description": planned["description"],
        "device": str(metadata.st_dev),
        "inode": str(metadata.st_ino),
        "opening": _opening(canonical),
        "path": str(canonical),
        "role": planned["role"],
        "state": "active",
        "unit": planned["unit"],
    }


# create the three exact role plans
def _plans(fixture_id, token):
    prefix = f"docker-workload-weathernative{token}"
    units = {
        "common": f"{prefix}.slice",
        "application": f"{prefix}-app.slice",
        "database": f"{prefix}-db.slice",
    }
    result = {}
    # create each closed planned record
    for role in PARENT_ROLES:
        description = f"Weather native benchmark {fixture_id} {token} {role}"
        result[role] = {
            "controlGroup": None,
            "description": description,
            "device": None,
            "inode": None,
            "opening": None,
            "path": None,
            "role": role,
            "state": "planned",
            "unit": units[role],
        }
    return result


# open one fresh exclusive application and database parent set
def open_slices(fixture_id, journal, persist, command):
    require(
        FIXTURE_ID.fullmatch(fixture_id or "") is not None,
        "fixture identity is invalid",
    )
    require(
        isinstance(journal, dict) and "exclusiveParentSlices" not in journal,
        "exclusive parent journal already exists",
    )
    require(callable(persist) and callable(command), "slice adapters are invalid")
    host = _host_identity(command)
    mount = _cgroup_mount()
    # do not activate controllers in shared ancestors as a side effect of the fixture
    require(
        "cpu" in _read_text(FIXED_PARENT / "cgroup.subtree_control").split(),
        "shared Docker workload CPU controller is not already enabled",
    )
    token = secrets.token_hex(16)
    require(TOKEN.fullmatch(token) is not None, "random lifecycle token is invalid")
    record = {
        "cgroupMount": mount,
        "contractVersion": CONTRACT,
        "fixtureId": fixture_id,
        "host": host,
        "lifecycleId": f"{fixture_id}:{token}",
        "parents": _plans(fixture_id, token),
        "state": "opening",
        "token": token,
    }
    journal["exclusiveParentSlices"] = record
    persist()
    # prove every random unit and exact role path is absent before mutation
    for role, parent in record["parents"].items():
        require(
            _unit_absent(_unit_properties(parent["unit"], command)),
            f"transient slice {parent['unit']} already exists",
        )
        require(
            _path_absent(_derived_path(record["parents"], role)),
            f"transient slice {parent['unit']} path already exists",
        )
    common = None
    # activate parents in dependency order
    for role in PARENT_ROLES:
        planned = record["parents"][role]
        require(
            _unit_absent(_unit_properties(planned["unit"], command))
            and _path_absent(_derived_path(record["parents"], role)),
            f"transient slice {planned['unit']} appeared before start",
        )
        planned["state"] = "starting"
        persist()
        result = command(
            _start_command(planned["unit"], planned["description"]), timeout=30
        )
        _unit_job(result, f"start {planned['unit']}")
        properties = _wait_active(planned, command)
        active = _active_parent(planned, common, mount, properties)
        record["parents"][role] = active
        persist()
        # retain the common identity for direct-child checks
        if role == "common":
            common = active
    record["state"] = "active"
    persist()
    return record


# require one complete journaled slice record
def _validate_record(fixture_id, record):
    require(
        isinstance(record, dict)
        and set(record) == TOP_KEYS
        and record["contractVersion"] == CONTRACT
        and record["fixtureId"] == fixture_id
        and TOKEN.fullmatch(record.get("token", "")) is not None
        and record["lifecycleId"] == f"{fixture_id}:{record['token']}"
        and record["state"] in {"opening", "active", "cleaning", "removed"}
        and isinstance(record["host"], dict)
        and set(record["host"])
        == {
            "architecture",
            "bootId",
            "cgroupDriver",
            "cgroupVersion",
            "hostname",
        }
        and record["host"]["architecture"] == "aarch64"
        and BOOT_ID.fullmatch(record["host"]["bootId"] or "") is not None
        and record["host"]["cgroupDriver"] == "systemd"
        and record["host"]["cgroupVersion"] == "2"
        and record["host"]["hostname"] == "blueberry"
        and isinstance(record["cgroupMount"], dict)
        and set(record["cgroupMount"])
        == {
            "device",
            "inode",
            "mountLineSha256",
            "path",
        }
        and record["cgroupMount"]["path"] == str(CGROUP_ROOT)
        and all(
            isinstance(record["cgroupMount"][key], str)
            and DECIMAL.fullmatch(record["cgroupMount"][key]) is not None
            for key in ("device", "inode")
        )
        and SHA256.fullmatch(record["cgroupMount"]["mountLineSha256"] or "") is not None
        and isinstance(record["parents"], dict)
        and set(record["parents"]) == set(PARENT_ROLES),
        "exclusive parent journal identity differs",
    )
    expected = _plans(fixture_id, record["token"])
    # validate every closed parent identity
    for role in PARENT_ROLES:
        parent = record["parents"][role]
        require(
            isinstance(parent, dict)
            and set(parent) == PARENT_KEYS
            and parent["role"] == role
            and parent["unit"] == expected[role]["unit"]
            and parent["description"] == expected[role]["description"]
            and UNIT.fullmatch(parent["unit"] or "") is not None
            and parent["state"]
            in {
                "planned",
                "starting",
                "active",
                "stopping",
                "removed",
            },
            f"exclusive parent {role} journal differs",
        )
        identity = (
            parent["controlGroup"],
            parent["device"],
            parent["inode"],
            parent["path"],
        )
        # require either no observed identity or one complete observed identity
        if all(value is None for value in identity):
            require(
                parent["opening"] is None,
                f"exclusive parent {role} has opening proof without identity",
            )
            continue
        require(
            all(value is not None for value in identity)
            and isinstance(parent["controlGroup"], str)
            and isinstance(parent["device"], str)
            and DECIMAL.fullmatch(parent["device"]) is not None
            and isinstance(parent["inode"], str)
            and DECIMAL.fullmatch(parent["inode"]) is not None
            and isinstance(parent["path"], str),
            f"exclusive parent {role} observed identity differs",
        )
        expected_path = _derived_path(record["parents"], role)
        expected_control_group = f"/{expected_path.relative_to(CGROUP_ROOT)}"
        require(
            parent["path"] == str(expected_path)
            and parent["controlGroup"] == expected_control_group,
            f"exclusive parent {role} path hierarchy differs",
        )
        # require fresh opening proof only for an admitted active parent
        if parent["state"] == "active":
            require(
                isinstance(parent["opening"], dict)
                and set(parent["opening"]) == OPENING_KEYS,
                f"exclusive parent {role} active opening proof differs",
            )
        else:
            require(
                parent["opening"] is None
                or (
                    isinstance(parent["opening"], dict)
                    and set(parent["opening"]) == OPENING_KEYS
                ),
                f"exclusive parent {role} cleanup proof differs",
            )
    return record


# require an exact empty parent before stopping it
def _require_empty(parent):
    path = _canonical(Path(parent["path"]))
    metadata = path.stat()
    require(
        path.is_relative_to(FIXED_PARENT)
        and str(metadata.st_dev) == parent["device"]
        and str(metadata.st_ino) == parent["inode"],
        f"exclusive parent {parent['role']} path identity changed",
    )
    events = _named_counters(_read_text(path / "cgroup.events"), "cgroup.events")
    procs = _read_text(path / "cgroup.procs").strip()
    children = _child_directories(path)
    require(
        events.get("populated") == "0" and procs == "" and children == [],
        f"exclusive parent {parent['role']} still has descendants",
    )


# wait for one stopped transient unit to unload
def _wait_absent(parent, command):
    deadline = time.monotonic() + SYSTEMD_JOB_TIMEOUT_SECONDS
    # use one bounded reconciliation loop
    for _attempt in range(50):
        remaining = deadline - time.monotonic()
        # stop before starting a command beyond the monotonic deadline
        if remaining <= 0:
            break
        properties = _unit_properties(
            parent["unit"], command, min(SYSTEMD_QUERY_TIMEOUT_SECONDS, remaining)
        )
        path_exists = Path(parent["path"]).exists() if parent["path"] else False
        # accept only complete unit and cgroup removal
        if _unit_absent(properties) and not path_exists:
            return
        time.sleep(min(SYSTEMD_POLL_SECONDS, max(0.0, deadline - time.monotonic())))
    raise ExclusiveParentSliceError(f"exclusive parent {parent['role']} did not unload")


# clean one exact journal-owned slice set in reverse order
def cleanup_slices(fixture_id, journal, persist, command):
    require(
        FIXTURE_ID.fullmatch(fixture_id or "") is not None,
        "fixture identity is invalid",
    )
    require(
        isinstance(journal, dict)
        and isinstance(journal.get("exclusiveParentSlices"), dict),
        "exclusive parent journal is unavailable",
    )
    record = _validate_record(fixture_id, journal["exclusiveParentSlices"])
    require(callable(persist) and callable(command), "slice adapters are invalid")
    require(
        _host_identity(command) == record["host"]
        and _cgroup_mount() == record["cgroupMount"],
        "exclusive parent host or cgroup mount changed",
    )
    record["state"] = "cleaning"
    persist()
    # stop child parents before their common ancestor
    for role in reversed(PARENT_ROLES):
        parent = record["parents"][role]
        derived_path = _derived_path(record["parents"], role)
        properties = _unit_properties(parent["unit"], command)
        # reconcile an already absent planned or previously removed unit
        if _unit_absent(properties):
            require(
                _path_absent(derived_path)
                and (not parent["path"] or _path_absent(parent["path"])),
                f"absent unit {parent['unit']} retained a cgroup path",
            )
            parent["state"] = "removed"
            persist()
            continue
        require(
            parent["state"] in {"active", "starting", "stopping"}
            and properties["Description"] == parent["description"]
            and properties["Transient"] == "yes"
            and properties["ControlGroup"],
            f"exclusive parent {role} ownership is ambiguous",
        )
        # retain exact previously admitted control-group ownership
        if parent["controlGroup"] is not None:
            require(
                properties["ControlGroup"] == parent["controlGroup"],
                f"exclusive parent {role} control group changed",
            )
        # recover the exact path after a start-side interruption
        if parent["path"] is None:
            require(
                properties["ControlGroup"].startswith(
                    "/docker.slice/docker-workload.slice/"
                ),
                f"exclusive parent {role} left the fixed hierarchy",
            )
            path = CGROUP_ROOT / properties["ControlGroup"].removeprefix("/")
            canonical = _canonical(path)
            metadata = canonical.stat()
            require(
                canonical == derived_path,
                f"exclusive parent {role} recovered path differs",
            )
            parent["controlGroup"] = properties["ControlGroup"]
            parent["device"] = str(metadata.st_dev)
            parent["inode"] = str(metadata.st_ino)
            parent["path"] = str(canonical)
        _require_empty(parent)
        parent["state"] = "stopping"
        persist()
        result = command(_stop_command(parent["unit"]), timeout=30)
        _unit_job(result, f"stop {parent['unit']}")
        _wait_absent(parent, command)
        parent["state"] = "removed"
        persist()
    record["state"] = "removed"
    persist()
    return record


# bind one Docker container to its exact admitted role parent
def require_parent(record, role, docker_record):
    _validate_record(
        record.get("fixtureId") if isinstance(record, dict) else None, record
    )
    mapped = DOCKER_ROLES.get(role)
    require(
        mapped is not None and record["state"] == "active",
        "Docker parent role or slice lifecycle state is invalid",
    )
    parent = record["parents"][mapped]
    require(
        parent["state"] == "active"
        and isinstance(docker_record, dict)
        and isinstance(docker_record.get("HostConfig"), dict)
        and docker_record["HostConfig"].get("CgroupParent") == parent["unit"],
        f"Docker {role} cgroup parent differs",
    )
    return parent["unit"]
