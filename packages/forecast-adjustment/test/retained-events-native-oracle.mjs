import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { lstat, mkdir, realpath, writeFile } from "node:fs/promises";
import { registerHooks } from "node:module";
import { dirname, join, resolve } from "node:path";
import { gzipSync } from "node:zlib";

import {
  FORECAST_OBSERVATION_SOURCE_LINEAGES,
  FORECAST_OBSERVATION_STATIONS,
} from "@weather/domain";

const evidenceUrl = new URL("../dist/evidence.js", import.meta.url).href;

// expose only the two compiled private owners to this one oracle process
registerHooks({
  load(url, context, nextLoad) {
    const loaded = nextLoad(url, context);

    // leave every module except the pinned evidence implementation unchanged
    if (url !== evidenceUrl) {
      return loaded;
    }
    const source = Buffer.from(loaded.source).toString("utf8");

    // fail if the pinned implementation no longer owns either requested boundary
    if (
      !source.includes("function buildRetainedTrainingEvents(") ||
      !source.includes("function retainedSufficiencyFailures(")
    ) {
      throw new Error("retained event owner changed");
    }
    return {
      ...loaded,
      source: `${source}\nexport { buildRetainedTrainingEvents as __nativeOracleEvents, retainedSufficiencyFailures as __nativeOracleFailures };\n`,
    };
  },
});

const evidence = await import(evidenceUrl);
const forecastAdjustment = await import("../dist/index.js");
const {
  __nativeOracleEvents: buildRetainedTrainingEvents,
  __nativeOracleFailures: retainedSufficiencyFailures,
  createDefaultRetainedForecastAdjustmentEngine,
  evaluateRetainedForecastAdjustmentSnapshot,
} = evidence;
const { addLocalCalendarDays, canonicalJsonBytes } = forecastAdjustment;

assert.equal(typeof buildRetainedTrainingEvents, "function");
assert.equal(typeof retainedSufficiencyFailures, "function");

const rawScratch = process.argv[2];

// require exactly one canonical fresh fixture directory
if (process.argv.length !== 3 || rawScratch === undefined) {
  throw new Error("retained events oracle requires one scratch root");
}
const scratch = resolve(rawScratch);
const scratchMetadata = await lstat(scratch);

// reject aliases and nondirectories before publishing any material
if (
  rawScratch !== scratch ||
  (await realpath(scratch)) !== scratch ||
  scratchMetadata.isSymbolicLink() ||
  !scratchMetadata.isDirectory()
) {
  throw new Error("retained events oracle scratch root must be canonical");
}

const STATIONS = [
  "ambient-merlin",
  "ballydidean-ecowitt",
  "tempest-168853",
];
const LEADS = [24, 48, 72];

// hash exact fixture bytes
function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

// select one retained lineage for the exact station and instant
function stationIdentity(stationKey, validAt) {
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

  // require the frozen station and lineage pair
  if (station === undefined || lineage === undefined) {
    throw new Error("retained station identity is unavailable");
  }
  return { lineage, station };
}

// create one exact five-channel physical station row
function stationRow(stationKey, validAt, stationIndex, calm) {
  const { lineage, station } = stationIdentity(stationKey, validAt);
  const directions = [180, 10, 20];
  return {
    adapter_contracts: [lineage.adapterContract],
    collision_count: 0,
    content_hashes: [sha256(`${stationKey}:${validAt}`)],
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
    relative_humidity_percent: 55 + stationIndex * 5,
    site_key: "ballydidean",
    source_config_fingerprints: [lineage.checkedFingerprint],
    source_keys: [lineage.sourceKey],
    target_lead_hours: null,
    temperature_c: 12 + stationIndex,
    upstream_model: null,
    valid_at: validAt,
    wind_direction_degrees: directions[stationIndex],
    wind_gust_mps: 6 + stationIndex,
    wind_speed_mps: calm && stationIndex === 0 ? 0.5 : 3 + stationIndex,
  };
}

// create one exact served forecast candidate
function forecastRow(validAt, targetLeadHours, input = {}) {
  const continuousLeadHours = targetLeadHours - (input.jitterClose ? 0.1 : 0.5);
  return {
    adapter_contracts: ["forecast-daily/v4"],
    collision_count: 0,
    content_hashes: [
      sha256(
        `${input.jitterClose ? "close" : "base"}:${validAt}:${String(targetLeadHours)}`,
      ),
    ],
    contract_epoch:
      "legacy-v4/9d26d9c46dcaacc422c28e854327b11cd710625e092110786010f0687a100d83",
    dataset: "forecast",
    exclusion_reason_codes: [],
    ingestion_run_ids: ["1"],
    physical_station_key: null,
    provider_family: null,
    received_at: validAt,
    record_kind: "legacy_v4_retrieval_snapshot",
    reference_at: new Date(
      Date.parse(validAt) - continuousLeadHours * 3_600_000,
    ).toISOString(),
    reference_kind: "retrieval_snapshot",
    relative_humidity_percent: input.missingHumidity ? null : input.jitterClose ? 77 : 60,
    site_key: "ballydidean",
    source_config_fingerprints: [
      "ceb83ac4ba3ddc421a31043794ad450a859ecc31643506f93f64a28feb15e5b4",
    ],
    source_keys: ["open-meteo-forecast-v4"],
    target_lead_hours: targetLeadHours,
    temperature_c: input.jitterClose ? 19 : 10,
    upstream_model: "best_match",
    valid_at: validAt,
    wind_direction_degrees: input.jitterClose ? 5 : 355,
    wind_gust_mps: input.jitterClose ? 9 : 7,
    wind_speed_mps: input.calm ? 0.5 : input.jitterClose ? 6 : 4,
  };
}

// create one exact fixed-lead row that the served-cohort builder must omit
function fixedLeadRow(validAt) {
  return {
    adapter_contracts: ["previous-runs-hourly/v1"],
    collision_count: 0,
    content_hashes: [sha256(`fixed:${validAt}`)],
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
    relative_humidity_percent: 61,
    site_key: "ballydidean",
    source_config_fingerprints: [
      "3a311d67d08aa3f9dedc2dbb8382d4cf11f945439d50c328a93874fc0a44538e",
    ],
    source_keys: ["open-meteo-previous-runs-v1"],
    target_lead_hours: 24,
    temperature_c: 11,
    upstream_model: "best_match",
    valid_at: validAt,
    wind_direction_degrees: 4,
    wind_gust_mps: 8,
    wind_speed_mps: 5,
  };
}

// add one real gzip member and its exact metadata
function addMember(members, bytesByPath, input) {
  const plaintext = Buffer.from(
    input.rows.map((row) => JSON.stringify(row)).join("\n") + "\n",
  );
  const compressed = gzipSync(plaintext, { mtime: 0 });
  const instants = input.rows.map((row) => row.valid_at).sort();
  bytesByPath.set(input.path, compressed);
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

// add one absent post-training member as a holdout-access witness
function addMissingWitness(members, localDate, index) {
  members.push({
    localDate,
    maxValidAt: `${localDate}T18:00:00.000Z`,
    minValidAt: `${localDate}T18:00:00.000Z`,
    path: `members/${localDate}/station-hour/missing-d${String(index)}.jsonl.gz`,
    plaintextBytes: 1,
    recordKind: "station-hour",
    rowCount: 1,
    sha256: sha256(`missing-d${String(index)}`),
    sizeBytes: 1,
    stationKey: "ballydidean-ecowitt",
  });
}

// build the exact fixed manifest around the event fixture
function manifest(d0, d401, members) {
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
        relative_humidity_percent: STATIONS.includes(station.key) ? 330 : 0,
        temperature_c: STATIONS.includes(station.key) ? 330 : 0,
        wind_direction_degrees: STATIONS.includes(station.key) ? 330 : 0,
        wind_gust_mps: STATIONS.includes(station.key) ? 330 : 0,
        wind_speed_mps: STATIONS.includes(station.key) ? 330 : 0,
      },
      stationKey: station.key,
    })),
    stationManifestSha256:
      "a1f76440c056987bbb434d5315e4916f961deeb2951fe889d785943f559cdd49",
    toLocalDate: d401,
    totalRowCount: members.reduce(
      // include the absent post-training witnesses in the declared snapshot total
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

// build three near-threshold station streams plus sparse multichannel forecasts
async function createFixture(evidenceRoot) {
  const d0 = "2025-09-01";
  const d401 = addLocalCalendarDays(d0, 401);
  const members = [];
  const bytesByPath = new Map();
  let jitterValidAt;

  // retain 990 station samples per selected station and temperature lead band
  for (let dateIndex = 0; dateIndex < 330; dateIndex += 1) {
    const localDate = addLocalCalendarDays(d0, dateIndex);
    const validTimes = [18, 19, 20].map(
      // choose UTC hours that remain inside the same Los Angeles date year-round
      (hour) => `${localDate}T${String(hour).padStart(2, "0")}:00:00.000Z`,
    );

    // retain one real member for each of the three physical stations
    for (const [stationIndex, stationKey] of STATIONS.entries()) {
      addMember(members, bytesByPath, {
        localDate,
        path: `members/${localDate}/station-hour/${stationKey}.jsonl.gz`,
        recordKind: "station-hour",
        rows: validTimes.map((validAt, hourIndex) =>
          stationRow(stationKey, validAt, stationIndex, dateIndex === 0 && hourIndex === 0),
        ),
        stationKey,
      });
    }
    const forecasts = [];

    // retain one temperature candidate for all 990 near-threshold instants
    for (const validAt of validTimes) {
      if (dateIndex === 0) {
        // exercise all five metrics in three lead bands on the first date
        for (const targetLeadHours of LEADS) {
          forecasts.push(forecastRow(validAt, targetLeadHours, {
            calm: validAt === validTimes[0] && targetLeadHours === 24,
            missingHumidity: validAt === validTimes[2] && targetLeadHours === 48,
          }));
        }
      } else {
        const row = forecastRow(validAt, 24);
        forecasts.push({
          ...row,
          relative_humidity_percent: null,
          wind_direction_degrees: null,
          wind_gust_mps: null,
          wind_speed_mps: null,
        });
      }
    }

    // require the closest-reference jitter candidate to replace the first one
    if (dateIndex === 0) {
      jitterValidAt = validTimes[1];
      forecasts.push(forecastRow(jitterValidAt, 24, { jitterClose: true }));
    }
    addMember(members, bytesByPath, {
      localDate,
      path: `members/${localDate}/legacy-v4-retrieval/open-meteo.jsonl.gz`,
      recordKind: "legacy-v4-retrieval",
      rows: forecasts,
      stationKey: null,
    });
  }
  addMember(members, bytesByPath, {
    localDate: d0,
    path: `members/${d0}/fixed-lead-anchor/open-meteo-024h.jsonl.gz`,
    recordKind: "fixed-lead-anchor",
    rows: [fixedLeadRow(`${d0}T18:00:00.000Z`)],
    stationKey: null,
  });

  // retain inaccessible embargo and holdout witnesses
  for (const index of [365, 371, 372, 401]) {
    addMissingWitness(members, addLocalCalendarDays(d0, index), index);
  }
  members.sort((left, right) => left.path.localeCompare(right.path));
  const document = manifest(d0, d401, members);
  const bytes = canonicalJsonBytes(document);
  const identity = sha256(bytes);
  const snapshot = join(evidenceRoot, "snapshots", identity);

  // publish only the real pre-holdout members
  for (const [path, memberBytes] of bytesByPath) {
    await mkdir(join(snapshot, dirname(path)), { mode: 0o700, recursive: true });
    await writeFile(join(snapshot, path), memberBytes, { mode: 0o600 });
  }
  await writeFile(join(snapshot, "manifest.json"), bytes, { mode: 0o600 });
  await writeFile(join(snapshot, "manifest.sha256"), `${identity}  manifest.json\n`, {
    mode: 0o600,
  });
  return { d0, jitterValidAt, snapshot };
}

const root = join(scratch, "retained-events");
const evidenceRoot = join(root, "evidence");
await mkdir(root, { mode: 0o700 });
await mkdir(evidenceRoot, { mode: 0o700 });
const fixture = await createFixture(evidenceRoot);
const originalEngine = createDefaultRetainedForecastAdjustmentEngine();
let captured;
const report = await evaluateRetainedForecastAdjustmentSnapshot(
  { evidenceRoot, snapshotPath: fixture.snapshot },
  {
    // capture only the public evaluator's verified normalized input
    async fitDevelopment(input) {
      captured = input;
      return await originalEngine.fitDevelopment(input);
    },
    // ordinary support insufficiency must stop before holdout
    async evaluateHoldout() {
      assert.fail("retained events fixture reached holdout");
    },
  },
);
assert.ok(captured !== undefined);
assert.equal(report.state, "insufficient_data");
const events = buildRetainedTrainingEvents(captured.preHoldoutRows);
const expectedDates = Array.from({ length: 365 }, (_item, index) =>
  addLocalCalendarDays(fixture.d0, index),
);
const supportGates = retainedSufficiencyFailures(events, expectedDates);
assert.deepEqual(report.failedGates, supportGates);
assert.ok(events.some((event) => event.metric === "windGustMps" && event.leadBand === "049-072"));
assert.ok(events.some((event) => event.metric === "windDirectionDegrees"));
assert.ok(events.some((event) => event.metric === "windSpeedMps" && event.rawForecast === 0.5));
assert.equal(
  events.some(
    (event) =>
      event.validAt === `${fixture.d0}T18:00:00.000Z` &&
      event.metric === "windDirectionDegrees" &&
      event.targetLeadHours === 24,
  ),
  false,
);
assert.equal(
  events.some(
    (event) =>
      event.validAt === `${fixture.d0}T20:00:00.000Z` &&
      event.metric === "relativeHumidityPercent" &&
      event.targetLeadHours === 48,
  ),
  false,
);
const jitterWinner = events.find(
  (event) =>
    event.validAt === fixture.jitterValidAt &&
    event.metric === "temperatureC" &&
    event.targetLeadHours === 24,
);
assert.equal(jitterWinner?.rawForecast, 19);
assert.ok(
  supportGates.includes("five_stations_1000_events_temperature_c_001_024"),
);
assert.ok(
  supportGates.includes("five_stations_1000_events_wind_gust_mps_049_072"),
);

const projectedEvents = events.map(({ stationRows, ...event }) => ({
  ...event,
  stationRows: stationRows.map(({ physicalStationKey, metrics }) => ({
    metrics,
    physicalStationKey,
  })),
}));
const output = {
  events: canonicalJsonBytes(projectedEvents).toString("utf8"),
  path: fixture.snapshot,
  report: canonicalJsonBytes(report).toString("utf8"),
  root: evidenceRoot,
};
process.stdout.write(canonicalJsonBytes(output));
