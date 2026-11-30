#!/usr/bin/env python3
"""Test exclusive benchmark parent slices without host mutations."""

import copy
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("native-benchmark-exclusive-parent-slices.py")
SPEC = importlib.util.spec_from_file_location("exclusive_parent_slices", SCRIPT)
slices = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(slices)
RESOURCE_SCRIPT = Path(__file__).with_name(
    "native-benchmark-exclusive-parent-resources.py"
)
RESOURCE_SPEC = importlib.util.spec_from_file_location(
    "exclusive_parent_resources", RESOURCE_SCRIPT
)
resources = importlib.util.module_from_spec(RESOURCE_SPEC)
RESOURCE_SPEC.loader.exec_module(resources)

FIXTURE_ID = "rust-rewrite-0123456789abcdef"
TOKEN = "a" * 32


# emit one exact systemd property response
def properties(values, requested):
    keys = (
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
    return "".join(
        f"{key}={values.get(key, '')}\n" for key in keys if key in requested
    ).encode()


class FakeHost:
    """Simulate Docker and systemd while materializing only temporary cgroups."""

    # prepare one empty fake host
    def __init__(self, root):
        self.root = root
        self.base = root / "docker.slice" / "docker-workload.slice"
        self.base.mkdir(parents=True)
        (self.base / "cgroup.subtree_control").write_text("cpu memory pids\n")
        self.units = {}
        self.calls = []
        self.start_count = 0
        self.stop_order = []
        self.nonfresh = False
        self.activation_delay = 0
        self.pending = {}
        self.path_overrides = {}
        self.fail_stop_count = 0
        self.implicit_slices = False
        self.info = {
            "Architecture": "aarch64",
            "CgroupDriver": "systemd",
            "CgroupVersion": 2,
            "Name": "blueberry",
        }

    # derive one direct systemd slice path
    def unit_path(self, unit):
        # preserve one explicitly injected impossible systemd path
        if unit in self.path_overrides:
            return self.path_overrides[unit]
        common = f"docker-workload-weathernative{TOKEN}.slice"
        # place children under their common slice
        if unit == common:
            return self.base / unit
        return self.base / common / unit

    # materialize one fresh fake cgroup
    def create_cgroup(self, unit):
        path = self.unit_path(unit)
        path.mkdir(parents=True)
        (path / "cgroup.events").write_text("populated 0\nfrozen 0\n")
        (path / "cgroup.procs").write_text("")
        (path / "memory.current").write_text("1\n" if self.nonfresh else "0\n")
        (path / "memory.peak").write_text("0\n")
        return path

    # execute one simulated bounded command
    def command(self, argv, timeout=60, check=True, input_bytes=None):
        del timeout, check, input_bytes
        self.calls.append(list(argv))
        # return the admitted Docker runtime
        if argv[:2] == [slices.DOCKER, "info"]:
            return subprocess.CompletedProcess(
                argv, 0, json.dumps(self.info).encode(), b""
            )
        # return exact unit properties
        if argv[:2] == [slices.SYSTEMCTL, "show"]:
            unit = argv[2]
            requested = {
                arg.removeprefix("--property=")
                for arg in argv[3:]
                if arg.startswith("--property=")
            }
            value = self.units.get(unit)
            # keep one started unit invisible until its fake job completes
            if self.pending.get(unit, 0) > 0:
                self.pending[unit] -= 1
                value = None
            # represent a fully absent unit
            if value is None:
                output = properties(
                    {
                        "ActiveState": "inactive",
                        "ControlGroup": "",
                        "Description": "Slice generated from name"
                        if self.implicit_slices
                        else "",
                        "LoadState": "loaded" if self.implicit_slices else "not-found",
                        "SubState": "dead",
                        "Transient": "no",
                    },
                    requested,
                )
            else:
                output = properties(value, requested)
            return subprocess.CompletedProcess(argv, 0, output, b"")
        # start one exact transient slice
        if "StartTransientUnit" in argv:
            method = argv.index("StartTransientUnit")
            unit = argv[method + 2]
            description = argv[argv.index("Description") + 2]
            path = self.create_cgroup(unit)
            control_group = f"/{path.relative_to(self.root)}"
            self.units[unit] = {
                "ActiveState": "active",
                "ControlGroup": control_group,
                "Description": description,
                "LoadState": "loaded",
                "SubState": "active",
                "Transient": "yes",
            }
            self.pending[unit] = self.activation_delay
            self.start_count += 1
            return subprocess.CompletedProcess(
                argv, 0, b'o "/org/freedesktop/systemd1/job/1"\n', b""
            )
        # stop one exact transient slice
        if "StopUnit" in argv:
            method = argv.index("StopUnit")
            unit = argv[method + 2]
            # simulate one command failure before any stop mutation
            if self.fail_stop_count > 0:
                self.fail_stop_count -= 1
                raise RuntimeError("injected stop failure")
            self.stop_order.append(unit)
            shutil.rmtree(self.unit_path(unit))
            self.units.pop(unit)
            return subprocess.CompletedProcess(
                argv, 0, b'o "/org/freedesktop/systemd1/job/2"\n', b""
            )
        raise AssertionError(f"unexpected command: {argv}")


class ExclusiveParentSliceTests(unittest.TestCase):
    """Cover fresh ownership, binding, and fail-closed cleanup."""

    # create one isolated fake cgroup mount
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "cgroup"
        self.host = FakeHost(self.root)
        self.journal = {}
        self.persisted = []
        self.patches = (
            patch.object(slices, "CGROUP_ROOT", self.root),
            patch.object(slices, "FIXED_PARENT", self.host.base),
            patch.object(slices.os, "geteuid", return_value=0),
            patch.object(slices.platform, "machine", return_value="aarch64"),
            patch.object(slices.platform, "node", return_value="blueberry"),
            patch.object(slices.secrets, "token_hex", return_value=TOKEN),
            patch.object(slices.time, "sleep", return_value=None),
        )
        # activate every fixed dependency patch
        for item in self.patches:
            item.start()
        original_read = slices._read_text

        # provide only the fake mount table specially
        def read_text(path, maximum=1024 * 1024):
            if str(path) == "/proc/self/mountinfo":
                return f"1 0 0:1 / {self.root} rw - cgroup2 cgroup2 rw\n"
            return original_read(path, maximum)

        self.read_patch = patch.object(slices, "_read_text", side_effect=read_text)
        self.read_patch.start()

    # remove every test patch and temporary path
    def tearDown(self):
        self.read_patch.stop()
        # remove patches in reverse installation order
        for item in reversed(self.patches):
            item.stop()
        self.temporary.cleanup()

    # retain each pre-mutation journal image
    def persist(self):
        self.persisted.append(copy.deepcopy(self.journal))

    # open one normal active slice set
    def open(self):
        return slices.open_slices(
            FIXTURE_ID,
            self.journal,
            self.persist,
            self.host.command,
        )

    # create one fully journaled plan before any slice mutation
    def planned_record(self):
        return {
            "cgroupMount": slices._cgroup_mount(),
            "contractVersion": slices.CONTRACT,
            "fixtureId": FIXTURE_ID,
            "host": slices._host_identity(self.host.command),
            "lifecycleId": f"{FIXTURE_ID}:{TOKEN}",
            "parents": slices._plans(FIXTURE_ID, TOKEN),
            "state": "opening",
            "token": TOKEN,
        }

    # request the kernel default weight on all fixture slices without imposing a quota
    def test_fixture_enables_cpu_counters_at_default_weight(self):
        self.open()
        starts = [call for call in self.host.calls if "StartTransientUnit" in call]
        self.assertEqual(len(starts), 3)
        for call in starts:
            index = call.index("CPUWeight")
            self.assertEqual(call[index : index + 3], ["CPUWeight", "t", "100"])
            self.assertNotIn("CPUQuotaPerSecUSec", call)

    # leave shared ancestors alone if they do not already expose the controller
    def test_fixture_refuses_to_enable_cpu_on_shared_ancestors(self):
        (self.host.base / "cgroup.subtree_control").write_text("memory pids\n")
        with self.assertRaisesRegex(slices.ExclusiveParentSliceError, "CPU controller"):
            self.open()
        self.assertEqual(self.host.start_count, 0)

    # create all parents under one fixed fresh hierarchy
    def test_open_creates_journaled_fresh_role_parents(self):
        record = self.open()
        self.assertEqual(record["contractVersion"], slices.CONTRACT)
        self.assertEqual(record["lifecycleId"], f"{FIXTURE_ID}:{TOKEN}")
        self.assertEqual(record["state"], "active")
        self.assertEqual(record["host"]["hostname"], "blueberry")
        self.assertEqual(record["cgroupMount"]["path"], str(self.root))
        self.assertEqual(self.host.start_count, 3)
        self.assertGreaterEqual(len(self.persisted), 8)
        common = record["parents"]["common"]
        # validate both child roles as direct common descendants
        for role in ("application", "database"):
            parent = record["parents"][role]
            self.assertEqual(Path(parent["path"]).parent, Path(common["path"]))
            self.assertEqual(parent["opening"]["memoryPeak"], "0")
            self.assertEqual(parent["state"], "active")
        first_start = next(
            call for call in self.host.calls if "StartTransientUnit" in call
        )
        self.assertIn("ssa(sv)a(sa(sv))", first_start)
        self.assertIn("MemoryAccounting", first_start)
        # prove the plan was durable before any start command
        self.assertEqual(
            self.persisted[0]["exclusiveParentSlices"]["parents"]["common"]["state"],
            "planned",
        )
        # prove the independently implemented producer accepts the exact schema
        with (
            patch.object(resources, "CGROUP_ROOT", self.root),
            patch.object(resources, "WORKLOAD_PARENT", self.host.base),
        ):
            self.assertIs(resources.validate_slice_record(record), record)

    # bind Docker inspect records to app and database parents
    def test_require_parent_accepts_only_exact_host_config(self):
        record = self.open()
        app_unit = record["parents"]["application"]["unit"]
        db_unit = record["parents"]["database"]["unit"]
        self.assertEqual(
            slices.require_parent(
                record, "api", {"HostConfig": {"CgroupParent": app_unit}}
            ),
            app_unit,
        )
        self.assertEqual(
            slices.require_parent(
                record, "postgres", {"HostConfig": {"CgroupParent": db_unit}}
            ),
            db_unit,
        )
        with self.assertRaisesRegex(slices.ExclusiveParentSliceError, "differs"):
            slices.require_parent(
                record, "worker", {"HostConfig": {"CgroupParent": db_unit}}
            )

    # reject journal paths and control groups that are internally plausible but not derived
    def test_record_rejects_nonderived_path_and_control_group(self):
        record = self.open()
        wrong_path = copy.deepcopy(record)
        application = wrong_path["parents"]["application"]
        application["path"] = str(
            Path(wrong_path["parents"]["common"]["path"]) / "foreign-app.slice"
        )
        application["controlGroup"] = (
            f"/{Path(application['path']).relative_to(self.root)}"
        )
        with self.assertRaisesRegex(slices.ExclusiveParentSliceError, "path hierarchy"):
            slices._validate_record(FIXTURE_ID, wrong_path)
        wrong_control_group = copy.deepcopy(record)
        wrong_control_group["parents"]["database"]["controlGroup"] += "-foreign"
        with self.assertRaisesRegex(slices.ExclusiveParentSliceError, "path hierarchy"):
            slices._validate_record(FIXTURE_ID, wrong_control_group)

    # reject runtime identity before any systemd mutation
    def test_open_rejects_non_systemd_or_non_arm_runtime(self):
        self.host.info["CgroupDriver"] = "cgroupfs"
        with self.assertRaisesRegex(slices.ExclusiveParentSliceError, "systemd"):
            self.open()
        self.assertEqual(self.host.start_count, 0)
        self.assertEqual(self.journal, {})

    # reject a colliding unit before any systemd mutation
    def test_open_rejects_preexisting_random_unit(self):
        common = f"docker-workload-weathernative{TOKEN}.slice"
        self.host.units[common] = {
            "ActiveState": "active",
            "ControlGroup": "/unexpected",
            "Description": "unowned",
            "LoadState": "loaded",
            "SubState": "active",
            "Transient": "yes",
        }
        with self.assertRaisesRegex(slices.ExclusiveParentSliceError, "already exists"):
            self.open()
        self.assertEqual(self.host.start_count, 0)

    # reject a stale exact cgroup path even when systemd reports no unit
    def test_open_rejects_preexisting_derived_path(self):
        common = f"docker-workload-weathernative{TOKEN}.slice"
        self.host.unit_path(common).mkdir()
        with self.assertRaisesRegex(
            slices.ExclusiveParentSliceError, "path already exists"
        ):
            self.open()
        self.assertEqual(self.host.start_count, 0)

    # open and clean real-style systemd slices without treating implicit names as collisions
    def test_implicit_fileless_slices_support_open_and_cleanup(self):
        self.host.implicit_slices = True
        self.host.activation_delay = 1
        record = self.open()
        self.assertEqual(self.host.start_count, 3)
        cleaned = slices.cleanup_slices(
            FIXTURE_ID, self.journal, self.persist, self.host.command
        )
        self.assertEqual(cleaned["state"], "removed")
        self.assertEqual(
            self.host.stop_order,
            [record["parents"][role]["unit"] for role in reversed(slices.PARENT_ROLES)],
        )

    # reconcile a failed opening when only implicit metadata was observed and nothing started
    def test_cleanup_reconciles_planned_implicit_slices_without_stop(self):
        self.host.implicit_slices = True
        self.journal["exclusiveParentSlices"] = self.planned_record()
        cleaned = slices.cleanup_slices(
            FIXTURE_ID, self.journal, self.persist, self.host.command
        )
        self.assertEqual(cleaned["state"], "removed")
        self.assertEqual(self.host.stop_order, [])

    # do not mark a planned slice removed while systemd has work queued for it
    def test_cleanup_rejects_implicit_name_with_queued_job(self):
        self.host.implicit_slices = True
        record = self.planned_record()
        self.journal["exclusiveParentSlices"] = record
        self.host.units[record["parents"]["database"]["unit"]] = {
            "ActiveState": "inactive",
            "Description": "Slice generated from name",
            "Job": "19",
            "LoadState": "loaded",
            "SubState": "dead",
            "Transient": "no",
        }
        with self.assertRaisesRegex(slices.ExclusiveParentSliceError, "ambiguous"):
            slices.cleanup_slices(
                FIXTURE_ID, self.journal, self.persist, self.host.command
            )
        self.assertEqual(record["parents"]["database"]["state"], "planned")
        self.assertEqual(self.host.stop_order, [])

    # distinguish loaded fileless names from real configuration or pending work
    def test_open_rejects_configured_or_pending_inactive_slices(self):
        common = f"docker-workload-weathernative{TOKEN}.slice"
        for field, value in (
            ("FragmentPath", "/etc/systemd/system/testing.slice"),
            ("SourcePath", "/run/systemd/generator/source"),
            ("DropInPaths", "/etc/systemd/system/testing.slice.d/config.conf"),
            ("UnitFileState", "static"),
            ("Job", "19"),
            ("Transient", "yes"),
        ):
            # prove refusal before the first start for each distinct ownership signal
            with self.subTest(field=field):
                self.journal = {}
                self.host.units[common] = {
                    "ActiveState": "inactive",
                    "Description": "Slice generated from name",
                    "LoadState": "loaded",
                    "SubState": "dead",
                    "Transient": "no",
                    field: value,
                }
                with self.assertRaisesRegex(
                    slices.ExclusiveParentSliceError, "already exists"
                ):
                    self.open()
                self.assertEqual(self.host.start_count, 0)

    # reject a new slice that is not demonstrably fresh
    def test_open_rejects_nonzero_initial_memory(self):
        self.host.nonfresh = True
        with self.assertRaisesRegex(
            slices.ExclusiveParentSliceError, "fresh and empty"
        ):
            self.open()
        self.assertEqual(self.host.start_count, 1)
        self.assertEqual(
            self.journal["exclusiveParentSlices"]["parents"]["common"]["state"],
            "starting",
        )

    # observe one asynchronous activation without repeating the mutation
    def test_open_waits_for_activation_without_start_retry(self):
        self.host.activation_delay = 2
        record = self.open()
        self.assertEqual(record["state"], "active")
        starts = [call for call in self.host.calls if "StartTransientUnit" in call]
        self.assertEqual(len(starts), 3)

    # stop after bounded observation without repeating a stuck start
    def test_open_rejects_stuck_activation_without_start_retry(self):
        self.host.activation_delay = 60
        with self.assertRaisesRegex(
            slices.ExclusiveParentSliceError, "did not activate"
        ):
            self.open()
        starts = [call for call in self.host.calls if "StartTransientUnit" in call]
        self.assertEqual(len(starts), 1)

    # reject a child whose control group has the wrong exact basename
    def test_open_rejects_wrong_child_control_group_path(self):
        common = f"docker-workload-weathernative{TOKEN}.slice"
        application = f"docker-workload-weathernative{TOKEN}-app.slice"
        self.host.path_overrides[application] = (
            self.host.base / common / "foreign-app.slice"
        )
        with self.assertRaisesRegex(
            slices.ExclusiveParentSliceError, "direct common child"
        ):
            self.open()
        self.assertEqual(self.host.start_count, 2)

    # reject malformed asynchronous job custody
    def test_rejects_malformed_systemd_job_identity(self):
        result = subprocess.CompletedProcess(["busctl"], 0, b"not-a-job\n", b"")
        with self.assertRaisesRegex(slices.ExclusiveParentSliceError, "job identity"):
            slices._unit_job(result, "test")

    # stop exact empty children before their common ancestor
    def test_cleanup_stops_owned_parents_in_reverse_order(self):
        record = self.open()
        result = slices.cleanup_slices(
            FIXTURE_ID,
            self.journal,
            self.persist,
            self.host.command,
        )
        self.assertIs(result, record)
        self.assertEqual(result["state"], "removed")
        self.assertEqual(
            self.host.stop_order,
            [
                record["parents"]["database"]["unit"],
                record["parents"]["application"]["unit"],
                record["parents"]["common"]["unit"],
            ],
        )
        self.assertTrue(
            all(parent["state"] == "removed" for parent in record["parents"].values())
        )

    # block cleanup while an unowned descendant remains
    def test_cleanup_rejects_unexpected_descendant(self):
        record = self.open()
        database = Path(record["parents"]["database"]["path"])
        (database / "foreign.scope").mkdir()
        with self.assertRaisesRegex(slices.ExclusiveParentSliceError, "descendants"):
            slices.cleanup_slices(
                FIXTURE_ID,
                self.journal,
                self.persist,
                self.host.command,
            )
        self.assertEqual(self.host.stop_order, [])

    # block cleanup when systemd ownership changed
    def test_cleanup_rejects_description_drift(self):
        record = self.open()
        database = record["parents"]["database"]
        self.host.units[database["unit"]]["Description"] = "foreign owner"
        with self.assertRaisesRegex(slices.ExclusiveParentSliceError, "ambiguous"):
            slices.cleanup_slices(
                FIXTURE_ID,
                self.journal,
                self.persist,
                self.host.command,
            )
        self.assertEqual(self.host.stop_order, [])

    # reconcile a journaled plan whose unit never started
    def test_cleanup_reconciles_absent_planned_units(self):
        record = self.planned_record()
        self.journal["exclusiveParentSlices"] = record
        result = slices.cleanup_slices(
            FIXTURE_ID,
            self.journal,
            self.persist,
            self.host.command,
        )
        self.assertEqual(result["state"], "removed")
        self.assertEqual(self.host.stop_order, [])

    # recover exact ownership after start succeeded before identity persistence
    def test_cleanup_recovers_one_interrupted_start(self):
        record = self.planned_record()
        common = record["parents"]["common"]
        common["state"] = "starting"
        self.journal["exclusiveParentSlices"] = record
        result = self.host.command(
            slices._start_command(common["unit"], common["description"]), timeout=30
        )
        slices._unit_job(result, "test start")
        cleaned = slices.cleanup_slices(
            FIXTURE_ID,
            self.journal,
            self.persist,
            self.host.command,
        )
        self.assertEqual(cleaned["state"], "removed")
        self.assertEqual(self.host.stop_order, [common["unit"]])

    # retain recovered nonfresh identity across one failed stop and retry
    def test_cleanup_retries_recovered_start_without_freshness_claim(self):
        record = self.planned_record()
        common = record["parents"]["common"]
        common["state"] = "starting"
        self.journal["exclusiveParentSlices"] = record
        result = self.host.command(
            slices._start_command(common["unit"], common["description"]), timeout=30
        )
        slices._unit_job(result, "test start")
        self.host.fail_stop_count = 1
        with self.assertRaisesRegex(RuntimeError, "injected stop failure"):
            slices.cleanup_slices(
                FIXTURE_ID,
                self.journal,
                self.persist,
                self.host.command,
            )
        self.assertEqual(common["state"], "stopping")
        self.assertIsNone(common["opening"])
        self.assertIsNotNone(common["path"])
        cleaned = slices.cleanup_slices(
            FIXTURE_ID,
            self.journal,
            self.persist,
            self.host.command,
        )
        self.assertEqual(cleaned["state"], "removed")
        self.assertEqual(self.host.stop_order, [common["unit"]])

    # reject an unjournaled derived path even when its unit is absent
    def test_cleanup_rejects_absent_unit_with_derived_path(self):
        record = self.planned_record()
        database_path = slices._derived_path(record["parents"], "database")
        database_path.mkdir(parents=True)
        self.journal["exclusiveParentSlices"] = record
        with self.assertRaisesRegex(
            slices.ExclusiveParentSliceError, "retained a cgroup path"
        ):
            slices.cleanup_slices(
                FIXTURE_ID,
                self.journal,
                self.persist,
                self.host.command,
            )
        self.assertEqual(self.host.stop_order, [])


# run the focused module directly
if __name__ == "__main__":
    unittest.main()
