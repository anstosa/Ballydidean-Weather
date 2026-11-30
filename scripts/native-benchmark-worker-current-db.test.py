#!/usr/bin/env python3
"""Unit tests for the current-worker database proof helper."""

import copy
import hashlib
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

SCRIPT = Path(__file__).with_name("native-benchmark-worker-current-db.py")
SPEC = importlib.util.spec_from_file_location(
    "native_benchmark_worker_current_db", SCRIPT
)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

FIXTURE_ID = "rust-rewrite-0123456789abcdef"
DATABASE_NAME = "weather"
WORKER_INSTANCE = "native-current-0123456789abcdef"
CONTAINER_ID = "b" * 64
SOURCE_ID = "42"
FINGERPRINT = "a" * 64
EXPECTED_CONTENT_HASH = (
    "e9ca16ed6663ba1ba0b8ef1a515e5d6950883399dfdb0d80b44aa0048d3a9ffb"
)
WINDOW_START = "2026-11-27T23:00:00.000Z"
WINDOW_END = "2026-11-27T23:15:00.000Z"
VALID_AT = "2026-11-27T23:14:00.000Z"
TARGET_WINDOW_BOUNDARY = "2026-11-27T23:30:00.000Z"


# build one exact admitted record
def postgres_record():
    return {
        "Id": CONTAINER_ID,
        "Name": f"/weather-native-{FIXTURE_ID}-postgres",
        "Config": {
            "Labels": {
                "weather.native-benchmark.fixture-id": FIXTURE_ID,
                "weather.native-benchmark.kind": "rust-rewrite",
                "weather.native-benchmark.role": "node-baseline-postgres",
            },
            "Env": [f"POSTGRES_DB={DATABASE_NAME}", "POSTGRES_USER=postgres"],
        },
        "State": {"Running": True, "Pid": 1234},
    }


# build one exact checkpoint object
def checkpoint(version="9", last_valid_at="2026-11-27T22:44:00.000Z"):
    return {
        "sourceId": SOURCE_ID,
        "lastValidAt": last_valid_at,
        "windowStart": "2026-11-27T22:30:00.000Z",
        "windowEndExclusive": "2026-11-27T22:45:00.000Z",
        "providerCursor": {"valid_at": last_valid_at},
        "version": version,
        "lastCommittedAt": "2026-11-27T22:50:00.000Z",
    }


# build one preparation query result
def prepare_data():
    original = checkpoint()
    staged = copy.deepcopy(original)
    staged.update(
        {
            "windowStart": "2026-11-27T22:45:00.000Z",
            "windowEndExclusive": WINDOW_START,
            "lastCommittedAt": "2026-11-27T23:05:00.000Z",
        }
    )
    return {
        "sourceId": SOURCE_ID,
        "sourceConfigFingerprint": FINGERPRINT,
        "latitude": 47.950429954185445,
        "longitude": -122.42797012608193,
        "timezone": "America/Los_Angeles",
        "stagedAt": "2026-11-27T23:20:00.000Z",
        "windowStart": WINDOW_START,
        "windowEndExclusive": WINDOW_END,
        "validAt": VALID_AT,
        "targetWindowBoundary": TARGET_WINDOW_BOUNDARY,
        "earliestNonTargetNextDue": None,
        "launchNotAfter": TARGET_WINDOW_BOUNDARY,
        "secondsFromCadenceBoundary": 300,
        "dueSourceIds": [SOURCE_ID],
        "originalTargetCheckpoint": original,
        "stagedTargetCheckpoint": staged,
        "originalCurrentCheckpoints": [original],
        "stagedCurrentCheckpoints": [staged],
        "nonTargetCheckpoints": [],
        "preRunObservation": {
            "maxRunId": "100",
            "runCount": 100,
            "weatherRecordCount": 200,
            "heartbeatCount": 2,
            "targetRecordCount": 0,
        },
        "preHeartbeats": [],
    }


# encode one psql json row
def result(value):
    return SimpleNamespace(
        stdout=(json.dumps(value, separators=(",", ":")) + "\n").encode()
    )


# capture fixed injected commands
class CommandQueue:
    """Return queued command results and retain every invocation."""

    # retain fixed results
    def __init__(self, *values):
        self.values = list(values)
        self.calls = []

    # return the next fixed result
    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        return result(self.values.pop(0))


# prepare one validated wrapper
def prepared():
    command = CommandQueue(prepare_data())
    receipt = MODULE.prepare_current_scenario(
        postgres_record(), FIXTURE_ID, DATABASE_NAME, WORKER_INSTANCE, command
    )
    return receipt, command


# build the exact cassette terminal receipt
def cassette_receipt(body_sha="c" * 64):
    query = {
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,cloud_cover,wind_speed_10m,wind_gusts_10m,wind_direction_10m,surface_pressure",
        "latitude": "47.950429954185445",
        "longitude": "-122.42797012608193",
        "precipitation_unit": "mm",
        "temperature_unit": "celsius",
        "timezone": "America/Los_Angeles",
        "wind_speed_unit": "ms",
    }
    canonical = urlencode(sorted(query.items()))
    query_sha = hashlib.sha256(
        (json.dumps(query, sort_keys=True, separators=(",", ":")) + "\n").encode()
    ).hexdigest()
    normalized = {
        "apparentTemperatureC": 11.8,
        "cloudCoverPercent": 35,
        "precipitationMm": 0,
        "pressureHpa": 1015.4,
        "relativeHumidityPercent": 72,
        "sourceId": SOURCE_ID,
        "sourceKind": "model_current",
        "temperatureC": 12.4,
        "upstreamElevationM": 32,
        "upstreamModel": "best_match",
        "upstreamTimezone": "America/Los_Angeles",
        "validAt": VALID_AT,
        "windDirectionDegrees": 240,
        "windGustMps": 4.6,
        "windSpeedMps": 2.8,
    }
    return {
        "contractVersion": MODULE.CASSETTE_CONTRACT,
        "fixtureId": FIXTURE_ID,
        "lifecycleId": "cassette-0123456789abcdef",
        "nativeEligible": False,
        "officialTarget": None,
        "request": {
            "canonicalQuery": canonical,
            "method": "GET",
            "path": "/v1/forecast",
            "query": query,
            "rawQuery": canonical,
            "querySha256": query_sha,
        },
        "requestCount": 1,
        "response": {
            "bodyBytes": 512,
            "bodySha256": body_sha,
            "normalizedRecord": normalized,
            "status": 200,
        },
        "responseFinished": True,
        "sourceId": SOURCE_ID,
        "validAt": VALID_AT,
    }


# build one immediate launch validation result
def launch_data():
    data = prepare_data()
    return {
        "validatedAt": "2026-11-27T23:20:30.000Z",
        "launchNotAfter": TARGET_WINDOW_BOUNDARY,
        "deadlineOpen": True,
        "remainingMilliseconds": 570_000,
        "currentWindowStart": WINDOW_START,
        "currentWindowEndExclusive": WINDOW_END,
        "runningRunCount": 0,
        "targetSource": {
            "sourceId": SOURCE_ID,
            "sourceKey": MODULE.TARGET_SOURCE_KEY,
            "sourceKind": "model_current",
            "sourceConfigFingerprint": FINGERPRINT,
            "cadenceSeconds": 900,
            "current": True,
        },
        "dueSourceIds": [SOURCE_ID],
        "targetCheckpoint": data["stagedTargetCheckpoint"],
        "nonTargetCheckpoints": data["nonTargetCheckpoints"],
        "runObservation": data["preRunObservation"],
        "heartbeats": data["preHeartbeats"],
        "benchmarkHeartbeatCount": 0,
    }


# build one successful post-query result
def post_data(body_sha="c" * 64):
    return {
        "sourceId": SOURCE_ID,
        "sourceIdentity": {
            "sourceId": SOURCE_ID,
            "sourceKey": MODULE.TARGET_SOURCE_KEY,
            "sourceKind": "model_current",
            "sourceConfigFingerprint": FINGERPRINT,
            "materialProviderConfig": {
                "contractVersion": "forecast-current/v1",
                "variables": [
                    "temperature",
                    "apparent_temperature",
                    "relative_humidity",
                    "precipitation",
                    "cloud_cover",
                    "wind_speed",
                    "wind_gust",
                    "wind_direction",
                    "surface_pressure",
                ],
            },
            "capabilities": ["current"],
            "cadenceSeconds": 900,
            "providerKey": "open-meteo",
            "stationSlug": "open-meteo-virtual",
            "siteSlug": "ballydidean",
            "latitude": 47.950429954185445,
            "longitude": -122.42797012608193,
            "timezone": "America/Los_Angeles",
            "isCurrent": True,
        },
        "runCount": 101,
        "weatherRecordCount": 201,
        "heartbeatCount": 3,
        "newRuns": [
            {
                "id": "101",
                "sourceId": SOURCE_ID,
                "mode": "scheduled",
                "requestedStart": WINDOW_START,
                "requestedEndExclusive": WINDOW_END,
                "sourceConfigFingerprint": FINGERPRINT,
                "adapterVersion": MODULE.TARGET_ADAPTER_VERSION,
                "state": "succeeded",
                "attempts": 1,
                "recordCount": 1,
                "requestMetadata": {"endpoint": "forecast/current"},
                "responseMetadata": {"http_status": 200, "generation_ms": 0},
                "upstreamResponseChecksum": body_sha,
                "startedAt": "2026-11-27T23:20:01.000Z",
                "completedAt": "2026-11-27T23:20:02.000Z",
            }
        ],
        "targetCheckpoint": {
            "sourceId": SOURCE_ID,
            "lastValidAt": VALID_AT,
            "windowStart": WINDOW_START,
            "windowEndExclusive": WINDOW_END,
            "providerCursor": {"valid_at": VALID_AT},
            "version": "10",
            "lastCommittedAt": "2026-11-27T23:20:02.000Z",
        },
        "targetRecords": [
            {
                "id": "300",
                "sourceId": SOURCE_ID,
                "sourceKind": "model_current",
                "validAt": VALID_AT,
                "productRunAt": None,
                "firstIngestionRunId": "101",
                "lastIngestionRunId": "101",
                "firstReceivedAt": "2026-11-27T23:20:01.500Z",
                "lastReceivedAt": "2026-11-27T23:20:01.500Z",
                "upstreamTimezone": "America/Los_Angeles",
                "upstreamModel": "best_match",
                "deviceVendor": None,
                "deviceModel": None,
                "deviceSerial": None,
                "qualityMetadata": None,
                "providerMetadata": {
                    "dataset": "forecast",
                    "elevation_m": 32,
                    "grid_cell": "47.95043,-122.42797",
                },
                "temperatureC": 12.4,
                "apparentTemperatureC": 11.8,
                "precipitationMm": 0,
                "windSpeedMps": 2.8,
                "windGustMps": 4.6,
                "pressureHpa": 1015.4,
                "relativeHumidityPercent": 72,
                "cloudCoverPercent": 35,
                "windDirectionDegrees": 240,
                "blackGlobeTemperatureC": None,
                "pm25MicrogramsPerCubicMeter": None,
                "precipitationRateMmPerHour": None,
                "soilElectricalConductivityMicrosiemensPerCm": None,
                "soilMoisturePercent": None,
                "solarRadiationWm2": None,
                "uvIndex": None,
                "wetBulbGlobeTemperatureC": None,
                "waterLevelM": None,
                "contentHash": EXPECTED_CONTENT_HASH,
                "revisionCount": 0,
                "adjustmentRevisionReceipt": None,
            }
        ],
        "nonTargetCheckpoints": [],
        "otherHeartbeats": [],
        "benchmarkHeartbeat": {
            "workerInstance": WORKER_INSTANCE,
            "lastLoopAt": "2026-11-27T23:20:03.000Z",
            "lastSuccessAt": "2026-11-27T23:20:02.000Z",
            "currentActivity": None,
            "workerVersion": "2026.11.04-6",
            "updatedAt": "2026-11-27T23:20:03.000Z",
        },
    }


class CurrentScenarioTests(unittest.TestCase):
    # prove the preparation command and bounded result
    def test_prepare_uses_exact_fixture_psql_and_only_checkpoint_updates(self):
        receipt, command = prepared()
        self.assertEqual(receipt["sourceId"], SOURCE_ID)
        self.assertEqual(receipt["validAt"], VALID_AT)
        self.assertEqual(receipt["launchNotAfter"], TARGET_WINDOW_BOUNDARY)
        self.assertLess(
            MODULE._require_instant(WINDOW_END, "test window end"),
            MODULE._require_instant(
                receipt["databaseReceipt"]["stagedAt"], "test stagedAt"
            ),
        )
        self.assertLess(
            MODULE._require_instant(
                receipt["databaseReceipt"]["stagedAt"], "test stagedAt"
            ),
            MODULE._require_instant(receipt["launchNotAfter"], "test launchNotAfter"),
        )
        self.assertFalse(receipt["nativeEligible"])
        argv, kwargs = command.calls[0]
        self.assertEqual(argv[:5], [MODULE.DOCKER, "exec", "-i", CONTAINER_ID, "psql"])
        self.assertIn("-X", argv)
        self.assertIn("ON_ERROR_STOP=1", argv)
        self.assertNotIn("--command", argv)
        sql = kwargs["input_bytes"].decode()
        self.assertEqual(sql.count("UPDATE ingestion_checkpoints"), 2)
        self.assertNotIn("UPDATE sources", sql)
        self.assertNotIn("DELETE FROM", sql)
        self.assertNotIn("production", sql.lower())

    # reject ownership drift before invoking psql
    def test_prepare_rejects_wrong_role_before_command(self):
        record = postgres_record()
        record["Config"]["Labels"]["weather.native-benchmark.role"] = "api"
        command = CommandQueue(prepare_data())
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "identity"):
            MODULE.prepare_current_scenario(
                record, FIXTURE_ID, DATABASE_NAME, WORKER_INSTANCE, command
            )
        self.assertEqual(command.calls, [])

    # reject treating the requested window end as a future boundary
    def test_prepare_rejects_past_window_end_as_launch_boundary(self):
        data = prepare_data()
        data["targetWindowBoundary"] = WINDOW_END
        data["launchNotAfter"] = WINDOW_END
        command = CommandQueue(data)
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "launch deadline"):
            MODULE.prepare_current_scenario(
                postgres_record(), FIXTURE_ID, DATABASE_NAME, WORKER_INSTANCE, command
            )

    # reject a database-derived horizon below the safe launch lead
    def test_prepare_rejects_short_non_target_horizon(self):
        data = prepare_data()
        data["earliestNonTargetNextDue"] = "2026-11-27T23:20:29.000Z"
        data["launchNotAfter"] = data["earliestNonTargetNextDue"]
        command = CommandQueue(data)
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "launch deadline"):
            MODULE.prepare_current_scenario(
                postgres_record(), FIXTURE_ID, DATABASE_NAME, WORKER_INSTANCE, command
            )

    # prove immediate launch revalidation
    def test_validate_launch_rechecks_due_window_checkpoint_and_deadline(self):
        prestate, _prepare_command = prepared()
        command = CommandQueue(launch_data())
        receipt = MODULE.validate_launch_current_scenario(
            postgres_record(),
            FIXTURE_ID,
            DATABASE_NAME,
            prestate,
            WORKER_INSTANCE,
            command,
        )
        self.assertEqual(receipt["launchNotAfter"], TARGET_WINDOW_BOUNDARY)
        self.assertEqual(receipt["validatedAt"], "2026-11-27T23:20:30.000Z")
        self.assertEqual(receipt["remainingMilliseconds"], 570_000)
        argv, kwargs = command.calls[0]
        self.assertIn(f"launch_not_after={TARGET_WINDOW_BOUNDARY}", argv)
        self.assertIn(b"REPEATABLE READ READ ONLY", kwargs["input_bytes"])

    # reject an aged launch receipt
    def test_validate_launch_rejects_closed_deadline(self):
        prestate, _prepare_command = prepared()
        launch = launch_data()
        launch.update(
            {
                "validatedAt": TARGET_WINDOW_BOUNDARY,
                "deadlineOpen": False,
                "remainingMilliseconds": 0,
            }
        )
        command = CommandQueue(launch)
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "drifted"):
            MODULE.validate_launch_current_scenario(
                postgres_record(),
                FIXTURE_ID,
                DATABASE_NAME,
                prestate,
                WORKER_INSTANCE,
                command,
            )

    # reject an immediate due-set drift
    def test_validate_launch_rejects_due_set_drift(self):
        prestate, _prepare_command = prepared()
        launch = launch_data()
        launch["dueSourceIds"] = [SOURCE_ID, "43"]
        command = CommandQueue(launch)
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "drifted"):
            MODULE.validate_launch_current_scenario(
                postgres_record(),
                FIXTURE_ID,
                DATABASE_NAME,
                prestate,
                WORKER_INSTANCE,
                command,
            )

    # reject an unsafe sub-thirty-second launch horizon
    def test_validate_launch_rejects_short_remaining_horizon(self):
        prestate, _prepare_command = prepared()
        launch = launch_data()
        launch["remainingMilliseconds"] = 29_999
        command = CommandQueue(launch)
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "deadline"):
            MODULE.validate_launch_current_scenario(
                postgres_record(),
                FIXTURE_ID,
                DATABASE_NAME,
                prestate,
                WORKER_INSTANCE,
                command,
            )

    # accept unrelated image metadata labels
    def test_prepare_accepts_unrelated_oci_labels(self):
        record = postgres_record()
        record["Config"]["Labels"]["org.opencontainers.image.version"] = "17.6"
        command = CommandQueue(prepare_data())
        receipt = MODULE.prepare_current_scenario(
            record, FIXTURE_ID, DATABASE_NAME, WORKER_INSTANCE, command
        )
        self.assertEqual(receipt["postgresContainerId"], CONTAINER_ID)
        self.assertEqual(len(command.calls), 1)

    # reject an expanded benchmark ownership namespace
    def test_prepare_rejects_extra_benchmark_label(self):
        record = postgres_record()
        record["Config"]["Labels"]["weather.native-benchmark.unexpected"] = "true"
        command = CommandQueue(prepare_data())
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "identity"):
            MODULE.prepare_current_scenario(
                record, FIXTURE_ID, DATABASE_NAME, WORKER_INSTANCE, command
            )
        self.assertEqual(command.calls, [])

    # reject ambiguous psql output
    def test_prepare_rejects_multiple_rows(self):
        # return two forbidden rows
        def command(_argv, **_kwargs):
            return SimpleNamespace(stdout=b"{}\n{}\n")

        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "returned 2 rows"):
            MODULE.prepare_current_scenario(
                postgres_record(), FIXTURE_ID, DATABASE_NAME, WORKER_INSTANCE, command
            )

    # prove the successful scoped oracle
    def test_verify_requires_exact_run_record_checkpoint_and_heartbeat(self):
        prestate, _command = prepared()
        command = CommandQueue(post_data())
        verified = MODULE.verify_current_scenario(
            postgres_record(),
            FIXTURE_ID,
            DATABASE_NAME,
            prestate,
            cassette_receipt(),
            WORKER_INSTANCE,
            command,
        )
        self.assertEqual(verified["runId"], "101")
        self.assertEqual(verified["responseSha256"], "c" * 64)
        self.assertFalse(verified["nativeEligible"])
        self.assertFalse(verified["fullDatabaseNoUnrelatedDiffsSupported"])
        argv, kwargs = command.calls[0]
        self.assertIn("source_id=42", argv)
        self.assertIn("max_run_id=100", argv)
        self.assertIn(
            b"BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY",
            kwargs["input_bytes"],
        )

    # pin the independently reproduced deployed content hash
    def test_deployed_current_content_hash_is_exact(self):
        normalized = cassette_receipt()["response"]["normalizedRecord"]
        self.assertEqual(
            MODULE._expected_current_content_hash(SOURCE_ID, VALID_AT, normalized),
            EXPECTED_CONTENT_HASH,
        )

    # reject a checksum disagreement
    def test_verify_rejects_cassette_database_checksum_mismatch(self):
        prestate, _command = prepared()
        command = CommandQueue(post_data(body_sha="e" * 64))
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "run fields"):
            MODULE.verify_current_scenario(
                postgres_record(),
                FIXTURE_ID,
                DATABASE_NAME,
                prestate,
                cassette_receipt(body_sha="c" * 64),
                WORKER_INSTANCE,
                command,
            )

    # reject a fabricated whole-database result shape
    def test_verify_rejects_unrelated_checkpoint_change(self):
        prestate, _command = prepared()
        post = post_data()
        post["nonTargetCheckpoints"] = [checkpoint()]
        command = CommandQueue(post)
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "non-target"):
            MODULE.verify_current_scenario(
                postgres_record(),
                FIXTURE_ID,
                DATABASE_NAME,
                prestate,
                cassette_receipt(),
                WORKER_INSTANCE,
                command,
            )

    # reject a content hash not derived from the deployed record shape
    def test_verify_rejects_independent_content_hash_mismatch(self):
        prestate, _command = prepared()
        post = post_data()
        post["targetRecords"][0]["contentHash"] = "f" * 64
        command = CommandQueue(post)
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "record fields"):
            MODULE.verify_current_scenario(
                postgres_record(),
                FIXTURE_ID,
                DATABASE_NAME,
                prestate,
                cassette_receipt(),
                WORKER_INSTANCE,
                command,
            )

    # reject a checkpoint timestamp outside the run transaction
    def test_verify_rejects_checkpoint_commit_timestamp_drift(self):
        prestate, _command = prepared()
        post = post_data()
        post["targetCheckpoint"]["lastCommittedAt"] = "2026-11-27T23:20:03.000Z"
        command = CommandQueue(post)
        with self.assertRaisesRegex(MODULE.CurrentScenarioError, "commit timestamp"):
            MODULE.verify_current_scenario(
                postgres_record(),
                FIXTURE_ID,
                DATABASE_NAME,
                prestate,
                cassette_receipt(),
                WORKER_INSTANCE,
                command,
            )


# run the focused suite
if __name__ == "__main__":
    unittest.main()
