#!/usr/bin/env python3
"""Test the consumed-worker reset kernel with disposable local fixtures only."""

import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).with_name("native-benchmark-consumed-worker-reset.py")
SPEC = importlib.util.spec_from_file_location("consumed_worker_reset", SCRIPT)
RESET = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RESET)

FIXTURE_ID = "rust-rewrite-0123456789abcdef"
TOKEN = "1" * 32
CONTAINER_ID = "2" * 64
BOOT_ID = "12345678-1234-1234-1234-123456789abc"


# return one command-compatible byte result
def result(stdout=b"", returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=b"")


class FakeCommand:
    """Serve bounded Docker and systemd observations without host calls."""

    # initialize one empty cleanup observation
    def __init__(self):
        self.fixture_containers = ""
        self.fixture_networks = ""
        self.containers = {}
        self.volumes = {}
        self.active_unit = None
        self.calls = []

    # answer one exact read-only command
    def __call__(self, argv, timeout, check=True):
        self.calls.append((tuple(argv), timeout, check))
        # serve Docker container listings
        if argv[:4] == [RESET.DOCKER, "container", "ls", "--all"]:
            # isolate the exact fixture-label listing
            if "--filter" in argv:
                return result(self.fixture_containers.encode("ascii"))
            return result("\n".join(self.containers).encode("ascii"))
        # serve immutable Docker inspections
        if argv[:3] == [RESET.DOCKER, "container", "inspect"]:
            record = self.containers[argv[3]]
            return result(json.dumps([record]).encode("utf-8"))
        # serve mounted named-volume inspections
        if argv[:3] == [RESET.DOCKER, "volume", "inspect"]:
            record = self.volumes[argv[3]]
            return result(json.dumps([record]).encode("utf-8"))
        # serve Docker network listings
        if argv[:3] == [RESET.DOCKER, "network", "ls"]:
            return result(self.fixture_networks.encode("ascii"))
        # serve exact transient-unit absence
        if argv[:2] == [RESET.SYSTEMCTL, "show"]:
            unit = argv[2]
            properties = {
                "ActiveState": "inactive",
                "ControlGroup": "",
                "LoadState": "not-found",
                "SubState": "dead",
                "Transient": "no",
            }
            # expose one deliberately active unit
            if unit == self.active_unit:
                properties = {
                    "ActiveState": "active",
                    "ControlGroup": "/foreign",
                    "LoadState": "loaded",
                    "SubState": "active",
                    "Transient": "yes",
                }
            raw = "\n".join(f"{key}={value}" for key, value in properties.items())
            return result(raw.encode("utf-8"))
        raise AssertionError(f"unexpected command: {argv}")


class ConsumedWorkerResetTest(unittest.TestCase):
    """Exercise absence, inspection, and descriptor-relative reset boundaries."""

    # create one controlled fake fixture namespace
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.fixture_root = self.base / FIXTURE_ID
        self.mountpoint = self.fixture_root / "mnt"
        self.volume_root = self.mountpoint / "docker-volumes"
        self.prefix = f"weather-native-benchmark-{FIXTURE_ID}-"
        self.volume_name = f"{self.prefix}slot-01"
        self.volume = self.volume_root / self.volume_name
        self.volume.mkdir(parents=True, mode=0o700)
        self.volume.chmod(0o700)
        self.marker = {
            "schemaVersion": 1,
            "kind": "weather-native-rust-rewrite-fixture",
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.fixture_root),
            "backingFile": str(self.fixture_root / "fixture.ext4"),
            "mountpoint": str(self.mountpoint),
            "volumeRoot": str(self.volume_root),
            "volumeNamespacePrefix": self.prefix,
        }
        self.guard = {
            "contractVersion": "weather-native-worker-current-restore-required/v1",
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.fixture_root),
            "lifecycleId": f"{FIXTURE_ID}:{TOKEN}",
            "restoreHandoffSha256": "a" * 64,
            "volumeName": self.volume_name,
            "createdAt": "2026-11-28T00:00:00+00:00",
            "nativeEligible": False,
            "officialTarget": None,
        }
        self.runtime = self.base / "run"
        self.runtime.mkdir()
        self.cgroup = self.base / "cgroup"
        self.fixed_parent = self.cgroup / "docker.slice" / "docker-workload.slice"
        self.fixed_parent.mkdir(parents=True)
        self.command = FakeCommand()

    # remove only this test's temporary fixture
    def tearDown(self):
        self.temporary.cleanup()

    # escape one mountinfo path field
    def mount_escape(self, value):
        return str(value).replace("\\", "\\134").replace(" ", "\\040")

    # build one complete fake mount table from local device identities
    def mountinfo(self, nested=None, alias_root=None):
        fixture_device = os.stat(self.mountpoint).st_dev
        cgroup_device = os.stat(self.cgroup).st_dev
        fixture_pair = f"{os.major(fixture_device)}:{os.minor(fixture_device)}"
        cgroup_pair = f"{os.major(cgroup_device)}:{os.minor(cgroup_device)}"
        lines = [
            f"50 1 {fixture_pair} / {self.mount_escape(self.mountpoint)} rw - ext4 /dev/fake rw",
            f"60 1 {cgroup_pair} / {self.mount_escape(self.cgroup)} rw - cgroup2 cgroup2 rw",
        ]
        # add one explicit same-device nested mount
        if nested is not None:
            lines.append(
                f"70 50 {fixture_pair} /nested {self.mount_escape(nested)} rw - ext4 /dev/fake rw"
            )
        # model an outside alternate mount of the same filesystem
        if alias_root is not None:
            lines.append(
                f"71 1 {fixture_pair} {self.mount_escape(alias_root)} /outside-fixture rw - ext4 /dev/fake rw"
            )
        return "\n".join(lines) + "\n"

    # replace host reads and fixed roots with the controlled fixture
    def host_patches(self, nested=None, alias_root=None):
        stack = ExitStack()
        table = self.mountinfo(nested, alias_root)

        # return only the controlled boot or mount observation
        def read_text(path, maximum=RESET.MAX_COMMAND_OUTPUT_BYTES):
            del maximum
            # serve the exact boot identity path
            if Path(path) == RESET.BOOT_ID_PATH:
                return BOOT_ID + "\n"
            return table

        stack.enter_context(mock.patch.object(RESET, "RUNTIME_BASE", self.runtime))
        stack.enter_context(mock.patch.object(RESET, "CGROUP_ROOT", self.cgroup))
        stack.enter_context(mock.patch.object(RESET, "_read_bounded_text", read_text))
        return stack

    # populate one ordinary stopped PGDATA-like tree
    def populate(self):
        (self.volume / "PG_VERSION").write_text("16\n", encoding="ascii")
        base = self.volume / "base"
        base.mkdir(mode=0o700)
        (base / "record").write_bytes(b"fixture-data")

    # inspect one controlled plan with the current local owner
    def inspect(self):
        owner = (os.getuid(), os.getgid())
        with self.host_patches(), mock.patch.object(RESET, "DATABASE_OWNER", owner):
            return RESET.inspect_consumed_pgdata(
                self.volume,
                self.marker,
            )

    # prove complete cleanup observation including global attachment inspection
    def test_observe_consumed_runtime_cleanup(self):
        with self.host_patches():
            receipt = RESET.observe_consumed_runtime_cleanup(
                self.marker, self.guard, self.command
            )
        self.assertEqual(receipt["kind"], "weather-native-consumed-runtime-cleanup")
        self.assertTrue(receipt["exclusiveUnitsAbsent"])
        self.assertEqual(receipt["allContainerCount"], 0)
        self.assertEqual(receipt["bootId"], BOOT_ID)

    # reject the exact fixture runtime session without host mutation
    def test_observe_rejects_node_api_session(self):
        session = self.runtime / f"weather-native-benchmark-{FIXTURE_ID}" / "node-api"
        session.mkdir(parents=True)
        with (
            self.host_patches(),
            self.assertRaisesRegex(RESET.ConsumedPgdataResetError, "node-api session"),
        ):
            RESET.observe_consumed_runtime_cleanup(
                self.marker, self.guard, self.command
            )

    # reject stopped fixture-labeled containers
    def test_observe_rejects_fixture_labeled_container(self):
        self.command.fixture_containers = CONTAINER_ID
        with (
            self.host_patches(),
            self.assertRaisesRegex(RESET.ConsumedPgdataResetError, "fixture-labeled"),
        ):
            RESET.observe_consumed_runtime_cleanup(
                self.marker, self.guard, self.command
            )

    # reject a foreign stopped container's direct fixture bind
    def test_observe_rejects_foreign_bind_attachment(self):
        self.command.containers[CONTAINER_ID] = {
            "Id": CONTAINER_ID,
            "Mounts": [{"Type": "bind", "Source": str(self.mountpoint)}],
        }
        with (
            self.host_patches(),
            self.assertRaisesRegex(
                RESET.ConsumedPgdataResetError, "intersects protected"
            ),
        ):
            RESET.observe_consumed_runtime_cleanup(
                self.marker, self.guard, self.command
            )

    # reject a foreign stopped container's exact named fixture volume
    def test_observe_rejects_named_volume_attachment(self):
        self.command.containers[CONTAINER_ID] = {
            "Id": CONTAINER_ID,
            "Mounts": [{"Type": "volume", "Name": self.volume_name}],
        }
        with (
            self.host_patches(),
            self.assertRaisesRegex(
                RESET.ConsumedPgdataResetError, "fixed fixture volume"
            ),
        ):
            RESET.observe_consumed_runtime_cleanup(
                self.marker, self.guard, self.command
            )

    # reject a foreign bind of the outer evidence root in the expiry scope
    def test_expiry_attachment_proof_protects_outer_fixture_root(self):
        evidence = self.fixture_root / "retained.json"
        evidence.write_text("{}", encoding="utf-8")
        self.command.containers[CONTAINER_ID] = {
            "Id": CONTAINER_ID,
            "Mounts": [{"Type": "bind", "Source": str(evidence)}],
        }
        # ordinary reset protection is scoped to the mounted database tree
        self.assertEqual(
            RESET._observe_all_container_mounts(self.marker, self.guard, self.command)[
                "allContainerCount"
            ],
            1,
        )
        # expiry additionally protects every exact outer fixture artifact
        with self.assertRaisesRegex(
            RESET.ConsumedPgdataResetError, "bind source intersects protected"
        ):
            RESET._observe_all_container_mounts(
                self.marker,
                self.guard,
                self.command,
                protected_extra=(self.fixture_root,),
            )

    # reject a foreign direct bind of the separately retained custody destination
    def test_expiry_attachment_proof_protects_custody_destination(self):
        destination = self.base / "custody"
        destination.mkdir()
        self.command.containers[CONTAINER_ID] = {
            "Id": CONTAINER_ID,
            "Mounts": [{"Type": "bind", "Source": str(destination)}],
        }
        with self.assertRaisesRegex(
            RESET.ConsumedPgdataResetError, "bind source intersects protected"
        ):
            RESET._observe_all_container_mounts(
                self.marker,
                self.guard,
                self.command,
                protected_extra=(self.fixture_root, destination),
            )

    # reject a foreign named volume whose bind option reaches fixture storage
    def test_observe_rejects_foreign_volume_bind_device(self):
        foreign_source = self.base / "docker-volumes" / "foreign" / "_data"
        foreign_source.mkdir(parents=True)
        self.command.containers[CONTAINER_ID] = {
            "Id": CONTAINER_ID,
            "Mounts": [
                {"Type": "volume", "Name": "foreign", "Source": str(foreign_source)}
            ],
        }
        self.command.volumes["foreign"] = {
            "Name": "foreign",
            "Driver": "local",
            "Options": {"type": "none", "o": "bind", "device": str(self.volume)},
        }
        with (
            self.host_patches(),
            self.assertRaisesRegex(
                RESET.ConsumedPgdataResetError, "device intersects protected"
            ),
        ):
            RESET.observe_consumed_runtime_cleanup(
                self.marker, self.guard, self.command
            )

    # reject a residual active transient unit
    def test_observe_rejects_active_slice(self):
        self.command.active_unit = f"docker-workload-weathernative{TOKEN}-db.slice"
        with (
            self.host_patches(),
            self.assertRaisesRegex(
                RESET.ConsumedPgdataResetError, "remains loaded or active"
            ),
        ):
            RESET.observe_consumed_runtime_cleanup(
                self.marker, self.guard, self.command
            )

    # reject a residual lifecycle cgroup path
    def test_observe_rejects_residual_cgroup(self):
        residual = self.fixed_parent / f"docker-workload-weathernative{TOKEN}.slice"
        residual.mkdir()
        with (
            self.host_patches(),
            self.assertRaisesRegex(
                RESET.ConsumedPgdataResetError, "cgroup path remains"
            ),
        ):
            RESET.observe_consumed_runtime_cleanup(
                self.marker, self.guard, self.command
            )

    # seal a complete immutable inventory and its public schema
    def test_inspect_seals_immutable_plan(self):
        self.populate()
        plan = self.inspect()
        receipt = RESET.describe_consumed_pgdata(plan)
        self.assertEqual(receipt["entryCount"], 3)
        self.assertEqual(receipt["volumeName"], self.volume_name)
        self.assertEqual(len(receipt["inventorySha256"]), 64)
        with self.assertRaises(FrozenInstanceError):
            plan.volume_name = "changed"

    # reject the stopped-cluster activity sentinel
    def test_inspect_rejects_postmaster_pid(self):
        (self.volume / "postmaster.pid").write_text("1\n", encoding="ascii")
        with self.assertRaisesRegex(RESET.ConsumedPgdataResetError, "postmaster.pid"):
            self.inspect()

    # reject every symlink before reset planning
    def test_inspect_rejects_symlink(self):
        (self.volume / "alias").symlink_to("missing")
        with self.assertRaisesRegex(RESET.ConsumedPgdataResetError, "symlink"):
            self.inspect()

    # reject regular files with multiple directory entries
    def test_inspect_rejects_hardlink(self):
        source = self.volume / "source"
        source.write_bytes(b"data")
        os.link(source, self.volume / "alias")
        with self.assertRaisesRegex(RESET.ConsumedPgdataResetError, "hard-linked"):
            self.inspect()

    # reject special filesystem objects
    def test_inspect_rejects_special_file(self):
        os.mkfifo(self.volume / "pipe", mode=0o600)
        with self.assertRaisesRegex(RESET.ConsumedPgdataResetError, "special file"):
            self.inspect()

    # reject a nested same-device bind boundary from mountinfo evidence
    def test_inspect_rejects_nested_mount(self):
        nested = self.volume / "base"
        nested.mkdir()
        owner = (os.getuid(), os.getgid())
        with (
            self.host_patches(nested),
            mock.patch.object(RESET, "DATABASE_OWNER", owner),
            self.assertRaisesRegex(RESET.ConsumedPgdataResetError, "nested mount"),
        ):
            RESET.inspect_consumed_pgdata(
                self.volume,
                self.marker,
            )

    # reject an outside bind or a second view of the whole fixture filesystem
    def test_inspect_rejects_external_mount_alias(self):
        owner = (os.getuid(), os.getgid())
        # cover both the exact PGDATA subtree and its filesystem ancestor
        for alias_root in (
            "/" + self.volume.relative_to(self.mountpoint).as_posix(),
            "/",
        ):
            with (
                self.subTest(alias_root=alias_root),
                self.host_patches(alias_root=alias_root),
                mock.patch.object(RESET, "DATABASE_OWNER", owner),
                self.assertRaisesRegex(
                    RESET.ConsumedPgdataResetError, "alternate mount alias"
                ),
            ):
                RESET.inspect_consumed_pgdata(self.volume, self.marker)

    # delete only the sealed descendants after the callback confirms intent
    def test_reset_empties_root_after_intent(self):
        self.populate()
        plan = self.inspect()
        observations = []

        # prove callback execution precedes the first removal
        def revalidate(value):
            observations.append(sorted(path.name for path in self.volume.iterdir()))
            return {"resetIntentStored": True, "planSha256": value.plan_sha256}

        with self.host_patches():
            receipt = RESET.reset_consumed_pgdata(plan, self.marker, revalidate)
        self.assertEqual(observations, [["PG_VERSION", "base"]])
        self.assertEqual(list(self.volume.iterdir()), [])
        self.assertTrue(self.volume.is_dir())
        self.assertTrue(receipt["rootPreserved"])
        self.assertTrue(receipt["rootEmpty"])
        self.assertEqual(receipt["prospectiveCleanupCreditBytes"], 0)
        self.assertGreater(receipt["postResetHeadroom"]["fixture"]["totalBytes"], 0)

    # order the callback after inventory and mount checks before removal
    def test_reset_revalidates_after_inventory_and_before_removal(self):
        self.populate()
        plan = self.inspect()
        events = []
        original_inventory = RESET._inventory
        original_mounts = RESET._mount_records
        original_unlink = os.unlink

        # record each complete descriptor inventory
        def inventory(*args, **kwargs):
            events.append("inventory")
            return original_inventory(*args, **kwargs)

        # record each fresh kernel mount observation
        def mounts(*args, **kwargs):
            events.append("mount")
            return original_mounts(*args, **kwargs)

        # record each descriptor-relative file removal
        def unlink(path, *, dir_fd=None):
            events.append("unlink")
            return original_unlink(path, dir_fd=dir_fd)

        # confirm the callback observes one completed fresh inventory
        def revalidate(value):
            events.append("callback")
            self.assertEqual(events.count("inventory"), 1)
            return {"resetIntentStored": True, "planSha256": value.plan_sha256}

        with (
            self.host_patches(),
            mock.patch.object(RESET, "_inventory", inventory),
            mock.patch.object(RESET, "_mount_records", mounts),
            mock.patch.object(RESET.os, "unlink", unlink),
        ):
            RESET.reset_consumed_pgdata(plan, self.marker, revalidate)
        callback_index = events.index("callback")
        first_unlink_index = events.index("unlink")
        self.assertEqual(events[callback_index - 1], "inventory")
        self.assertEqual(events[callback_index + 1], "mount")
        self.assertLess(callback_index, first_unlink_index)

    # reject root identity drift introduced by the external callback
    def test_reset_rejects_root_drift_after_intent_callback(self):
        self.populate()
        plan = self.inspect()

        # change the opened root after returning the matching intent
        def revalidate(value):
            self.volume.chmod(0o750)
            return {"resetIntentStored": True, "planSha256": value.plan_sha256}

        try:
            with (
                self.host_patches(),
                self.assertRaisesRegex(
                    RESET.ConsumedPgdataResetError,
                    "opened PGDATA root changed after intent",
                ),
            ):
                RESET.reset_consumed_pgdata(plan, self.marker, revalidate)
            self.assertTrue((self.volume / "PG_VERSION").is_file())
            self.assertTrue((self.volume / "base" / "record").is_file())
        finally:
            self.volume.chmod(0o700)

    # leave every entry intact when durable intent is not confirmed
    def test_reset_rejects_missing_intent_confirmation(self):
        self.populate()
        plan = self.inspect()
        with (
            self.host_patches(),
            self.assertRaisesRegex(
                RESET.ConsumedPgdataResetError, "intent revalidation"
            ),
        ):
            RESET.reset_consumed_pgdata(plan, self.marker, lambda _plan: None)
        self.assertTrue((self.volume / "PG_VERSION").is_file())
        self.assertTrue((self.volume / "base" / "record").is_file())

    # reject inventory drift after planning without deleting the new state
    def test_reset_rejects_inventory_drift(self):
        self.populate()
        plan = self.inspect()
        (self.volume / "new-file").write_bytes(b"new")
        callback = mock.Mock()
        with (
            self.host_patches(),
            self.assertRaisesRegex(
                RESET.ConsumedPgdataResetError, "root identity changed"
            ),
        ):
            RESET.reset_consumed_pgdata(plan, self.marker, callback)
        callback.assert_not_called()
        self.assertTrue((self.volume / "new-file").is_file())

    # surface interrupted mutation and make the sealed plan non-replayable
    def test_reset_interruption_fails_closed_without_replay(self):
        self.populate()
        plan = self.inspect()
        real_unlink = os.unlink
        calls = 0

        # complete one removal and interrupt the next removal
        def interrupted_unlink(path, *, dir_fd=None):
            nonlocal calls
            calls += 1
            # interrupt only after one actual mutation
            if calls == 2:
                raise OSError("injected interruption")
            return real_unlink(path, dir_fd=dir_fd)

        # confirm the same durable intent for the one attempted reset
        def revalidate(value):
            return {"resetIntentStored": True, "planSha256": value.plan_sha256}

        with (
            self.host_patches(),
            mock.patch.object(RESET.os, "unlink", interrupted_unlink),
            self.assertRaisesRegex(
                RESET.ConsumedPgdataResetError, "must not be replayed"
            ),
        ):
            RESET.reset_consumed_pgdata(plan, self.marker, revalidate)
        self.assertEqual(calls, 2)
        with self.host_patches(), self.assertRaises(RESET.ConsumedPgdataResetError):
            RESET.reset_consumed_pgdata(plan, self.marker, revalidate)


# execute the isolated unittest file directly
if __name__ == "__main__":
    unittest.main()
