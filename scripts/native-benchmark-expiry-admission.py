#!/usr/bin/env python3
"""Capture guard/history custody under a locked, detached fixture before expiry.

This producer never removes, stops, unmounts, or resets anything. Its result is
custody evidence only; a later physical disposition requires separate authority
and a fresh proof while holding the same fixture-root lock.
"""

import argparse
import base64
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import types
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

SOURCE_BASE = Path("/var/lib/weather-native-benchmark")
DESTINATION_BASE = Path("/var/lib/weather-native-benchmark-expiry-evidence")
SOURCE_NAMES = (
    "native-benchmark-expiry-admission.py",
    "native-benchmark-expiry-custody.py",
    "native-benchmark-storage-admission.py",
    "native-benchmark-fixture-restore.py",
    "native-benchmark-consumed-worker-reset.py",
    "native-benchmark-consumed-worker-history.py",
    "native-benchmark-retention-extension.py",
)
SHA256 = re.compile(r"[0-9a-f]{64}")
FIXTURE_ID = re.compile(r"rust-rewrite-[0-9a-f]{16}")
MAX_SOURCE_BYTES = 2 * 1024 * 1024
DOCKER = "/usr/bin/docker"
SYSTEMCTL = "/usr/bin/systemctl"


class ExpiryError(RuntimeError):
    """Report a fail-closed expiry custody boundary."""


# compute a stable identity digest without emitting source contents
def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


# require a physical custody invariant
def require(condition, message):
    if not condition:
        raise ExpiryError(message)


# identify a stable opened filesystem entry
def identity(metadata):
    return {
        "device": str(metadata.st_dev),
        "inode": str(metadata.st_ino),
        "uid": metadata.st_uid,
        "gid": metadata.st_gid,
        "mode": stat.S_IMODE(metadata.st_mode),
        "type": stat.S_IFMT(metadata.st_mode),
        "links": metadata.st_nlink,
        "size": metadata.st_size,
        "mtimeNs": metadata.st_mtime_ns,
        "ctimeNs": metadata.st_ctime_ns,
    }


# require one private canonical directory
def private_directory(path):
    metadata = path.lstat()
    require(
        path.resolve(strict=True) == path
        and stat.S_ISDIR(metadata.st_mode)
        and stat.S_IMODE(metadata.st_mode) == 0o700
        and (metadata.st_uid, metadata.st_gid) == (0, 0),
        "expiry directory identity differs",
    )
    return metadata


# load the exact bounded root-private staged producer source bundle
def read_source_bundle(directory):
    private_directory(directory)
    require(
        not (directory / "__pycache__").exists()
        and not (directory / "__pycache__").is_symlink()
        and sys.pycache_prefix is None,
        "expiry source bytecode is not admitted",
    )
    sources = {}
    # read every fixed member without following links
    for name in SOURCE_NAMES:
        path = directory / name
        before = path.lstat()
        require(
            path.resolve(strict=True) == path
            and stat.S_ISREG(before.st_mode)
            and before.st_nlink == 1
            and (before.st_uid, before.st_gid) == (0, 0)
            and not before.st_mode & 0o077
            and 0 < before.st_size <= MAX_SOURCE_BYTES,
            "expiry source member identity differs",
        )
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        try:
            opened = os.fstat(fd)
            with os.fdopen(os.dup(fd), "rb") as handle:
                raw = handle.read(MAX_SOURCE_BYTES + 1)
            require(
                identity(before)
                == identity(opened)
                == identity(os.fstat(fd))
                == identity(path.lstat())
                and len(raw) == before.st_size,
                "expiry source member changed during read",
            )
        finally:
            os.close(fd)
        sources[name] = raw
    return sources


# bind the exact bytes before importing adjacent helpers without bytecode
def load_sources(directory, expected_sha256):
    sources = read_source_bundle(directory)
    manifest = {name: hashlib.sha256(raw).hexdigest() for name, raw in sources.items()}
    require(digest(manifest) == expected_sha256, "expiry source bundle digest differs")
    modules = {}
    # compile only fixed verified source members
    for name in SOURCE_NAMES[1:]:
        module_name = "weather_expiry_" + name.removesuffix(".py").replace("-", "_")
        module = types.ModuleType(module_name)
        module.__file__ = str(directory / name)
        sys.modules[module_name] = module
        sys.dont_write_bytecode = True
        exec(compile(sources[name], module.__file__, "exec"), module.__dict__)  # noqa: S102
        modules[name] = module
    # bind nested helper execution to the already verified source manifest
    for name in (
        "native-benchmark-storage-admission.py",
        "native-benchmark-fixture-restore.py",
    ):
        require(
            modules[name].RETENTION_HELPER_SHA256
            == manifest["native-benchmark-retention-extension.py"],
            "expiry loaded retention helper source differs",
        )
    return modules, manifest


# verify the live inode behind the retained exclusive fixture lock
def lock_proof(root, descriptor):
    named = private_directory(root)
    opened = os.fstat(descriptor)
    require(
        identity(named) == identity(opened), "expiry fixture root lock identity differs"
    )
    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return {
        "fixtureRoot": str(root),
        "rootIdentity": identity(opened),
        "exclusive": True,
    }


# test lexical intersection of decoded kernel filesystem roots
def intersects(first, second):
    return first == second or first in second.parents or second in first.parents


# reject nested mounts or alternate views of any protected source or destination boundary
def prove_mount_boundaries(
    root,
    mountpoint,
    records,
    root_mount,
    fixture_mount,
    destination=None,
    destination_mount=None,
):
    require(
        root_mount.filesystem_type == "ext4"
        and fixture_mount.filesystem_type == "ext4"
        and root_mount.device != fixture_mount.device
        and fixture_mount.root == "/"
        and Path(fixture_mount.mountpoint) == mountpoint,
        "expiry mount identity differs",
    )
    source_fs_path = (
        PurePosixPath(root_mount.root)
        / root.relative_to(root_mount.mountpoint).as_posix()
    )
    allowed = [root_mount, fixture_mount]
    protected = [(root, root_mount.device, source_fs_path)]
    # bind the separately admitted custody destination to its exact primary filesystem view
    if destination is not None:
        require(
            destination_mount is not None
            and destination_mount.filesystem_type == "ext4"
            and destination_mount.device != fixture_mount.device
            and destination_mount.root == "/"
            and not intersects(destination, root),
            "expiry destination mount identity differs",
        )
        destination_fs_path = (
            PurePosixPath(destination_mount.root)
            / destination.relative_to(destination_mount.mountpoint).as_posix()
        )
        allowed.append(destination_mount)
        protected.append((destination, destination_mount.device, destination_fs_path))
    # permit only the exact known primary mounts
    for record in records:
        if record in allowed:
            continue
        path = Path(record.mountpoint)
        require(
            record.device != fixture_mount.device,
            "expiry fixture filesystem has an alternate mount view",
        )
        # reject nested or alternate aliases of both outer source and custody destination
        for boundary, device, relative in protected:
            require(
                not (path == boundary or boundary in path.parents),
                "expiry custody contains an additional mount",
            )
            require(
                not (
                    record.device == device
                    and intersects(PurePosixPath(record.root), relative)
                ),
                "expiry custody boundary has an alternate mount view",
            )


# read one bounded exact command output without passing through raw diagnostics
def command_text(command, argv):
    result = command(argv, timeout=60)
    require(
        isinstance(result.stdout, bytes) and len(result.stdout) <= 1024 * 1024,
        "expiry read-only command output differs",
    )
    return result.stdout.decode("utf-8", errors="strict").strip()


# prove all five exact named volumes exist detached and no dormant foreign alias remains
def observe_volumes(marker, restore, command, destination=None, loop_source=None):
    label = f"label=weather.native-benchmark.fixture-id={marker['fixtureId']}"
    listed = command_text(
        command, [DOCKER, "volume", "ls", "--quiet", "--filter", label]
    ).splitlines()
    expected = [
        marker["volumeNamespacePrefix"] + suffix for suffix in restore.VOLUME_SUFFIXES
    ]
    require(sorted(listed) == expected, "expiry fixed volume membership differs")
    result = []
    # bind each exact fixed volume identity and direct filesystem root
    for name in expected:
        device, _ = restore.inspect_volume(
            marker, name, command, database_owner=None, require_empty=False
        )
        metadata = device.lstat()
        require(
            (metadata.st_uid, metadata.st_gid) in ((0, 0), (999, 999)),
            "expiry volume owner differs",
        )
        result.append(
            {"name": name, "device": str(device), "identity": identity(metadata)}
        )
    all_names = command_text(command, [DOCKER, "volume", "ls", "--quiet"]).splitlines()
    require(
        len(all_names) <= 4096
        and len(set(all_names)) == len(all_names)
        and set(expected).issubset(all_names)
        and all(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,255}", name)
            for name in all_names
        ),
        "expiry all-volume membership differs",
    )
    protected = [Path(marker["fixtureRoot"])]
    # protect the separate destination from dormant named-volume aliases as well
    if destination is not None:
        protected.append(destination)
    foreign = sorted(set(all_names) - set(expected))
    # inspect every other daemon volume even when no container currently attaches it
    for name in foreign:
        output = command_text(command, [DOCKER, "volume", "inspect", name])
        payload = json.loads(output)
        require(
            isinstance(payload, list)
            and len(payload) == 1
            and isinstance(payload[0], dict),
            "expiry foreign volume inspection differs",
        )
        record = payload[0]
        options = record.get("Options")
        require(
            record.get("Name") == name
            and record.get("Driver") == "local"
            and (options is None or isinstance(options, dict)),
            "expiry foreign volume storage boundary cannot be proven",
        )
        paths = [record.get("Mountpoint")]
        # inspect the real local bind device independently of the Docker managed path
        if options and "device" in options:
            paths.append(options["device"])
        for raw in paths:
            require(
                isinstance(raw, str) and Path(raw).is_absolute(),
                "expiry foreign volume path cannot be proven",
            )
            path = Path(raw).resolve(strict=True)
            require(
                not any(intersects(path, item) for item in protected)
                and (loop_source is None or str(path) != loop_source),
                "expiry foreign detached volume aliases protected storage",
            )
    return {
        "fixedVolumes": result,
        "foreignVolumeCount": len(foreign),
        "allVolumeNamesSha256": digest(sorted(all_names)),
    }


# prove no runtime, loaded exclusive slice or attached fixture storage remains
def observe_runtime(marker, reset, command, destination=None):
    fixture_id = marker["fixtureId"]
    runtime_root = reset.RUNTIME_BASE / f"weather-native-benchmark-{fixture_id}"
    session = runtime_root / "node-api"
    require(
        not session.exists() and not session.is_symlink(),
        "expiry runtime session remains",
    )
    # reject an aliased retained runtime source directory
    if runtime_root.exists() or runtime_root.is_symlink():
        private_directory(runtime_root)
    label = f"label=weather.native-benchmark.fixture-id={fixture_id}"
    require(
        not command_text(
            command,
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
        ),
        "expiry fixture container remains",
    )
    require(
        not command_text(
            command,
            [DOCKER, "network", "ls", "--quiet", "--no-trunc", "--filter", label],
        ),
        "expiry fixture network remains",
    )
    # protect the entire outer root as well as the mounted database tree
    protected_extra = (Path(marker["fixtureRoot"]),)
    # include separate destination in the exact all-container attachment proof
    if destination is not None:
        protected_extra += (destination,)
    attachments = reset._observe_all_container_mounts(
        marker,
        {"volumeName": marker["volumeNamespacePrefix"] + "slot-01"},
        command,
        protected_extra=protected_extra,
    )
    units = command_text(
        command,
        [
            SYSTEMCTL,
            "list-units",
            "--all",
            "--type=slice",
            "--no-legend",
            "--plain",
            "--no-pager",
            "docker-workload-weathernative*.slice",
        ],
    )
    require(not units, "expiry exclusive benchmark slices remain loaded")
    cgroup_root = reset.CGROUP_ROOT
    records = reset._mount_records()
    cgroup_mount = reset._exact_mount(records, cgroup_root, "cgroup root")
    require(
        cgroup_mount.filesystem_type == "cgroup2", "expiry cgroup v2 identity differs"
    )
    parent = reset._canonical(
        cgroup_root / "docker.slice" / "docker-workload.slice",
        "fixed Docker workload parent",
    )
    require(
        parent.stat().st_dev == cgroup_root.stat().st_dev,
        "expiry cgroup parent crosses mount",
    )
    require(
        not any(
            child.name.startswith("docker-workload-weathernative")
            for child in parent.iterdir()
        ),
        "expiry exclusive benchmark cgroup remains",
    )
    boot = reset._read_bounded_text(reset.BOOT_ID_PATH, 128).strip()
    require(reset.BOOT_ID.fullmatch(boot) is not None, "expiry boot identity differs")
    return {
        "bootId": boot,
        "cgroupMount": reset._mount_record(cgroup_mount),
        "nodeApiSessionAbsent": True,
        "fixtureContainerCount": 0,
        "fixtureNetworkCount": 0,
        "exclusiveUnitsAbsent": True,
        "exclusiveCgroupsAbsent": True,
        **attachments,
    }


# observe the fixed separate custody destination filesystem
def observe_destination(destination, fixture_mount, storage):
    private_directory(destination.parent)
    metadata = private_directory(destination)
    output = storage.run(
        [
            "/usr/bin/findmnt",
            "--json",
            "--target",
            str(destination),
            "--output",
            "TARGET,SOURCE,FSTYPE,OPTIONS,UUID",
        ]
    )
    raw = storage.single_record(output, "filesystems", "expiry destination mount")
    target = Path(raw["target"])
    require(
        target.is_absolute()
        and (target == destination or target in destination.parents),
        "expiry destination mount does not contain destination",
    )
    record = storage.mount_record(output, target, False)
    device = storage.block_device_identity(record["source"])
    require(
        device == metadata.st_dev and record["source"] != fixture_mount["source"],
        "expiry destination is not separate from the fixture loop",
    )
    return record, metadata


# validate historical approval and require expiry only for disposition verification
def validate_fixture_approval(
    storage, approval, marker, now, require_expiry, effective_expiry=None
):
    plan = storage.validate_plan(
        {
            key: approval.get(key)
            for key in ("copyBytes", "backingBytes", "otherPeakBytes")
        }
    )
    approved = storage.parse_rfc3339(approval["approvedAt"], "approvedAt")
    expires = storage.parse_rfc3339(approval["expiresAt"], "expiresAt")
    # validate the original approval at its historical opening, never as fresh allocation authority
    storage.validate_approval(approval, marker, plan, approved)
    # custody may precede expiry but verification needs the effective authorized retention boundary
    require(now >= approved, "fixture approval has not started")
    deadline = expires if effective_expiry is None else effective_expiry
    if require_expiry:
        require(now >= deadline, "fixture retention has not expired")
    return plan


# bind the prior actual storage receipt to the live expired physical fixture
def validate_prior_admission(
    admission,
    marker,
    approval,
    marker_sha,
    approval_sha,
    actual,
    restore,
    effective_expiry=None,
):
    require(
        set(admission) == restore.ADMISSION_KEYS,
        "expiry prior storage receipt keys differ",
    )
    expected = {
        "receiptVersion": "weather-native-benchmark-storage/v1",
        "phase": "actual-admission",
        "fixtureId": marker["fixtureId"],
        "fixtureRoot": marker["fixtureRoot"],
        "backingFile": marker["backingFile"],
        "mountpoint": marker["mountpoint"],
        "volumeRoot": marker["volumeRoot"],
        "volumeNamespacePrefix": marker["volumeNamespacePrefix"],
        "markerSha256": marker_sha,
        "approvedCapSha256": approval_sha,
        "approvedCapExpiresAt": approval["expiresAt"],
        "admissionReceiptPath": str(
            Path(marker["fixtureRoot"]) / ".storage-admission.json"
        ),
        "markerPath": str(Path(marker["fixtureRoot"]) / ".fixture-marker.json"),
        "approvedCapPath": str(Path(marker["fixtureRoot"]) / ".approved-cap.json"),
        "copyBytes": approval["copyBytes"],
        "backingBytes": approval["backingBytes"],
        "otherPeakBytes": approval["otherPeakBytes"],
        "maxAdditionalBytes": approval["maxAdditionalBytes"],
        "rootReserveBytes": approval["rootReserveBytes"],
        "innerReserveBytes": approval["innerReserveBytes"],
        "rootFilesystem": actual["rootMount"],
        "fixtureFilesystem": actual["fixtureMount"],
        "loopBinding": actual["fixtureLoop"],
        "sourceArchiveSha256": actual["sourceArchive"]["sha256"],
        "admitted": True,
        "fixtureUseAuthorized": True,
        "allocationAuthorized": False,
    }
    # require every retained authority to match, not a current free-space estimate
    require(
        all(admission.get(key) == value for key, value in expected.items()),
        "expiry prior storage receipt does not bind current physical identities",
    )
    captured = datetime.strptime(admission["capturedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc
    )
    opened = datetime.strptime(approval["approvedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc
    )
    closed = datetime.strptime(approval["expiresAt"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc
    )
    require(
        opened <= captured < (closed if effective_expiry is None else effective_expiry),
        "expiry prior storage receipt was outside approval",
    )


# bind the current exact restore handoff to the guard and any entered history chain
def observe_handoff(
    root,
    marker,
    marker_sha,
    admission_sha,
    approval_sha,
    expires_at,
    archive_sha,
    storage,
    history,
):
    handoff, raw, handoff_sha = history.read_private_json_raw(
        root / storage.RESTORE_HANDOFF_NAME, "expiry root restore handoff"
    )
    target = handoff.get("volumeName")
    history.validate_handoff(
        handoff, marker, marker_sha, target, "expiry root restore handoff"
    )
    fixed = {
        marker["volumeNamespacePrefix"] + suffix for suffix in history.VOLUME_SUFFIXES
    }
    require(target in fixed, "expiry root handoff volume is outside fixed slots")
    # bind the verified handoff to the same immutable approval and archive identity
    require(
        handoff["approvedCapSha256"] == approval_sha
        and handoff["approvedCapExpiresAt"] == expires_at
        and handoff["sourceArchiveCiphertextSha256"] == archive_sha,
        "expiry root handoff storage or archive identity differs",
    )
    guard_path = root / storage.WORKER_RESTORE_GUARD_NAME
    guard_sha = None
    predecessor = None
    # bind active guard to exact prior or already verified replacement handoff
    if guard_path.exists() or guard_path.is_symlink():
        guard, _, guard_sha = history.read_private_json_raw(
            guard_path, "expiry worker guard"
        )
        predecessor = guard.get("restoreHandoffSha256")
        context = history.admit_consumed_worker(
            root, marker, marker_sha, target, guard_sha, predecessor
        )
        require(
            context["guardSha256"] == guard_sha
            and context["priorHandoffSha256"] == predecessor,
            "expiry worker guard predecessor differs",
        )
        # require current handoff to be the exact prior or the archived verified new handoff
        if context["rootHandoffState"] == "prior":
            require(handoff_sha == predecessor, "expiry guard prior handoff differs")
        else:
            require(
                context["rootHandoffState"] == "restored"
                and context["restoredHandoffSha256"] == handoff_sha
                and handoff["admissionReceiptSha256"] == admission_sha,
                "expiry guard replacement handoff differs",
            )
        # if normal admission was replaced, require the already retained prior admission bytes
        if handoff["admissionReceiptSha256"] != admission_sha:
            paths = context["historyPaths"]
            _, _, archived_sha = history.read_private_json_raw(
                paths["priorAdmission"], "expiry prior admission archive"
            )
            require(
                archived_sha == handoff["admissionReceiptSha256"],
                "expiry archived prior admission differs",
            )
    else:
        # a completed/unguarded fixture must bind its current actual storage receipt
        require(
            handoff["admissionReceiptSha256"] == admission_sha,
            "expiry unguarded handoff admission differs",
        )
    return {
        "guardSha256": guard_sha,
        "guardPredecessorSha256": predecessor,
        "rootHandoffSha256": handoff_sha,
        "rootHandoffRawBase64": base64.b64encode(raw).decode("ascii"),
    }


# obtain a stable read-only exact cleanup boundary while holding the fixture lock
def observe_physical(args, descriptor, modules, manifest, now=None):
    storage = modules["native-benchmark-storage-admission.py"]
    restore = modules["native-benchmark-fixture-restore.py"]
    reset = modules["native-benchmark-consumed-worker-reset.py"]
    history = modules["native-benchmark-consumed-worker-history.py"]
    root = SOURCE_BASE / args.fixture_id
    destination = DESTINATION_BASE / args.fixture_id
    lock = lock_proof(root, descriptor)
    marker, _, marker_sha = restore.validate_marker(root)
    approval, approval_sha = storage.read_private_json(root / ".approved-cap.json")
    admission, admission_sha = storage.read_private_json(
        root / ".storage-admission.json"
    )
    require(
        (marker_sha, approval_sha, admission_sha)
        == (args.marker_sha256, args.approval_sha256, args.storage_admission_sha256),
        "expiry supplied fixture identity differs",
    )
    # read the exact successor authority through the verified source module
    retention = modules["native-benchmark-retention-extension.py"]
    effective_expiry, extension_raw = retention.read_retention_authority(
        marker["fixtureId"],
        root,
        marker_sha,
        approval_sha,
        storage.parse_rfc3339(approval["approvedAt"], "approvedAt"),
        storage.parse_rfc3339(approval["expiresAt"], "expiresAt"),
    )
    plan = validate_fixture_approval(
        storage,
        approval,
        marker,
        now or datetime.now(timezone.utc),
        args.action == "verify",
        effective_expiry,
    )
    common = storage.collect_common(marker, plan)
    actual = storage.collect_actual(marker, plan, common)
    storage.validate_marker(actual["marker"], marker)
    storage.validate_host(actual, approval)
    storage.storage_accounting(plan, actual)
    require(
        actual["markerSha256"] == marker_sha
        and actual["approvalSha256"] == approval_sha
        and actual["approval"] == approval,
        "expiry physical authority changed",
    )
    validate_prior_admission(
        admission,
        marker,
        approval,
        marker_sha,
        approval_sha,
        actual,
        restore,
        effective_expiry,
    )
    mountpoint = Path(marker["mountpoint"])
    records = reset._mount_records()
    host_mount = reset._exact_mount(records, Path("/"), "host root")
    fixture_mount = reset._exact_mount(records, mountpoint, "fixture")
    dest_mount, dest_metadata = observe_destination(
        destination, actual["fixtureMount"], storage
    )
    dest_kernel_mount = reset._exact_mount(
        records, Path(dest_mount["target"]), "expiry destination"
    )
    prove_mount_boundaries(
        root,
        mountpoint,
        records,
        host_mount,
        fixture_mount,
        destination,
        dest_kernel_mount,
    )
    require(
        fixture_mount.source == actual["fixtureMount"]["source"]
        and host_mount.source == actual["rootMount"]["source"]
        and dest_kernel_mount.source == dest_mount["source"],
        "expiry kernel mount source differs",
    )
    volumes = observe_volumes(
        marker, restore, restore.run_command, destination, fixture_mount.source
    )
    runtime = observe_runtime(marker, reset, restore.run_command, destination)
    handoff_proof = observe_handoff(
        root,
        marker,
        marker_sha,
        admission_sha,
        approval_sha,
        approval["expiresAt"],
        actual["sourceArchive"]["sha256"],
        storage,
        history,
    )
    raw_authority = {}
    # retain only the exact safe authority bytes, never credentials or archive payload
    for name, expected_sha, key in (
        (".fixture-marker.json", marker_sha, "markerRawBase64"),
        (".approved-cap.json", approval_sha, "approvedCapRawBase64"),
        (".storage-admission.json", admission_sha, "storageAdmissionRawBase64"),
    ):
        _, raw, observed_sha = history.read_private_json_raw(
            root / name, "expiry raw authority"
        )
        require(observed_sha == expected_sha, "expiry raw authority changed")
        raw_authority[key] = base64.b64encode(raw).decode("ascii")
    # retain the exact successor approval bytes separately from the immutable original cap
    if extension_raw is not None:
        raw_authority["retentionExtensionSha256"] = hashlib.sha256(
            extension_raw
        ).hexdigest()
        raw_authority["retentionExtensionRawBase64"] = base64.b64encode(
            extension_raw
        ).decode("ascii")
    cleanup = {
        "markerSha256": marker_sha,
        "approvedCapSha256": approval_sha,
        "storageAdmissionSha256": admission_sha,
        **raw_authority,
        **handoff_proof,
        "expiresAt": effective_expiry.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sourceBundleSha256": digest(manifest),
        "sourceBundle": manifest,
        "rootFilesystem": actual["rootMount"],
        "fixtureFilesystem": actual["fixtureMount"],
        "loopBinding": actual["fixtureLoop"],
        "hostMount": reset._mount_record(host_mount),
        "fixtureMount": reset._mount_record(fixture_mount),
        "backingIdentity": identity(Path(marker["backingFile"]).lstat()),
        "outerTreeEntryCount": actual["fixtureOuterEntryCount"],
        "outerTreeSha256": actual["fixtureOuterEntriesSha256"],
        "outerAllocatedBytes": actual["fixtureOuterAllocatedBytes"],
        "sourceArchiveSha256": actual["sourceArchive"]["sha256"],
        "volumes": volumes,
        "runtime": runtime,
        "destinationFilesystem": dest_mount,
        "destinationKernelMount": reset._mount_record(dest_kernel_mount),
        "allocationAuthorized": False,
        "dispositionAuthorized": False,
        "prospectiveCleanupCreditBytes": 0,
    }
    return {
        "contractVersion": "weather-native-expiry-physical-proof/v1",
        "fixtureId": args.fixture_id,
        "fixtureRoot": str(root),
        "markerSha256": marker_sha,
        "approvedCapSha256": approval_sha,
        "guardSha256": handoff_proof["guardSha256"],
        "sourceRootDevice": lock["rootIdentity"]["device"],
        "sourceRootInode": lock["rootIdentity"]["inode"],
        "destinationRoot": str(destination),
        "destinationDevice": str(dest_metadata.st_dev),
        "destinationInode": str(dest_metadata.st_ino),
        "destinationFilesystemSource": dest_mount["source"],
        "destinationFilesystemUuid": dest_mount["uuid"],
        "fixtureLockProof": lock,
        "fixtureLockProofSha256": digest(lock),
        "cleanupProof": cleanup,
        "cleanupProofSha256": digest(cleanup),
        "outerTreeSha256": actual["fixtureOuterEntriesSha256"],
        "nativeEligible": False,
        "officialTarget": None,
    }


# parse only fixed exact fixture and separately approved custody authority
def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inspect", "capture", "verify"))
    parser.add_argument("--fixture-id", required=True)
    for name in ("marker", "approval", "storage-admission", "source-bundle"):
        parser.add_argument(f"--{name}-sha256", required=True)
    parser.add_argument("--destination-admission-sha256")
    parser.add_argument("--completion-sha256")
    args = parser.parse_args(argv)
    require(
        FIXTURE_ID.fullmatch(args.fixture_id) is not None
        and all(
            SHA256.fullmatch(value) is not None
            for key, value in vars(args).items()
            if key.endswith("_sha256") and value is not None
        ),
        "expiry requires exact fixture and SHA-256 identities",
    )
    # require the separately admitted destination only for custody or verification
    require(
        (
            args.action == "inspect"
            and args.destination_admission_sha256 is None
            and args.completion_sha256 is None
        )
        or (
            args.action == "capture"
            and args.destination_admission_sha256 is not None
            and args.completion_sha256 is None
        )
        or (
            args.action == "verify"
            and args.destination_admission_sha256 is not None
            and args.completion_sha256 is not None
        ),
        "expiry action authority differs",
    )
    return args


# hold the exact fixture-root lock across an operator's future verified custody gate
@contextmanager
def locked_expiry_custody(args, directory, modules, manifest):
    restore = modules["native-benchmark-fixture-restore.py"]
    root = SOURCE_BASE / args.fixture_id
    descriptor = restore.lock_consumed_fixture(root)
    try:
        physical = observe_physical(args, descriptor, modules, manifest)

        # reprove source bytes and exact physical identities at every transition
        def revalidate(_stage):
            current = read_source_bundle(directory)
            require(
                {key: hashlib.sha256(raw).hexdigest() for key, raw in current.items()}
                == manifest,
                "expiry producer source changed",
            )
            return observe_physical(args, descriptor, modules, manifest)

        yield physical, revalidate
    finally:
        os.close(descriptor)


# return an exact read-only gate while the caller still holds the fixture lock
@contextmanager
def verified_expiry_disposition_gate(args, directory, modules, manifest):
    # this gate is deliberately not a permission to perform disposition
    require(
        args.action == "verify", "expiry disposition gate requires verification action"
    )
    custody = modules["native-benchmark-expiry-custody.py"]
    storage = modules["native-benchmark-storage-admission.py"]
    root = SOURCE_BASE / args.fixture_id
    destination = DESTINATION_BASE / args.fixture_id
    with locked_expiry_custody(args, directory, modules, manifest) as (
        physical,
        revalidate,
    ):
        result = custody.verify_expiry_custody(
            root,
            destination,
            physical,
            args.destination_admission_sha256,
            args.completion_sha256,
            storage,
        )
        require(
            revalidate("after-verification") == physical,
            "expiry physical proof changed",
        )
        # consumers must remain inside this context and obtain separate mutation authority
        yield result


# inspect or capture evidence only, retaining fixture lock across every revalidation
def main(argv=None):
    args = parse_args(argv)
    require(os.geteuid() == 0, "expiry custody requires root")
    directory = Path(__file__).resolve().parent
    modules, manifest = load_sources(directory, args.source_bundle_sha256)
    custody = modules["native-benchmark-expiry-custody.py"]
    storage = modules["native-benchmark-storage-admission.py"]
    root = SOURCE_BASE / args.fixture_id
    destination = DESTINATION_BASE / args.fixture_id
    # use the exact gate also exercised by a future separately authorized disposition controller
    if args.action == "verify":
        with verified_expiry_disposition_gate(
            args, directory, modules, manifest
        ) as result:
            print(json.dumps(result, sort_keys=True, indent=2), flush=True)
        return 0
    with locked_expiry_custody(args, directory, modules, manifest) as (
        physical,
        revalidate,
    ):
        # emit a non-authorizing observation for separate destination admission
        if args.action == "inspect":
            result = {
                "physicalProof": physical,
                "physicalProofSha256": digest(physical),
                "destinationSpace": storage.filesystem_space(destination),
                "allocationAuthorized": False,
                "dispositionAuthorized": False,
                "nativeEligible": False,
                "officialTarget": None,
            }
        else:
            # capture exact guard/history bytes only, never remove source artifacts
            result, completion_sha = custody.capture_expiry_custody(
                root,
                destination,
                physical,
                args.destination_admission_sha256,
                revalidate,
                storage,
            )
            # expose the independently retained exact receipt identity
            require(
                result["completionSha256"] == completion_sha,
                "expiry completion digest differs",
            )
            result = {
                **result,
                "completionPath": str(destination / custody.COMPLETION_NAME),
            }
        try:
            print(json.dumps(result, sort_keys=True, indent=2), flush=True)
        except OSError:
            # capture is already durable at its fixed completion path
            if args.action != "capture":
                raise
        return 0


# expose only a bounded failure digest, never raw subprocess output
if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (
        RuntimeError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as error:
        print(
            "expiry custody failed: "
            + json.dumps(
                {
                    "errorClass": type(error).__name__,
                    "errorSha256": hashlib.sha256(str(error).encode()).hexdigest(),
                },
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        raise SystemExit(1) from None
