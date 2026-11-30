import hashlib
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, patch

SCRIPT = Path(__file__).with_name("native-benchmark-node-api.py")
SPEC = importlib.util.spec_from_file_location("native_benchmark_node_api", SCRIPT)
fixture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixture)
FIXTURE_ID = "rust-rewrite-0123456789abcdef"
DIGEST = "1" * 64
IMAGE_ID = f"sha256:{'2' * 64}"
PRODUCER_SOURCES = {
    filename: format(index + 10, "x") * 64
    for index, filename in enumerate(fixture.EXCLUSIVE_SOURCE_FILES)
}
WORKER_PRODUCER_SOURCES = {
    **PRODUCER_SOURCES,
    **{
        filename: hashlib.sha256(filename.encode()).hexdigest()
        for filename in fixture.EXCLUSIVE_WORKER_SOURCE_FILES
    },
}


# build one completed subprocess result
def result(stdout=b"", stderr=b"", returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)


# encode one Docker inspection record
def docker_record(value):
    return result(json.dumps([value]).encode("utf-8"))


# build one nonauthorizing but structurally complete source binding
def exclusive_source_binding(label):
    return {
        "producerSourceSha256s": dict(PRODUCER_SOURCES),
        "testSource": label,
    }


# build one source-bound physical wave for controller integration tests
def exclusive_wave(phase, lifecycle_id="fixture-exclusive-lifecycle"):
    return {
        "authority": {"physicalCapture": True},
        "collectorBindings": {
            "exclusiveCollectorSha256": PRODUCER_SOURCES[
                "native-benchmark-exclusive-parent-resources.py"
            ],
            "ambientPrimitiveSha256": PRODUCER_SOURCES[
                "native-benchmark-service-resources.py"
            ],
            "liveObservationHelperSha256": PRODUCER_SOURCES[
                "native-benchmark-live-observation.py"
            ],
        },
        "fixtureId": FIXTURE_ID,
        "lifecycleId": lifecycle_id,
        "phase": phase,
    }


# build one exact opening packet and its canonical content identity
def opening_chain(source_binding, lifecycle_id="fixture-exclusive-lifecycle"):
    packet = {
        "contractVersion": fixture.EXCLUSIVE_PACKET_VERSION,
        "fixtureId": FIXTURE_ID,
        "lifecycleId": lifecycle_id,
        "nativeEligible": False,
        "officialTarget": None,
        "ordinal": 0,
        "phase": "opening",
        "previousPacketSha256": None,
        "sourceBindingSha256": fixture.exclusive_packet_sha256(source_binding),
        "wave": exclusive_wave("opening", lifecycle_id),
    }
    return {
        "lastPacket": packet,
        "lastPacketSha256": fixture.exclusive_packet_sha256(packet),
    }


# build one canonical retained non-opening packet for transition tests
def retained_chain(source_binding, phase, ordinal):
    packet = {
        "contractVersion": fixture.EXCLUSIVE_PACKET_VERSION,
        "fixtureId": FIXTURE_ID,
        "lifecycleId": "fixture-exclusive-lifecycle",
        "nativeEligible": False,
        "officialTarget": None,
        "ordinal": ordinal,
        "phase": phase,
        "previousPacketSha256": "9" * 64,
        "sourceBindingSha256": fixture.exclusive_packet_sha256(source_binding),
        "wave": exclusive_wave(phase),
    }
    return {
        "lastPacket": packet,
        "lastPacketSha256": fixture.exclusive_packet_sha256(packet),
    }


class NativeNodeApiFixtureRegression(unittest.TestCase):
    # create one isolated filesystem fixture
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.fixture_root = self.base / FIXTURE_ID
        self.mountpoint = self.fixture_root / "mnt"
        self.volume_root = self.mountpoint / "docker-volumes"
        self.volume_root.mkdir(parents=True)
        self.fixture_root.chmod(0o700)
        self.marker = {
            "schemaVersion": 1,
            "kind": "weather-native-rust-rewrite-fixture",
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.fixture_root),
            "backingFile": str(self.fixture_root / "fixture.ext4"),
            "mountpoint": str(self.mountpoint),
            "volumeRoot": str(self.volume_root),
            "volumeNamespacePrefix": f"weather-native-benchmark-{FIXTURE_ID}-",
        }
        self.target = f"weather-native-benchmark-{FIXTURE_ID}-slot-01"
        self.handoff = {
            "volumeName": self.target,
            "volumeDevice": str(self.volume_root / self.target),
            "databaseName": "weather",
        }

    # remove the isolated filesystem fixture
    def tearDown(self):
        self.temporary.cleanup()

    # preserve the exact existing handoff under a retention-only extension
    def test_restore_handoff_accepts_only_exact_extended_retention(self):
        marker_sha = "1" * 64
        approval = {
            "schemaVersion": 1,
            "kind": "weather-native-rust-rewrite-storage-approval",
            "approvalAuthority": "ansel",
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.fixture_root),
            "approvedAt": "2026-11-27T16:12:17Z",
            "expiresAt": "2026-11-28T16:12:17Z",
            "rootReserveBytes": 8 * 1024**3,
            "innerReserveBytes": 4 * 1024**3,
        }
        admission = {
            "receiptVersion": "weather-native-benchmark-storage/v1",
            "phase": "actual-admission",
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.fixture_root),
            "fixtureUseAuthorized": True,
            "admitted": True,
        }

        # retain independently hashed private receipt bytes
        def write(name, document):
            path = self.fixture_root / name
            raw = (
                json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n"
            ).encode()
            path.write_bytes(raw)
            path.chmod(0o600)
            return hashlib.sha256(raw).hexdigest()

        approval_sha = write(fixture.APPROVAL_NAME, approval)
        admission_sha = write(fixture.ADMISSION_NAME, admission)
        handoff = {key: "2" * 64 for key in fixture.HANDOFF_KEYS}
        handoff.update(
            {
                "schemaVersion": 1,
                "kind": "weather-native-rust-rewrite-restore",
                "fixtureId": FIXTURE_ID,
                "fixtureRoot": str(self.fixture_root),
                "volumeName": self.target,
                "volumeDevice": str(self.volume_root / self.target),
                "databaseName": "weather",
                "imageId": IMAGE_ID,
                "imageRepoDigest": f"postgres@sha256:{DIGEST}",
                "markerSha256": marker_sha,
                "approvedCapSha256": approval_sha,
                "admissionReceiptSha256": admission_sha,
                "approvedCapExpiresAt": approval["expiresAt"],
                "sampleHash": "a" * 32,
                "serverVersionNum": 170000,
                "counts": {"sites": 1, "sources": 2, "runs": 3, "records": 4},
                "configSha256": {
                    "entrypointSha256": DIGEST,
                    "rolesInitSha256": DIGEST,
                    "runtimeAclSha256": DIGEST,
                },
                "completedAt": "2026-11-27T17:00:00Z",
            }
        )
        handoff_sha = write(fixture.RESTORE_HANDOFF_NAME, handoff)
        now = datetime(2026, 11, 28, 17, tzinfo=timezone.utc)
        owner = (os.getuid(), os.getgid())
        runtime_base = self.base / "run"
        runtime_base.mkdir(mode=0o700)
        runtime = runtime_base / f"weather-native-benchmark-{FIXTURE_ID}"
        runtime.mkdir(mode=0o700)
        extension = {
            "schemaVersion": 1,
            "kind": "weather-native-rust-rewrite-retention-extension",
            "approvalAuthority": "ansel",
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.fixture_root),
            "markerSha256": marker_sha,
            "previousApprovedCapSha256": approval_sha,
            "previousExpiresAt": approval["expiresAt"],
            "approvedAt": "2026-11-28T15:19:41Z",
            "expiresAt": "2026-11-30T16:12:17Z",
            "extensionSeconds": 172800,
            "storageChange": "retention-only-no-growth",
            "expiryTimerName": f"weather-native-fixture-expiry-{FIXTURE_ID}-extension48h.timer",
        }
        with (
            patch.object(fixture, "RUNTIME_BASE", runtime_base),
            patch.object(
                fixture.os,
                "statvfs",
                return_value=SimpleNamespace(f_bavail=10 * 1024**3, f_frsize=1),
            ),
        ):
            with self.assertRaisesRegex(fixture.FixtureError, "expired"):
                fixture.validate_restore_handoff(
                    self.fixture_root, self.marker, marker_sha, owner=owner, now=now
                )
            sidecar = runtime / "retention-extension.json"
            sidecar.write_text(
                json.dumps(extension, sort_keys=True, separators=(",", ":")) + "\n"
            )
            sidecar.chmod(0o600)
            self.assertEqual(
                fixture.validate_restore_handoff(
                    self.fixture_root, self.marker, marker_sha, owner=owner, now=now
                ),
                (handoff, handoff_sha),
            )
            extension["previousApprovedCapSha256"] = "0" * 64
            sidecar.write_text(
                json.dumps(extension, sort_keys=True, separators=(",", ":")) + "\n"
            )
            with self.assertRaisesRegex(fixture.FixtureError, "expiry is invalid"):
                fixture.validate_restore_handoff(
                    self.fixture_root, self.marker, marker_sha, owner=owner, now=now
                )
        self.assertEqual(
            hashlib.sha256(
                (self.fixture_root / fixture.APPROVAL_NAME).read_bytes()
            ).hexdigest(),
            approval_sha,
        )

    # build one ready journal admitted for the one-shot worker action
    def worker_action_journal(self):
        binding = {
            "producerSourceSha256s": dict(WORKER_PRODUCER_SOURCES),
            "release": "2026.11.27-test",
            "serverImage": f"registry.example/weather@sha256:{DIGEST}",
        }
        return {
            "exclusiveParentSlices": {
                "lifecycleId": "fixture-exclusive-lifecycle",
                "parents": {"application": {"unit": "docker-workload-test-app.slice"}},
                "state": "active",
                "token": "0123456789abcdef",
            },
            "exclusiveResourceChain": retained_chain(binding, "ready", 1),
            "exclusiveResourceV2": True,
            "exclusiveSourceBinding": binding,
            "exclusiveWorkerCurrent": True,
            "resources": {},
            "state": "running",
        }

    # build the immutable admission result used by mocked worker action tests
    def worker_action_admission(self, journal):
        return {
            "binding": journal["exclusiveSourceBinding"],
            "credentials": self.base / "credentials",
            "environment": {"WEATHER_TEST": "worker-current"},
            "image": {"Id": IMAGE_ID},
            "network": {"id": "f" * 64, "name": "worker-current-network"},
            "networkRecord": {"Id": "f" * 64},
            "records": {
                "postgres": {"Id": "a" * 64},
                "api": {"Id": "b" * 64},
                "web": {"Id": "c" * 64},
            },
            "restore": {"databaseName": "weather", "volumeName": self.target},
            "restoreSha256": "8" * 64,
            "openingReadyPackets": [
                {"packet": {"wave": {"phase": "opening"}}},
                {"packet": {"wave": {"phase": "ready"}}},
            ],
        }

    # accept the official short repository digest and bind arm64
    def test_image_inspection_accepts_short_digest_and_rejects_tag(self):
        image = f"postgres@sha256:{DIGEST}"

        # return one exact image inspection
        def command(argv, **_kwargs):
            self.assertEqual(argv, [fixture.DOCKER, "image", "inspect", image])
            return docker_record(
                {
                    "Architecture": "arm64",
                    "Id": IMAGE_ID,
                    "Os": "linux",
                    "RepoDigests": [image],
                }
            )

        self.assertEqual(fixture.inspect_image(image, command)["Id"], IMAGE_ID)
        with self.assertRaisesRegex(fixture.FixtureError, "digest"):
            fixture.inspect_image("postgres:17", command)

    # parse only simple exact deployment assignments
    def test_deployment_environment_parses_runtime_identity_and_rejects_duplicate(self):
        image = f"registry.example/weather-server@sha256:{DIGEST}"
        postgres = f"postgres@sha256:{'3' * 64}"
        raw = (
            f"WEATHER_RELEASE=2026.11.04-6\nWEATHER_SERVER_IMAGE={image}\n"
            f"POSTGRES_IMAGE={postgres}\n"
        ).encode()
        with patch.object(fixture, "read_regular_bytes", return_value=raw):
            values, observed = fixture.read_deployment_environment(Path("/ignored"))
        self.assertEqual(values["WEATHER_RELEASE"], "2026.11.04-6")
        self.assertEqual(observed, hashlib.sha256(raw).hexdigest())
        with (
            patch.object(
                fixture,
                "read_regular_bytes",
                return_value=raw + b"WEATHER_RELEASE=duplicate\n",
            ),
            self.assertRaisesRegex(fixture.FixtureError, "syntax"),
        ):
            fixture.read_deployment_environment(Path("/ignored"))

    # derive the exact active environment from current-release and active.env
    def test_deployment_root_uses_installed_release_state_layout(self):
        root = self.base / "installed"
        state = root / "deploy" / "state"
        releases = root / "deploy" / "releases"
        state.mkdir(parents=True)
        releases.mkdir(parents=True)
        release = "2026.11.04-6"
        environment_path = releases / f"{release}.env"
        environment_path.write_text("placeholder\n")
        (state / "active.env").symlink_to(f"../releases/{release}.env")
        environment = {
            "POSTGRES_IMAGE": f"postgres@sha256:{'3' * 64}",
            "WEATHER_RELEASE": release,
            "WEATHER_SERVER_IMAGE": f"registry.example/server@sha256:{DIGEST}",
        }
        payloads = {
            state / "current-release": f"{release}\n".encode(),
            state / "adjustment-candidate-catalog.json": b"{}\n",
            state / "adjustment-capture-epoch.json": b"{}\n",
        }

        # return the fixed installed state bytes by canonical path
        def read_bytes(path, *_args, **_kwargs):
            return payloads[path]

        with (
            patch.object(fixture, "require_path"),
            patch.object(fixture, "require_canonical"),
            patch.object(fixture, "read_regular_bytes", side_effect=read_bytes),
            patch.object(
                fixture,
                "read_deployment_environment",
                return_value=(environment, "4" * 64),
            ),
        ):
            actual, environment_sha, installed = fixture.validate_deployment_root(
                root, installed_root=root
            )
        self.assertEqual(actual, environment)
        self.assertEqual(environment_sha, "4" * 64)
        self.assertEqual(
            installed["activeEnvironment"]["target"], f"../releases/{release}.env"
        )

    # create PostgreSQL without publishing a port or running project entrypoints
    def test_postgres_command_uses_only_restored_volume_and_default_entrypoint(self):
        image = f"postgres@sha256:{DIGEST}"
        command = fixture.build_postgres_command(
            self.marker,
            self.handoff,
            image,
            "fixture-network",
            "fixture-postgres",
        )
        joined = "\n".join(command)
        self.assertIn("/usr/local/bin/docker-entrypoint.sh", command)
        self.assertIn(
            f"type=volume,src={self.target},dst=/var/lib/postgresql/data,volume-nocopy",
            command,
        )
        self.assertNotIn("--publish", command)
        self.assertNotIn("migrate", joined)
        self.assertNotIn("weather-postgres-entrypoint", joined)
        self.assertEqual(command[-4:], [image, "postgres", "-c", "listen_addresses=*"])

    # publish only the API on loopback and omit every write-side service
    def test_api_command_is_read_only_loopback_and_has_no_maintenance_listener(self):
        environment = {
            "WEATHER_RELEASE": "2026.11.04-6",
            "WEATHER_FORECAST_ADJUSTMENT_TEMPERATURE_CANARY_KILL_SWITCH": "1",
            "WEATHER_FORECAST_ADJUSTMENT_WIND_CANARY_KILL_SWITCH": "0",
        }
        command = fixture.build_api_command(
            self.marker,
            self.handoff,
            environment,
            f"registry.example/weather-server@sha256:{DIGEST}",
            "fixture-network",
            "fixture-api",
            13001,
            Path("/runtime/api-password"),
            Path("/runtime/catalog.json"),
            Path("/runtime/capture.json"),
        )
        joined = "\n".join(map(str, command))
        self.assertIn("127.0.0.1:13001:3001", command)
        self.assertIn("api", command)
        self.assertIn("--read-only", command)
        self.assertIn("--init", command)
        self.assertIn("node", command)
        self.assertIn("apps/api/dist/main.js", command)
        self.assertNotIn("WEATHER_ADJUSTMENT_MAINTENANCE_INTERNAL_PORT", joined)
        self.assertNotIn("WEATHER_ADJUSTMENT_MAINTENANCE_ARCHIVE_ORIGIN", joined)
        self.assertNotIn("worker", joined)
        self.assertNotIn("deploy/scripts/migrate.mjs", joined)

    # create the optional web edge without production data credentials or egress
    def test_web_command_is_tmpfs_only_and_credential_free(self):
        image = f"registry.example/weather-web@sha256:{DIGEST}"
        command = fixture.build_web_command(
            self.marker,
            {"WEATHER_RELEASE": "2026.11.04-6"},
            image,
            "fixture-network",
            "fixture-web",
        )
        joined = "\n".join(command)
        self.assertEqual(command[-3:], [image, "node", "deploy/scripts/web-server.mjs"])
        self.assertIn("384m", command)
        self.assertIn("64m", command)
        self.assertIn("0.25", command)
        self.assertIn("64", command)
        self.assertIn("/tmp:size=16m,mode=1777", command)
        self.assertIn(
            "/run/weather-web-state:size=16m,mode=0700,uid=10002,gid=10002",
            command,
        )
        self.assertIn("WEATHER_API_ORIGIN=http://api:3001", command)
        self.assertNotIn("--publish", command)
        self.assertNotIn("/var/lib/weather", joined)
        self.assertNotIn("/run/secrets", joined)
        self.assertNotIn("WEATHER_ADJUSTMENT_MAINTENANCE_INTERNAL_PORT", joined)
        self.assertNotIn("WEATHER_ADJUSTMENT_SCHEDULED_CAPTURE_ENABLED", joined)

    # bind fixture web command and inherited entrypoint to production identity
    def test_web_launch_identity_rejects_production_command_mismatch(self):
        image = f"registry.example/weather-web@sha256:{DIGEST}"
        expected_command = ["node", "deploy/scripts/web-server.mjs"]
        image_record = {
            "Config": {
                "Cmd": expected_command,
                "Entrypoint": ["docker-entrypoint.sh"],
            }
        }
        production_record = {
            "Config": {
                "Cmd": expected_command,
                "Entrypoint": ["docker-entrypoint.sh"],
            }
        }
        command = fixture.build_web_command(
            self.marker,
            {"WEATHER_RELEASE": "2026.11.04-6"},
            image,
            "fixture-network",
            "fixture-web",
        )
        self.assertEqual(
            fixture.validate_web_launch_identity(
                image_record, production_record, command, image
            ),
            ["docker-entrypoint.sh"],
        )
        production_record["Config"]["Cmd"] = ["node", "unexpected.mjs"]
        with self.assertRaises(fixture.FixtureError) as raised:
            fixture.validate_web_launch_identity(
                image_record, production_record, command, image
            )
        differences = json.loads(str(raised.exception).split(": ", 1)[1])
        self.assertEqual(set(differences), {"Production.Config.Cmd"})

    # require a final PostgreSQL pid one before accepting readiness
    def test_postgres_readiness_checks_final_pid_one(self):
        calls = []

        # become ready on the second final-postmaster probe
        def command(argv, **_kwargs):
            calls.append(argv)
            return result(returncode=1 if len(calls) == 1 else 0)

        ticks = iter([0, 0, 0])
        fixture.wait_postgres(
            "a" * 64,
            10,
            command=command,
            monotonic=lambda: next(ticks),
            sleeper=lambda _seconds: None,
        )
        self.assertEqual(len(calls), 2)
        self.assertIn('test "$(cat /proc/1/comm)" = postgres', calls[0][5])

    # require database and migration readiness from the API probe
    def test_api_readiness_checks_database_contract(self):
        calls = []

        # expose one successful in-container health probe
        def command(argv, **_kwargs):
            calls.append(argv)
            return result()

        fixture.wait_api(
            "b" * 64,
            10,
            command=command,
            monotonic=lambda: 0,
            sleeper=lambda _seconds: None,
        )
        probe = calls[0][-1]
        self.assertIn("database!=='ready'", probe)
        self.assertIn("migration?.status!=='current'", probe)

    # bind the running API to one owned bridge address and IPAM subnet
    def test_api_internal_endpoint_proves_network_identity(self):
        api_id = "a" * 64
        postgres_id = "b" * 64
        endpoint_id = "c" * 64
        network_id = "d" * 64
        network_name = "fixture-network"
        api_name = "fixture-api"
        postgres_name = "fixture-postgres"
        container_record = {
            "Config": {
                "Labels": fixture.fixture_labels(self.marker, "node-baseline-api")
            },
            "Id": api_id,
            "Image": IMAGE_ID,
            "Name": f"/{api_name}",
            "NetworkSettings": {
                "Networks": {
                    network_name: {
                        "Aliases": ["api"],
                        "EndpointID": endpoint_id,
                        "IPAddress": "172.30.0.3",
                        "IPPrefixLen": 24,
                        "NetworkID": network_id,
                    }
                }
            },
            "State": {"Running": True},
        }
        network_record = {
            "Containers": {
                api_id: {"IPv4Address": "172.30.0.3/24", "Name": api_name},
                postgres_id: {
                    "IPv4Address": "172.30.0.2/24",
                    "Name": postgres_name,
                },
            },
            "Driver": "bridge",
            "IPAM": {"Config": [{"Subnet": "172.30.0.0/24"}]},
            "Id": network_id,
            "Internal": True,
            "Labels": fixture.fixture_labels(self.marker, "node-baseline-network"),
            "Name": network_name,
            "Scope": "local",
        }

        # return the two immutable Docker inspection records
        def command(argv, **_kwargs):
            # return the owned running API record
            if argv[1:3] == ["container", "inspect"]:
                return docker_record(container_record)
            # return the owned internal bridge record
            if argv[1:3] == ["network", "inspect"]:
                return docker_record(network_record)
            self.fail(f"unexpected inspection command: {argv}")

        endpoint = fixture.inspect_api_internal_endpoint(
            api_id,
            api_name,
            postgres_id,
            postgres_name,
            self.marker,
            IMAGE_ID,
            network_id,
            network_name,
            command,
        )
        self.assertEqual(
            endpoint,
            {
                "endpointId": endpoint_id,
                "ipv4": "172.30.0.3",
                "port": 3001,
                "subnet": "172.30.0.0/24",
            },
        )
        container_record["NetworkSettings"]["Networks"][network_name]["IPAddress"] = (
            "172.31.0.3"
        )
        with self.assertRaisesRegex(fixture.FixtureError, "outside exact bridge"):
            fixture.inspect_api_internal_endpoint(
                api_id,
                api_name,
                postgres_id,
                postgres_name,
                self.marker,
                IMAGE_ID,
                network_id,
                network_name,
                command,
            )

    # prove the optional web endpoint and API alias share only the fixture bridge
    def test_web_internal_endpoint_requires_three_owned_members(self):
        api_id = "a" * 64
        postgres_id = "b" * 64
        web_id = "c" * 64
        network_id = "d" * 64
        api_name = "fixture-api"
        postgres_name = "fixture-postgres"
        web_name = "fixture-web"
        network_name = "fixture-network"

        # build one running endpoint inspection record
        def container_record(address, endpoint, aliases=None):
            return {
                "NetworkSettings": {
                    "Networks": {
                        network_name: {
                            "Aliases": aliases,
                            "EndpointID": endpoint,
                            "IPAddress": address,
                            "IPPrefixLen": 24,
                            "NetworkID": network_id,
                        }
                    }
                },
                "State": {"Running": True},
            }

        web_record = container_record("172.30.0.4", "e" * 64)
        api_record = container_record("172.30.0.3", "f" * 64, ["api"])
        network_record = {
            "Containers": {
                api_id: {"IPv4Address": "172.30.0.3/24", "Name": api_name},
                postgres_id: {
                    "IPv4Address": "172.30.0.2/24",
                    "Name": postgres_name,
                },
                web_id: {"IPv4Address": "172.30.0.4/24", "Name": web_name},
            },
            "IPAM": {"Config": [{"Subnet": "172.30.0.0/24"}]},
        }
        with (
            patch.object(
                fixture,
                "inspect_container",
                side_effect=[web_record, api_record],
            ),
            patch.object(fixture, "inspect_network", return_value=network_record),
        ):
            endpoint = fixture.inspect_web_internal_endpoint(
                web_id,
                web_name,
                IMAGE_ID,
                api_id,
                api_name,
                IMAGE_ID,
                postgres_id,
                postgres_name,
                self.marker,
                network_id,
                network_name,
            )
        self.assertEqual(endpoint["ipv4"], "172.30.0.4")
        self.assertEqual(endpoint["port"], 3000)

    # require the direct host probe to return database-backed readiness
    def test_internal_host_probe_uses_bridge_ipv4_health(self):
        requests = []
        closed = []
        response = SimpleNamespace(
            status=200,
            read=lambda _limit: json.dumps(
                {"data": {"database": "ready", "migration": {"status": "current"}}}
            ).encode(),
        )

        # record the bounded read-only health request
        def request(method, path, headers):
            requests.append((method, path, headers))

        # return one bounded healthy response
        def getresponse():
            return response

        # record deterministic connection cleanup
        def close():
            closed.append(True)

        connection = SimpleNamespace(
            close=close,
            getresponse=getresponse,
            request=request,
        )

        # bind the probe directly to the exact IPv4 and API port
        def connection_factory(address, port, timeout):
            self.assertEqual((address, port, timeout), ("172.30.0.3", 3001, 5))
            return connection

        proof = fixture.probe_internal_api_from_host("172.30.0.3", connection_factory)
        self.assertEqual(proof["status"], 200)
        self.assertEqual(requests[0][0:2], ("GET", "/api/v1/health"))
        self.assertEqual(closed, [True])

    # require only the API edge GET without warming an ordinary page
    def test_internal_web_probe_avoids_page_prefetch(self):
        requests = []
        responses = iter(
            [
                (
                    200,
                    "application/json; charset=utf-8",
                    json.dumps(
                        {
                            "data": {
                                "database": "ready",
                                "migration": {"status": "current"},
                            }
                        }
                    ).encode(),
                ),
            ]
        )

        # create one closed fake HTTP connection for each GET
        def connection_factory(address, port, timeout):
            self.assertEqual((address, port, timeout), ("172.30.0.4", 3000, 5))
            status, content_type, body = next(responses)

            # retain the exact read-only request path
            def request(method, path, headers):
                requests.append((method, path, headers))

            # return one bounded public response
            def getresponse():
                return SimpleNamespace(
                    getheader=lambda name: (
                        content_type if name == "Content-Type" else None
                    ),
                    read=lambda _limit: body,
                    status=status,
                )

            return SimpleNamespace(
                close=lambda: None,
                getresponse=getresponse,
                request=request,
            )

        proof = fixture.probe_internal_web_from_host("172.30.0.4", connection_factory)
        self.assertEqual(proof["apiEdgeStatus"], 200)
        self.assertEqual(
            [request[0:2] for request in requests],
            [("GET", "/api/v1/health")],
        )

    # validate exactly five detached bind volumes and one stopped cluster
    def test_volume_set_requires_five_detached_slots_and_stopped_target(self):
        names = [
            f"{self.marker['volumeNamespacePrefix']}slot-{index:02d}"
            for index in range(1, 6)
        ]
        # create one initialized target and four empty slots
        for name in names:
            path = self.volume_root / name
            path.mkdir()
            # mark only the selected slot initialized
            if name == self.target:
                (path / "PG_VERSION").write_text("17\n")

        # return exact Docker volume metadata and no attachments
        def command(argv, **_kwargs):
            # list the fixed labeled namespace
            if argv[1:3] == ["volume", "ls"]:
                return result(("\n".join(names) + "\n").encode())
            # inspect one bind volume
            if argv[1:3] == ["volume", "inspect"]:
                name = argv[-1]
                device = self.volume_root / name
                return docker_record(
                    {
                        "Driver": "local",
                        "Labels": {
                            "weather.native-benchmark.fixture-id": FIXTURE_ID,
                            "weather.native-benchmark.kind": fixture.VOLUME_KIND,
                        },
                        "Name": name,
                        "Options": {"device": str(device), "o": "bind", "type": "none"},
                        "Scope": "local",
                    }
                )
            # prove no container attaches any slot
            if argv[1:3] == ["container", "ls"]:
                return result()
            self.fail(f"unexpected command: {argv}")

        self.assertEqual(
            fixture.inspect_volume_set(self.marker, self.handoff, command),
            self.volume_root / self.target,
        )
        (self.volume_root / names[1] / "unexpected").write_text("data")
        with self.assertRaisesRegex(fixture.FixtureError, "not empty"):
            fixture.inspect_volume_set(self.marker, self.handoff, command)

    # reject an external or relabeled network before any lifecycle action
    def test_network_identity_requires_internal_exact_labels(self):
        network_id = "c" * 64
        record = {
            "Driver": "bridge",
            "Id": network_id,
            "Internal": True,
            "Labels": {
                "weather.native-benchmark.fixture-id": FIXTURE_ID,
                "weather.native-benchmark.kind": fixture.KIND,
                "weather.native-benchmark.role": "node-baseline-network",
            },
            "Name": "fixture-network",
            "Scope": "local",
        }
        command = lambda *_args, **_kwargs: docker_record(record)
        self.assertTrue(
            fixture.inspect_network(
                network_id,
                "fixture-network",
                FIXTURE_ID,
                command,
            )["Internal"]
        )
        record["Internal"] = False
        with self.assertRaisesRegex(fixture.FixtureError, "network ownership"):
            fixture.inspect_network(network_id, "fixture-network", FIXTURE_ID, command)

    # allow inherited OCI labels while closing the fixture label namespace
    def test_container_identity_accepts_oci_label_and_rejects_extra_fixture_label(self):
        container_id = "d" * 64
        labels = {
            "org.opencontainers.image.revision": "source-revision",
            "weather.native-benchmark.fixture-id": FIXTURE_ID,
            "weather.native-benchmark.kind": fixture.KIND,
            "weather.native-benchmark.role": "node-baseline-api",
        }
        record = {
            "Config": {"Labels": labels},
            "Id": container_id,
            "Image": IMAGE_ID,
            "Name": "/fixture-api",
        }
        command = lambda *_args, **_kwargs: docker_record(record)
        self.assertEqual(
            fixture.inspect_container(
                container_id,
                "fixture-api",
                self.marker,
                IMAGE_ID,
                "node-baseline-api",
                command,
            )["Id"],
            container_id,
        )
        labels["weather.native-benchmark.unexpected"] = "foreign"
        with self.assertRaisesRegex(fixture.FixtureError, "ownership proof"):
            fixture.inspect_container(
                container_id,
                "fixture-api",
                self.marker,
                IMAGE_ID,
                "node-baseline-api",
                command,
            )

    # accept documented no-new-privileges forms and name only failed controls
    def test_host_constraints_accept_security_equivalents_and_diagnose_fields(self):
        host = {
            "CapDrop": ["ALL"],
            "LogConfig": {
                "Config": {"max-file": "3", "max-size": "10m"},
                "Type": "json-file",
            },
            "Memory": 256 * 1024**2,
            "NanoCpus": 500_000_000,
            "NetworkMode": "fixture-network",
            "PidsLimit": 96,
            "ReadonlyRootfs": True,
            "RestartPolicy": {"MaximumRetryCount": 0, "Name": "no"},
        }
        # accept only Docker's three documented equivalent spellings
        for security_option in (
            "no-new-privileges",
            "no-new-privileges=true",
            "no-new-privileges:true",
        ):
            host["SecurityOpt"] = [security_option]
            fixture.validate_host_constraints(
                {"HostConfig": host},
                "fixture-network",
                256 * 1024**2,
                500_000_000,
                96,
            )
        host["Memory"] = 1
        host["SecurityOpt"] = ["no-new-privileges=false"]
        with self.assertRaises(fixture.FixtureError) as raised:
            fixture.validate_host_constraints(
                {"HostConfig": host},
                "fixture-network",
                256 * 1024**2,
                500_000_000,
                96,
            )
        differences = json.loads(str(raised.exception).split(": ", 1)[1])
        self.assertEqual(
            set(differences),
            {"HostConfig.Memory", "HostConfig.SecurityOpt"},
        )
        self.assertEqual(differences["HostConfig.Memory"]["observed"], 1)
        self.assertEqual(
            differences["HostConfig.SecurityOpt"]["observed"],
            ["no-new-privileges=false"],
        )

    # identify exact PostgreSQL mount and command fields without record dumping
    def test_postgres_validation_diagnoses_command_field(self):
        volume_name = f"weather-native-benchmark-{FIXTURE_ID}-slot-01"
        record = {
            "Args": ["postgres", "-c", "listen_addresses=*"],
            "Config": {"User": "999:999"},
            "HostConfig": {
                "CapDrop": ["ALL"],
                "LogConfig": {
                    "Config": {"max-file": "3", "max-size": "10m"},
                    "Type": "json-file",
                },
                "Memory": 512 * 1024**2,
                "NanoCpus": 1_000_000_000,
                "NetworkMode": "fixture-network",
                "PidsLimit": 128,
                "PortBindings": {},
                "ReadonlyRootfs": True,
                "RestartPolicy": {"MaximumRetryCount": 0, "Name": "no"},
                "SecurityOpt": ["no-new-privileges"],
            },
            "Mounts": [
                {
                    "Destination": "/var/lib/postgresql/data",
                    "Name": volume_name,
                    "RW": True,
                    "Type": "volume",
                }
            ],
            "Path": "docker-entrypoint.sh",
        }
        with self.assertRaises(fixture.FixtureError) as raised:
            fixture.validate_postgres_container(record, "fixture-network", volume_name)
        differences = json.loads(str(raised.exception).split(": ", 1)[1])
        self.assertEqual(set(differences), {"Path"})
        self.assertEqual(differences["Path"]["observed"], "docker-entrypoint.sh")

    # bind API runtime limits loopback and the exact three snapshot mounts
    def test_api_container_validation_rejects_non_loopback_publication(self):
        secret = Path("/runtime/password")
        catalog = Path("/runtime/catalog")
        capture = Path("/runtime/capture")
        record = {
            "Config": {
                "Cmd": ["node", "apps/api/dist/main.js"],
                "Env": ["WEATHER_API_PORT=3001"],
                "User": "10002:10002",
            },
            "HostConfig": {
                "CapDrop": ["ALL"],
                "Init": True,
                "LogConfig": {
                    "Config": {"max-file": "3", "max-size": "10m"},
                    "Type": "json-file",
                },
                "Memory": 256 * 1024**2,
                "NanoCpus": 500_000_000,
                "NetworkMode": "fixture-network",
                "PidsLimit": 96,
                "PortBindings": {
                    "3001/tcp": [{"HostIp": "127.0.0.1", "HostPort": "13001"}],
                },
                "ReadonlyRootfs": True,
                "RestartPolicy": {"MaximumRetryCount": 0, "Name": "no"},
                "SecurityOpt": ["no-new-privileges:true"],
            },
            "Mounts": [
                {
                    "Destination": "/run/secrets/weather_api_password",
                    "RW": False,
                    "Source": str(secret),
                    "Type": "bind",
                },
                {
                    "Destination": "/run/weather/adjustment-candidate-catalog.json",
                    "RW": False,
                    "Source": str(catalog),
                    "Type": "bind",
                },
                {
                    "Destination": "/run/weather/adjustment-capture-epoch.json",
                    "RW": False,
                    "Source": str(capture),
                    "Type": "bind",
                },
            ],
        }
        fixture.validate_api_container(
            record, "fixture-network", 13001, secret, catalog, capture
        )
        record["HostConfig"]["PortBindings"]["3001/tcp"][0]["HostIp"] = "0.0.0.0"
        with self.assertRaisesRegex(fixture.FixtureError, "publication") as raised:
            fixture.validate_api_container(
                record, "fixture-network", 13001, secret, catalog, capture
            )
        differences = json.loads(str(raised.exception).split(": ", 1)[1])
        self.assertEqual(set(differences), {"HostConfig.PortBindings"})

    # validate the optional web runtime's closed tmpfs and environment surface
    def test_web_container_validation_rejects_production_mount(self):
        environment = {"WEATHER_RELEASE": "2026.11.04-6"}
        fixture_environment = {
            "WEATHER_ADJUSTMENT_EVIDENCE_ROOT": (
                "/run/weather-web-state/adjustment-evidence"
            ),
            "WEATHER_ADMIN_AUTH_PATH": "/run/weather-web-state/admin-auth.json",
            "WEATHER_ADMIN_BOOTSTRAP_TOKEN_PATH": (
                "/run/weather-web-state/admin-bootstrap-disabled"
            ),
            "WEATHER_API_ORIGIN": "http://api:3001",
            "WEATHER_PROPERTY_SENSOR_LAYOUT_PATH": (
                "/run/weather-web-state/property-sensor-layout.json"
            ),
            "WEATHER_RELEASE": environment["WEATHER_RELEASE"],
            "WEATHER_SITE_CONFIG_PATH": "/opt/weather/config/sites/ballydidean.json",
            "WEATHER_XWEATHER_CLIENT_ID_FILE": (
                "/run/weather-web-state/xweather-client-id-disabled"
            ),
            "WEATHER_XWEATHER_CLIENT_SECRET_FILE": (
                "/run/weather-web-state/xweather-client-secret-disabled"
            ),
            "WEATHER_XWEATHER_MAP_ORIGIN": "http://127.0.0.1:9",
            "WEATHER_XWEATHER_USAGE_PATH": (
                "/run/weather-web-state/xweather-usage.json"
            ),
        }
        # serialize the closed nonsecret Weather environment
        fixture_assignments = [
            f"{name}={value}" for name, value in fixture_environment.items()
        ]
        record = {
            "Config": {
                "Cmd": ["node", "deploy/scripts/web-server.mjs"],
                "Env": [
                    "HOST=0.0.0.0",
                    "NODE_ENV=production",
                    "PORT=3000",
                    "WEATHER_WEB_REVISION=" + "1" * 40,
                    *fixture_assignments,
                ],
                "User": "10002:10002",
            },
            "HostConfig": {
                "CapDrop": ["ALL"],
                "Init": True,
                "LogConfig": {
                    "Config": {"max-file": "3", "max-size": "10m"},
                    "Type": "json-file",
                },
                "Memory": 384 * 1024**2,
                "MemoryReservation": 64 * 1024**2,
                "NanoCpus": 250_000_000,
                "NetworkMode": "fixture-network",
                "PidsLimit": 64,
                "PortBindings": {},
                "ReadonlyRootfs": True,
                "RestartPolicy": {"MaximumRetryCount": 0, "Name": "no"},
                "SecurityOpt": ["no-new-privileges"],
                "Tmpfs": {
                    "/run/weather-web-state": (
                        "size=16m,mode=0700,uid=10002,gid=10002"
                    ),
                    "/tmp": "size=16m,mode=1777",
                },
            },
            "Mounts": [],
        }
        fixture.validate_web_container(record, "fixture-network", environment)
        record["Mounts"] = [
            {
                "Destination": "/var/lib/weather/xweather",
                "Source": "/var/lib/weather/xweather",
                "Type": "bind",
            }
        ]
        with self.assertRaises(fixture.FixtureError) as raised:
            fixture.validate_web_container(record, "fixture-network", environment)
        differences = json.loads(str(raised.exception).split(": ", 1)[1])
        self.assertEqual(set(differences), {"Mounts"})

    # remove the web edge before the API PostgreSQL and network
    def test_cleanup_uses_dependency_order_and_exact_identities(self):
        calls = []
        web_name = f"weather-native-{FIXTURE_ID}-web"
        api_name = f"weather-native-{FIXTURE_ID}-api"
        postgres_name = f"weather-native-{FIXTURE_ID}-postgres"
        network_name = f"weather-native-benchmark-{FIXTURE_ID}-node-api"
        journal = {
            "resources": {
                "web": {
                    "id": "d" * 64,
                    "imageId": IMAGE_ID,
                    "labels": fixture.fixture_labels(self.marker, "node-baseline-web"),
                    "name": web_name,
                    "role": "node-baseline-web",
                    "state": "created",
                },
                "api": {
                    "id": "a" * 64,
                    "imageId": IMAGE_ID,
                    "labels": fixture.fixture_labels(self.marker, "node-baseline-api"),
                    "name": api_name,
                    "role": "node-baseline-api",
                    "state": "created",
                },
                "postgres": {
                    "id": "b" * 64,
                    "imageId": IMAGE_ID,
                    "labels": fixture.fixture_labels(
                        self.marker, "node-baseline-postgres"
                    ),
                    "name": postgres_name,
                    "role": "node-baseline-postgres",
                    "state": "created",
                },
                "network": {
                    "id": "c" * 64,
                    "labels": fixture.fixture_labels(
                        self.marker, "node-baseline-network"
                    ),
                    "name": network_name,
                    "role": "node-baseline-network",
                    "state": "created",
                },
            },
        }

        # record one proven container cleanup
        def remove_container(*args, **_kwargs):
            calls.append(("container", args[1]))

        # record one immutable container inspection
        def inspect_container(*args, **_kwargs):
            calls.append(("container-inspect", args[1]))

        # record one proven network inspection
        def inspect_network(*args, **_kwargs):
            calls.append(("network-inspect", args[1]))

        # record one network removal
        def command(argv, **_kwargs):
            calls.append(("command", argv[1]))
            return result()

        with (
            patch.object(fixture, "remove_container", side_effect=remove_container),
            patch.object(fixture, "inspect_container", side_effect=inspect_container),
            patch.object(fixture, "inspect_network", side_effect=inspect_network),
        ):
            self.assertEqual(fixture.cleanup_runtime(journal, self.marker, command), [])
        self.assertEqual(
            calls,
            [
                ("container-inspect", web_name),
                ("container", web_name),
                ("container-inspect", api_name),
                ("container", api_name),
                ("container-inspect", postgres_name),
                ("container", postgres_name),
                ("network-inspect", network_name),
                ("command", "network"),
            ],
        )

    # select an exclusive parent only for the explicit v2 fixture path
    def test_exclusive_create_command_preserves_v1_and_routes_app_and_database(self):
        command = [fixture.DOCKER, "create", "--pull", "never", "image"]
        parents = {
            "parents": {
                "application": {"unit": "docker-workload-fixture-app.slice"},
                "database": {"unit": "docker-workload-fixture-db.slice"},
            },
            "state": "active",
        }

        self.assertEqual(
            fixture.exclusive_create_command(command, None, "application"),
            command,
        )
        self.assertEqual(
            fixture.exclusive_create_command(command, parents, "application")[:4],
            [
                fixture.DOCKER,
                "create",
                "--cgroup-parent",
                "docker-workload-fixture-app.slice",
            ],
        )
        self.assertEqual(
            fixture.exclusive_create_command(command, parents, "database")[:4],
            [
                fixture.DOCKER,
                "create",
                "--cgroup-parent",
                "docker-workload-fixture-db.slice",
            ],
        )
        with self.assertRaisesRegex(fixture.FixtureError, "exclusive parent create"):
            fixture.exclusive_create_command(command, parents, "unknown")
        with self.assertRaisesRegex(fixture.FixtureError, "exclusive parent create"):
            fixture.exclusive_create_command(
                [
                    fixture.DOCKER,
                    "create",
                    "--cgroup-parent",
                    "caller-selected.slice",
                    "image",
                ],
                parents,
                "application",
            )

    # refuse a concurrent sampler or teardown against one admitted session
    def test_exclusive_session_lock_is_nonblocking_and_exclusive(self):
        session_directory = self.base / "node-api-lock"
        session_directory.mkdir(mode=0o700)
        identity = session_directory.stat()
        with patch.object(fixture, "require_path", return_value=identity):
            descriptor = fixture.lock_runtime_session(session_directory)
            try:
                with self.assertRaises(BlockingIOError):
                    fixture.lock_runtime_session(session_directory)
            finally:
                os.close(descriptor)

    # hold the fixture root lock across dispatch and release it on return
    def test_main_fixture_lock_excludes_competing_lifecycle_and_releases(self):
        identity = self.fixture_root.stat()
        observations = []

        # prove dispatch runs only while another lifecycle cannot take the root lock
        def sample(_args):
            with self.assertRaises(BlockingIOError):
                fixture.lock_fixture_root(self.fixture_root)
            observations.append("dispatched-under-lock")
            return 0

        with (
            patch.object(fixture, "require_path", return_value=identity),
            patch.object(fixture, "sample", side_effect=sample),
        ):
            self.assertEqual(
                fixture.main(["sample", "--fixture-root", str(self.fixture_root)]),
                0,
            )
            descriptor = fixture.lock_fixture_root(self.fixture_root)
            os.close(descriptor)

        self.assertEqual(observations, ["dispatched-under-lock"])

    # retain exclusive parents when child cleanup has not proven emptiness
    def test_exclusive_cleanup_skips_slices_after_child_cleanup_failure(self):
        calls = []
        journal = {
            "exclusiveParentSlices": {"contractVersion": "test"},
            "exclusiveResourceV2": True,
            "resources": {},
        }
        slice_module = SimpleNamespace(
            cleanup_slices=lambda *_args: calls.append("slices")
        )

        with (
            patch.object(
                fixture,
                "cleanup_runtime",
                side_effect=lambda *_args: (
                    calls.append("children") or ["api cleanup: still running"]
                ),
            ),
            patch.object(fixture, "exclusive_parent_module", return_value=slice_module),
        ):
            errors = fixture.cleanup_exclusive_runtime(
                journal,
                self.marker,
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )

        self.assertEqual(errors, ["api cleanup: still running"])
        self.assertEqual(calls, ["children"])
        self.assertIn("exclusiveParentSlices", journal)

    # clean owned parents only after child cleanup and persist every helper update
    def test_exclusive_cleanup_orders_children_before_owned_slices(self):
        calls = []
        persisted = []
        journal = {
            "exclusiveParentSlices": {"contractVersion": "test"},
            "exclusiveResourceV2": True,
            "resources": {},
        }
        journal_path = self.base / "journal.json"

        # close one fake slice record through the production persistence callback
        def cleanup_slices(fixture_id, selected, persist, command):
            self.assertEqual(fixture_id, FIXTURE_ID)
            self.assertIs(selected, journal)
            self.assertTrue(callable(command))
            calls.append("slices")
            selected["exclusiveParentSlices"]["state"] = "removed"
            persist()

        # record only snapshots that the controller committed
        def persist(_path, selected):
            self.assertEqual(_path, journal_path)
            persisted.append(json.loads(json.dumps(selected)))

        with (
            patch.object(
                fixture,
                "cleanup_runtime",
                side_effect=lambda *_args: calls.append("children") or [],
            ),
            patch.object(
                fixture,
                "exclusive_parent_module",
                return_value=SimpleNamespace(cleanup_slices=cleanup_slices),
            ),
            patch.object(fixture, "replace_private_json", side_effect=persist),
        ):
            errors = fixture.cleanup_exclusive_runtime(
                journal,
                self.marker,
                journal_path,
                lambda *_args, **_kwargs: result(),
            )

        self.assertEqual(errors, [])
        self.assertEqual(calls, ["children", "slices"])
        self.assertEqual(persisted[-1]["exclusiveParentSlices"]["state"], "removed")

    # clean worker and cassette before the persistent fixture and owned slices
    def test_exclusive_worker_cleanup_uses_closed_dependency_order(self):
        calls = []
        journal = {
            "exclusiveParentSlices": {"contractVersion": "test"},
            "exclusiveResourceV2": True,
            "exclusiveWorkerCurrent": True,
            "resources": {},
        }

        # retain each ephemeral suffix in the order chosen by the controller
        def cleanup_worker(_journal, _marker, suffix, _path, _command):
            calls.append(suffix)

        # retain parent cleanup after every container family has completed
        def cleanup_slices(*_args):
            calls.append("slices")

        with (
            patch.object(fixture, "cleanup_worker_child", side_effect=cleanup_worker),
            patch.object(
                fixture,
                "cleanup_runtime",
                side_effect=lambda *_args: calls.append("fixture") or [],
            ),
            patch.object(
                fixture,
                "exclusive_parent_module",
                return_value=SimpleNamespace(cleanup_slices=cleanup_slices),
            ),
        ):
            errors = fixture.cleanup_exclusive_runtime(
                journal,
                self.marker,
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )

        self.assertEqual(errors, [])
        self.assertEqual(calls, ["worker", "cassette", "fixture", "slices"])

    # persist removing custody before reconciling a crash-time absent worker
    def test_worker_cleanup_persists_removing_before_absence_reconciliation(self):
        container_id = "d" * 64
        name = f"weather-native-{FIXTURE_ID}-worker"
        role = "node-baseline-worker"
        journal = {
            "resources": {
                "worker": {
                    "id": container_id,
                    "imageId": IMAGE_ID,
                    "labels": fixture.fixture_labels(self.marker, role),
                    "name": name,
                    "role": role,
                    "state": "created",
                }
            }
        }
        events = []

        # record both durable transitions around the exact absence lookup
        def persist(_path, selected):
            state = selected["resources"].get("worker", {}).get("state", "removed")
            events.append(("persist", state))

        # return absence for both deterministic name and immutable id
        def matches(filter_value, _command):
            events.append(("lookup", filter_value))
            return []

        with (
            patch.object(
                fixture, "resolve_container_resource", return_value=container_id
            ),
            patch.object(fixture, "replace_private_json", side_effect=persist),
            patch.object(fixture, "worker_container_matches", side_effect=matches),
            patch.object(fixture, "remove_container") as remove_container,
        ):
            fixture.cleanup_worker_child(
                journal,
                self.marker,
                "worker",
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )

        remove_container.assert_not_called()
        self.assertNotIn("worker", journal["resources"])
        self.assertEqual(
            events,
            [
                ("persist", "removing"),
                ("lookup", f"name=^/{name}$"),
                ("lookup", f"id={container_id}"),
                ("persist", "removed"),
            ],
        )

    # resume a persisted removing record and delete only its exact name and id
    def test_worker_cleanup_resumes_and_removes_exact_identity(self):
        container_id = "e" * 64
        name = f"weather-native-{FIXTURE_ID}-worker"
        role = "node-baseline-worker"
        journal = {
            "resources": {
                "worker": {
                    "id": container_id,
                    "imageId": IMAGE_ID,
                    "labels": fixture.fixture_labels(self.marker, role),
                    "name": name,
                    "role": role,
                    "state": "removing",
                }
            }
        }
        lookups = []
        responses = iter(([container_id], [container_id], [], []))

        # expose the same owned object before removal and absence afterwards
        def matches(filter_value, _command):
            lookups.append(filter_value)
            return next(responses)

        with (
            patch.object(fixture, "worker_container_matches", side_effect=matches),
            patch.object(fixture, "remove_container") as remove_container,
            patch.object(fixture, "replace_private_json") as persist,
        ):
            fixture.cleanup_worker_child(
                journal,
                self.marker,
                "worker",
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )

        remove_container.assert_called_once()
        self.assertEqual(
            remove_container.call_args.args[:6],
            (container_id, name, self.marker, IMAGE_ID, role, 0),
        )
        self.assertEqual(
            lookups,
            [
                f"name=^/{name}$",
                f"id={container_id}",
                f"name=^/{name}$",
                f"id={container_id}",
            ],
        )
        self.assertNotIn("worker", journal["resources"])
        persist.assert_called_once()

    # retain custody and skip removal when the exact name resolves to a foreign id
    def test_worker_cleanup_rejects_foreign_name_identity(self):
        container_id = "e" * 64
        foreign_id = "f" * 64
        name = f"weather-native-{FIXTURE_ID}-worker"
        role = "node-baseline-worker"
        resource = {
            "id": container_id,
            "imageId": IMAGE_ID,
            "labels": fixture.fixture_labels(self.marker, role),
            "name": name,
            "role": role,
            "state": "removing",
        }
        journal = {"resources": {"worker": resource}}

        with (
            patch.object(
                fixture,
                "worker_container_matches",
                side_effect=([foreign_id], [container_id]),
            ) as matches,
            patch.object(fixture, "remove_container") as remove_container,
            patch.object(fixture, "replace_private_json") as persist,
            self.assertRaisesRegex(fixture.FixtureError, "identity changed"),
        ):
            fixture.cleanup_worker_child(
                journal,
                self.marker,
                "worker",
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )

        self.assertEqual(
            [call.args[0] for call in matches.call_args_list],
            [f"name=^/{name}$", f"id={container_id}"],
        )
        remove_container.assert_not_called()
        persist.assert_not_called()
        self.assertIs(journal["resources"]["worker"], resource)

    # capture opening without inventing container identities or persisting failures
    def test_exclusive_opening_capture_is_empty_and_failure_is_not_persisted(self):
        source_binding = exclusive_source_binding("opening")
        journal = {
            "exclusiveParentSlices": {
                "contractVersion": "test",
                "lifecycleId": "fixture-exclusive-lifecycle",
                "state": "active",
            },
            "exclusiveResourceV2": True,
            "exclusiveSourceBinding": source_binding,
            "resources": {},
            "state": "starting",
        }
        journal_before = json.loads(json.dumps(journal))
        persisted = []

        # reject the source wave after observing its exact input
        def capture_wave(slice_record, container_records, phase, command):
            self.assertEqual(slice_record, journal["exclusiveParentSlices"])
            self.assertEqual(container_records, {})
            self.assertEqual(phase, "opening")
            self.assertTrue(callable(command))
            raise RuntimeError("injected capture failure")

        with (
            patch.object(
                fixture,
                "exclusive_resources_module",
                return_value=SimpleNamespace(capture_wave=capture_wave),
            ),
            patch.object(fixture, "inspect_container") as inspect_container,
            patch.object(
                fixture,
                "replace_private_json",
                side_effect=lambda *_args: persisted.append(True),
            ),
            self.assertRaisesRegex(fixture.FixtureError, "injected capture failure"),
        ):
            fixture.capture_exclusive_packet(
                journal,
                self.marker,
                "opening",
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )

        inspect_container.assert_not_called()
        self.assertEqual(journal, journal_before)
        self.assertEqual(persisted, [])

    # recapture exact immutable child records and bind one persisted phase digest
    def test_exclusive_ready_capture_reinspects_children_and_persists_digest(self):
        source_binding = exclusive_source_binding("ready")
        source_binding_sha256 = fixture.exclusive_packet_sha256(source_binding)
        journal = {
            "exclusiveParentSlices": {
                "contractVersion": "test",
                "lifecycleId": "fixture-exclusive-lifecycle",
                "state": "active",
            },
            "exclusiveResourceChain": opening_chain(source_binding),
            "exclusiveResourceV2": True,
            "exclusiveSourceBinding": source_binding,
            "resources": {
                "api": {
                    "id": "a" * 64,
                    "imageId": IMAGE_ID,
                    "labels": fixture.fixture_labels(self.marker, "node-baseline-api"),
                    "name": f"weather-native-{FIXTURE_ID}-api",
                    "role": "node-baseline-api",
                    "state": "created",
                },
                "postgres": {
                    "id": "b" * 64,
                    "imageId": IMAGE_ID,
                    "labels": fixture.fixture_labels(
                        self.marker, "node-baseline-postgres"
                    ),
                    "name": f"weather-native-{FIXTURE_ID}-postgres",
                    "role": "node-baseline-postgres",
                    "state": "created",
                },
                "web": {
                    "id": "c" * 64,
                    "imageId": IMAGE_ID,
                    "labels": fixture.fixture_labels(self.marker, "node-baseline-web"),
                    "name": f"weather-native-{FIXTURE_ID}-web",
                    "role": "node-baseline-web",
                    "state": "created",
                },
            },
            "state": "starting",
        }
        wave = exclusive_wave("ready")
        inspected = []
        persisted = []

        # return one fresh immutable Docker record for each journal role
        def inspect_container(identifier, name, marker, image_id, role, command):
            self.assertEqual(marker, self.marker)
            self.assertEqual(image_id, IMAGE_ID)
            self.assertTrue(callable(command))
            inspected.append((identifier, name, role))
            return {"Id": identifier, "Name": f"/{name}", "role": role}

        # retain the source wave arguments and return one raw packet
        def capture_wave(slice_record, container_records, phase, command):
            self.assertEqual(slice_record, journal["exclusiveParentSlices"])
            self.assertEqual(set(container_records), {"api", "postgres", "web"})
            self.assertEqual(phase, "ready")
            self.assertTrue(callable(command))
            return wave

        # retain the persisted metadata rather than raw packet bytes
        def persist(_path, selected):
            persisted.append(json.loads(json.dumps(selected)))

        with (
            patch.object(fixture, "inspect_container", side_effect=inspect_container),
            patch.object(
                fixture,
                "exclusive_resources_module",
                return_value=SimpleNamespace(
                    capture_wave=capture_wave,
                    validate_wave_pair=lambda previous, current: self.assertEqual(
                        (previous, current),
                        (exclusive_wave("opening"), wave),
                    ),
                ),
            ),
            patch.object(fixture, "replace_private_json", side_effect=persist),
        ):
            actual = fixture.capture_exclusive_packet(
                journal,
                self.marker,
                "ready",
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )

        self.assertEqual(actual["packet"]["phase"], "ready")
        self.assertEqual(actual["packet"]["ordinal"], 1)
        self.assertEqual(
            actual["packet"]["previousPacketSha256"],
            opening_chain(source_binding)["lastPacketSha256"],
        )
        self.assertEqual(actual["packet"]["wave"], wave)
        self.assertEqual(actual["packet"]["sourceBindingSha256"], source_binding_sha256)
        self.assertEqual(actual["packet"]["nativeEligible"], False)
        self.assertIsNone(actual["packet"]["officialTarget"])
        self.assertRegex(actual["packetSha256"], r"^[0-9a-f]{64}$")
        expected_digest = fixture.exclusive_packet_sha256(actual["packet"])
        self.assertEqual(actual["packetSha256"], expected_digest)
        self.assertEqual(
            {value[2] for value in inspected},
            {
                "node-baseline-api",
                "node-baseline-postgres",
                "node-baseline-web",
            },
        )
        self.assertEqual(len(persisted), 1)
        chain = persisted[0]["exclusiveResourceChain"]
        self.assertEqual(chain["lastPacket"], actual["packet"])
        self.assertEqual(chain["lastPacketSha256"], actual["packetSha256"])

    # capture worker membership only between its journaled running and removed states
    def test_exclusive_worker_capture_tracks_role_and_attempt_transitions(self):
        source_binding = {
            "producerSourceSha256s": dict(WORKER_PRODUCER_SOURCES),
            "testSource": "worker-transition",
        }
        observed = []

        # build one exact created resource owned by the requested fixture role
        def resource(role, identifier):
            label_role = f"node-baseline-{role}"
            return {
                "id": identifier * 64,
                "imageId": IMAGE_ID,
                "labels": fixture.fixture_labels(self.marker, label_role),
                "name": f"weather-native-{FIXTURE_ID}-{role}",
                "role": label_role,
                "state": "created",
            }

        # return the immutable record after the controller proves its exact identity
        def inspect_container(identifier, name, marker, image_id, role, command):
            self.assertEqual(marker, self.marker)
            self.assertEqual(image_id, IMAGE_ID)
            self.assertTrue(callable(command))
            return {"Id": identifier, "Name": f"/{name}", "role": role}

        # capture the exact phase membership presented to the physical collector
        def capture_wave(_slices, records, phase, _command):
            observed.append((phase, set(records)))
            return exclusive_wave(phase)

        producer = SimpleNamespace(
            capture_wave=capture_wave,
            validate_wave_pair=lambda *_args: None,
        )
        cases = (
            ("worker-running", "ready", 1, "worker-running", {"worker"}),
            ("post-worker", "worker-running", 2, "worker-removed", set()),
        )
        # prove worker presence and absence at the two adjacent capture boundaries
        for phase, prior_phase, prior_ordinal, attempt_state, extra_roles in cases:
            with self.subTest(phase=phase):
                resources = {
                    "postgres": resource("postgres", "a"),
                    "api": resource("api", "b"),
                    "web": resource("web", "c"),
                }
                # retain the worker only while its attempt is observably running
                if phase == "worker-running":
                    resources["worker"] = resource("worker", "d")
                journal = {
                    "exclusiveParentSlices": {
                        "lifecycleId": "fixture-exclusive-lifecycle",
                        "state": "active",
                    },
                    "exclusiveResourceChain": retained_chain(
                        source_binding, prior_phase, prior_ordinal
                    ),
                    "exclusiveResourceV2": True,
                    "exclusiveSourceBinding": source_binding,
                    "exclusiveWorkerCurrent": True,
                    "resources": resources,
                    "state": "running",
                    "workerCurrentAttempt": {"state": attempt_state},
                }
                with (
                    patch.object(
                        fixture, "inspect_container", side_effect=inspect_container
                    ),
                    patch.object(
                        fixture, "exclusive_resources_module", return_value=producer
                    ),
                    patch.object(fixture, "replace_private_json"),
                ):
                    actual = fixture.capture_exclusive_packet(
                        journal,
                        self.marker,
                        phase,
                        self.base / "journal.json",
                        lambda *_args, **_kwargs: result(),
                    )
                self.assertEqual(actual["packet"]["phase"], phase)
                self.assertEqual(actual["packet"]["ordinal"], prior_ordinal + 1)
                self.assertEqual(
                    observed[-1],
                    (phase, {"postgres", "api", "web"} | extra_roles),
                )

    # reject worker-only packet phases when the v2 journal lacks worker admission
    def test_exclusive_capture_rejects_worker_phase_for_non_worker_v2(self):
        source_binding = exclusive_source_binding("non-worker")
        journal = {
            "exclusiveParentSlices": {
                "lifecycleId": "fixture-exclusive-lifecycle",
                "state": "active",
            },
            "exclusiveResourceChain": retained_chain(source_binding, "ready", 1),
            "exclusiveResourceV2": True,
            "exclusiveSourceBinding": source_binding,
            "resources": {},
            "state": "running",
        }
        with (
            patch.object(fixture, "exclusive_resources_module") as producer,
            patch.object(fixture, "inspect_container") as inspect_container,
            self.assertRaisesRegex(fixture.FixtureError, "packet phase differs"),
        ):
            fixture.capture_exclusive_packet(
                journal,
                self.marker,
                "worker-running",
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )
        producer.assert_not_called()
        inspect_container.assert_not_called()

    # reject a worker capture whose one-shot attempt has not entered running state
    def test_exclusive_capture_rejects_worker_attempt_state_drift(self):
        source_binding = {
            "producerSourceSha256s": dict(WORKER_PRODUCER_SOURCES),
            "testSource": "worker-state-drift",
        }
        journal = {
            "exclusiveParentSlices": {
                "lifecycleId": "fixture-exclusive-lifecycle",
                "state": "active",
            },
            "exclusiveResourceChain": retained_chain(source_binding, "ready", 1),
            "exclusiveResourceV2": True,
            "exclusiveSourceBinding": source_binding,
            "exclusiveWorkerCurrent": True,
            "resources": {},
            "state": "running",
            "workerCurrentAttempt": {"state": "worker-starting"},
        }
        with (
            patch.object(fixture, "exclusive_resources_module") as producer,
            patch.object(fixture, "inspect_container") as inspect_container,
            self.assertRaisesRegex(
                fixture.FixtureError, "worker resource phase differs"
            ),
        ):
            fixture.capture_exclusive_packet(
                journal,
                self.marker,
                "worker-running",
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )
        producer.assert_not_called()
        inspect_container.assert_not_called()

    # reject ready capture before an opening packet without touching the producer
    def test_exclusive_capture_rejects_out_of_order_phase_before_source_access(self):
        journal = {
            "exclusiveParentSlices": {
                "contractVersion": "test",
                "lifecycleId": "fixture-exclusive-lifecycle",
                "state": "active",
            },
            "exclusiveResourceV2": True,
            "exclusiveSourceBinding": exclusive_source_binding("out-of-order"),
            "resources": {},
            "state": "starting",
        }
        with (
            patch.object(fixture, "exclusive_resources_module") as producer,
            self.assertRaisesRegex(fixture.FixtureError, "phase differs"),
        ):
            fixture.capture_exclusive_packet(
                journal,
                self.marker,
                "ready",
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )
        producer.assert_not_called()

    # reject source identity drift before container inspection or packet persistence
    def test_exclusive_capture_rejects_source_binding_digest_drift(self):
        original_source = exclusive_source_binding("baseline")
        journal = {
            "exclusiveParentSlices": {
                "contractVersion": "test",
                "lifecycleId": "fixture-exclusive-lifecycle",
                "state": "active",
            },
            "exclusiveResourceChain": opening_chain(original_source),
            "exclusiveResourceV2": True,
            "exclusiveSourceBinding": exclusive_source_binding("changed"),
            "resources": {},
            "state": "starting",
        }
        journal_before = json.loads(json.dumps(journal))
        with (
            patch.object(fixture, "exclusive_resources_module") as producer,
            patch.object(fixture, "replace_private_json") as persist,
            patch.object(fixture, "inspect_container") as inspect_container,
            self.assertRaisesRegex(fixture.FixtureError, "source binding changed"),
        ):
            fixture.capture_exclusive_packet(
                journal,
                self.marker,
                "ready",
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )
        producer.assert_not_called()
        persist.assert_not_called()
        inspect_container.assert_not_called()
        self.assertEqual(journal, journal_before)

    # reject every retained packet identity field before deriving the next ordinal
    def test_exclusive_prior_packet_rejects_digest_phase_and_ordinal_drift(self):
        source_binding = exclusive_source_binding("chain")
        source_digest = fixture.exclusive_packet_sha256(source_binding)
        valid = opening_chain(source_binding)
        cases = {}
        digest_drift = json.loads(json.dumps(valid))
        digest_drift["lastPacketSha256"] = "0" * 64
        cases["digest"] = digest_drift
        packet_phase_drift = json.loads(json.dumps(valid))
        packet_phase_drift["lastPacket"]["phase"] = "ready"
        packet_phase_drift["lastPacketSha256"] = fixture.exclusive_packet_sha256(
            packet_phase_drift["lastPacket"]
        )
        cases["packet-wave-phase"] = packet_phase_drift
        ordinal_drift = json.loads(json.dumps(valid))
        ordinal_drift["lastPacket"]["ordinal"] = 1
        ordinal_drift["lastPacketSha256"] = fixture.exclusive_packet_sha256(
            ordinal_drift["lastPacket"]
        )
        cases["ordinal"] = ordinal_drift
        predecessor_drift = json.loads(json.dumps(valid))
        predecessor_drift["lastPacket"]["previousPacketSha256"] = "f" * 64
        predecessor_drift["lastPacketSha256"] = fixture.exclusive_packet_sha256(
            predecessor_drift["lastPacket"]
        )
        cases["opening-predecessor"] = predecessor_drift

        # prove each independently canonicalized mutation remains inadmissible
        for name, chain in cases.items():
            with self.subTest(name=name), self.assertRaises(fixture.FixtureError):
                fixture.validate_exclusive_packet_chain(
                    chain,
                    FIXTURE_ID,
                    "fixture-exclusive-lifecycle",
                    source_digest,
                )

    # construct exact retained envelopes with a linked predecessor at each ordinal
    def ordinary_resource_transcript(self, binding):
        packets = []
        # retain two workload samples between the fixed lifecycle boundaries
        for ordinal, phase in enumerate(
            ("opening", "ready", "workload", "workload", "terminal")
        ):
            chain = retained_chain(binding, phase, ordinal)
            packet = chain["lastPacket"]
            packet["previousPacketSha256"] = (
                packets[-1]["packetSha256"] if packets else None
            )
            packets.append(
                {
                    "packet": packet,
                    "packetSha256": fixture.exclusive_packet_sha256(packet),
                }
            )
        return packets

    # build one exact raw ordinary lifecycle with separately retained output digests
    def exclusive_http_raw_fixture(self, source_binding=None):
        lifecycle_id = f"{FIXTURE_ID}:{'e' * 32}"
        # retain the existing closed source fixture when no override is supplied
        if source_binding is None:
            source_binding = {
                "candidateCatalogSha256": "1" * 64,
                "captureEpochSha256": "2" * 64,
                "currentReleaseStateSha256": "3" * 64,
                "deploymentEnvironmentSha256": "4" * 64,
                "markerSha256": "5" * 64,
                "postgresImage": f"postgres@sha256:{'6' * 64}",
                "postgresImageId": f"sha256:{'7' * 64}",
                "producerSourceSha256s": dict(PRODUCER_SOURCES),
                "release": "2026.11.28-test",
                "restoreHandoffSha256": "8" * 64,
                "serverImage": f"weather-server@sha256:{'9' * 64}",
                "serverImageId": f"sha256:{'a' * 64}",
                "webImage": f"weather-web@sha256:{'b' * 64}",
                "webImageId": f"sha256:{'c' * 64}",
            }
        packets = self.ordinary_resource_transcript(source_binding)
        slice_sha256 = "d" * 64
        # bind every retained raw wave to one exact active parent record
        for index, item in enumerate(packets):
            item["packet"]["lifecycleId"] = lifecycle_id
            item["packet"]["wave"]["lifecycleId"] = lifecycle_id
            item["packet"]["wave"]["sliceRecordSha256"] = slice_sha256
            item["packet"]["wave"]["closed"] = {
                "utc": f"2026-11-28T00:00:0{index}.500000+00:00"
            }
            item["packetSha256"] = fixture.exclusive_packet_sha256(item["packet"])
        # repair predecessor links after adding the raw parent identity
        for index in range(1, len(packets)):
            packets[index]["packet"]["previousPacketSha256"] = packets[index - 1][
                "packetSha256"
            ]
            packets[index]["packetSha256"] = fixture.exclusive_packet_sha256(
                packets[index]["packet"]
            )
        parent_admission = {"contractVersion": "parent/v1", "state": "active"}
        parent_cleanup = {"contractVersion": "parent/v1", "state": "removed"}
        start = {key: f"{key}-fixture" for key in fixture.EXCLUSIVE_HTTP_START_KEYS}
        start.update(
            {
                "contractVersion": fixture.SESSION_KIND,
                "fixtureId": FIXTURE_ID,
                "profile": fixture.PROFILE_API_WEB,
                "hostLoopbackPublicationVerified": False,
                "maintenanceListenerConfigured": False,
                "migrationExecuted": False,
                "startedAt": "2026-11-28T00:00:01Z",
                "webMapProviderAvailable": False,
                "webMapProviderStatus": "unavailable-no-credentials-or-egress",
                "webOrdinaryPagePrefetched": False,
                "webProductionMountsUsed": False,
                "webReadinessPaths": ["/api/v1/health"],
                "workerExecuted": False,
            }
        )
        # mirror every installed source field exposed by the handoff
        for field in fixture.EXCLUSIVE_HTTP_SOURCE_OUTER_FIELDS:
            start[field] = source_binding[field]
        start["exclusiveResourceV2"] = {
            "lifecycleId": lifecycle_id,
            "nativeEligible": False,
            "officialTarget": None,
            "packets": packets[:2],
            "parentAdmission": parent_admission,
            "sourceBinding": source_binding,
            "workerIncluded": False,
        }
        stop = {
            "contractVersion": fixture.SESSION_KIND,
            "exclusiveResourceV2": {
                "captureError": None,
                "nativeEligible": False,
                "officialTarget": None,
                "parentCleanup": parent_cleanup,
                "terminalPacket": packets[-1],
                "workerIncluded": False,
            },
            "fixtureId": FIXTURE_ID,
            "status": "stopped",
            "stoppedAt": "2026-11-28T00:00:05Z",
        }
        documents = [start, packets[2], packets[3], stop]
        raw_outputs = [
            (
                json.dumps(document, sort_keys=True, indent=2)
                if index < len(documents) - 1
                else json.dumps(document, sort_keys=True)
            ).encode()
            + b"\n"
            for index, document in enumerate(documents)
        ]
        return {
            "digests": [hashlib.sha256(raw).hexdigest() for raw in raw_outputs],
            "documents": documents,
            "lifecycleId": lifecycle_id,
            "parentAdmission": parent_admission,
            "parentCleanup": parent_cleanup,
            "packets": packets,
            "rawOutputs": raw_outputs,
            "sliceSha256": slice_sha256,
            "sourceBinding": source_binding,
        }

    # build one live locked opening-to-ready fixture for prestart projection
    def exclusive_http_prestart_fixture(self):
        self.mountpoint.chmod(0o700)
        self.volume_root.chmod(0o700)
        marker_raw = (
            json.dumps(self.marker, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()
        marker_path = self.fixture_root / fixture.MARKER_NAME
        marker_path.write_bytes(marker_raw)
        marker_path.chmod(0o600)
        source_binding = {
            "candidateCatalogSha256": "1" * 64,
            "captureEpochSha256": "2" * 64,
            "currentReleaseStateSha256": "3" * 64,
            "deploymentEnvironmentSha256": "4" * 64,
            "markerSha256": hashlib.sha256(marker_raw).hexdigest(),
            "postgresImage": f"postgres@sha256:{'6' * 64}",
            "postgresImageId": f"sha256:{'7' * 64}",
            "producerSourceSha256s": dict(PRODUCER_SOURCES),
            "release": "2026.11.28-test",
            "restoreHandoffSha256": "8" * 64,
            "serverImage": f"weather-server@sha256:{'9' * 64}",
            "serverImageId": f"sha256:{'a' * 64}",
            "webImage": f"weather-web@sha256:{'b' * 64}",
            "webImageId": f"sha256:{'c' * 64}",
        }
        retained = self.exclusive_http_raw_fixture(source_binding)
        start = retained["documents"][0]
        start.update(
            {
                "apiContainerId": "a" * 64,
                "apiContainerName": f"weather-native-{FIXTURE_ID}-api",
                "apiInternalIPv4": "172.28.0.3",
                "apiInternalNetworkEndpointId": "1" * 64,
                "apiInternalPort": 3001,
                "apiInternalSubnet": "172.28.0.0/24",
                "fixtureRoot": str(self.fixture_root),
                "networkId": "2" * 64,
                "networkName": f"weather-native-benchmark-{FIXTURE_ID}-node-api",
                "postgresContainerId": "b" * 64,
                "postgresContainerName": f"weather-native-{FIXTURE_ID}-postgres",
                "startedAt": "2026-11-28T00:00:02Z",
                "webContainerId": "c" * 64,
                "webContainerName": f"weather-native-{FIXTURE_ID}-web",
                "webInternalIPv4": "172.28.0.4",
                "webInternalNetworkEndpointId": "3" * 64,
                "webInternalPort": 3000,
                "webInternalSubnet": "172.28.0.0/24",
            }
        )
        parent = retained["parentAdmission"]
        parent.update(
            {
                "cgroupMount": {"device": "42"},
                "fixtureId": FIXTURE_ID,
                "lifecycleId": retained["lifecycleId"],
            }
        )
        packets = start["exclusiveResourceV2"]["packets"]
        slice_sha256 = retained["sliceSha256"]
        bindings = {}
        role_ids = {"api": "a" * 64, "postgres": "b" * 64, "web": "c" * 64}
        # retain exact physical binding identities for all three persistent roles
        for index, role in enumerate(("api", "postgres", "web"), start=1):
            bindings[role] = {
                "containerId": role_ids[role],
                "parentRole": "database" if role == "postgres" else "application",
                "pid": 1000 + index,
                "processStartTicks": str(2000 + index),
                "scopePath": f"/sys/fs/cgroup/{role}",
            }
        packets[0]["packet"]["wave"].update(
            {
                "closed": {"utc": "2026-11-28T00:00:00.500000+00:00"},
                "containers": {},
                "sliceRecordSha256": slice_sha256,
            }
        )
        packets[1]["packet"]["wave"].update(
            {
                "closed": {"utc": "2026-11-28T00:00:01.900000+00:00"},
                "containers": bindings,
                "opened": {"utc": "2026-11-28T00:00:01.800000+00:00"},
                "sliceRecordSha256": slice_sha256,
            }
        )
        packets[0]["packetSha256"] = fixture.exclusive_packet_sha256(
            packets[0]["packet"]
        )
        packets[1]["packet"]["previousPacketSha256"] = packets[0]["packetSha256"]
        packets[1]["packetSha256"] = fixture.exclusive_packet_sha256(
            packets[1]["packet"]
        )
        raw_start = (json.dumps(start, sort_keys=True, indent=2) + "\n").encode()
        raw_sha256 = hashlib.sha256(raw_start).hexdigest()
        runtime_base = self.base / "run"
        runtime_root = runtime_base / f"weather-native-benchmark-{FIXTURE_ID}"
        session = runtime_root / fixture.SESSION_DIRECTORY_NAME
        session.mkdir(parents=True, mode=0o700, exist_ok=True)
        runtime_base.chmod(0o700)
        runtime_root.chmod(0o700)
        session.chmod(0o700)
        handoff_path = session / fixture.HANDOFF_NAME
        handoff_path.write_bytes(raw_start)
        handoff_path.chmod(0o600)
        resources = {}
        # retain exact current journal ownership for every disposable container
        for role, container_id, image_id in (
            ("api", "a" * 64, source_binding["serverImageId"]),
            ("postgres", "b" * 64, source_binding["postgresImageId"]),
            ("web", "c" * 64, source_binding["webImageId"]),
        ):
            label_role = f"node-baseline-{role}"
            resources[role] = {
                "id": container_id,
                "imageId": image_id,
                "labels": fixture.fixture_labels(self.marker, label_role),
                "name": f"weather-native-{FIXTURE_ID}-{role}",
                "role": label_role,
                "state": "created",
            }
        resources["network"] = {
            "id": start["networkId"],
            "labels": fixture.fixture_labels(self.marker, "node-baseline-network"),
            "name": start["networkName"],
            "role": "node-baseline-network",
            "state": "created",
        }
        journal = {
            "contractVersion": fixture.SESSION_KIND,
            "exclusiveParentSlices": parent,
            "exclusiveResourceChain": {
                "lastPacket": packets[1]["packet"],
                "lastPacketSha256": packets[1]["packetSha256"],
            },
            "exclusiveResourceV2": True,
            "exclusiveSourceBinding": source_binding,
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.fixture_root),
            "profile": fixture.PROFILE_API_WEB,
            "resources": resources,
            "state": "running",
        }
        journal_path = session / fixture.JOURNAL_NAME
        journal_path.write_text(json.dumps(journal, sort_keys=True, indent=2) + "\n")
        journal_path.chmod(0o600)
        started = {
            "api": "2026-11-28T00:00:01.000000000Z",
            "postgres": "2026-11-28T00:00:00.900000000Z",
            "web": "2026-11-28T00:00:01.200000000Z",
        }
        records = {}
        # build only the Docker fields consumed by immutable ownership validation
        for role in ("api", "postgres", "web"):
            resource = resources[role]
            records[role] = {
                "Config": {"Labels": resource["labels"]},
                "Id": resource["id"],
                "Image": resource["imageId"],
                "Name": f"/{resource['name']}",
                "State": {
                    "Pid": bindings[role]["pid"],
                    "Running": True,
                    "StartedAt": started[role],
                },
            }
        records["api"]["NetworkSettings"] = {
            "Networks": {
                start["networkName"]: {
                    "Aliases": ["api"],
                    "EndpointID": start["apiInternalNetworkEndpointId"],
                    "IPAddress": start["apiInternalIPv4"],
                    "IPPrefixLen": 24,
                    "NetworkID": start["networkId"],
                }
            }
        }
        records["web"]["NetworkSettings"] = {
            "Networks": {
                start["networkName"]: {
                    "Aliases": [],
                    "EndpointID": start["webInternalNetworkEndpointId"],
                    "IPAddress": start["webInternalIPv4"],
                    "IPPrefixLen": 24,
                    "NetworkID": start["networkId"],
                }
            }
        }
        network_record = {
            "Containers": {
                start["apiContainerId"]: {
                    "IPv4Address": f"{start['apiInternalIPv4']}/24",
                    "Name": start["apiContainerName"],
                },
                start["postgresContainerId"]: {
                    "IPv4Address": "172.28.0.2/24",
                    "Name": start["postgresContainerName"],
                },
                start["webContainerId"]: {
                    "IPv4Address": f"{start['webInternalIPv4']}/24",
                    "Name": start["webContainerName"],
                },
            },
            "Driver": "bridge",
            "IPAM": {"Config": [{"Subnet": "172.28.0.0/24"}]},
            "Id": start["networkId"],
            "Internal": True,
            "Labels": resources["network"]["labels"],
            "Name": start["networkName"],
            "Scope": "local",
        }
        retained.update(
            {
                "bindings": bindings,
                "currentWave": {
                    "closed": {"utc": "2026-11-28T00:00:02.200000+00:00"},
                    "containers": bindings,
                    "opened": {"utc": "2026-11-28T00:00:02.100000+00:00"},
                    "phase": "workload",
                    "sliceRecordSha256": slice_sha256,
                },
                "journal": journal,
                "rawStart": raw_start,
                "rawStartSha256": raw_sha256,
                "records": records,
                "networkRecord": network_record,
                "runtimeBase": runtime_base,
                "sourceBinding": source_binding,
            }
        )
        return retained

    # execute one prestart projection through read-only local seams
    def project_exclusive_http_prestart(self, retained):
        calls = []

        # hash active-parent and auxiliary-wave identities independently
        def canonical_sha256(value):
            calls.append(("canonical", value))
            return (
                retained["sliceSha256"]
                if isinstance(value, dict) and value.get("state") == "active"
                else fixture.exclusive_packet_sha256(value)
            )

        # capture one current read-only workload-shaped physical observation
        def capture_wave(active, records, phase, command):
            del records, command
            calls.append(("capture", active, phase))
            self.assertEqual(phase, "workload")
            return retained["currentWave"]

        # surface staged full-topology validation failures at current continuity
        def validate_wave_pair(previous, current):
            calls.append(("waves", previous["phase"], current["phase"]))
            if current["phase"] == "workload" and retained.get("topologyDrift"):
                raise RuntimeError(retained["topologyDrift"])

        producer = SimpleNamespace(
            canonical_sha256=canonical_sha256,
            capture_wave=capture_wave,
            validate_slice_record=lambda active: (
                calls.append(("slice", active)),
                active,
            )[-1],
            validate_wave_pair=validate_wave_pair,
        )
        original_require_path = fixture.require_path
        container_inspections = 0
        network_inspections = 0

        # preserve all path checks except the production root ownership identity
        def current_owner_path(path, description, kind, owner=None, mode=None):
            del owner
            return original_require_path(
                path,
                description,
                kind,
                owner=(os.getuid(), os.getgid()),
                mode=mode,
            )

        # expose only exact immutable container inspection records
        def command(argv, **_kwargs):
            nonlocal container_inspections, network_inspections
            # serve only read-only container and network inspections
            if argv[:3] == [fixture.DOCKER, "container", "inspect"]:
                container_inspections += 1
                container_id = argv[3]
                source = (
                    retained.get("laterRecords", retained["records"])
                    if container_inspections > 3
                    else retained["records"]
                )
                record = next(
                    value for value in source.values() if value["Id"] == container_id
                )
                return docker_record(record)
            self.assertEqual(argv, [fixture.DOCKER, "network", "inspect", "2" * 64])
            network_inspections += 1
            source = (
                retained.get("laterNetworkRecord", retained["networkRecord"])
                if network_inspections > 1
                else retained["networkRecord"]
            )
            return docker_record(source)

        with (
            patch.object(fixture, "require_path", side_effect=current_owner_path),
            patch.object(
                fixture,
                "exclusive_source_bundle",
                return_value=retained.get(
                    "stagedSources", retained["sourceBinding"]["producerSourceSha256s"]
                ),
            ),
            patch.object(fixture, "exclusive_resources_module", return_value=producer),
            patch.object(fixture, "write_private_json") as write_private,
            patch.object(fixture, "replace_private_json") as replace_private,
            patch.object(fixture, "probe_internal_api_from_host") as fetch_probe,
        ):
            try:
                return (
                    fixture.validate_exclusive_http_prestart_raw(
                        retained["rawStart"],
                        retained["rawStartSha256"],
                        FIXTURE_ID,
                        retained["lifecycleId"],
                        retained["sourceBinding"],
                        retained.get(
                            "attemptId",
                            "planned-functional-v4-r2:run-slot-01:1121:"
                            "edge.viewer-context:application-cache-cold",
                        ),
                        retained.get("stratum", "application-cache-cold"),
                        "f" * 64,
                        command=command,
                        fixture_base=self.base,
                        runtime_base=retained["runtimeBase"],
                    ),
                    calls,
                )
            finally:
                write_private.assert_not_called()
                replace_private.assert_not_called()
                fetch_probe.assert_not_called()

    # project exact current physical identity without granting promotion
    def test_exclusive_http_prestart_raw_projects_live_nonpromotable_identity(self):
        retained = self.exclusive_http_prestart_fixture()
        before = {
            path: path.read_bytes()
            for path in (
                retained["runtimeBase"]
                / f"weather-native-benchmark-{FIXTURE_ID}"
                / fixture.SESSION_DIRECTORY_NAME
            ).iterdir()
        }
        actual, calls = self.project_exclusive_http_prestart(retained)
        proof = actual["prestartProof"]
        self.assertEqual(
            set(proof),
            {
                "attemptId",
                "cleanupIdentitySha256",
                "completedAt",
                "contractVersion",
                "fixtureId",
                "openingPacketSha256",
                "processIdentitySha256",
                "profile",
                "rawStartSha256",
                "readyPacketSha256",
                "sliceRecordSha256",
                "sourceBindingSha256",
                "sourceReceiptSha256",
                "stratum",
                "webOrdinaryPagePrefetched",
                "webProductionMountsUsed",
                "webReadinessPaths",
            },
        )
        self.assertEqual(
            actual["contractVersion"], fixture.EXCLUSIVE_HTTP_PRESTART_RAW_VERSION
        )
        self.assertEqual(
            proof["contractVersion"], fixture.EXCLUSIVE_PRESTART_PROOF_VERSION
        )
        self.assertEqual(proof["completedAt"], "2026-11-28T00:00:00.500Z")
        self.assertEqual(actual["api"]["startedAt"], "2026-11-28T00:00:01.000Z")
        self.assertEqual(actual["api"]["readyAt"], "2026-11-28T00:00:01.900Z")
        self.assertEqual(actual["api"]["bridgeIpv4"], "172.28.0.4")
        self.assertEqual(actual["api"]["port"], 3000)
        self.assertIs(actual["authority"]["nativeEligible"], False)
        self.assertIs(actual["authority"]["promotable"], False)
        self.assertEqual(
            proof["processIdentitySha256"], actual["api"]["processIdentitySha256"]
        )
        self.assertEqual(proof["rawStartSha256"], retained["rawStartSha256"])
        self.assertNotEqual(proof["processIdentitySha256"], proof["rawStartSha256"])
        self.assertEqual(
            [call[0] for call in calls],
            ["slice", "canonical", "waves", "capture", "waves", "canonical"],
        )
        self.assertEqual(
            actual["prestartObservation"]["contractVersion"],
            fixture.EXCLUSIVE_PRESTART_OBSERVATION_VERSION,
        )
        after = {
            path: path.read_bytes()
            for path in (
                retained["runtimeBase"]
                / f"weather-native-benchmark-{FIXTURE_ID}"
                / fixture.SESSION_DIRECTORY_NAME
            ).iterdir()
        }
        self.assertEqual(after, before)

    # select the current API endpoint for an exact process-pool source attempt
    def test_exclusive_http_prestart_raw_projects_process_pool_api_endpoint(self):
        retained = self.exclusive_http_prestart_fixture()
        retained["attemptId"] = (
            "planned-functional-v4-r2:run-slot-01:1133:api.current:process-pool-cold"
        )
        retained["stratum"] = "process-pool-cold"
        actual, _calls = self.project_exclusive_http_prestart(retained)
        self.assertEqual(actual["api"]["bridgeIpv4"], "172.28.0.3")
        self.assertEqual(actual["api"]["port"], 3001)
        self.assertEqual(actual["prestartProof"]["stratum"], "process-pool-cold")

    # stop on fixture-root contention before marker session or Docker inspection
    def test_exclusive_http_prestart_root_contention_precedes_live_inspection(self):
        retained = self.exclusive_http_prestart_fixture()
        with (
            patch.object(
                fixture,
                "lock_fixture_root",
                side_effect=fixture.FixtureError("fixture root is busy"),
            ),
            patch.object(fixture, "validate_marker") as marker,
            patch.object(fixture, "lock_runtime_session") as session,
            patch.object(fixture, "exclusive_source_bundle") as source,
            patch.object(fixture, "exclusive_container_records") as containers,
            patch.object(fixture, "inspect_network") as network,
            patch.object(fixture, "write_private_json") as write_private,
            patch.object(fixture, "replace_private_json") as replace_private,
            patch.object(fixture, "probe_internal_api_from_host") as fetch_probe,
            self.assertRaisesRegex(fixture.FixtureError, "fixture root is busy"),
        ):
            fixture.validate_exclusive_http_prestart_raw(
                retained["rawStart"],
                retained["rawStartSha256"],
                FIXTURE_ID,
                retained["lifecycleId"],
                retained["sourceBinding"],
                "planned-functional-v4-r2:run-slot-01:1121:"
                "edge.viewer-context:application-cache-cold",
                "application-cache-cold",
                "f" * 64,
                command=lambda *_args, **_kwargs: self.fail(
                    "must not inspect Docker while fixture root is contended"
                ),
                fixture_base=self.base,
                runtime_base=retained["runtimeBase"],
            )
        marker.assert_not_called()
        session.assert_not_called()
        source.assert_not_called()
        containers.assert_not_called()
        network.assert_not_called()
        write_private.assert_not_called()
        replace_private.assert_not_called()
        fetch_probe.assert_not_called()

    # match the JS client's exact private IPv4 tunnel boundary
    def test_exclusive_http_prestart_private_bridge_excludes_ipv6_and_public_ipv4(self):
        self.assertTrue(
            fixture._exclusive_private_bridge_ipv4(
                fixture.ipaddress.ip_address("10.0.0.1")
            )
        )
        self.assertTrue(
            fixture._exclusive_private_bridge_ipv4(
                fixture.ipaddress.ip_address("172.31.255.254")
            )
        )
        self.assertTrue(
            fixture._exclusive_private_bridge_ipv4(
                fixture.ipaddress.ip_address("192.168.1.1")
            )
        )
        self.assertFalse(
            fixture._exclusive_private_bridge_ipv4(
                fixture.ipaddress.ip_address("172.32.0.1")
            )
        )
        self.assertFalse(
            fixture._exclusive_private_bridge_ipv4(
                fixture.ipaddress.ip_address("8.8.8.8")
            )
        )
        self.assertFalse(
            fixture._exclusive_private_bridge_ipv4(
                fixture.ipaddress.ip_address("fd00::1")
            )
        )

    # reject drift at every retained live prestart custody boundary
    def test_exclusive_http_prestart_raw_rejects_live_custody_drift(self):
        labels = (
            "live handoff",
            "live journal",
            "staged source",
            "packet",
            "chronology",
            "identity",
            "extra application child",
            "direct parent pid",
            "boot drift",
            "container drift",
            "network drift",
        )
        # build and reject each drift against a fresh current handoff and journal
        for label in labels:
            retained = self.exclusive_http_prestart_fixture()
            session = (
                retained["runtimeBase"]
                / f"weather-native-benchmark-{FIXTURE_ID}"
                / fixture.SESSION_DIRECTORY_NAME
            )
            # alter only the selected independent custody boundary
            if label == "live handoff":
                (session / fixture.HANDOFF_NAME).write_bytes(
                    retained["rawStart"] + b" "
                )
            elif label == "live journal":
                journal_path = session / fixture.JOURNAL_NAME
                changed = json.loads(journal_path.read_text())
                changed["state"] = "workload"
                journal_path.write_text(
                    json.dumps(changed, sort_keys=True, indent=2) + "\n"
                )
            elif label == "staged source":
                retained["stagedSources"] = {
                    **retained["sourceBinding"]["producerSourceSha256s"],
                    "native-benchmark-node-api.py": "0" * 64,
                }
            elif label == "packet":
                packet_start = json.loads(retained["rawStart"])
                packet_start["exclusiveResourceV2"]["packets"][1]["packet"][
                    "previousPacketSha256"
                ] = "0" * 64
                retained["rawStart"] = (
                    json.dumps(packet_start, sort_keys=True, indent=2) + "\n"
                ).encode()
                retained["rawStartSha256"] = hashlib.sha256(
                    retained["rawStart"]
                ).hexdigest()
                (session / fixture.HANDOFF_NAME).write_bytes(retained["rawStart"])
            elif label == "chronology":
                retained["records"]["api"]["State"]["StartedAt"] = (
                    "2026-11-28T00:00:00.100000000Z"
                )
            elif label == "identity":
                retained["currentWave"]["containers"] = {
                    **retained["bindings"],
                    "api": {**retained["bindings"]["api"], "pid": 9999},
                }
            elif label in {
                "extra application child",
                "direct parent pid",
                "boot drift",
            }:
                retained["topologyDrift"] = label
            elif label == "container drift":
                retained["laterRecords"] = json.loads(json.dumps(retained["records"]))
                retained["laterRecords"]["api"]["State"]["Pid"] = 9999
            elif label == "network drift":
                retained["laterNetworkRecord"] = json.loads(
                    json.dumps(retained["networkRecord"])
                )
                retained["laterNetworkRecord"]["Containers"][
                    retained["documents"][0]["webContainerId"]
                ]["IPv4Address"] = "172.28.0.99/24"
            with self.subTest(label=label), self.assertRaises(fixture.FixtureError):
                self.project_exclusive_http_prestart(retained)

    # validate independently retained raw start sample and stop bytes end to end
    def test_exclusive_http_raw_outputs_bind_complete_nonpromotable_lifecycle(self):
        retained = self.exclusive_http_raw_fixture()
        expected_start_keys = {
            "activeEnvironmentTarget",
            "apiContainerId",
            "apiContainerName",
            "apiInternalHostHealth",
            "apiInternalIPv4",
            "apiInternalNetworkEndpointId",
            "apiInternalOrigin",
            "apiInternalPort",
            "apiInternalSubnet",
            "candidateCatalogSha256",
            "captureEpochSha256",
            "contractVersion",
            "currentReleaseStateSha256",
            "deploymentEnvironmentSha256",
            "deploymentRoot",
            "exclusiveResourceV2",
            "fixtureId",
            "fixtureRoot",
            "hostLoopbackOrigin",
            "hostLoopbackPublicationVerified",
            "maintenanceListenerConfigured",
            "migrationExecuted",
            "networkId",
            "networkName",
            "postgresContainerId",
            "postgresContainerName",
            "postgresImage",
            "postgresImageId",
            "profile",
            "release",
            "restoreHandoffSha256",
            "serverImage",
            "serverImageId",
            "startedAt",
            "volumeDevice",
            "volumeName",
            "webContainerId",
            "webContainerName",
            "webImage",
            "webImageId",
            "webInternalHostHealth",
            "webInternalIPv4",
            "webInternalNetworkEndpointId",
            "webInternalOrigin",
            "webInternalPort",
            "webInternalSubnet",
            "webMapProviderAvailable",
            "webMapProviderStatus",
            "webOrdinaryPagePrefetched",
            "webProductionMountsUsed",
            "webReadinessPaths",
            "workerExecuted",
        }
        self.assertEqual(set(retained["documents"][0]), expected_start_keys)
        self.assertEqual(fixture.EXCLUSIVE_HTTP_START_KEYS, expected_start_keys)
        reduced = {"authority": {"nativeEligible": False, "promotable": False}}
        calls = []
        producer = SimpleNamespace(
            canonical_sha256=lambda active: (
                calls.append(("canonical", active)),
                retained["sliceSha256"],
            )[-1],
            validate_removed_slice_record=lambda active, removed: (
                calls.append(("cleanup", active, removed)),
                active,
            )[-1],
            validate_wave_sequence=lambda opening, ready, terminal, *, workload_waves: (
                calls.append(
                    (
                        "waves",
                        [
                            opening["phase"],
                            ready["phase"],
                            *(wave["phase"] for wave in workload_waves),
                            terminal["phase"],
                        ],
                    )
                ),
                reduced,
            )[-1],
        )
        with (
            patch.object(
                fixture,
                "validate_exclusive_source_bundle",
                return_value=PRODUCER_SOURCES,
            ),
            patch.object(fixture, "exclusive_resources_module", return_value=producer),
        ):
            actual = fixture.validate_exclusive_http_raw_outputs(
                retained["rawOutputs"],
                retained["digests"],
                FIXTURE_ID,
                retained["lifecycleId"],
                retained["sourceBinding"],
            )
        self.assertEqual(
            set(actual),
            {
                "contractVersion",
                "fixtureId",
                "lifecycleId",
                "nativeEligible",
                "officialTarget",
                "rawOutputSha256s",
                "resourceSequence",
                "sourceBindingSha256",
            },
        )
        self.assertEqual(
            actual["contractVersion"], fixture.EXCLUSIVE_HTTP_RAW_CUSTODY_VERSION
        )
        self.assertFalse(actual["nativeEligible"])
        self.assertIsNone(actual["officialTarget"])
        self.assertIs(actual["resourceSequence"], reduced)
        self.assertEqual(actual["rawOutputSha256s"], retained["digests"])
        self.assertEqual(
            calls,
            [
                (
                    "cleanup",
                    retained["parentAdmission"],
                    retained["parentCleanup"],
                ),
                ("canonical", retained["parentAdmission"]),
                ("waves", ["opening", "ready", "workload", "workload", "terminal"]),
            ],
        )

    # reject forged bytes even when every internal packet digest is recomputed
    def test_exclusive_http_raw_outputs_require_independent_output_digests(self):
        retained = self.exclusive_http_raw_fixture()
        forged = json.loads(retained["rawOutputs"][1])
        forged["packet"]["wave"]["phase"] = "forged-workload"
        forged["packetSha256"] = fixture.exclusive_packet_sha256(forged["packet"])
        raw_outputs = list(retained["rawOutputs"])
        raw_outputs[1] = (json.dumps(forged, sort_keys=True, indent=2) + "\n").encode()
        with self.assertRaisesRegex(fixture.FixtureError, "identity differs"):
            fixture.validate_exclusive_http_raw_outputs(
                raw_outputs,
                retained["digests"],
                FIXTURE_ID,
                retained["lifecycleId"],
                retained["sourceBinding"],
            )

    # reject alternate JSON bytes partial cleanup worker profiles and source drift
    def test_exclusive_http_raw_outputs_reject_invalid_custody_boundaries(self):
        retained = self.exclusive_http_raw_fixture()
        cases = {}
        invalid_encoding = list(retained["rawOutputs"])
        invalid_encoding[1] = invalid_encoding[1].replace(b"\n", b"\r\n")
        cases["encoding"] = (invalid_encoding, None, "encoding differs")
        duplicate_member = b'{"a": 1, "a": 1}\n'
        duplicate = list(retained["rawOutputs"])
        duplicate[1] = duplicate_member
        cases["duplicate-member"] = (duplicate, None, "duplicate JSON members")
        nonfinite = b'{\n  "a": 1e400\n}\n'
        nonfinite_outputs = list(retained["rawOutputs"])
        nonfinite_outputs[1] = nonfinite
        cases["nonfinite"] = (nonfinite_outputs, None, "nonfinite number")
        oversized_integer = ('{\n  "a": ' + ("1" * 5000) + "\n}\n").encode()
        integer_outputs = list(retained["rawOutputs"])
        integer_outputs[1] = oversized_integer
        cases["integer-limit"] = (integer_outputs, None, "not exact JSON")
        partial_stop = json.loads(retained["rawOutputs"][-1])
        partial_stop["exclusiveResourceV2"]["parentCleanup"]["state"] = "cleaning"
        partial = list(retained["rawOutputs"])
        partial[-1] = (json.dumps(partial_stop, sort_keys=True) + "\n").encode()
        cases["partial-cleanup"] = (partial, None, "stop authority differs")
        capture_error = json.loads(retained["rawOutputs"][-1])
        capture_error["exclusiveResourceV2"]["captureError"] = "incomplete"
        incomplete = list(retained["rawOutputs"])
        incomplete[-1] = (json.dumps(capture_error, sort_keys=True) + "\n").encode()
        cases["capture-error"] = (incomplete, None, "stop authority differs")
        worker = json.loads(retained["rawOutputs"][0])
        worker["profile"] = fixture.PROFILE_API_ONLY
        worker_outputs = list(retained["rawOutputs"])
        worker_outputs[0] = (
            json.dumps(worker, sort_keys=True, indent=2) + "\n"
        ).encode()
        cases["worker"] = (worker_outputs, None, "start authority differs")
        source_drift = json.loads(retained["rawOutputs"][0])
        source_drift["release"] = "other-release"
        drift = list(retained["rawOutputs"])
        drift[0] = (json.dumps(source_drift, sort_keys=True, indent=2) + "\n").encode()
        cases["source"] = (drift, None, "source identity differs")
        # supply fresh independent digests so each case reaches its intended boundary
        for name, (raw_outputs, _unused, message) in cases.items():
            digests = [hashlib.sha256(raw).hexdigest() for raw in raw_outputs]
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(fixture.FixtureError, message),
            ):
                fixture.validate_exclusive_http_raw_outputs(
                    raw_outputs,
                    digests,
                    FIXTURE_ID,
                    retained["lifecycleId"],
                    retained["sourceBinding"],
                )
        with self.assertRaisesRegex(fixture.FixtureError, "contains duplicates"):
            fixture.validate_exclusive_http_raw_outputs(
                [retained["rawOutputs"][0], retained["rawOutputs"][0]],
                [retained["digests"][0], retained["digests"][0]],
                FIXTURE_ID,
                retained["lifecycleId"],
                retained["sourceBinding"],
            )
        chronology = json.loads(retained["rawOutputs"][-1])
        chronology["stoppedAt"] = "2026-11-28T00:00:03Z"
        chronological = list(retained["rawOutputs"])
        chronological[-1] = (json.dumps(chronology, sort_keys=True) + "\n").encode()
        digests = [hashlib.sha256(raw).hexdigest() for raw in chronological]
        # isolate chronology after the complete packet transcript has been admitted
        with (
            patch.object(
                fixture,
                "validate_exclusive_http_transcript",
                return_value={
                    "authority": {"nativeEligible": False, "promotable": False}
                },
            ),
            self.assertRaisesRegex(fixture.FixtureError, "chronology differs"),
        ):
            fixture.validate_exclusive_http_raw_outputs(
                chronological,
                digests,
                FIXTURE_ID,
                retained["lifecycleId"],
                retained["sourceBinding"],
            )
        with self.assertRaisesRegex(fixture.FixtureError, "sequence differs"):
            fixture.validate_exclusive_http_raw_outputs(
                retained["rawOutputs"],
                retained["digests"],
                17,
                retained["lifecycleId"],
                retained["sourceBinding"],
            )

    # pass every exact observed wave to the retained ordinary lifecycle reducer
    def test_complete_exclusive_http_transcript_passes_all_samples(self):
        binding = exclusive_source_binding("ordinary-transcript")
        packets = self.ordinary_resource_transcript(binding)
        reduced = {"authority": {"nativeEligible": False, "promotable": False}}

        # observe the exact reducer argument order without reading physical counters
        def reduce(opening, ready, terminal, *, workload_waves):
            self.assertEqual(
                [opening, ready, *workload_waves, terminal],
                [item["packet"]["wave"] for item in packets],
            )
            return reduced

        with (
            patch.object(
                fixture,
                "validate_exclusive_source_bundle",
                return_value=PRODUCER_SOURCES,
            ),
            patch.object(
                fixture,
                "exclusive_resources_module",
                return_value=SimpleNamespace(validate_wave_sequence=reduce),
            ),
        ):
            self.assertIs(
                fixture.validate_exclusive_http_transcript(
                    packets, FIXTURE_ID, "fixture-exclusive-lifecycle", binding
                ),
                reduced,
            )

    # reject incomplete rearranged and independently rehashed inconsistent packets
    def test_complete_exclusive_http_transcript_rejects_chain_drift(self):
        binding = exclusive_source_binding("ordinary-transcript")
        valid = self.ordinary_resource_transcript(binding)
        cases = {
            "no-terminal": valid[:-1],
            "missing-intermediate": [*valid[:2], *valid[3:]],
            "reordered": [*valid[:2], valid[3], valid[2], valid[4]],
            "duplicate": [*valid[:3], *valid[2:]],
            "bound": [valid[0]] * (fixture.MAX_EXCLUSIVE_WAVES + 1),
        }
        # canonicalize each inconsistent packet and repair later links to isolate the invariant
        for name, mutate in (
            (
                "wave-fixture",
                lambda packet: packet["wave"].update(
                    fixtureId="rust-rewrite-ffffffffffffffff"
                ),
            ),
            (
                "wave-lifecycle",
                lambda packet: packet["wave"].update(lifecycleId="other"),
            ),
            (
                "collector",
                lambda packet: packet["wave"]["collectorBindings"].update(
                    exclusiveCollectorSha256="0" * 64
                ),
            ),
            (
                "capture-authority",
                lambda packet: packet["wave"]["authority"].update(
                    physicalCapture=False
                ),
            ),
            (
                "source-binding",
                lambda packet: packet.update(sourceBindingSha256="0" * 64),
            ),
            (
                "unexpected-worker-phase",
                lambda packet: (
                    packet.update(phase="worker-running"),
                    packet["wave"].update(phase="worker-running"),
                ),
            ),
        ):
            changed = json.loads(json.dumps(valid))
            mutate(changed[2]["packet"])
            # rebuild downstream links and digests rather than relying on stale hashes
            for index in range(2, len(changed)):
                changed[index]["packet"]["previousPacketSha256"] = changed[index - 1][
                    "packetSha256"
                ]
                changed[index]["packetSha256"] = fixture.exclusive_packet_sha256(
                    changed[index]["packet"]
                )
            cases[name] = changed
        wrong_digest = json.loads(json.dumps(valid))
        wrong_digest[2]["packetSha256"] = "0" * 64
        cases["wrong-digest"] = wrong_digest

        # prove each invalid transcript fails before loading the resource reducer
        for name, packets in cases.items():
            with (
                self.subTest(name=name),
                patch.object(fixture, "validate_exclusive_source_bundle") as source,
                patch.object(fixture, "exclusive_resources_module") as reducer,
                self.assertRaises(fixture.FixtureError),
            ):
                fixture.validate_exclusive_http_transcript(
                    packets, FIXTURE_ID, "fixture-exclusive-lifecycle", binding
                )
            source.assert_not_called()
            reducer.assert_not_called()

    # bind worker admission to its distinct closed producer map and exact two-wave prefix
    def test_exclusive_worker_prefix_rejects_cross_fixture_raw_wave(self):
        binding = {
            "producerSourceSha256s": dict(WORKER_PRODUCER_SOURCES),
            "testSource": "worker-prefix",
        }
        packets = self.ordinary_resource_transcript(binding)[:2]
        phases = ("opening", "ready")
        self.assertEqual(
            fixture.validate_exclusive_packet_transcript(
                packets,
                FIXTURE_ID,
                "fixture-exclusive-lifecycle",
                binding,
                phases,
                worker_current=True,
            ),
            [item["packet"]["wave"] for item in packets],
        )
        # rehash the changed raw wave to test envelope binding rather than digest failure
        packets[1]["packet"]["wave"]["fixtureId"] = "rust-rewrite-ffffffffffffffff"
        packets[1]["packetSha256"] = fixture.exclusive_packet_sha256(
            packets[1]["packet"]
        )
        with self.assertRaisesRegex(fixture.FixtureError, "continuity differs"):
            fixture.validate_exclusive_packet_transcript(
                packets,
                FIXTURE_ID,
                "fixture-exclusive-lifecycle",
                binding,
                phases,
                worker_current=True,
            )

    # hash the exact closed source member set without path or bytecode fallback
    def test_exclusive_source_bundle_hashes_each_fixed_source_byte_sequence(self):
        observed = []

        # return one unique exact byte sequence for every fixed source member
        def read_source(filename):
            observed.append(filename)
            # preserve the exact already-loaded helper source
            if filename == "native-benchmark-retention-extension.py":
                return fixture._RETENTION_RAW
            return f"source:{filename}\n".encode()

        with patch.object(fixture, "read_exclusive_source", side_effect=read_source):
            actual = fixture.exclusive_source_bundle()

        self.assertEqual(observed, list(fixture.EXCLUSIVE_SOURCE_FILES))
        self.assertEqual(set(actual), set(fixture.EXCLUSIVE_SOURCE_FILES))
        # bind every retained digest to the bytes returned for that member
        for filename in fixture.EXCLUSIVE_SOURCE_FILES:
            self.assertEqual(
                actual[filename],
                fixture.RETENTION_HELPER_SHA256
                if filename == "native-benchmark-retention-extension.py"
                else hashlib.sha256(f"source:{filename}\n".encode()).hexdigest(),
            )

    # refuse a producer bundle that records different already-loaded helper bytes
    def test_exclusive_source_bundle_rejects_retention_helper_drift(self):
        with (
            patch.object(
                fixture, "read_exclusive_source", return_value=b"changed source"
            ),
            self.assertRaisesRegex(
                fixture.FixtureError, "retention helper source changed"
            ),
        ):
            fixture.exclusive_source_bundle()

    # add exactly the three worker producers only for the explicit worker profile
    def test_exclusive_source_bundle_expands_only_for_worker_current(self):
        observed = []

        # return stable bytes while retaining the requested closed member order
        def read_source(filename):
            observed.append(filename)
            # preserve the exact already-loaded helper source
            if filename == "native-benchmark-retention-extension.py":
                return fixture._RETENTION_RAW
            return filename.encode()

        with patch.object(fixture, "read_exclusive_source", side_effect=read_source):
            base = fixture.exclusive_source_bundle()
            base_observed = list(observed)
            observed.clear()
            worker = fixture.exclusive_source_bundle(True)

        self.assertEqual(base_observed, list(fixture.EXCLUSIVE_SOURCE_FILES))
        self.assertEqual(
            observed,
            list(fixture.EXCLUSIVE_SOURCE_FILES)
            + list(fixture.EXCLUSIVE_WORKER_SOURCE_FILES),
        )
        self.assertEqual(set(base), set(fixture.EXCLUSIVE_SOURCE_FILES))
        self.assertEqual(
            set(worker) - set(base), set(fixture.EXCLUSIVE_WORKER_SOURCE_FILES)
        )

    # revalidate the worker-expanded bundle selected by the immutable journal flag
    def test_exclusive_source_validation_selects_worker_profile(self):
        journal = {
            "exclusiveWorkerCurrent": True,
            "exclusiveSourceBinding": {
                "producerSourceSha256s": dict(WORKER_PRODUCER_SOURCES)
            },
        }
        observed = []

        # retain the profile bit rather than reading staged source files
        def source_bundle(worker_current=False):
            observed.append(worker_current)
            return dict(WORKER_PRODUCER_SOURCES)

        with patch.object(
            fixture, "exclusive_source_bundle", side_effect=source_bundle
        ):
            actual = fixture.validate_exclusive_source_bundle(journal)

        self.assertEqual(actual, WORKER_PRODUCER_SOURCES)
        self.assertEqual(observed, [True])

    # refuse bytecode-enabled source loading before reading any producer member
    def test_exclusive_source_reader_rejects_unknown_member_and_bytecode_mode(self):
        with (
            patch.object(fixture, "require_path"),
            patch.object(fixture, "require_canonical"),
            patch.object(fixture, "read_regular_bytes") as read_bytes,
            patch.object(fixture.sys, "pycache_prefix", "/tmp/forbidden-cache"),
            self.assertRaisesRegex(fixture.FixtureError, "without bytecode"),
        ):
            fixture.read_exclusive_source(fixture.EXCLUSIVE_SOURCE_FILES[0])
        read_bytes.assert_not_called()
        with self.assertRaisesRegex(fixture.FixtureError, "member differs"):
            fixture.read_exclusive_source("caller-selected.py")

    # reject a physically labeled wave whose collector bytes differ from startup
    def test_exclusive_capture_rejects_collector_source_binding_mismatch(self):
        source_binding = exclusive_source_binding("collector-drift")
        journal = {
            "exclusiveParentSlices": {
                "contractVersion": "test",
                "lifecycleId": "fixture-exclusive-lifecycle",
                "state": "active",
            },
            "exclusiveResourceV2": True,
            "exclusiveSourceBinding": source_binding,
            "resources": {},
            "state": "starting",
        }
        wave = exclusive_wave("opening")
        wave["collectorBindings"]["exclusiveCollectorSha256"] = "0" * 64

        # expose one otherwise valid physical wave with one wrong producer digest
        producer = SimpleNamespace(capture_wave=lambda *_args: wave)
        with (
            patch.object(fixture, "exclusive_resources_module", return_value=producer),
            patch.object(fixture, "replace_private_json") as persist,
            self.assertRaisesRegex(fixture.FixtureError, "source bundle differs"),
        ):
            fixture.capture_exclusive_packet(
                journal,
                self.marker,
                "opening",
                self.base / "journal.json",
                lambda *_args, **_kwargs: result(),
            )
        persist.assert_not_called()
        self.assertNotIn("exclusiveResourceChain", journal)

    # retain a planned container record when image reconciliation is uncertain
    def test_planned_container_reconciliation_rejects_wrong_image(self):
        container_id = "d" * 64
        api_name = f"weather-native-{FIXTURE_ID}-api"
        journal = {
            "resources": {
                "api": {
                    "imageId": IMAGE_ID,
                    "labels": fixture.fixture_labels(self.marker, "node-baseline-api"),
                    "name": api_name,
                    "role": "node-baseline-api",
                    "state": "planned",
                }
            }
        }
        journal_before = json.loads(json.dumps(journal))
        calls = []

        # expose one exact-name object with a mismatched immutable image
        def command(argv, **_kwargs):
            calls.append(argv[1:3])
            # return the only deterministic-name container match
            if argv[1:3] == ["container", "ls"]:
                self.assertEqual(argv[-1], f"name=^/{api_name}$")
                return result(f"{container_id}\n".encode())
            # preserve unrelated OCI labels while mismatching the image id
            if argv[1:3] == ["container", "inspect"]:
                return docker_record(
                    {
                        "Config": {
                            "Labels": {
                                **fixture.fixture_labels(
                                    self.marker, "node-baseline-api"
                                ),
                                "org.opencontainers.image.revision": "deployed",
                            }
                        },
                        "Id": container_id,
                        "Image": f"sha256:{'3' * 64}",
                        "Name": f"/{api_name}",
                    }
                )
            self.fail(f"unexpected cleanup command: {argv}")

        errors = fixture.cleanup_runtime(journal, self.marker, command)
        self.assertEqual(len(errors), 1)
        self.assertIn("ownership proof differs", errors[0])
        self.assertEqual(journal, journal_before)
        self.assertEqual(calls, [["container", "ls"], ["container", "inspect"]])

    # journal every created immutable id before its first inspection can fail
    def test_start_journals_each_resource_before_inspection(self):
        postgres_reference = f"postgres@sha256:{'3' * 64}"
        server_reference = f"registry.example/server@sha256:{DIGEST}"
        web_reference = f"registry.example/web@sha256:{'2' * 64}"
        postgres_id = "e" * 64
        server_id = "f" * 64
        web_image_id = "1" * 64
        resource_ids = {
            "network": "a" * 64,
            "postgres": "b" * 64,
            "api": "c" * 64,
            "web": "d" * 64,
        }
        # inject failures after creates and before one create returns its id
        for boundary in (
            "network",
            "network-timeout",
            "postgres",
            "api",
            "web-timeout",
        ):
            with (
                self.subTest(boundary=boundary),
                tempfile.TemporaryDirectory() as runtime,
            ):
                runtime_base = Path(runtime)
                runtime_root = runtime_base / f"weather-native-benchmark-{FIXTURE_ID}"
                runtime_root.mkdir(mode=0o700)
                marker = dict(self.marker)
                marker["fixtureRoot"] = str(self.fixture_root)
                handoff = {
                    "databaseName": "weather",
                    "imageId": postgres_id,
                    "imageRepoDigest": postgres_reference,
                    "volumeName": self.target,
                }
                environment = {
                    "POSTGRES_IMAGE": postgres_reference,
                    "WEATHER_RELEASE": "2026.11.04-6",
                    "WEATHER_SERVER_IMAGE": server_reference,
                    "WEATHER_WEB_IMAGE": web_reference,
                }
                installed = {
                    "activeEnvironment": {
                        "path": Path("/unused/active.env"),
                        "target": "../releases/2026.11.04-6.env",
                    },
                    "candidateCatalog": {
                        "bytes": b"{}\n",
                        "path": Path("/unused/catalog"),
                        "sha256": "4" * 64,
                    },
                    "captureEpoch": {
                        "bytes": b"{}\n",
                        "path": Path("/unused/capture"),
                        "sha256": "5" * 64,
                    },
                    "currentRelease": {
                        "bytes": b"2026.11.04-6\n",
                        "path": Path("/unused/current-release"),
                        "sha256": "6" * 64,
                    },
                }
                args = SimpleNamespace(
                    deployment_root="/opt/weather/current",
                    fixture_root=str(self.fixture_root),
                    listen_port=13001,
                    profile=(
                        fixture.PROFILE_API_WEB
                        if boundary == "web-timeout"
                        else fixture.PROFILE_API_ONLY
                    ),
                    ready_timeout_seconds=180,
                )
                observed_journals = []
                removed_networks = []
                original_cleanup_runtime = fixture.cleanup_runtime
                original_inspect_network = fixture.inspect_network

                # return immutable ids for each create and accept starts
                def command(
                    argv,
                    selected_boundary=boundary,
                    selected_marker=marker,
                    selected_removed_networks=removed_networks,
                    **_kwargs,
                ):
                    # create one fixture network identity
                    if argv[1:3] == ["network", "create"]:
                        # simulate daemon success hidden by one client timeout
                        if selected_boundary == "network-timeout":
                            raise subprocess.TimeoutExpired(
                                "injected network create", 60
                            )
                        return result(f"{resource_ids['network']}\n".encode())
                    # create one fixture container identity
                    if argv[1] == "create":
                        name = argv[argv.index("--name") + 1]
                        identity = (
                            "postgres"
                            if name.endswith("-postgres")
                            else "web"
                            if name.endswith("-web")
                            else "api"
                        )
                        # simulate one web object hidden by a client timeout
                        if selected_boundary == "web-timeout" and identity == "web":
                            raise subprocess.TimeoutExpired("injected web create", 120)
                        return result(f"{resource_ids[identity]}\n".encode())
                    # accept one owned container start
                    if argv[1] == "start":
                        return result()
                    # reconcile the deterministic network after the timeout
                    if argv[1:3] == ["network", "ls"]:
                        return result(f"{resource_ids['network']}\n".encode())
                    # prove the reconciled network's exact identity
                    if argv[1:3] == ["network", "inspect"]:
                        return docker_record(
                            {
                                "Driver": "bridge",
                                "Id": resource_ids["network"],
                                "Internal": True,
                                "Labels": fixture.fixture_labels(
                                    selected_marker, "node-baseline-network"
                                ),
                                "Name": (
                                    f"weather-native-benchmark-{FIXTURE_ID}-node-api"
                                ),
                                "Scope": "local",
                            }
                        )
                    # record removal of only the reconciled immutable id
                    if argv[1:3] == ["network", "rm"]:
                        selected_removed_networks.append(argv[-1])
                        return result()
                    self.fail(f"unexpected command: {argv}")

                # fail only the selected network ownership inspection
                def inspect_network(
                    *_args,
                    selected_boundary=boundary,
                    selected_inspector=original_inspect_network,
                    **_kwargs,
                ):
                    # use the real proof path for timeout reconciliation
                    if selected_boundary == "network-timeout":
                        return selected_inspector(*_args, **_kwargs)
                    # inject the selected network boundary failure
                    if selected_boundary == "network":
                        raise fixture.FixtureError(
                            "injected network inspection failure"
                        )
                    return {}

                # fail only the selected container ownership inspection
                def inspect_container(
                    _identifier,
                    _name,
                    _marker,
                    _image,
                    role,
                    _command,
                    selected_boundary=boundary,
                ):
                    selected = (
                        "postgres"
                        if role.endswith("postgres")
                        else "web"
                        if role.endswith("web")
                        else "api"
                    )
                    # inject the selected container boundary failure
                    if selected_boundary == selected:
                        raise fixture.FixtureError(
                            f"injected {selected} inspection failure"
                        )
                    return {}

                # capture the fsynced journal observed by failure cleanup
                def cleanup_runtime(
                    _journal,
                    _marker,
                    _command,
                    observations=observed_journals,
                    selected_runtime_root=runtime_root,
                    selected_boundary=boundary,
                    selected_cleanup=original_cleanup_runtime,
                ):
                    observations.append(
                        json.loads(
                            (
                                selected_runtime_root
                                / fixture.SESSION_DIRECTORY_NAME
                                / fixture.JOURNAL_NAME
                            ).read_text()
                        )
                    )
                    # exercise real planned-resource reconciliation after timeout
                    if selected_boundary == "network-timeout":
                        return selected_cleanup(_journal, _marker, _command)
                    return []

                patchers = (
                    patch.object(fixture.os, "geteuid", return_value=0),
                    patch.object(fixture, "RUNTIME_BASE", runtime_base),
                    patch.object(fixture, "require_path"),
                    patch.object(fixture, "require_canonical"),
                    patch.object(
                        fixture, "validate_marker", return_value=(marker, "7" * 64)
                    ),
                    patch.object(
                        fixture,
                        "validate_restore_handoff",
                        return_value=(handoff, "8" * 64),
                    ),
                    patch.object(
                        fixture,
                        "validate_credentials",
                        return_value=self.fixture_root
                        / ".restore-secrets-0123456789abcdef",
                    ),
                    patch.object(
                        fixture,
                        "inspect_volume_set",
                        return_value=self.volume_root / self.target,
                    ),
                    patch.object(
                        fixture,
                        "validate_deployment_root",
                        return_value=(environment, "9" * 64, installed),
                    ),
                    patch.object(
                        fixture,
                        "inspect_image",
                        side_effect=[
                            {"Id": postgres_id},
                            {"Id": server_id},
                            *(
                                [
                                    {
                                        "Config": {
                                            "Cmd": [
                                                "node",
                                                "deploy/scripts/web-server.mjs",
                                            ],
                                            "Entrypoint": ["docker-entrypoint.sh"],
                                        },
                                        "Id": web_image_id,
                                    }
                                ]
                                if boundary == "web-timeout"
                                else []
                            ),
                        ],
                    ),
                    patch.object(
                        fixture,
                        "inspect_production_container",
                        return_value={
                            "Config": {
                                "Cmd": ["node", "deploy/scripts/web-server.mjs"],
                                "Entrypoint": ["docker-entrypoint.sh"],
                            }
                        },
                    ),
                    patch.object(fixture, "require_empty_runtime"),
                    patch.object(fixture, "write_snapshot"),
                    patch.object(
                        fixture, "read_regular_bytes", return_value=b"fixture-secret\n"
                    ),
                    patch.object(
                        fixture, "inspect_network", side_effect=inspect_network
                    ),
                    patch.object(
                        fixture, "inspect_container", side_effect=inspect_container
                    ),
                    patch.object(fixture, "validate_postgres_container"),
                    patch.object(fixture, "validate_api_container"),
                    patch.object(fixture, "wait_postgres"),
                    patch.object(fixture, "wait_api"),
                    patch.object(
                        fixture,
                        "inspect_api_internal_endpoint",
                        return_value={
                            "endpointId": "2" * 64,
                            "ipv4": "172.30.0.3",
                            "port": 3001,
                            "subnet": "172.30.0.0/24",
                        },
                    ),
                    patch.object(
                        fixture, "probe_internal_api_from_host", return_value={}
                    ),
                    patch.object(
                        fixture, "cleanup_runtime", side_effect=cleanup_runtime
                    ),
                    patch.object(fixture, "remove_session_directory"),
                )
                with ExitStack() as stack:
                    # activate the bounded start seams for this injected boundary
                    for patcher in patchers:
                        stack.enter_context(patcher)
                    stack.enter_context(
                        self.assertRaisesRegex(fixture.FixtureError, "injected")
                    )
                    fixture.start(args, command)
                journal = observed_journals[0]
                resource_name = boundary.removesuffix("-timeout")
                resource = journal["resources"][resource_name]
                # retain the pre-create plan when the client returns no id
                if boundary.endswith("-timeout"):
                    self.assertEqual(resource["state"], "planned")
                    self.assertNotIn("id", resource)
                    self.assertEqual(
                        removed_networks,
                        [resource_ids["network"]]
                        if boundary == "network-timeout"
                        else [],
                    )
                else:
                    self.assertEqual(resource["state"], "created")
                    self.assertEqual(resource["id"], resource_ids[resource_name])
                # bind container cleanup to the immutable image and name too
                if resource_name != "network":
                    expected_image = {
                        "api": server_id,
                        "postgres": postgres_id,
                        "web": web_image_id,
                    }[resource_name]
                    self.assertEqual(resource["imageId"], expected_image)
                    self.assertTrue(resource["name"].endswith(resource_name))

    # wire fresh parents opening and ready packets through one mocked v2 start
    def test_exclusive_v2_start_captures_opening_and_ready_before_handoff(self):
        runtime_base = self.base / "runtime"
        runtime_root = runtime_base / f"weather-native-benchmark-{FIXTURE_ID}"
        runtime_root.mkdir(parents=True, mode=0o700)
        deployment_root = self.base / "installed"
        release = "2026.11.04-6"
        release_directory = deployment_root / "deploy" / "releases"
        state_directory = deployment_root / "deploy" / "state"
        release_directory.mkdir(parents=True)
        state_directory.mkdir(parents=True)
        environment_path = release_directory / f"{release}.env"
        environment_bytes = b"fixed deployment environment\n"
        environment_path.write_bytes(environment_bytes)
        active_path = state_directory / "active.env"
        active_target = f"../releases/{release}.env"
        active_path.symlink_to(active_target)
        observed_files = {
            "currentRelease": (
                state_directory / "current-release",
                f"{release}\n".encode(),
            ),
            "candidateCatalog": (state_directory / "catalog.json", b"{}\n"),
            "captureEpoch": (state_directory / "capture.json", b"{}\n"),
        }
        installed = {
            "activeEnvironment": {"path": active_path, "target": active_target}
        }
        # materialize exact installed-state bytes for the final source recheck
        for name, (path, raw) in observed_files.items():
            path.write_bytes(raw)
            installed[name] = {
                "bytes": raw,
                "path": path,
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        postgres_reference = f"postgres@sha256:{'3' * 64}"
        server_reference = f"registry.example/server@sha256:{DIGEST}"
        web_reference = f"registry.example/web@sha256:{'2' * 64}"
        postgres_image_id = f"sha256:{'4' * 64}"
        server_image_id = f"sha256:{'5' * 64}"
        web_image_id = f"sha256:{'6' * 64}"
        environment = {
            "POSTGRES_IMAGE": postgres_reference,
            "WEATHER_RELEASE": release,
            "WEATHER_SERVER_IMAGE": server_reference,
            "WEATHER_WEB_IMAGE": web_reference,
        }
        handoff = {
            "databaseName": "weather",
            "imageId": postgres_image_id,
            "imageRepoDigest": postgres_reference,
            "volumeName": self.target,
        }
        marker = {**self.marker, "fixtureRoot": str(self.fixture_root)}
        args = SimpleNamespace(
            deployment_root=str(deployment_root),
            exclusive_resource_v2=True,
            fixture_root=str(self.fixture_root),
            listen_port=13001,
            profile=fixture.PROFILE_API_WEB,
            ready_timeout_seconds=180,
        )
        resource_ids = {
            "network": "a" * 64,
            "postgres": "b" * 64,
            "api": "c" * 64,
            "web": "d" * 64,
        }
        command_log = []
        capture_log = []
        locked_descriptors = []
        parent_log = []
        slice_record = {
            "contractVersion": "weather-native-exclusive-parent-slices/v2",
            "lifecycleId": "exclusive-lifecycle-test",
            "parents": {
                "application": {"unit": "docker-workload-test-app.slice"},
                "database": {"unit": "docker-workload-test-db.slice"},
            },
            "state": "active",
        }

        # simulate only Docker create and start responses in memory
        def command(argv, **_kwargs):
            command_log.append(argv)
            # return one immutable network identity
            if argv[1:3] == ["network", "create"]:
                return result(f"{resource_ids['network']}\n".encode())
            # return the immutable identity selected by the exact container name
            if argv[1] == "create":
                name = argv[argv.index("--name") + 1]
                role = next(
                    selected
                    for selected in ("postgres", "api", "web")
                    if name.endswith(f"-{selected}")
                )
                return result(f"{resource_ids[role]}\n".encode())
            # accept exact immutable container starts only
            if argv[1] == "start":
                return result()
            self.fail(f"unexpected v2 start command: {argv}")

        # bind the returned slice record into the same crash-safe journal
        def open_slices(fixture_id, journal, persist, selected_command):
            self.assertEqual(fixture_id, FIXTURE_ID)
            self.assertTrue(callable(selected_command))
            parent_log.append("open")
            journal["exclusiveParentSlices"] = slice_record
            persist()
            return slice_record

        # prove each immutable Docker record retained the selected parent role
        def require_parent(selected, role, docker_record):
            self.assertIs(selected, slice_record)
            self.assertIn("Id", docker_record)
            parent_log.append(role)

        # capture phase order and the resource boundary visible at each phase
        def capture_packet(journal, selected_marker, phase, _path, selected_command):
            self.assertEqual(selected_marker, marker)
            self.assertTrue(callable(selected_command))
            self.assertEqual(
                journal["exclusiveSourceBinding"]["restoreHandoffSha256"],
                "a" * 64,
            )
            capture_log.append((phase, sorted(journal["resources"])))
            return {
                "packet": {
                    "nativeEligible": False,
                    "officialTarget": None,
                    "phase": phase,
                },
                "packetSha256": ("7" if phase == "opening" else "8") * 64,
            }

        # return exact bytes for the installed-state recheck and fixture secrets
        def read_bytes(path, *_args, **_kwargs):
            # preserve every real installed source byte
            for selected_path, raw in [
                *observed_files.values(),
                (environment_path, environment_bytes),
            ]:
                if path == selected_path:
                    return raw
            return b"fixture-secret\n"

        image_records = iter(
            [
                {"Id": postgres_image_id},
                {"Id": server_image_id},
                {
                    "Config": {
                        "Cmd": ["node", "deploy/scripts/web-server.mjs"],
                        "Entrypoint": ["docker-entrypoint.sh"],
                    },
                    "Id": web_image_id,
                },
            ]
        )
        parent_module = SimpleNamespace(
            open_slices=open_slices,
            require_parent=require_parent,
        )

        # open one real disposable descriptor so start must release its v2 lock handle
        def lock_session(session_directory):
            descriptor = os.open(session_directory, os.O_RDONLY | os.O_DIRECTORY)
            locked_descriptors.append(descriptor)
            return descriptor

        patchers = (
            patch.object(fixture.os, "geteuid", return_value=0),
            patch.object(fixture, "RUNTIME_BASE", runtime_base),
            patch.object(fixture, "require_path"),
            patch.object(fixture, "require_canonical"),
            patch.object(fixture, "validate_marker", return_value=(marker, "9" * 64)),
            patch.object(
                fixture,
                "validate_restore_handoff",
                return_value=(handoff, "a" * 64),
            ),
            patch.object(
                fixture,
                "validate_credentials",
                return_value=self.fixture_root / ".restore-secrets-test",
            ),
            patch.object(
                fixture,
                "inspect_volume_set",
                return_value=self.volume_root / self.target,
            ),
            patch.object(
                fixture,
                "validate_deployment_root",
                return_value=(
                    environment,
                    hashlib.sha256(environment_bytes).hexdigest(),
                    installed,
                ),
            ),
            patch.object(
                fixture, "inspect_image", side_effect=lambda *_args: next(image_records)
            ),
            patch.object(
                fixture,
                "inspect_production_container",
                return_value={
                    "Config": {
                        "Cmd": ["node", "deploy/scripts/web-server.mjs"],
                        "Entrypoint": ["docker-entrypoint.sh"],
                    }
                },
            ),
            patch.object(fixture, "require_empty_runtime"),
            patch.object(fixture, "write_snapshot"),
            patch.object(fixture, "read_regular_bytes", side_effect=read_bytes),
            patch.object(
                fixture, "exclusive_source_bundle", return_value=dict(PRODUCER_SOURCES)
            ),
            patch.object(fixture, "lock_runtime_session", side_effect=lock_session),
            patch.object(
                fixture, "exclusive_parent_module", return_value=parent_module
            ),
            patch.object(
                fixture, "capture_exclusive_packet", side_effect=capture_packet
            ),
            patch.object(fixture, "inspect_network", return_value={}),
            patch.object(
                fixture,
                "inspect_container",
                side_effect=lambda identifier, *_args: {"Id": identifier},
            ),
            patch.object(fixture, "validate_postgres_container"),
            patch.object(fixture, "validate_api_container"),
            patch.object(fixture, "validate_web_container"),
            patch.object(fixture, "validate_web_launch_identity"),
            patch.object(fixture, "wait_postgres"),
            patch.object(fixture, "wait_api"),
            patch.object(
                fixture,
                "inspect_api_internal_endpoint",
                return_value={
                    "endpointId": "1" * 64,
                    "ipv4": "172.30.0.3",
                    "port": 3001,
                    "subnet": "172.30.0.0/24",
                },
            ),
            patch.object(fixture, "probe_internal_api_from_host", return_value={}),
            patch.object(
                fixture,
                "inspect_web_internal_endpoint",
                return_value={
                    "endpointId": "2" * 64,
                    "ipv4": "172.30.0.4",
                    "port": 3000,
                    "subnet": "172.30.0.0/24",
                },
            ),
            patch.object(fixture, "wait_internal_web_from_host", return_value={}),
        )
        with ExitStack() as stack:
            # activate every in-memory boundary without invoking host operations
            for patcher in patchers:
                stack.enter_context(patcher)
            printed = stack.enter_context(patch("builtins.print"))
            self.assertEqual(fixture.start(args, command), 0)

        self.assertEqual(
            capture_log,
            [
                ("opening", []),
                ("ready", ["api", "network", "postgres", "web"]),
            ],
        )
        self.assertEqual(len(locked_descriptors), 1)
        with self.assertRaises(OSError):
            os.fstat(locked_descriptors[0])
        self.assertEqual(parent_log, ["open", "database", "application", "application"])
        create_commands = [argv for argv in command_log if argv[1] == "create"]
        self.assertEqual(len(create_commands), 3)
        self.assertEqual(
            [argv[argv.index("--cgroup-parent") + 1] for argv in create_commands],
            [
                "docker-workload-test-db.slice",
                "docker-workload-test-app.slice",
                "docker-workload-test-app.slice",
            ],
        )
        handoff_path = (
            runtime_root / fixture.SESSION_DIRECTORY_NAME / fixture.HANDOFF_NAME
        )
        handoff_output = json.loads(handoff_path.read_text())
        # bind the raw custody reader schema and formatting to the real start producer
        self.assertEqual(set(handoff_output), fixture.EXCLUSIVE_HTTP_START_KEYS)
        self.assertEqual(
            set(handoff_output["exclusiveResourceV2"]),
            fixture.EXCLUSIVE_HTTP_START_RESOURCE_KEYS,
        )
        printed.assert_called_once_with(
            json.dumps(handoff_output, sort_keys=True, indent=2), flush=True
        )
        self.assertEqual(
            [
                value["packet"]["phase"]
                for value in handoff_output["exclusiveResourceV2"]["packets"]
            ],
            ["opening", "ready"],
        )
        self.assertEqual(handoff_output["exclusiveResourceV2"]["nativeEligible"], False)
        self.assertIsNone(handoff_output["exclusiveResourceV2"]["officialTarget"])
        self.assertEqual(handoff_output["exclusiveResourceV2"]["workerIncluded"], False)
        self.assertEqual(
            handoff_output["exclusiveResourceV2"]["parentAdmission"], slice_record
        )
        self.assertEqual(
            handoff_output["exclusiveResourceV2"]["sourceBinding"]["markerSha256"],
            "9" * 64,
        )

    # serialize one workload sample through the admitted running session lock
    def test_exclusive_sample_locks_reads_captures_and_releases(self):
        session_directory = self.base / "node-api"
        session_directory.mkdir()
        journal_path = session_directory / fixture.JOURNAL_NAME
        journal = {
            "exclusiveResourceV2": True,
            "resources": {},
            "state": "running",
        }
        packet = {
            "packet": {"nativeEligible": False, "phase": "workload"},
            "packetSha256": "a" * 64,
        }
        events = []

        # return one fake lock identity and record its final release
        def lock(_directory):
            events.append("lock")
            return 91

        # capture only the fixed workload phase
        def capture(selected, marker, phase, path, command):
            self.assertIs(selected, journal)
            self.assertEqual(marker, self.marker)
            self.assertEqual(phase, "workload")
            self.assertEqual(path, journal_path)
            self.assertTrue(callable(command))
            events.append("capture")
            return packet

        with (
            patch.object(
                fixture,
                "locate_runtime_session",
                return_value=(self.fixture_root, self.marker, session_directory),
            ),
            patch.object(fixture, "lock_runtime_session", side_effect=lock),
            patch.object(
                fixture,
                "read_runtime_journal",
                side_effect=lambda *_args: (
                    events.append("read") or (journal_path, journal)
                ),
            ),
            patch.object(
                fixture,
                "validate_exclusive_source_bundle",
                side_effect=lambda selected: (
                    events.append("validate-source") or PRODUCER_SOURCES
                ),
            ),
            patch.object(fixture, "capture_exclusive_packet", side_effect=capture),
            patch(
                "builtins.print",
                side_effect=lambda *_args, **_kwargs: events.append("print"),
            ),
            patch.object(
                fixture.os,
                "close",
                side_effect=lambda descriptor: events.append(("close", descriptor)),
            ),
        ):
            self.assertEqual(
                fixture.sample(
                    SimpleNamespace(fixture_root=str(self.fixture_root)),
                    lambda *_args, **_kwargs: result(),
                ),
                0,
            )

        self.assertEqual(
            events,
            [
                "lock",
                "read",
                "validate-source",
                "capture",
                "print",
                ("close", 91),
            ],
        )

    # reject sample drift but still attempt proven stop cleanup without promotion
    def test_exclusive_separate_actions_handle_source_drift_without_promotion(self):
        session_directory = self.base / "node-api-source-drift"
        session_directory.mkdir()
        journal_path = session_directory / fixture.JOURNAL_NAME
        journal = {
            "exclusiveResourceV2": True,
            "exclusiveSourceBinding": {"producerSourceSha256s": dict(PRODUCER_SOURCES)},
            "resources": {},
            "state": "running",
        }
        drifted = dict(PRODUCER_SOURCES)
        drifted["native-benchmark-exclusive-parent-resources.py"] = "0" * 64

        with (
            patch.object(
                fixture,
                "locate_runtime_session",
                return_value=(self.fixture_root, self.marker, session_directory),
            ),
            patch.object(fixture, "lock_runtime_session", return_value=92),
            patch.object(
                fixture,
                "read_runtime_journal",
                return_value=(journal_path, journal),
            ),
            patch.object(fixture, "exclusive_source_bundle", return_value=drifted),
            patch.object(fixture, "capture_exclusive_packet") as capture,
            patch.object(fixture.os, "close") as close,
            self.assertRaisesRegex(fixture.FixtureError, "source bundle changed"),
        ):
            fixture.sample(
                SimpleNamespace(fixture_root=str(self.fixture_root)),
                lambda *_args, **_kwargs: result(),
            )
        capture.assert_not_called()
        close.assert_called_once_with(92)

        cleanup_errors = ["exclusive parent cleanup: retained source changed"]
        with (
            patch.object(
                fixture,
                "read_runtime_journal",
                return_value=(journal_path, journal),
            ),
            patch.object(fixture, "exclusive_source_bundle", return_value=drifted),
            patch.object(fixture, "capture_exclusive_packet") as capture,
            patch.object(
                fixture,
                "cleanup_exclusive_runtime",
                return_value=cleanup_errors,
            ) as cleanup,
            patch.object(fixture, "replace_private_json") as persist,
            patch.object(fixture, "remove_session_directory") as remove_session,
            patch("builtins.print") as emit,
            self.assertRaisesRegex(fixture.FixtureError, "cleanup failed"),
        ):
            fixture.stop_runtime(
                self.fixture_root,
                self.marker,
                session_directory,
                lambda *_args, **_kwargs: result(),
            )
        capture.assert_not_called()
        cleanup.assert_called_once_with(
            journal,
            self.marker,
            journal_path,
            ANY,
        )
        persist.assert_not_called()
        remove_session.assert_not_called()
        emit.assert_not_called()
        self.assertEqual(journal["state"], "running")

    # capture terminal counters before child and parent cleanup without promotion
    def test_exclusive_stop_captures_terminal_before_cleanup(self):
        session_directory = self.base / "node-api"
        session_directory.mkdir()
        journal_path = session_directory / fixture.JOURNAL_NAME
        journal = {
            "exclusiveParentSlices": {"state": "active"},
            "exclusiveResourceV2": True,
            "resources": {"api": {"state": "created"}},
            "state": "running",
        }
        terminal = {
            "packet": {
                "nativeEligible": False,
                "officialTarget": None,
                "phase": "terminal",
            },
            "packetSha256": "b" * 64,
        }
        events = []
        printed = []

        # retain terminal capture before any cleanup mutation
        def capture(*_args):
            events.append("terminal")
            return terminal

        # prove child and parent cleanup happens only after capture
        def cleanup(selected, *_args):
            events.append("cleanup")
            selected["exclusiveParentSlices"]["state"] = "removed"
            return []

        with (
            patch.object(
                fixture,
                "read_runtime_journal",
                return_value=(journal_path, journal),
            ),
            patch.object(
                fixture,
                "validate_exclusive_source_bundle",
                side_effect=lambda selected: (
                    events.append("validate-source") or PRODUCER_SOURCES
                ),
            ),
            patch.object(fixture, "capture_exclusive_packet", side_effect=capture),
            patch.object(fixture, "cleanup_exclusive_runtime", side_effect=cleanup),
            patch.object(
                fixture,
                "replace_private_json",
                side_effect=lambda *_args: events.append("persist"),
            ),
            patch.object(
                fixture,
                "remove_session_directory",
                side_effect=lambda *_args: events.append("remove"),
            ),
            patch(
                "builtins.print",
                side_effect=lambda value, **_kwargs: printed.append(value),
            ),
        ):
            self.assertEqual(
                fixture.stop_runtime(
                    self.fixture_root,
                    self.marker,
                    session_directory,
                    lambda *_args, **_kwargs: result(),
                ),
                0,
            )

        self.assertEqual(
            events,
            ["validate-source", "terminal", "cleanup", "persist", "remove"],
        )
        output = json.loads(printed[-1])
        evidence = output["exclusiveResourceV2"]
        # bind the raw custody reader schema and formatting to the real stop producer
        self.assertEqual(set(output), fixture.EXCLUSIVE_HTTP_STOP_KEYS)
        self.assertEqual(set(evidence), fixture.EXCLUSIVE_HTTP_STOP_RESOURCE_KEYS)
        self.assertEqual(printed[-1], json.dumps(output, sort_keys=True))
        self.assertEqual(evidence["terminalPacket"], terminal)
        self.assertEqual(evidence["parentCleanup"]["state"], "removed")
        self.assertEqual(evidence["nativeEligible"], False)
        self.assertIsNone(evidence["officialTarget"])
        self.assertEqual(evidence["workerIncluded"], False)

    # clean the exact owned runtime even when terminal observation is incomplete
    def test_exclusive_stop_reports_capture_failure_after_cleanup(self):
        session_directory = self.base / "node-api"
        session_directory.mkdir()
        journal_path = session_directory / fixture.JOURNAL_NAME
        journal = {
            "exclusiveParentSlices": {"state": "active"},
            "exclusiveResourceV2": True,
            "resources": {},
            "state": "running",
        }
        events = []
        printed = []

        # report one incomplete observation before proving cleanup still executes
        def capture(*_args):
            events.append("terminal-failed")
            raise fixture.FixtureError("injected terminal read failure")

        with (
            patch.object(
                fixture,
                "read_runtime_journal",
                return_value=(journal_path, journal),
            ),
            patch.object(
                fixture,
                "validate_exclusive_source_bundle",
                side_effect=lambda selected: (
                    events.append("validate-source") or PRODUCER_SOURCES
                ),
            ),
            patch.object(fixture, "capture_exclusive_packet", side_effect=capture),
            patch.object(
                fixture,
                "cleanup_exclusive_runtime",
                side_effect=lambda *_args: events.append("cleanup") or [],
            ),
            patch.object(fixture, "replace_private_json"),
            patch.object(fixture, "remove_session_directory"),
            patch(
                "builtins.print",
                side_effect=lambda value, **_kwargs: printed.append(value),
            ),
        ):
            self.assertEqual(
                fixture.stop_runtime(
                    self.fixture_root,
                    self.marker,
                    session_directory,
                    lambda *_args, **_kwargs: result(),
                ),
                1,
            )

        self.assertEqual(events, ["validate-source", "terminal-failed", "cleanup"])
        output = json.loads(printed[-1])["exclusiveResourceV2"]
        self.assertIn("injected terminal read failure", output["captureError"])
        self.assertIsNone(output["terminalPacket"])
        self.assertEqual(output["nativeEligible"], False)
        self.assertIsNone(output["officialTarget"])

    # validate admitted source custody and reject any action outside ready state
    def test_worker_current_requires_source_custody_and_ready_only_state(self):
        journal = self.worker_action_journal()
        events = []

        # reject source drift before any helper or fixture admission is consulted
        def reject_source(_journal):
            events.append("source")
            raise fixture.FixtureError("injected worker source drift")

        with (
            patch.object(
                fixture,
                "validate_exclusive_source_bundle",
                side_effect=reject_source,
            ),
            patch.object(fixture, "exclusive_helper") as helper,
            patch.object(fixture, "admit_worker_current") as admit,
            self.assertRaisesRegex(fixture.FixtureError, "worker source drift"),
        ):
            fixture.run_worker_current(
                self.fixture_root,
                self.marker,
                self.base / "session",
                self.base / "journal.json",
                journal,
                lambda *_args, **_kwargs: result(),
            )
        self.assertEqual(events, ["source"])
        helper.assert_not_called()
        admit.assert_not_called()

        journal["exclusiveResourceChain"]["lastPacket"]["phase"] = "workload"
        with (
            patch.object(
                fixture,
                "validate_exclusive_source_bundle",
                return_value=dict(WORKER_PRODUCER_SOURCES),
            ) as validate_source,
            patch.object(fixture, "exclusive_helper") as helper,
            patch.object(fixture, "admit_worker_current") as admit,
            self.assertRaisesRegex(fixture.FixtureError, "was not admitted"),
        ):
            fixture.run_worker_current(
                self.fixture_root,
                self.marker,
                self.base / "session",
                self.base / "journal.json",
                journal,
                lambda *_args, **_kwargs: result(),
            )
        validate_source.assert_not_called()
        helper.assert_not_called()
        admit.assert_not_called()

    # retain the replay guard and reject fixture restart until a full restore
    def test_worker_restore_guard_persists_and_blocks_restart(self):
        journal = self.worker_action_journal()
        admitted = self.worker_action_admission(journal)
        guard = fixture.require_worker_restore(
            self.fixture_root, self.marker, journal, admitted
        )
        guard_path = self.fixture_root / fixture.WORKER_RESTORE_GUARD_NAME

        self.assertTrue(guard_path.is_file())
        self.assertEqual(json.loads(guard_path.read_text()), guard)
        args = SimpleNamespace(
            fixture_root=str(self.fixture_root),
            deployment_root=str(self.base / "deployment"),
            profile=fixture.PROFILE_API_WEB,
            exclusive_resource_v2=True,
            exclusive_worker_current=True,
        )
        with (
            patch.object(fixture.os, "geteuid", return_value=0),
            patch.object(
                fixture, "validate_marker", return_value=(self.marker, "7" * 64)
            ),
            patch.object(fixture, "validate_restore_handoff") as validate_restore,
            self.assertRaisesRegex(
                fixture.FixtureError, "requires a verified full restore"
            ),
        ):
            fixture.start(args, lambda *_args, **_kwargs: result())

        validate_restore.assert_not_called()
        self.assertTrue(guard_path.is_file())

    # execute one mocked held request through observation verification and cleanup
    def test_worker_current_success_preserves_one_shot_operation_order(self):
        session_directory = self.base / "worker-session"
        session_directory.mkdir()
        journal_path = session_directory / fixture.JOURNAL_NAME
        journal = self.worker_action_journal()
        admitted = self.worker_action_admission(journal)
        events = []
        cassette_id = "d" * 64
        worker_id = "e" * 64
        ready_event = {"event": "ready"}
        request_event = {"event": "request-held"}
        terminal_receipt = {"responseStatus": 200, "responseComplete": True}
        ready = {"events": [ready_event]}
        held = {"events": [ready_event, request_event]}
        complete = {
            "events": [
                ready_event,
                request_event,
                {"event": "response-started"},
                {"event": "response-complete"},
                {"event": "terminal", "receipt": terminal_receipt},
            ]
        }

        # retain the exact source helper custody selected by the frozen bundle
        def helper(filename, _name, digest):
            events.append(("helper", filename))
            self.assertEqual(digest, WORKER_PRODUCER_SOURCES[filename])
            return worker_module if "exclusive-worker" in filename else db_module

        # require the replay guard to be durable before the first database mutation
        def prepare(_postgres, fixture_id, database, instance, _command):
            self.assertEqual(fixture_id, FIXTURE_ID)
            self.assertEqual(database, "weather")
            self.assertEqual(instance, "native-current-0123456789abcdef")
            self.assertEqual(journal["workerCurrentAttempt"]["state"], "entered")
            self.assertIn("guard-persist", events)
            events.append("prepare-db")
            return {
                "latitude": 47.1,
                "launchNotAfter": "2099-01-01T00:00:00.000Z",
                "longitude": -122.2,
                "prestateSha256": "4" * 64,
                "sourceId": 17,
                "timezone": "America/Los_Angeles",
                "validAt": "2026-11-27T12:00:00-08:00",
            }

        # prove the real database oracle receives the cassette terminal receipt
        def verify(
            _postgres,
            fixture_id,
            database,
            prestate,
            observed_receipt,
            instance,
            _command,
        ):
            self.assertEqual(fixture_id, FIXTURE_ID)
            self.assertEqual(database, "weather")
            self.assertEqual(prestate["prestateSha256"], "4" * 64)
            self.assertEqual(observed_receipt, terminal_receipt)
            self.assertEqual(instance, "native-current-0123456789abcdef")
            events.append("verify-db")
            return {
                "databaseReceipt": {
                    "benchmarkHeartbeat": {
                        "workerVersion": admitted["binding"]["release"]
                    }
                }
            }

        # retain each network membership boundary around the disposable children
        def validate_members(_network, members):
            events.append(("network-members", tuple(members)))

        # retain every exact container-to-network attachment proof
        def validate_attachment(record, network_name, network_id):
            self.assertEqual(network_name, admitted["network"]["name"])
            self.assertEqual(network_id, admitted["network"]["id"])
            events.append(("network-attachment", record["Id"]))

        worker_module = SimpleNamespace(
            CASSETTE_CONFIG_CONTRACT="worker-cassette/v1",
            SCENARIO="current-weather-one-shot",
            build_cassette_spec=lambda *_args: {"kind": "cassette"},
            build_worker_spec=lambda *_args: {"kind": "worker"},
            canonical_bytes=lambda _value: b"{}\n",
            validate_network_attachment=validate_attachment,
            validate_network_members=validate_members,
            validate_retained_node_binding=lambda binding: (
                self.assertIs(binding, admitted["binding"]),
                events.append("validate-binding"),
            )[-1],
        )
        db_module = SimpleNamespace(
            prepare_current_scenario=prepare,
            validate_launch_current_scenario=lambda *_args: (
                events.append("validate-launch"),
                {"launchNotAfter": "2099-01-01T00:00:00.000Z"},
            )[-1],
            verify_current_scenario=verify,
        )

        # expose only the three expected container control operations
        def command(argv, **_kwargs):
            if argv[1:3] == ["start", cassette_id]:
                events.append("start-cassette")
            elif argv[1:3] == ["start", worker_id]:
                events.append("start-worker")
            elif argv[1:] == ["kill", "--signal=USR2", cassette_id]:
                events.append("release-usr2")
            else:
                self.fail(f"unexpected worker action command: {argv}")
            return result()

        # return the fixed ready held and terminal cassette prefixes once each
        def wait_prefix(
            _journal, _marker, _config, _module, count, _deadline, _command
        ):
            events.append(("wait-cassette", count))
            return {1: ready, 2: held, 5: complete}[count]

        # allocate the cassette before the measured worker without invoking Docker
        def create_child(_journal, _marker, suffix, *_args):
            events.append(("create", suffix))
            return {"cassette": cassette_id, "worker": worker_id}[suffix]

        # capture only the live worker post-removal and terminal phase boundaries
        def capture(_journal, _marker, phase, _path, _command):
            events.append(("capture", phase))
            return {
                "packet": {"phase": phase, "wave": {"phase": phase}},
                "packetSha256": phase[0] * 64,
            }

        # bind the parent check to the same immutable worker identity
        def require_parent(_slices, role, record):
            self.assertEqual(role, "application")
            self.assertEqual(record["Id"], worker_id)
            events.append("require-parent")

        # inspect either disposable child at each network or parent custody check
        def inspect_child(_journal, _marker, suffix, _command):
            events.append(("inspect-child", suffix))
            return {
                "Id": {"worker": worker_id, "cassette": cassette_id}[suffix],
                "State": {"Running": True},
            }

        # bind both successful process exits to their requested child suffix
        def wait_exit(_journal, _marker, suffix, _deadline, _command):
            events.append(("exit", suffix))
            return {
                "containerId": {"worker": worker_id, "cassette": cassette_id}[suffix]
            }

        # retain disposable child deletion order before the post-worker packet
        def cleanup_child(_journal, _marker, suffix, _path, _command):
            events.append(("cleanup-child", suffix))

        # retain guard persistence without creating authority outside the test
        def write_guard(path, guard):
            self.assertEqual(
                path, self.fixture_root / fixture.WORKER_RESTORE_GUARD_NAME
            )
            self.assertEqual(guard["fixtureId"], FIXTURE_ID)
            events.append("guard-persist")

        patchers = (
            patch.object(
                fixture,
                "validate_exclusive_source_bundle",
                side_effect=lambda selected: (
                    self.assertIs(selected, journal),
                    events.append("validate-source"),
                    dict(WORKER_PRODUCER_SOURCES),
                )[-1],
            ),
            patch.object(fixture, "exclusive_helper", side_effect=helper),
            patch.object(
                fixture,
                "admit_worker_current",
                side_effect=lambda *_args: (events.append("admit"), admitted)[-1],
            ),
            patch.object(fixture, "write_private_json", side_effect=write_guard),
            patch.object(fixture, "replace_private_json"),
            patch.object(
                fixture,
                "read_exclusive_source",
                return_value=b"native-benchmark-open-meteo-current-cassette.mjs",
            ),
            patch.object(fixture, "write_snapshot"),
            patch.object(fixture, "read_regular_bytes", return_value=b"credential\n"),
            patch.object(fixture, "create_worker_child", side_effect=create_child),
            patch.object(fixture, "wait_cassette_prefix", side_effect=wait_prefix),
            patch.object(
                fixture,
                "inspect_network",
                side_effect=lambda *_args: (
                    events.append("inspect-network"),
                    admitted["networkRecord"],
                )[-1],
            ),
            patch.object(
                fixture,
                "exclusive_parent_module",
                return_value=SimpleNamespace(require_parent=require_parent),
            ),
            patch.object(fixture, "inspect_worker_child", side_effect=inspect_child),
            patch.object(fixture, "capture_exclusive_packet", side_effect=capture),
            patch.object(
                fixture,
                "exclusive_resources_module",
                return_value=SimpleNamespace(
                    validate_worker_wave_sequence=lambda *waves: (
                        events.append(
                            ("reduce-resource", tuple(wave["phase"] for wave in waves))
                        ),
                        {"nativeEligible": False, "promotable": False},
                    )[-1]
                ),
            ),
            patch.object(
                fixture,
                "cassette_transcript",
                side_effect=lambda *_args: (
                    events.append("check-held"),
                    (held, {"Id": cassette_id, "State": {"Running": True}}),
                )[-1],
            ),
            patch.object(fixture, "wait_worker_exit", side_effect=wait_exit),
            patch.object(fixture, "cleanup_worker_child", side_effect=cleanup_child),
            patch.object(
                fixture,
                "exclusive_container_records",
                side_effect=lambda *_args: (
                    events.append("oracle-records"),
                    admitted["records"],
                )[-1],
            ),
            patch.object(
                fixture,
                "cleanup_exclusive_runtime",
                side_effect=lambda *_args: events.append("cleanup-runtime") or [],
            ),
            patch.object(
                fixture,
                "remove_session_directory",
                side_effect=lambda *_args: events.append("remove-session"),
            ),
        )
        with ExitStack() as stack:
            # activate every in-memory boundary without invoking a host operation
            for patcher in patchers:
                stack.enter_context(patcher)
            receipt = fixture.run_worker_current(
                self.fixture_root,
                self.marker,
                session_directory,
                journal_path,
                journal,
                command,
            )

        persistent_ids = ("a" * 64, "b" * 64, "c" * 64)
        self.assertEqual(
            events,
            [
                "validate-source",
                ("helper", "native-benchmark-exclusive-worker-current.py"),
                ("helper", "native-benchmark-worker-current-db.py"),
                "admit",
                "validate-binding",
                ("network-members", persistent_ids),
                ("network-attachment", "a" * 64),
                ("network-attachment", "b" * 64),
                ("network-attachment", "c" * 64),
                "guard-persist",
                "prepare-db",
                ("create", "cassette"),
                "start-cassette",
                ("wait-cassette", 1),
                ("inspect-child", "cassette"),
                ("network-attachment", cassette_id),
                "inspect-network",
                ("network-members", (*persistent_ids, cassette_id)),
                ("create", "worker"),
                ("inspect-child", "worker"),
                "require-parent",
                "validate-launch",
                "start-worker",
                ("wait-cassette", 2),
                ("inspect-child", "worker"),
                ("network-attachment", worker_id),
                ("inspect-child", "cassette"),
                ("network-attachment", cassette_id),
                "inspect-network",
                ("network-members", (*persistent_ids, cassette_id, worker_id)),
                ("capture", "worker-running"),
                "check-held",
                ("network-attachment", cassette_id),
                ("inspect-child", "worker"),
                ("network-attachment", worker_id),
                "release-usr2",
                ("wait-cassette", 5),
                ("exit", "worker"),
                ("exit", "cassette"),
                ("cleanup-child", "worker"),
                ("cleanup-child", "cassette"),
                ("capture", "post-worker"),
                "inspect-network",
                ("network-members", persistent_ids),
                "oracle-records",
                "verify-db",
                ("capture", "terminal"),
                (
                    "reduce-resource",
                    ("opening", "ready", "worker-running", "post-worker", "terminal"),
                ),
                "cleanup-runtime",
                "remove-session",
            ],
        )
        self.assertEqual(events.count("release-usr2"), 1)
        self.assertEqual(receipt["status"], "scoped-verified-requires-restore")
        self.assertEqual(receipt["cassetteTranscript"], complete)
        self.assertEqual(
            receipt["databaseVerification"]["databaseReceipt"]["benchmarkHeartbeat"][
                "workerVersion"
            ],
            admitted["binding"]["release"],
        )
        self.assertEqual(receipt["cleanupErrors"], [])
        self.assertTrue(receipt["restoreRequired"])

    # stop after one incomplete held request without release retry or database oracle
    def test_worker_current_incomplete_request_skips_release_and_verification(self):
        session_directory = self.base / "worker-incomplete"
        session_directory.mkdir()
        journal_path = session_directory / fixture.JOURNAL_NAME
        journal = self.worker_action_journal()
        admitted = self.worker_action_admission(journal)
        cassette_id = "d" * 64
        worker_id = "e" * 64
        commands = []
        waits = []
        cleanup_calls = []
        ready = {"events": [{"event": "ready"}]}

        # return the ready prefix once and fail the only held-request observation
        def wait_prefix(_journal, _marker, _config, _module, count, *_args):
            waits.append(count)
            if count == 1:
                return ready
            raise fixture.FixtureError("injected incomplete worker response")

        # admit only cassette and worker starts while retaining any release attempt
        def command(argv, **_kwargs):
            commands.append(argv[1:])
            return result()

        worker_module = SimpleNamespace(
            CASSETTE_CONFIG_CONTRACT="worker-cassette/v1",
            SCENARIO="current-weather-one-shot",
            build_cassette_spec=lambda *_args: {"kind": "cassette"},
            build_worker_spec=lambda *_args: {"kind": "worker"},
            canonical_bytes=lambda _value: b"{}\n",
            validate_network_attachment=lambda *_args: None,
            validate_network_members=lambda *_args: None,
            validate_retained_node_binding=lambda *_args: None,
        )
        db_module = SimpleNamespace(
            prepare_current_scenario=lambda *_args: {
                "latitude": 47.1,
                "launchNotAfter": "2099-01-01T00:00:00.000Z",
                "longitude": -122.2,
                "prestateSha256": "4" * 64,
                "sourceId": 17,
                "timezone": "America/Los_Angeles",
                "validAt": "2026-11-27T12:00:00-08:00",
            },
            validate_launch_current_scenario=lambda *_args: {
                "launchNotAfter": "2099-01-01T00:00:00.000Z",
            },
            verify_current_scenario=lambda *_args: self.fail(
                "database verification must not run after an incomplete response"
            ),
        )

        # return the exact helper module selected by each frozen source member
        def helper(filename, *_args):
            return worker_module if "exclusive-worker" in filename else db_module

        # allocate deterministic ids without creating either disposable container
        def create_child(_journal, _marker, suffix, *_args):
            return {"cassette": cassette_id, "worker": worker_id}[suffix]

        patchers = (
            patch.object(
                fixture,
                "validate_exclusive_source_bundle",
                return_value=dict(WORKER_PRODUCER_SOURCES),
            ),
            patch.object(fixture, "exclusive_helper", side_effect=helper),
            patch.object(fixture, "admit_worker_current", return_value=admitted),
            patch.object(
                fixture,
                "require_worker_restore",
                return_value={"fixtureId": FIXTURE_ID},
            ),
            patch.object(fixture, "replace_private_json"),
            patch.object(
                fixture,
                "read_exclusive_source",
                return_value=b"native-benchmark-open-meteo-current-cassette.mjs",
            ),
            patch.object(fixture, "write_snapshot"),
            patch.object(fixture, "read_regular_bytes", return_value=b"credential\n"),
            patch.object(fixture, "create_worker_child", side_effect=create_child),
            patch.object(fixture, "wait_cassette_prefix", side_effect=wait_prefix),
            patch.object(fixture, "inspect_network", return_value={}),
            patch.object(
                fixture,
                "exclusive_parent_module",
                return_value=SimpleNamespace(require_parent=lambda *_args: None),
            ),
            patch.object(
                fixture,
                "inspect_worker_child",
                return_value={"Id": worker_id, "State": {"Running": True}},
            ),
            patch.object(
                fixture,
                "capture_exclusive_packet",
                side_effect=lambda *_args: self.fail(
                    "resource capture must not run before the held request completes"
                ),
            ),
            patch.object(
                fixture,
                "cassette_transcript",
                side_effect=lambda *_args: self.fail(
                    "release inspection must not run for an incomplete request"
                ),
            ),
            patch.object(
                fixture,
                "wait_worker_exit",
                side_effect=lambda *_args: self.fail(
                    "process exit must not be awaited after the incomplete prefix"
                ),
            ),
            patch.object(
                fixture,
                "cleanup_worker_child",
                side_effect=lambda _journal, _marker, suffix, *_args: (
                    cleanup_calls.append(suffix)
                ),
            ),
            patch.object(
                fixture,
                "exclusive_container_records",
                side_effect=lambda *_args: self.fail(
                    "database oracle records must not be read after incompleteness"
                ),
            ),
            patch.object(
                fixture,
                "cleanup_exclusive_runtime",
                side_effect=lambda *_args: cleanup_calls.append(True) or [],
            ),
            patch.object(
                fixture,
                "remove_session_directory",
                side_effect=lambda *_args: cleanup_calls.append("removed"),
            ),
        )
        with ExitStack() as stack:
            # activate the incomplete path without performing any external action
            for patcher in patchers:
                stack.enter_context(patcher)
            receipt = fixture.run_worker_current(
                self.fixture_root,
                self.marker,
                session_directory,
                journal_path,
                journal,
                command,
            )

        self.assertEqual(waits, [1, 2])
        self.assertEqual(
            commands,
            [["start", cassette_id], ["start", worker_id]],
        )
        self.assertFalse(
            any("USR2" in argument for argv in commands for argument in argv)
        )
        self.assertEqual(cleanup_calls, ["worker", True, "removed"])
        self.assertEqual(receipt["status"], "entered-incomplete")
        self.assertIn("injected incomplete worker response", receipt["error"])
        self.assertEqual(
            journal["workerCurrentAttempt"]["state"], "failed-requires-restore"
        )
        self.assertEqual(journal["state"], "cleanup-complete")
        self.assertEqual(journal["resources"], {})

    # map the worker receipt status to an exit code and always release its lock
    def test_worker_launch_deadline_requires_same_unexpired_horizon(self):
        before = {"launchNotAfter": "2026-11-27T23:30:00.000Z"}
        fixture.require_worker_launch_deadline(
            before,
            dict(before),
            fixture.datetime.fromisoformat("2026-11-27T23:29:30.000+00:00"),
        )
        with self.assertRaisesRegex(fixture.FixtureError, "deadline expired"):
            fixture.require_worker_launch_deadline(
                before,
                dict(before),
                fixture.datetime.fromisoformat("2026-11-27T23:30:00.000+00:00"),
            )
        with self.assertRaisesRegex(fixture.FixtureError, "too near"):
            fixture.require_worker_launch_deadline(
                before,
                dict(before),
                fixture.datetime.fromisoformat("2026-11-27T23:29:30.001+00:00"),
            )
        with self.assertRaisesRegex(fixture.FixtureError, "deadline differs"):
            fixture.require_worker_launch_deadline(
                before,
                {"launchNotAfter": "2026-11-27T23:31:00.000Z"},
                fixture.datetime.fromisoformat("2026-11-27T23:29:59.999+00:00"),
            )

    # never run a child poll after the held-response observation deadline
    def test_worker_deadline_bounds_child_command_and_rejects_expiry(self):
        calls = []
        with patch.object(fixture.time, "monotonic", return_value=9.5):
            bounded = fixture.deadline_bound_command(
                lambda argv, **kwargs: calls.append((argv, kwargs["timeout"])),
                10,
                "held observation",
            )
            bounded(["mock"], timeout=60)
        self.assertEqual(calls, [(["mock"], 0.5)])
        with (
            patch.object(fixture.time, "monotonic", return_value=10),
            self.assertRaisesRegex(fixture.FixtureError, "deadline expired"),
        ):
            bounded(["mock"], timeout=60)
        self.assertEqual(len(calls), 1)

    # map the worker receipt status to an exit code and always release its lock
    def test_worker_current_action_prints_receipt_and_releases_lock(self):
        session_directory = self.base / "worker-action"
        session_directory.mkdir()
        journal_path = session_directory / fixture.JOURNAL_NAME
        args = SimpleNamespace(fixture_root=str(self.fixture_root))
        cases = (
            ("scoped-verified-requires-restore", 0),
            ("entered-incomplete", 1),
        )
        # prove both terminal receipt classes use the same locked dispatcher
        for index, (status, expected) in enumerate(cases):
            with self.subTest(status=status):
                journal = self.worker_action_journal()
                receipt = {"status": status}
                descriptor = 80 + index
                printed = []
                with (
                    patch.object(
                        fixture,
                        "locate_runtime_session",
                        return_value=(
                            self.fixture_root,
                            self.marker,
                            session_directory,
                        ),
                    ),
                    patch.object(
                        fixture, "lock_runtime_session", return_value=descriptor
                    ),
                    patch.object(
                        fixture,
                        "read_runtime_journal",
                        return_value=(journal_path, journal),
                    ),
                    patch.object(
                        fixture, "run_worker_current", return_value=receipt
                    ) as run,
                    patch(
                        "builtins.print",
                        side_effect=lambda value, printed=printed, **_kwargs: (
                            printed.append(value)
                        ),
                    ),
                    patch.object(fixture.os, "close") as close,
                ):
                    self.assertEqual(
                        fixture.worker_current(
                            args, lambda *_args, **_kwargs: result()
                        ),
                        expected,
                    )

                run.assert_called_once()
                self.assertEqual(json.loads(printed[-1]), receipt)
                close.assert_called_once_with(descriptor)

    # enforce loopback port and readiness bounds before dispatch
    def test_main_rejects_unsupported_start_bounds(self):
        with self.assertRaisesRegex(fixture.FixtureError, "outside supported bounds"):
            fixture.main(
                [
                    "start",
                    "--fixture-root",
                    "/fixture",
                    "--deployment-root",
                    "/release",
                    "--listen-port",
                    "80",
                ]
            )

    # keep API-only as default and admit only the explicit web profile
    def test_start_profile_defaults_api_only(self):
        base = [
            "start",
            "--fixture-root",
            "/fixture",
            "--deployment-root",
            "/release",
            "--listen-port",
            "13001",
        ]
        self.assertEqual(fixture.parse_args(base).profile, fixture.PROFILE_API_ONLY)
        self.assertEqual(
            fixture.parse_args([*base, "--profile", fixture.PROFILE_API_WEB]).profile,
            fixture.PROFILE_API_WEB,
        )
        self.assertEqual(fixture.parse_args(base).exclusive_resource_v2, False)
        self.assertEqual(fixture.parse_args(base).exclusive_worker_current, False)
        self.assertEqual(
            fixture.parse_args(
                [
                    *base,
                    "--profile",
                    fixture.PROFILE_API_WEB,
                    "--exclusive-resource-v2",
                ]
            ).exclusive_resource_v2,
            True,
        )
        worker = fixture.parse_args(
            [
                *base,
                "--profile",
                fixture.PROFILE_API_WEB,
                "--exclusive-resource-v2",
                "--exclusive-worker-current",
            ]
        )
        self.assertEqual(worker.exclusive_resource_v2, True)
        self.assertEqual(worker.exclusive_worker_current, True)

    # require the full API and web topology before entering exclusive v2
    def test_main_rejects_exclusive_resource_v2_without_web_profile(self):
        arguments = [
            "start",
            "--fixture-root",
            "/fixture",
            "--deployment-root",
            "/release",
            "--listen-port",
            "13001",
            "--exclusive-resource-v2",
        ]
        with (
            patch.object(fixture, "start") as start,
            self.assertRaisesRegex(fixture.FixtureError, "requires api-web"),
        ):
            fixture.main(arguments)
        start.assert_not_called()

    # require resource-v2 custody before dispatching the explicit worker profile
    def test_main_rejects_worker_current_without_exclusive_resource_v2(self):
        arguments = [
            "start",
            "--fixture-root",
            "/fixture",
            "--deployment-root",
            "/release",
            "--listen-port",
            "13001",
            "--profile",
            fixture.PROFILE_API_WEB,
            "--exclusive-worker-current",
        ]
        with (
            patch.object(fixture, "start") as start,
            self.assertRaisesRegex(
                fixture.FixtureError, "requires exclusive resource v2"
            ),
        ):
            fixture.main(arguments)
        start.assert_not_called()

    # dispatch the explicit v2 bit only when the closed topology is selected
    def test_main_dispatches_exclusive_resource_v2_with_web_profile(self):
        arguments = [
            "start",
            "--fixture-root",
            str(self.fixture_root),
            "--deployment-root",
            "/release",
            "--listen-port",
            "13001",
            "--profile",
            fixture.PROFILE_API_WEB,
            "--exclusive-resource-v2",
        ]
        observed = []

        # capture only the validated parser result without starting any runtime
        def start(arguments):
            observed.append(arguments)
            return 0

        with (
            patch.object(
                fixture, "require_path", return_value=self.fixture_root.stat()
            ),
            patch.object(fixture, "start", side_effect=start),
        ):
            self.assertEqual(fixture.main(arguments), 0)
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0].profile, fixture.PROFILE_API_WEB)
        self.assertEqual(observed[0].exclusive_resource_v2, True)

    # dispatch both admitted flags together without starting a real fixture
    def test_main_dispatches_worker_current_with_exclusive_resource_v2(self):
        arguments = [
            "start",
            "--fixture-root",
            str(self.fixture_root),
            "--deployment-root",
            "/release",
            "--listen-port",
            "13001",
            "--profile",
            fixture.PROFILE_API_WEB,
            "--exclusive-resource-v2",
            "--exclusive-worker-current",
        ]
        observed = []

        # retain only the parsed action contract at the dispatcher boundary
        def start(arguments):
            observed.append(arguments)
            return 0

        with (
            patch.object(
                fixture, "require_path", return_value=self.fixture_root.stat()
            ),
            patch.object(fixture, "start", side_effect=start),
        ):
            self.assertEqual(fixture.main(arguments), 0)

        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0].exclusive_resource_v2, True)
        self.assertEqual(observed[0].exclusive_worker_current, True)

    # dispatch the separate one-shot worker action with only its fixture identity
    def test_main_dispatches_worker_current_action(self):
        observed = []

        # retain the parsed worker action without locating a real runtime session
        def worker_current(arguments):
            observed.append(arguments)
            return 1

        with (
            patch.object(
                fixture, "require_path", return_value=self.fixture_root.stat()
            ),
            patch.object(fixture, "worker_current", side_effect=worker_current),
        ):
            self.assertEqual(
                fixture.main(
                    [
                        "worker-current",
                        "--fixture-root",
                        str(self.fixture_root),
                    ]
                ),
                1,
            )

        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0].action, "worker-current")
        self.assertEqual(observed[0].fixture_root, str(self.fixture_root))

    # validate restored fixture-only credential custody and manifest
    def test_credentials_require_restore_manifest(self):
        directory = self.fixture_root / ".restore-secrets-0123456789abcdef"
        directory.mkdir()
        digests = {}
        # create the complete fixture-only secret set
        for name in fixture.SECRET_NAMES:
            value = f"{name}-secret\n".encode()
            path = directory / name
            path.write_bytes(value)
            path.chmod(0o400)
            digests[name] = hashlib.sha256(value).hexdigest()
        manifest = "".join(f"{name}|{digests[name]}\n" for name in sorted(digests))
        handoff = {
            "credentialDirectory": str(directory),
            "credentialManifestSha256": hashlib.sha256(manifest.encode()).hexdigest(),
        }
        owner = (os.geteuid(), os.getegid())
        with (
            patch.object(fixture, "require_path") as require_path,
            patch.object(fixture, "read_regular_bytes") as read_regular,
        ):
            require_path.return_value = directory.stat()

            # return one exact secret by its fixed filename
            def secret_bytes(path, *_args, **_kwargs):
                return f"{path.name}-secret\n".encode()

            read_regular.side_effect = secret_bytes
            with patch.object(fixture, "require_canonical", return_value=directory):
                # retain the real file mode assertions
                self.assertEqual(
                    fixture.validate_credentials(handoff, self.fixture_root),
                    directory,
                )
        self.assertEqual(owner, (os.geteuid(), os.getegid()))


# run the focused suite only on direct invocation
if __name__ == "__main__":
    unittest.main()
