import copy
import hashlib
import importlib.util
import json
import stat
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("native-benchmark-exclusive-parent-resources.py")
SPEC = importlib.util.spec_from_file_location(
    "native_benchmark_exclusive_parent_resources", SCRIPT
)
resources = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(resources)

NODE_API_SCRIPT = Path(__file__).with_name("native-benchmark-node-api.py")
NODE_API_SPEC = importlib.util.spec_from_file_location(
    "native_benchmark_node_api_resource_transcript", NODE_API_SCRIPT
)
node_api = importlib.util.module_from_spec(NODE_API_SPEC)
NODE_API_SPEC.loader.exec_module(node_api)

CLIENT_RAW_SCRIPT = Path(__file__).with_name("native-benchmark-client-raw-custody.py")
CLIENT_RAW_SPEC = importlib.util.spec_from_file_location(
    "native_benchmark_client_raw_custody", CLIENT_RAW_SCRIPT
)
client_raw = importlib.util.module_from_spec(CLIENT_RAW_SPEC)
CLIENT_RAW_SPEC.loader.exec_module(client_raw)


class FakeClock:
    # create one deterministic paired clock
    def __init__(self):
        self.current = 0
        self.base = datetime(2026, 11, 27, 23, 0, tzinfo=timezone.utc)

    # advance both monotonic and utc time
    def __call__(self):
        self.current += 1
        return {
            "monotonicMs": self.current,
            "utc": (self.base + timedelta(milliseconds=self.current)).isoformat(),
        }


class ExclusiveParentResourceTests(unittest.TestCase):
    # create one fresh hierarchy and closed physical adapter set
    def setUp(self):
        self.fixture_id = "rust-rewrite-" + "a" * 16
        self.token = "b" * 32
        self.common_unit = f"docker-workload-weathernative{self.token}.slice"
        self.app_unit = f"docker-workload-weathernative{self.token}-app.slice"
        self.db_unit = f"docker-workload-weathernative{self.token}-db.slice"
        self.common = resources.WORKLOAD_PARENT / self.common_unit
        self.app = self.common / self.app_unit
        self.db = self.common / self.db_unit
        self.mount_line = (
            "29 23 0:26 / /sys/fs/cgroup rw,nosuid,nodev,noexec,relatime"
            " - cgroup2 cgroup rw"
        )
        self.mount = {
            "path": str(resources.CGROUP_ROOT),
            "device": "42",
            "inode": "1",
            "mountLineSha256": hashlib.sha256(self.mount_line.encode()).hexdigest(),
        }
        self.directories = {
            str(resources.CGROUP_ROOT): 1,
            str(resources.WORKLOAD_PARENT): 2,
            str(self.common): 3,
            str(self.app): 4,
            str(self.db): 5,
        }
        self.children = {
            str(self.common): [self.app_unit, self.db_unit],
            str(self.app): [],
            str(self.db): [],
        }
        self.files = {
            "/proc/self/mountinfo": (self.mount_line + "\n").encode(),
            "/proc/sys/kernel/random/boot_id": (
                b"11111111-1111-1111-1111-111111111111\n"
            ),
            "/proc/stat": b"cpu  100 0 20 1000 0 0 0 0 0 0\n",
            "/proc/meminfo": (
                b"MemTotal: 8000000 kB\nMemFree: 3000000 kB\nMemAvailable: 6000000 kB\n"
            ),
        }
        self.slice_record = {
            "contractVersion": resources.SLICE_CONTRACT,
            "fixtureId": self.fixture_id,
            "lifecycleId": f"{self.fixture_id}:{self.token}",
            "token": self.token,
            "state": "active",
            "host": {
                "architecture": "aarch64",
                "bootId": "11111111-1111-1111-1111-111111111111",
                "cgroupDriver": "systemd",
                "cgroupVersion": "2",
                "hostname": "blueberry",
            },
            "cgroupMount": self.mount,
            "parents": {
                "common": self.parent_record(
                    "common", self.common_unit, self.common, 3
                ),
                "application": self.parent_record(
                    "application", self.app_unit, self.app, 4
                ),
                "database": self.parent_record("database", self.db_unit, self.db, 5),
            },
        }
        # seed every fresh parent counter source
        for path in (self.common, self.app, self.db):
            self.set_parent_counters(path, 0, 0, 0, 0)
        self.clock = FakeClock()
        self.ports = SimpleNamespace(
            clock=self.clock,
            euid=lambda: 0,
            host=lambda: SimpleNamespace(nodename="blueberry", machine="aarch64"),
            listdir=self.listdir,
            read=self.read,
            realpath=lambda path: str(path),
            stat=self.path_stat,
        )

    # build one exact fresh parent identity
    def parent_record(self, role, unit, path, inode):
        return {
            "controlGroup": "/" + str(path.relative_to(resources.CGROUP_ROOT)),
            "description": f"exclusive {role} {self.fixture_id}",
            "device": "42",
            "inode": str(inode),
            "opening": {
                "cgroupEvents": "populated 0\nfrozen 0",
                "cgroupProcs": "",
                "children": [],
                "memoryCurrent": "0",
                "memoryPeak": "0",
            },
            "path": str(path),
            "role": role,
            "state": "active",
            "unit": unit,
        }

    # write one coherent parent counter set
    def set_parent_counters(self, path, usage, current, peak, pids):
        populated = 1 if pids else 0
        self.files.update(
            {
                str(path / "cpu.max"): b"max 100000\n",
                str(path / "cpu.stat"): (
                    f"usage_usec {usage}\nuser_usec {usage}\nsystem_usec 0\n"
                    f"nr_periods {usage}\nnr_throttled 0\nthrottled_usec 0\n"
                ).encode(),
                str(path / "memory.current"): f"{current}\n".encode(),
                str(path / "memory.events"): (
                    b"low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\noom_group_kill 0\n"
                ),
                str(path / "memory.max"): b"max\n",
                str(path / "memory.peak"): f"{peak}\n".encode(),
                str(path / "memory.swap.max"): b"max\n",
                str(path / "pids.current"): f"{pids}\n".encode(),
                str(path / "pids.max"): b"max\n",
                str(
                    path / "cgroup.events"
                ): f"populated {populated}\nfrozen 0\n".encode(),
                str(path / "cgroup.procs"): b"",
            }
        )

    # create one owned running container binding
    def container(self, role, parent, ordinal):
        container_id = f"{ordinal:x}" * 64
        pid = 100 + ordinal
        leaf = f"docker-{container_id}.scope"
        path = parent / leaf
        self.directories[str(path)] = 100 + ordinal
        self.children[str(parent)].append(leaf)
        self.files[f"/proc/{pid}/cgroup"] = (
            f"0::/{path.relative_to(resources.CGROUP_ROOT)}\n"
        ).encode()
        fields = ["0"] * 20
        fields[19] = str(1000 + ordinal)
        self.files[f"/proc/{pid}/stat"] = (
            f"{pid} (fixture) {' '.join(fields)}\n"
        ).encode()
        return {
            "Id": container_id,
            "State": {"Pid": pid, "Running": True},
            "HostConfig": {"CgroupParent": parent.name},
            "Config": {
                "Labels": {
                    "weather.native-benchmark.fixture-id": self.fixture_id,
                    "weather.native-benchmark.kind": "rust-rewrite",
                    "weather.native-benchmark.role": f"node-baseline-{role}",
                }
            },
        }

    # return one fixed Docker daemon identity
    def command(self, argv, timeout):
        self.assertEqual(argv[0], resources.DOCKER)
        self.assertEqual(timeout, 60)
        return SimpleNamespace(stdout=b"blueberry|aarch64|systemd|2\n")

    # read one fake physical file
    def read(self, path):
        return self.files[str(path)]

    # list one fake cgroup directory
    def listdir(self, path):
        return list(self.children.get(str(path), []))

    # stat one fake cgroup object
    def path_stat(self, path):
        key = str(path)
        inode = self.directories.get(key)
        # classify known cgroup directories
        if inode is not None:
            return SimpleNamespace(
                st_mode=stat.S_IFDIR | 0o755, st_dev=42, st_ino=inode
            )
        return SimpleNamespace(st_mode=stat.S_IFREG | 0o444, st_dev=42, st_ino=9000)

    # capture one injected wave
    def capture(self, phase, containers):
        return resources.capture_wave_for_test(
            self.slice_record, containers, phase, self.command, self.ports
        )

    # activate the fixed API web and database roles
    def activate(self):
        containers = {
            "api": self.container("api", self.app, 1),
            "web": self.container("web", self.app, 2),
            "postgres": self.container("postgres", self.db, 3),
        }
        self.set_parent_counters(self.common, 100, 300, 400, 15)
        self.set_parent_counters(self.app, 70, 200, 300, 10)
        self.set_parent_counters(self.db, 30, 100, 150, 5)
        return containers

    # advance retained counters without changing identities
    def advance(self):
        self.set_parent_counters(self.common, 160, 350, 500, 15)
        self.set_parent_counters(self.app, 110, 230, 380, 10)
        self.set_parent_counters(self.db, 50, 120, 180, 5)

    # advance a second workload interval
    def advance_terminal(self):
        self.set_parent_counters(self.common, 200, 370, 550, 15)
        self.set_parent_counters(self.app, 140, 240, 420, 10)
        self.set_parent_counters(self.db, 60, 130, 200, 5)

    # add one owned worker scope and its bounded aggregate resource state
    def start_worker(self, containers):
        result = dict(containers)
        result["worker"] = self.container("worker", self.app, 4)
        self.set_parent_counters(self.common, 180, 390, 620, 16)
        self.set_parent_counters(self.app, 135, 280, 520, 11)
        self.set_parent_counters(self.db, 45, 115, 175, 5)
        return result

    # remove only the worker scope while retaining cumulative parent counters
    def stop_worker(self, containers):
        result = dict(containers)
        worker = result.pop("worker")
        scope = f"docker-{worker['Id']}.scope"
        self.children[str(self.app)].remove(scope)
        self.directories.pop(str(self.app / scope))
        self.set_parent_counters(self.common, 230, 365, 650, 15)
        self.set_parent_counters(self.app, 175, 245, 560, 10)
        self.set_parent_counters(self.db, 55, 120, 185, 5)
        return result

    # advance all parents after the ephemeral worker has been removed
    def advance_after_worker(self):
        self.set_parent_counters(self.common, 260, 375, 680, 15)
        self.set_parent_counters(self.app, 195, 250, 580, 10)
        self.set_parent_counters(self.db, 65, 125, 195, 5)

    # project one synthetic wave into a structurally physical envelope
    def mark_physical(self, wave):
        result = copy.deepcopy(wave)
        result["authority"]["physicalCapture"] = True
        result["collectorBindings"] = {
            "ambientPrimitiveSha256": "a" * 64,
            "exclusiveCollectorSha256": "b" * 64,
            "liveObservationHelperSha256": "c" * 64,
        }
        return result

    # capture and assemble one complete nonpromotable sequence
    def test_captures_fresh_exclusive_parent_sequence_without_peak_summing(self):
        opening = self.capture("opening", {})
        containers = self.activate()
        ready = self.capture("ready", containers)
        self.advance()
        terminal = self.capture("terminal", containers)
        self.assertTrue(resources.validate_wave_pair(opening, ready))
        result = resources.validate_wave_sequence(opening, ready, terminal)
        self.assertFalse(result["authority"]["nativeEligible"])
        self.assertFalse(result["authority"]["physicalCapture"])
        self.assertFalse(result["authority"]["promotable"])
        self.assertEqual(
            result["parentSummaries"]["application"]["freshParentLifetimePeakBytes"],
            380,
        )
        self.assertEqual(
            result["parentSummaries"]["application"]["workloadCpuDelta"]["usage_usec"],
            40,
        )
        self.assertIn("never summed", result["peakAggregation"])
        self.assertIsNone(opening["collectorBindings"])
        json.dumps(result, sort_keys=True)

    # reduce every retained workload wave without losing steady memory observations
    def test_validates_ready_workload_and_terminal_pairs(self):
        opening = self.capture("opening", {})
        containers = self.activate()
        ready = self.capture("ready", containers)
        self.advance()
        first_workload = self.capture("workload", containers)
        self.set_parent_counters(self.common, 180, 360, 530, 15)
        self.set_parent_counters(self.app, 125, 235, 400, 10)
        self.set_parent_counters(self.db, 55, 125, 190, 5)
        second_workload = self.capture("workload", containers)
        self.advance_terminal()
        terminal = self.capture("terminal", containers)
        result = resources.validate_wave_sequence(
            opening,
            ready,
            terminal,
            workload_waves=(first_workload, second_workload),
        )
        # preserve every transcript phase in its admitted order
        self.assertEqual(
            [wave["phase"] for wave in result["waves"]],
            ["opening", "ready", "workload", "workload", "terminal"],
        )
        self.assertEqual(
            result["parentSummaries"]["application"]["steadyMemoryCurrentBytes"],
            [200, 230, 235, 240],
        )
        self.assertEqual(
            result["parentSummaries"]["application"]["workloadCpuDelta"]["usage_usec"],
            70,
        )
        self.assertEqual(
            result["parentSummaries"]["application"]["freshParentLifetimePeakBytes"],
            420,
        )
        self.assertFalse(result["authority"]["nativeEligible"])
        self.assertFalse(result["authority"]["promotable"])

    # reject missing boundaries malformed phases overflow and discontinuous workload waves
    def test_rejects_invalid_ordinary_resource_transcripts(self):
        opening = self.capture("opening", {})
        containers = self.activate()
        ready = self.capture("ready", containers)
        self.advance()
        first_workload = self.capture("workload", containers)
        self.set_parent_counters(self.common, 180, 360, 530, 15)
        self.set_parent_counters(self.app, 125, 235, 400, 10)
        self.set_parent_counters(self.db, 55, 125, 190, 5)
        second_workload = self.capture("workload", containers)
        self.advance_terminal()
        terminal = self.capture("terminal", containers)
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "requires opening ready and terminal"
        ):
            resources.validate_wave_sequence(
                opening,
                first_workload,
                terminal,
                workload_waves=(second_workload,),
            )
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "contains a non-workload phase"
        ):
            resources.validate_wave_sequence(
                opening, ready, terminal, workload_waves=(terminal,)
            )
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "exceeds its bound"
        ):
            resources.validate_wave_sequence(
                opening,
                ready,
                terminal,
                workload_waves=(first_workload,) * (resources.MAX_EXCLUSIVE_WAVES - 2),
            )
        identity_drift = copy.deepcopy(second_workload)
        identity_drift["parents"]["application"]["identity"]["before"]["directory"][
            "inode"
        ] = "999"
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "identity changed between waves"
        ):
            resources.validate_wave_sequence(
                opening,
                ready,
                terminal,
                workload_waves=(first_workload, identity_drift),
            )
        self.set_parent_counters(self.common, 170, 360, 530, 15)
        self.set_parent_counters(self.app, 100, 235, 400, 10)
        self.set_parent_counters(self.db, 50, 125, 190, 5)
        counter_regression = self.capture("workload", containers)
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "counter regressed"
        ):
            resources.validate_wave_sequence(
                opening,
                ready,
                terminal,
                workload_waves=(first_workload, counter_regression),
            )

    # create the exact terminal slice record produced by successful cleanup
    def removed_slice_record(self):
        removed = copy.deepcopy(self.slice_record)
        removed["state"] = "removed"
        # change only the two levels of lifecycle state
        for parent in removed["parents"].values():
            parent["state"] = "removed"
        return removed

    # verify every cleanup identity and prove no change to the original active record
    def test_validate_removed_slice_record_rejects_partial_or_changed_identity(self):
        active = copy.deepcopy(self.slice_record)
        removed = self.removed_slice_record()
        self.assertEqual(
            resources.validate_removed_slice_record(active, removed), active
        )
        self.assertEqual(active, self.slice_record)
        changes = (
            ("not-removed", lambda record: record.update(state="cleaning")),
            (
                "partial-parent",
                lambda record: record["parents"]["database"].update(state="active"),
            ),
            (
                "changed-inode",
                lambda record: record["parents"]["application"].update(inode="999"),
            ),
            ("changed-host", lambda record: record["host"].update(bootId="2" * 36)),
            (
                "changed-opening",
                lambda record: record["parents"]["common"]["opening"].update(
                    memoryPeak="1"
                ),
            ),
            ("unexpected-key", lambda record: record.update(extra=True)),
        )
        # independently reject every changed terminal record
        for name, mutate in changes:
            changed = copy.deepcopy(removed)
            mutate(changed)
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(
                    resources.ExclusiveResourceError, "cleanup identity differs"
                ),
            ):
                resources.validate_removed_slice_record(active, changed)
        self.assertEqual(active, self.slice_record)

    # replay actual physical packet envelopes through the separate controller owner
    def test_node_api_replays_complete_physical_http_resource_transcript(self):
        opening = self.mark_physical(self.capture("opening", {}))
        containers = self.activate()
        ready = self.mark_physical(self.capture("ready", containers))
        self.advance()
        first_workload = self.mark_physical(self.capture("workload", containers))
        self.set_parent_counters(self.common, 180, 360, 530, 15)
        self.set_parent_counters(self.app, 125, 235, 400, 10)
        self.set_parent_counters(self.db, 55, 125, 190, 5)
        second_workload = self.mark_physical(self.capture("workload", containers))
        self.advance_terminal()
        terminal = self.mark_physical(self.capture("terminal", containers))
        producer_sources = {
            "native-benchmark-node-api.py": "d" * 64,
            "native-benchmark-exclusive-parent-slices.py": "e" * 64,
            "native-benchmark-exclusive-parent-resources.py": "b" * 64,
            "native-benchmark-service-resources.py": "a" * 64,
            "native-benchmark-live-observation.py": "c" * 64,
            "native-benchmark-retention-extension.py": "f" * 64,
        }
        source_binding = {
            "markerSha256": "1" * 64,
            "restoreHandoffSha256": "2" * 64,
            "deploymentEnvironmentSha256": "3" * 64,
            "currentReleaseStateSha256": "4" * 64,
            "release": "fixture-release",
            "candidateCatalogSha256": "5" * 64,
            "captureEpochSha256": "6" * 64,
            "postgresImage": "postgres@sha256:" + "7" * 64,
            "postgresImageId": "sha256:" + "8" * 64,
            "serverImage": "registry.example/weather-server@sha256:" + "9" * 64,
            "serverImageId": "sha256:" + "0" * 64,
            "webImage": "registry.example/weather-web@sha256:" + "a" * 64,
            "webImageId": "sha256:" + "b" * 64,
            "producerSourceSha256s": producer_sources,
        }
        source_binding_sha256 = node_api.exclusive_packet_sha256(source_binding)
        packets = []
        previous_sha256 = None
        # bind every captured wave into the exact retained packet chain
        for ordinal, wave in enumerate(
            (opening, ready, first_workload, second_workload, terminal)
        ):
            packet = {
                "contractVersion": node_api.EXCLUSIVE_PACKET_VERSION,
                "fixtureId": self.fixture_id,
                "lifecycleId": self.slice_record["lifecycleId"],
                "nativeEligible": False,
                "officialTarget": None,
                "ordinal": ordinal,
                "phase": wave["phase"],
                "previousPacketSha256": previous_sha256,
                "sourceBindingSha256": source_binding_sha256,
                "wave": wave,
            }
            packet_sha256 = node_api.exclusive_packet_sha256(packet)
            packets.append({"packet": packet, "packetSha256": packet_sha256})
            previous_sha256 = packet_sha256
        # mirror the actual fixed start and stop stdout schemas for this synthetic capture
        start = {
            # ordinary non-source handoff fields are not used as raw resource authority
            field: "fixture"
            for field in node_api.EXCLUSIVE_HTTP_START_KEYS
        }
        start.update(
            {
                field: source_binding[field]
                for field in node_api.EXCLUSIVE_HTTP_SOURCE_OUTER_FIELDS
            }
        )
        start.update(
            {
                "contractVersion": node_api.SESSION_KIND,
                "fixtureId": self.fixture_id,
                "profile": node_api.PROFILE_API_WEB,
                "hostLoopbackPublicationVerified": False,
                "maintenanceListenerConfigured": False,
                "migrationExecuted": False,
                "workerExecuted": False,
                "startedAt": "2026-11-27T23:00:00Z",
                "webMapProviderAvailable": False,
                "webMapProviderStatus": "unavailable-no-credentials-or-egress",
                "webOrdinaryPagePrefetched": False,
                "webProductionMountsUsed": False,
                "webReadinessPaths": ["/api/v1/health"],
                "exclusiveResourceV2": {
                    "lifecycleId": self.slice_record["lifecycleId"],
                    "nativeEligible": False,
                    "officialTarget": None,
                    "packets": packets[:2],
                    "parentAdmission": self.slice_record,
                    "sourceBinding": source_binding,
                    "workerIncluded": False,
                },
            }
        )
        stop = {
            "contractVersion": node_api.SESSION_KIND,
            "fixtureId": self.fixture_id,
            "status": "stopped",
            "stoppedAt": "2026-11-27T23:00:01Z",
            "exclusiveResourceV2": {
                "captureError": None,
                "nativeEligible": False,
                "officialTarget": None,
                "parentCleanup": self.removed_slice_record(),
                "terminalPacket": packets[-1],
                "workerIncluded": False,
            },
        }
        stdout = [
            # reproduce the exact pretty start/sample transport bytes
            (json.dumps(document, sort_keys=True, indent=2) + "\n").encode()
            for document in (start, *packets[2:-1])
        ]
        stdout.append((json.dumps(stop, sort_keys=True) + "\n").encode())
        raw_digests = [hashlib.sha256(raw).hexdigest() for raw in stdout]
        # replace only root-private staged loading while retaining real packet reduction
        with (
            patch.object(
                node_api,
                "validate_exclusive_source_bundle",
                return_value=producer_sources,
            ),
            patch.object(
                node_api,
                "exclusive_resources_module",
                return_value=resources,
            ),
        ):
            result = node_api.validate_exclusive_http_transcript(
                packets,
                self.fixture_id,
                self.slice_record["lifecycleId"],
                source_binding,
            )
            self.assertEqual(
                result["parentSummaries"]["application"]["steadyMemoryCurrentBytes"],
                [200, 230, 235, 240],
            )
            self.assertTrue(result["authority"]["physicalCapture"])
            self.assertFalse(result["authority"]["nativeEligible"])
            self.assertFalse(result["authority"]["promotable"])
            # record the exact captures and independent hashes before raw parsing
            capture_identity = {
                "captureId": "fixture-http-custody-01",
                "fixtureId": self.fixture_id,
                "sourceBindingSha256": source_binding_sha256,
                "clientReceiptSha256": "7" * 64,
                "controllerSha256": "d" * 64,
            }
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve()
                # reopen the recorder for each controller response as a resumable client would
                for phase, raw in zip(
                    ("start", "sample", "sample", "stop"), stdout, strict=True
                ):
                    client_raw.record_controller_output(
                        root,
                        capture_identity,
                        phase,
                        lambda raw=raw: subprocess.CompletedProcess(
                            [], 0, stdout=raw, stderr=b""
                        ),
                    )
                captured = client_raw.read_completed_controller_outputs(
                    root, capture_identity
                )
            self.assertEqual(captured["rawOutputs"], stdout)
            self.assertEqual(captured["rawOutputSha256s"], raw_digests)
            self.assertFalse(captured["nativeEligible"])
            self.assertIsNone(captured["officialTarget"])
            # replay independently retained byte-exact stdout through both real owners
            retained = node_api.validate_exclusive_http_raw_outputs(
                captured["rawOutputs"],
                captured["rawOutputSha256s"],
                self.fixture_id,
                self.slice_record["lifecycleId"],
                source_binding,
            )
            self.assertEqual(retained["resourceSequence"], result)
            self.assertEqual(retained["rawOutputSha256s"], raw_digests)
            self.assertFalse(retained["nativeEligible"])
            self.assertIsNone(retained["officialTarget"])
            # repair the stop output hash but retain an inconsistent cleanup identity
            changed_stop = copy.deepcopy(stop)
            changed_stop["exclusiveResourceV2"]["parentCleanup"]["parents"]["database"][
                "inode"
            ] = "999"
            changed_stdout = [
                *stdout[:-1],
                (json.dumps(changed_stop, sort_keys=True) + "\n").encode(),
            ]
            changed_digests = [
                *raw_digests[:-1],
                hashlib.sha256(changed_stdout[-1]).hexdigest(),
            ]
            with self.assertRaisesRegex(
                resources.ExclusiveResourceError, "cleanup identity differs"
            ):
                node_api.validate_exclusive_http_raw_outputs(
                    changed_stdout,
                    changed_digests,
                    self.fixture_id,
                    self.slice_record["lifecycleId"],
                    source_binding,
                )
            tampered = copy.deepcopy(packets)
            tampered[2]["packet"]["wave"]["parents"]["application"]["parsed"][
                "memoryCurrentBytes"
            ] += 1
            with self.assertRaisesRegex(node_api.FixtureError, "packet chain differs"):
                node_api.validate_exclusive_http_transcript(
                    tampered,
                    self.fixture_id,
                    self.slice_record["lifecycleId"],
                    source_binding,
                )

    # prove one explicit worker scope enters exits and remains nonpromotable
    def test_validates_ephemeral_worker_entry_exit_sequence(self):
        opening = self.capture("opening", {})
        persistent = self.activate()
        ready = self.capture("ready", persistent)
        running_containers = self.start_worker(persistent)
        running = self.capture("worker-running", running_containers)
        post_containers = self.stop_worker(running_containers)
        post = self.capture("post-worker", post_containers)
        self.advance_after_worker()
        terminal = self.capture("terminal", persistent)
        result = resources.validate_worker_wave_sequence(
            opening, ready, running, post, terminal
        )
        self.assertFalse(result["authority"]["nativeEligible"])
        self.assertFalse(result["authority"]["promotable"])
        self.assertFalse(result["authority"]["physicalCapture"])
        self.assertEqual(result["workerScope"]["role"], "worker")
        self.assertEqual(len(result["waves"]), 5)
        self.assertIn("persistent application roles", result["peakAggregation"])
        self.assertEqual(
            result["parentSummaries"]["application"]["freshParentLifetimePeakBytes"],
            580,
        )
        self.assertEqual(
            result["parentSummaries"]["application"]["workerBoundedParentCpuDelta"][
                "usage_usec"
            ],
            40,
        )
        self.assertEqual(
            result["parentSummaries"]["database"]["workerBoundedParentCpuDelta"][
                "usage_usec"
            ],
            10,
        )
        self.assertEqual(result["workerScope"]["parentRole"], "application")
        physical = resources.validate_worker_wave_sequence(
            *(
                self.mark_physical(wave)
                for wave in (opening, ready, running, post, terminal)
            )
        )
        self.assertTrue(physical["authority"]["physicalCapture"])
        self.assertFalse(physical["authority"]["nativeEligible"])
        self.assertFalse(physical["authority"]["promotable"])

    # reject a worker container assigned outside the exclusive app parent
    def test_rejects_worker_parent_or_scope_drift(self):
        persistent = self.activate()
        running = self.start_worker(persistent)
        running["worker"]["HostConfig"]["CgroupParent"] = self.db_unit
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "ownership or parent"
        ):
            self.capture("worker-running", running)
        running["worker"]["HostConfig"]["CgroupParent"] = self.app_unit
        pid = running["worker"]["State"]["Pid"]
        self.files[f"/proc/{pid}/cgroup"] = b"0::/system.slice/foreign.scope\n"
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "membership differs"
        ):
            self.capture("worker-running", running)

    # reject missing roles and persistent process replacement at worker entry
    def test_rejects_worker_role_or_persistent_binding_drift(self):
        persistent = self.activate()
        ready = self.capture("ready", persistent)
        running_containers = self.start_worker(persistent)
        missing = dict(running_containers)
        del missing["web"]
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "exact API web worker and database roles"
        ):
            self.capture("worker-running", missing)
        extra = dict(running_containers)
        extra["sidecar"] = running_containers["worker"]
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "container set differs"
        ):
            self.capture("worker-running", extra)
        running = self.capture("worker-running", running_containers)
        entry_drift = copy.deepcopy(running)
        entry_drift["containers"]["api"]["processStartTicks"] = "9999"
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "persistent api binding changed"
        ):
            resources.validate_wave_pair(ready, entry_drift)
        post_containers = self.stop_worker(running_containers)
        post = self.capture("post-worker", post_containers)
        exit_drift = copy.deepcopy(post)
        exit_drift["containers"]["web"]["processStartTicks"] = "9999"
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "persistent web binding changed"
        ):
            resources.validate_wave_pair(running, exit_drift)

    # reject a worker lifecycle that skips the required post-worker boundary
    def test_rejects_worker_exit_phase_or_peak_regression(self):
        persistent = self.activate()
        self.capture("ready", persistent)
        running_containers = self.start_worker(persistent)
        running = self.capture("worker-running", running_containers)
        leaked_scope = dict(running_containers)
        del leaked_scope["worker"]
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "membership changed"
        ):
            self.capture("post-worker", leaked_scope)
        skipped_post = copy.deepcopy(running)
        skipped_post["phase"] = "terminal"
        del skipped_post["containers"]["worker"]
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "phase transition differs"
        ):
            resources.validate_wave_pair(running, skipped_post)
        post_containers = self.stop_worker(running_containers)
        self.set_parent_counters(self.app, 175, 245, 500, 10)
        post = self.capture("post-worker", post_containers)
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "memory peak regressed"
        ):
            resources.validate_wave_pair(running, post)

    # reject a container whose docker parent is outside the owned slice
    def test_rejects_docker_parent_drift(self):
        self.capture("opening", {})
        containers = self.activate()
        containers["api"]["HostConfig"]["CgroupParent"] = "system.slice"
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "ownership or parent"
        ):
            self.capture("ready", containers)

    # reject an active capture missing the required web edge
    def test_rejects_missing_web_capture(self):
        containers = self.activate()
        del containers["web"]
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "exact API web and database roles"
        ):
            self.capture("ready", containers)

    # reject a parent with an unowned direct child
    def test_rejects_unexpected_parent_child(self):
        containers = self.activate()
        unexpected = "docker-" + "f" * 64 + ".scope"
        self.children[str(self.app)].append(unexpected)
        self.directories[str(self.app / unexpected)] = 999
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "membership changed"
        ):
            self.capture("ready", containers)

    # reject a process that moved after docker inspection
    def test_rejects_process_cgroup_drift(self):
        containers = self.activate()
        pid = containers["api"]["State"]["Pid"]
        self.files[f"/proc/{pid}/cgroup"] = b"0::/system.slice/foreign.scope\n"
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "membership differs"
        ):
            self.capture("ready", containers)

    # reject a nonempty supposedly fresh opening boundary
    def test_rejects_nonzero_opening_peak(self):
        self.set_parent_counters(self.app, 0, 0, 1, 0)
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "not empty at opening"
        ):
            self.capture("opening", {})

    # reject cumulative counter regression between retained raw waves
    def test_rejects_counter_regression(self):
        opening = self.capture("opening", {})
        containers = self.activate()
        ready = self.capture("ready", containers)
        self.set_parent_counters(self.app, 60, 200, 300, 10)
        terminal = self.capture("terminal", containers)
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "counter regressed"
        ):
            resources.validate_wave_pair(ready, terminal)
        self.assertEqual(opening["phase"], "opening")

    # reject a parsed projection altered independently of retained raw counters
    def test_rejects_parsed_counter_drift(self):
        self.capture("opening", {})
        containers = self.activate()
        ready = self.capture("ready", containers)
        self.advance()
        terminal = self.capture("terminal", containers)
        terminal["parents"]["application"]["parsed"]["memoryCurrentBytes"] += 1
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "drifted from raw"
        ):
            resources.validate_wave_pair(ready, terminal)

    # reject adjacent waves produced by different collector bytes
    def test_rejects_mixed_collector_identity(self):
        self.capture("opening", {})
        containers = self.activate()
        ready = self.mark_physical(self.capture("ready", containers))
        self.advance()
        terminal = self.mark_physical(self.capture("terminal", containers))
        terminal["collectorBindings"]["exclusiveCollectorSha256"] = "d" * 64
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "collector identity changed"
        ):
            resources.validate_wave_pair(ready, terminal)

    # reject a physical and injected wave mixed into one lifecycle chain
    def test_rejects_mixed_authority_class(self):
        self.capture("opening", {})
        containers = self.activate()
        ready = self.capture("ready", containers)
        self.advance()
        terminal = self.mark_physical(self.capture("terminal", containers))
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "authority class changed"
        ):
            resources.validate_wave_pair(ready, terminal)

    # reject a changed terminal container set in the current controller contract
    def test_rejects_terminal_role_transition(self):
        opening = self.capture("opening", {})
        containers = self.activate()
        ready = self.capture("ready", containers)
        self.advance()
        terminal = self.capture("terminal", containers)
        del terminal["containers"]["web"]
        self.assertTrue(resources.validate_wave_pair(opening, ready))
        with self.assertRaisesRegex(
            resources.ExclusiveResourceError, "exact API web and database roles"
        ):
            resources.validate_wave_pair(ready, terminal)


# run this standalone contract suite
if __name__ == "__main__":
    unittest.main()
