#!/usr/bin/env python3
"""Closed container and transcript contracts for one isolated Node current run."""

import hashlib
import json
import re
from pathlib import Path

DOCKER = "/usr/bin/docker"
FIXTURE_ID = re.compile(r"rust-rewrite-[0-9a-f]{16}")
IMAGE_REFERENCE = re.compile(r"[^\s:@/]+(?:/[^\s:@/]+)*@sha256:[0-9a-f]{64}")
SHA256 = re.compile(r"[0-9a-f]{64}")
CASSETTE_ALIAS = "worker-current-cassette"
CASSETTE_ORIGIN = f"http://{CASSETTE_ALIAS}:3002"
CASSETTE_PARENT = "docker-workload.slice"
SCENARIO = "provider.open-meteo-current.success"
# bind this first physical scenario to the retained exact predecessor observation
RETAINED_NODE_SOURCE = {
    "release": "2026.11.04-6",
    "deploymentEnvironmentSha256": "dc2b5e180bc3c1c23cbef1e1a78c23dcd7b9f69d859078a9958afd85129194fc",
    "serverImage": "ghcr.io/anstosa/weather-server@sha256:b35763ea9a8796c3f0f950ced3ef07a1162325a4504064b6b0324b7471f49da4",
    "serverImageId": "sha256:e1bbd1a76ad3683301b5270dd59e4ddb9fb3cf7493e577fbc66c8c8fa44be68a",
    "postgresImage": "postgres@sha256:3aac91d19d5b7aff4c650dddfacc1a26c436459aafd4eb51ab0bf1748e990dbb",
    "postgresImageId": "sha256:6878867d6da44d8c000a91f9ce8d31a613bdc3e26b4ae4dde11bc2e22d270458",
    "webImage": "ghcr.io/anstosa/weather-web@sha256:3b4dce6ef739e0d10d37365dbb3640aabc9a4405dfa6dbdf1f4a34cfaac7f70e",
    "webImageId": "sha256:699dfaad12ec3211fd335b1e84032f24253bf922bc1b7d300eb653c06f5d3932",
}
WORKER_COMMAND = ["node", "apps/worker/dist/worker.js", "--once"]
CASSETTE_PATH = "/run/weather-benchmark/cassette.mjs"
CASSETTE_CONFIG_PATH = "/run/weather-benchmark/cassette.json"
CASSETTE_CONFIG_CONTRACT = "weather-native-open-meteo-current-cassette/v1"
CASSETTE_EVENT_CONTRACT = "weather-native-open-meteo-current-cassette-event/v1"
CASSETTE_RECEIPT_CONTRACT = "weather-native-open-meteo-current-cassette-receipt/v1"
CASSETTE_EVENTS = (
    "ready",
    "request-accepted",
    "response-released",
    "response-finished",
    "terminal-receipt",
)
CASSETTE_EVENT_BASE = {
    "contractVersion",
    "fixtureId",
    "kind",
    "lifecycleId",
    "nativeEligible",
    "officialTarget",
    "sequence",
    "sourceId",
}
CASSETTE_EVENT_DETAILS = {
    "ready": {
        "bodySha256",
        "expectedQuery",
        "expectedQuerySha256",
        "host",
        "normalizedRecord",
        "port",
        "validAt",
    },
    "request-accepted": {"expectedQuerySha256", "request", "validAt"},
    "response-released": {"bodySha256"},
    "response-finished": {"bodyBytes", "bodySha256", "status"},
    "terminal-receipt": {"receipt"},
}
WORKER_SECRET_PATH = "/run/secrets/weather_ingest_password"
CATALOG_PATH = "/run/weather/adjustment-candidate-catalog.json"
CAPTURE_PATH = "/run/weather/adjustment-capture-epoch.json"


class WorkerCurrentError(RuntimeError):
    """Report one incomplete or drifting isolated current-worker operation."""


# enforce one closed scenario invariant
def require(condition, message):
    # fail closed on unexpected fixture controls
    if not condition:
        raise WorkerCurrentError(message)


# refuse a different installed image until its exact worker oracle is reviewed
def validate_retained_node_binding(binding):
    require(
        isinstance(binding, dict)
        and all(
            binding.get(key) == value for key, value in RETAINED_NODE_SOURCE.items()
        ),
        "exclusive worker predecessor source differs",
    )


# derive the exact one-shot name and label from the fixture identity
def identity(fixture_id, role):
    require(
        isinstance(fixture_id, str) and FIXTURE_ID.fullmatch(fixture_id),
        "fixture id differs",
    )
    roles = {
        "worker": "node-baseline-worker",
        "cassette": "node-baseline-worker-cassette",
    }
    require(role in roles, "worker fixture role differs")
    return {
        "name": f"weather-native-{fixture_id}-{role}",
        "role": roles[role],
        "labels": {
            "weather.native-benchmark.fixture-id": fixture_id,
            "weather.native-benchmark.kind": "rust-rewrite",
            "weather.native-benchmark.role": roles[role],
        },
    }


# bind one mount to the exact admitted runtime directory
def mount(session_directory, filename, destination):
    require(
        isinstance(session_directory, Path)
        and session_directory.is_absolute()
        and filename
        in {
            "weather_ingest_password",
            "adjustment-candidate-catalog.json",
            "adjustment-capture-epoch.json",
            "worker-current-cassette.mjs",
            "worker-current-cassette.json",
        },
        "worker fixture mount differs",
    )
    path = session_directory / filename
    require(
        "," not in str(path) and "\n" not in str(path), "fixture mount path differs"
    )
    return {
        "Source": str(path),
        "Destination": destination,
        "RW": False,
        "Type": "bind",
    }


# build one constrained role specification with exact limits and environment
def container_spec(fixture_id, role, network_name, image, parent, environment, mounts):
    owned = identity(fixture_id, role)
    require(
        network_name == f"weather-native-benchmark-{fixture_id}-node-api",
        "worker fixture network differs",
    )
    require(
        isinstance(image, str) and IMAGE_REFERENCE.fullmatch(image),
        "worker fixture image differs",
    )
    worker = role == "worker"
    require(
        isinstance(parent, str)
        and (
            re.fullmatch(
                r"docker-workload-weathernative[0-9a-f]{32}-app\.slice", parent
            )
            if worker
            else parent == CASSETTE_PARENT
        ),
        "worker fixture parent differs",
    )
    memory = 256 if worker else 128
    cpus = "0.5" if worker else "0.25"
    pids = 96 if worker else 32
    argv = [
        DOCKER,
        "create",
        "--pull",
        "never",
        "--name",
        owned["name"],
        "--network",
        network_name,
        "--cgroup-parent",
        parent,
        "--restart",
        "no",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        str(pids),
        "--memory",
        f"{memory}m",
        "--cpus",
        cpus,
        "--user",
        "10002:10002",
        "--log-driver",
        "json-file",
        "--log-opt",
        "max-file=3",
        "--log-opt",
        "max-size=10m",
        "--tmpfs",
        "/tmp:size=32m,mode=1777",
        "--no-healthcheck",
    ]
    # retain production worker initialization and reservation only for the measured role
    if worker:
        argv.extend(["--init", "--memory-reservation", "96m"])
    else:
        argv.extend(["--network-alias", CASSETTE_ALIAS, "--entrypoint", "node"])
    # retain each closed ownership label in stable order
    for name, value in sorted(owned["labels"].items()):
        argv.extend(["--label", f"{name}={value}"])
    # mount only the fixture-owned snapshots
    for item in mounts:
        argv.extend(
            [
                "--mount",
                f"type=bind,src={item['Source']},dst={item['Destination']},readonly",
            ]
        )
    # set only the exact controlled environment entries
    for name, value in sorted(environment.items()):
        argv.extend(["--env", f"{name}={value}"])
    commands = WORKER_COMMAND if worker else [CASSETTE_PATH]
    argv.extend([image, *commands])
    return {
        **owned,
        "argv": argv,
        "command": commands,
        "environment": environment,
        "image": image,
        "init": worker,
        "memoryBytes": memory * 1024 * 1024,
        "memoryReservationBytes": 96 * 1024 * 1024 if worker else 0,
        "mounts": mounts,
        "nanoCpus": 500_000_000 if worker else 250_000_000,
        "networkName": network_name,
        "parent": parent,
        "pidsLimit": pids,
    }


# build the exact installed Node worker command for the isolated database
def build_worker_spec(
    fixture_id,
    network_name,
    image,
    parent,
    session_directory,
    database_name,
    instance,
    installed_environment,
):
    require(database_name == "weather", "worker fixture database name differs")
    require(
        isinstance(instance, str)
        and re.fullmatch(r"native-current-[0-9a-f]{32}", instance),
        "worker fixture instance differs",
    )
    require(
        isinstance(installed_environment, dict)
        and re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}",
            installed_environment.get("WEATHER_RELEASE", ""),
        ),
        "worker fixture release differs",
    )
    variables = {
        "WEATHER_DATABASE_APPLICATION_NAME": instance,
        "WEATHER_DATABASE_HOST": "postgres",
        "WEATHER_DATABASE_PORT": "5432",
        "WEATHER_DATABASE_NAME": database_name,
        "WEATHER_DATABASE_SSL": "false",
        "WEATHER_DATABASE_LOCK_TIMEOUT_MS": "10000",
        "WEATHER_DATABASE_STATEMENT_TIMEOUT_MS": "30000",
        "WEATHER_DATABASE_USER": "weather_ingest",
        "WEATHER_DATABASE_PASSWORD_FILE": WORKER_SECRET_PATH,
        "WEATHER_FORECAST_ADJUSTMENT_TEMPERATURE_CANARY_KILL_SWITCH": "0",
        "WEATHER_RAIN_COLLECTION_ENABLED": "0",
        "WEATHER_OPEN_METEO_COMPATIBILITY_ORIGIN": CASSETTE_ORIGIN,
        "WEATHER_SITE_CONFIG_PATH": "/opt/weather/config/sites/ballydidean.json",
        "WEATHER_WORKER_INSTANCE": instance,
        "WEATHER_RELEASE": installed_environment["WEATHER_RELEASE"],
        "WEATHER_MIGRATION_AUTHORIZATION_HISTORY_SHA256": installed_environment.get(
            "WEATHER_MIGRATION_AUTHORIZATION_HISTORY_SHA256", ""
        ),
        "WEATHER_MIGRATION_AUTHORIZATION_RELEASE": installed_environment.get(
            "WEATHER_MIGRATION_AUTHORIZATION_RELEASE", ""
        ),
    }
    mounts = [
        mount(session_directory, "weather_ingest_password", WORKER_SECRET_PATH),
        mount(session_directory, "adjustment-candidate-catalog.json", CATALOG_PATH),
        mount(session_directory, "adjustment-capture-epoch.json", CAPTURE_PATH),
    ]
    return container_spec(
        fixture_id, "worker", network_name, image, parent, variables, mounts
    )


# build a separate unmeasured harness on the same internal network
def build_cassette_spec(fixture_id, network_name, image, session_directory):
    mounts = [
        mount(session_directory, "worker-current-cassette.mjs", CASSETTE_PATH),
        mount(session_directory, "worker-current-cassette.json", CASSETTE_CONFIG_PATH),
    ]
    return container_spec(
        fixture_id, "cassette", network_name, image, CASSETTE_PARENT, {}, mounts
    )


# parse one closed environment assignment list without leaking values
def environment_map(entries):
    require(isinstance(entries, list), "container environment is unavailable")
    result = {}
    # reject duplicate or malformed assignments
    for entry in entries:
        require(
            isinstance(entry, str) and "=" in entry, "container environment differs"
        )
        key, value = entry.split("=", 1)
        require(
            re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) and key not in result,
            "container environment differs",
        )
        result[key] = value
    return result


# validate post-create isolation and exact inherited image execution controls
def validate_container(spec, record, image_record, controller):
    host = controller.validate_host_constraints(
        record,
        spec["networkName"],
        spec["memoryBytes"],
        spec["nanoCpus"],
        spec["pidsLimit"],
    )
    config = record.get("Config")
    image_config = image_record.get("Config")
    require(
        isinstance(config, dict) and isinstance(image_config, dict),
        "worker fixture config is unavailable",
    )
    base_environment = environment_map(image_config.get("Env"))
    require(
        not any(name.startswith("WEATHER_") for name in base_environment),
        "installed image has unexpected Weather environment",
    )
    expected_environment = {**base_environment, **spec["environment"]}
    expected_entrypoint = image_config.get("Entrypoint") if spec["init"] else ["node"]
    require(
        isinstance(expected_entrypoint, list) and expected_entrypoint,
        "installed image entrypoint is unavailable",
    )
    require(
        config.get("Image") == spec["image"]
        and config.get("User") == "10002:10002"
        and config.get("Cmd") == spec["command"]
        and config.get("Entrypoint") == expected_entrypoint
        and environment_map(config.get("Env")) == expected_environment
        and host.get("CgroupParent") == spec["parent"]
        and host.get("MemoryReservation") == spec["memoryReservationBytes"]
        and host.get("Privileged") is False
        and host.get("PublishAllPorts") is False
        and host.get("PortBindings") in ({}, None)
        and (
            host.get("Init") is True
            if spec["init"]
            else host.get("Init") in (False, None)
        ),
        "worker fixture container execution or isolation differs",
    )
    mounts = record.get("Mounts")
    require(
        isinstance(mounts, list) and len(mounts) == len(spec["mounts"]),
        "worker fixture mount count differs",
    )
    # compare the exact mount controls without retaining any mounted content
    observed = [
        {key: value.get(key) for key in ("Source", "Destination", "RW", "Type")}
        for value in mounts
        if isinstance(value, dict)
    ]

    # compare only stable mount identity fields
    def key(value):
        return json.dumps(value, sort_keys=True)

    require(
        sorted(observed, key=key) == sorted(spec["mounts"], key=key),
        "worker fixture mounts differ",
    )
    # reject any additional network even before the container starts
    validate_network_attachment(record, spec["networkName"])


# prove that one child cannot reach a second attached Docker network
def validate_network_attachment(record, network_name, network_id=None):
    settings = record.get("NetworkSettings")
    networks = settings.get("Networks") if isinstance(settings, dict) else None
    require(
        isinstance(networks, dict)
        and set(networks) == {network_name}
        and isinstance(networks[network_name], dict),
        "worker fixture container network attachment differs",
    )
    # bind the live endpoint to the exact admitted internal-network id
    if network_id is not None:
        endpoint = networks[network_name]
        require(
            endpoint.get("NetworkID") == network_id
            and isinstance(endpoint.get("EndpointID"), str)
            and re.fullmatch(r"[0-9a-f]{64}", endpoint["EndpointID"]),
            "worker fixture live endpoint differs",
        )


# require the running fixture network to contain only the exact owned endpoints
def validate_network_members(record, expected_ids):
    containers = record.get("Containers")
    require(
        isinstance(containers, dict) and set(containers) == set(expected_ids),
        "worker fixture network membership differs",
    )


# encode one canonical cross-language receipt object
def canonical_bytes(value):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    ).encode("utf-8")


# validate one ordered prefix of the actual held-response transcript
def parse_cassette_transcript(raw, config):
    require(
        isinstance(raw, bytes) and len(raw) <= 64 * 1024,
        "cassette transcript exceeded its fixed bound",
    )
    # accept no events only while the process is still starting
    if not raw:
        return {
            "events": [],
            "rawSha256": hashlib.sha256(raw).hexdigest(),
            "rawJsonl": "",
        }
    require(raw.endswith(b"\n"), "cassette transcript ended mid-event")
    try:
        events = [
            json.loads(line)
            for line in raw.decode("utf-8", errors="strict").splitlines()
        ]
    except (UnicodeError, ValueError) as error:
        raise WorkerCurrentError("cassette transcript is not complete JSONL") from error
    require(0 < len(events) <= len(CASSETTE_EVENTS), "cassette event count differs")
    # require the exact common identity and chronological event prefix
    for index, event in enumerate(events):
        require(isinstance(event, dict), "cassette event is not an object")
        kind = event.get("kind")
        require(kind != "failure", "cassette terminated without a complete response")
        require(
            kind == CASSETTE_EVENTS[index]
            and set(event) == CASSETTE_EVENT_BASE | CASSETTE_EVENT_DETAILS[kind]
            and event.get("contractVersion") == CASSETTE_EVENT_CONTRACT
            and event.get("fixtureId") == config["fixtureId"]
            and event.get("lifecycleId") == config["lifecycleId"]
            and event.get("sourceId") == config["sourceId"]
            and type(event.get("sequence")) is int
            and event["sequence"] == index
            and event.get("nativeEligible") is False
            and event.get("officialTarget") is None,
            "cassette event identity or order differs",
        )
    ready = events[0]
    require(
        ready["host"] == "0.0.0.0"
        and ready["port"] == 3002
        and ready["validAt"] == config["validAt"]
        and isinstance(ready["bodySha256"], str)
        and SHA256.fullmatch(ready["bodySha256"])
        and isinstance(ready["expectedQuery"], dict)
        and ready["expectedQuerySha256"]
        == hashlib.sha256(canonical_bytes(ready["expectedQuery"])).hexdigest()
        and isinstance(ready["normalizedRecord"], dict)
        and ready["normalizedRecord"].get("sourceId") == config["sourceId"]
        and ready["normalizedRecord"].get("validAt") == config["validAt"],
        "cassette ready source receipt differs",
    )
    # bind the held request to the ready evidence before permitting release
    if len(events) >= 2:
        accepted = events[1]
        request = accepted["request"]
        require(
            isinstance(request, dict)
            and request.get("method") == "GET"
            and request.get("path") == "/v1/forecast"
            and request.get("query") == ready["expectedQuery"]
            and accepted["expectedQuerySha256"] == ready["expectedQuerySha256"]
            and accepted["validAt"] == config["validAt"],
            "cassette accepted request differs",
        )
    # bind the response release to the same exact body
    if len(events) >= 3:
        require(
            events[2]["bodySha256"] == ready["bodySha256"],
            "cassette release body differs",
        )
    # require the complete full response record before trusting a terminal receipt
    if len(events) >= 4:
        finished = events[3]
        require(
            finished["bodySha256"] == ready["bodySha256"]
            and finished["status"] == 200
            and type(finished["bodyBytes"]) is int
            and 0 < finished["bodyBytes"] <= 4096,
            "cassette finished response differs",
        )
    # bind the final receipt to its own retained exact events
    if len(events) == 5:
        receipt = events[4]["receipt"]
        require(
            isinstance(receipt, dict)
            and set(receipt)
            == {
                "contractVersion",
                "fixtureId",
                "lifecycleId",
                "nativeEligible",
                "officialTarget",
                "request",
                "requestCount",
                "response",
                "responseFinished",
                "sourceId",
                "validAt",
            }
            and receipt["contractVersion"] == CASSETTE_RECEIPT_CONTRACT
            and receipt["fixtureId"] == config["fixtureId"]
            and receipt["lifecycleId"] == config["lifecycleId"]
            and receipt["sourceId"] == config["sourceId"]
            and receipt["validAt"] == config["validAt"]
            and receipt["nativeEligible"] is False
            and receipt["officialTarget"] is None
            and receipt["requestCount"] == 1
            and receipt["responseFinished"] is True
            and receipt["request"]
            == {**events[1]["request"], "querySha256": ready["expectedQuerySha256"]}
            and receipt["response"]
            == {
                "bodyBytes": events[3]["bodyBytes"],
                "bodySha256": ready["bodySha256"],
                "normalizedRecord": ready["normalizedRecord"],
                "status": 200,
            },
            "cassette terminal receipt differs from the retained events",
        )
    return {
        "events": events,
        "rawSha256": hashlib.sha256(raw).hexdigest(),
        "rawJsonl": raw.decode("utf-8"),
    }
