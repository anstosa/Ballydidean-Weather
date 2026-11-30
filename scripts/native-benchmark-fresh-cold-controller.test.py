#!/usr/bin/env python3
"""Exercise the fresh cold controller without remote or fixture actions."""

import contextlib
import datetime
import hashlib
import importlib.util
import io
import json
import os
import shlex
import subprocess
import tarfile
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SCRIPT = Path(__file__).with_name("native-benchmark-fresh-cold-controller.py")
NODE_API_SCRIPT = Path(__file__).with_name("native-benchmark-node-api.py")
REPOSITORY = SCRIPT.parents[1]
SPEC = importlib.util.spec_from_file_location("fresh_cold_controller", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
NODE_API_SPEC = importlib.util.spec_from_file_location(
    "native_benchmark_node_api_cross_contract", NODE_API_SCRIPT
)
NODE_API = importlib.util.module_from_spec(NODE_API_SPEC)
NODE_API_SPEC.loader.exec_module(NODE_API)
RETAINED_EVIDENCE_OPT_IN = os.environ.get("WEATHER_TEST_RETAINED_BENCHMARK_EVIDENCE") == "1"


# encode one stable test document
def canonical(value):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


# write one test file and return its digest
def write(path, raw):
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


# reseal one synthetic warm directory after an intentional mutation
def reseal_warm(root):
    members = {
        path.name: path.read_bytes()
        for path in root.iterdir()
        if path.is_file() and path.name != "SHA256SUMS"
    }
    sums = "".join(
        f"{hashlib.sha256(raw).hexdigest()}  {name}\n"
        for name, raw in sorted(members.items())
    ).encode()
    (root / "SHA256SUMS").write_bytes(sums)


# build one sealed clean warm cohort
def warm_fixture(root, *, entered_incomplete=0):
    root.mkdir()
    plan = []
    # preserve the full five-slot denominator and canonical order without real capture data
    for index in range(MODULE.WARM_ATTEMPTS):
        slot = f"run-slot-{(index // 1120) + 1:02d}"
        ordinal = (index % 1120) + 1
        plan.append({
            "attemptId": f"planned-functional-v4-r2:{slot}:{ordinal:04d}:page.logs:warm",
            "body": None,
            "expectedStatuses": [200],
            "headers": {},
            "method": "GET",
            "operationId": "page.logs",
            "path": "/logs",
            "runSlotId": slot,
            "stratum": "warm",
            "timeoutMs": 60000,
        })
    plan_raw = canonical(plan)
    metadata = {
        "planSha256": hashlib.sha256(plan_raw).hexdigest(),
        "release": MODULE.RELEASE,
        "sourceRevision": MODULE.SOURCE_REVISION,
        "total": MODULE.WARM_ATTEMPTS,
        "timeoutMs": 60000,
        "concurrency": 1,
        "interAttemptDelayMs": 500,
    }
    metadata_raw = canonical(metadata)
    reviewed_sources = {
        "evaluator.mjs": b"export {};\n",
        "client.mjs": b"export {};\n",
        "client-observe.py": b"# observer\n",
        "observe.py": b"# server observer\n",
        "supervise.py": b"# supervisor\n",
        "controller-review.md": b"APPROVE\n",
    }
    manifest = {
        "clientHost": "master",
        "physicalHostname": "master",
        "machineIdSha256": MODULE.MASTER_MACHINE_SHA256,
        "bootId": MODULE.MASTER_BOOT_ID,
        "nodePath": MODULE.MASTER_NODE,
        "nodeSha256": MODULE.MASTER_NODE_SHA256,
        "nodeVersion": MODULE.MASTER_NODE_VERSION,
        "kernel": "5.15.0-test",
        "affinity": MODULE.MASTER_AFFINITY,
        "origin": "https://weather.ballydidean.farm",
        "concurrency": 1,
        "interAttemptDelayMs": 500,
        "deadlineMs": 60000,
        "startOffset": 0,
        "priorCompleted": 0,
        "priorHttpErrors": 0,
        "priorReceiptSha256": None,
        "planSha256": hashlib.sha256(plan_raw).hexdigest(),
        "evaluatorSha256": hashlib.sha256(
            reviewed_sources["evaluator.mjs"]
        ).hexdigest(),
        "clientRunnerSha256": hashlib.sha256(
            reviewed_sources["client.mjs"]
        ).hexdigest(),
        "clientObserverSha256": hashlib.sha256(
            reviewed_sources["client-observe.py"]
        ).hexdigest(),
        "sshRoute": "x1carbon admin@master with verified existing 192.168.11.10 host-key pin; strict control only",
    }
    terminal = {
        "phase": "finished",
        "started": "2026-11-28T00:00:00+00:00",
        "finished": "2026-11-28T01:00:00+00:00",
        "admitted": True,
        "attempted": 5600,
        "completed": 5600 - entered_incomplete,
        "httpErrors": 0,
        "entered": 5600,
        "enteredIncomplete": entered_incomplete,
        "terminalComplete": 5600 - entered_incomplete,
        "segmentAttempted": 5600,
        "segmentCompleted": 5600 - entered_incomplete,
        "priorReceiptSha256": None,
        "stopReason": None if entered_incomplete == 0 else "incomplete",
    }
    attempt_lines = b"".join(
        canonical(
            {
                "attemptId": planned["attemptId"],
                "elapsedNanoseconds": ordinal + 1,
                "errorCategory": None,
                "httpStatus": 200,
                "operationId": planned["operationId"],
                "preparationClassification": "not-required",
                "requestBodyBytes": 0,
                "responseBodyBytes": 1,
                "runSlotId": planned["runSlotId"],
                "semanticClassification": "complete-html-or-json",
                "stratum": "warm",
                "terminalCategory": "completed",
            }
        )
        for ordinal, planned in enumerate(plan)
    )
    entered_lines = b"".join(
        canonical(
            {
                "attemptId": planned["attemptId"],
                "ordinal": ordinal + 1,
                "grantedAt": "2026-11-28T00:00:01+00:00",
            }
        )
        for ordinal, planned in enumerate(plan)
    )
    started = {
        "phase": "started",
        "started": "2026-11-28T00:00:00+00:00",
        **metadata,
        "clientManifestSha256": "a" * 64,
        "clientHost": "master",
        "startOffset": 0,
        "priorCompleted": 0,
        "priorHttpErrors": 0,
        "priorReceiptSha256": None,
    }
    client_identity = {
        "affinity": MODULE.MASTER_AFFINITY,
        "architecture": "x86_64",
        "bootId": MODULE.MASTER_BOOT_ID,
        "cgroups": [{"current": 1, "max": "max", "path": "/test.scope"}],
        "clientCgroup": "/test.scope",
        "clientPsi": {"cpu": 0.0, "io": 0.0, "memory": 0.0},
        "freeDiskBytes": 1024,
        "headroomBytes": 5 * 2**30,
        "host": "master",
        "hostMemoryAvailable": 5 * 2**30,
        "intensive": [],
        "kernel": manifest["kernel"],
        "machineIdSha256": MODULE.MASTER_MACHINE_SHA256,
        "nodeSha256": MODULE.MASTER_NODE_SHA256,
        "nodeVersion": MODULE.MASTER_NODE_VERSION,
        "ownCgroup": "/test.scope",
        "psi": {"cpu": 0.0, "io": 0.0, "memory": 0.0},
        "ready": True,
        "scratchFilesystem": "tmpfs",
        "time": "2026-11-28T00:59:59+00:00",
    }
    client_terminal = {
        "kind": "finished",
        "started": "2026-11-28T00:00:00.000Z",
        "finished": "2026-11-28T01:00:00.000Z",
        "admitted": True,
        "attempted": 5600,
        "completed": 5600 - entered_incomplete,
        "httpErrors": 0,
        "stopReason": None if entered_incomplete == 0 else "incomplete",
        "client": client_identity,
    }
    manifest_raw = canonical(manifest)
    started["clientManifestSha256"] = hashlib.sha256(manifest_raw).hexdigest()
    initial_members = {
        "plan.json": plan_raw,
        "plan-metadata.json": metadata_raw,
        "manifest.json": manifest_raw,
        **reviewed_sources,
    }
    initial_sums = "".join(
        f"{hashlib.sha256(raw).hexdigest()}  {name}\n"
        for name, raw in initial_members.items()
    ).encode()
    members = {
        "attempts.jsonl": attempt_lines,
        "client.jsonl": canonical(client_terminal),
        "combined-attempts.jsonl": attempt_lines,
        "entered.jsonl": entered_lines,
        "manifest.json": manifest_raw,
        "plan.json": plan_raw,
        "plan-metadata.json": metadata_raw,
        "run.jsonl": canonical(started) + canonical(terminal),
        "cleanup.jsonl": canonical(
            {
                "time": "2026-11-28T01:00:01+00:00",
                "temporaryDirectory": "/dev/shm/weather-benchmark.ABCDEFGH",
                "removed": True,
            }
        ),
        "client-stderr.txt": b"",
        "source-initial.SHA256SUMS": initial_sums,
        **reviewed_sources,
    }
    # retain every warm terminal member
    for name, raw in members.items():
        write(root / name, raw)
    sums = "".join(
        f"{hashlib.sha256(raw).hexdigest()}  {name}\n"
        for name, raw in sorted(members.items())
    ).encode()
    write(root / "SHA256SUMS", sums)
    return manifest, terminal


# build one exact helper stage material set
def stage_fixture(root):
    sources = {}
    source_bytes = {}
    # assign one distinct source identity
    for ordinal, name in enumerate(MODULE.STAGE_SOURCE_FILES):
        raw = f"source-{ordinal}\n".encode()
        source_bytes[name] = raw
        sources[name] = {"sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
    digest = lambda text: hashlib.sha256(text.encode()).hexdigest()
    manifest = {
        "contractVersion": "weather-native-benchmark-helper-stage-bundle/v1",
        "fixtureId": MODULE.FIXTURE_ID,
        "fixtureRoot": str(MODULE.FIXTURE_ROOT),
        "fixtureMarkerSha256": digest("marker"),
        "approvedCapSha256": digest("cap"),
        "retentionExtensionSha256": digest("extension"),
        "predecessorNodeApiSha256": digest("predecessor"),
        "nativePromotionAuthorized": False,
        "sources": sources,
    }
    manifest_raw = canonical(manifest)
    bundle = MODULE.tar_bundle({"stage-manifest.json": manifest_raw, **source_bytes})
    receipt = {
        "contractVersion": "weather-native-benchmark-helper-stage-result/v1",
        "fixtureId": MODULE.FIXTURE_ID,
        "fixtureRoot": str(MODULE.FIXTURE_ROOT),
        "bundleManifestSha256": hashlib.sha256(manifest_raw).hexdigest(),
        "fixtureMarkerSha256": manifest["fixtureMarkerSha256"],
        "approvedCapSha256": manifest["approvedCapSha256"],
        "retentionExtensionSha256": manifest["retentionExtensionSha256"],
        "predecessorNodeApiSha256": manifest["predecessorNodeApiSha256"],
        "postStageSourceSha256": {
            name: record["sha256"] for name, record in sources.items()
        },
        "nativePromotionAuthorized": False,
        "status": "staged-no-native-promotion",
    }
    paths = {
        "manifest": root / "stage-manifest.json",
        "bundle": root / "stage-bundle.tar",
        "receipt": root / "helper-stage.json",
    }
    write(paths["manifest"], manifest_raw)
    write(paths["bundle"], bundle)
    receipt_sha = write(paths["receipt"], canonical(receipt))
    return paths, manifest, receipt_sha


# build the fixed prior actual handoff shape
def prior_fixture(root, stage_manifest):
    digest = lambda text: hashlib.sha256(text.encode()).hexdigest()
    prior = {
        "contractVersion": "weather-native-node-api/v1",
        "fixtureId": MODULE.FIXTURE_ID,
        "fixtureRoot": str(MODULE.FIXTURE_ROOT),
        "volumeName": MODULE.TARGET_VOLUME,
        "profile": "api-web",
        "apiInternalPort": 3001,
        "webInternalPort": 3000,
        "migrationExecuted": False,
        "workerExecuted": False,
        "restoreHandoffSha256": digest("restore"),
        "deploymentEnvironmentSha256": digest("environment"),
        "currentReleaseStateSha256": digest("current"),
        "release": "2026.11.04-6",
        "candidateCatalogSha256": digest("catalog"),
        "captureEpochSha256": digest("epoch"),
        "postgresImage": "postgres@sha256:" + "1" * 64,
        "postgresImageId": "sha256:" + "2" * 64,
        "serverImage": "ghcr.io/anstosa/weather-server@sha256:" + "3" * 64,
        "serverImageId": "sha256:" + "4" * 64,
        "webImage": "ghcr.io/anstosa/weather-web@sha256:" + "5" * 64,
        "webImageId": "sha256:" + "6" * 64,
    }
    path = root / "prior-start.json"
    prior_sha = write(path, canonical(prior))
    binding = {
        "markerSha256": stage_manifest["fixtureMarkerSha256"],
        **{field: prior[field] for field in MODULE.SOURCE_BINDING_OUTER_FIELDS},
        "producerSourceSha256s": {
            name: stage_manifest["sources"][name]["sha256"]
            for name in MODULE.EXCLUSIVE_SOURCE_FILES
        },
    }
    return path, prior_sha, prior, binding


# build one fresh direct noncanonical source receipt
def live_fixture(root, binding, now, *, age_seconds=30):
    completed = now - datetime.timedelta(seconds=age_seconds)
    started = completed - datetime.timedelta(seconds=1)
    rows = {
        "postgres": (binding["postgresImage"], binding["postgresImageId"]),
        "api": (binding["serverImage"], binding["serverImageId"]),
        "worker": (binding["serverImage"], binding["serverImageId"]),
        "web": (binding["webImage"], binding["webImageId"]),
        "cloudflared": (
            "cloudflare/cloudflared@sha256:" + "7" * 64,
            "sha256:" + "8" * 64,
        ),
    }
    containers = {
        role: {
            "id": str(ordinal + 1) * 64,
            "pid": 2000 + ordinal,
            "repoDigest": image,
            "imageConfigId": image_id,
            "running": True,
            "health": "healthy",
            **({"revisionLabel": MODULE.SOURCE_REVISION} if role == "web" else {}),
        }
        for ordinal, (role, (image, image_id)) in enumerate(rows.items())
    }
    collector = root / "collect.py"
    collector_sha = write(collector, b"# retained direct ssh collector\n")
    receipt = {
        "contractVersion": "weather-backend-direct-live-observation/v1",
        "evidenceClass": "actual-read-only-ssh-observation",
        "readOnly": True,
        "allIdentitiesStable": True,
        "collectorSha256": collector_sha,
        "sshHostAlias": "blueberry",
        "capturedStartedAt": started.isoformat(),
        "capturedCompletedAt": completed.isoformat(),
        "release": binding["release"],
        "schemaRelease": MODULE.SCHEMA_RELEASE,
        "sourceReleaseCommit": MODULE.SOURCE_REVISION,
        "schemaReleaseCommit": MODULE.SCHEMA_REVISION,
        "migrationLedgerSha256": MODULE.MIGRATION_LEDGER_SHA256,
        "migrationCount": MODULE.MIGRATION_COUNT,
        "observedReleaseEnvironmentSha256": binding["deploymentEnvironmentSha256"],
        "host": {"hostname": "blueberry", "architecture": "aarch64"},
        "releaseImages": {
            "POSTGRES_IMAGE": binding["postgresImage"],
            "WEATHER_SERVER_IMAGE": binding["serverImage"],
            "WEATHER_WEB_IMAGE": binding["webImage"],
        },
        "containers": containers,
    }
    path = root / "live.json"
    receipt_sha = write(path, canonical(receipt))
    return path, receipt_sha, collector, collector_sha


# assemble one locally valid controller preflight
def local_preflight(temp, *, entered_incomplete=0, live_age=30):
    root = Path(temp)
    warm = root / "warm"
    warm_fixture(warm, entered_incomplete=entered_incomplete)
    stage_paths, stage_manifest, stage_receipt_sha = stage_fixture(root)
    prior_path, prior_sha, _, binding = prior_fixture(root, stage_manifest)
    now = datetime.datetime(2026, 11, 28, 20, 0, tzinfo=datetime.timezone.utc)
    live_path, live_sha, collector, collector_sha = live_fixture(
        root, binding, now, age_seconds=live_age
    )
    # keep private output namespaces inside this test's disposable repository
    repository = root / "repository"
    evidence_parent = repository / ".omx" / "evidence"
    evidence_parent.mkdir(mode=0o700, parents=True)
    # point at checked source without copying live evidence into the disposable repository
    for directory in ("scripts", "config"):
        (repository / directory).symlink_to(REPOSITORY / directory, target_is_directory=True)
    evidence = evidence_parent / "blueberry-native-slot01-db-os-cold-fresh-20990101-000000"
    config = MODULE.ControllerConfig(
        evidence_root=evidence,
        warm_root=warm,
        stage_manifest=stage_paths["manifest"],
        stage_bundle=stage_paths["bundle"],
        stage_receipt=stage_paths["receipt"],
        stage_receipt_sha256=stage_receipt_sha,
        live_receipt=live_path,
        live_receipt_sha256=live_sha,
        live_collector=collector,
        prior_start=prior_path,
        attempt_id=MODULE.CANONICAL_ATTEMPTS[1],
        capture_id="fresh-cold-test",
        sudo_password_file=root / "unused-secret",
        known_hosts_file=root / "unused-known-hosts",
    )
    seed = mock.Mock(repository=repository)
    _, master_bundle, master_receipt = MODULE.prepare_master_sources(seed)
    expected_attempt = {
        "attemptId": config.attempt_id,
        "body": None,
        "expectedStatuses": [200],
        "headers": {},
        "method": "GET",
        "operationId": "page.logs",
        "path": "/logs",
        "runSlotId": "run-slot-01",
        "stratum": "db-os-cold",
        "timeoutMs": 30000,
    }
    context = MODULE.ExpectedContext(
        repository=repository,
        warm_root=warm,
        stage_manifest_sha256=hashlib.sha256(
            stage_paths["manifest"].read_bytes()
        ).hexdigest(),
        stage_bundle_sha256=hashlib.sha256(
            stage_paths["bundle"].read_bytes()
        ).hexdigest(),
        warm_plan_sha256=hashlib.sha256((warm / "plan.json").read_bytes()).hexdigest(),
        live_collector_sha256=collector_sha,
        transport_sha256=hashlib.sha256(
            (
                REPOSITORY / "scripts/native-benchmark-cold-controller-transport.py"
            ).read_bytes()
        ).hexdigest(),
        raw_custody_sha256=hashlib.sha256(
            (REPOSITORY / "scripts/native-benchmark-client-raw-custody.py").read_bytes()
        ).hexdigest(),
        master_source_bundle_sha256=hashlib.sha256(master_bundle).hexdigest(),
        master_source_receipt_sha256=hashlib.sha256(
            canonical(master_receipt)
        ).hexdigest(),
        attempt_row_sha256=hashlib.sha256(canonical(expected_attempt)).hexdigest(),
        prior_start_sha256=prior_sha,
    )
    return config, context, now


# assemble one independently pinned next non-database phase attempt
def non_db_preflight(temp, completed=0):
    config, context, now = local_preflight(temp)
    base = MODULE.preflight(config, context, now=now)
    attempt_id = MODULE.ALL_COLD_ATTEMPTS[completed]
    spec = MODULE.cold_attempt_spec(attempt_id)
    _, attempt_sha256 = MODULE.canonical_attempt_from_bundle(
        base.master_source_bundle, spec
    )
    phase_plan = {
        "attemptIds": list(MODULE.ALL_COLD_ATTEMPTS),
        "concurrency": 1,
        "contractVersion": MODULE.PHASE_PLAN_VERSION,
        "fixtureId": MODULE.FIXTURE_ID,
        "interAttemptDelayMs": 500,
        "liveReceiptSha256": config.live_receipt_sha256,
        "masterSourceBundleSha256": context.master_source_bundle_sha256,
        "masterSourceReceiptSha256": context.master_source_receipt_sha256,
        "nativeEligible": False,
        "noRetries": True,
        "officialTarget": None,
        "sourceBindingSha256": base.source_binding_sha256,
        "stageManifestSha256": context.stage_manifest_sha256,
    }
    plan_path = Path(temp) / "phase-plan.json"
    plan_sha256 = write(plan_path, canonical(phase_plan))
    common = {
        "completedAttemptIds": list(MODULE.ALL_COLD_ATTEMPTS[:completed]),
        "nativeEligible": False,
        "officialTarget": None,
        "phasePlanSha256": plan_sha256,
        "sourceBindingSha256": base.source_binding_sha256,
        "status": "complete-prefix",
    }
    # use the genesis authority only before the first exact phase attempt
    if completed == 0:
        prefix = {
            **common,
            "contractVersion": MODULE.PHASE_PREFIX_VERSION,
            "priorReceiptSha256": None,
        }
    else:
        prefix = {
            **common,
            "contractVersion": MODULE.PHASE_RECEIPT_VERSION,
            "lastAttemptEvidenceSha256": "c" * 64,
            "lastAttemptFinishedAt": "2026-11-28T19:59:00.000Z",
            "priorReceiptSha256": "d" * 64,
        }
    prefix_path = Path(temp) / "phase-prefix.json"
    prefix_sha256 = write(prefix_path, canonical(prefix))
    label = (
        "application-cache"
        if spec.stratum == "application-cache-cold"
        else "process-pool"
    )
    selected_config = replace(
        config,
        attempt_id=attempt_id,
        capture_id=f"fresh-{completed}",
        evidence_root=context.repository
        / f".omx/evidence/blueberry-native-slot01-{label}-cold-fresh-20990101-000000",
        phase_plan=plan_path,
        phase_prefix_receipt=prefix_path,
    )
    selected_context = replace(
        context,
        attempt_row_sha256=attempt_sha256,
        phase_plan_sha256=plan_sha256,
        phase_prefix_sha256=prefix_sha256,
    )
    return selected_config, selected_context, now


# assemble one exact outer-owned v2 phase admission and durable grant
@contextlib.contextmanager
def phase_owned_admission(temp):
    config, context, now = local_preflight(temp)
    evidence_parent = context.repository / ".omx/evidence"
    with tempfile.TemporaryDirectory(
        dir=evidence_parent,
        prefix="blueberry-native-slot01-cold-phase-test-",
    ) as phase_temporary:
        phase_root = Path(phase_temporary)
        # create the same four private namespaces as the outer phase runner
        for name in ("attempts", "grants", "live-receipts", "receipts"):
            (phase_root / name).mkdir(mode=0o700)
        ordinal = MODULE.ALL_COLD_ATTEMPTS.index(config.attempt_id) + 1
        attempts = []
        # close every exact schedule row and selected independent source digest
        for planned_ordinal, attempt_id in enumerate(MODULE.ALL_COLD_ATTEMPTS, start=1):
            spec = MODULE.cold_attempt_spec(attempt_id)
            attempts.append(
                {
                    "attemptId": attempt_id,
                    "attemptRowSha256": (
                        context.attempt_row_sha256
                        if attempt_id == config.attempt_id
                        else hashlib.sha256(attempt_id.encode()).hexdigest()
                    ),
                    "ordinal": planned_ordinal,
                    "proofKind": spec.proof_kind,
                    "stratum": spec.stratum,
                }
            )
        phase_sources = {
            name: hashlib.sha256(name.encode()).hexdigest()
            for name in (
                "attemptSealHelperSha256",
                "controllerSha256",
                "initialLiveReceiptSha256",
                "liveCollectorSha256",
                "liveRenewalGenesisSha256",
                "liveRenewalHelperSha256",
                "masterSourceBundleSha256",
                "masterSourceReceiptSha256",
                "phaseRunnerSha256",
                "priorStartSha256",
                "rawCustodySha256",
                "stageBundleSha256",
                "stageManifestSha256",
                "stageReceiptSha256",
                "transportSha256",
                "warmFinalSealSha256",
                "warmManifestSha256",
                "warmPlanSha256",
                "warmRunJournalSha256",
                "warmRunTerminalSha256",
                "warmSourceInitialSealSha256",
            )
        }
        phase_sources.update(
            {
                "controllerSha256": hashlib.sha256(SCRIPT.read_bytes()).hexdigest(),
                "liveCollectorSha256": context.live_collector_sha256,
                "masterSourceBundleSha256": context.master_source_bundle_sha256,
                "masterSourceReceiptSha256": context.master_source_receipt_sha256,
                "priorStartSha256": context.prior_start_sha256,
                "rawCustodySha256": context.raw_custody_sha256,
                "stageBundleSha256": context.stage_bundle_sha256,
                "stageManifestSha256": context.stage_manifest_sha256,
                "stageReceiptSha256": config.stage_receipt_sha256,
                "transportSha256": context.transport_sha256,
                "warmPlanSha256": context.warm_plan_sha256,
            }
        )
        plan = {
            "attempts": attempts,
            "concurrency": 1,
            "contractVersion": MODULE.PHASE_OWNED_PLAN_VERSION,
            "fixtureId": MODULE.FIXTURE_ID,
            "interAttemptDelayMs": 500,
            "maximumEvidenceBytes": MODULE.MAXIMUM_PHASE_EVIDENCE_BYTES,
            "nativeEligible": False,
            "noRetries": True,
            "officialTarget": None,
            "phaseGate": MODULE.PHASE_OWNED_GATE,
            "sources": phase_sources,
        }
        plan_raw = canonical(plan)
        plan_path = phase_root / "phase-plan.json"
        write(plan_path, plan_raw)
        plan_path.chmod(0o600)
        retained_live = phase_root / "live-receipts" / f"{ordinal:04d}.json"
        retained_live.write_bytes(config.live_receipt.read_bytes())
        retained_live.chmod(0o600)
        previous = {
            "contractVersion": "weather-native-fresh-cold-phase-receipt/v2",
            "fixtureId": MODULE.FIXTURE_ID,
            "ordinal": ordinal - 1,
            "phaseGate": MODULE.PHASE_OWNED_GATE,
            "status": "complete-attempt-nonpromotable",
        }
        previous_raw = canonical(previous)
        previous_path = phase_root / "receipts" / f"{ordinal - 1:04d}.json"
        write(previous_path, previous_raw)
        previous_path.chmod(0o600)
        selected_context = replace(
            context, phase_plan_sha256=hashlib.sha256(plan_raw).hexdigest()
        )
        selected_config = replace(
            config,
            evidence_root=(
                phase_root
                / "attempts"
                / f"attempt-{ordinal:04d}-{MODULE.cold_attempt_spec(config.attempt_id).stratum}"
            ),
            live_receipt=retained_live,
            phase_root=phase_root,
        )
        admitted = MODULE.preflight(
            selected_config, selected_context, now=now, phase_owned=True
        )
        grant = {
            "attemptId": config.attempt_id,
            "attemptRowSha256": context.attempt_row_sha256,
            "contractVersion": MODULE.PHASE_OWNED_GRANT_VERSION,
            "fixtureId": MODULE.FIXTURE_ID,
            "liveReceiptSha256": config.live_receipt_sha256,
            "nativeEligible": False,
            "officialTarget": None,
            "ordinal": ordinal,
            "phaseGate": MODULE.PHASE_OWNED_GATE,
            "phasePlanSha256": selected_context.phase_plan_sha256,
            "previousReceiptSha256": hashlib.sha256(previous_raw).hexdigest(),
            "proofKind": admitted.attempt_spec.proof_kind,
            "sourceBindingSha256": admitted.source_binding_sha256,
            "stratum": admitted.attempt_spec.stratum,
        }
        grant_raw = canonical(grant)
        grant_path = phase_root / "grants" / f"{ordinal:04d}.json"
        write(grant_path, grant_raw)
        grant_path.chmod(0o600)
        yield admitted, grant_raw, grant_path


class FakeTransport:
    """Retain a fixed controller protocol transcript."""

    # retain queued client packets
    def __init__(self, packets):
        self.packets = list(packets)
        self.sent = []
        self.receive_timeouts = []

    # retain one controller packet
    def send(self, packet, timeout=25):
        self.sent.append((packet, timeout))

    # return one queued client packet
    def receive(self, timeout):
        self.receive_timeouts.append(timeout)
        return self.packets.pop(0)


class FakeActions:
    """Provide complete local subprocess results for one protocol."""

    # prepare exact source-bound fixture bytes
    def __init__(self, admitted):
        self.preflight = admitted
        self.remote_dir = "/dev/shm/weather-native-cold.test"
        self.emergency_calls = 0
        self.fixture_claims = 0
        self.fixture_claim_timeouts = []
        self.guarded_cleanup_calls = 0
        self.start_timeouts = []
        self.known_hosts_sha256 = "9" * 64
        self.start_raw = canonical(self._start())
        self.stop_raw = canonical(self._stop())
        self.proof = {
            "contractVersion": "weather-page-d-loop-cold-proof/v1",
            "startedAt": "2026-11-28T19:59:57.000Z",
            "completedAt": "2026-11-28T20:00:00.000Z",
            "storageIdentity": {
                "volumeNames": [
                    MODULE.VOLUME_PREFIX + f"slot-{ordinal:02d}"
                    for ordinal in range(1, 6)
                ]
            },
            "target": {"volumeName": MODULE.TARGET_VOLUME},
            "inner": {"totalResidentAfter": 0},
            "outer": {"totalResidentAfter": 0},
        }
        self.proof_raw = canonical(self.proof)

    # construct one raw opening-ready output
    def _start(self):
        value = {
            "contractVersion": "weather-native-node-api/v1",
            "fixtureId": MODULE.FIXTURE_ID,
            "fixtureRoot": str(MODULE.FIXTURE_ROOT),
            "volumeName": MODULE.TARGET_VOLUME,
            "profile": "api-web",
            "apiInternalPort": 3001,
            "webInternalPort": 3000,
            "hostLoopbackPublicationVerified": False,
            "maintenanceListenerConfigured": False,
            "migrationExecuted": False,
            "workerExecuted": False,
            "webOrdinaryPagePrefetched": False,
            "webProductionMountsUsed": False,
            "apiInternalIPv4": "192.168.16.3",
            "apiInternalSubnet": "192.168.16.0/20",
            "webInternalIPv4": "192.168.16.4",
            "webInternalSubnet": "192.168.16.0/20",
            "apiInternalNetworkEndpointId": "a" * 64,
            "webInternalNetworkEndpointId": "b" * 64,
            "apiContainerId": "c" * 64,
            "apiContainerName": "fixture-api",
            "webContainerId": "d" * 64,
            "webContainerName": "fixture-web",
            "postgresContainerId": "e" * 64,
            "postgresContainerName": "fixture-postgres",
            "networkId": "f" * 64,
            "startedAt": "2026-11-28T20:00:00Z",
            "exclusiveResourceV2": {
                "lifecycleId": MODULE.FIXTURE_ID + ":" + "1" * 32,
                "nativeEligible": False,
                "officialTarget": None,
                "workerIncluded": False,
                "sourceBinding": self.preflight.source_binding,
                "packets": [
                    {
                        "packet": {
                            "phase": phase,
                            "sourceBindingSha256": self.preflight.source_binding_sha256,
                        }
                    }
                    for phase in ("opening", "ready")
                ],
            },
        }
        # duplicate every independently derived source field
        for field in MODULE.SOURCE_BINDING_OUTER_FIELDS:
            value[field] = self.preflight.source_binding[field]
        return value

    # construct one raw stopped output
    def _stop(self):
        return {
            "contractVersion": "weather-native-node-api/v1",
            "fixtureId": MODULE.FIXTURE_ID,
            "status": "stopped",
            "stoppedAt": "2026-11-28T20:00:03Z",
            "exclusiveResourceV2": {
                "captureError": None,
                "nativeEligible": False,
                "officialTarget": None,
                "workerIncluded": False,
                "parentCleanup": {"state": "removed"},
                "terminalPacket": {"packetSha256": "2" * 64},
            },
        }

    # return one exact cold proof
    def cold_proof(self):
        return subprocess.CompletedProcess([], 0, self.proof_raw, b"")

    # return one raw source-bound start
    def start_fixture(self, timeout=30):
        self.start_timeouts.append(timeout)
        return subprocess.CompletedProcess([], 0, self.start_raw, b"")

    # claim one fake fixture lifecycle before allocation
    def claim_fixture(self, timeout=30):
        self.fixture_claims += 1
        self.fixture_claim_timeouts.append(timeout)
        return subprocess.CompletedProcess([], 0, b"fixture-owner-claimed\n", b"")

    # return one ownership-guarded raw source-bound stop
    def guarded_fixture_cleanup(self):
        self.guarded_cleanup_calls += 1
        return subprocess.CompletedProcess([], 0, self.stop_raw, b"")

    # retain one safety cleanup call
    def emergency_stop(self):
        self.emergency_calls += 1
        return subprocess.CompletedProcess([], 0, b"", b"")

    # return one exact nonpromotable semantic replay
    def verify_raw_semantics(self, raw_outputs, raw_sha256s, lifecycle_id):
        value = {
            "contractVersion": "weather-native-exclusive-http-raw-custody/v1",
            "fixtureId": MODULE.FIXTURE_ID,
            "lifecycleId": lifecycle_id,
            "nativeEligible": False,
            "officialTarget": None,
            "rawOutputSha256s": raw_sha256s,
            "sourceBindingSha256": self.preflight.source_binding_sha256,
            "resourceSequence": {
                "authority": {"nativeEligible": False, "promotable": False}
            },
        }
        return subprocess.CompletedProcess([], 0, canonical(value), b"")

    # return one exact mocked physical guard snapshot
    def physical_check(self):
        containers = {
            role: {
                "id": row["id"],
                "imageConfigId": row["imageConfigId"],
                "repoDigest": row["repoDigest"],
                "pid": row["pid"],
                "running": True,
                "health": "healthy",
            }
            for role, row in self.preflight.live_receipt["containers"].items()
        }
        retention = {
            "kind": "weather-native-rust-rewrite-retention-extension",
            "approvalAuthority": "ansel",
            "fixtureId": MODULE.FIXTURE_ID,
            "fixtureRoot": str(MODULE.FIXTURE_ROOT),
            "markerSha256": self.preflight.source_binding["markerSha256"],
            "previousApprovedCapSha256": self.preflight.stage_manifest[
                "approvedCapSha256"
            ],
            "extensionSeconds": 172800,
            "expiryTimerName": f"weather-native-fixture-expiry-{MODULE.FIXTURE_ID}-extension48h.timer",
            "storageChange": "retention-only-no-growth",
            "expiresAt": "2026-11-30T20:00:00Z",
            "previousExpiresAt": "2026-11-28T20:00:00Z",
        }
        volumes = {
            MODULE.VOLUME_PREFIX + f"slot-{ordinal:02d}": (
                ["PG_VERSION"] if ordinal == 1 else []
            )
            for ordinal in range(1, 6)
        }
        value = {
            "memAvailable": 5 * 2**30,
            "load1": 1,
            "cpuIdle": 80,
            "cpuIowait": 5,
            "swapTotal": 2**30,
            "swapFree": 2**30,
            "outerFree": 9 * 2**30,
            "innerFree": 5 * 2**30,
            "fixtureContainers": [],
            "fixtureNetworks": [],
            "nodeSessionExists": False,
            "markerSha256": self.preflight.source_binding["markerSha256"],
            "approvedCapSha256": self.preflight.stage_manifest["approvedCapSha256"],
            "restoreHandoffSha256": self.preflight.source_binding[
                "restoreHandoffSha256"
            ],
            "stageReceiptSha256": self.preflight.config.stage_receipt_sha256,
            "retentionExtensionSha256": self.preflight.stage_manifest[
                "retentionExtensionSha256"
            ],
            "currentReleaseSha256": self.preflight.source_binding[
                "currentReleaseStateSha256"
            ],
            "deploymentEnvironmentSha256": self.preflight.source_binding[
                "deploymentEnvironmentSha256"
            ],
            "retention": retention,
            "timer": {
                "ActiveState": "active",
                "LoadState": "loaded",
                "UnitFileState": "transient",
            },
            "volumes": volumes,
            "productionContainers": containers,
        }
        return subprocess.CompletedProcess([], 0, canonical(value), b"")

    # return one exact mocked master evaluator-session admission snapshot
    def master_physical_check(self):
        value = {
            "hostname": "master",
            "bootId": MODULE.MASTER_BOOT_ID,
            "nodeSha256": MODULE.MASTER_NODE_SHA256,
            "nodeVersion": MODULE.MASTER_NODE_VERSION,
            "effectiveHeadroom": 5 * 2**30,
            "clientCpuSomeAvg10": 0.0,
            "clientIoFullAvg10": 0.0,
            "clientMemoryFullAvg10": 0.0,
            "hostMemoryFullAvg10": 0.0,
            "scratchFilesystem": "tmpfs",
            "scratchFree": 128 * 2**20,
            "intensive": [],
            "port13001Free": True,
        }
        return subprocess.CompletedProcess([], 0, canonical(value), b"")


# construct one exact terminal client packet
def terminal_packet(admitted, actions, prepared, cleaned):
    attempt_id = admitted.config.attempt_id
    spec = admitted.attempt_spec
    operation_id = spec.operation_id
    prestart = "prestartProof" in prepared
    fixture_authority = {
        "contractVersion": "weather-backend-performance-direct-fixture-authority/v1",
        "fixtureId": MODULE.FIXTURE_ID,
        "origin": "http://127.0.0.1:13001/",
        "sourceReceiptSha256": admitted.config.live_receipt_sha256,
    }
    lifecycle = {
        "attemptId": attempt_id,
        "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
        "contractVersion": "weather-backend-performance-direct-fixture-lifecycle/v1",
        "fixtureAuthoritySha256": hashlib.sha256(
            canonical(fixture_authority)
        ).hexdigest(),
        "processIdentitySha256": prepared["api"]["processIdentitySha256"],
        "readyAt": prepared["api"]["readyAt"],
        "startedAt": prepared["api"]["startedAt"],
    }
    source_proof = prepared["prestartProof"] if prestart else actions.proof
    source_proof_raw = canonical(source_proof)
    physical = {
        "attemptId": attempt_id,
        "completedAt": source_proof["completedAt"],
        "contractVersion": "weather-backend-performance-direct-physical-proof/v1",
        "sourceContractVersion": source_proof["contractVersion"],
        "sourceProof": source_proof,
        "sourceProofSha256": hashlib.sha256(source_proof_raw).hexdigest(),
    }
    preparation = {
        "fixtureAuthoritySha256": lifecycle["fixtureAuthoritySha256"],
        "lifecycleSha256": hashlib.sha256(canonical(lifecycle)).hexdigest(),
        "physicalProofSha256": hashlib.sha256(canonical(physical)).hexdigest(),
        "sourceProofSha256": hashlib.sha256(source_proof_raw).hexdigest(),
    }
    row = {
        "attemptId": attempt_id,
        "elapsedNanoseconds": 1,
        "errorCategory": None,
        "httpStatus": 200,
        "operationId": operation_id,
        "preparationClassification": spec.expected_preparation_classification,
        "requestBodyBytes": 0,
        "responseBodyBytes": 1,
        "runSlotId": "run-slot-01",
        "semanticClassification": "complete-html-or-json",
        "stratum": spec.stratum,
        "terminalCategory": "completed",
    }
    operation_receipt = {
        "attemptDenominator": {"observedAttempts": 1, "plannedAttempts": 1},
        "evidenceClass": "physical-http-unadjudicated",
        "nativeEligible": False,
        "operationStratum": {
            "observedAttempts": 1,
            "operationId": operation_id,
            "stratum": spec.stratum,
        },
        "sourceBinding": {
            "preparationEvidenceSha256": hashlib.sha256(
                canonical([preparation])
            ).hexdigest(),
            "sourceAttemptIds": [attempt_id],
        },
        "terminalCounts": {"completed": 1, "error": 0, "timeout": 0},
    }
    bound_attempt = admitted.canonical_attempt
    proof_sha256 = hashlib.sha256(source_proof_raw).hexdigest()
    controller_evidence = {
        "cleanedPacketSha256": hashlib.sha256(canonical(cleaned)).hexdigest(),
        "endpointIdSha256": prepared["api"]["endpointIdSha256"],
        "knownHostsSha256": actions.known_hosts_sha256,
        "networkIdSha256": prepared["api"]["networkIdSha256"],
        "preparedPacketSha256": hashlib.sha256(canonical(prepared)).hexdigest(),
        "remotePort": admitted.expected_remote_port,
    }
    # include the target projection digest only for the non-database protocol
    if prestart:
        controller_evidence["prestartProofSha256"] = proof_sha256
    terminal = {
        "type": "terminal",
        "contractVersion": "weather-backend-performance-direct-native-cold-client/v1",
        "attemptId": attempt_id,
        "cleanup": {"code": None, "message": None, "status": "complete"},
        "coldProofSha256": None
        if prestart
        else hashlib.sha256(actions.proof_raw).hexdigest(),
        "controllerEvidence": controller_evidence,
        "result": {
            "attempts": [row],
            "binding": {
                "contractVersion": "weather-backend-performance-direct-binding/v1",
                "directConfiguration": {
                    "attempts": [bound_attempt],
                    "baseUrl": "http://127.0.0.1:13001/",
                    "contractVersion": "weather-backend-performance-direct-input/v1",
                    "generation": "node-v1",
                    "maximumResponseBytes": 16777216,
                    "resourceInterval": None,
                    "role": "baseline",
                    "runId": ("native-cold-" + attempt_id.replace(":", "."))[:128],
                },
                "executionClass": "caller-supplied-origin-read-only-http",
                "role": "baseline",
                "workloadIdentity": {
                    "algorithm": "SHA-256",
                    "value": MODULE.workload_identity_sha256(bound_attempt),
                },
                "workloadSource": {
                    "functionalDefinitionSha256": MODULE.FUNCTIONAL_DEFINITION_SHA256,
                    "functionalScheduleVersion": MODULE.FUNCTIONAL_SCHEDULE_VERSION,
                    "selectedAttemptCount": 1,
                    "workloadSha256": MODULE.WORKLOAD_SHA256,
                },
            },
            "completedAt": "2026-11-28T20:00:04.000Z",
            "comparison": {
                "approvedBaselineSummarySha256": MODULE.APPROVED_WARM_SUMMARY_SHA256,
                "approvedObservedPauseBoundaries": [1840, 2990, 4160, 5203, 5205, 5400],
                "approvedObservedPauseDurationMs": 252987,
                "approvedPausePolicy": MODULE.APPROVED_PAUSE_POLICY,
                "approvedProcessBoundaryAfterAttempt": 741,
                "comparisonEligible": False,
                "limitation": MODULE.COMPARISON_LIMITATION,
                "matchedPolicy": MODULE.APPROVED_MATCHED_POLICY,
                "requiredProcessSegments": 2,
            },
            "contractVersion": "weather-backend-performance-direct-native-http-client/v1",
            "nativeEligibility": "requires-external-proof-adjudication",
            "operationReceipts": [operation_receipt],
            "policy": {
                "concurrency": 1,
                "maximumDurationMs": 28800000,
                "noRetries": True,
                "pacingMs": 500,
                "warmTimeoutMs": 60000,
            },
            "preparationEvidence": [preparation],
            "sourceAttemptIds": [attempt_id],
            "startedAt": "2026-11-28T20:00:00.000Z",
            "status": "complete",
            "stopReason": None,
            "terminalCounts": {"completed": 1, "error": 0, "timeout": 0},
        },
    }
    # retain the exact alternate terminal proof selectors only on non-DB attempts
    if prestart:
        terminal["preparationKind"] = spec.stratum
        terminal["prestartProofSha256"] = proof_sha256
    return terminal


# construct one actual-shape nonpromotable target prestart projection
def prestart_projection(admitted, actions):
    start = json.loads(actions.start_raw)
    lifecycle_id = start["exclusiveResourceV2"]["lifecycleId"]
    cleanup_identity = {
        field: start[field]
        for field in (
            "fixtureId",
            "networkId",
            "apiContainerId",
            "postgresContainerId",
            "apiInternalNetworkEndpointId",
            "webContainerId",
            "webInternalNetworkEndpointId",
        )
    }
    cleanup_sha256 = hashlib.sha256(
        json.dumps(cleanup_identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    role_sources = {
        "api": (
            start["apiContainerId"],
            start["apiContainerName"],
            start["serverImageId"],
        ),
        "postgres": (
            start["postgresContainerId"],
            start["postgresContainerName"],
            start["postgresImageId"],
        ),
        "web": (
            start["webContainerId"],
            start["webContainerName"],
            start["webImageId"],
        ),
    }
    roles = {
        role: {
            "binding": {},
            "containerId": source[0],
            "imageId": source[2],
            "name": source[1],
            "pid": 1000 + ordinal,
            "running": True,
            "startedAt": "2026-11-28T19:59:59.000Z",
        }
        for ordinal, (role, source) in enumerate(role_sources.items(), start=1)
    }
    process_identity = {
        "contractVersion": "weather-native-exclusive-http-process-identity/v1",
        "fixtureId": MODULE.FIXTURE_ID,
        "lifecycleId": lifecycle_id,
        "prestartObservationSha256": "4" * 64,
        "roles": roles,
    }
    process_sha256 = hashlib.sha256(canonical(process_identity)).hexdigest()
    raw_sha256 = hashlib.sha256(actions.start_raw).hexdigest()
    proof = {
        "attemptId": admitted.config.attempt_id,
        "cleanupIdentitySha256": cleanup_sha256,
        "completedAt": "2026-11-28T20:00:00.000Z",
        "contractVersion": "weather-backend-native-exclusive-prestart-proof/v1",
        "fixtureId": MODULE.FIXTURE_ID,
        "openingPacketSha256": "1" * 64,
        "processIdentitySha256": process_sha256,
        "profile": "api-web",
        "rawStartSha256": raw_sha256,
        "readyPacketSha256": "2" * 64,
        "sliceRecordSha256": "3" * 64,
        "sourceBindingSha256": admitted.source_binding_sha256,
        "sourceReceiptSha256": admitted.config.live_receipt_sha256,
        "stratum": admitted.attempt_spec.stratum,
        "webOrdinaryPagePrefetched": False,
        "webProductionMountsUsed": False,
        "webReadinessPaths": ["/api/v1/health"],
    }
    return {
        "api": {
            "bridgeIpv4": start["webInternalIPv4"],
            "cleanupIdentitySha256": cleanup_sha256,
            "endpointIdSha256": hashlib.sha256(
                start["webInternalNetworkEndpointId"].encode()
            ).hexdigest(),
            "networkIdSha256": hashlib.sha256(start["networkId"].encode()).hexdigest(),
            "port": 3000,
            "processIdentitySha256": process_sha256,
            "readyAt": "2026-11-28T20:00:00.000Z",
            "startedAt": "2026-11-28T19:59:59.000Z",
        },
        "attemptId": admitted.config.attempt_id,
        "authority": {
            "nativeEligible": False,
            "officialTarget": None,
            "promotable": False,
            "reason": "prestart custody is not workload receipt authority",
        },
        "cleanupIdentity": cleanup_identity,
        "containerIdentities": process_identity,
        "contractVersion": "weather-native-exclusive-http-prestart-raw-projection/v1",
        "custody": {
            "handoffSha256": raw_sha256,
            "journalSha256": "5" * 64,
            "openingPacketSha256": proof["openingPacketSha256"],
            "readyPacketSha256": proof["readyPacketSha256"],
            "sliceRecordSha256": proof["sliceRecordSha256"],
            "sourceBindingSha256": admitted.source_binding_sha256,
        },
        "fixtureId": MODULE.FIXTURE_ID,
        "lifecycleId": lifecycle_id,
        "prestartObservation": {
            "closedAt": "2026-11-28T20:00:00.000Z",
            "contractVersion": "weather-native-exclusive-http-prestart-observation/v1",
            "openedAt": "2026-11-28T19:59:59.900Z",
            "phase": "workload",
            "sliceRecordSha256": proof["sliceRecordSha256"],
            "waveSha256": "4" * 64,
        },
        "prestartProof": proof,
        "stratum": admitted.attempt_spec.stratum,
    }


class FreshColdControllerTests(unittest.TestCase):
    """Verify local gates and injected protocol edges."""

    # reject a controller-owned write before its reserved aggregate can grow
    def test_create_once_refuses_direct_evidence_beyond_attempt_reservation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = (
                Path(temporary)
                / "blueberry-native-slot01-db-os-cold-fresh-20990101-000000"
            )
            root.mkdir(mode=0o700)
            existing = root / "bounded-existing.bin"
            # use one sparse logical file without allocating persistent storage
            with existing.open("xb") as handle:
                handle.truncate(MODULE.MAX_DIRECT_CONTROLLER_EVIDENCE_BYTES)
            existing.chmod(0o600)
            refused = root / "refused.bin"
            with self.assertRaisesRegex(
                MODULE.ControllerError,
                "controller direct evidence write exceeds its bound",
            ):
                MODULE.create_once(refused, b"x")
            self.assertFalse(refused.exists())

    # stop the direct evidence scan on the first member beyond its fixed bound
    def test_controller_evidence_scan_does_not_exhaust_excess_members(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = (
                Path(temporary)
                / "blueberry-native-slot01-db-os-cold-fresh-20990101-000000"
            )
            root.mkdir(mode=0o700)
            metadata = SimpleNamespace(
                st_dev=1,
                st_ino=1,
                st_mode=0o100600,
                st_nlink=1,
                st_size=1,
                st_mtime_ns=1,
                st_ctime_ns=1,
            )
            observed = []

            # expose one excess member and reject any eager fifth read
            def bounded_iterator():
                # yield only through the exact first excess member
                for ordinal in range(1, 6):
                    observed.append(ordinal)
                    # old eager sorting would consume this forbidden fifth member
                    if ordinal == 5:
                        raise AssertionError("scanner exhausted an unbounded iterator")
                    yield SimpleNamespace(
                        name=f"member-{ordinal}",
                        path=str(root / f"member-{ordinal}"),
                        stat=lambda follow_symlinks=False: metadata,
                    )

            with (
                mock.patch.object(MODULE, "MAX_CONTROLLER_EVIDENCE_MEMBERS", 3),
                mock.patch.object(
                    MODULE.os,
                    "scandir",
                    return_value=contextlib.nullcontext(bounded_iterator()),
                ),
                self.assertRaisesRegex(
                    MODULE.ControllerError, "member count exceeds its bound"
                ),
            ):
                MODULE.controller_evidence_snapshot(root)
            self.assertEqual(observed, [1, 2, 3, 4])

    # refuse a seal before retaining or sorting an excess mocked member set
    def test_controller_seal_stops_on_first_excess_member(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = (
                Path(temporary)
                / "blueberry-native-slot01-db-os-cold-fresh-20990101-000000"
            )
            root.mkdir(mode=0o700)
            metadata = SimpleNamespace(
                st_dev=1,
                st_ino=1,
                st_mode=0o100600,
                st_nlink=1,
                st_size=1,
                st_mtime_ns=1,
                st_ctime_ns=1,
            )
            observed = []

            # expose one excess seal member and forbid eager iterator exhaustion
            def bounded_iterator():
                # yield only through the exact first excess member
                for ordinal in range(1, 6):
                    observed.append(ordinal)
                    # reject the fifth member before any unbounded seal allocation
                    if ordinal == 5:
                        raise AssertionError("seal exhausted an unbounded iterator")
                    yield SimpleNamespace(
                        name=f"member-{ordinal}",
                        path=str(root / f"member-{ordinal}"),
                        stat=lambda follow_symlinks=False: metadata,
                    )

            with (
                mock.patch.object(MODULE, "MAX_CONTROLLER_EVIDENCE_MEMBERS", 3),
                mock.patch.object(
                    MODULE.os,
                    "scandir",
                    return_value=contextlib.nullcontext(bounded_iterator()),
                ),
                self.assertRaisesRegex(
                    MODULE.ControllerError, "member count exceeds its bound"
                ),
            ):
                MODULE.seal_evidence(root)
            self.assertEqual(observed, [1, 2, 3, 4])
            self.assertFalse((root / "SHA256SUMS").exists())

    # apply the fixed child file-size limit to the actual master client process
    def test_master_client_stderr_has_child_rlimit_before_launch(self):
        actions = object.__new__(MODULE.RemoteActions)
        actions.master_command = lambda _command: ["ssh", "master"]
        with mock.patch.object(MODULE.subprocess, "Popen") as popen:
            actions.master_popen("fixed-command", io.BytesIO())
        self.assertEqual(
            popen.call_args.args[0],
            [
                "/usr/bin/prlimit",
                "--fsize=8388608:8388608",
                "--",
                "ssh",
                "master",
            ],
        )
        self.assertNotIn("preexec_fn", popen.call_args.kwargs)
        self.assertEqual(MODULE.MAX_MASTER_CLIENT_STDERR_BYTES, 8 * 1024 * 1024)

    # bind the generated fixture command to the target helper's actual timeout gate
    def test_start_fixture_uses_target_minimum_inside_unchanged_outer_deadline(self):
        actions = object.__new__(MODULE.RemoteActions)
        actions.preflight = SimpleNamespace(
            stage_manifest={
                "sources": {"native-benchmark-node-api.py": {"sha256": "a" * 64}}
            },
            config=SimpleNamespace(stage_receipt_sha256="b" * 64),
        )
        actions.blueberry = lambda command, timeout: (command, timeout)
        command, outer_timeout = actions.start_fixture(30)
        # select the one generated helper lifecycle command
        start_line = next(
            line
            for line in command.splitlines()
            if "native-benchmark-node-api.py start" in line
        )
        tokens = shlex.split(start_line)
        argv = tokens[tokens.index("start") :]
        self.assertEqual(tokens[:3], ["exec", "timeout", "29"])
        self.assertEqual(outer_timeout, 30)
        self.assertEqual(
            argv[argv.index("--ready-timeout-seconds") + 1],
            str(MODULE.FIXTURE_READY_TIMEOUT_SECONDS),
        )
        # admit the generated command through the actual helper main without lifecycle I/O
        with (
            mock.patch.object(NODE_API, "lock_fixture_root", return_value=41) as lock,
            mock.patch.object(NODE_API, "start", return_value=0) as start,
            mock.patch.object(NODE_API.os, "close") as close,
        ):
            self.assertEqual(NODE_API.main(argv), 0)
        self.assertEqual(start.call_args.args[0].ready_timeout_seconds, 30)
        lock.assert_called_once_with(Path(MODULE.FIXTURE_ROOT))
        close.assert_called_once_with(41)
        invalid = list(argv)
        invalid[invalid.index("--ready-timeout-seconds") + 1] = "20"
        # reproduce the stopped run's exact pre-lifecycle helper failure projection
        with (
            mock.patch.object(NODE_API, "lock_fixture_root") as invalid_lock,
            mock.patch.object(NODE_API, "start") as invalid_start,
            self.assertRaises(NODE_API.FixtureError) as failure,
        ):
            NODE_API.main(invalid)
        invalid_lock.assert_not_called()
        invalid_start.assert_not_called()
        stderr = f"native Node API fixture failed: {failure.exception}\n".encode()
        self.assertEqual(
            stderr,
            b"native Node API fixture failed: listen port or readiness timeout is outside supported bounds\n",
        )
        self.assertEqual(
            hashlib.sha256(stderr).hexdigest(),
            "92d373636b2a18f93180ddcbf69f3d96d91de9c1b4e73707a55159f5085f7359",
        )

    # hold one exact existing nonblocking resource lock until context exit
    def test_resource_heavy_lock_is_exclusive_and_released(self):
        with tempfile.TemporaryDirectory() as temp:
            repository = Path(temp)
            lock_root = repository / ".omx/ultragoal"
            lock_root.mkdir(parents=True)
            lock_path = lock_root / "resource-heavy.lock"
            lock_path.write_bytes(b"")
            lock_path.chmod(0o600)
            context = mock.Mock(repository=repository)
            with MODULE.resource_heavy_lock(context) as identity:
                self.assertEqual(identity["path"], str(lock_path))
                competing = lock_path.open("r+")
                try:
                    with self.assertRaises(BlockingIOError):
                        MODULE.fcntl.flock(
                            competing.fileno(),
                            MODULE.fcntl.LOCK_EX | MODULE.fcntl.LOCK_NB,
                        )
                finally:
                    competing.close()
            with MODULE.resource_heavy_lock(context):
                pass
            with (
                self.assertRaisesRegex(RuntimeError, "guarded failure"),
                MODULE.resource_heavy_lock(context),
            ):
                raise RuntimeError("guarded failure")
            with MODULE.resource_heavy_lock(context):
                pass

    # admit one complete local source closure
    def test_preflight_accepts_complete_warm_and_fresh_source(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
        self.assertEqual(admitted.warm_terminal["terminalComplete"], 5600)
        self.assertEqual(admitted.expected_remote_port, 3000)
        self.assertEqual(
            admitted.source_binding["producerSourceSha256s"],
            {
                name: admitted.stage_manifest["sources"][name]["sha256"]
                for name in MODULE.EXCLUSIVE_SOURCE_FILES
            },
        )

    # close every slot-01 cold ordinal to one immutable reviewed proof strategy
    def test_cold_attempt_specs_close_exact_phase_order(self):
        self.assertEqual(len(MODULE.APPLICATION_CACHE_COLD_ATTEMPTS), 3)
        self.assertEqual(len(MODULE.PROCESS_POOL_COLD_ATTEMPTS), 28)
        self.assertEqual(len(MODULE.DB_OS_COLD_ATTEMPTS), 28)
        app = MODULE.cold_attempt_spec(MODULE.ALL_COLD_ATTEMPTS[0])
        process = MODULE.cold_attempt_spec(MODULE.ALL_COLD_ATTEMPTS[3])
        database = MODULE.cold_attempt_spec(MODULE.ALL_COLD_ATTEMPTS[31])
        self.assertEqual(app.proof_kind, "exclusive-prestart")
        self.assertEqual(
            app.expected_preparation_classification,
            "fresh-disposable-application-cache",
        )
        self.assertEqual(process.proof_kind, "exclusive-prestart")
        self.assertEqual(
            process.expected_preparation_classification,
            "fresh-disposable-os-process-and-loopback-listener",
        )
        self.assertEqual(database.proof_kind, "db-os-d-loop")
        with self.assertRaisesRegex(MODULE.ControllerError, "canonical slot-01"):
            MODULE.cold_attempt_spec(
                "planned-functional-v4-r2:run-slot-01:1120:page.home:process-pool-cold"
            )

    # require one independently hashed exact next prefix before a non-DB attempt
    def test_non_db_preflight_requires_exact_phase_prefix(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = non_db_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
            self.assertEqual(admitted.attempt_spec.stratum, "application-cache-cold")
            self.assertEqual(admitted.phase_prefix["completedAttemptIds"], [])
            skipped = replace(config, attempt_id=MODULE.ALL_COLD_ATTEMPTS[1])
            with self.assertRaisesRegex(MODULE.ControllerError, "exact next"):
                MODULE.preflight(skipped, context, now=now)
            wrong_root = replace(
                config,
                evidence_root=context.repository
                / ".omx/evidence/blueberry-native-slot01-process-pool-cold-fresh-20990101-000000",
            )
            with self.assertRaisesRegex(MODULE.ControllerError, "stratum-bound"):
                MODULE.preflight(wrong_root, context, now=now)
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = non_db_preflight(temp, completed=3)
            admitted = MODULE.preflight(config, context, now=now)
            self.assertEqual(admitted.attempt_spec.stratum, "process-pool-cold")
            with self.assertRaisesRegex(MODULE.ControllerError, "exact next"):
                MODULE.validate_phase_prefix(
                    config,
                    context,
                    admitted.source_binding_sha256,
                    datetime.datetime(
                        2026, 11, 28, 19, 59, 0, 499000, tzinfo=datetime.timezone.utc
                    ),
                )

    # bind the target prestart verifier command and bounded stdin to staged source
    def test_non_db_prestart_verifier_uses_exact_target_source_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = non_db_preflight(temp)
            secret = Path(temp) / "host-login.env"
            secret.write_text("ANSEL_HOST_PASSWORD='test-only'\n")
            secret.chmod(0o600)
            admitted = MODULE.preflight(
                replace(config, sudo_password_file=secret), context, now=now
            )
            actions = MODULE.RemoteActions(admitted, Path(temp))
            captured = {}

            # retain the protected command and payload without invoking ssh or sudo
            def blueberry(command, timeout, payload=b""):
                captured.update(command=command, timeout=timeout, payload=payload)
                return subprocess.CompletedProcess([], 0, b"{}\n", b"")

            actions.blueberry = blueberry
            raw_start = canonical({"retained": "raw-start"})
            actions.verify_prestart(
                raw_start,
                hashlib.sha256(raw_start).hexdigest(),
                MODULE.FIXTURE_ID + ":" + "1" * 32,
                17.5,
            )
            payload = json.loads(captured["payload"])
            self.assertEqual(captured["timeout"], 17.5)
            self.assertIn("validate_exclusive_http_prestart_raw", captured["command"])
            self.assertIn("helper-stage.json", captured["command"])
            self.assertEqual(payload["attemptId"], admitted.config.attempt_id)
            self.assertEqual(payload["stratum"], admitted.attempt_spec.stratum)
            self.assertEqual(
                payload["rawStartSha256"], hashlib.sha256(raw_start).hexdigest()
            )

    # drive one non-DB alternate proof through raw projection and semantic replay
    def test_non_db_protocol_uses_prestart_projection_inside_deadline(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = non_db_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
            actions = FakeActions(admitted)
            projection = prestart_projection(admitted, actions)
            prepared = MODULE.validate_prestart_projection(
                projection,
                admitted,
                actions.start_raw,
                projection["lifecycleId"],
            )
            cleaned = {
                "type": "cleaned",
                "attemptId": admitted.config.attempt_id,
                "fixtureId": MODULE.FIXTURE_ID,
                "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
                "stoppedAt": "2026-11-28T20:00:03.000Z",
            }
            transport = FakeTransport(
                [
                    {"type": "prepare", "attemptId": admitted.config.attempt_id},
                    {
                        "type": "cleanup",
                        "attemptId": admitted.config.attempt_id,
                        "fixtureId": MODULE.FIXTURE_ID,
                        "cleanupIdentitySha256": prepared["api"][
                            "cleanupIdentitySha256"
                        ],
                    },
                    terminal_packet(admitted, actions, prepared, cleaned),
                ]
            )
            captured = []

            # retain each fixture output before controller parsing
            def capture(phase, callback):
                completed = callback()
                captured.append((phase, completed.stdout))
                return {
                    "nativeEligible": False,
                    "officialTarget": None,
                    "result": {"phase": phase, "completed": True},
                    "rawOutput": completed.stdout,
                }

            outputs = [actions.start_raw, actions.stop_raw]
            custody = {
                "contractVersion": "weather-native-benchmark-client-raw-custody/v1",
                "nativeEligible": False,
                "officialTarget": None,
                "rawOutputs": outputs,
                "rawOutputSha256s": [
                    hashlib.sha256(raw).hexdigest() for raw in outputs
                ],
            }
            evidence = Path(temp) / "prestart-evidence"
            evidence.mkdir()

            # return the actual-shape projection through the separate verifier path
            def verify_prestart(raw_start, raw_sha256, lifecycle_id, timeout):
                self.assertEqual(raw_start, actions.start_raw)
                self.assertEqual(raw_sha256, hashlib.sha256(raw_start).hexdigest())
                self.assertEqual(lifecycle_id, projection["lifecycleId"])
                self.assertLessEqual(timeout, 30)
                return subprocess.CompletedProcess([], 0, canonical(projection), b"")

            actions.verify_prestart = verify_prestart
            lifecycle_state = {
                "claimed": False,
                "cleanupAttempted": False,
                "cleanupAcknowledged": False,
                "protocolExited": False,
            }
            # an extra clock value represents expiry before cleanup custody
            clock_values = iter((1000.0, 1000.0, 1001.0, 1002.0, 1029.0, 1035.0))
            proof, terminal, retained, semantic = MODULE.drive_protocol(
                admitted,
                transport,
                actions,
                capture,
                lambda: custody,
                None,
                None,
                lambda: None,
                actions.claim_fixture,
                actions.verify_raw_semantics,
                lifecycle_state,
                prestart_verify=lambda raw, lifecycle, timeout: (
                    MODULE.obtain_prestart_verifier(
                        actions, evidence, admitted, raw, lifecycle, timeout
                    )
                ),
                monotonic=lambda: next(clock_values),
            )
            self.assertIsNone(proof)
            self.assertEqual(terminal["coldProofSha256"], None)
            self.assertEqual(retained["rawOutputs"], outputs)
            self.assertFalse(semantic["nativeEligible"])
            self.assertEqual([phase for phase, _ in captured], ["start", "stop"])
            self.assertEqual(actions.start_timeouts, [29.0])
            self.assertEqual(actions.fixture_claim_timeouts, [30.0])
            self.assertEqual(transport.receive_timeouts, [25, 120, 25])
            self.assertEqual(actions.guarded_cleanup_calls, 1)
            self.assertNotIn("coldProofBase64", transport.sent[0][0])
            self.assertEqual(
                transport.sent[0][0]["preparationKind"], "application-cache-cold"
            )
            self.assertEqual(transport.sent[1][0], prepared)
            self.assertTrue((evidence / "prestart-verifier-command.json").is_file())
            receipt = MODULE.build_phase_receipt(admitted, terminal)
            self.assertEqual(
                receipt["completedAttemptIds"], [admitted.config.attempt_id]
            )

    # clean the exact claimed fixture once after a retained projection failure
    def test_non_db_projection_failure_uses_guarded_final_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = non_db_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
            actions = FakeActions(admitted)
            transport = FakeTransport(
                [{"type": "prepare", "attemptId": admitted.config.attempt_id}]
            )
            evidence = Path(temp) / "failed-prestart"
            evidence.mkdir()

            # retain a complete raw start before the separate projection failure
            def capture(phase, callback):
                completed = callback()
                return {
                    "nativeEligible": False,
                    "officialTarget": None,
                    "result": {"phase": phase, "completed": True},
                    "rawOutput": completed.stdout,
                }

            # fail the target projection after its exact raw command custody
            def verify_prestart(raw_start, raw_sha256, lifecycle_id, timeout):
                return subprocess.CompletedProcess(
                    [], 1, b"partial-projection", b"projection failed\n"
                )

            actions.verify_prestart = verify_prestart
            lifecycle_state = {
                "claimed": False,
                "cleanupAttempted": False,
                "cleanupAcknowledged": False,
                "protocolExited": False,
            }
            with self.assertRaisesRegex(
                MODULE.ControllerError, "prestart verifier command failed"
            ):
                MODULE.drive_protocol(
                    admitted,
                    transport,
                    actions,
                    capture,
                    lambda: None,
                    None,
                    None,
                    lambda: None,
                    actions.claim_fixture,
                    actions.verify_raw_semantics,
                    lifecycle_state,
                    prestart_verify=lambda raw, lifecycle, timeout: (
                        MODULE.obtain_prestart_verifier(
                            actions, evidence, admitted, raw, lifecycle, timeout
                        )
                    ),
                    monotonic=lambda: 1000.0,
                )
            self.assertTrue(lifecycle_state["claimed"])
            self.assertFalse(lifecycle_state["cleanupAttempted"])
            self.assertTrue(
                MODULE.finalize_fixture_owner(actions, evidence, lifecycle_state)
            )
            self.assertEqual(actions.guarded_cleanup_calls, 1)
            self.assertEqual(
                (evidence / "prestart-verifier.stdout").read_bytes(),
                b"partial-projection",
            )

    # retain one complete non-DB HTTP error without misclassifying it as success
    def test_non_db_terminal_accepts_complete_http_error(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = non_db_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
            actions = FakeActions(admitted)
            projection = prestart_projection(admitted, actions)
            prepared = MODULE.validate_prestart_projection(
                projection,
                admitted,
                actions.start_raw,
                projection["lifecycleId"],
            )
            cleaned = {
                "type": "cleaned",
                "attemptId": admitted.config.attempt_id,
                "fixtureId": MODULE.FIXTURE_ID,
                "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
                "stoppedAt": "2026-11-28T20:00:03.000Z",
            }
            packet = terminal_packet(admitted, actions, prepared, cleaned)
            packet["result"]["attempts"][0].update(
                {
                    "errorCategory": "http",
                    "httpStatus": 502,
                    "semanticClassification": "status-only",
                    "terminalCategory": "error",
                }
            )
            counts = {"completed": 0, "error": 1, "timeout": 0}
            packet["result"]["terminalCounts"] = counts
            packet["result"]["operationReceipts"][0]["terminalCounts"] = counts
            actual = MODULE.validate_terminal(
                packet,
                admitted,
                None,
                None,
                prepared,
                cleaned,
                actions.known_hosts_sha256,
            )
            self.assertEqual(actual["result"]["attempts"][0]["httpStatus"], 502)

    # retain one source-shaped DB HTTP error with complete cleanup and denominator
    def test_db_terminal_accepts_complete_status_only_http_error(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
        actions = FakeActions(admitted)
        with mock.patch.object(
            MODULE, "utc_now", return_value="2026-11-28T20:00:01.000Z"
        ):
            prepared = MODULE.validate_start_output(
                json.loads(actions.start_raw), actions.start_raw, admitted
            )[0]
        cleaned = {
            "type": "cleaned",
            "attemptId": admitted.config.attempt_id,
            "fixtureId": MODULE.FIXTURE_ID,
            "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
            "stoppedAt": "2026-11-28T20:00:03.000Z",
        }
        packet = terminal_packet(admitted, actions, prepared, cleaned)
        packet["result"]["attempts"][0].update(
            {
                "errorCategory": "http",
                "httpStatus": 502,
                "semanticClassification": "status-only",
                "terminalCategory": "error",
            }
        )
        counts = {"completed": 0, "error": 1, "timeout": 0}
        packet["result"]["terminalCounts"] = counts
        packet["result"]["operationReceipts"][0]["terminalCounts"] = counts
        actual = MODULE.validate_terminal(
            packet,
            admitted,
            actions.proof,
            actions.proof_raw,
            prepared,
            cleaned,
            actions.known_hosts_sha256,
        )
        self.assertEqual(actual["result"]["terminalCounts"], counts)
        self.assertEqual(actual["cleanup"]["status"], "complete")

    # reject an error classification for the canonical successful HTTP status
    def test_db_terminal_rejects_status_only_error_for_expected_status(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
        actions = FakeActions(admitted)
        with mock.patch.object(
            MODULE, "utc_now", return_value="2026-11-28T20:00:01.000Z"
        ):
            prepared = MODULE.validate_start_output(
                json.loads(actions.start_raw), actions.start_raw, admitted
            )[0]
        cleaned = {
            "type": "cleaned",
            "attemptId": admitted.config.attempt_id,
            "fixtureId": MODULE.FIXTURE_ID,
            "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
            "stoppedAt": "2026-11-28T20:00:03.000Z",
        }
        packet = terminal_packet(admitted, actions, prepared, cleaned)
        packet["result"]["attempts"][0].update(
            {
                "errorCategory": "http",
                "semanticClassification": "status-only",
                "terminalCategory": "error",
            }
        )
        counts = {"completed": 0, "error": 1, "timeout": 0}
        packet["result"]["terminalCounts"] = counts
        packet["result"]["operationReceipts"][0]["terminalCounts"] = counts
        with self.assertRaisesRegex(MODULE.ControllerError, "response is incomplete"):
            MODULE.validate_terminal(
                packet,
                admitted,
                actions.proof,
                actions.proof_raw,
                prepared,
                cleaned,
                actions.known_hosts_sha256,
            )

    # reject an incomplete warm denominator before remote factory construction
    def test_execute_rejects_incomplete_warm_before_actions(self):
        calls = []
        with tempfile.TemporaryDirectory() as temp:
            config, context, _ = local_preflight(temp, entered_incomplete=1)

            # record any forbidden remote construction
            def factory(*args):
                calls.append(args)
                raise AssertionError("remote factory must not run")

            with self.assertRaisesRegex(
                MODULE.ControllerError, "warm terminal denominator"
            ):
                MODULE.execute(
                    config,
                    context,
                    action_factory=factory,
                    lock_factory=lambda _context: contextlib.nullcontext(
                        {"path": "test-lock"}
                    ),
                )
        self.assertEqual(calls, [])

    # reject a stale direct observation before remote construction
    def test_preflight_rejects_stale_live_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp, live_age=601)
            with self.assertRaisesRegex(MODULE.ControllerError, "stale"):
                MODULE.preflight(config, context, now=now)

    # reject a stage receipt not independently digest-bound
    def test_preflight_rejects_stage_receipt_digest_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            config.stage_receipt.write_bytes(config.stage_receipt.read_bytes() + b"\n")
            with self.assertRaisesRegex(
                MODULE.ControllerError, "stage material identity"
            ):
                MODULE.preflight(config, context, now=now)

    # reject a newly hashed archive whose source bytes differ from its manifest
    def test_preflight_rejects_stage_archive_source_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            manifest_raw = config.stage_manifest.read_bytes()
            members = {"stage-manifest.json": manifest_raw}
            # rebuild the synthetic archive with one undeclared source mutation
            for ordinal, name in enumerate(MODULE.STAGE_SOURCE_FILES):
                members[name] = f"source-{ordinal}\n".encode()
            members[MODULE.STAGE_SOURCE_FILES[0]] = b"changed-source\n"
            changed_bundle = MODULE.tar_bundle(members)
            config.stage_bundle.write_bytes(changed_bundle)
            changed = replace(
                context, stage_bundle_sha256=hashlib.sha256(changed_bundle).hexdigest()
            )
            with self.assertRaisesRegex(MODULE.ControllerError, "archived source"):
                MODULE.preflight(config, changed, now=now)

    # import the complete source and config closure from its staged layout
    def test_master_source_bundle_has_complete_import_closure(self):
        context = MODULE.ExpectedContext(
            repository=REPOSITORY,
            warm_root=REPOSITORY,
            stage_manifest_sha256="0" * 64,
            stage_bundle_sha256="1" * 64,
            warm_plan_sha256="2" * 64,
            live_collector_sha256="3" * 64,
            transport_sha256="4" * 64,
            raw_custody_sha256="5" * 64,
            master_source_bundle_sha256="6" * 64,
            master_source_receipt_sha256="7" * 64,
            attempt_row_sha256="8" * 64,
        )
        sources, bundle, _ = MODULE.prepare_master_sources(context)
        self.assertEqual(
            {f"config/{name}" for name in MODULE.MASTER_CONFIG_FILES},
            {name for name in sources if name.startswith("config/")},
        )
        MODULE.smoke_master_source_layout(bundle)

    # validate the independently reviewed sixteen-source helper package shape
    @unittest.skipUnless(RETAINED_EVIDENCE_OPT_IN, "requires opt-in private benchmark evidence")
    def test_actual_helper_stage_bundle_closes_against_its_manifest(self):
        root = (
            REPOSITORY / ".omx/evidence/rust-fresh-fixture-source-stage-20261128-171100"
        )
        manifest_raw = (root / "stage-manifest.json").read_bytes()
        bundle = (root / "fixture-helper-bundle.tar").read_bytes()
        self.assertEqual(
            hashlib.sha256(manifest_raw).hexdigest(),
            "793d515a98c0164630493280e4e0c28619937b81215f30a9a89ab17df3e3943a",
        )
        self.assertEqual(
            hashlib.sha256(bundle).hexdigest(),
            "cec39ae2c619b050f24f1a3605e08e0f984ac431b4e060c89a9dc8b9e2f6082f",
        )
        manifest = json.loads(manifest_raw)
        MODULE.validate_stage_bundle(bundle, manifest_raw, manifest["sources"])

    # reproduce the actual Node binding's workload identity byte for byte
    def test_terminal_workload_identity_matches_actual_node_binding(self):
        attempt_id = "planned-functional-v4-r2:run-slot-01:1153:page.logs:db-os-cold"
        script = f"""
import {{bindBackendPerformanceDirectSchedule}} from './scripts/backend-performance-direct-binding.mjs';
const binding=bindBackendPerformanceDirectSchedule({{
  attemptIds:[{json.dumps(attempt_id)}],
  baseUrl:'http://127.0.0.1:13001/',
  generation:'node-v1',
  maximumResponseBytes:16777216,
  resourceInterval:null,
  role:'baseline',
  runId:'test-only'
}});
process.stdout.write(JSON.stringify({{attempt:binding.directConfiguration.attempts[0],value:binding.workloadIdentity.value}}));
"""
        result = subprocess.run(
            ["node", "--input-type=module", "--eval", script],
            cwd=REPOSITORY,
            capture_output=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(result.stdout)
        self.assertEqual(
            MODULE.workload_identity_sha256(value["attempt"]), value["value"]
        )

    # normalize one proven hashed lookup without changing its key bytes
    def test_hashed_known_host_lookup_normalizes_to_literal_ip(self):
        with tempfile.TemporaryDirectory() as temp:
            known_hosts = Path(temp) / "known_hosts"
            key = b"AAAAC3NzaC1lZDI1NTE5AAAAITest"
            known_hosts.write_bytes(b"192.168.11.94 ssh-ed25519 " + key + b"\n")
            result = subprocess.run(
                ["ssh-keygen", "-H", "-f", str(known_hosts), "-N", ""],
                capture_output=True,
                check=False,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"|1|", known_hosts.read_bytes())
            self.assertEqual(
                MODULE.known_host_pins(known_hosts),
                b"192.168.11.94 ssh-ed25519 " + key + b"\n",
            )

    # retain a failed proof's exact stdout and stderr before rejecting it
    def test_cold_proof_failure_is_create_once_custodied_before_parse(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
            evidence = Path(temp) / "proof-evidence"
            evidence.mkdir(mode=0o700)
            actions = FakeActions(admitted)
            actions.cold_proof = lambda: subprocess.CompletedProcess(
                [], 1, b"partial", b"proof failed\n"
            )
            with self.assertRaisesRegex(
                MODULE.ControllerError, "cold proof command failed"
            ):
                MODULE.obtain_cold_proof(admitted, actions, evidence)
            self.assertEqual((evidence / "cold-proof.stdout").read_bytes(), b"partial")
            self.assertEqual(
                (evidence / "cold-proof.stderr").read_bytes(), b"proof failed\n"
            )
            result = json.loads((evidence / "cold-proof-command.json").read_text())
            self.assertEqual(result["returnCode"], 1)
            self.assertEqual(
                result["stderrSha256"], hashlib.sha256(b"proof failed\n").hexdigest()
            )

    # retain a failed master stage's exact output before rejecting remote effects
    def test_master_stage_failure_is_create_once_custodied_before_admission(self):
        class FailedStage:
            """Return one failed binary subprocess result without remote access."""

            remote_dir = "/dev/shm/weather-native-cold.test-stage-failure"
            master_owner_path = (
                "/dev/shm/weather-native-cold-owner.test-stage-failure.json"
            )
            master_owner_raw = canonical({"owned": True})

            # return exact partial staging output
            def master_run(self, command, *, input_bytes=None, timeout=60):
                self.command = command
                self.input_bytes = input_bytes
                self.timeout = timeout
                return subprocess.CompletedProcess(
                    [], 1, b"partial-stage\n", b"stage failed\n"
                )

        with tempfile.TemporaryDirectory() as temp:
            evidence = Path(temp)
            actions = FailedStage()
            with self.assertRaisesRegex(
                MODULE.ControllerError, "master stage command failed"
            ):
                MODULE.obtain_master_stage(actions, b"bundle", evidence, "a" * 64)
            self.assertEqual(
                (evidence / "master-stage.stdout").read_bytes(), b"partial-stage\n"
            )
            self.assertEqual(
                (evidence / "master-stage.stderr").read_bytes(), b"stage failed\n"
            )
            receipt = json.loads((evidence / "master-stage-command.json").read_text())
            self.assertEqual(receipt["returnCode"], 1)
            self.assertEqual(receipt["status"], "completed")
            self.assertIn(
                f"{MODULE.MASTER_NODE} --input-type=module --eval",
                actions.command,
            )
            self.assertIn("sha256sum -c SHA256SUMS >/dev/null", actions.command)
            self.assertLess(
                actions.command.index("sha256sum -c SHA256SUMS"),
                actions.command.index(f"{MODULE.MASTER_NODE} --input-type=module"),
            )

    # emit only the source-bundle digest from one locally extracted actual stage
    def test_master_stage_command_has_exact_local_stdout(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
            owner = canonical({"captureId": config.capture_id, "owned": True})
            bundle, _ = MODULE.transport_bundle(admitted, b"test-pin\n", owner)
            stage = Path(temp) / "master-stage"
            stage.mkdir()
            # extract the controller's deterministic transport bundle locally
            with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:") as archive:
                archive.extractall(stage, filter="data")
            command = (
                "sha256sum -c SHA256SUMS >/dev/null && "
                "node --input-type=module --eval \"await import('./scripts/backend-performance-direct-native-cold-client.mjs')\" && "
                "cat SOURCE-BUNDLE-SHA256"
            )
            result = subprocess.run(
                ["bash", "-c", command],
                cwd=stage,
                capture_output=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, b"")
            self.assertEqual(
                result.stdout,
                (admitted.master_source_bundle_sha256 + "\n").encode(),
            )

    # clean only claimed proof and master artifacts once on early remote failures
    def test_execute_early_failures_cleanup_once_and_retain_terminal_evidence(self):
        class EarlyFailureActions:
            """Model claimed artifacts without any host or fixture execution."""

            # configure one master-stage or proof failure
            def __init__(self, admitted, failure, cleanup_failure):
                self.preflight = admitted
                self.failure = failure
                self.cleanup_failure = cleanup_failure
                self.remote_dir = "/dev/shm/weather-native-cold.test-early-failure"
                self.master_owner_path = (
                    "/dev/shm/weather-native-cold-owner.test-early-failure.json"
                )
                self.master_owner_raw = canonical(
                    {"captureId": admitted.config.capture_id, "owned": True}
                )
                self.master_member_sha256s = None
                self.master_claims = 0
                self.proof_claims = 0
                self.master_cleanups = 0
                self.proof_cleanups = 0
                self.proof_cleanup_digest = None

            # claim one master stage before its source allocation
            def claim_master(self):
                self.master_claims += 1
                return subprocess.CompletedProcess(
                    [], 0, b"master-owner-claimed\n", b""
                )

            # return the selected source-stage result
            def master_run(self, command, *, input_bytes=None, timeout=60):
                if self.failure == "master":
                    return subprocess.CompletedProcess(
                        [], 1, b"partial-master\n", b"master failed\n"
                    )
                return subprocess.CompletedProcess(
                    [],
                    0,
                    (self.preflight.master_source_bundle_sha256 + "\n").encode(),
                    b"",
                )

            # claim one exact cold-proof path before its allocation
            def claim_proof(self):
                self.proof_claims += 1
                return subprocess.CompletedProcess([], 0, b"proof-owner-claimed\n", b"")

            # fail after retaining one partial proof stdout fragment
            def cold_proof(self):
                return subprocess.CompletedProcess(
                    [], 1, b"partial-proof", b"proof failed\n"
                )

            # attempt one digest-bound proof cleanup without retry
            def cleanup_proof(self, expected_proof_sha256):
                self.proof_cleanups += 1
                self.proof_cleanup_digest = expected_proof_sha256
                return subprocess.CompletedProcess(
                    [],
                    1 if self.cleanup_failure == "proof" else 0,
                    b"",
                    b"proof cleanup failed\n"
                    if self.cleanup_failure == "proof"
                    else b"",
                )

            # attempt one exact-member master cleanup without retry
            def cleanup_master(self):
                self.master_cleanups += 1
                return subprocess.CompletedProcess(
                    [], 0, b"master-cleanup-complete\n", b""
                )

        cases = (
            ("master-stage", "master", None),
            ("cold-proof", "proof", None),
            ("proof-cleanup-failure", "proof", "proof"),
        )
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            base = MODULE.preflight(config, context, now=now)
            # exercise each failure after a distinct create-once evidence root
            for name, failure, cleanup_failure in cases:
                with self.subTest(name=name):
                    evidence = Path(temp) / name
                    selected_config = replace(config, evidence_root=evidence)
                    admitted = replace(base, config=selected_config)
                    actions = EarlyFailureActions(admitted, failure, cleanup_failure)
                    with (
                        mock.patch.object(MODULE, "preflight", return_value=admitted),
                        mock.patch.object(
                            MODULE, "known_host_pins", return_value=b"test-pin\n"
                        ),
                        mock.patch.object(MODULE, "physical_guard"),
                        mock.patch.object(MODULE, "master_physical_guard"),
                        mock.patch.object(MODULE, "recheck_support_sources"),
                        mock.patch.object(MODULE, "recheck_master_sources"),
                        self.assertRaisesRegex(
                            MODULE.ControllerError,
                            "master stage command failed"
                            if failure == "master"
                            else "cold proof command failed",
                        ),
                    ):
                        MODULE.execute_locked(
                            selected_config,
                            context,
                            {"path": "test-lock"},
                            action_factory=lambda *_, selected=actions: selected,
                            transport_class=object,
                            custody_module=object,
                        )
                    terminal = json.loads((evidence / "terminal.json").read_text())
                    self.assertEqual(terminal["status"], "failed")
                    self.assertTrue(terminal["masterCleanupAcknowledged"])
                    self.assertEqual(actions.master_claims, 1)
                    self.assertEqual(actions.master_cleanups, 1)
                    self.assertEqual(actions.proof_claims, failure == "proof")
                    self.assertEqual(actions.proof_cleanups, failure == "proof")
                    self.assertEqual(
                        terminal["proofCleanupAcknowledged"],
                        failure == "proof" and cleanup_failure is None,
                    )
                    self.assertEqual(
                        actions.proof_cleanup_digest,
                        hashlib.sha256(b"partial-proof").hexdigest()
                        if failure == "proof"
                        else None,
                    )
                    self.assertEqual(
                        "cleanup:" in terminal["reason"],
                        cleanup_failure is not None,
                    )
                    self.assertTrue((evidence / "SHA256SUMS").is_file())

    # project actual helper second timestamps to exact client milliseconds
    def test_actual_helper_timestamps_project_to_client_canonical_form(self):
        self.assertEqual(
            MODULE.canonical_milliseconds("2026-11-28T20:00:03Z", "fixture stop"),
            "2026-11-28T20:00:03.000Z",
        )
        with self.assertRaisesRegex(MODULE.ControllerError, "canonical helper"):
            MODULE.canonical_milliseconds("2026-11-28T20:00:03.000Z", "fixture stop")

    # bind remote master and proof cleanup to create-once owned identities
    def test_remote_ownership_markers_bind_exact_capture_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            secret = Path(temp) / "host-login.env"
            secret.write_text("ANSEL_HOST_PASSWORD='test-only'\n")
            secret.chmod(0o600)
            admitted = MODULE.preflight(
                replace(config, sudo_password_file=secret), context, now=now
            )
            actions = MODULE.RemoteActions(admitted, Path(temp))
            master = json.loads(actions.master_owner_raw)
            proof = json.loads(actions.proof_owner_raw)
            fixture = json.loads(actions.fixture_owner_raw)
            self.assertEqual(master["captureId"], config.capture_id)
            self.assertEqual(master["remoteDirectory"], actions.remote_dir)
            self.assertEqual(proof["proofPath"], str(actions.proof_path))
            self.assertEqual(fixture["attemptId"], config.attempt_id)
            self.assertEqual(fixture["fixtureId"], MODULE.FIXTURE_ID)
            self.assertNotEqual(
                hashlib.sha256(actions.master_owner_raw).hexdigest(),
                hashlib.sha256(actions.proof_owner_raw).hexdigest(),
            )
            captured = []

            # retain the cold-proof command without executing Blueberry ssh
            def blueberry(command, timeout, payload=b""):
                captured.append(command)
                return subprocess.CompletedProcess([], 0, b"", b"")

            actions.blueberry = blueberry
            actions.claim_proof()
            actions.claim_fixture()
            actions.cold_proof()
            self.assertIn("O_EXCL", captured[0])
            self.assertIn("O_EXCL", captured[1])
            self.assertNotIn("O_EXCL", captured[2])
            self.assertIn(
                "timeout 1200 nice -n 19 ionice -c3 python3 -B",
                captured[2],
            )

    # reject a warm grant ordinal drift even under a newly closed seal
    def test_warm_seal_rejects_grant_schema_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            rows = config.warm_root.joinpath("entered.jsonl").read_text().splitlines()
            first = json.loads(rows[0])
            first["ordinal"] = 2
            rows[0] = canonical(first).decode().rstrip("\n")
            config.warm_root.joinpath("entered.jsonl").write_text(
                "\n".join(rows) + "\n"
            )
            reseal_warm(config.warm_root)
            with self.assertRaisesRegex(MODULE.ControllerError, "attempt or grant"):
                MODULE.preflight(config, context, now=now)

    # reject sealed row-category counts that disagree with both warm terminals
    def test_warm_seal_rejects_terminal_row_count_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            attempts = (
                config.warm_root.joinpath("attempts.jsonl").read_text().splitlines()
            )
            first = json.loads(attempts[0])
            first["terminalCategory"] = "error"
            first["errorCategory"] = "http"
            first["httpStatus"] = 500
            first["semanticClassification"] = "status-only"
            attempts[0] = canonical(first).decode().rstrip("\n")
            changed = "\n".join(attempts) + "\n"
            config.warm_root.joinpath("attempts.jsonl").write_text(changed)
            config.warm_root.joinpath("combined-attempts.jsonl").write_text(changed)
            reseal_warm(config.warm_root)
            with self.assertRaisesRegex(MODULE.ControllerError, "row counts"):
                MODULE.preflight(config, context, now=now)

    # preserve the actual retained HTTP 502 status-only terminal semantics
    @unittest.skipUnless(RETAINED_EVIDENCE_OPT_IN, "requires opt-in private benchmark evidence")
    def test_actual_warm_http_error_row_is_status_only(self):
        path = (
            REPOSITORY
            / ".omx/evidence/blueberry-warm-http-60s-master-fresh-20261128-152500/attempts.jsonl"
        )
        rows = path.read_text().splitlines()
        # select one already retained complete HTTP error without mutating evidence
        attempt = next(json.loads(row) for row in rows if '"httpStatus":502' in row)
        self.assertEqual(attempt["semanticClassification"], "status-only")
        self.assertEqual(MODULE.classify_warm_terminal(attempt), (False, True))

    # require the direct collector's strict ssh evidence class and alias
    def test_live_receipt_rejects_non_ssh_evidence_class(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            receipt = json.loads(config.live_receipt.read_text())
            receipt["evidenceClass"] = "actual-read-only-host-observation"
            live_sha = write(config.live_receipt, canonical(receipt))
            changed = replace(config, live_receipt_sha256=live_sha)
            with self.assertRaisesRegex(MODULE.ControllerError, "source authority"):
                MODULE.preflight(changed, context, now=now)

    # enforce mocked physical headroom, fixture, timer, and source identities
    def test_physical_guard_accepts_exact_mock_and_rejects_headroom(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
            actions = FakeActions(admitted)
            evidence = Path(temp) / "physical"
            evidence.mkdir(mode=0o700)
            accepted = MODULE.physical_guard(
                admitted, actions, evidence, "pre-proof", now=now
            )
            self.assertEqual(accepted["fixtureContainers"], [])
            master = MODULE.master_physical_guard(actions, evidence)
            self.assertEqual(master["hostname"], "master")

            # return a fresh second snapshot with insufficient memory
            original = actions.physical_check

            def insufficient():
                result = original()
                value = json.loads(result.stdout)
                value["memAvailable"] = 1
                return subprocess.CompletedProcess([], 0, canonical(value), b"")

            actions.physical_check = insufficient
            with self.assertRaisesRegex(MODULE.ControllerError, "headroom"):
                MODULE.physical_guard(
                    admitted, actions, evidence, "post-cleanup", now=now
                )

    # retain one timed-out physical guard before surfacing its failure
    def test_physical_guard_timeout_retains_partial_command_output(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
            actions = FakeActions(admitted)
            evidence = Path(temp) / "physical-timeout"
            evidence.mkdir(mode=0o700)

            # raise one binary subprocess timeout with partial output
            def timeout():
                raise subprocess.TimeoutExpired(
                    ["physical-check"], 40, output=b"partial", stderr=b"late\n"
                )

            actions.physical_check = timeout
            with self.assertRaisesRegex(
                MODULE.ControllerError, "physical guard command timeout"
            ):
                MODULE.physical_guard(admitted, actions, evidence, "pre-proof", now=now)
            receipt = json.loads(
                (evidence / "pre-proof-physical-command.json").read_text()
            )
            self.assertEqual(receipt["status"], "timeout")
            self.assertEqual(
                (evidence / "pre-proof-physical.stdout").read_bytes(), b"partial"
            )
            self.assertEqual(
                (evidence / "pre-proof-physical.stderr").read_bytes(), b"late\n"
            )

    # retain semantic-verifier timeout output before parsing or adjudication
    def test_semantic_verifier_timeout_retains_partial_command_output(self):
        class TimedOutVerifier:
            """Raise one binary timeout from the target semantic verifier."""

            # return no semantic result after exposing partial exact output
            def verify_raw_semantics(self, raw_outputs, raw_sha256s, lifecycle_id):
                raise subprocess.TimeoutExpired(
                    ["semantic-verifier"],
                    30,
                    output=b"partial-semantic",
                    stderr=b"late-semantic\n",
                )

        with tempfile.TemporaryDirectory() as temp:
            evidence = Path(temp)
            with self.assertRaisesRegex(
                MODULE.ControllerError, "semantic verifier command timeout"
            ):
                MODULE.obtain_semantic_verifier(
                    TimedOutVerifier(), evidence, [b"a", b"b"], ["0" * 64] * 2, "x"
                )
            receipt = json.loads(
                (evidence / "semantic-verifier-command.json").read_text()
            )
            self.assertEqual(receipt["status"], "timeout")
            self.assertEqual(
                (evidence / "semantic-verifier.stdout").read_bytes(),
                b"partial-semantic",
            )
            self.assertEqual(
                (evidence / "semantic-verifier.stderr").read_bytes(),
                b"late-semantic\n",
            )

    # compile both fixed read-only host scripts without executing a remote command
    def test_physical_check_remote_scripts_compile_under_mocked_transports(self):
        actions = object.__new__(MODULE.RemoteActions)
        commands = {}

        # retain the fixed Blueberry command without using ssh
        def blueberry(command, timeout, payload=b""):
            commands["blueberry"] = (command, timeout, payload)
            return subprocess.CompletedProcess([], 0, b"", b"")

        # retain the fixed master command without using ssh
        def master(command, *, input_bytes=None, timeout=60):
            commands["master"] = (command, timeout, input_bytes)
            return subprocess.CompletedProcess([], 0, b"", b"")

        actions.blueberry = blueberry
        actions.master_run = master
        actions.physical_check()
        actions.master_physical_check()
        # compile each quoted python payload exactly as its remote interpreter will
        for label in ("blueberry", "master"):
            argv = shlex.split(commands[label][0])
            self.assertEqual(argv[:4], ["exec", "python3", "-B", "-c"])
            compile(argv[4], f"<{label}-physical>", "exec")

    # reject independently reviewed transport or recorder source drift
    def test_preflight_rejects_controller_support_digest_drift(self):
        for field in ("transport_sha256", "raw_custody_sha256"):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as temp:
                config, context, now = local_preflight(temp)
                changed = replace(context, **{field: "0" * 64})
                with self.assertRaisesRegex(
                    MODULE.ControllerError, "transport or raw custody"
                ):
                    MODULE.preflight(config, changed, now=now)

    # reject independent master bundle, receipt, or canonical-row digest drift
    def test_preflight_rejects_independent_master_identity_drift(self):
        fields = (
            "master_source_bundle_sha256",
            "master_source_receipt_sha256",
            "attempt_row_sha256",
        )
        # mutate one independently supplied admission identity at a time
        for field in fields:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as temp:
                config, context, now = local_preflight(temp)
                changed = replace(context, **{field: "0" * 64})
                with self.assertRaises(MODULE.ControllerError):
                    MODULE.preflight(config, changed, now=now)

    # drive one start, cleanup, terminal, and semantic replay without retry
    def test_protocol_retains_start_stop_and_semantic_custody(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
        actions = FakeActions(admitted)
        with mock.patch.object(
            MODULE, "utc_now", return_value="2026-11-28T20:00:01.000Z"
        ):
            prepared = MODULE.validate_start_output(
                json.loads(actions.start_raw), actions.start_raw, admitted
            )[0]
        cleaned = {
            "type": "cleaned",
            "attemptId": admitted.config.attempt_id,
            "fixtureId": MODULE.FIXTURE_ID,
            "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
            "stoppedAt": "2026-11-28T20:00:03.000Z",
        }
        transport = FakeTransport(
            [
                {"type": "prepare", "attemptId": admitted.config.attempt_id},
                {
                    "type": "cleanup",
                    "attemptId": admitted.config.attempt_id,
                    "fixtureId": MODULE.FIXTURE_ID,
                    "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
                },
                terminal_packet(admitted, actions, prepared, cleaned),
            ]
        )
        captured = []
        post_cleanup = []

        # retain output before controller parsing
        def capture(phase, callback):
            completed = callback()
            captured.append((phase, completed.stdout))
            return {
                "nativeEligible": False,
                "officialTarget": None,
                "result": {"phase": phase, "completed": True},
                "rawOutput": completed.stdout,
            }

        outputs = [actions.start_raw, actions.stop_raw]
        custody = {
            "contractVersion": "weather-native-benchmark-client-raw-custody/v1",
            "nativeEligible": False,
            "officialTarget": None,
            "rawOutputs": outputs,
            "rawOutputSha256s": [hashlib.sha256(raw).hexdigest() for raw in outputs],
        }
        lifecycle_state = {
            "claimed": False,
            "cleanupAttempted": False,
            "cleanupAcknowledged": False,
            "protocolExited": False,
        }
        with mock.patch.object(
            MODULE, "utc_now", return_value="2026-11-28T20:00:01.000Z"
        ):
            proof, terminal, retained, semantic = MODULE.drive_protocol(
                admitted,
                transport,
                actions,
                capture,
                lambda: custody,
                actions.proof,
                actions.proof_raw,
                lambda: post_cleanup.append(len(transport.sent)),
                actions.claim_fixture,
                actions.verify_raw_semantics,
                lifecycle_state,
            )
        self.assertEqual([phase for phase, _ in captured], ["start", "stop"])
        self.assertEqual(terminal["result"]["status"], "complete")
        self.assertEqual(retained["rawOutputSha256s"], custody["rawOutputSha256s"])
        self.assertFalse(semantic["nativeEligible"])
        self.assertEqual(actions.emergency_calls, 0)
        self.assertEqual(proof["target"]["volumeName"], MODULE.TARGET_VOLUME)
        self.assertEqual(post_cleanup, [2])
        self.assertTrue(lifecycle_state["cleanupAcknowledged"])
        self.assertEqual(actions.fixture_claims, 1)
        self.assertEqual(actions.guarded_cleanup_calls, 1)

    # reject an HTTP error row that lacks the exact status-only semantics
    def test_terminal_rejects_incomplete_http_error_semantics(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
        actions = FakeActions(admitted)
        with mock.patch.object(
            MODULE, "utc_now", return_value="2026-11-28T20:00:01.000Z"
        ):
            prepared = MODULE.validate_start_output(
                json.loads(actions.start_raw), actions.start_raw, admitted
            )[0]
        cleaned = {
            "type": "cleaned",
            "attemptId": admitted.config.attempt_id,
            "fixtureId": MODULE.FIXTURE_ID,
            "cleanupIdentitySha256": prepared["api"]["cleanupIdentitySha256"],
            "stoppedAt": "2026-11-28T20:00:03.000Z",
        }
        packet = terminal_packet(admitted, actions, prepared, cleaned)
        packet["result"]["attempts"][0].update(
            {
                "errorCategory": "http",
                "httpStatus": 500,
                "terminalCategory": "error",
            }
        )
        with self.assertRaisesRegex(MODULE.ControllerError, "response is incomplete"):
            MODULE.validate_terminal(
                packet,
                admitted,
                actions.proof,
                actions.proof_raw,
                prepared,
                cleaned,
                actions.known_hosts_sha256,
            )

    # retain an unproven start without destructive cleanup or retry
    def test_protocol_start_capture_failure_does_not_cleanup_unproven_runtime(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
        actions = FakeActions(admitted)
        transport = FakeTransport(
            [{"type": "prepare", "attemptId": admitted.config.attempt_id}]
        )

        # return one incomplete recorder result after the start callback
        def incomplete_capture(phase, callback):
            callback()
            return {
                "nativeEligible": False,
                "officialTarget": None,
                "result": {"phase": phase, "completed": False},
                "rawOutput": None,
            }

        lifecycle_state = {
            "claimed": False,
            "cleanupAttempted": False,
            "cleanupAcknowledged": False,
            "protocolExited": False,
        }
        with self.assertRaisesRegex(MODULE.ControllerError, "raw start"):
            MODULE.drive_protocol(
                admitted,
                transport,
                actions,
                incomplete_capture,
                lambda: None,
                actions.proof,
                actions.proof_raw,
                lambda: None,
                actions.claim_fixture,
                actions.verify_raw_semantics,
                lifecycle_state,
            )
        self.assertTrue(lifecycle_state["claimed"])
        self.assertFalse(lifecycle_state["cleanupAttempted"])
        with tempfile.TemporaryDirectory() as temp:
            acknowledged = MODULE.finalize_fixture_owner(
                actions, Path(temp), lifecycle_state
            )
        self.assertTrue(acknowledged)
        self.assertTrue(lifecycle_state["cleanupAcknowledged"])
        self.assertTrue(
            MODULE.finalize_fixture_owner(actions, Path("/unused"), lifecycle_state)
        )
        self.assertEqual(actions.guarded_cleanup_calls, 1)

    # preserve standalone behavior through the admitted execution boundary
    def test_execute_locked_delegates_exact_admitted_lifecycle(self):
        config = object()
        context = object()
        admitted = object()
        lock_identity = {"path": "resource-heavy.lock"}
        with (
            mock.patch.object(MODULE, "preflight", return_value=admitted) as preflight,
            mock.patch.object(
                MODULE, "execute_admitted_locked", return_value={"status": "complete"}
            ) as execute,
        ):
            result = MODULE.execute_locked(
                config,
                context,
                lock_identity,
                action_factory="actions",
                transport_class="transport",
                custody_module="custody",
            )
        self.assertEqual(result, {"status": "complete"})
        preflight.assert_called_once_with(config, context)
        execute.assert_called_once_with(
            admitted,
            lock_identity,
            None,
            action_factory="actions",
            transport_class="transport",
            custody_module="custody",
        )

    # admit one outer-owned attempt only at its exact plan-derived namespace
    def test_phase_owned_preflight_accepts_exact_controller_attempt_path(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            evidence_parent = context.repository / ".omx/evidence"
            with tempfile.TemporaryDirectory(
                dir=evidence_parent,
                prefix="blueberry-native-slot01-cold-phase-test-",
            ) as phase_temporary:
                phase_root = Path(phase_temporary)
                attempts = phase_root / "attempts"
                attempts.mkdir(mode=0o700)
                ordinal = MODULE.ALL_COLD_ATTEMPTS.index(config.attempt_id) + 1
                evidence_root = attempts / f"attempt-{ordinal:04d}-db-os-cold"
                selected = replace(
                    config,
                    evidence_root=evidence_root,
                    phase_root=phase_root,
                )
                admitted = MODULE.preflight(
                    selected,
                    replace(context, phase_plan_sha256="f" * 64),
                    now=now,
                    phase_owned=True,
                )
                self.assertEqual(admitted.config.evidence_root, evidence_root)
                self.assertIsNone(admitted.phase_plan)
                self.assertIsNone(admitted.phase_prefix)

    # reject absent, fabricated, or mismatched outer grants before allocation
    def test_phase_owned_grant_requires_exact_outer_plan_authority(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            phase_owned_admission(temp) as (admitted, grant_raw, grant_path),
        ):
            evidence_root = admitted.config.evidence_root
            with self.assertRaisesRegex(MODULE.ControllerError, "grant is unavailable"):
                MODULE.execute_admitted_locked(
                    admitted,
                    {"path": "resource-heavy.lock"},
                    None,
                    action_factory=object,
                    transport_class=object,
                    custody_module=object,
                )
            self.assertFalse(evidence_root.exists())

            # reject a caller byte string that is not the durable outer grant
            with self.assertRaisesRegex(
                MODULE.ControllerError, "outer grant authority differs"
            ):
                MODULE.execute_admitted_locked(
                    admitted,
                    {"path": "resource-heavy.lock"},
                    canonical({"fabricated": True}),
                    action_factory=object,
                    transport_class=object,
                    custody_module=object,
                )
            self.assertFalse(evidence_root.exists())

            # reject a missing durable grant even when caller bytes look exact
            grant_path.unlink()
            with self.assertRaises(FileNotFoundError):
                MODULE.execute_admitted_locked(
                    admitted,
                    {"path": "resource-heavy.lock"},
                    grant_raw,
                    action_factory=object,
                    transport_class=object,
                    custody_module=object,
                )
            self.assertFalse(evidence_root.exists())

            # reject matching durable bytes whose source binding is fabricated
            grant = json.loads(grant_raw)
            grant["sourceBindingSha256"] = "f" * 64
            mismatched_raw = canonical(grant)
            write(grant_path, mismatched_raw)
            grant_path.chmod(0o600)
            with self.assertRaisesRegex(
                MODULE.ControllerError, "outer grant authority differs"
            ):
                MODULE.execute_admitted_locked(
                    admitted,
                    {"path": "resource-heavy.lock"},
                    mismatched_raw,
                    action_factory=object,
                    transport_class=object,
                    custody_module=object,
                )
            self.assertFalse(evidence_root.exists())

            # restore the exact grant for the positive action-boundary case
            write(grant_path, grant_raw)
            grant_path.chmod(0o600)

            def reject_actions(_admitted, selected_root):
                self.assertEqual(selected_root, evidence_root)
                self.assertEqual(
                    (selected_root / "phase-grant.json").read_bytes(), grant_raw
                )
                raise RuntimeError("stop after exact phase grant")

            with self.assertRaisesRegex(RuntimeError, "stop after exact phase grant"):
                MODULE.execute_admitted_locked(
                    admitted,
                    {"path": "resource-heavy.lock"},
                    grant_raw,
                    action_factory=reject_actions,
                    transport_class=object,
                    custody_module=object,
                )

    # preserve standalone DB execution by refusing every supplied outer grant
    def test_standalone_admission_rejects_outer_grant_before_allocation(self):
        with tempfile.TemporaryDirectory() as temp:
            config, context, now = local_preflight(temp)
            admitted = MODULE.preflight(config, context, now=now)
            evidence_root = Path(temp) / "standalone-attempt"
            admitted = replace(
                admitted,
                config=replace(admitted.config, evidence_root=evidence_root),
            )
            with self.assertRaisesRegex(
                MODULE.ControllerError, "standalone admission cannot accept"
            ):
                MODULE.execute_admitted_locked(
                    admitted,
                    {"path": "resource-heavy.lock"},
                    canonical({"fabricated": True}),
                    action_factory=object,
                    transport_class=object,
                    custody_module=object,
                )
            self.assertFalse(evidence_root.exists())


# run the focused local suite directly
if __name__ == "__main__":
    unittest.main()
