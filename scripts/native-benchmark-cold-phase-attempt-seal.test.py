#!/usr/bin/env python3
"""Exercise the closed cold-phase attempt seal without host side effects."""

import base64
import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SCRIPT = Path(__file__).with_name("native-benchmark-cold-phase-attempt-seal.py")
SPEC = importlib.util.spec_from_file_location("cold_phase_attempt_seal", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
CONTROLLER_SCRIPT = Path(__file__).with_name(
    "native-benchmark-fresh-cold-controller.py"
)
CONTROLLER_SPEC = importlib.util.spec_from_file_location(
    "fresh_cold_controller_for_attempt_seal", CONTROLLER_SCRIPT
)
CONTROLLER = importlib.util.module_from_spec(CONTROLLER_SPEC)
CONTROLLER_SPEC.loader.exec_module(CONTROLLER)

FIXTURE_ID = "rust-rewrite-d2f5a81e164c7b2e"
PHASE_GATE = "phase-owned-ordered-nonpromotable"
NON_DB_ATTEMPT = (
    "planned-functional-v4-r2:run-slot-01:1121:edge.viewer-context:"
    "application-cache-cold"
)
DB_ATTEMPT = "planned-functional-v4-r2:run-slot-01:1161:api.current:db-os-cold"
LIFECYCLE_ID = f"{FIXTURE_ID}:" + "1" * 32
SLICE_SHA256 = "2" * 64
LIVE_RECEIPT_SHA256 = "3" * 64
KNOWN_HOSTS_SHA256 = "4" * 64


# encode one controller-compatible canonical JSON document
def canonical(value):
    return (
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode()


# encode one target-produced compact output document
def target_compact(value):
    return (json.dumps(value, sort_keys=True) + "\n").encode()


# encode one target-produced indented output document
def target_indented(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


# encode one controller transport frame
def transport_frame(value):
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + "\n"
    ).encode()


# calculate one exact test byte digest
def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


# publish one private regular fixture member
def write_private(path, raw):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(0o600)


# publish one canonical private JSON fixture member
def write_json(path, value):
    write_private(path, canonical(value))


# replace the recursive seal after an intentional fixture change
def reseal(root):
    members = []
    # retain every recursive regular fixture member except the seal itself
    for path in root.rglob("*"):
        # leave directory and seal identities outside their own member set
        if path.is_dir() or path.relative_to(root).as_posix() == "SHA256SUMS":
            continue
        raw = path.read_bytes()
        members.append((path.relative_to(root).as_posix(), sha256(raw)))
    seal = "".join(f"{digest}  {name}\n" for name, digest in sorted(members)).encode(
        "ascii"
    )
    write_private(root / "SHA256SUMS", seal)


# construct one exact installed-source binding
def source_binding():
    return {
        "candidateCatalogSha256": "5" * 64,
        "captureEpochSha256": "6" * 64,
        "currentReleaseStateSha256": "7" * 64,
        "deploymentEnvironmentSha256": "8" * 64,
        "markerSha256": "9" * 64,
        "postgresImage": "weather/postgres@sha256:" + "a" * 64,
        "postgresImageId": "sha256:" + "b" * 64,
        "producerSourceSha256s": {
            "native-benchmark-exclusive-parent-resources.py": "c" * 64,
            "native-benchmark-exclusive-parent-slices.py": "d" * 64,
            "native-benchmark-live-observation.py": "d" * 64,
            "native-benchmark-node-api.py": "e" * 64,
            "native-benchmark-retention-extension.py": "f" * 64,
            "native-benchmark-service-resources.py": "e" * 64,
        },
        "release": "2026.11.04-6",
        "restoreHandoffSha256": "f" * 64,
        "serverImage": "weather/server@sha256:" + "1" * 64,
        "serverImageId": "sha256:" + "2" * 64,
        "webImage": "weather/web@sha256:" + "3" * 64,
        "webImageId": "sha256:" + "4" * 64,
    }


# construct one canonical schedule attempt row
def attempt_row(attempt_id):
    operation_id = attempt_id.split(":")[-2]
    stratum = attempt_id.rsplit(":", 1)[-1]
    path = (
        "/api/v1/sites/ballydidean/current"
        if operation_id == "api.current"
        else "/edge/viewer-context"
    )
    return {
        "attemptId": attempt_id,
        "body": None,
        "expectedStatuses": [200],
        "headers": {},
        "method": "GET",
        "operationId": operation_id,
        "path": path,
        "runSlotId": "run-slot-01",
        "stratum": stratum,
        "timeoutMs": 30000,
    }


# construct one outer phase-owned v2 grant
def phase_grant(attempt_id, proof_kind, binding, row):
    return {
        "attemptId": attempt_id,
        "attemptRowSha256": sha256(canonical(row)),
        "contractVersion": "weather-native-fresh-cold-phase-grant/v2",
        "fixtureId": FIXTURE_ID,
        "liveReceiptSha256": LIVE_RECEIPT_SHA256,
        "nativeEligible": False,
        "officialTarget": None,
        "ordinal": 1,
        "phaseGate": PHASE_GATE,
        "phasePlanSha256": "5" * 64,
        "previousReceiptSha256": "6" * 64,
        "proofKind": proof_kind,
        "sourceBindingSha256": sha256(canonical(binding)),
        "stratum": attempt_id.rsplit(":", 1)[-1],
    }


# construct one exact packet wrapper around a physical resource wave
def resource_packet(ordinal, phase, previous, binding):
    binding_sha = sha256(canonical(binding))
    wave = {
        "authority": {"physicalCapture": True},
        "collectorBindings": {
            "exclusiveCollectorSha256": binding["producerSourceSha256s"][
                "native-benchmark-exclusive-parent-resources.py"
            ],
            "ambientPrimitiveSha256": binding["producerSourceSha256s"][
                "native-benchmark-service-resources.py"
            ],
            "liveObservationHelperSha256": binding["producerSourceSha256s"][
                "native-benchmark-live-observation.py"
            ],
        },
        "fixtureId": FIXTURE_ID,
        "lifecycleId": LIFECYCLE_ID,
        "phase": phase,
        "sliceRecordSha256": SLICE_SHA256,
    }
    packet = {
        "contractVersion": "weather-native-exclusive-parent-resource-packet/v2",
        "fixtureId": FIXTURE_ID,
        "lifecycleId": LIFECYCLE_ID,
        "nativeEligible": False,
        "officialTarget": None,
        "ordinal": ordinal,
        "phase": phase,
        "previousPacketSha256": previous,
        "sourceBindingSha256": binding_sha,
        "wave": wave,
    }
    digest = sha256(canonical(packet))
    return {"packet": packet, "packetSha256": digest}, digest, wave


# construct exact target-produced raw start and stop documents
def raw_lifecycle(binding):
    opening, opening_sha, opening_wave = resource_packet(0, "opening", None, binding)
    ready, ready_sha, ready_wave = resource_packet(1, "ready", opening_sha, binding)
    terminal, _terminal_sha, terminal_wave = resource_packet(
        2, "terminal", ready_sha, binding
    )
    start = {
        "activeEnvironmentTarget": "blueberry",
        "apiContainerId": "a" * 64,
        "apiContainerName": "weather-native-api",
        "apiInternalHostHealth": "healthy",
        "apiInternalIPv4": "172.30.0.3",
        "apiInternalNetworkEndpointId": "b" * 64,
        "apiInternalOrigin": "http://172.30.0.3:3001",
        "apiInternalPort": 3001,
        "apiInternalSubnet": "172.30.0.0/24",
        "candidateCatalogSha256": binding["candidateCatalogSha256"],
        "captureEpochSha256": binding["captureEpochSha256"],
        "contractVersion": "weather-native-node-api/v1",
        "currentReleaseStateSha256": binding["currentReleaseStateSha256"],
        "deploymentEnvironmentSha256": binding["deploymentEnvironmentSha256"],
        "deploymentRoot": "/opt/weather/current",
        "exclusiveResourceV2": {
            "lifecycleId": LIFECYCLE_ID,
            "nativeEligible": False,
            "officialTarget": None,
            "packets": [opening, ready],
            "parentAdmission": {"state": "active"},
            "sourceBinding": binding,
            "workerIncluded": False,
        },
        "fixtureId": FIXTURE_ID,
        "fixtureRoot": f"/var/lib/weather-native-benchmark/{FIXTURE_ID}",
        "hostLoopbackOrigin": None,
        "hostLoopbackPublicationVerified": False,
        "maintenanceListenerConfigured": False,
        "migrationExecuted": False,
        "networkId": "c" * 64,
        "networkName": "weather-native-network",
        "postgresContainerId": "d" * 64,
        "postgresContainerName": "weather-native-postgres",
        "postgresImage": binding["postgresImage"],
        "postgresImageId": binding["postgresImageId"],
        "profile": "api-web",
        "release": binding["release"],
        "restoreHandoffSha256": binding["restoreHandoffSha256"],
        "serverImage": binding["serverImage"],
        "serverImageId": binding["serverImageId"],
        "startedAt": "2026-11-28T18:00:00Z",
        "volumeDevice": "/dev/loop1",
        "volumeName": f"weather-native-benchmark-{FIXTURE_ID}-slot-01",
        "webContainerId": "e" * 64,
        "webContainerName": "weather-native-web",
        "webImage": binding["webImage"],
        "webImageId": binding["webImageId"],
        "webInternalHostHealth": "healthy",
        "webInternalIPv4": "172.30.0.4",
        "webInternalNetworkEndpointId": "f" * 64,
        "webInternalOrigin": "http://172.30.0.4:3000",
        "webInternalPort": 3000,
        "webInternalSubnet": "172.30.0.0/24",
        "webMapProviderAvailable": False,
        "webMapProviderStatus": "unavailable-no-credentials-or-egress",
        "webOrdinaryPagePrefetched": False,
        "webProductionMountsUsed": False,
        "webReadinessPaths": ["/api/v1/health"],
        "workerExecuted": False,
    }
    stop = {
        "contractVersion": "weather-native-node-api/v1",
        "exclusiveResourceV2": {
            "captureError": None,
            "nativeEligible": False,
            "officialTarget": None,
            "parentCleanup": {"state": "removed"},
            "terminalPacket": terminal,
            "workerIncluded": False,
        },
        "fixtureId": FIXTURE_ID,
        "status": "stopped",
        "stoppedAt": "2026-11-28T18:00:04Z",
    }
    assert set(start) == MODULE.RAW_START_KEYS
    return start, stop, [opening_wave, ready_wave, terminal_wave]


# calculate the exact cleanup identity projected by the controller
def cleanup_identity(start):
    fields = (
        "fixtureId",
        "networkId",
        "apiContainerId",
        "postgresContainerId",
        "apiInternalNetworkEndpointId",
        "webContainerId",
        "webInternalNetworkEndpointId",
    )
    return {field: start[field] for field in fields}


# construct one full target-side non-database prestart projection
def prestart_projection(attempt_id, grant, start, start_raw):
    cleanup = cleanup_identity(start)
    observation = {
        "closedAt": "2026-11-28T18:00:01.200Z",
        "contractVersion": "weather-native-exclusive-http-prestart-observation/v1",
        "openedAt": "2026-11-28T18:00:01.100Z",
        "phase": "workload",
        "sliceRecordSha256": SLICE_SHA256,
        "waveSha256": "7" * 64,
    }
    roles = {}
    role_values = {
        "api": (
            start["apiContainerId"],
            start["apiContainerName"],
            start["serverImageId"],
            101,
        ),
        "postgres": (
            start["postgresContainerId"],
            start["postgresContainerName"],
            start["postgresImageId"],
            102,
        ),
        "web": (
            start["webContainerId"],
            start["webContainerName"],
            start["webImageId"],
            103,
        ),
    }
    # retain all exact process role identities
    for name, (container_id, container_name, image_id, pid) in role_values.items():
        roles[name] = {
            "binding": {"role": name},
            "containerId": container_id,
            "imageId": image_id,
            "name": container_name,
            "pid": pid,
            "running": True,
            "startedAt": "2026-11-28T18:00:00.500Z",
        }
    process_identity = {
        "contractVersion": "weather-native-exclusive-http-process-identity/v1",
        "fixtureId": FIXTURE_ID,
        "lifecycleId": LIFECYCLE_ID,
        "prestartObservationSha256": observation["waveSha256"],
        "roles": roles,
    }
    api = {
        "bridgeIpv4": start["webInternalIPv4"],
        "cleanupIdentitySha256": sha256(canonical(cleanup)[:-1]),
        "endpointIdSha256": sha256(start["webInternalNetworkEndpointId"].encode()),
        "networkIdSha256": sha256(start["networkId"].encode()),
        "port": 3000,
        "processIdentitySha256": sha256(canonical(process_identity)),
        "readyAt": "2026-11-28T18:00:02.000Z",
        "startedAt": "2026-11-28T18:00:00.000Z",
    }
    proof = {
        "attemptId": attempt_id,
        "cleanupIdentitySha256": api["cleanupIdentitySha256"],
        "completedAt": "2026-11-28T18:00:01.500Z",
        "contractVersion": "weather-backend-native-exclusive-prestart-proof/v1",
        "fixtureId": FIXTURE_ID,
        "openingPacketSha256": start["exclusiveResourceV2"]["packets"][0][
            "packetSha256"
        ],
        "processIdentitySha256": api["processIdentitySha256"],
        "profile": "api-web",
        "rawStartSha256": sha256(start_raw),
        "readyPacketSha256": start["exclusiveResourceV2"]["packets"][1]["packetSha256"],
        "sliceRecordSha256": SLICE_SHA256,
        "sourceBindingSha256": grant["sourceBindingSha256"],
        "sourceReceiptSha256": grant["liveReceiptSha256"],
        "stratum": "application-cache-cold",
        "webOrdinaryPagePrefetched": False,
        "webProductionMountsUsed": False,
        "webReadinessPaths": ["/api/v1/health"],
    }
    projection = {
        "api": api,
        "attemptId": attempt_id,
        "authority": {
            "nativeEligible": False,
            "officialTarget": None,
            "promotable": False,
            "reason": "prestart custody is not workload receipt authority",
        },
        "cleanupIdentity": cleanup,
        "containerIdentities": process_identity,
        "contractVersion": "weather-native-exclusive-http-prestart-raw-projection/v1",
        "custody": {
            "handoffSha256": sha256(start_raw),
            "journalSha256": "8" * 64,
            "openingPacketSha256": proof["openingPacketSha256"],
            "readyPacketSha256": proof["readyPacketSha256"],
            "sliceRecordSha256": SLICE_SHA256,
            "sourceBindingSha256": grant["sourceBindingSha256"],
        },
        "fixtureId": FIXTURE_ID,
        "lifecycleId": LIFECYCLE_ID,
        "prestartObservation": observation,
        "prestartProof": proof,
        "stratum": "application-cache-cold",
    }
    prepared = {
        "api": api,
        "attemptId": attempt_id,
        "fixtureId": FIXTURE_ID,
        "prestartProof": proof,
        "sourceReceiptSha256": grant["liveReceiptSha256"],
        "type": "prepared",
    }
    return projection, prepared


# construct one complete producer-shaped DB cold proof
def cold_proof():
    volume_names = [
        f"weather-native-benchmark-{FIXTURE_ID}-slot-{ordinal:02d}"
        for ordinal in range(1, 6)
    ]
    mount = f"/var/lib/weather-native-benchmark/{FIXTURE_ID}/mnt"
    return {
        "completedAt": "2026-11-28T18:00:00.000Z",
        "contractVersion": "weather-page-d-loop-cold-proof/v1",
        "inner": {
            "completedAt": "2026-11-28T17:59:59.500Z",
            "completedFiles": 2,
            "fadviseCompleted": True,
            "fallbackUsed": False,
            "mincoreCompleted": True,
            "startedAt": "2026-11-28T17:59:59.000Z",
            "totalPages": 10,
            "totalResidentAfter": 0,
        },
        "outer": {
            "backingFileBytes": 4096,
            "completedAt": "2026-11-28T18:00:00.000Z",
            "completedFiles": 1,
            "fadviseCompleted": True,
            "fallbackUsed": False,
            "mincoreCompleted": True,
            "startedAt": "2026-11-28T17:59:59.500Z",
            "totalPages": 1,
            "totalResidentAfter": 0,
        },
        "startedAt": "2026-11-28T17:59:59.000Z",
        "storageIdentity": {
            "backingFile": f"/var/lib/weather-native-benchmark/{FIXTURE_ID}/fixture.ext4",
            "backingFileBytes": 4096,
            "loopDevice": "/dev/loop1",
            "loopUuid": "12345678-1234-1234-1234-123456789abc",
            "mount": mount,
            "mountSource": "/dev/loop1",
            "volumeNames": volume_names,
        },
        "target": {
            "fileCount": 2,
            "inventoryAfterSha256": "9" * 64,
            "inventoryBeforeSha256": "9" * 64,
            "pgdataRoot": f"{mount}/docker-volumes/{volume_names[0]}",
            "postmasterPidAbsent": True,
            "totalBytes": 2048,
            "volumeName": volume_names[0],
        },
        "volumes": [{"name": name, "runningAttachments": []} for name in volume_names],
    }


# construct one DB prepared packet from the raw start
def db_prepared(attempt_id, grant, start, start_raw):
    cleanup = cleanup_identity(start)
    return {
        "api": {
            "bridgeIpv4": start["apiInternalIPv4"],
            "cleanupIdentitySha256": sha256(canonical(cleanup)[:-1]),
            "endpointIdSha256": sha256(start["apiInternalNetworkEndpointId"].encode()),
            "networkIdSha256": sha256(start["networkId"].encode()),
            "port": 3001,
            "processIdentitySha256": sha256(start_raw),
            "readyAt": "2026-11-28T18:00:02.000Z",
            "startedAt": "2026-11-28T18:00:00.000Z",
        },
        "attemptId": attempt_id,
        "fixtureId": FIXTURE_ID,
        "sourceReceiptSha256": grant["liveReceiptSha256"],
        "type": "prepared",
    }


# construct the exact source comparison policy
def comparison_policy():
    return {
        "approvedBaselineSummarySha256": MODULE.APPROVED_WARM_SUMMARY_SHA256,
        "approvedObservedPauseBoundaries": [1840, 2990, 4160, 5203, 5205, 5400],
        "approvedObservedPauseDurationMs": 252987,
        "approvedPausePolicy": MODULE.APPROVED_PAUSE_POLICY,
        "approvedProcessBoundaryAfterAttempt": 741,
        "comparisonEligible": False,
        "limitation": MODULE.COMPARISON_LIMITATION,
        "matchedPolicy": MODULE.APPROVED_MATCHED_POLICY,
        "requiredProcessSegments": 2,
    }


# construct one source-shaped terminal result and its cleaned packet
def terminal_result(
    attempt_id,
    grant,
    row,
    prepared,
    source_proof,
    *,
    http_error=False,
    http_error_status=503,
):
    spec = MODULE._attempt_spec(attempt_id)
    proof_raw = canonical(source_proof)
    proof_sha = sha256(proof_raw)
    cleaned = {
        "attemptId": attempt_id,
        "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
        "fixtureId": FIXTURE_ID,
        "stoppedAt": "2026-11-28T18:00:04.000Z",
        "type": "cleaned",
    }
    fixture_authority = {
        "contractVersion": "weather-backend-performance-direct-fixture-authority/v1",
        "fixtureId": FIXTURE_ID,
        "origin": "http://127.0.0.1:13001/",
        "sourceReceiptSha256": grant["liveReceiptSha256"],
    }
    lifecycle = {
        "attemptId": attempt_id,
        "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
        "contractVersion": "weather-backend-performance-direct-fixture-lifecycle/v1",
        "fixtureAuthoritySha256": sha256(canonical(fixture_authority)),
        "processIdentitySha256": prepared["api"]["processIdentitySha256"],
        "readyAt": prepared["api"]["readyAt"],
        "startedAt": prepared["api"]["startedAt"],
    }
    physical_proof = {
        "attemptId": attempt_id,
        "completedAt": source_proof["completedAt"],
        "contractVersion": "weather-backend-performance-direct-physical-proof/v1",
        "sourceContractVersion": source_proof["contractVersion"],
        "sourceProof": source_proof,
        "sourceProofSha256": proof_sha,
    }
    preparation = {
        "fixtureAuthoritySha256": lifecycle["fixtureAuthoritySha256"],
        "lifecycleSha256": sha256(canonical(lifecycle)),
        "physicalProofSha256": sha256(canonical(physical_proof)),
        "sourceProofSha256": proof_sha,
    }
    workload = {
        "attempts": [row],
        "functionalDefinitionSha256": MODULE.FUNCTIONAL_DEFINITION_SHA256,
        "functionalScheduleVersion": MODULE.FUNCTIONAL_SCHEDULE_VERSION,
        "maximumResponseBytes": 16 * 1024 * 1024,
        "workloadSha256": MODULE.WORKLOAD_SHA256,
    }
    binding = {
        "contractVersion": "weather-backend-performance-direct-binding/v1",
        "directConfiguration": {
            "attempts": [row],
            "baseUrl": "http://127.0.0.1:13001/",
            "contractVersion": "weather-backend-performance-direct-input/v1",
            "generation": "node-v1",
            "maximumResponseBytes": 16 * 1024 * 1024,
            "resourceInterval": None,
            "role": "baseline",
            "runId": ("native-cold-" + attempt_id.replace(":", "."))[:128],
        },
        "executionClass": "caller-supplied-origin-read-only-http",
        "role": "baseline",
        "workloadIdentity": {
            "algorithm": "SHA-256",
            "value": sha256(canonical(workload)[:-1]),
        },
        "workloadSource": {
            "functionalDefinitionSha256": MODULE.FUNCTIONAL_DEFINITION_SHA256,
            "functionalScheduleVersion": MODULE.FUNCTIONAL_SCHEDULE_VERSION,
            "selectedAttemptCount": 1,
            "workloadSha256": MODULE.WORKLOAD_SHA256,
        },
    }
    category = "error" if http_error else "completed"
    terminal_counts = {"completed": 0, "error": 0, "timeout": 0}
    terminal_counts[category] = 1
    attempt = {
        "attemptId": attempt_id,
        "elapsedNanoseconds": 1_000_000,
        "errorCategory": "http" if http_error else None,
        "httpStatus": http_error_status if http_error else row["expectedStatuses"][0],
        "operationId": spec["operationId"],
        "preparationClassification": spec["preparationClassification"],
        "requestBodyBytes": 0,
        "responseBodyBytes": 2,
        "runSlotId": "run-slot-01",
        "semanticClassification": "status-only"
        if http_error
        else "complete-html-or-json",
        "stratum": spec["stratum"],
        "terminalCategory": category,
    }
    result = {
        "attempts": [attempt],
        "binding": binding,
        "completedAt": "2026-11-28T18:00:03.500Z",
        "comparison": comparison_policy(),
        "contractVersion": "weather-backend-performance-direct-native-http-client/v1",
        "nativeEligibility": "requires-external-proof-adjudication",
        "operationReceipts": [
            {
                "attemptDenominator": {
                    "observedAttempts": 1,
                    "plannedAttempts": 1,
                },
                "evidenceClass": "physical-http-unadjudicated",
                "nativeEligible": False,
                "operationStratum": {
                    "observedAttempts": 1,
                    "operationId": spec["operationId"],
                    "stratum": spec["stratum"],
                },
                "sourceBinding": {
                    "preparationEvidenceSha256": sha256(canonical([preparation])),
                    "sourceAttemptIds": [attempt_id],
                },
                "terminalCounts": terminal_counts,
            }
        ],
        "policy": {
            "concurrency": 1,
            "maximumDurationMs": 28800000,
            "noRetries": True,
            "pacingMs": 500,
            "warmTimeoutMs": 60000,
        },
        "preparationEvidence": [preparation],
        "sourceAttemptIds": [attempt_id],
        "startedAt": "2026-11-28T18:00:02.000Z",
        "status": "complete",
        "stopReason": None,
        "terminalCounts": terminal_counts,
    }
    controller = {
        "cleanedPacketSha256": sha256(canonical(cleaned)),
        "endpointIdSha256": prepared["api"]["endpointIdSha256"],
        "knownHostsSha256": KNOWN_HOSTS_SHA256,
        "networkIdSha256": prepared["api"]["networkIdSha256"],
        "preparedPacketSha256": sha256(canonical(prepared)),
        "remotePort": spec["remotePort"],
    }
    terminal = {
        "attemptId": attempt_id,
        "cleanup": {"code": None, "message": None, "status": "complete"},
        "coldProofSha256": None
        if spec["proofKind"] == MODULE.PRESTART_PROOF_KIND
        else proof_sha,
        "contractVersion": "weather-backend-performance-direct-native-cold-client/v1",
        "controllerEvidence": controller,
        "result": result,
        "type": "terminal",
    }
    # retain non-database proof selectors only on their source branch
    if spec["proofKind"] == MODULE.PRESTART_PROOF_KIND:
        terminal["preparationKind"] = spec["stratum"]
        terminal["prestartProofSha256"] = proof_sha
        controller["prestartProofSha256"] = proof_sha
    return terminal, cleaned


# construct exact paired semantic custody documents
def custody_documents(raw_hashes, grant, waves):
    raw_summary = {
        "contractVersion": "weather-native-benchmark-client-raw-custody/v1",
        "nativeEligible": False,
        "officialTarget": None,
        "rawOutputSha256s": raw_hashes,
        "semanticResourceGate": (
            "complete-target-read-only-validate-exclusive-http-raw-outputs"
        ),
    }
    parent_summary = {
        "freshParentLifetimePeakBytes": 1,
        "lifetimeCpuDelta": {},
        "lifetimeMemoryEventsDelta": {},
        "steadyMemoryCurrentBytes": [1, 1],
        "workloadCpuDelta": {},
        "workloadMemoryEventsDelta": {},
    }
    semantic = {
        "contractVersion": "weather-native-exclusive-http-raw-custody/v1",
        "fixtureId": FIXTURE_ID,
        "lifecycleId": LIFECYCLE_ID,
        "nativeEligible": False,
        "officialTarget": None,
        "rawOutputSha256s": raw_hashes,
        "resourceSequence": {
            "authority": {
                "nativeEligible": False,
                "physicalCapture": True,
                "promotable": False,
                "reason": "worker and exact workload receipt authority are not yet bound",
            },
            "contractVersion": "weather-native-exclusive-parent-resource-sequence/v1",
            "fixtureId": FIXTURE_ID,
            "lifecycleId": LIFECYCLE_ID,
            "parentSummaries": {
                "api": dict(parent_summary),
                "postgres": dict(parent_summary),
                "web": dict(parent_summary),
            },
            "peakAggregation": "fresh-parent-only; component peaks are never summed",
            "sliceRecordSha256": SLICE_SHA256,
            "waves": waves,
        },
        "sourceBindingSha256": grant["sourceBindingSha256"],
    }
    return raw_summary, semantic


# publish one complete linked start-to-stop raw recorder fixture
def raw_recorder(root, raw_outputs, grant):
    identity = {
        "captureId": "cold-phase-test",
        "fixtureId": FIXTURE_ID,
        "sourceBindingSha256": grant["sourceBindingSha256"],
        "clientReceiptSha256": "a" * 64,
        "controllerSha256": "b" * 64,
    }
    write_json(
        root / "raw-controller/manifest.json",
        {
            "contractVersion": "weather-native-benchmark-client-raw-manifest/v1",
            **identity,
        },
    )
    identity_sha = sha256(canonical(identity))
    previous = None
    raw_hashes = []
    # retain each exact raw output between its linked intent and result
    for ordinal, (phase, raw) in enumerate(
        zip(("start", "stop"), raw_outputs, strict=True)
    ):
        intent = {
            "contractVersion": "weather-native-benchmark-client-raw-intent/v1",
            "identitySha256": identity_sha,
            "ordinal": ordinal,
            "phase": phase,
            "previousResultSha256": previous,
        }
        intent_raw = canonical(intent)
        write_private(root / f"raw-controller/{ordinal:04d}.intent.json", intent_raw)
        write_private(root / f"raw-controller/{ordinal:04d}.raw.bin", raw)
        result = {
            "completed": True,
            "contractVersion": "weather-native-benchmark-client-raw-result/v1",
            "exitCode": 0,
            "intentSha256": sha256(intent_raw),
            "ordinal": ordinal,
            "phase": phase,
            "previousResultSha256": previous,
            "rawBytes": len(raw),
            "rawSha256": sha256(raw),
            "rawStored": True,
            "status": "success",
            "stderrSha256": sha256(b""),
        }
        result_raw = canonical(result)
        write_private(root / f"raw-controller/{ordinal:04d}.result.json", result_raw)
        previous = sha256(result_raw)
        raw_hashes.append(sha256(raw))
    return raw_hashes


# publish the exact six controller transport frames
def transport_evidence(root, grant, prepared, cleaned, terminal, proof_raw):
    spec = MODULE._attempt_spec(grant["attemptId"])
    start_packet = {
        "attemptId": grant["attemptId"],
        "fixtureId": FIXTURE_ID,
        "knownHostsFile": "/run/weather-native/known_hosts",
        "sourceReceiptSha256": grant["liveReceiptSha256"],
        "type": "start",
    }
    # bind only the selected source proof strategy
    if spec["proofKind"] == MODULE.DB_PROOF_KIND:
        start_packet.update(
            {
                "coldProofBase64": base64.b64encode(proof_raw).decode(),
                "coldProofSha256": sha256(proof_raw),
            }
        )
    else:
        start_packet["preparationKind"] = spec["stratum"]
    frames = (
        ("controller-0000-outbound.raw", start_packet),
        (
            "controller-0001-inbound.raw",
            {"type": "prepare", "attemptId": grant["attemptId"]},
        ),
        ("controller-0002-outbound.raw", prepared),
        (
            "controller-0003-inbound.raw",
            {
                "type": "cleanup",
                "attemptId": grant["attemptId"],
                "fixtureId": FIXTURE_ID,
                "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
            },
        ),
        ("controller-0004-outbound.raw", cleaned),
        ("controller-0005-inbound.raw", terminal),
    )
    # retain every source protocol frame in exact ordinal order
    for name, value in frames:
        write_private(root / "transport" / name, transport_frame(value))


class AttemptSealRegression(unittest.TestCase):
    """Validate accepted closure and fail-closed mutation branches."""

    # create one owner-private temporary fixture base
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name).resolve()
        self.counter = 0

    # remove every bounded temporary fixture member
    def tearDown(self):
        self.temporary.cleanup()

    # build one complete source-shaped sealed attempt tree
    def fixture(
        self,
        proof_kind=MODULE.PRESTART_PROOF_KIND,
        *,
        http_error=False,
        http_error_status=503,
    ):
        self.counter += 1
        root = self.base / f"attempt-{self.counter:02d}"
        root.mkdir(mode=0o700)
        attempt_id = (
            DB_ATTEMPT if proof_kind == MODULE.DB_PROOF_KIND else NON_DB_ATTEMPT
        )
        binding = source_binding()
        row = attempt_row(attempt_id)
        grant = phase_grant(attempt_id, proof_kind, binding, row)
        grant_raw = canonical(grant)
        write_private(root / "phase-grant.json", grant_raw)
        start, stop, waves = raw_lifecycle(binding)
        start_raw = target_indented(start)
        stop_raw = target_compact(stop)
        if proof_kind == MODULE.PRESTART_PROOF_KIND:
            projection, prepared = prestart_projection(
                attempt_id, grant, start, start_raw
            )
            source_proof = projection["prestartProof"]
            proof_raw = None
            write_json(root / "prestart-projection.json", projection)
        else:
            source_proof = cold_proof()
            proof_raw = canonical(source_proof)
            prepared = db_prepared(attempt_id, grant, start, start_raw)
            write_private(root / "cold-proof.stdout", proof_raw)
            write_private(root / "cold-proof.stderr", b"")
            write_private(root / "cold-proof.json", proof_raw)
            write_json(
                root / "cold-proof-command.json",
                {
                    "contractVersion": "weather-native-fresh-cold-proof-command/v1",
                    "returnCode": 0,
                    "status": "completed",
                    "stderrBytes": 0,
                    "stderrSha256": sha256(b""),
                    "stdoutBytes": len(proof_raw),
                    "stdoutSha256": sha256(proof_raw),
                },
            )
        terminal, cleaned = terminal_result(
            attempt_id,
            grant,
            row,
            prepared,
            source_proof,
            http_error=http_error,
            http_error_status=http_error_status,
        )
        write_json(root / "terminal-result.json", terminal)
        transport_evidence(root, grant, prepared, cleaned, terminal, proof_raw)
        raw_hashes = raw_recorder(root, [start_raw, stop_raw], grant)
        raw_summary, semantic = custody_documents(raw_hashes, grant, waves)
        write_json(root / "raw-custody-summary.json", raw_summary)
        write_json(root / "semantic-resource-proof.json", semantic)
        controller_terminal = {
            "attemptId": attempt_id,
            "contractVersion": "weather-native-fresh-cold-controller/v1",
            "fixtureCleanupAcknowledged": True,
            "fixtureId": FIXTURE_ID,
            "masterCleanupAcknowledged": True,
            "nativeEligible": False,
            "officialTarget": None,
            "phaseGate": PHASE_GATE,
            "proofCleanupAcknowledged": proof_kind == MODULE.DB_PROOF_KIND,
            "rawRecorderComplete": True,
            "reason": None,
            "semanticResourceGate": (
                "complete-target-read-only-validate-exclusive-http-raw-outputs"
            ),
            "status": "complete",
        }
        write_json(root / "terminal.json", controller_terminal)
        write_private(root / "misc" / "source-like.raw", b"bounded-recursive-member\n")
        reseal(root)
        return root, grant_raw, attempt_id

    # invoke the public validator with the fixture's exact outer authority
    def validate(self, root, grant_raw, attempt_id, proof_kind):
        return MODULE.validate_attempt_seal(
            root,
            expected_grant_raw=grant_raw,
            expected_attempt_id=attempt_id,
            expected_fixture_id=FIXTURE_ID,
            proof_kind=proof_kind,
            expected_phase_gate=PHASE_GATE,
        )

    # rewrite both retained terminal copies after one deliberate mutation
    def mutate_terminal(self, root, callback):
        path = root / "terminal-result.json"
        value = json.loads(path.read_bytes())
        callback(value)
        write_json(path, value)
        write_private(
            root / "transport/controller-0005-inbound.raw",
            transport_frame(value),
        )
        reseal(root)

    # rewrite every retained DB proof binding after one deliberate mutation
    def mutate_db_proof(self, root, callback):
        proof_path = root / "cold-proof.json"
        proof = json.loads(proof_path.read_bytes())
        callback(proof)
        proof_raw = canonical(proof)
        write_private(proof_path, proof_raw)
        write_private(root / "cold-proof.stdout", proof_raw)
        command_path = root / "cold-proof-command.json"
        command = json.loads(command_path.read_bytes())
        command["stdoutBytes"] = len(proof_raw)
        command["stdoutSha256"] = sha256(proof_raw)
        write_json(command_path, command)
        reseal(root)

    # accept a complete non-database source-shaped evidence tree
    def test_accepts_complete_non_database_source_shape(self):
        root, grant_raw, attempt_id = self.fixture()
        # prove the reader never materializes an unbounded directory name list
        with mock.patch.object(
            MODULE.os,
            "listdir",
            side_effect=AssertionError("os.listdir is forbidden"),
        ):
            result = self.validate(
                root, grant_raw, attempt_id, MODULE.PRESTART_PROOF_KIND
            )
        self.assertEqual(result["attemptId"], NON_DB_ATTEMPT)
        self.assertEqual(result["phaseGrantSha256"], sha256(grant_raw))
        self.assertFalse(result["nativeEligible"])
        self.assertIsNone(result["officialTarget"])
        self.assertEqual(
            result["rawSealSha256"], sha256((root / "SHA256SUMS").read_bytes())
        )

    # accept the real 1161 database source shape and four-digest preparation
    def test_accepts_complete_database_source_shape(self):
        root, grant_raw, attempt_id = self.fixture(MODULE.DB_PROOF_KIND)
        result = self.validate(root, grant_raw, attempt_id, MODULE.DB_PROOF_KIND)
        terminal = json.loads((root / "terminal-result.json").read_bytes())
        preparation = terminal["result"]["preparationEvidence"]
        self.assertEqual(attempt_id, DB_ATTEMPT)
        self.assertEqual(
            set(preparation[0]),
            {
                "fixtureAuthoritySha256",
                "lifecycleSha256",
                "physicalProofSha256",
                "sourceProofSha256",
            },
        )
        self.assertEqual(result["proofKind"], MODULE.DB_PROOF_KIND)

    # prove both completed fixtures satisfy the controller's pure source validator
    def test_source_shaped_terminals_pass_controller_pure_validation(self):
        # validate each proof strategy without invoking its host adapters
        for proof_kind in (MODULE.PRESTART_PROOF_KIND, MODULE.DB_PROOF_KIND):
            with self.subTest(proof_kind=proof_kind):
                root, grant_raw, attempt_id = self.fixture(proof_kind)
                terminal = json.loads((root / "terminal-result.json").read_bytes())
                prepared = json.loads(
                    (root / "transport/controller-0002-outbound.raw").read_bytes()
                )
                cleaned = json.loads(
                    (root / "transport/controller-0004-outbound.raw").read_bytes()
                )
                row = attempt_row(attempt_id)
                spec = CONTROLLER.cold_attempt_spec(attempt_id)
                preflight = SimpleNamespace(
                    attempt_spec=spec,
                    canonical_attempt=row,
                    canonical_attempt_sha256=sha256(canonical(row)),
                    config=SimpleNamespace(
                        attempt_id=attempt_id,
                        live_receipt_sha256=LIVE_RECEIPT_SHA256,
                    ),
                    expected_remote_port=spec.expected_remote_port,
                )
                if proof_kind == MODULE.DB_PROOF_KIND:
                    proof_raw = (root / "cold-proof.stdout").read_bytes()
                    proof = json.loads(proof_raw)
                else:
                    proof_raw = None
                    proof = None
                result = CONTROLLER.validate_terminal(
                    terminal,
                    preflight,
                    proof,
                    proof_raw,
                    prepared,
                    cleaned,
                    KNOWN_HOSTS_SHA256,
                )
                self.assertEqual(result, terminal)
                self.assertEqual(
                    sha256(grant_raw), sha256((root / "phase-grant.json").read_bytes())
                )

    # retain nonexpected DB and non-DB HTTP errors without retry
    def test_accepts_complete_nonexpected_http_errors_without_retry(self):
        cases = (
            (MODULE.DB_PROOF_KIND, 502),
            (MODULE.PRESTART_PROOF_KIND, 503),
        )
        # validate both physical proof strategies with ordinary errors
        for proof_kind, http_status in cases:
            with self.subTest(proof_kind=proof_kind, http_status=http_status):
                root, grant_raw, attempt_id = self.fixture(
                    proof_kind,
                    http_error=True,
                    http_error_status=http_status,
                )
                result = self.validate(root, grant_raw, attempt_id, proof_kind)
                terminal = json.loads((root / "terminal-result.json").read_bytes())[
                    "result"
                ]
                self.assertEqual(terminal["status"], "complete")
                self.assertEqual(
                    terminal["terminalCounts"],
                    {"completed": 0, "error": 1, "timeout": 0},
                )
                self.assertEqual(
                    terminal["operationReceipts"][0]["attemptDenominator"],
                    {"observedAttempts": 1, "plannedAttempts": 1},
                )
                self.assertEqual(result["attemptId"], attempt_id)

    # reject an HTTP error classified at its canonical expected success status
    def test_rejects_expected_status_http_errors_for_every_proof_strategy(self):
        # exercise the source-shaped DB and non-DB error branches
        for proof_kind in (MODULE.DB_PROOF_KIND, MODULE.PRESTART_PROOF_KIND):
            with self.subTest(proof_kind=proof_kind):
                root, grant_raw, attempt_id = self.fixture(
                    proof_kind,
                    http_error=True,
                    http_error_status=200,
                )
                with self.assertRaisesRegex(
                    MODULE.AttemptSealError, "HTTP terminal row"
                ):
                    self.validate(root, grant_raw, attempt_id, proof_kind)

    # reject alternate DB paths and empty physical page populations
    def test_rejects_database_physical_proof_path_and_page_drift(self):
        cases = {
            "backing-file": lambda proof: proof["storageIdentity"].__setitem__(
                "backingFile",
                f"/var/lib/weather-native-benchmark/{FIXTURE_ID}/other.ext4",
            ),
            "mount": lambda proof: proof["storageIdentity"].__setitem__(
                "mount",
                f"/var/lib/weather-native-benchmark/{FIXTURE_ID}/other-mnt",
            ),
            "pgdata-root": lambda proof: proof["target"].__setitem__(
                "pgdataRoot",
                (
                    f"/var/lib/weather-native-benchmark/{FIXTURE_ID}/mnt/"
                    f"docker_volumes/{proof['target']['volumeName']}"
                ),
            ),
            "inner-pages": lambda proof: proof["inner"].__setitem__("totalPages", 0),
            "outer-pages": lambda proof: proof["outer"].__setitem__("totalPages", 0),
        }
        # reseal each internally consistent but physically invalid proof
        for case, callback in cases.items():
            with self.subTest(case=case):
                root, grant_raw, attempt_id = self.fixture(MODULE.DB_PROOF_KIND)
                self.mutate_db_proof(root, callback)
                with self.assertRaisesRegex(MODULE.AttemptSealError, "proof"):
                    self.validate(root, grant_raw, attempt_id, MODULE.DB_PROOF_KIND)

    # reject consistently resealed nested terminal contract mutations
    def test_rejects_resealed_nested_terminal_drift(self):
        cases = {
            "preparation": lambda value: value["result"].__setitem__(
                "preparationEvidence", [None]
            ),
            "attempt-row": lambda value: value["result"]["binding"][
                "directConfiguration"
            ]["attempts"][0].__setitem__("path", "/forged"),
            "policy": lambda value: value["result"]["policy"].__setitem__(
                "pacingMs", 0
            ),
            "comparison": lambda value: value["result"]["comparison"].__setitem__(
                "comparisonEligible", True
            ),
            "chronology": lambda value: value["result"].__setitem__(
                "completedAt", "2026-11-28T17:00:00.000Z"
            ),
            "classification": lambda value: value["result"]["attempts"][0].__setitem__(
                "preparationClassification", "forged"
            ),
            "semantic": lambda value: value["result"]["attempts"][0].__setitem__(
                "semanticClassification", "status-only"
            ),
            "counts": lambda value: value["result"].__setitem__(
                "terminalCounts", {"completed": 0, "error": 0, "timeout": 1}
            ),
            "port": lambda value: value["controllerEvidence"].__setitem__(
                "remotePort", 9
            ),
        }
        # prove each nested terminal mutation fails after a consistent reseal
        for case, callback in cases.items():
            with self.subTest(case=case):
                root, grant_raw, attempt_id = self.fixture(MODULE.DB_PROOF_KIND)
                self.mutate_terminal(root, callback)
                with self.assertRaises(MODULE.AttemptSealError):
                    self.validate(root, grant_raw, attempt_id, MODULE.DB_PROOF_KIND)

    # reject source, live, raw, lifecycle, and custody prestart substitutions
    def test_rejects_full_prestart_projection_drift(self):
        cases = {
            "source": lambda value: value["prestartProof"].__setitem__(
                "sourceBindingSha256", "0" * 64
            ),
            "live": lambda value: value["prestartProof"].__setitem__(
                "sourceReceiptSha256", "0" * 64
            ),
            "raw": lambda value: value["prestartProof"].__setitem__(
                "rawStartSha256", "0" * 64
            ),
            "lifecycle": lambda value: value.__setitem__(
                "lifecycleId", f"{FIXTURE_ID}:" + "0" * 32
            ),
            "custody": lambda value: value["custody"].__setitem__(
                "handoffSha256", "0" * 64
            ),
        }
        # mutate one independently bound prestart field per tree
        for case, callback in cases.items():
            with self.subTest(case=case):
                root, grant_raw, attempt_id = self.fixture()
                path = root / "prestart-projection.json"
                projection = json.loads(path.read_bytes())
                callback(projection)
                write_json(path, projection)
                reseal(root)
                with self.assertRaises(MODULE.AttemptSealError):
                    self.validate(
                        root, grant_raw, attempt_id, MODULE.PRESTART_PROOF_KIND
                    )

    # reject semantic sequence substitutions despite matching summary hashes
    def test_rejects_semantic_raw_grant_and_authority_drift(self):
        cases = ("wave", "source", "authority")
        # mutate one semantic closure field per source-shaped tree
        for case in cases:
            with self.subTest(case=case):
                root, grant_raw, attempt_id = self.fixture()
                path = root / "semantic-resource-proof.json"
                semantic = json.loads(path.read_bytes())
                if case == "wave":
                    semantic["resourceSequence"]["waves"][1]["phase"] = "forged"
                elif case == "source":
                    semantic["sourceBindingSha256"] = "0" * 64
                else:
                    semantic["resourceSequence"]["authority"]["promotable"] = True
                write_json(path, semantic)
                reseal(root)
                with self.assertRaises(MODULE.AttemptSealError):
                    self.validate(
                        root, grant_raw, attempt_id, MODULE.PRESTART_PROOF_KIND
                    )

    # reject byte drift, missing members, and unsealed extras
    def test_rejects_tamper_missing_and_unsealed_extra_members(self):
        cases = ("tamper", "missing", "extra")
        # exercise each distinct closed-membership failure
        for case in cases:
            with self.subTest(case=case):
                root, grant_raw, attempt_id = self.fixture()
                if case == "tamper":
                    write_private(root / "misc/source-like.raw", b"changed\n")
                elif case == "missing":
                    (root / "misc/source-like.raw").unlink()
                else:
                    write_private(root / "unsealed-extra.raw", b"extra\n")
                with self.assertRaises(MODULE.AttemptSealError):
                    self.validate(
                        root, grant_raw, attempt_id, MODULE.PRESTART_PROOF_KIND
                    )

    # reject traversal, duplicate, symlink, hardlink, and empty directory identities
    def test_rejects_unsafe_recursive_members(self):
        cases = ("traversal", "duplicate", "symlink", "hardlink", "directory")
        # exercise every unsafe recursive identity branch
        for case in cases:
            with self.subTest(case=case):
                root, grant_raw, attempt_id = self.fixture()
                if case in {"traversal", "duplicate"}:
                    rows = (root / "SHA256SUMS").read_bytes().splitlines()
                    if case == "traversal":
                        rows[0] = rows[0].split(b"  ", 1)[0] + b"  ../escape"
                    else:
                        rows.append(rows[0])
                    write_private(root / "SHA256SUMS", b"\n".join(rows) + b"\n")
                elif case == "symlink":
                    (root / "alias.raw").symlink_to("misc/source-like.raw")
                elif case == "hardlink":
                    os.link(root / "misc/source-like.raw", root / "linked.raw")
                    reseal(root)
                else:
                    (root / "empty").mkdir(mode=0o700)
                with self.assertRaises(MODULE.AttemptSealError):
                    self.validate(
                        root, grant_raw, attempt_id, MODULE.PRESTART_PROOF_KIND
                    )

    # reject cleanup failure and proof-branch presence drift
    def test_requires_exact_cleanup_and_proof_branch(self):
        root, grant_raw, attempt_id = self.fixture()
        terminal_path = root / "terminal.json"
        terminal = json.loads(terminal_path.read_bytes())
        terminal["fixtureCleanupAcknowledged"] = False
        write_json(terminal_path, terminal)
        reseal(root)
        with self.assertRaisesRegex(MODULE.AttemptSealError, "terminal"):
            self.validate(root, grant_raw, attempt_id, MODULE.PRESTART_PROOF_KIND)

        db_root, db_grant, db_attempt = self.fixture(MODULE.DB_PROOF_KIND)
        proof_path = db_root / "cold-proof.json"
        proof = json.loads(proof_path.read_bytes())
        proof.pop("volumes")
        write_json(proof_path, proof)
        write_private(db_root / "cold-proof.stdout", canonical(proof))
        command_path = db_root / "cold-proof-command.json"
        command = json.loads(command_path.read_bytes())
        command["stdoutBytes"] = len(canonical(proof))
        command["stdoutSha256"] = sha256(canonical(proof))
        write_json(command_path, command)
        reseal(db_root)
        with self.assertRaisesRegex(MODULE.AttemptSealError, "proof"):
            self.validate(db_root, db_grant, db_attempt, MODULE.DB_PROOF_KIND)

    # reject bounds before retaining unbounded file or member state
    def test_enforces_file_size_and_member_count_bounds(self):
        cases = (
            ("MAX_FILE_BYTES", 3),
            ("MAX_FILES", 2),
            ("MAX_DIRECTORIES", 0),
        )
        # lower each production bound without allocating a large artifact
        for setting, value in cases:
            with self.subTest(setting=setting):
                root, grant_raw, attempt_id = self.fixture()
                with (
                    mock.patch.object(MODULE, setting, value),
                    self.assertRaises(MODULE.AttemptSealError),
                ):
                    self.validate(
                        root, grant_raw, attempt_id, MODULE.PRESTART_PROOF_KIND
                    )

    # reject a member mutation between the validator's full observations
    def test_rejects_race_between_recursive_snapshots(self):
        root, grant_raw, attempt_id = self.fixture()
        original_scan = MODULE._scan_tree
        calls = 0

        # change one sealed file after the first complete observation
        def racing_scan(descriptor):
            nonlocal calls
            snapshot = original_scan(descriptor)
            calls += 1
            if calls == 1:
                write_private(root / "misc/source-like.raw", b"raced-content\n")
            return snapshot

        with (
            mock.patch.object(MODULE, "_scan_tree", side_effect=racing_scan),
            self.assertRaisesRegex(MODULE.AttemptSealError, "changed"),
        ):
            self.validate(root, grant_raw, attempt_id, MODULE.PRESTART_PROOF_KIND)


# run only when explicitly selected as a script
if __name__ == "__main__":
    unittest.main()
