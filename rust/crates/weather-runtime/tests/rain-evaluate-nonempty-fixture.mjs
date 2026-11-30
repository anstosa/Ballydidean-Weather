// Production-builder fixture for a nonempty receipt-backed rain evaluation.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { Readable } from "node:stream";
import { gzipSync } from "node:zlib";

import { RAIN_COLLECTION_POLICY, RAIN_COLLECTION_STATIONS } from "@weather/domain";

import { buildAdjustmentEvaluationPackage } from
  "../../../../deploy/scripts/adjustment-evaluation-package.mjs";
import { createRainAdjustmentRun } from
  "../../../../apps/worker/dist/rain-adjustment.js";

const repository = resolve(import.meta.dirname, "../../../..");
const fromLocalDate = "2026-09-13";
const toLocalDate = "2026-09-14";
const policySha256 = "9f630d0fb4672dd44049e8fdda0b2f1efd35a18a955ce1ada39b421ed028ea51";
const stationProviders = [
  ["ambient-maxweather", "ambient"], ["ambient-merlin", "ambient"],
  ["ballydidean-ecowitt", "ecowitt"], ["netatmo-nearby", "netatmo"],
  ["tempest-126537", "tempest"], ["tempest-168853", "tempest"],
  ["tempest-201058", "tempest"], ["tempest-203055", "tempest"],
  ["tempest-225947", "tempest"], ["tempest-38270", "tempest"],
  ["tempest-64255", "tempest"],
];

// hash exact retained fixture bytes
function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

// sort every object key while preserving array order
function canonicalize(value) {
  // preserve ordered evidence arrays
  if (Array.isArray(value)) {
    return value.map(canonicalize);
  }

  // sort all closed object fields
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort()
      .map((key) => [key, canonicalize(value[key])]));
  }
  return value;
}

// encode one canonical value without record framing
function canonicalJsonValue(value) {
  return JSON.stringify(canonicalize(value));
}

// encode one canonical newline-framed record
function canonicalJson(value) {
  return `${canonicalJsonValue(value)}\n`;
}

// run one bounded offline package builder process
function run(executable, argv, cwd) {
  const result = spawnSync(executable, argv, {
    cwd, encoding: "utf8", maxBuffer: 1024 * 1024, timeout: 30_000,
  });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
}

// bind the fixture to the repository's exact migration history
async function migrationLedger(limit) {
  const root = join(repository, "packages/database/migrations");
  const names = (await readdir(root)).filter((name) => name.endsWith(".sql")).sort()
    .slice(0, limit);
  const checksums = await Promise.all(names.map(
    // hash each reviewed migration in ledger order
    async (name) => sha256(await readFile(join(root, name))),
  ));
  return {
    migration_checksums: checksums,
    migration_history_sha256: sha256(names.map(
      // serialize the live ledger like the export contract
      (name, index) => `${name}:${checksums[index]}`,
    ).join("\n")),
    migration_names: names,
  };
}

// emit two complete local dates of real hourly station gaps
async function buildForecast(root, forecastBuilder) {
  const manifest = {
    record_type: "manifest",
    payload: {
      aggregation_contract_sha256: "9c309ef5a00780167570746ad6c31b9128c266db50954fe4645287e1f2b31e64",
      contract_version: "forecast-training-export-manifest/v1",
      coordinate_manifest_sha256: "04bfd93a03c393e977c8767a9aca6fe2a4cba9c263cb46e6987fa733b666ba58",
      metric_eligibility_sha256: "53731954b347836a26500b05a195ca15cf26214c4d561fe482c5ff87ef56a82e",
      ...await migrationLedger(13),
      query_contract_sha256: "3b7926c47bbdb208ac2e305ee7798bfe4ea9590ce2863f556e752a71d1158e76",
      query_contract_version: "forecast-training-export-query/v2",
      row_schema_sha256: "2717b6c3c704a1b52c7748b59c37d635efd92d92efb9dc97ea4ddef97cd504fc",
      schema_migration: "0010_forecast_training_export.sql",
      site_key: "ballydidean",
      site_timezone: "America/Los_Angeles",
      source_lineage_sha256: "261a134589a12c1bbbd9a783343950317fd1fbc87e08383e60e805b7761566cc",
      spatial_weights_sha256: "8ed5ce70d33edd4a5166049d9938cbaaf800151b6a0b3345d3005419e9041c74",
      station_manifest_sha256: "a1f76440c056987bbb434d5315e4916f961deeb2951fe889d785943f559cdd49",
    },
    transaction: {
      created_at_utc: "2026-09-15T08:00:00.000000Z",
      from_local_date: fromLocalDate,
      idle_in_transaction_session_timeout: "30s",
      isolation_level: "repeatable read",
      lock_timeout: "5s",
      read_only: "on",
      statement_timeout: "15min",
      to_local_date: toLocalDate,
    },
  };
  const rows = [manifest];

  // retain forty-eight real hours and all eleven physical station gaps
  for (let hour = 0; hour < 48; hour += 1) {
    const instant = new Date(Date.parse("2026-09-13T07:00:00Z") + hour * 3_600_000)
      .toISOString().replace(".000Z", ".000000Z");

    // emit the complete physical-station catalog for this hour
    for (const [station, provider] of stationProviders) {
      rows.push({ record_type: "row", payload: {
        adapter_contracts: [], collision_count: 0, content_hashes: [],
        contract_epoch: "physical-station-hourly/v1", dataset: null,
        exclusion_reason_codes: ["station_coverage_insufficient"], ingestion_run_ids: [],
        physical_station_key: station, provider_family: provider, received_at: null,
        record_kind: "station_hour", reference_at: null, reference_kind: null,
        relative_humidity_percent: null, site_key: "ballydidean",
        source_config_fingerprints: [], source_keys: [], target_lead_hours: null,
        temperature_c: null, upstream_model: null, valid_at: instant,
        wind_direction_degrees: null, wind_gust_mps: null, wind_speed_mps: null,
      } });
    }
  }
  assert.equal(rows.length, 529);
  const input = join(root, "issued-forecast-transaction.jsonl");
  await writeFile(input, `${rows.map((row) => JSON.stringify(row)).join("\n")}\n`, {
    mode: 0o600,
  });
  const result = run(process.execPath, [
    forecastBuilder, "build", input, join(root, "forecast-issued"),
    fromLocalDate, toLocalDate,
  ], root);
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.trim();
}

// build one exact forecast provider capture for original model replay
function rainForecastCapture() {
  const runInitializedAt = "2026-09-14T00:00:00.000Z";
  const hourly = {
    cloud_cover: [], precipitation: [], relative_humidity_2m: [], surface_pressure: [],
    temperature_2m: [], time: [], wind_direction_10m: [], wind_speed_10m: [],
  };

  // retain the provider initialization plus forty-eight lead hours
  for (let lead = 0; lead <= 48; lead += 1) {
    hourly.time.push(new Date(Date.parse(runInitializedAt) + lead * 3_600_000)
      .toISOString().slice(0, 16));
    hourly.temperature_2m.push(12);
    hourly.relative_humidity_2m.push(80);
    hourly.cloud_cover.push(90);
    hourly.surface_pressure.push(1000);
    hourly.wind_speed_10m.push(4);
    hourly.wind_direction_10m.push(180);
    hourly.precipitation.push(0.5);
  }
  const body = Buffer.from(JSON.stringify({ hourly, utc_offset_seconds: 0 }));
  return {
    attempt: 1,
    body,
    bodySha256: sha256(body),
    claimId: "00000000-0000-4000-8000-000000000001",
    claimedAt: "2026-09-14T06:00:00.000Z",
    completedAt: "2026-09-14T06:01:00.000Z",
    kind: "forecast",
    rowCount: 48,
    runInitializedAt,
    slotKey: `forecast:${runInitializedAt}:1`,
    startedAt: "2026-09-14T06:00:30.000Z",
    stationId: null,
    windowEndExclusive: null,
    windowStart: null,
  };
}

// build one complete two-hour fixed-gauge provider capture
function rainStationCapture(station, index) {
  const startedAt = Date.parse("2026-09-14T08:00:00.000Z");
  const observations = [];

  // tile both target hours with exact one-minute intervals
  for (let minute = 1; minute <= 120; minute += 1) {
    observations.push([
      (startedAt + minute * 60_000) / 1000,
      0, 1, 2, 180, 3, 1000, 12, 80, 0, 0, 0, 0.01, 0, 0, 0, 2.7, 1,
      0, 0, 0, 0,
    ]);
  }
  const body = Buffer.from(JSON.stringify({
    device_id: station.deviceId,
    obs: observations,
    status: { status_code: 0 },
    type: "obs_st",
  }));
  const windowEndExclusive = "2026-09-14T10:00:01.000Z";
  return {
    attempt: null,
    body,
    bodySha256: sha256(body),
    claimId: `00000000-0000-4000-8000-${String(index + 2).padStart(12, "0")}`,
    claimedAt: "2026-09-14T09:59:00.000Z",
    completedAt: "2026-09-14T10:00:00.000Z",
    kind: "station",
    rowCount: 120,
    runInitializedAt: null,
    slotKey: `station:${String(station.locationId)}:${windowEndExclusive}`,
    startedAt: "2026-09-14T09:59:30.000Z",
    stationId: station.locationId,
    windowEndExclusive,
    windowStart: "2026-09-14T08:00:01.000Z",
  };
}

// project one capture into its exact claim and receipt export rows
function captureRows(capture) {
  const compressed = gzipSync(capture.body, { level: 9, mtime: 0 });
  const validAt = capture.runInitializedAt ?? capture.windowEndExclusive;
  const localDate = capture.kind === "forecast" ? "2026-09-13" : "2026-09-14";
  const referenceAt = capture.runInitializedAt;
  const sourceIdentity = `rain-capture:${capture.kind}:${capture.claimId}`;
  return [{
    compressed_body_base64: null,
    content_hash: policySha256,
    first_received_at: capture.claimedAt,
    last_received_at: capture.claimedAt,
    local_date: localDate,
    payload: {
      attempt: capture.attempt,
      claimedAt: capture.claimedAt,
      id: capture.claimId,
      kind: capture.kind,
      policy: RAIN_COLLECTION_POLICY,
      policySha256,
      release: "2026.09.13-2",
      runInitializedAt: capture.runInitializedAt,
      slotKey: capture.slotKey,
      stationId: capture.stationId,
      windowEndExclusive: capture.windowEndExclusive,
      windowStart: capture.windowStart,
    },
    record_kind: "rain_claim",
    record_revision_identity: `rain-capture-claim:${capture.claimId}`,
    reference_at: referenceAt,
    revision_count: 0,
    site_key: "ballydidean",
    source_identity: sourceIdentity,
    valid_at: validAt,
  }, {
    compressed_body_base64: compressed.toString("base64"),
    content_hash: capture.bodySha256,
    first_received_at: capture.completedAt,
    last_received_at: capture.completedAt,
    local_date: localDate,
    payload: {
      availableByDecision: capture.kind === "forecast" ? true : null,
      bodyBytes: capture.body.length,
      bodySha256: capture.bodySha256,
      claimId: capture.claimId,
      completedAt: capture.completedAt,
      compressedBytes: compressed.length,
      errorCode: null,
      httpStatus: 200,
      metadata: {},
      outcome: "valid",
      parserVersion: RAIN_COLLECTION_POLICY.contractVersion,
      recordedAt: capture.completedAt,
      rowCount: capture.rowCount,
      startedAt: capture.startedAt,
    },
    record_kind: "rain_receipt",
    record_revision_identity: `rain-capture-receipt:${capture.claimId}`,
    reference_at: referenceAt,
    revision_count: 0,
    site_key: "ballydidean",
    source_identity: sourceIdentity,
    valid_at: validAt,
  }];
}

// project the original model result into its database export row
function adjustmentRunRow(run) {
  return {
    compressed_body_base64: null,
    content_hash: run.inputSha256,
    first_received_at: run.firstReceivedAt,
    last_received_at: run.generatedAt,
    local_date: "2026-09-13",
    payload: run,
    record_kind: "rain_adjustment_run",
    record_revision_identity:
      `rain-adjustment-run:${run.runInitializedAt}:${run.modelSha256}`,
    reference_at: run.runInitializedAt,
    revision_count: 0,
    site_key: "ballydidean",
    source_identity: `rain-adjustment:${run.forecastClaimId}`,
    valid_at: run.runInitializedAt,
  };
}

// freeze three distinct single-row object and receipt pairs
async function buildEdgeSnapshot(root, run, forecastCapture) {
  const evidenceRoot = join(root, "issued-edge-evidence");
  const objects = join(evidenceRoot, "objects");
  const receipts = join(evidenceRoot, "receipts");
  await Promise.all([
    mkdir(objects, { mode: 0o700, recursive: true }),
    mkdir(receipts, { mode: 0o700, recursive: true }),
  ]);
  const entries = [];
  const watermarkPairs = [];
  const availabilitySpellings = [
    "2026-09-14T06:01:00.000000Z",
    "2026-09-14T06:01:00+00:00",
    "2026-09-14T06:01:00.000Z",
  ];

  // retain one independently committed edge pair for each issued hour
  for (const [index, hour] of run.hours.slice(0, 3).entries()) {
    const object = {
      bundleIdentities: { rain: { activeBundle: run.modelSha256 } },
      contractVersion: "forecast-adjustment-evidence-object/v1",
      rows: [{
        provenanceComplete: true,
        rainAdjustment: {
          bundleSha256: run.modelSha256,
          correctedPrecipitationMm: hour.correctedPrecipitationMm,
          rawBestMatchPrecipitationMm: null,
          reasonCode: hour.reasonCode,
          sourceForecast: {
            firstReceivedAt: forecastCapture.completedAt,
            modelLeadHours: hour.modelLeadHours,
            rawPrecipitationMm: hour.rawPrecipitationMm,
            runInitializedAt: run.runInitializedAt,
            validAt: hour.validAt,
          },
          state: hour.applied ? "active" : "raw_fallback",
        },
        record: {
          id: `rain-edge-${String(index)}`,
          revisionCount: 1,
          validAt: hour.validAt,
        },
        source: { sourceId: `issued-rain-${String(index)}` },
      }],
      settingsSha256: sha256("issued-rain-settings"),
      siteKey: "ballydidean",
      window: "days=1",
    };
    const objectPlaintext = Buffer.from(canonicalJsonValue(object));
    const objectSha256 = sha256(objectPlaintext);
    const edgeReceiptIdentitySha256 = sha256(canonicalJsonValue({
      bundleIdentities: object.bundleIdentities,
      rows: object.rows.map(
        // retain only stable record and source identity
        (row) => ({ record: row.record, source: row.source }),
      ),
      settingsSha256: object.settingsSha256,
      siteKey: object.siteKey,
      window: object.window,
    }));
    const objectPath = join(objects, `sha256-${objectSha256}.json.gz`);
    const receiptPath = join(receipts, `sha256-${edgeReceiptIdentitySha256}.json`);
    const firstEdgeCommittedAt = index === 1
      ? "2026-09-14T10:30:00.000Z"
      : new Date(Date.parse(hour.validAt) - 30 * 60_000).toISOString();
    const receipt = {
      availability: {
        rowTimestampIndexes: [0],
        timestamps: [availabilitySpellings[index]],
      },
      contractVersion: "forecast-adjustment-edge-receipt/v1",
      edgeReceiptIdentitySha256,
      firstEdgeCommittedAt,
      objectSha256,
      siteKey: "ballydidean",
      window: "days=1",
    };
    await Promise.all([
      writeFile(objectPath, gzipSync(objectPlaintext, { level: 9, mtime: 0 }), {
        mode: 0o600,
      }),
      writeFile(receiptPath, canonicalJson(receipt), { mode: 0o600 }),
    ]);
    entries.push({ edgeReceiptIdentitySha256, objectPath, objectSha256, receiptPath });
    watermarkPairs.push({ edgeReceiptIdentitySha256, objectSha256 });
  }
  const snapshotPath = join(root, "issued-edge-snapshot.json");
  await writeFile(snapshotPath, canonicalJson({
    contractVersion: "forecast-adjustment-evidence-snapshot/v1",
    entries,
    frozenAt: "2026-09-14T12:00:00.000Z",
    watermarkSha256: sha256(canonicalJsonValue(watermarkPairs.sort(
      // match the package manifest's receipt-path ordering
      (left, right) => left.edgeReceiptIdentitySha256.localeCompare(
        right.edgeReceiptIdentitySha256, "en",
      ),
    ))),
  }), { mode: 0o600 });
  return { availabilitySpellings, snapshotPath };
}

// build the production adjustment package from nine original-shaped rows
async function buildAdjustment(root, captures, run, snapshotPath) {
  const rows = captures.flatMap(captureRows);
  rows.push(adjustmentRunRow(run));
  assert.equal(rows.length, 9);
  const manifest = {
    record_type: "manifest",
    payload: {
      contract_version: "adjustment-evaluation-export-manifest/v1",
      ...await migrationLedger(),
      query_contract_sha256: "c860039c72818a9b813ed9f9d93f5d8e115f4144e99d698734e9159ca3457bd4",
      query_contract_version: "adjustment-evaluation-export-query/v1",
      row_schema_sha256: "c21782034130d003e4af48fada4c8f6545f6f1c4dff550f92d0523c7d96d20e2",
      schema_migration: "0017_adjustment_evaluation_export.sql",
      site_key: "ballydidean",
      site_timezone: "America/Los_Angeles",
    },
    transaction: {
      created_at_utc: "2026-09-15T08:00:00.000000Z",
      from_local_date: fromLocalDate,
      idle_in_transaction_session_timeout: "30s",
      isolation_level: "repeatable read",
      lock_timeout: "5s",
      read_only: "on",
      statement_timeout: "5min",
      to_local_date: toLocalDate,
    },
  };
  await buildAdjustmentEvaluationPackage({
    edgeSnapshotPath: snapshotPath,
    fromLocalDate,
    input: Readable.from([
      canonicalJson(manifest),
      ...rows.map(
        // frame every database row under the production envelope
        (row) => canonicalJson({ payload: row, record_type: "row" }),
      ),
    ]),
    packageRoot: join(root, "adjustment-issued"),
    toLocalDate,
  });
  return rows.length;
}

// build one verified nonempty package pair through both production builders
export async function buildNonemptyRainFixture(root, forecastBuilder) {
  const forecastManifestSha256 = await buildForecast(root, forecastBuilder);
  const forecastCapture = rainForecastCapture();
  const run = createRainAdjustmentRun(
    [forecastCapture],
    "2026-09-14T08:05:00.000Z",
  );
  assert.notEqual(run, null);
  const stationCaptures = RAIN_COLLECTION_STATIONS.slice(0, 3)
    .map(rainStationCapture);
  const captures = [forecastCapture, ...stationCaptures];
  assert.equal(captures.length, 4);
  const { availabilitySpellings, snapshotPath } = await buildEdgeSnapshot(
    root, run, forecastCapture,
  );
  const adjustmentRows = await buildAdjustment(root, captures, run, snapshotPath);
  return {
    adjustmentRows,
    availabilitySpellings,
    captureCount: captures.length,
    edgePairs: 3,
    forecastManifestSha256,
    forecastRows: 528,
    modelSha256: run.modelSha256,
    runHours: run.hours.length,
  };
}
