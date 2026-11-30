#!/usr/bin/env python3
"""Capture read-only resource waves from one fresh exclusive fixture hierarchy."""

import hashlib
import importlib.util
import json
import os
import re
import stat
import time
from datetime import datetime, timezone
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

SCRIPT_PATH = Path(__file__).resolve()
SCRIPT_DIR = SCRIPT_PATH.parent
AMBIENT_SCRIPT = SCRIPT_DIR / "native-benchmark-service-resources.py"
SPEC = importlib.util.spec_from_file_location(
    "native_benchmark_service_resources", AMBIENT_SCRIPT
)
ambient = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ambient)

CONTRACT = "weather-native-exclusive-parent-resource-wave/v1"
SEQUENCE_CONTRACT = "weather-native-exclusive-parent-resource-sequence/v1"
WORKER_SEQUENCE_CONTRACT = "weather-native-exclusive-parent-worker-resource-sequence/v1"
SLICE_CONTRACT = "weather-native-exclusive-parent-slices/v1"
CGROUP_ROOT = Path("/sys/fs/cgroup")
WORKLOAD_PARENT = CGROUP_ROOT / "docker.slice" / "docker-workload.slice"
DOCKER = "/usr/bin/docker"
FIXTURE_ID = re.compile(r"rust-rewrite-[0-9a-f]{16}")
TOKEN = re.compile(r"[0-9a-f]{32}")
CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
PHASE = re.compile(r"(?:opening|ready|workload|worker-running|post-worker|terminal)")
ROLE_PARENT = {
    "api": "application",
    "web": "application",
    "worker": "application",
    "postgres": "database",
}
PARENT_ROLES = ("common", "application", "database")
SOURCE_KEYS = {
    "contractVersion",
    "fixtureId",
    "lifecycleId",
    "token",
    "state",
    "host",
    "cgroupMount",
    "parents",
}
HOST_KEYS = {"architecture", "bootId", "cgroupDriver", "cgroupVersion", "hostname"}
MOUNT_KEYS = {"path", "device", "inode", "mountLineSha256"}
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
COUNTER_FIELDS = ("cpuStat", "memoryEvents")
PERSISTENT_ROLES = frozenset({"api", "web", "postgres"})
WORKER_ROLES = frozenset({"api", "web", "worker", "postgres"})
MAX_WAVE_MS = 10_000
# match the controller's fixed packet ordinal bound
MAX_EXCLUSIVE_WAVES = 4096
WAVE_KEYS = {
    "authority",
    "closed",
    "collectorBindings",
    "containers",
    "contractVersion",
    "cgroupMount",
    "fixtureId",
    "host",
    "lifecycleId",
    "opened",
    "parents",
    "phase",
    "sliceRecordSha256",
    "targetHost",
}


class ExclusiveResourceError(RuntimeError):
    """Report one incomplete or drifting exclusive resource wave."""


# enforce one producer invariant
def require(condition, message):
    # reject invalid evidence
    if not condition:
        raise ExclusiveResourceError(message)


# encode one stable content identity
def canonical_sha256(value):
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


# sample one paired physical clock
def clock():
    return {
        "monotonicMs": time.monotonic_ns() // 1_000_000,
        "utc": datetime.now(timezone.utc).isoformat(),
    }


# read one bounded physical file
def read_file(path):
    with Path(path).open("rb") as handle:
        data = handle.read(ambient.MAX_READ + 1)
    require(len(data) <= ambient.MAX_READ, f"{path} exceeds its bound")
    return data


# expose only fixed physical producer ports
def physical_ports():
    return SimpleNamespace(
        clock=clock,
        euid=os.geteuid,
        host=os.uname,
        listdir=os.listdir,
        read=read_file,
        realpath=os.path.realpath,
        stat=os.stat,
    )


# parse one exact named kernel counter source
def parse_named(raw, label):
    try:
        return ambient.parse_named_counters(raw, label)
    except ambient.ResourceSessionError as error:
        raise ExclusiveResourceError(str(error)) from error


# validate one active fresh slice record
def validate_slice_record(value):
    require(
        isinstance(value, dict) and set(value) == SOURCE_KEYS,
        "exclusive slice record schema differs",
    )
    fixture_id = value.get("fixtureId")
    token = value.get("token")
    require(
        value.get("contractVersion") == SLICE_CONTRACT
        and isinstance(fixture_id, str)
        and FIXTURE_ID.fullmatch(fixture_id) is not None
        and isinstance(token, str)
        and TOKEN.fullmatch(token) is not None
        and value.get("lifecycleId") == f"{fixture_id}:{token}"
        and value.get("state") == "active",
        "exclusive slice lifecycle identity differs",
    )
    require(
        isinstance(value.get("host"), dict)
        and set(value["host"]) == HOST_KEYS
        and value["host"]
        == {
            "architecture": "aarch64",
            "bootId": value["host"].get("bootId"),
            "cgroupDriver": "systemd",
            "cgroupVersion": "2",
            "hostname": "blueberry",
        },
        "exclusive slice host identity differs",
    )
    require(
        re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
            value["host"]["bootId"],
        )
        is not None,
        "exclusive slice host boot identity differs",
    )
    mount = value.get("cgroupMount")
    require(
        isinstance(mount, dict)
        and set(mount) == MOUNT_KEYS
        and mount["path"] == str(CGROUP_ROOT)
        and all(
            isinstance(mount[key], str) and mount[key]
            for key in ("device", "inode", "mountLineSha256")
        )
        and re.fullmatch(r"[0-9a-f]{64}", mount["mountLineSha256"]) is not None,
        "exclusive slice cgroup mount identity differs",
    )
    parents = value.get("parents")
    require(
        isinstance(parents, dict) and set(parents) == set(PARENT_ROLES),
        "exclusive slice parent set differs",
    )
    # validate every owned parent
    for role in PARENT_ROLES:
        parent = parents[role]
        require(
            isinstance(parent, dict)
            and set(parent) == PARENT_KEYS
            and parent["role"] == role
            and parent["state"] == "active"
            and isinstance(parent["unit"], str)
            and parent["unit"].endswith(".slice")
            and isinstance(parent["description"], str)
            and parent["description"]
            and isinstance(parent["device"], str)
            and parent["device"]
            and isinstance(parent["inode"], str)
            and parent["inode"],
            f"exclusive {role} parent identity differs",
        )
        path = Path(parent["path"])
        require(
            path.is_absolute()
            and str(path) == parent["path"]
            and path.name == parent["unit"]
            and parent["controlGroup"] == "/" + str(path.relative_to(CGROUP_ROOT)),
            f"exclusive {role} parent path differs",
        )
        opening = parent.get("opening")
        require(
            isinstance(opening, dict)
            and set(opening) == OPENING_KEYS
            and opening["cgroupProcs"] == ""
            and opening["children"] == []
            and opening["memoryCurrent"] == "0"
            and opening["memoryPeak"] == "0"
            and parse_named(opening["cgroupEvents"], "opening cgroup.events").get(
                "populated"
            )
            == 0,
            f"exclusive {role} parent was not fresh when opened",
        )
    common = Path(parents["common"]["path"])
    application = Path(parents["application"]["path"])
    database = Path(parents["database"]["path"])
    stem = f"docker-workload-weathernative{token}"
    require(
        common.parent == WORKLOAD_PARENT
        and application.parent == common
        and database.parent == common
        and parents["common"]["unit"] == f"{stem}.slice"
        and parents["application"]["unit"] == f"{stem}-app.slice"
        and parents["database"]["unit"] == f"{stem}-db.slice",
        "exclusive slice hierarchy differs",
    )
    return value


# verify exact active-to-removed custody without reading or changing kernel state
def validate_removed_slice_record(active, removed):
    source = validate_slice_record(active)
    expected = {
        **source,
        "state": "removed",
        "parents": {
            # preserve all admitted identities and initial counter proofs
            role: {**parent, "state": "removed"}
            for role, parent in source["parents"].items()
        },
    }
    require(
        isinstance(removed, dict)
        and removed == expected
        and canonical_sha256(removed) == canonical_sha256(expected),
        "exclusive resource parent cleanup identity differs",
    )
    return source


# normalize one command result
def command_stdout(result):
    output = getattr(result, "stdout", None)
    require(isinstance(output, bytes), "Docker information output is unavailable")
    return output.decode("ascii", errors="strict").strip()


# validate the fixed Docker and physical host identity
def validate_host(command, ports, source):
    require(ports.euid() == 0, "root is required for physical resource capture")
    identity = ports.host()
    require(
        identity.nodename == "blueberry" and identity.machine == "aarch64",
        "physical resource capture host differs",
    )
    result = command(
        [
            DOCKER,
            "info",
            "--format",
            "{{.Name}}|{{.Architecture}}|{{.CgroupDriver}}|{{.CgroupVersion}}",
        ],
        timeout=60,
    )
    fields = command_stdout(result).split("|")
    require(
        len(fields) == 4
        and fields[0] == "blueberry"
        and fields[1] in ("aarch64", "arm64")
        and fields[2:] == ["systemd", "2"],
        "Docker cgroup host identity differs",
    )
    boot_id = ports.read("/proc/sys/kernel/random/boot_id").decode("ascii").strip()
    require(
        boot_id == source["host"]["bootId"],
        "physical resource capture boot identity changed",
    )
    try:
        mount = ambient.validate_cgroup_mount(ports.read, ports.realpath, ports.stat)
    except ambient.ResourceSessionError as error:
        raise ExclusiveResourceError(str(error)) from error
    require(
        mount == source["cgroupMount"],
        "exclusive resource cgroup mount identity changed",
    )
    return mount


# retain one canonical directory identity
def directory_identity(path, ports, mount_device):
    require(
        Path(ports.realpath(path)) == path,
        f"{path} is not a canonical cgroup directory",
    )
    metadata = ports.stat(path)
    require(
        stat.S_ISDIR(metadata.st_mode) and str(metadata.st_dev) == mount_device,
        f"{path} is not on the admitted cgroup mount",
    )
    return {
        "device": str(metadata.st_dev),
        "inode": str(metadata.st_ino),
        "mode": oct(stat.S_IMODE(metadata.st_mode)),
    }


# list every direct cgroup child directory
def child_directories(path, ports, mount_device):
    children = []
    # inspect each entry to distinguish controller files from child groups
    for name in ports.listdir(path):
        require(
            isinstance(name, str) and name not in ("", ".", "..") and "/" not in name,
            f"{path} contains an invalid child name",
        )
        child = path / name
        metadata = ports.stat(child)
        # retain only cgroup directories
        if stat.S_ISDIR(metadata.st_mode):
            require(
                str(metadata.st_dev) == mount_device
                and Path(ports.realpath(child)) == child,
                f"{child} is not one canonical cgroup child",
            )
            children.append(name)
    return sorted(children)


# parse one exact process start identity
def process_start_ticks(raw, role):
    fields = raw.decode("ascii", errors="strict").rsplit(")", 1)
    require(
        len(fields) == 2 and len(fields[1].split()) > 19,
        f"{role} process stat is invalid",
    )
    ticks = fields[1].split()[19]
    require(
        re.fullmatch(r"(?:0|[1-9][0-9]*)", ticks) is not None,
        f"{role} process start identity is invalid",
    )
    return ticks


# capture one exact container-to-parent binding
def container_binding(role, record, source, ports, mount_device):
    require(
        role in ROLE_PARENT and isinstance(record, dict),
        "exclusive resource container role differs",
    )
    container_id = record.get("Id")
    state = record.get("State")
    host_config = record.get("HostConfig")
    config = record.get("Config")
    labels = config.get("Labels") if isinstance(config, dict) else None
    parent_role = ROLE_PARENT[role]
    parent = source["parents"][parent_role]
    require(
        isinstance(container_id, str)
        and CONTAINER_ID.fullmatch(container_id) is not None
        and isinstance(state, dict)
        and state.get("Running") is True
        and type(state.get("Pid")) is int
        and state["Pid"] > 0
        and isinstance(host_config, dict)
        and host_config.get("CgroupParent") == parent["unit"]
        and isinstance(labels, dict)
        and labels.get("weather.native-benchmark.fixture-id") == source["fixtureId"]
        and labels.get("weather.native-benchmark.kind") == "rust-rewrite"
        and labels.get("weather.native-benchmark.role") == f"node-baseline-{role}",
        f"{role} container ownership or parent differs",
    )
    pid = state["Pid"]
    membership = ports.read(f"/proc/{pid}/cgroup").decode("ascii").strip()
    expected_leaf = f"docker-{container_id}.scope"
    expected_membership = f"0::{parent['controlGroup']}/{expected_leaf}"
    require(
        membership == expected_membership, f"{role} process cgroup membership differs"
    )
    scope_path = Path(parent["path"]) / expected_leaf
    return {
        "containerId": container_id,
        "directory": directory_identity(scope_path, ports, mount_device),
        "parentRole": parent_role,
        "parentUnit": parent["unit"],
        "pid": pid,
        "processStartTicks": process_start_ticks(ports.read(f"/proc/{pid}/stat"), role),
        "role": role,
        "scopeName": expected_leaf,
        "scopePath": str(scope_path),
    }


# observe one parent around its raw counter reads
def parent_sample(role, source, expected_children, ports, mount_device):
    parent = source["parents"][role]
    path = Path(parent["path"])
    before = {
        "children": child_directories(path, ports, mount_device),
        "cgroupEvents": ports.read(path / "cgroup.events").decode("ascii").strip(),
        "cgroupProcs": ports.read(path / "cgroup.procs").decode("ascii").strip(),
        "directory": directory_identity(path, ports, mount_device),
        "observedAt": ambient.read_clock(ports.clock),
    }
    require(
        before["directory"]["device"] == parent["device"]
        and before["directory"]["inode"] == parent["inode"]
        and before["children"] == sorted(expected_children)
        and before["cgroupProcs"] == "",
        f"exclusive {role} parent membership changed before sampling",
    )
    try:
        sample = ambient.read_cgroup_sample(
            {"path": path, "role": role}, ports.read, ports.clock
        )
    except ambient.ResourceSessionError as error:
        raise ExclusiveResourceError(str(error)) from error
    after = {
        "children": child_directories(path, ports, mount_device),
        "cgroupEvents": ports.read(path / "cgroup.events").decode("ascii").strip(),
        "cgroupProcs": ports.read(path / "cgroup.procs").decode("ascii").strip(),
        "directory": directory_identity(path, ports, mount_device),
        "observedAt": ambient.read_clock(ports.clock),
    }
    require(
        before["children"] == after["children"] == sorted(expected_children)
        and before["directory"] == after["directory"]
        and after["cgroupProcs"] == "",
        f"exclusive {role} parent membership changed during sampling",
    )
    sample["identity"] = {"after": after, "before": before}
    return sample


# validate one capture phase and fixed role set
def validate_phase(phase, container_records):
    require(
        isinstance(phase, str) and PHASE.fullmatch(phase) is not None,
        "exclusive resource phase is invalid",
    )
    require(
        isinstance(container_records, dict)
        and set(container_records) <= set(ROLE_PARENT),
        "exclusive resource container set differs",
    )
    # require the exact topology for every explicit lifecycle phase
    if phase == "opening":
        require(
            container_records == {}, "opening resource wave cannot contain containers"
        )
    elif phase == "worker-running":
        require(
            set(container_records) == WORKER_ROLES,
            "worker-running resource wave requires the exact API web worker and database roles",
        )
    else:
        require(
            set(container_records) == PERSISTENT_ROLES,
            "active resource wave requires the exact API web and database roles",
        )


# capture one wave through fixed ports
def capture_with_ports(
    slice_record, container_records, phase, command, ports, physical
):
    source = validate_slice_record(slice_record)
    validate_phase(phase, container_records)
    require(callable(command), "exclusive resource command runner is invalid")
    opened = ambient.read_clock(ports.clock)
    mount = validate_host(command, ports, source)
    bindings_before = {
        # capture every exact process binding before parent counters
        role: container_binding(
            role, container_records[role], source, ports, mount["device"]
        )
        for role in sorted(container_records)
    }
    expected_application = [
        binding["scopeName"]
        for binding in bindings_before.values()
        if binding["parentRole"] == "application"
    ]
    expected_database = [
        binding["scopeName"]
        for binding in bindings_before.values()
        if binding["parentRole"] == "database"
    ]
    expected_common = [
        source["parents"]["application"]["unit"],
        source["parents"]["database"]["unit"],
    ]
    samples = {
        "common": parent_sample(
            "common", source, expected_common, ports, mount["device"]
        ),
        "application": parent_sample(
            "application", source, expected_application, ports, mount["device"]
        ),
        "database": parent_sample(
            "database", source, expected_database, ports, mount["device"]
        ),
    }
    host = ambient.read_host_sample(ports.read, ports.clock)
    bindings_after = {
        # recapture each process after all parent and host reads
        role: container_binding(
            role, container_records[role], source, ports, mount["device"]
        )
        for role in sorted(container_records)
    }
    require(
        bindings_before == bindings_after,
        "exclusive resource container membership changed during the wave",
    )
    closed = ambient.read_clock(ports.clock)
    try:
        ambient.require_clock_order(
            opened, closed, "exclusive resource wave", MAX_WAVE_MS
        )
    except ambient.ResourceSessionError as error:
        raise ExclusiveResourceError(str(error)) from error
    # prove the empty fresh hierarchy at its opening boundary
    if phase == "opening":
        for role in PARENT_ROLES:
            sample = samples[role]
            require(
                sample["parsed"]["memoryCurrentBytes"] == 0
                and sample["parsed"]["memoryPeakBytes"] == 0
                and sample["parsed"]["pidsCurrent"] == 0
                and parse_named(
                    sample["identity"]["after"]["cgroupEvents"], f"{role} cgroup.events"
                ).get("populated")
                == 0,
                f"exclusive {role} parent is not empty at opening",
            )
    bindings = None
    # bind production helper bytes only for a physical capture
    if physical:
        bindings = {
            "ambientPrimitiveSha256": hashlib.sha256(
                ambient.read_file(AMBIENT_SCRIPT)
            ).hexdigest(),
            "exclusiveCollectorSha256": hashlib.sha256(
                ambient.read_file(SCRIPT_PATH)
            ).hexdigest(),
            "liveObservationHelperSha256": hashlib.sha256(
                ambient.read_file(ambient.LIVE_SCRIPT)
            ).hexdigest(),
        }
    return {
        "authority": {
            "nativeEligible": False,
            "physicalCapture": physical,
            "promotable": False,
            "reason": "worker and exact workload receipt authority are not yet bound",
        },
        "closed": closed,
        "collectorBindings": bindings,
        "containers": bindings_after,
        "contractVersion": CONTRACT,
        "cgroupMount": mount,
        "fixtureId": source["fixtureId"],
        "host": host,
        "lifecycleId": source["lifecycleId"],
        "opened": opened,
        "parents": samples,
        "phase": phase,
        "sliceRecordSha256": canonical_sha256(source),
        "targetHost": dict(source["host"]),
    }


# capture one actual target-side exclusive parent wave
def capture_wave(slice_record, container_records, phase, command):
    return capture_with_ports(
        slice_record, container_records, phase, command, physical_ports(), True
    )


# retain one closed injected seam for isolated tests
def capture_wave_for_test(slice_record, container_records, phase, command, ports):
    require(isinstance(ports, SimpleNamespace), "exclusive resource test ports differ")
    return capture_with_ports(
        slice_record, container_records, phase, command, ports, False
    )


# subtract one cumulative counter family
def subtract_counters(before, after, label):
    require(
        isinstance(before, dict)
        and isinstance(after, dict)
        and set(before) == set(after),
        f"{label} counter keys changed",
    )
    result = {}
    # subtract every retained counter exactly
    for key in sorted(before):
        require(
            type(before[key]) is int
            and type(after[key]) is int
            and after[key] >= before[key],
            f"{label} counter regressed",
        )
        result[key] = after[key] - before[key]
    return result


# reconstruct parsed counters from retained raw bytes
def parse_raw_sample(raw, role):
    require(
        isinstance(raw, dict)
        and set(raw) == set(ambient.COUNTER_FILES)
        and all(isinstance(value, str) for value in raw.values()),
        f"{role} raw parent counters differ",
    )
    cpu_max = raw["cpu.max"].split(" ")
    require(len(cpu_max) == 2, f"{role} raw cpu.max differs")
    try:
        parsed = {
            "cpuMax": {
                "quotaUsec": ambient.parse_ceiling(cpu_max[0], "cpu.max quota"),
                "periodUsec": ambient.parse_ceiling(cpu_max[1], "cpu.max period"),
            },
            "cpuStat": ambient.parse_named_counters(raw["cpu.stat"], "cpu.stat"),
            "memoryCurrentBytes": ambient.parse_ceiling(
                raw["memory.current"], "memory.current"
            ),
            "memoryEvents": ambient.parse_named_counters(
                raw["memory.events"], "memory.events"
            ),
            "memoryMaxBytes": ambient.parse_ceiling(raw["memory.max"], "memory.max"),
            "memoryPeakBytes": ambient.parse_ceiling(raw["memory.peak"], "memory.peak"),
            "memorySwapMaxBytes": ambient.parse_ceiling(
                raw["memory.swap.max"], "memory.swap.max"
            ),
            "pidsCurrent": ambient.parse_ceiling(raw["pids.current"], "pids.current"),
            "pidsMax": ambient.parse_ceiling(raw["pids.max"], "pids.max"),
        }
    except ambient.ResourceSessionError as error:
        raise ExclusiveResourceError(str(error)) from error
    require(
        parsed["memoryCurrentBytes"] is not None
        and parsed["memoryPeakBytes"] is not None
        and parsed["pidsCurrent"] is not None,
        f"{role} current parent counters cannot be unlimited",
    )
    return parsed


# validate one retained parent sample without trusting parsed projections
def validate_parent_sample(sample, role):
    require(
        isinstance(sample, dict)
        and set(sample) == {"closed", "identity", "opened", "parsed", "raw"},
        f"{role} parent sample schema differs",
    )
    require(
        parse_raw_sample(sample["raw"], role) == sample["parsed"],
        f"{role} parsed parent counters drifted from raw",
    )
    identity = sample.get("identity")
    require(
        isinstance(identity, dict) and set(identity) == {"after", "before"},
        f"{role} parent sample identity differs",
    )
    # validate both retained observation brackets
    for boundary in ("before", "after"):
        observed = identity[boundary]
        require(
            isinstance(observed, dict)
            and set(observed)
            == {
                "cgroupEvents",
                "cgroupProcs",
                "children",
                "directory",
                "observedAt",
            }
            and isinstance(observed["children"], list)
            and observed["children"] == sorted(observed["children"])
            and observed["cgroupProcs"] == "",
            f"{role} parent observation identity differs",
        )
        directory = observed.get("directory")
        require(
            isinstance(directory, dict)
            and set(directory) == {"device", "inode", "mode"}
            and all(
                isinstance(directory[key], str) and directory[key] for key in directory
            ),
            f"{role} parent directory identity differs",
        )
        parse_named(observed["cgroupEvents"], f"{role} cgroup.events")
    try:
        ambient.require_clock_order(
            sample["opened"], sample["closed"], f"{role} parent sample", MAX_WAVE_MS
        )
    except (KeyError, ambient.ResourceSessionError) as error:
        raise ExclusiveResourceError(str(error)) from error


# validate one complete json-compatible wave envelope
def validate_wave_shape(wave):
    require(
        isinstance(wave, dict)
        and set(wave) == WAVE_KEYS
        and wave.get("contractVersion") == CONTRACT
        and isinstance(wave.get("containers"), dict)
        and set(wave.get("parents", {})) == set(PARENT_ROLES)
        and isinstance(wave.get("authority"), dict)
        and set(wave["authority"])
        == {
            "nativeEligible",
            "physicalCapture",
            "promotable",
            "reason",
        }
        and wave["authority"]["nativeEligible"] is False
        and type(wave["authority"]["physicalCapture"]) is bool
        and wave["authority"]["promotable"] is False
        and isinstance(wave["authority"]["reason"], str),
        "exclusive resource wave envelope differs",
    )
    require(
        isinstance(wave.get("phase"), str)
        and PHASE.fullmatch(wave["phase"]) is not None
        and isinstance(wave.get("sliceRecordSha256"), str)
        and re.fullmatch(r"[0-9a-f]{64}", wave["sliceRecordSha256"]) is not None,
        "exclusive resource wave identity differs",
    )
    require(
        isinstance(wave.get("targetHost"), dict)
        and set(wave["targetHost"]) == HOST_KEYS
        and wave["targetHost"]["architecture"] == "aarch64"
        and wave["targetHost"]["cgroupDriver"] == "systemd"
        and wave["targetHost"]["cgroupVersion"] == "2"
        and wave["targetHost"]["hostname"] == "blueberry"
        and re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
            wave["targetHost"]["bootId"],
        )
        is not None,
        "exclusive resource target host identity differs",
    )
    require(
        isinstance(wave.get("fixtureId"), str)
        and FIXTURE_ID.fullmatch(wave["fixtureId"]) is not None
        and isinstance(wave.get("lifecycleId"), str)
        and re.fullmatch(
            re.escape(wave["fixtureId"]) + r":[0-9a-f]{32}", wave["lifecycleId"]
        )
        is not None
        and isinstance(wave.get("cgroupMount"), dict)
        and set(wave["cgroupMount"]) == MOUNT_KEYS
        and wave["cgroupMount"]["path"] == str(CGROUP_ROOT)
        and re.fullmatch(r"[0-9a-f]{64}", wave["cgroupMount"]["mountLineSha256"])
        is not None,
        "exclusive resource lifecycle or mount identity differs",
    )
    host = wave.get("host")
    require(
        isinstance(host, dict)
        and set(host) == {"closed", "meminfo", "opened", "procStat"}
        and isinstance(host["meminfo"], str)
        and isinstance(host["procStat"], str),
        "exclusive resource host sample differs",
    )
    # validate every retained container binding
    for role, binding in wave["containers"].items():
        require(
            role in ROLE_PARENT
            and isinstance(binding, dict)
            and set(binding)
            == {
                "containerId",
                "directory",
                "parentRole",
                "parentUnit",
                "pid",
                "processStartTicks",
                "role",
                "scopeName",
                "scopePath",
            }
            and binding["role"] == role
            and binding["parentRole"] == ROLE_PARENT[role]
            and isinstance(binding["containerId"], str)
            and CONTAINER_ID.fullmatch(binding["containerId"]) is not None,
            f"exclusive {role} container binding differs",
        )
    # preserve the explicit topology at the pure packet boundary
    if wave["phase"] == "opening":
        require(
            wave["containers"] == {},
            "opening resource wave cannot contain containers",
        )
    elif wave["phase"] == "worker-running":
        require(
            set(wave["containers"]) == WORKER_ROLES,
            "worker-running resource wave requires the exact API web worker and database roles",
        )
    else:
        require(
            set(wave["containers"]) == PERSISTENT_ROLES,
            "active resource wave requires the exact API web and database roles",
        )
    bindings = wave.get("collectorBindings")
    # require actual source hashes only for physical captures
    if wave["authority"]["physicalCapture"]:
        require(
            isinstance(bindings, dict)
            and set(bindings)
            == {
                "ambientPrimitiveSha256",
                "exclusiveCollectorSha256",
                "liveObservationHelperSha256",
            }
            and all(
                re.fullmatch(r"[0-9a-f]{64}", value) is not None
                for value in bindings.values()
            ),
            "exclusive resource collector binding differs",
        )
    else:
        require(
            bindings is None, "injected resource wave cannot claim collector bindings"
        )
    try:
        ambient.require_clock_order(
            wave["opened"], wave["closed"], "exclusive resource wave", MAX_WAVE_MS
        )
    except (KeyError, ambient.ResourceSessionError) as error:
        raise ExclusiveResourceError(str(error)) from error
    # validate every raw parent projection independently
    for role in PARENT_ROLES:
        validate_parent_sample(wave["parents"][role], role)
    return wave


# validate one cumulative parent sample transition
def validate_transition(before, after, role):
    require(
        before["identity"]["after"]["directory"]
        == after["identity"]["before"]["directory"],
        f"{role} parent identity changed between waves",
    )
    # validate every cumulative kernel counter family
    for field in COUNTER_FIELDS:
        subtract_counters(
            before["parsed"][field], after["parsed"][field], f"{role} {field}"
        )
    require(
        after["parsed"]["memoryPeakBytes"] >= before["parsed"]["memoryPeakBytes"],
        f"{role} memory peak regressed",
    )
    require(
        after["parsed"]["cpuMax"] == before["parsed"]["cpuMax"]
        and after["parsed"]["memoryMaxBytes"] == before["parsed"]["memoryMaxBytes"]
        and after["parsed"]["memorySwapMaxBytes"]
        == before["parsed"]["memorySwapMaxBytes"]
        and after["parsed"]["pidsMax"] == before["parsed"]["pidsMax"],
        f"{role} parent resource ceilings changed",
    )


# require persistent API web and database processes to survive a worker boundary
def validate_persistent_bindings(previous, current):
    # compare each long-lived container identity exactly
    for role in PERSISTENT_ROLES:
        require(
            previous["containers"].get(role) == current["containers"].get(role),
            f"exclusive persistent {role} binding changed across worker lifecycle",
        )


# validate the one worker scope entering or leaving the exclusive app parent
def validate_worker_membership_transition(previous, current, entering):
    validate_persistent_bindings(previous, current)
    worker_wave = current if entering else previous
    worker_scope = worker_wave["containers"]["worker"]["scopeName"]
    previous_children = previous["parents"]["application"]["identity"]["after"][
        "children"
    ]
    current_children = current["parents"]["application"]["identity"]["before"][
        "children"
    ]
    expected = (
        sorted([*previous_children, worker_scope])
        if entering
        else sorted(child for child in previous_children if child != worker_scope)
    )
    require(
        (
            worker_scope not in previous_children
            if entering
            else worker_scope in previous_children
        )
        and current_children == expected,
        "exclusive worker scope entry or exit differs",
    )
    # common and database descendants cannot change with an app worker
    for role in ("common", "database"):
        require(
            previous["parents"][role]["identity"]["after"]["children"]
            == current["parents"][role]["identity"]["before"]["children"],
            f"exclusive {role} parent membership changed across worker lifecycle",
        )
    # slice parents never directly contain processes
    for role in PARENT_ROLES:
        require(
            previous["parents"][role]["identity"]["after"]["cgroupProcs"]
            == current["parents"][role]["identity"]["before"]["cgroupProcs"]
            == "",
            f"exclusive {role} parent gained direct processes across worker lifecycle",
        )


# validate one adjacent controller-journal wave pair
def validate_wave_pair(previous, current):
    validate_wave_shape(previous)
    validate_wave_shape(current)
    allowed = {
        ("opening", "ready"),
        ("ready", "workload"),
        ("ready", "worker-running"),
        ("ready", "terminal"),
        ("workload", "workload"),
        ("workload", "worker-running"),
        ("workload", "terminal"),
        ("worker-running", "post-worker"),
        ("post-worker", "terminal"),
    }
    require(
        (previous.get("phase"), current.get("phase")) in allowed,
        "exclusive resource adjacent phase transition differs",
    )
    # retain one exact lifecycle and slice identity
    for field in (
        "fixtureId",
        "lifecycleId",
        "sliceRecordSha256",
        "cgroupMount",
        "targetHost",
    ):
        require(
            previous.get(field) == current.get(field),
            f"exclusive resource wave {field} changed",
        )
    require(
        previous["authority"] == current["authority"],
        "exclusive resource wave authority class changed",
    )
    require(
        previous["collectorBindings"] == current["collectorBindings"],
        "exclusive resource collector identity changed",
    )
    try:
        ambient.require_clock_order(
            previous["closed"], current["opened"], "exclusive resource wave pair"
        )
    except (KeyError, ambient.ResourceSessionError) as error:
        raise ExclusiveResourceError(str(error)) from error
    # allow only the reviewed opening and one ephemeral worker transition
    if previous["phase"] == "opening":
        require(
            previous.get("containers") == {}
            and set(current.get("containers", {})) == PERSISTENT_ROLES,
            "exclusive resource ready container transition differs",
        )
    elif current["phase"] == "worker-running":
        require(
            set(previous["containers"]) == PERSISTENT_ROLES
            and set(current["containers"]) == WORKER_ROLES,
            "exclusive worker entry container set differs",
        )
        validate_worker_membership_transition(previous, current, True)
    elif previous["phase"] == "worker-running":
        require(
            set(previous["containers"]) == WORKER_ROLES
            and set(current["containers"]) == PERSISTENT_ROLES,
            "exclusive worker exit container set differs",
        )
        validate_worker_membership_transition(previous, current, False)
    else:
        require(
            previous.get("containers") == current.get("containers"),
            "exclusive resource terminal container set changed",
        )
    require(
        set(previous.get("parents", {})) == set(PARENT_ROLES)
        and set(current.get("parents", {})) == set(PARENT_ROLES),
        "exclusive resource parent sample set differs",
    )
    # preserve raw cumulative continuity for every admitted parent
    for role in PARENT_ROLES:
        # preserve the exact descendant set outside explicit worker entry and exit
        if (
            previous["phase"] != "opening"
            and current["phase"] != "worker-running"
            and previous["phase"] != "worker-running"
        ):
            require(
                previous["parents"][role]["identity"]["after"]["children"]
                == current["parents"][role]["identity"]["before"]["children"]
                and previous["parents"][role]["identity"]["after"]["cgroupProcs"]
                == current["parents"][role]["identity"]["before"]["cgroupProcs"],
                f"exclusive {role} parent membership changed between waves",
            )
        validate_transition(previous["parents"][role], current["parents"][role], role)
    return True


# validate and assemble one bounded ordinary resource transcript
def validate_wave_sequence(opening, ready, terminal, *, workload_waves=()):
    require(
        isinstance(workload_waves, (list, tuple)),
        "exclusive resource workload transcript differs",
    )
    require(
        len(workload_waves) <= MAX_EXCLUSIVE_WAVES - 3,
        "exclusive resource workload transcript exceeds its bound",
    )
    require(
        isinstance(opening, dict)
        and opening.get("phase") == "opening"
        and isinstance(ready, dict)
        and ready.get("phase") == "ready"
        and isinstance(terminal, dict)
        and terminal.get("phase") == "terminal",
        "exclusive resource transcript requires opening ready and terminal boundaries",
    )
    # require every optional intermediate boundary to represent retained workload traffic
    for wave in workload_waves:
        require(
            isinstance(wave, dict) and wave.get("phase") == "workload",
            "exclusive resource workload transcript contains a non-workload phase",
        )
    waves = (opening, ready, *workload_waves, terminal)
    # validate every retained adjacency instead of collapsing across sampled intervals
    for previous, current in pairwise(waves):
        validate_wave_pair(previous, current)
    steady_waves = (ready, *workload_waves, terminal)
    summaries = {}
    # reduce each exact fresh parent without summing independent peaks
    for role in PARENT_ROLES:
        opened_sample = opening["parents"][role]
        ready_sample = ready["parents"][role]
        terminal_sample = terminal["parents"][role]
        summaries[role] = {
            "freshParentLifetimePeakBytes": terminal_sample["parsed"][
                "memoryPeakBytes"
            ],
            "lifetimeCpuDelta": subtract_counters(
                opened_sample["parsed"]["cpuStat"],
                terminal_sample["parsed"]["cpuStat"],
                f"{role} lifetime CPU",
            ),
            "lifetimeMemoryEventsDelta": subtract_counters(
                opened_sample["parsed"]["memoryEvents"],
                terminal_sample["parsed"]["memoryEvents"],
                f"{role} lifetime memory events",
            ),
            "steadyMemoryCurrentBytes": [
                # retain every current-memory observation from ready through terminal
                wave["parents"][role]["parsed"]["memoryCurrentBytes"]
                for wave in steady_waves
            ],
            "workloadCpuDelta": subtract_counters(
                ready_sample["parsed"]["cpuStat"],
                terminal_sample["parsed"]["cpuStat"],
                f"{role} workload CPU",
            ),
            "workloadMemoryEventsDelta": subtract_counters(
                ready_sample["parsed"]["memoryEvents"],
                terminal_sample["parsed"]["memoryEvents"],
                f"{role} workload memory events",
            ),
        }
    # admit physical classification only when every retained boundary is physical
    physical = all(wave["authority"].get("physicalCapture") is True for wave in waves)
    return {
        "authority": {
            "nativeEligible": False,
            "physicalCapture": physical,
            "promotable": False,
            "reason": "worker and exact workload receipt authority are not yet bound",
        },
        "contractVersion": SEQUENCE_CONTRACT,
        "fixtureId": opening["fixtureId"],
        "lifecycleId": opening["lifecycleId"],
        "parentSummaries": summaries,
        "peakAggregation": "fresh-parent-only; component peaks are never summed",
        "sliceRecordSha256": opening["sliceRecordSha256"],
        "waves": list(waves),
    }


# validate and reduce one explicit ephemeral worker resource lifecycle
def validate_worker_wave_sequence(
    opening, ready, worker_running, post_worker, terminal
):
    validate_wave_pair(opening, ready)
    validate_wave_pair(ready, worker_running)
    validate_wave_pair(worker_running, post_worker)
    validate_wave_pair(post_worker, terminal)
    summaries = {}
    # reduce each parent without attributing persistent app work to the worker alone
    for role in PARENT_ROLES:
        opened_sample = opening["parents"][role]
        ready_sample = ready["parents"][role]
        worker_sample = worker_running["parents"][role]
        post_sample = post_worker["parents"][role]
        terminal_sample = terminal["parents"][role]
        summaries[role] = {
            "freshParentLifetimePeakBytes": terminal_sample["parsed"][
                "memoryPeakBytes"
            ],
            "lifetimeCpuDelta": subtract_counters(
                opened_sample["parsed"]["cpuStat"],
                terminal_sample["parsed"]["cpuStat"],
                f"{role} lifetime CPU",
            ),
            "lifetimeMemoryEventsDelta": subtract_counters(
                opened_sample["parsed"]["memoryEvents"],
                terminal_sample["parsed"]["memoryEvents"],
                f"{role} lifetime memory events",
            ),
            "steadyMemoryCurrentBytes": [
                ready_sample["parsed"]["memoryCurrentBytes"],
                worker_sample["parsed"]["memoryCurrentBytes"],
                post_sample["parsed"]["memoryCurrentBytes"],
                terminal_sample["parsed"]["memoryCurrentBytes"],
            ],
            "workerBoundedParentCpuDelta": subtract_counters(
                worker_sample["parsed"]["cpuStat"],
                post_sample["parsed"]["cpuStat"],
                f"{role} worker-bounded parent CPU",
            ),
            "workerBoundedParentMemoryEventsDelta": subtract_counters(
                worker_sample["parsed"]["memoryEvents"],
                post_sample["parsed"]["memoryEvents"],
                f"{role} worker-bounded parent memory events",
            ),
            "workloadCpuDelta": subtract_counters(
                ready_sample["parsed"]["cpuStat"],
                terminal_sample["parsed"]["cpuStat"],
                f"{role} workload CPU",
            ),
        }
    waves = (opening, ready, worker_running, post_worker, terminal)
    physical = all(wave["authority"].get("physicalCapture") is True for wave in waves)
    return {
        "authority": {
            "nativeEligible": False,
            "physicalCapture": physical,
            "promotable": False,
            "reason": (
                "worker workload source and database-effect receipt authority are not bound"
            ),
        },
        "contractVersion": WORKER_SEQUENCE_CONTRACT,
        "fixtureId": opening["fixtureId"],
        "lifecycleId": opening["lifecycleId"],
        "parentSummaries": summaries,
        "peakAggregation": (
            "fresh-parent-only; worker-bounded deltas include persistent application roles; "
            "component peaks are never summed"
        ),
        "sliceRecordSha256": opening["sliceRecordSha256"],
        "waves": list(waves),
        "workerScope": worker_running["containers"]["worker"],
    }
