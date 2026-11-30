#!/usr/bin/env python3
"""Stage and verify one isolated Open-Meteo current worker benchmark."""

import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode

DOCKER = "/usr/bin/docker"
SOURCE_REVISION = "0bccbaf28de39b68a11f24e09661f1edf842c105"
PRESTATE_CONTRACT = "weather-native-worker-current-db-prestate/v1"
LAUNCH_VALIDATION_CONTRACT = "weather-native-worker-current-db-launch-validation/v1"
VERIFICATION_CONTRACT = "weather-native-worker-current-db-verification/v1"
CASSETTE_CONTRACT = "weather-native-open-meteo-current-cassette-receipt/v1"
TARGET_SOURCE_KEY = "open-meteo-current-v1"
TARGET_ADAPTER_VERSION = "open-meteo-forecast-current/v1"
TARGET_WORKER_RELEASE = "2026.11.04-6"
TARGET_CADENCE_SECONDS = 900
MIN_LAUNCH_LEAD_MILLISECONDS = 30_000
MAX_SQL_OUTPUT_BYTES = 2_000_000
FIXTURE_PATTERN = re.compile(r"rust-rewrite-[0-9a-f]{16}")
DATABASE_PATTERN = re.compile(r"[a-z_][a-z0-9_]{0,62}")
WORKER_PATTERN = re.compile(r"[a-z0-9][a-z0-9._:-]{0,127}")
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
RFC3339_MILLISECOND_PATTERN = re.compile(
    r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z"
)


class CurrentScenarioError(RuntimeError):
    """Report one closed current-scenario proof failure."""


PREPARE_SQL = (
    r"""
BEGIN ISOLATION LEVEL SERIALIZABLE;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
LOCK TABLE sites, stations, providers, sources, ingestion_checkpoints,
  ingestion_runs, weather_records, worker_heartbeats IN SHARE ROW EXCLUSIVE MODE;

CREATE TEMP TABLE benchmark_context ON COMMIT DROP AS
SELECT
  s.id AS source_id,
  s.source_config_fingerprint,
  s.cadence_seconds,
  si.latitude,
  si.longitude,
  si.timezone,
  :'worker_instance'::text AS worker_instance,
  statement_timestamp() AS stage_time,
  to_timestamp(floor(extract(epoch FROM statement_timestamp()) / 900) * 900)
    AS window_end_exclusive
FROM sources s
JOIN stations st ON st.id = s.station_id
JOIN sites si ON si.id = st.site_id
JOIN providers p ON p.id = s.provider_id
WHERE si.slug = 'ballydidean'
  AND si.latitude = 47.950429954185445
  AND si.longitude = -122.42797012608193
  AND si.timezone = 'America/Los_Angeles'
  AND st.slug = 'open-meteo-virtual'
  AND p.provider_key = 'open-meteo'
  AND s.source_key = 'open-meteo-current-v1'
  AND s.source_kind = 'model_current'
  AND s.cadence_seconds = 900
  AND s.active AND st.active AND si.active AND p.active
  AND s.capabilities = '["current"]'::jsonb
  AND s.material_provider_config = '{
    "contractVersion":"forecast-current/v1",
    "variables":["temperature","apparent_temperature","relative_humidity","precipitation","cloud_cover","wind_speed","wind_gust","wind_direction","surface_pressure"]
  }'::jsonb
  AND s.source_config_fingerprint ~ '^[0-9a-f]{64}$'
  AND weather_source_is_current(s.id);

DO $$
BEGIN
  -- require one exact target
  IF (SELECT count(*) FROM benchmark_context) <> 1 THEN
    RAISE EXCEPTION 'benchmark target source identity differs';
  END IF;
  -- reject any live ingestion
  IF EXISTS (SELECT 1 FROM ingestion_runs WHERE state = 'running') THEN
    RAISE EXCEPTION 'benchmark fixture has a running ingestion';
  END IF;
  -- retain one launch-safe window
  IF (SELECT least(
      mod(extract(epoch FROM stage_time)::bigint, 900),
      900 - mod(extract(epoch FROM stage_time)::bigint, 900)
    ) FROM benchmark_context) < 180 THEN
    RAISE EXCEPTION 'benchmark staging is too near a cadence boundary';
  END IF;
  -- require enough actual launch horizon
  IF (SELECT extract(epoch FROM (
      least(
        b.window_end_exclusive + make_interval(secs => b.cadence_seconds),
        b.stage_time + make_interval(secs => coalesce((
          SELECT min(s.cadence_seconds)
          FROM sources s
          JOIN stations st ON st.id = s.station_id
          JOIN sites si ON si.id = st.site_id
          JOIN providers p ON p.id = s.provider_id
          WHERE s.active AND st.active AND si.active AND p.active
            AND weather_source_is_current(s.id)
            AND s.cadence_seconds IS NOT NULL AND s.id <> b.source_id
        ), b.cadence_seconds))
      ) - b.stage_time
    )) * 1000 FROM benchmark_context b) < 30000 THEN
    RAISE EXCEPTION 'benchmark launch horizon is insufficient';
  END IF;
  -- require complete checkpoints
  IF EXISTS (
    SELECT 1
    FROM sources s
    JOIN stations st ON st.id = s.station_id AND st.active
    JOIN sites si ON si.id = st.site_id AND si.active
    JOIN providers p ON p.id = s.provider_id AND p.active
    LEFT JOIN ingestion_checkpoints c ON c.source_id = s.id
    WHERE s.active AND weather_source_is_current(s.id)
      AND s.cadence_seconds IS NOT NULL AND c.source_id IS NULL
  ) THEN
    RAISE EXCEPTION 'benchmark fixture has a current source without a checkpoint';
  END IF;
END $$;

CREATE TEMP TABLE benchmark_original_checkpoints ON COMMIT DROP AS
SELECT c.*
FROM ingestion_checkpoints c
JOIN sources s ON s.id = c.source_id
JOIN stations st ON st.id = s.station_id
JOIN sites si ON si.id = st.site_id
JOIN providers p ON p.id = s.provider_id
WHERE s.active AND st.active AND si.active AND p.active
  AND weather_source_is_current(s.id)
  AND s.cadence_seconds IS NOT NULL
ORDER BY c.source_id;

CREATE TEMP TABLE benchmark_observation ON COMMIT DROP AS
SELECT
  coalesce((SELECT max(id) FROM ingestion_runs), 0) AS max_run_id,
  (SELECT count(*) FROM ingestion_runs) AS run_count,
  (SELECT count(*) FROM weather_records) AS weather_record_count,
  (SELECT count(*) FROM worker_heartbeats) AS heartbeat_count,
  (SELECT count(*) FROM weather_records w, benchmark_context b
    WHERE w.source_id = b.source_id
      AND w.source_kind = 'model_current'
      AND w.valid_at = b.window_end_exclusive - interval '1 minute'
      AND w.product_run_at IS NULL) AS target_record_count;

DO $$
BEGIN
  -- require a fresh identity
  IF (SELECT target_record_count FROM benchmark_observation) <> 0 THEN
    RAISE EXCEPTION 'benchmark target weather identity already exists';
  END IF;
  -- reject a reused worker identity
  IF EXISTS (
    SELECT 1 FROM worker_heartbeats
    WHERE worker_instance = (SELECT worker_instance FROM benchmark_context)
  ) THEN
    RAISE EXCEPTION 'benchmark worker identity already exists';
  END IF;
END $$;

UPDATE ingestion_checkpoints c
SET last_committed_at = b.stage_time
FROM benchmark_context b, sources s
JOIN stations st ON st.id = s.station_id
JOIN sites si ON si.id = st.site_id
JOIN providers p ON p.id = s.provider_id
WHERE s.id = c.source_id
  AND s.active AND st.active AND si.active AND p.active
  AND weather_source_is_current(s.id)
  AND s.cadence_seconds IS NOT NULL
  AND c.source_id <> b.source_id;

UPDATE ingestion_checkpoints c
SET
  window_start = b.window_end_exclusive - interval '30 minutes',
  window_end_exclusive = b.window_end_exclusive - interval '15 minutes',
  last_committed_at = b.stage_time - interval '15 minutes'
FROM benchmark_context b
WHERE c.source_id = b.source_id;

CREATE TEMP TABLE benchmark_due ON COMMIT DROP AS
SELECT s.id AS source_id
FROM sources s
JOIN stations st ON st.id = s.station_id
JOIN sites si ON si.id = st.site_id
JOIN providers p ON p.id = s.provider_id
LEFT JOIN ingestion_checkpoints c ON c.source_id = s.id
CROSS JOIN benchmark_context b
WHERE s.active AND st.active AND si.active AND p.active
  AND weather_source_is_current(s.id)
  AND s.cadence_seconds IS NOT NULL
  AND (c.last_committed_at IS NULL
    OR c.last_committed_at + make_interval(secs => s.cadence_seconds) <= b.stage_time)
ORDER BY c.last_committed_at ASC NULLS FIRST, s.id ASC;

DO $$
BEGIN
  -- require only the target due
  IF (SELECT array_agg(source_id ORDER BY source_id) FROM benchmark_due)
      IS DISTINCT FROM (SELECT ARRAY[source_id] FROM benchmark_context) THEN
    RAISE EXCEPTION 'benchmark staged due set differs';
  END IF;
END $$;

SELECT jsonb_build_object(
  'sourceId', b.source_id::text,
  'sourceConfigFingerprint', b.source_config_fingerprint,
  'latitude', b.latitude,
  'longitude', b.longitude,
  'timezone', b.timezone,
  'stagedAt', to_char(b.stage_time AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
  'windowStart', to_char((b.window_end_exclusive - interval '15 minutes') AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
  'windowEndExclusive', to_char(b.window_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
  'validAt', to_char((b.window_end_exclusive - interval '1 minute') AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
  'targetWindowBoundary', to_char((
    b.window_end_exclusive + make_interval(secs => b.cadence_seconds)
  ) AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
  'earliestNonTargetNextDue', (
    SELECT CASE WHEN min(c.last_committed_at + make_interval(secs => s.cadence_seconds)) IS NULL
      THEN NULL ELSE to_char(min(c.last_committed_at + make_interval(secs => s.cadence_seconds)) AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END
    FROM ingestion_checkpoints c
    JOIN sources s ON s.id = c.source_id
    JOIN stations st ON st.id = s.station_id
    JOIN sites si ON si.id = st.site_id
    JOIN providers p ON p.id = s.provider_id
    WHERE s.active AND st.active AND si.active AND p.active
      AND weather_source_is_current(s.id) AND s.cadence_seconds IS NOT NULL
      AND c.source_id <> b.source_id
  ),
  'launchNotAfter', to_char(least(
    b.window_end_exclusive + make_interval(secs => b.cadence_seconds),
    coalesce((
      SELECT min(c.last_committed_at + make_interval(secs => s.cadence_seconds))
      FROM ingestion_checkpoints c
      JOIN sources s ON s.id = c.source_id
      JOIN stations st ON st.id = s.station_id
      JOIN sites si ON si.id = st.site_id
      JOIN providers p ON p.id = s.provider_id
      WHERE s.active AND st.active AND si.active AND p.active
        AND weather_source_is_current(s.id) AND s.cadence_seconds IS NOT NULL
        AND c.source_id <> b.source_id
    ), b.window_end_exclusive + make_interval(secs => b.cadence_seconds))
  ) AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
  'secondsFromCadenceBoundary', least(
    mod(extract(epoch FROM b.stage_time)::bigint, 900),
    900 - mod(extract(epoch FROM b.stage_time)::bigint, 900)
  ),
  'dueSourceIds', (SELECT jsonb_agg(source_id::text ORDER BY source_id) FROM benchmark_due),
  'originalTargetCheckpoint', (
    SELECT jsonb_build_object(
      'sourceId', c.source_id::text,
      'lastValidAt', to_char(c.last_valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowStart', to_char(c.window_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowEndExclusive', to_char(c.window_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'providerCursor', c.provider_cursor,
      'version', c.version::text,
      'lastCommittedAt', to_char(c.last_committed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) FROM benchmark_original_checkpoints c WHERE c.source_id = b.source_id
  ),
  'stagedTargetCheckpoint', (
    SELECT jsonb_build_object(
      'sourceId', c.source_id::text,
      'lastValidAt', to_char(c.last_valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowStart', to_char(c.window_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowEndExclusive', to_char(c.window_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'providerCursor', c.provider_cursor,
      'version', c.version::text,
      'lastCommittedAt', to_char(c.last_committed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) FROM ingestion_checkpoints c WHERE c.source_id = b.source_id
  ),
  'originalCurrentCheckpoints', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'sourceId', c.source_id::text,
      'lastValidAt', to_char(c.last_valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowStart', to_char(c.window_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowEndExclusive', to_char(c.window_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'providerCursor', c.provider_cursor,
      'version', c.version::text,
      'lastCommittedAt', to_char(c.last_committed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) ORDER BY c.source_id), '[]'::jsonb)
    FROM benchmark_original_checkpoints c
  ),
  'stagedCurrentCheckpoints', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'sourceId', c.source_id::text,
      'lastValidAt', to_char(c.last_valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowStart', to_char(c.window_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowEndExclusive', to_char(c.window_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'providerCursor', c.provider_cursor,
      'version', c.version::text,
      'lastCommittedAt', to_char(c.last_committed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) ORDER BY c.source_id), '[]'::jsonb)
    FROM ingestion_checkpoints c
    JOIN sources s ON s.id = c.source_id
    JOIN stations st ON st.id = s.station_id
    JOIN sites si ON si.id = st.site_id
    JOIN providers p ON p.id = s.provider_id
    WHERE s.active AND st.active AND si.active AND p.active
      AND weather_source_is_current(s.id) AND s.cadence_seconds IS NOT NULL
  ),
  'nonTargetCheckpoints', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'sourceId', c.source_id::text,
      'lastValidAt', to_char(c.last_valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowStart', to_char(c.window_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowEndExclusive', to_char(c.window_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'providerCursor', c.provider_cursor,
      'version', c.version::text,
      'lastCommittedAt', to_char(c.last_committed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) ORDER BY c.source_id), '[]'::jsonb)
    FROM ingestion_checkpoints c
    JOIN sources s ON s.id = c.source_id
    JOIN stations st ON st.id = s.station_id
    JOIN sites si ON si.id = st.site_id
    JOIN providers p ON p.id = s.provider_id
    WHERE s.active AND st.active AND si.active AND p.active
      AND weather_source_is_current(s.id) AND s.cadence_seconds IS NOT NULL
      AND c.source_id <> b.source_id
  ),
  'preRunObservation', jsonb_build_object(
    'maxRunId', o.max_run_id::text,
    'runCount', o.run_count,
    'weatherRecordCount', o.weather_record_count,
    'heartbeatCount', o.heartbeat_count,
    'targetRecordCount', o.target_record_count
  ),
  'preHeartbeats', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'workerInstance', h.worker_instance,
      'lastLoopAt', to_char(h.last_loop_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'lastSuccessAt', CASE WHEN h.last_success_at IS NULL THEN NULL ELSE to_char(h.last_success_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END,
      'currentActivity', h.current_activity,
      'workerVersion', h.worker_version,
      'updatedAt', to_char(h.updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) ORDER BY h.worker_instance), '[]'::jsonb) FROM worker_heartbeats h
  )
)::text
FROM benchmark_context b CROSS JOIN benchmark_observation o;
COMMIT;
""".strip()
    + "\n"
)


LAUNCH_VALIDATE_SQL = (
    r"""
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SELECT jsonb_build_object(
  'validatedAt', to_char(statement_timestamp() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
  'launchNotAfter', to_char(:'launch_not_after'::timestamptz AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
  'deadlineOpen', statement_timestamp() < :'launch_not_after'::timestamptz,
  'remainingMilliseconds', greatest(0, floor(extract(epoch FROM (:'launch_not_after'::timestamptz - statement_timestamp())) * 1000)::bigint),
  'currentWindowStart', to_char((
    to_timestamp(floor(extract(epoch FROM statement_timestamp()) / 900) * 900) - interval '15 minutes'
  ) AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
  'currentWindowEndExclusive', to_char(
    to_timestamp(floor(extract(epoch FROM statement_timestamp()) / 900) * 900) AT TIME ZONE 'UTC',
    'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'
  ),
  'runningRunCount', (SELECT count(*) FROM ingestion_runs WHERE state = 'running'),
  'targetSource', (
    SELECT jsonb_build_object(
      'sourceId', s.id::text,
      'sourceKey', s.source_key,
      'sourceKind', s.source_kind,
      'sourceConfigFingerprint', s.source_config_fingerprint,
      'cadenceSeconds', s.cadence_seconds,
      'current', weather_source_is_current(s.id)
    ) FROM sources s WHERE s.id = :'source_id'::bigint AND s.active
  ),
  'dueSourceIds', (
    SELECT coalesce(jsonb_agg(due.source_id::text ORDER BY due.last_committed_at ASC NULLS FIRST, due.source_id), '[]'::jsonb)
    FROM (
      SELECT s.id AS source_id, c.last_committed_at
      FROM sources s
      JOIN stations st ON st.id = s.station_id
      JOIN sites si ON si.id = st.site_id
      JOIN providers p ON p.id = s.provider_id
      LEFT JOIN ingestion_checkpoints c ON c.source_id = s.id
      WHERE s.active AND st.active AND si.active AND p.active
        AND weather_source_is_current(s.id) AND s.cadence_seconds IS NOT NULL
        AND (c.last_committed_at IS NULL
          OR c.last_committed_at + make_interval(secs => s.cadence_seconds) <= statement_timestamp())
    ) due
  ),
  'targetCheckpoint', (
    SELECT jsonb_build_object(
      'sourceId', c.source_id::text,
      'lastValidAt', to_char(c.last_valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowStart', to_char(c.window_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowEndExclusive', to_char(c.window_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'providerCursor', c.provider_cursor,
      'version', c.version::text,
      'lastCommittedAt', to_char(c.last_committed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) FROM ingestion_checkpoints c WHERE c.source_id = :'source_id'::bigint
  ),
  'nonTargetCheckpoints', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'sourceId', c.source_id::text,
      'lastValidAt', to_char(c.last_valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowStart', to_char(c.window_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowEndExclusive', to_char(c.window_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'providerCursor', c.provider_cursor,
      'version', c.version::text,
      'lastCommittedAt', to_char(c.last_committed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) ORDER BY c.source_id), '[]'::jsonb)
    FROM ingestion_checkpoints c
    JOIN sources s ON s.id = c.source_id
    JOIN stations st ON st.id = s.station_id
    JOIN sites si ON si.id = st.site_id
    JOIN providers p ON p.id = s.provider_id
    WHERE s.active AND st.active AND si.active AND p.active
      AND weather_source_is_current(s.id) AND s.cadence_seconds IS NOT NULL
      AND c.source_id <> :'source_id'::bigint
  ),
  'runObservation', jsonb_build_object(
    'maxRunId', coalesce((SELECT max(id) FROM ingestion_runs), 0)::text,
    'runCount', (SELECT count(*) FROM ingestion_runs),
    'weatherRecordCount', (SELECT count(*) FROM weather_records),
    'heartbeatCount', (SELECT count(*) FROM worker_heartbeats),
    'targetRecordCount', (SELECT count(*) FROM weather_records w
      WHERE w.source_id = :'source_id'::bigint
        AND w.source_kind = 'model_current'
        AND w.valid_at = :'valid_at'::timestamptz
        AND w.product_run_at IS NULL)
  ),
  'heartbeats', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'workerInstance', h.worker_instance,
      'lastLoopAt', to_char(h.last_loop_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'lastSuccessAt', CASE WHEN h.last_success_at IS NULL THEN NULL ELSE to_char(h.last_success_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END,
      'currentActivity', h.current_activity,
      'workerVersion', h.worker_version,
      'updatedAt', to_char(h.updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) ORDER BY h.worker_instance), '[]'::jsonb) FROM worker_heartbeats h
  ),
  'benchmarkHeartbeatCount', (SELECT count(*) FROM worker_heartbeats WHERE worker_instance = :'worker_instance')
)::text;
COMMIT;
""".strip()
    + "\n"
)


VERIFY_SQL = (
    r"""
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SELECT jsonb_build_object(
  'sourceId', :'source_id',
  'sourceIdentity', (
    SELECT jsonb_build_object(
      'sourceId', s.id::text,
      'sourceKey', s.source_key,
      'sourceKind', s.source_kind,
      'sourceConfigFingerprint', s.source_config_fingerprint,
      'materialProviderConfig', s.material_provider_config,
      'capabilities', s.capabilities,
      'cadenceSeconds', s.cadence_seconds,
      'providerKey', p.provider_key,
      'stationSlug', st.slug,
      'siteSlug', si.slug,
      'latitude', si.latitude,
      'longitude', si.longitude,
      'timezone', si.timezone,
      'isCurrent', weather_source_is_current(s.id)
    )
    FROM sources s
    JOIN stations st ON st.id = s.station_id
    JOIN sites si ON si.id = st.site_id
    JOIN providers p ON p.id = s.provider_id
    WHERE s.id = :'source_id'::bigint
      AND s.active AND st.active AND si.active AND p.active
  ),
  'runCount', (SELECT count(*) FROM ingestion_runs),
  'weatherRecordCount', (SELECT count(*) FROM weather_records),
  'heartbeatCount', (SELECT count(*) FROM worker_heartbeats),
  'newRuns', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'id', r.id::text,
      'sourceId', r.source_id::text,
      'mode', r.mode,
      'requestedStart', to_char(r.requested_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'requestedEndExclusive', to_char(r.requested_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'sourceConfigFingerprint', r.source_config_fingerprint,
      'adapterVersion', r.adapter_version,
      'state', r.state,
      'attempts', r.attempts,
      'recordCount', r.record_count,
      'requestMetadata', r.request_metadata,
      'responseMetadata', r.response_metadata,
      'upstreamResponseChecksum', r.upstream_response_checksum,
      'startedAt', to_char(r.started_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'completedAt', to_char(r.completed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) ORDER BY r.id), '[]'::jsonb)
    FROM ingestion_runs r WHERE r.id > :'max_run_id'::bigint
  ),
  'targetCheckpoint', (
    SELECT jsonb_build_object(
      'sourceId', c.source_id::text,
      'lastValidAt', to_char(c.last_valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowStart', to_char(c.window_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowEndExclusive', to_char(c.window_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'providerCursor', c.provider_cursor,
      'version', c.version::text,
      'lastCommittedAt', to_char(c.last_committed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) FROM ingestion_checkpoints c WHERE c.source_id = :'source_id'::bigint
  ),
  'targetRecords', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'id', w.id::text,
      'sourceId', w.source_id::text,
      'sourceKind', w.source_kind,
      'validAt', to_char(w.valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'productRunAt', w.product_run_at,
      'firstIngestionRunId', w.first_ingestion_run_id::text,
      'lastIngestionRunId', w.last_ingestion_run_id::text,
      'firstReceivedAt', to_char(w.first_received_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'lastReceivedAt', to_char(w.last_received_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'upstreamTimezone', w.upstream_timezone,
      'upstreamModel', w.upstream_model,
      'deviceVendor', w.device_vendor,
      'deviceModel', w.device_model,
      'deviceSerial', w.device_serial,
      'qualityMetadata', w.quality_metadata,
      'providerMetadata', w.provider_metadata,
      'temperatureC', w.temperature_c,
      'apparentTemperatureC', w.apparent_temperature_c,
      'precipitationMm', w.precipitation_mm,
      'windSpeedMps', w.wind_speed_mps,
      'windGustMps', w.wind_gust_mps,
      'pressureHpa', w.pressure_hpa,
      'relativeHumidityPercent', w.relative_humidity_percent,
      'cloudCoverPercent', w.cloud_cover_percent,
      'windDirectionDegrees', w.wind_direction_degrees,
      'blackGlobeTemperatureC', w.black_globe_temperature_c,
      'pm25MicrogramsPerCubicMeter', w.pm25_micrograms_per_cubic_meter,
      'precipitationRateMmPerHour', w.precipitation_rate_mm_per_hour,
      'soilElectricalConductivityMicrosiemensPerCm', w.soil_electrical_conductivity_us_cm,
      'soilMoisturePercent', w.soil_moisture_percent,
      'solarRadiationWm2', w.solar_radiation_wm2,
      'uvIndex', w.uv_index,
      'wetBulbGlobeTemperatureC', w.wet_bulb_globe_temperature_c,
      'waterLevelM', w.water_level_m,
      'contentHash', w.content_hash,
      'revisionCount', w.revision_count,
      'adjustmentRevisionReceipt', w.adjustment_revision_receipt
    ) ORDER BY w.id), '[]'::jsonb)
    FROM weather_records w
    WHERE w.source_id = :'source_id'::bigint
      AND w.last_ingestion_run_id > :'max_run_id'::bigint
  ),
  'nonTargetCheckpoints', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'sourceId', c.source_id::text,
      'lastValidAt', to_char(c.last_valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowStart', to_char(c.window_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'windowEndExclusive', to_char(c.window_end_exclusive AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'providerCursor', c.provider_cursor,
      'version', c.version::text,
      'lastCommittedAt', to_char(c.last_committed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) ORDER BY c.source_id), '[]'::jsonb)
    FROM ingestion_checkpoints c
    JOIN sources s ON s.id = c.source_id
    JOIN stations st ON st.id = s.station_id
    JOIN sites si ON si.id = st.site_id
    JOIN providers p ON p.id = s.provider_id
    WHERE s.active AND st.active AND si.active AND p.active
      AND weather_source_is_current(s.id) AND s.cadence_seconds IS NOT NULL
      AND c.source_id <> :'source_id'::bigint
  ),
  'otherHeartbeats', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'workerInstance', h.worker_instance,
      'lastLoopAt', to_char(h.last_loop_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'lastSuccessAt', CASE WHEN h.last_success_at IS NULL THEN NULL ELSE to_char(h.last_success_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END,
      'currentActivity', h.current_activity,
      'workerVersion', h.worker_version,
      'updatedAt', to_char(h.updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) ORDER BY h.worker_instance), '[]'::jsonb)
    FROM worker_heartbeats h WHERE h.worker_instance <> :'worker_instance'
  ),
  'benchmarkHeartbeat', (
    SELECT jsonb_build_object(
      'workerInstance', h.worker_instance,
      'lastLoopAt', to_char(h.last_loop_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
      'lastSuccessAt', CASE WHEN h.last_success_at IS NULL THEN NULL ELSE to_char(h.last_success_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END,
      'currentActivity', h.current_activity,
      'workerVersion', h.worker_version,
      'updatedAt', to_char(h.updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
    ) FROM worker_heartbeats h WHERE h.worker_instance = :'worker_instance'
  )
)::text;
COMMIT;
""".strip()
    + "\n"
)


# reject duplicate json keys
def _object_without_duplicates(pairs):
    value = {}
    # inspect each member
    for key, item in pairs:
        # reject ambiguous receipts
        if key in value:
            raise CurrentScenarioError(f"duplicate JSON key: {key}")
        value[key] = item
    return value


# parse one bounded psql json row
def _parse_psql_json(result, operation):
    output = result.stdout
    # normalize byte output
    if isinstance(output, str):
        output = output.encode("utf-8")
    # require bounded bytes
    if not isinstance(output, bytes) or len(output) > MAX_SQL_OUTPUT_BYTES:
        raise CurrentScenarioError(f"{operation} psql output is invalid or oversized")
    try:
        text = output.decode("utf-8", errors="strict").strip()
        lines = [line for line in text.splitlines() if line.strip()]
        # require one result row
        if len(lines) != 1:
            raise CurrentScenarioError(f"{operation} psql returned {len(lines)} rows")
        value = json.loads(lines[0], object_pairs_hook=_object_without_duplicates)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CurrentScenarioError(
            f"{operation} psql did not return valid JSON"
        ) from error
    # require one object
    if not isinstance(value, dict):
        raise CurrentScenarioError(f"{operation} psql JSON is not an object")
    return value


# require one exact admitted postgres record
def _validate_postgres_record(postgres_record, fixture_id, database_name):
    # require bounded identities
    if FIXTURE_PATTERN.fullmatch(fixture_id) is None:
        raise CurrentScenarioError("fixture id is invalid")
    # require a safe database argv value
    if DATABASE_PATTERN.fullmatch(database_name) is None:
        raise CurrentScenarioError("database name is invalid")
    # require a docker inspection object
    if not isinstance(postgres_record, dict):
        raise CurrentScenarioError("postgres inspection record is invalid")
    container_id = postgres_record.get("Id")
    expected_labels = {
        "weather.native-benchmark.fixture-id": fixture_id,
        "weather.native-benchmark.kind": "rust-rewrite",
        "weather.native-benchmark.role": "node-baseline-postgres",
    }
    config = postgres_record.get("Config")
    state = postgres_record.get("State")
    labels = config.get("Labels") if isinstance(config, dict) else None
    # isolate fixture ownership labels
    benchmark_labels = (
        {
            key: value
            for key, value in labels.items()
            if key.startswith("weather.native-benchmark.")
        }
        if isinstance(labels, dict)
        else None
    )
    # require exact immutable identity
    if (
        not isinstance(container_id, str)
        or SHA256_PATTERN.fullmatch(container_id) is None
        or postgres_record.get("Name") != f"/weather-native-{fixture_id}-postgres"
        or not isinstance(config, dict)
        or benchmark_labels != expected_labels
        or not isinstance(state, dict)
        or state.get("Running") is not True
        or not isinstance(state.get("Pid"), int)
        or state.get("Pid") < 1
    ):
        raise CurrentScenarioError("postgres fixture identity or running state differs")
    environment = config.get("Env")
    # require one exact database binding
    if (
        not isinstance(environment, list)
        or environment.count(f"POSTGRES_DB={database_name}") != 1
    ):
        raise CurrentScenarioError("postgres fixture database binding differs")
    # reject contradictory database bindings
    if (
        sum(
            isinstance(item, str) and item.startswith("POSTGRES_DB=")
            for item in environment
        )
        != 1
    ):
        raise CurrentScenarioError("postgres fixture has ambiguous database bindings")
    return container_id


# run one fixed psql program
def _psql(
    postgres_record, fixture_id, database_name, worker_instance, sql, variables, command
):
    container_id = _validate_postgres_record(postgres_record, fixture_id, database_name)
    # require a safe psql variable
    if WORKER_PATTERN.fullmatch(worker_instance) is None:
        raise CurrentScenarioError("worker instance is invalid")
    argv = [
        DOCKER,
        "exec",
        "-i",
        container_id,
        "psql",
        "-X",
        "--no-psqlrc",
        "--no-password",
        "--host",
        "/var/run/postgresql",
        "--username",
        "postgres",
        "--dbname",
        database_name,
        "--set",
        "ON_ERROR_STOP=1",
        "--set",
        f"worker_instance={worker_instance}",
    ]
    # add prevalidated values
    for key, value in variables:
        argv.extend(("--set", f"{key}={value}"))
    argv.extend(("--tuples-only", "--no-align", "--quiet"))
    result = command(argv, timeout=60, check=True, input_bytes=sql.encode("utf-8"))
    return _parse_psql_json(result, "current scenario")


# require one canonical utc instant
def _require_instant(value, field):
    # require exact receipt syntax
    if (
        not isinstance(value, str)
        or RFC3339_MILLISECOND_PATTERN.fullmatch(value) is None
    ):
        raise CurrentScenarioError(
            f"{field} is not a canonical UTC millisecond instant"
        )
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError as error:
        raise CurrentScenarioError(f"{field} is not a valid UTC instant") from error
    return parsed


# require one natural decimal string
def _require_id(value, field, allow_zero=False):
    minimum = 0 if allow_zero else 1
    # reject noncanonical database ids
    if not isinstance(value, str) or re.fullmatch(r"0|[1-9][0-9]*", value) is None:
        raise CurrentScenarioError(f"{field} is not a canonical database id")
    # enforce the numeric bound
    if int(value) < minimum:
        raise CurrentScenarioError(f"{field} is below its minimum")
    return value


# require core prestate invariants
def _validate_prestate_data(data):
    required = {
        "sourceId",
        "sourceConfigFingerprint",
        "latitude",
        "longitude",
        "timezone",
        "stagedAt",
        "windowStart",
        "windowEndExclusive",
        "validAt",
        "targetWindowBoundary",
        "earliestNonTargetNextDue",
        "launchNotAfter",
        "secondsFromCadenceBoundary",
        "dueSourceIds",
        "originalTargetCheckpoint",
        "stagedTargetCheckpoint",
        "originalCurrentCheckpoints",
        "stagedCurrentCheckpoints",
        "nonTargetCheckpoints",
        "preRunObservation",
        "preHeartbeats",
    }
    # require a closed database receipt
    if not isinstance(data, dict) or set(data) != required:
        raise CurrentScenarioError("prepare database receipt fields differ")
    source_id = _require_id(data["sourceId"], "sourceId")
    # require exact source attributes
    if (
        SHA256_PATTERN.fullmatch(str(data["sourceConfigFingerprint"])) is None
        or data["timezone"] != "America/Los_Angeles"
        or not isinstance(data["latitude"], (int, float))
        or not isinstance(data["longitude"], (int, float))
        or abs(float(data["latitude"]) - 47.950429954185445) > 1e-9
        or abs(float(data["longitude"]) + 122.42797012608193) > 1e-9
        or data["dueSourceIds"] != [source_id]
        or not isinstance(data["secondsFromCadenceBoundary"], int)
        or data["secondsFromCadenceBoundary"] < 180
    ):
        raise CurrentScenarioError("prepared target source or due set differs")
    start = _require_instant(data["windowStart"], "windowStart")
    end = _require_instant(data["windowEndExclusive"], "windowEndExclusive")
    valid = _require_instant(data["validAt"], "validAt")
    staged_at = _require_instant(data["stagedAt"], "stagedAt")
    target_boundary = _require_instant(
        data["targetWindowBoundary"], "targetWindowBoundary"
    )
    earliest_non_target = (
        None
        if data["earliestNonTargetNextDue"] is None
        else _require_instant(
            data["earliestNonTargetNextDue"], "earliestNonTargetNextDue"
        )
    )
    launch_not_after = _require_instant(data["launchNotAfter"], "launchNotAfter")
    # require the exact cassette minute
    if (end - start).total_seconds() != TARGET_CADENCE_SECONDS or (
        end - valid
    ).total_seconds() != 60:
        raise CurrentScenarioError("prepared window or validAt differs")
    expected_launch_deadline = min(
        target_boundary,
        earliest_non_target if earliest_non_target is not None else target_boundary,
    )
    # require a database-derived launch deadline
    if (
        target_boundary != end + (end - start)
        or staged_at < end
        or staged_at >= target_boundary
        or launch_not_after != expected_launch_deadline
        or launch_not_after <= staged_at
        or (launch_not_after - staged_at).total_seconds() * 1000
        < MIN_LAUNCH_LEAD_MILLISECONDS
    ):
        raise CurrentScenarioError("prepared launch deadline differs")
    observation = data["preRunObservation"]
    # require fresh bounded observations
    if (
        not isinstance(observation, dict)
        or set(observation)
        != {
            "maxRunId",
            "runCount",
            "weatherRecordCount",
            "heartbeatCount",
            "targetRecordCount",
        }
        or observation.get("targetRecordCount") != 0
        or any(
            not isinstance(observation.get(key), int) or observation[key] < 0
            for key in ("runCount", "weatherRecordCount", "heartbeatCount")
        )
    ):
        raise CurrentScenarioError("prepared database observations differ")
    _require_id(observation["maxRunId"], "maxRunId", allow_zero=True)
    original = data["originalTargetCheckpoint"]
    staged = data["stagedTargetCheckpoint"]
    # require retained checkpoint versions
    if not isinstance(original, dict) or not isinstance(staged, dict):
        raise CurrentScenarioError("prepared checkpoint receipts differ")
    version = _require_id(original.get("version"), "original checkpoint version")
    # require staging without advancing logical state
    if (
        staged.get("sourceId") != source_id
        or original.get("sourceId") != source_id
        or staged.get("version") != version
        or staged.get("lastValidAt") != original.get("lastValidAt")
        or staged.get("providerCursor") != original.get("providerCursor")
    ):
        raise CurrentScenarioError(
            "prepared target checkpoint mutation exceeded staging"
        )
    original_set = data["originalCurrentCheckpoints"]
    staged_set = data["stagedCurrentCheckpoints"]
    # require complete before and staged checkpoint sets
    if (
        not isinstance(original_set, list)
        or not isinstance(staged_set, list)
        or any(not isinstance(item, dict) for item in original_set)
        or any(not isinstance(item, dict) for item in staged_set)
        or original not in original_set
        or staged not in staged_set
        or [item for item in staged_set if item.get("sourceId") != source_id]
        != data["nonTargetCheckpoints"]
    ):
        raise CurrentScenarioError("prepared current checkpoint sets differ")
    return data


# hash one canonical json object
def _json_sha256(value):
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256((payload + "\n").encode("ascii")).hexdigest()


# reproduce deployed weather record content hashing
def _expected_current_content_hash(source_id, valid_at, normalized_record):
    metrics = {
        "apparentTemperatureC": normalized_record["apparentTemperatureC"],
        "blackGlobeTemperatureC": None,
        "cloudCoverPercent": normalized_record["cloudCoverPercent"],
        "pm25MicrogramsPerCubicMeter": None,
        "precipitationMm": normalized_record["precipitationMm"],
        "precipitationRateMmPerHour": None,
        "pressureHpa": normalized_record["pressureHpa"],
        "relativeHumidityPercent": normalized_record["relativeHumidityPercent"],
        "soilElectricalConductivityMicrosiemensPerCm": None,
        "soilMoisturePercent": None,
        "solarRadiationWm2": None,
        "temperatureC": normalized_record["temperatureC"],
        "uvIndex": None,
        "waterLevelM": None,
        "windDirectionDegrees": normalized_record["windDirectionDegrees"],
        "windGustMps": normalized_record["windGustMps"],
        "windSpeedMps": normalized_record["windSpeedMps"],
        "wetBulbGlobeTemperatureC": None,
    }
    content = {
        "metadata": {
            "device": None,
            "model": "best_match",
            "provider": {
                "dataset": "forecast",
                "elevation_m": 32,
                "grid_cell": "47.95043,-122.42797",
            },
            "quality": None,
            "upstreamTimezone": "America/Los_Angeles",
        },
        "metrics": metrics,
        "productRunAt": None,
        "sourceId": source_id,
        "sourceKind": "model_current",
        "validAt": valid_at,
    }
    canonical = json.dumps(
        content, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# prepare one disposable current-source scenario
def prepare_current_scenario(
    postgres_record, fixture_id, database_name, worker_instance, command
):
    data = _psql(
        postgres_record,
        fixture_id,
        database_name,
        worker_instance,
        PREPARE_SQL,
        (),
        command,
    )
    _validate_prestate_data(data)
    receipt = {
        "contractVersion": PRESTATE_CONTRACT,
        "sourceRevision": SOURCE_REVISION,
        "fixtureId": fixture_id,
        "databaseName": database_name,
        "postgresContainerId": postgres_record["Id"],
        "workerInstance": worker_instance,
        "sqlSha256": hashlib.sha256(PREPARE_SQL.encode("utf-8")).hexdigest(),
        "sourceId": data["sourceId"],
        "latitude": data["latitude"],
        "longitude": data["longitude"],
        "timezone": data["timezone"],
        "windowStart": data["windowStart"],
        "windowEndExclusive": data["windowEndExclusive"],
        "validAt": data["validAt"],
        "launchNotAfter": data["launchNotAfter"],
        "databaseReceipt": data,
        "nativeEligible": False,
    }
    receipt["prestateSha256"] = _json_sha256(receipt)
    return receipt


# require one authentic preparation wrapper
def _validated_prestate(
    postgres_record, fixture_id, database_name, prestate, worker_instance
):
    required_prestate = {
        "contractVersion",
        "sourceRevision",
        "fixtureId",
        "databaseName",
        "postgresContainerId",
        "workerInstance",
        "sqlSha256",
        "sourceId",
        "latitude",
        "longitude",
        "timezone",
        "windowStart",
        "windowEndExclusive",
        "validAt",
        "launchNotAfter",
        "databaseReceipt",
        "nativeEligible",
        "prestateSha256",
    }
    # require the exact preparation envelope
    if (
        not isinstance(prestate, dict)
        or set(prestate) != required_prestate
        or prestate.get("contractVersion") != PRESTATE_CONTRACT
        or prestate.get("fixtureId") != fixture_id
        or prestate.get("databaseName") != database_name
        or prestate.get("postgresContainerId") != postgres_record.get("Id")
        or prestate.get("workerInstance") != worker_instance
        or prestate.get("sourceRevision") != SOURCE_REVISION
        or prestate.get("sqlSha256")
        != hashlib.sha256(PREPARE_SQL.encode("utf-8")).hexdigest()
    ):
        raise CurrentScenarioError("prestate binding differs")
    expected_hash = prestate.get("prestateSha256")
    unhashed = dict(prestate)
    unhashed.pop("prestateSha256", None)
    # reject caller mutation
    if expected_hash != _json_sha256(unhashed):
        raise CurrentScenarioError("prestate hash differs")
    data = _validate_prestate_data(prestate.get("databaseReceipt"))
    # require wrapper and database agreement
    if (
        prestate.get("sourceId") != data["sourceId"]
        or prestate.get("latitude") != data["latitude"]
        or prestate.get("longitude") != data["longitude"]
        or prestate.get("timezone") != data["timezone"]
        or prestate.get("windowStart") != data["windowStart"]
        or prestate.get("windowEndExclusive") != data["windowEndExclusive"]
        or prestate.get("validAt") != data["validAt"]
        or prestate.get("launchNotAfter") != data["launchNotAfter"]
        or prestate.get("nativeEligible") is not False
    ):
        raise CurrentScenarioError("prestate wrapper and database receipt differ")
    return data


# revalidate one staged scenario immediately before launch
def validate_launch_current_scenario(
    postgres_record, fixture_id, database_name, prestate, worker_instance, command
):
    data = _validated_prestate(
        postgres_record, fixture_id, database_name, prestate, worker_instance
    )
    source_id = _require_id(prestate["sourceId"], "sourceId")
    launch = _psql(
        postgres_record,
        fixture_id,
        database_name,
        worker_instance,
        LAUNCH_VALIDATE_SQL,
        (
            ("source_id", source_id),
            ("valid_at", prestate["validAt"]),
            ("launch_not_after", prestate["launchNotAfter"]),
        ),
        command,
    )
    validated_at = _require_instant(launch.get("validatedAt"), "launch validatedAt")
    launch_not_after = _require_instant(
        launch.get("launchNotAfter"), "launch launchNotAfter"
    )
    staged_at = _require_instant(data["stagedAt"], "stagedAt")
    observation = data["preRunObservation"]
    expected_launch_fields = {
        "launchNotAfter": prestate["launchNotAfter"],
        "deadlineOpen": True,
        "currentWindowStart": prestate["windowStart"],
        "currentWindowEndExclusive": prestate["windowEndExclusive"],
        "runningRunCount": 0,
        "targetSource": {
            "sourceId": source_id,
            "sourceKey": TARGET_SOURCE_KEY,
            "sourceKind": "model_current",
            "sourceConfigFingerprint": data["sourceConfigFingerprint"],
            "cadenceSeconds": TARGET_CADENCE_SECONDS,
            "current": True,
        },
        "dueSourceIds": [source_id],
        "targetCheckpoint": data["stagedTargetCheckpoint"],
        "nonTargetCheckpoints": data["nonTargetCheckpoints"],
        "runObservation": observation,
        "heartbeats": data["preHeartbeats"],
        "benchmarkHeartbeatCount": 0,
    }
    # require the actual staged database state
    if any(launch.get(key) != value for key, value in expected_launch_fields.items()):
        raise CurrentScenarioError("launch database state or due set drifted")
    # require a live database deadline
    if (
        validated_at < staged_at
        or validated_at >= launch_not_after
        or not isinstance(launch.get("remainingMilliseconds"), int)
        or launch["remainingMilliseconds"] < MIN_LAUNCH_LEAD_MILLISECONDS
    ):
        raise CurrentScenarioError("launch validation deadline is closed or invalid")
    receipt = {
        "contractVersion": LAUNCH_VALIDATION_CONTRACT,
        "sourceRevision": SOURCE_REVISION,
        "fixtureId": fixture_id,
        "databaseName": database_name,
        "postgresContainerId": postgres_record["Id"],
        "workerInstance": worker_instance,
        "sourceId": source_id,
        "validatedAt": launch["validatedAt"],
        "launchNotAfter": launch["launchNotAfter"],
        "remainingMilliseconds": launch["remainingMilliseconds"],
        "prestateSha256": prestate["prestateSha256"],
        "sqlSha256": hashlib.sha256(LAUNCH_VALIDATE_SQL.encode("utf-8")).hexdigest(),
        "databaseReceipt": launch,
        "nativeEligible": False,
    }
    receipt["launchValidationSha256"] = _json_sha256(receipt)
    return receipt


# require the exact cassette completion receipt
def _validate_cassette_receipt(receipt, fixture_id, source_id, valid_at):
    required = {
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
    # require one closed harness receipt
    if not isinstance(receipt, dict) or set(receipt) != required:
        raise CurrentScenarioError("cassette receipt fields differ")
    expected_record = {
        "apparentTemperatureC": 11.8,
        "cloudCoverPercent": 35,
        "precipitationMm": 0,
        "pressureHpa": 1015.4,
        "relativeHumidityPercent": 72,
        "sourceId": receipt.get("sourceId"),
        "sourceKind": "model_current",
        "temperatureC": 12.4,
        "upstreamElevationM": 32,
        "upstreamModel": "best_match",
        "upstreamTimezone": "America/Los_Angeles",
        "validAt": valid_at,
        "windDirectionDegrees": 240,
        "windSpeedMps": 2.8,
        "windGustMps": 4.6,
    }
    expected_query = {
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,cloud_cover,wind_speed_10m,wind_gusts_10m,wind_direction_10m,surface_pressure",
        "latitude": "47.950429954185445",
        "longitude": "-122.42797012608193",
        "precipitation_unit": "mm",
        "temperature_unit": "celsius",
        "timezone": "America/Los_Angeles",
        "wind_speed_unit": "ms",
    }
    request = receipt.get("request")
    response = receipt.get("response")
    # require closed request and response objects
    if not isinstance(request, dict) or not isinstance(response, dict):
        raise CurrentScenarioError("cassette request or response receipt is invalid")
    canonical_query = urlencode(sorted(expected_query.items()))
    raw_query = request.get("rawQuery")
    try:
        raw_pairs = parse_qsl(raw_query, keep_blank_values=True, strict_parsing=True)
    except (TypeError, ValueError) as error:
        raise CurrentScenarioError("cassette raw query is invalid") from error
    # bind the completed single response
    if (
        receipt.get("contractVersion") != CASSETTE_CONTRACT
        or receipt.get("fixtureId") != fixture_id
        or not isinstance(receipt.get("lifecycleId"), str)
        or not receipt["lifecycleId"]
        or receipt.get("officialTarget") is not None
        or receipt.get("sourceId") != source_id
        or receipt.get("validAt") != valid_at
        or receipt.get("requestCount") != 1
        or set(request)
        != {"canonicalQuery", "method", "path", "query", "rawQuery", "querySha256"}
        or request.get("canonicalQuery") != canonical_query
        or request.get("method") != "GET"
        or request.get("path") != "/v1/forecast"
        or request.get("query") != expected_query
        or sorted(raw_pairs) != sorted(expected_query.items())
        or request.get("querySha256")
        != hashlib.sha256(
            (
                json.dumps(expected_query, sort_keys=True, separators=(",", ":")) + "\n"
            ).encode("utf-8")
        ).hexdigest()
        or set(response) != {"bodyBytes", "bodySha256", "normalizedRecord", "status"}
        or not isinstance(response.get("bodyBytes"), int)
        or response.get("bodyBytes") < 1
        or response.get("status") != 200
        or response.get("normalizedRecord") != expected_record
        or receipt.get("responseFinished") is not True
        or SHA256_PATTERN.fullmatch(str(response.get("bodySha256"))) is None
        or receipt.get("nativeEligible") is not False
    ):
        raise CurrentScenarioError(
            "cassette receipt does not prove the expected response"
        )
    return receipt


# verify one completed current-source scenario
def verify_current_scenario(
    postgres_record,
    fixture_id,
    database_name,
    prestate,
    cassette_receipt,
    worker_instance,
    command,
):
    data = _validated_prestate(
        postgres_record, fixture_id, database_name, prestate, worker_instance
    )
    source_id = _require_id(prestate["sourceId"], "sourceId")
    cassette = _validate_cassette_receipt(
        cassette_receipt, fixture_id, source_id, prestate["validAt"]
    )
    max_run_id = _require_id(
        data["preRunObservation"]["maxRunId"], "maxRunId", allow_zero=True
    )
    post = _psql(
        postgres_record,
        fixture_id,
        database_name,
        worker_instance,
        VERIFY_SQL,
        (("source_id", source_id), ("max_run_id", max_run_id)),
        command,
    )
    runs = post.get("newRuns")
    records = post.get("targetRecords")
    checkpoint = post.get("targetCheckpoint")
    heartbeat = post.get("benchmarkHeartbeat")
    # require one exact global run
    if not isinstance(runs, list) or len(runs) != 1:
        raise CurrentScenarioError(
            "poststate does not contain exactly one new global run"
        )
    run = runs[0]
    expected_run = {
        "sourceId": source_id,
        "mode": "scheduled",
        "requestedStart": prestate["windowStart"],
        "requestedEndExclusive": prestate["windowEndExclusive"],
        "sourceConfigFingerprint": data["sourceConfigFingerprint"],
        "adapterVersion": TARGET_ADAPTER_VERSION,
        "state": "succeeded",
        "attempts": 1,
        "recordCount": 1,
        "requestMetadata": {"endpoint": "forecast/current"},
        "responseMetadata": {"http_status": 200, "generation_ms": 0},
        "upstreamResponseChecksum": cassette["response"]["bodySha256"],
    }
    # compare every material run field
    if any(run.get(key) != value for key, value in expected_run.items()):
        raise CurrentScenarioError("target ingestion run fields differ")
    run_id = _require_id(run.get("id"), "run id")
    run_started_at = _require_instant(run.get("startedAt"), "run startedAt")
    run_completed_at = _require_instant(run.get("completedAt"), "run completedAt")
    staged_at = _require_instant(data["stagedAt"], "stagedAt")
    launch_not_after = _require_instant(prestate["launchNotAfter"], "launchNotAfter")
    # require an ordered completed run
    if (
        run_completed_at < run_started_at
        or run_started_at < staged_at
        or run_started_at >= launch_not_after
    ):
        raise CurrentScenarioError("target ingestion run timestamps are unordered")
    original_version = int(data["originalTargetCheckpoint"]["version"])
    # require the compare-and-set checkpoint result
    if (
        not isinstance(checkpoint, dict)
        or checkpoint.get("sourceId") != source_id
        or checkpoint.get("version") != str(original_version + 1)
        or checkpoint.get("windowStart") != prestate["windowStart"]
        or checkpoint.get("windowEndExclusive") != prestate["windowEndExclusive"]
        or checkpoint.get("lastValidAt") != prestate["validAt"]
        or checkpoint.get("providerCursor") != {"valid_at": prestate["validAt"]}
    ):
        raise CurrentScenarioError("target checkpoint result differs")
    checkpoint_committed_at = _require_instant(
        checkpoint.get("lastCommittedAt"), "checkpoint lastCommittedAt"
    )
    staged_checkpoint_committed_at = _require_instant(
        data["stagedTargetCheckpoint"]["lastCommittedAt"],
        "staged checkpoint lastCommittedAt",
    )
    # require one canonical committed checkpoint transition
    if (
        checkpoint_committed_at == staged_checkpoint_committed_at
        or checkpoint_committed_at < run_started_at
        or checkpoint_committed_at > run_completed_at
    ):
        raise CurrentScenarioError("target checkpoint commit timestamp differs")
    # require one normalized target record
    if not isinstance(records, list) or len(records) != 1:
        raise CurrentScenarioError(
            "poststate does not contain one target weather record"
        )
    record = records[0]
    expected_record = {
        "sourceId": source_id,
        "sourceKind": "model_current",
        "validAt": prestate["validAt"],
        "productRunAt": None,
        "firstIngestionRunId": run_id,
        "lastIngestionRunId": run_id,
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
        **{
            key: cassette["response"]["normalizedRecord"][key]
            for key in (
                "temperatureC",
                "apparentTemperatureC",
                "precipitationMm",
                "windSpeedMps",
                "windGustMps",
                "pressureHpa",
                "relativeHumidityPercent",
                "cloudCoverPercent",
                "windDirectionDegrees",
            )
        },
        "blackGlobeTemperatureC": None,
        "pm25MicrogramsPerCubicMeter": None,
        "precipitationRateMmPerHour": None,
        "soilElectricalConductivityMicrosiemensPerCm": None,
        "soilMoisturePercent": None,
        "solarRadiationWm2": None,
        "uvIndex": None,
        "wetBulbGlobeTemperatureC": None,
        "waterLevelM": None,
        "revisionCount": 0,
        "adjustmentRevisionReceipt": None,
        "contentHash": _expected_current_content_hash(
            source_id,
            prestate["validAt"],
            cassette["response"]["normalizedRecord"],
        ),
    }
    expected_record_fields = set(expected_record) | {
        "id",
        "firstReceivedAt",
        "lastReceivedAt",
    }
    # compare every normalized record field
    if set(record) != expected_record_fields or any(
        record.get(key) != value for key, value in expected_record.items()
    ):
        raise CurrentScenarioError("normalized weather record fields differ")
    _require_id(record.get("id"), "weather record id")
    first_received_at = _require_instant(
        record.get("firstReceivedAt"), "record firstReceivedAt"
    )
    last_received_at = _require_instant(
        record.get("lastReceivedAt"), "record lastReceivedAt"
    )
    # require one fresh normalized receipt
    if (
        first_received_at != last_received_at
        or first_received_at < run_started_at
        or first_received_at > run_completed_at
    ):
        raise CurrentScenarioError("normalized weather receipt timestamps differ")
    # preserve every staged non-target checkpoint
    if post.get("nonTargetCheckpoints") != data["nonTargetCheckpoints"]:
        raise CurrentScenarioError("a non-target current checkpoint changed")
    # preserve every preexisting heartbeat
    if post.get("otherHeartbeats") != data["preHeartbeats"]:
        raise CurrentScenarioError("a preexisting worker heartbeat changed")
    # require the benchmark heartbeat
    if (
        not isinstance(heartbeat, dict)
        or heartbeat.get("workerInstance") != worker_instance
        or heartbeat.get("lastSuccessAt") is None
        or heartbeat.get("currentActivity") is not None
        or heartbeat.get("workerVersion") != TARGET_WORKER_RELEASE
    ):
        raise CurrentScenarioError("benchmark worker heartbeat differs")
    heartbeat_loop_at = _require_instant(
        heartbeat.get("lastLoopAt"), "heartbeat lastLoopAt"
    )
    heartbeat_success_at = _require_instant(
        heartbeat.get("lastSuccessAt"), "heartbeat lastSuccessAt"
    )
    # require heartbeat causality
    if (
        heartbeat_success_at < run_completed_at
        or heartbeat_loop_at < heartbeat_success_at
    ):
        raise CurrentScenarioError("benchmark heartbeat timestamps are unordered")
    # require exact bounded table deltas
    observation = data["preRunObservation"]
    source_identity = post.get("sourceIdentity")
    expected_material_config = {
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
    }
    # independently rebind the immutable source
    if (
        not isinstance(source_identity, dict)
        or source_identity.get("sourceId") != source_id
        or source_identity.get("sourceKey") != TARGET_SOURCE_KEY
        or source_identity.get("sourceKind") != "model_current"
        or source_identity.get("sourceConfigFingerprint")
        != data["sourceConfigFingerprint"]
        or source_identity.get("materialProviderConfig") != expected_material_config
        or source_identity.get("capabilities") != ["current"]
        or source_identity.get("cadenceSeconds") != TARGET_CADENCE_SECONDS
        or source_identity.get("providerKey") != "open-meteo"
        or source_identity.get("stationSlug") != "open-meteo-virtual"
        or source_identity.get("siteSlug") != "ballydidean"
        or source_identity.get("latitude") != prestate["latitude"]
        or source_identity.get("longitude") != prestate["longitude"]
        or source_identity.get("timezone") != "America/Los_Angeles"
        or source_identity.get("isCurrent") is not True
    ):
        raise CurrentScenarioError("poststate source identity differs")
    # require exact bounded table deltas
    if (
        post.get("sourceId") != source_id
        or post.get("runCount") != observation["runCount"] + 1
        or post.get("weatherRecordCount") != observation["weatherRecordCount"] + 1
        or post.get("heartbeatCount") != observation["heartbeatCount"] + 1
    ):
        raise CurrentScenarioError("bounded table count deltas differ")
    return {
        "contractVersion": VERIFICATION_CONTRACT,
        "sourceRevision": SOURCE_REVISION,
        "fixtureId": fixture_id,
        "databaseName": database_name,
        "postgresContainerId": postgres_record["Id"],
        "workerInstance": worker_instance,
        "sourceId": source_id,
        "runId": run_id,
        "responseSha256": cassette["response"]["bodySha256"],
        "prestateSha256": prestate["prestateSha256"],
        "querySqlSha256": hashlib.sha256(VERIFY_SQL.encode("utf-8")).hexdigest(),
        "databaseReceipt": post,
        "scopedNoUnrelatedDiffs": {
            "newGlobalRuns": True,
            "currentSourceCheckpoints": True,
            "workerHeartbeats": True,
            "boundedTableCounts": True,
        },
        "fullDatabaseNoUnrelatedDiffsSupported": False,
        "limitations": [
            "full-row digests for every non-current or extension-owned table are intentionally not captured",
            "this scoped oracle cannot establish a whole-database no-unrelated-diffs claim",
        ],
        "officialTarget": None,
        "nativeEligible": False,
    }
