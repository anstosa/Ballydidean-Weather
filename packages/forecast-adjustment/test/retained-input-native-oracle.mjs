import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import {
  lstat,
  mkdir,
  realpath,
  rename,
  rm,
  writeFile,
} from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { gzipSync } from "node:zlib";

import {
  FORECAST_OBSERVATION_SOURCE_LINEAGES,
  FORECAST_OBSERVATION_STATIONS,
} from "@weather/domain";

import {
  addLocalCalendarDays,
  canonicalJsonBytes,
  createDefaultRetainedForecastAdjustmentEngine,
  evaluateRetainedForecastAdjustmentSnapshot,
} from "../dist/index.js";
import { createShortSnapshot } from "./snapshot-evaluate-fixtures.mjs";

const rawScratch = process.argv[2];

// require exactly one canonical caller-owned scratch directory
if (process.argv.length !== 3 || rawScratch === undefined) {
  throw new Error("retained input oracle requires one scratch root");
}
const scratch = resolve(rawScratch);
const scratchMetadata = await lstat(scratch);

// refuse aliases and nondirectories before creating either fixture
if (
  rawScratch !== scratch ||
  (await realpath(scratch)) !== scratch ||
  scratchMetadata.isSymbolicLink() ||
  !scratchMetadata.isDirectory()
) {
  throw new Error("retained input oracle scratch root must be canonical");
}

// hash exact fixture bytes
function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

// create one exact populated physical station row
function stationRow(validAt) {
  const stationKey = "ballydidean-ecowitt";
  const station = FORECAST_OBSERVATION_STATIONS.find(
    (candidate) => candidate.key === stationKey,
  );
  const lineage = FORECAST_OBSERVATION_SOURCE_LINEAGES.find(
    (candidate) =>
      candidate.physicalStationKey === stationKey &&
      (candidate.acceptedStartInclusive === null ||
        validAt >= candidate.acceptedStartInclusive) &&
      (candidate.acceptedEndExclusive === null ||
        validAt < candidate.acceptedEndExclusive),
  );

  // bind the same frozen physical identity used by retained fitting
  if (station === undefined || lineage === undefined) {
    throw new Error("retained station fixture identity is unavailable");
  }
  return {
    adapter_contracts: [lineage.adapterContract],
    collision_count: 0,
    content_hashes: [sha256(`station:${validAt}`)],
    contract_epoch: "physical-station-hourly/v1",
    dataset: null,
    exclusion_reason_codes: [],
    ingestion_run_ids: ["1"],
    physical_station_key: stationKey,
    provider_family: station.providerFamily,
    received_at: null,
    record_kind: "station_hour",
    reference_at: null,
    reference_kind: null,
    relative_humidity_percent: null,
    site_key: "ballydidean",
    source_config_fingerprints: [lineage.checkedFingerprint],
    source_keys: [lineage.sourceKey],
    target_lead_hours: null,
    temperature_c: 12,
    upstream_model: null,
    valid_at: validAt,
    wind_direction_degrees: null,
    wind_gust_mps: null,
    wind_speed_mps: null,
  };
}

// create one exact served legacy forecast row
function forecastRow(validAt) {
  return {
    adapter_contracts: ["forecast-daily/v4"],
    collision_count: 0,
    content_hashes: [sha256(`forecast:${validAt}`)],
    contract_epoch:
      "legacy-v4/9d26d9c46dcaacc422c28e854327b11cd710625e092110786010f0687a100d83",
    dataset: "forecast",
    exclusion_reason_codes: [],
    ingestion_run_ids: ["1"],
    physical_station_key: null,
    provider_family: null,
    received_at: validAt,
    record_kind: "legacy_v4_retrieval_snapshot",
    reference_at: new Date(Date.parse(validAt) - 23.5 * 3_600_000).toISOString(),
    reference_kind: "retrieval_snapshot",
    relative_humidity_percent: null,
    site_key: "ballydidean",
    source_config_fingerprints: [
      "ceb83ac4ba3ddc421a31043794ad450a859ecc31643506f93f64a28feb15e5b4",
    ],
    source_keys: ["open-meteo-forecast-v4"],
    target_lead_hours: 24,
    temperature_c: 10,
    upstream_model: "best_match",
    valid_at: validAt,
    wind_direction_degrees: null,
    wind_gust_mps: null,
    wind_speed_mps: null,
  };
}

// create one exact fixed-lead row outside the default served cohort
function fixedLeadRow(validAt) {
  return {
    adapter_contracts: ["previous-runs-hourly/v1"],
    collision_count: 0,
    content_hashes: [sha256(`fixed-lead:${validAt}`)],
    contract_epoch: "open-meteo-previous-runs-best-match/2026-09",
    dataset: "previous_runs",
    exclusion_reason_codes: [],
    ingestion_run_ids: ["1"],
    physical_station_key: null,
    provider_family: null,
    received_at: validAt,
    record_kind: "fixed_lead_anchor",
    reference_at: null,
    reference_kind: "fixed_lead_anchor",
    relative_humidity_percent: null,
    site_key: "ballydidean",
    source_config_fingerprints: [
      "3a311d67d08aa3f9dedc2dbb8382d4cf11f945439d50c328a93874fc0a44538e",
    ],
    source_keys: ["open-meteo-previous-runs-v1"],
    target_lead_hours: 24,
    temperature_c: 11,
    upstream_model: "best_match",
    valid_at: validAt,
    wind_direction_degrees: null,
    wind_gust_mps: null,
    wind_speed_mps: null,
  };
}

// add one real compressed member and its exact manifest metadata
function addMember(members, memberBytes, input) {
  const plaintext = Buffer.from(
    input.rows.map((row) => JSON.stringify(row)).join("\n") + "\n",
  );
  const compressed = gzipSync(plaintext, { mtime: 0 });
  const instants = input.rows.map((row) => row.valid_at).sort();
  memberBytes.set(input.path, compressed);
  members.push({
    localDate: input.localDate,
    maxValidAt: instants.at(-1),
    minValidAt: instants[0],
    path: input.path,
    plaintextBytes: plaintext.byteLength,
    recordKind: input.recordKind,
    rowCount: input.rows.length,
    sha256: sha256(compressed),
    sizeBytes: compressed.byteLength,
    stationKey: input.stationKey,
  });
}

// add one valid post-training witness that must never be opened
function addMissingWitness(members, localDate, label) {
  const path = `members/${localDate}/station-hour/missing-${label}.jsonl.gz`;
  members.push({
    localDate,
    maxValidAt: `${localDate}T20:00:00.000Z`,
    minValidAt: `${localDate}T20:00:00.000Z`,
    path,
    plaintextBytes: 1,
    recordKind: "station-hour",
    rowCount: 1,
    sha256: sha256(`missing:${label}`),
    sizeBytes: 1,
    stationKey: "ballydidean-ecowitt",
  });
  return path;
}

// create the shared fixed-boundary retained manifest
function retainedManifest(d0, d401, members) {
  return {
    aggregationContractSha256:
      "9c309ef5a00780167570746ad6c31b9128c266db50954fe4645287e1f2b31e64",
    contractVersion: "forecast-training-export-package/v1",
    coordinateManifestSha256:
      "04bfd93a03c393e977c8767a9aca6fe2a4cba9c263cb46e6987fa733b666ba58",
    createdAtUtc: "2026-10-08T00:00:00.000Z",
    databaseManifest: {
      migration_checksums: ["a".repeat(64)],
      migration_names: ["0010_forecast_training_export.sql"],
      query_contract_version: "forecast-training-export-query/v2",
      schema_migration: "0010_forecast_training_export.sql",
    },
    fromLocalDate: d0,
    limits: {
      conservativeExportRowFormula: "450 * ((24 * 264) + (11 * 24) + 168)",
      conservativeExportRows: 3_045_600,
      exportRowHeadroom: 954_400,
      maxDays: 450,
      maxRows: 4_000_000,
      rowCountMeaning: "export_rows_not_training_events",
    },
    members,
    metricEligibilitySha256:
      "53731954b347836a26500b05a195ca15cf26214c4d561fe482c5ff87ef56a82e",
    migrationHistorySha256: "b".repeat(64),
    observedSourceIdentities: [],
    queryContractSha256:
      "3b7926c47bbdb208ac2e305ee7798bfe4ea9590ce2863f556e752a71d1158e76",
    queryContractVersion: "forecast-training-export-query/v2",
    rowSchemaSha256:
      "2717b6c3c704a1b52c7748b59c37d635efd92d92efb9dc97ea4ddef97cd504fc",
    siteKey: "ballydidean",
    siteTimezone: "America/Los_Angeles",
    sourceIdentities: [],
    sourceLineageSha256:
      "261a134589a12c1bbbd9a783343950317fd1fbc87e08383e60e805b7761566cc",
    spatialWeightsSha256:
      "8ed5ce70d33edd4a5166049d9938cbaaf800151b6a0b3345d3005419e9041c74",
    stationMetricCoverage: FORECAST_OBSERVATION_STATIONS.map((station) => ({
      eligibleMetricNonNullLocalDates: {
        relative_humidity_percent: 0,
        temperature_c: station.key === "ballydidean-ecowitt" ? 330 : 0,
        wind_direction_degrees: 0,
        wind_gust_mps: 0,
        wind_speed_mps: 0,
      },
      stationKey: station.key,
    })),
    stationManifestSha256:
      "a1f76440c056987bbb434d5315e4916f961deeb2951fe889d785943f559cdd49",
    toLocalDate: d401,
    totalRowCount: members.reduce(
      // account for both real and manifest-only witness members
      (sum, member) => sum + member.rowCount,
      0,
    ),
    transaction: {
      idleInTransactionSessionTimeout: "30s",
      isolationLevel: "repeatable read",
      lockTimeout: "5s",
      readOnly: "on",
      statementTimeout: "15min",
    },
    usageBoundary: {
      databaseImportAllowed: false,
      productionDerived: true,
      snapshotOnly: true,
    },
  };
}

// publish the minimal manifest-sufficient development input
async function createDevelopmentSnapshot(evidenceRoot) {
  const d0 = "2025-09-01";
  const d401 = addLocalCalendarDays(d0, 401);
  const members = [];
  const memberBytes = new Map();

  // include the last permitted training day across the sparse span
  for (const index of [...Array.from({ length: 330 }, (_item, day) => day), 364]) {
    const localDate = addLocalCalendarDays(d0, index);
    const validAt = `${localDate}T20:00:00.000Z`;
    const forecast = forecastRow(validAt);

    // keep an ordinary retained row that deliberately differs from the export packager's rules
    if (index === 0) {
      forecast.exclusion_reason_codes = ["provider_window_extended"];
      forecast.ingestion_run_ids = ["9", "09", "0xA", "100000000000000000000000000000"];
      forecast.received_at = validAt.replace(".000Z", ".000999Z");
    }
    addMember(members, memberBytes, {
      localDate,
      path: `members/${localDate}/station-hour/ballydidean-ecowitt.jsonl.gz`,
      recordKind: "station-hour",
      rows: [stationRow(validAt)],
      stationKey: "ballydidean-ecowitt",
    });
    addMember(members, memberBytes, {
      localDate,
      path: `members/${localDate}/legacy-v4-retrieval/open-meteo.jsonl.gz`,
      recordKind: "legacy-v4-retrieval",
      rows: [forecast],
      stationKey: null,
    });
  }
  const fixedDate = d0;
  addMember(members, memberBytes, {
    localDate: fixedDate,
    path: `members/${fixedDate}/fixed-lead-anchor/open-meteo-024h.jsonl.gz`,
    recordKind: "fixed-lead-anchor",
    rows: [fixedLeadRow(`${fixedDate}T20:00:00.000Z`)],
    stationKey: null,
  });
  const missingPaths = [-1, 365, 371, 372, 401].map((index) => {
    const localDate = addLocalCalendarDays(d0, index);
    return addMissingWitness(members, localDate, `d${String(index)}`);
  });
  members.sort((left, right) => left.path.localeCompare(right.path));
  const manifest = retainedManifest(addLocalCalendarDays(d0, -1), d401, members);
  const manifestBytes = canonicalJsonBytes(manifest);
  const manifestSha256 = sha256(manifestBytes);
  const snapshot = join(evidenceRoot, "snapshots", manifestSha256);

  // publish only the authorized training members
  for (const [path, bytes] of memberBytes) {
    await mkdir(join(snapshot, dirname(path)), { mode: 0o700, recursive: true });
    await writeFile(join(snapshot, path), bytes, { mode: 0o600 });
  }
  await writeFile(join(snapshot, "manifest.json"), manifestBytes, { mode: 0o600 });
  await writeFile(
    join(snapshot, "manifest.sha256"),
    `${manifestSha256}  manifest.json\n`,
    { mode: 0o600 },
  );
  return { missingPaths, snapshot };
}

// move the existing short manifest below an exact durable-evidence root
async function createShortRetainedSnapshot(root, evidenceRoot) {
  const staging = join(root, "staging");
  await mkdir(staging, { mode: 0o700 });
  const source = await createShortSnapshot(staging);
  const target = join(evidenceRoot, "snapshots", source.snapshot.split("/").at(-1));
  await mkdir(dirname(target), { mode: 0o700, recursive: true });
  await rename(source.snapshot, target);
  await rm(join(target, source.memberPath));
  await rm(staging, { force: true, recursive: true });
  return { memberPath: source.memberPath, snapshot: target };
}

// evaluate the manifest-insufficient control without opening its absent member
async function evaluateShort() {
  const root = join(scratch, "short");
  const evidenceRoot = join(root, "evidence");
  await mkdir(root, { mode: 0o700 });
  await mkdir(evidenceRoot, { mode: 0o700 });
  const input = await createShortRetainedSnapshot(root, evidenceRoot);
  const result = await evaluateRetainedForecastAdjustmentSnapshot({
    evidenceRoot,
    snapshotPath: input.snapshot,
  });
  assert.equal(result.state, "insufficient_data");
  assert.equal(result.exitCode, 2);
  assert.equal(
    result.accessTrace.some((entry) => entry.includes(input.memberPath)),
    false,
  );
  return {
    path: input.snapshot,
    root: evidenceRoot,
    stdout: canonicalJsonBytes(result).toString("utf8"),
  };
}

// capture the normalized development input while delegating to the original engine
async function evaluateDevelopment() {
  const root = join(scratch, "development");
  const evidenceRoot = join(root, "evidence");
  await mkdir(root, { mode: 0o700 });
  await mkdir(evidenceRoot, { mode: 0o700 });
  const input = await createDevelopmentSnapshot(evidenceRoot);
  const original = createDefaultRetainedForecastAdjustmentEngine();
  let captured;
  const result = await evaluateRetainedForecastAdjustmentSnapshot(
    { evidenceRoot, snapshotPath: input.snapshot },
    {
      // retain the real fit while capturing only its verified immutable input
      async fitDevelopment(fitInput) {
        captured = fitInput;
        return await original.fitDevelopment(fitInput);
      },
      // fail if an insufficient development result ever reaches holdout
      async evaluateHoldout() {
        assert.fail("development fixture reached holdout");
      },
    },
  );
  assert.equal(result.state, "insufficient_data");
  assert.equal(result.accessTrace.at(-1), "insufficient_data_emitted");
  assert.ok(captured !== undefined);
  assert.equal(captured.preHoldoutRows.length, 663);
  const retainedForecast = captured.preHoldoutRows.find((row) => row.ingestionRunIds.length === 4);
  assert.deepEqual(retainedForecast?.ingestionRunIds, ["9", "09", "0xA", "100000000000000000000000000000"]);
  assert.equal(retainedForecast.receivedAt, retainedForecast.validAt);
  assert.equal(
    result.accessTrace.some(
      (entry) =>
        entry.startsWith("fs_opened:holdout:") ||
        entry.startsWith("fs_read:holdout:"),
    ),
    false,
  );

  // prove every absent post-training witness stayed unopened
  for (const path of input.missingPaths) {
    assert.equal(result.accessTrace.some((entry) => entry.includes(path)), false);
  }
  return {
    path: input.snapshot,
    root: evidenceRoot,
    rows: canonicalJsonBytes(captured.preHoldoutRows).toString("utf8"),
    trace: result.accessTrace.slice(0, -1),
  };
}

const output = {
  development: await evaluateDevelopment(),
  short: await evaluateShort(),
};
process.stdout.write(canonicalJsonBytes(output));
