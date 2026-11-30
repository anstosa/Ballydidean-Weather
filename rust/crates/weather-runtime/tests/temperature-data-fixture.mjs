// Production-builder fixtures for the file-only temperature data command.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { Readable } from "node:stream";

import { FORECAST_OBSERVATION_SOURCE_LINEAGES } from "@weather/domain";

import { buildAdjustmentEvaluationPackage } from
  "../../../../deploy/scripts/adjustment-evaluation-package.mjs";

const repository = resolve(import.meta.dirname, "../../../..");
const forecastBuilder = join(repository, "deploy/scripts/forecast-training-package.mjs");
const stationProviders = [
  ["ambient-maxweather", "ambient"], ["ambient-merlin", "ambient"],
  ["ballydidean-ecowitt", "ecowitt"], ["netatmo-nearby", "netatmo"],
  ["tempest-126537", "tempest"], ["tempest-168853", "tempest"],
  ["tempest-201058", "tempest"], ["tempest-203055", "tempest"],
  ["tempest-225947", "tempest"], ["tempest-38270", "tempest"],
  ["tempest-64255", "tempest"],
];
const targetValues = new Map([
  ["ambient-merlin", 10], ["tempest-38270", 12], ["tempest-64255", 11],
]);

// hash exact retained fixture bytes
function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

// encode one stable newline-framed record
function record(value) {
  return `${JSON.stringify(value)}\n`;
}

// run one bounded offline package builder
function run(executable, argv, cwd) {
  const result = spawnSync(executable, argv, {
    cwd, encoding: "utf8", maxBuffer: 1024 * 1024, timeout: 30_000,
  });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
}

// bind the fixture to the repository migration ledger
async function migrationLedger(limit) {
  const root = join(repository, "packages/database/migrations");
  const names = (await readdir(root)).filter((name) => name.endsWith(".sql")).sort()
    .slice(0, limit);
  const checksums = await Promise.all(names.map(
    // hash each migration in ledger order
    async (name) => sha256(await readFile(join(root, name))),
  ));
  return {
    migration_checksums: checksums,
    migration_history_sha256: sha256(names.map(
      // serialize the live ledger identity
      (name, index) => `${name}:${checksums[index]}`,
    ).join("\n")),
    migration_names: names,
  };
}

// resolve the one admitted source lineage for a populated station row
function sourceLineage(station) {
  const lineage = FORECAST_OBSERVATION_SOURCE_LINEAGES.find(
    // choose the active lineage for the selected station
    (candidate) => candidate.physicalStationKey === station &&
      candidate.acceptedEndExclusive === null,
  );
  assert.ok(lineage, `missing active lineage for ${station}`);
  return lineage;
}

// build one complete verified forecast cohort with one regional temperature target
async function buildForecast(root, name, date, validAt, suffix) {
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
      site_key: "ballydidean", site_timezone: "America/Los_Angeles",
      source_lineage_sha256: "261a134589a12c1bbbd9a783343950317fd1fbc87e08383e60e805b7761566cc",
      spatial_weights_sha256: "8ed5ce70d33edd4a5166049d9938cbaaf800151b6a0b3345d3005419e9041c74",
      station_manifest_sha256: "a1f76440c056987bbb434d5315e4916f961deeb2951fe889d785943f559cdd49",
    },
    transaction: {
      created_at_utc: `${date}T23:00:00.000000Z`, from_local_date: date,
      idle_in_transaction_session_timeout: "30s", isolation_level: "repeatable read",
      lock_timeout: "5s", read_only: "on", statement_timeout: "15min",
      to_local_date: date,
    },
  };
  const rows = [manifest];
  const start = Date.parse(`${date}T07:00:00.000Z`);

  // retain every hour and all eleven physical station identities
  for (let hour = 0; hour < 24; hour += 1) {
    const instant = new Date(start + hour * 3_600_000).toISOString()
      .replace(".000Z", ".000000Z");

    // populate only the three admitted regional target stations
    for (const [station, provider] of stationProviders) {
      const value = instant === validAt ? targetValues.get(station) : undefined;
      const lineage = value === undefined ? null : sourceLineage(station);
      rows.push({ record_type: "row", payload: {
        adapter_contracts: lineage === null ? [] : [lineage.adapterContract],
        collision_count: 0,
        content_hashes: lineage === null ? [] : [sha256(`${suffix}:${station}`)],
        contract_epoch: "physical-station-hourly/v1", dataset: null,
        exclusion_reason_codes: lineage === null ? ["station_coverage_insufficient"] : [],
        ingestion_run_ids: lineage === null ? [] : [String(1000 + hour)],
        physical_station_key: station, provider_family: provider,
        received_at: lineage === null ? null : new Date(Date.parse(validAt) + 3_600_000)
          .toISOString().replace(".000Z", ".000000Z"),
        record_kind: "station_hour", reference_at: null, reference_kind: null,
        relative_humidity_percent: lineage === null ? null : 80,
        site_key: "ballydidean",
        source_config_fingerprints: lineage === null ? [] : [lineage.checkedFingerprint],
        source_keys: lineage === null ? [] : [lineage.sourceKey], target_lead_hours: null,
        temperature_c: value ?? null, upstream_model: null, valid_at: instant,
        wind_direction_degrees: null, wind_gust_mps: null, wind_speed_mps: null,
      } });
    }
  }
  assert.equal(rows.length, 265);
  const input = join(root, `${name}-forecast-transaction.jsonl`);
  await writeFile(input, `${rows.map(JSON.stringify).join("\n")}\n`, { mode: 0o600 });
  const result = run(process.execPath, [
    forecastBuilder, "build", input, join(root, `forecast-${name}`), date, date,
  ], root);
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.trim();
}

// wrap one database-shaped adjustment record
function adjustmentRow(kind, identity, validAt, receivedAt, payload) {
  return {
    compressed_body_base64: null, content_hash: sha256(identity),
    first_received_at: receivedAt, last_received_at: receivedAt,
    local_date: validAt.slice(0, 10), payload, record_kind: kind,
    record_revision_identity: identity, reference_at: null, revision_count: 0,
    site_key: "ballydidean", source_identity: `temperature:${identity}`,
    valid_at: validAt,
  };
}

// build one verified adjustment cohort with run, hour and revision evidence
async function buildAdjustment(
  root, name, date, validAt, suffix, omitRun, unicodeRevision, additionalAsciiRevision,
) {
  const runInitializedAt = `${date}T06:00:00.000Z`;
  const receivedAt = `${date}T06:05:00.000Z`;
  const hash = sha256(`temperature:${suffix}`);
  const runId = `run-${suffix}`;
  const rows = [];

  // retain the run unless constructing the closed missing-run failure
  if (!omitRun) {
    rows.push(adjustmentRow("temperature_run", `temperature-run:${suffix}`,
      runInitializedAt, receivedAt, {
        adapterVersion: "ecmwf-temperature/v1", contentHash: hash,
        firstReceivedAt: receivedAt, id: runId, lastReceivedAt: receivedAt,
        modelCycle: "06z", providerResponseSha256: hash, recentErrorState: null,
        recentErrorStateSha256: null, revisionCount: 0, runInitializedAt,
        stateReason: null, stateStatus: "ready", upstreamModel: "ecmwf_ifs025",
      }));
  }
  rows.push(adjustmentRow("temperature_hour", `temperature-hour:${suffix}`,
    validAt, receivedAt, {
      contentHash: hash, modelLeadHours: 7, rawRelativeHumidityPercent: 80,
      rawTemperatureC: 9, rawWindSpeedMps: 2, runId, validAt,
    }));
  const lineage = sourceLineage("ambient-merlin");
  rows.push(adjustmentRow("target_revision_diagnostic", `target-revision:${suffix}`,
    validAt, `${date}T14:00:00.000Z`, {
      adapterContract: lineage.adapterContract,
      contributorContentHashesSha256: sha256(`contributor:${suffix}`),
      contributorRevisionSha256: sha256(`revision:${suffix}`),
      firstReceivedAt: receivedAt, maxRevisionCount: 1,
      maxSourceReceiptAt: `${date}T14:00:00.000Z`,
      physicalStationKey: "ambient-merlin", providerKey: "ambient",
      recordCount: 1, revisedRecordCount: 1,
      sourceConfigFingerprint: lineage.checkedFingerprint,
      sourceId: unicodeRevision ? `ambient-merlin:é:${suffix}` : `ambient-merlin:${suffix}`,
      sourceKey: lineage.sourceKey,
      sourceKeys: [lineage.sourceKey], validAt,
    }));
  // add a second matched revision only for the unsupported collation fixture
  if (additionalAsciiRevision) {
    rows.push(adjustmentRow("target_revision_diagnostic", `target-revision-ascii:${suffix}`,
      validAt, `${date}T14:01:00.000Z`, {
        adapterContract: lineage.adapterContract,
        contributorContentHashesSha256: sha256(`contributor-ascii:${suffix}`),
        contributorRevisionSha256: sha256(`revision-ascii:${suffix}`),
        firstReceivedAt: receivedAt, maxRevisionCount: 2,
        maxSourceReceiptAt: `${date}T14:01:00.000Z`,
        physicalStationKey: "ambient-merlin", providerKey: "ambient",
        recordCount: 1, revisedRecordCount: 1,
        sourceConfigFingerprint: lineage.checkedFingerprint,
        sourceId: `ambient-merlin:ascii:${suffix}`, sourceKey: lineage.sourceKey,
        sourceKeys: [lineage.sourceKey], validAt,
      }));
  }
  const snapshot = join(root, `${name}-edge-snapshot.json`);
  await writeFile(snapshot, record({
    contractVersion: "forecast-adjustment-evidence-snapshot/v1", entries: [],
    frozenAt: `${date}T15:00:00.000Z`, watermarkSha256: sha256("[]"),
  }), { mode: 0o600 });
  const manifest = {
    record_type: "manifest",
    payload: {
      contract_version: "adjustment-evaluation-export-manifest/v1",
      ...await migrationLedger(),
      query_contract_sha256: "c860039c72818a9b813ed9f9d93f5d8e115f4144e99d698734e9159ca3457bd4",
      query_contract_version: "adjustment-evaluation-export-query/v1",
      row_schema_sha256: "c21782034130d003e4af48fada4c8f6545f6f1c4dff550f92d0523c7d96d20e2",
      schema_migration: "0017_adjustment_evaluation_export.sql",
      site_key: "ballydidean", site_timezone: "America/Los_Angeles",
    },
    transaction: {
      created_at_utc: `${date}T23:00:00.000000Z`, from_local_date: date,
      idle_in_transaction_session_timeout: "30s", isolation_level: "repeatable read",
      lock_timeout: "5s", read_only: "on", statement_timeout: "5min", to_local_date: date,
    },
  };
  await buildAdjustmentEvaluationPackage({
    edgeSnapshotPath: snapshot, fromLocalDate: date,
    input: Readable.from([record(manifest), ...rows.map(
      // frame every database row under its production envelope
      (row) => record({ payload: row, record_type: "row" }),
    )]),
    packageRoot: join(root, `adjustment-${name}`), toLocalDate: date,
  });
  return rows.length;
}

// build one production-verified pair for the process differential
export async function buildTemperatureDataPair(root, {
  additionalAsciiRevision = false, date, name, omitRun = false, suffix,
  unicodeRevision = false, validAt,
}) {
  const forecastManifestSha256 = await buildForecast(root, name, date, validAt, suffix);
  const adjustmentRows = await buildAdjustment(
    root, name, date, validAt, suffix, omitRun, unicodeRevision,
    additionalAsciiRevision,
  );
  return { adjustmentRows, forecastManifestSha256 };
}
