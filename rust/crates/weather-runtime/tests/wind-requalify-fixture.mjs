// Production-builder fixtures for the file-only wind requalification command.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { Readable } from "node:stream";
import { gzipSync } from "node:zlib";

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
  ["ambient-merlin", 4], ["tempest-38270", 6], ["tempest-64255", 5],
]);
const served = {
  adapterVersion: "forecast-daily/v4",
  contractEpoch:
    "legacy-v4/9d26d9c46dcaacc422c28e854327b11cd710625e092110786010f0687a100d83",
  sourceConfigFingerprint:
    "ceb83ac4ba3ddc421a31043794ad450a859ecc31643506f93f64a28feb15e5b4",
  sourceKey: "open-meteo-forecast-v4",
};

// hash exact fixture bytes
function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

// sort closed object keys
function canonicalize(value) {
  // preserve array order
  if (Array.isArray(value)) {
    return value.map(canonicalize);
  }
  // sort object keys
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort()
      .map((key) => [key, canonicalize(value[key])]));
  }
  return value;
}

// encode canonical object bytes
function canonicalJsonValue(value) {
  return JSON.stringify(canonicalize(value));
}

// encode one framed document
function canonicalJson(value) {
  return `${canonicalJsonValue(value)}\n`;
}

// run one bounded builder
function run(executable, argv, cwd) {
  const result = spawnSync(executable, argv, {
    cwd, encoding: "utf8", maxBuffer: 2 * 1024 * 1024, timeout: 30_000,
  });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
}

// bind the repository ledger
async function migrationLedger(limit) {
  const root = join(repository, "packages/database/migrations");
  const names = (await readdir(root)).filter((name) => name.endsWith(".sql")).sort()
    .slice(0, limit);
  const checksums = await Promise.all(names.map(
    // hash each migration once
    async (name) => sha256(await readFile(join(root, name))),
  ));
  return {
    migration_checksums: checksums,
    migration_history_sha256: sha256(names.map(
      // preserve ledger order
      (name, index) => `${name}:${checksums[index]}`,
    ).join("\n")),
    migration_names: names,
  };
}

// select one current lineage
function sourceLineage(station) {
  const lineage = FORECAST_OBSERVATION_SOURCE_LINEAGES.find(
    // use the active interval
    (candidate) => candidate.physicalStationKey === station &&
      candidate.acceptedEndExclusive === null,
  );
  assert.ok(lineage, `missing active lineage for ${station}`);
  return lineage;
}

// build one physical station row
function stationRow(station, provider, validAt, value, suffix, hour) {
  const lineage = value === undefined ? null : sourceLineage(station);
  return {
    adapter_contracts: lineage === null ? [] : [lineage.adapterContract],
    collision_count: 0,
    content_hashes: lineage === null ? [] : [sha256(`${suffix}:${station}`)],
    contract_epoch: "physical-station-hourly/v1", dataset: null,
    exclusion_reason_codes: lineage === null ? ["station_coverage_insufficient"] : [],
    ingestion_run_ids: lineage === null ? [] : [String(4000 + hour)],
    physical_station_key: station, provider_family: provider,
    received_at: lineage === null ? null : new Date(Date.parse(validAt) + 3_600_000)
      .toISOString().replace(".000Z", ".000000Z"),
    record_kind: "station_hour", reference_at: null, reference_kind: null,
    relative_humidity_percent: lineage === null ? null : 75,
    site_key: "ballydidean",
    source_config_fingerprints: lineage === null ? [] : [lineage.checkedFingerprint],
    source_keys: lineage === null ? [] : [lineage.sourceKey], target_lead_hours: null,
    temperature_c: lineage === null ? null : 10,
    upstream_model: null, valid_at: validAt, wind_direction_degrees: null,
    wind_gust_mps: value === undefined ? null : value + 2,
    wind_speed_mps: value ?? null,
  };
}

// build one admitted live-v4 row
function rawForecastRow(validAt, suffix) {
  return {
    adapter_contracts: [served.adapterVersion], collision_count: 0,
    content_hashes: [sha256(`raw:${suffix}`)], contract_epoch: served.contractEpoch,
    dataset: "forecast", exclusion_reason_codes: [], ingestion_run_ids: ["9007199254740993"],
    physical_station_key: null, provider_family: null,
    received_at: new Date(Date.parse(validAt) - 30 * 60_000).toISOString()
      .replace(".000Z", ".000000Z"),
    record_kind: "legacy_v4_retrieval_snapshot",
    reference_at: new Date(Date.parse(validAt) - 3_600_000).toISOString()
      .replace(".000Z", ".000000Z"),
    reference_kind: "retrieval_snapshot", relative_humidity_percent: 70,
    site_key: "ballydidean", source_config_fingerprints: [served.sourceConfigFingerprint],
    source_keys: [served.sourceKey], target_lead_hours: 1, temperature_c: 10,
    upstream_model: "best_match", valid_at: validAt, wind_direction_degrees: 180,
    wind_gust_mps: 8, wind_speed_mps: 5,
  };
}

// build one verified forecast package
async function buildForecast(root, name, date, validAt, suffix, populated) {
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
      lock_timeout: "5s", read_only: "on", statement_timeout: "15min", to_local_date: date,
    },
  };
  const rows = [manifest];
  const start = Date.parse(`${date}T07:00:00.000Z`);
  // emit the complete station grid
  for (let hour = 0; hour < 24; hour += 1) {
    const instant = new Date(start + hour * 3_600_000).toISOString()
      .replace(".000Z", ".000000Z");
    // preserve the fixed station order
    for (const [station, provider] of stationProviders) {
      const value = populated && instant === validAt ? targetValues.get(station) : undefined;
      rows.push({ record_type: "row", payload: stationRow(
        station, provider, instant, value, suffix, hour,
      ) });
    }
  }
  // add the actual served forecast only to the populated pair
  if (populated) {
    rows.push({ record_type: "row", payload: rawForecastRow(validAt, suffix) });
  }
  const input = join(root, `${name}-forecast-transaction.jsonl`);
  await writeFile(input, `${rows.map(JSON.stringify).join("\n")}\n`, { mode: 0o600 });
  const result = run(process.execPath, [
    forecastBuilder, "build", input, join(root, `forecast-${name}`), date, date,
  ], root);
  assert.equal(result.status, 0, result.stderr);
  return { manifestSha256: result.stdout.trim(), rowCount: rows.length - 1 };
}

// build one bounded edge snapshot
async function buildEdgeSnapshot(root, name, date, validAt, issued) {
  // retain an empty snapshot for the explicit gap population
  if (!issued) {
    const path = join(root, `${name}-edge-snapshot.json`);
    await writeFile(path, canonicalJson({
      contractVersion: "forecast-adjustment-evidence-snapshot/v1", entries: [],
      frozenAt: `${date}T23:30:00.000Z`, watermarkSha256: sha256("[]"),
    }), { mode: 0o600 });
    return path;
  }
  const evidenceRoot = join(root, `${name}-edge-evidence`);
  const objects = join(evidenceRoot, "objects");
  const receipts = join(evidenceRoot, "receipts");
  await Promise.all([
    mkdir(objects, { mode: 0o700, recursive: true }),
    mkdir(receipts, { mode: 0o700, recursive: true }),
  ]);
  const bundleIdentities = { wind: { activeBundle:
    "51f8efd63bef678a7f02d11bdab91405ec48f19808f64d3fe8354036c9b302a2" } };
  const settingsSha256 = sha256("issued-wind-settings");
  const row = {
    provenanceComplete: true,
    raw: { windGustMps: 8, windSpeedMps: 5 },
    record: {
      id: `issued-wind-${name}`,
      productRunAt: new Date(Date.parse(validAt) - 3_600_000).toISOString(),
      revisionCount: 1, validAt: new Date(validAt).toISOString(),
    },
    source: { sourceId: `issued-wind-${name}` },
    windAdjustment: {
      adjustedMetrics: { windGustMps: 7.5, windSpeedMps: 4.5 },
      appliedMetrics: ["windGustMps", "windSpeedMps"],
      leadBand: "001-024", state: "active",
    },
  };
  const object = {
    bundleIdentities, contractVersion: "forecast-adjustment-evidence-object/v1",
    rows: [row], settingsSha256, siteKey: "ballydidean", window: "days=1",
  };
  const objectPlaintext = Buffer.from(canonicalJsonValue(object));
  const objectSha256 = sha256(objectPlaintext);
  const edgeReceiptIdentitySha256 = sha256(canonicalJsonValue({
    bundleIdentities, rows: [{ record: row.record, source: row.source }],
    settingsSha256, siteKey: "ballydidean", window: "days=1",
  }));
  const objectPath = join(objects, `sha256-${objectSha256}.json.gz`);
  const receiptPath = join(receipts, `sha256-${edgeReceiptIdentitySha256}.json`);
  const receipt = {
    availability: {
      rowTimestampIndexes: [0],
      timestamps: [new Date(Date.parse(validAt) - 2 * 3_600_000).toISOString()],
    },
    contractVersion: "forecast-adjustment-edge-receipt/v1", edgeReceiptIdentitySha256,
    firstEdgeCommittedAt: new Date(Date.parse(validAt) - 30 * 60_000).toISOString(),
    objectSha256, siteKey: "ballydidean", window: "days=1",
  };
  await Promise.all([
    writeFile(objectPath, gzipSync(objectPlaintext, { level: 9, mtime: 0 }), { mode: 0o600 }),
    writeFile(receiptPath, canonicalJson(receipt), { mode: 0o600 }),
  ]);
  const path = join(root, `${name}-edge-snapshot.json`);
  await writeFile(path, canonicalJson({
    contractVersion: "forecast-adjustment-evidence-snapshot/v1",
    entries: [{ edgeReceiptIdentitySha256, objectPath, objectSha256, receiptPath }],
    frozenAt: `${date}T23:30:00.000Z`,
    watermarkSha256: sha256(canonicalJsonValue([{ edgeReceiptIdentitySha256, objectSha256 }])),
  }), { mode: 0o600 });
  return path;
}

// build one verified adjustment package
async function buildAdjustment(root, name, date, validAt, issued) {
  const snapshot = await buildEdgeSnapshot(root, name, date, validAt, issued);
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
    input: Readable.from([`${JSON.stringify(manifest)}\n`]),
    packageRoot: join(root, `adjustment-${name}`), toLocalDate: date,
  });
}

// build one production-verified pair
export async function buildWindRequalifyPair(root, {
  date, issued = false, name, populated = false, suffix, validAt,
}) {
  const forecast = await buildForecast(root, name, date, validAt, suffix, populated);
  await buildAdjustment(root, name, date, validAt, issued);
  return forecast;
}
