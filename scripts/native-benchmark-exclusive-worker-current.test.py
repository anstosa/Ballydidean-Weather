#!/usr/bin/env python3
"""Verify the isolated worker and cassette commands without host operations."""

import copy
import hashlib
import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

SCRIPT = Path(__file__).with_name("native-benchmark-exclusive-worker-current.py")
SPEC = importlib.util.spec_from_file_location("native_worker_current", SCRIPT)
worker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(worker)

FIXTURE = "rust-rewrite-" + "a" * 16
NETWORK = f"weather-native-benchmark-{FIXTURE}-node-api"
IMAGE = "registry.example/weather-server@sha256:" + "b" * 64
PARENT = "docker-workload-weathernative" + "c" * 32 + "-app.slice"
INSTANCE = "native-current-" + "c" * 32
RUNTIME = Path("/run/weather-native-test/node-api")
ENV = {"WEATHER_RELEASE": "2026.11.04-6"}
BASE_ENV = ["NODE_ENV=production", "PATH=/usr/local/bin:/usr/bin"]
ENTRYPOINT = ["docker-entrypoint.sh"]
CASSETTE_CONFIG = {
    "fixtureId": FIXTURE,
    "lifecycleId": f"{FIXTURE}:{'c' * 32}",
    "sourceId": "37",
    "validAt": "2026-11-27T23:30:00.000Z",
}


# build a pure exact worker spec
def worker_spec():
    return worker.build_worker_spec(
        FIXTURE, NETWORK, IMAGE, PARENT, RUNTIME, "weather", INSTANCE, ENV
    )


# build an exact synthetic inspect response for one spec
def inspect_record(spec):
    return {
        "Config": {
            "Image": IMAGE,
            "User": "10002:10002",
            "Cmd": spec["command"],
            "Entrypoint": ENTRYPOINT if spec["init"] else ["node"],
            "Env": [*BASE_ENV, *(f"{k}={v}" for k, v in spec["environment"].items())],
        },
        "HostConfig": {
            "CgroupParent": spec["parent"],
            "MemoryReservation": spec["memoryReservationBytes"],
            "Privileged": False,
            "PublishAllPorts": False,
            "PortBindings": {},
            "Init": True if spec["init"] else None,
        },
        "Mounts": copy.deepcopy(spec["mounts"]),
        "NetworkSettings": {"Networks": {spec["networkName"]: {}}},
    }


# validate only the selected host control seam without Docker
def host_controls(record, _network, _memory, _cpu, _pids):
    return record["HostConfig"]


# construct one complete synthetic cassette event chain for consumer tests
def transcript_events():
    query = {"latitude": "47.950429954185445"}
    query_sha = hashlib.sha256(worker.canonical_bytes(query)).hexdigest()
    body_sha = "d" * 64
    normalized = {
        "sourceId": CASSETTE_CONFIG["sourceId"],
        "validAt": CASSETTE_CONFIG["validAt"],
        "temperatureC": 12.4,
    }
    request = {
        "method": "GET",
        "path": "/v1/forecast",
        "query": query,
        "rawQuery": "latitude=47.950429954185445",
        "canonicalQuery": "latitude=47.950429954185445",
    }
    receipt = {
        **CASSETTE_CONFIG,
        "contractVersion": worker.CASSETTE_RECEIPT_CONTRACT,
        "nativeEligible": False,
        "officialTarget": None,
        "request": {**request, "querySha256": query_sha},
        "requestCount": 1,
        "response": {
            "bodyBytes": 300,
            "bodySha256": body_sha,
            "normalizedRecord": normalized,
            "status": 200,
        },
        "responseFinished": True,
    }
    details = [
        {
            "bodySha256": body_sha,
            "expectedQuery": query,
            "expectedQuerySha256": query_sha,
            "host": "0.0.0.0",
            "port": 3002,
            "normalizedRecord": normalized,
            "validAt": CASSETTE_CONFIG["validAt"],
        },
        {
            "expectedQuerySha256": query_sha,
            "request": request,
            "validAt": CASSETTE_CONFIG["validAt"],
        },
        {"bodySha256": body_sha},
        {"bodyBytes": 300, "bodySha256": body_sha, "status": 200},
        {"receipt": receipt},
    ]
    return [
        {
            "contractVersion": worker.CASSETTE_EVENT_CONTRACT,
            "fixtureId": FIXTURE,
            "lifecycleId": CASSETTE_CONFIG["lifecycleId"],
            "sourceId": CASSETTE_CONFIG["sourceId"],
            "nativeEligible": False,
            "officialTarget": None,
            "kind": kind,
            "sequence": index,
            **details[index],
        }
        for index, kind in enumerate(worker.CASSETTE_EVENTS)
    ]


# retain the exact event stream bytes
def transcript_bytes(events):
    return b"".join(worker.canonical_bytes(event) for event in events)


class ExclusiveWorkerCurrentTests(unittest.TestCase):
    # preserve actual argv, fixture-only credentials and provider endpoint
    def test_worker_exact_installed_command_and_parent(self):
        spec = worker_spec()
        argv = spec["argv"]
        self.assertEqual(
            argv[-4:], [IMAGE, "node", "apps/worker/dist/worker.js", "--once"]
        )
        self.assertEqual(argv[argv.index("--cgroup-parent") + 1], PARENT)
        self.assertEqual(argv[argv.index("--network") + 1], NETWORK)
        self.assertEqual(argv[argv.index("--memory") + 1], "256m")
        self.assertEqual(argv[argv.index("--cpus") + 1], "0.5")
        self.assertEqual(argv[argv.index("--pids-limit") + 1], "96")
        self.assertNotIn("--publish", argv)
        self.assertNotIn("--entrypoint", argv)
        self.assertEqual(spec["environment"]["WEATHER_DATABASE_USER"], "weather_ingest")
        self.assertEqual(spec["environment"]["WEATHER_DATABASE_HOST"], "postgres")
        self.assertEqual(
            spec["environment"]["WEATHER_OPEN_METEO_COMPATIBILITY_ORIGIN"],
            "http://worker-current-cassette:3002",
        )
        self.assertEqual(spec["environment"]["WEATHER_RAIN_COLLECTION_ENABLED"], "0")
        self.assertEqual(
            spec["environment"][
                "WEATHER_FORECAST_ADJUSTMENT_TEMPERATURE_CANARY_KILL_SWITCH"
            ],
            "0",
        )
        self.assertFalse(
            any(
                "TEMPEST" in name or "MAINTENANCE_API" in name
                for name in spec["environment"]
            )
        )

    # keep harness out of the measured application parent
    def test_harness_has_no_credentials_or_external_network(self):
        spec = worker.build_cassette_spec(FIXTURE, NETWORK, IMAGE, RUNTIME)
        self.assertEqual(spec["parent"], "docker-workload.slice")
        self.assertEqual(spec["argv"][-2:], [IMAGE, worker.CASSETTE_PATH])
        self.assertEqual(spec["environment"], {})
        self.assertEqual(len(spec["mounts"]), 2)
        self.assertNotIn("--init", spec["argv"])
        self.assertNotIn("--publish", spec["argv"])
        self.assertEqual(
            spec["argv"][spec["argv"].index("--network-alias") + 1],
            "worker-current-cassette",
        )

    # reject every unsupported database, network or parent selection
    def test_rejects_arbitrary_fixture_targets(self):
        cases = [
            ("other-network", PARENT, "weather"),
            (NETWORK, "system.slice", "weather"),
            (NETWORK, PARENT, "production"),
        ]
        # test each invalid target before any command could be constructed
        for network, parent, database in cases:
            with (
                self.subTest(network=network, parent=parent, database=database),
                self.assertRaises(worker.WorkerCurrentError),
            ):
                worker.build_worker_spec(
                    FIXTURE,
                    network,
                    IMAGE,
                    parent,
                    RUNTIME,
                    database,
                    INSTANCE,
                    ENV,
                )

    # validate exact inspected execution controls and reject observed drift
    def test_container_inspection_requires_exact_mount_environment_and_parent(self):
        spec = worker_spec()
        record = inspect_record(spec)
        image = {"Config": {"Env": BASE_ENV, "Entrypoint": ENTRYPOINT}}
        controller = SimpleNamespace(validate_host_constraints=host_controls)
        worker.validate_container(spec, record, image, controller)
        changes = [
            ("HostConfig", "CgroupParent", "system.slice"),
            ("HostConfig", "PortBindings", {"3001/tcp": []}),
            ("Config", "Cmd", ["node", "apps/worker/dist/worker.js"]),
            (
                "Config",
                "Env",
                [*record["Config"]["Env"], "WEATHER_TEMPEST_API_KEY_FILE=/secret"],
            ),
        ]
        # reject every drift before starting the container
        for section, key, value in changes:
            with self.subTest(section=section, key=key):
                drift = copy.deepcopy(record)
                drift[section][key] = value
                with self.assertRaises(worker.WorkerCurrentError):
                    worker.validate_container(spec, drift, image, controller)
        record["Mounts"][0]["RW"] = True
        with self.assertRaises(worker.WorkerCurrentError):
            worker.validate_container(spec, record, image, controller)

    # reject an additional attached network even with the correct primary network
    def test_network_attachment_requires_exact_live_endpoint(self):
        record = inspect_record(worker_spec())
        record["NetworkSettings"]["Networks"][NETWORK] = {
            "NetworkID": "a" * 64,
            "EndpointID": "b" * 64,
        }
        worker.validate_network_attachment(record, NETWORK, "a" * 64)
        with self.assertRaises(worker.WorkerCurrentError):
            worker.validate_network_attachment(record, NETWORK, "c" * 64)
        record["NetworkSettings"]["Networks"]["unexpected-egress"] = {}
        with self.assertRaises(worker.WorkerCurrentError):
            worker.validate_network_attachment(record, NETWORK, "a" * 64)

    # reject foreign or missing network members
    def test_exact_network_membership(self):
        worker.validate_network_members(
            {"Containers": {"api": {}, "postgres": {}}}, ["api", "postgres"]
        )
        with self.assertRaises(worker.WorkerCurrentError):
            worker.validate_network_members(
                {"Containers": {"api": {}, "foreign": {}}}, ["api", "postgres"]
            )

    # retain the pinned source identity without claiming native benchmark authority
    def test_retained_node_source_binding(self):
        worker.validate_retained_node_binding(dict(worker.RETAINED_NODE_SOURCE))
        with self.assertRaisesRegex(
            worker.WorkerCurrentError, "predecessor source differs"
        ):
            worker.validate_retained_node_binding(
                {
                    **worker.RETAINED_NODE_SOURCE,
                    "serverImageId": "sha256:" + "a" * 64,
                }
            )

    # admit only an ordered complete prefix of the exact observed event stream
    def test_cassette_transcript_prefix_and_terminal(self):
        events = transcript_events()
        for count in range(len(events) + 1):
            raw = transcript_bytes(events[:count])
            actual = worker.parse_cassette_transcript(raw, CASSETTE_CONFIG)
            self.assertEqual(actual["events"], events[:count])
            self.assertEqual(actual["rawSha256"], hashlib.sha256(raw).hexdigest())

    # reject a changed body, sequence or reconstructed terminal receipt
    def test_cassette_transcript_rejects_drift(self):
        for index, key, value in (
            (1, "sequence", 0),
            (2, "bodySha256", "e" * 64),
            (3, "status", 502),
            (4, "receipt", {"requestCount": 1}),
        ):
            events = transcript_events()
            events[index][key] = value
            with self.assertRaises(worker.WorkerCurrentError):
                worker.parse_cassette_transcript(
                    transcript_bytes(events), CASSETTE_CONFIG
                )
        with self.assertRaises(worker.WorkerCurrentError):
            worker.parse_cassette_transcript(
                transcript_bytes(transcript_events())[:-1], CASSETTE_CONFIG
            )


# run only the isolated unit tests
if __name__ == "__main__":
    unittest.main()
