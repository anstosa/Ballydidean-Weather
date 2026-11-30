// Process-backed differential for the real native and original file-only rain command.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { chmod, lstat, mkdir, mkdtemp, readFile, readdir, rm, symlink, writeFile } from
  "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { Readable } from "node:stream";
import { pathToFileURL } from "node:url";
import { buildAdjustmentEvaluationPackage } from "../../../../deploy/scripts/adjustment-evaluation-package.mjs";
import { buildNonemptyRainFixture } from "./rain-evaluate-nonempty-fixture.mjs";

const repository = resolve(import.meta.dirname, "../../../..");
const original = join(repository, "apps/worker/dist/forecast-adjustment-performance-cli.js");
const forecastBuilder = join(repository, "deploy/scripts/forecast-training-package.mjs");
const native = resolve(process.argv[2] ?? "");
const sharedMode = process.argv[3] === "--shared";
const date = "2026-10-01";
const revision = "b".repeat(64);
const prefix = "forecast adjustment performance failed: ";
const stationProviders = [
  ["ambient-maxweather", "ambient"], ["ambient-merlin", "ambient"],
  ["ballydidean-ecowitt", "ecowitt"], ["netatmo-nearby", "netatmo"],
  ["tempest-126537", "tempest"], ["tempest-168853", "tempest"],
  ["tempest-201058", "tempest"], ["tempest-203055", "tempest"],
  ["tempest-225947", "tempest"], ["tempest-38270", "tempest"], ["tempest-64255", "tempest"],
];

// hash exact retained source bytes
function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

// run one bounded offline child process
function run(executable, argv, cwd) {
  const result = spawnSync(executable, argv, { cwd, encoding: "utf8", timeout: 30_000, maxBuffer: 1024 * 1024 });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
}

// bind the original migration history instead of fabricating a database
async function migrationLedger(limit) {
  const root = join(repository, "packages/database/migrations");
  const names = (await readdir(root)).filter((name) => name.endsWith(".sql")).sort().slice(0, limit);
  const checksums = await Promise.all(names.map(async (name) => sha256(await readFile(join(root, name)))));
  return {
    migration_names: names,
    migration_checksums: checksums,
    migration_history_sha256: sha256(names.map((name, index) => `${name}:${checksums[index]}`).join("\n")),
  };
}

// emit the complete one-day forecast grid through the original package builder
async function buildForecast(root) {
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
      created_at_utc: "2026-10-02T08:00:00.000000Z", from_local_date: date, to_local_date: date,
      idle_in_transaction_session_timeout: "30s", isolation_level: "repeatable read",
      lock_timeout: "5s", read_only: "on", statement_timeout: "15min",
    },
  };
  const rows = [manifest];
  // retain every real hour and all eleven physical station gaps
  for (let hour = 0; hour < 24; hour += 1) {
    const instant = new Date(Date.parse("2026-10-01T07:00:00Z") + hour * 3_600_000)
      .toISOString().replace(".000Z", ".000000Z");
    for (const [station, provider] of stationProviders) {
      rows.push({ record_type: "row", payload: {
        adapter_contracts: [], collision_count: 0, content_hashes: [], contract_epoch: "physical-station-hourly/v1",
        dataset: null, exclusion_reason_codes: ["station_coverage_insufficient"], ingestion_run_ids: [],
        physical_station_key: station, provider_family: provider, received_at: null, record_kind: "station_hour",
        reference_at: null, reference_kind: null, relative_humidity_percent: null, site_key: "ballydidean",
        source_config_fingerprints: [], source_keys: [], target_lead_hours: null, temperature_c: null,
        upstream_model: null, valid_at: instant, wind_direction_degrees: null, wind_gust_mps: null, wind_speed_mps: null,
      } });
    }
  }
  assert.equal(rows.length, 265);
  const input = join(root, "forecast-transaction.jsonl");
  await writeFile(input, rows.map((row) => JSON.stringify(row)).join("\n") + "\n", { mode: 0o600 });
  const result = run(process.execPath, [forecastBuilder, "build", input, join(root, "forecast"), date, date], root);
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.trim();
}

// build a genuinely verified empty adjustment cohort
async function buildAdjustment(root) {
  const snapshot = join(root, "empty-edge-snapshot.json");
  await writeFile(snapshot, JSON.stringify({
    contractVersion: "forecast-adjustment-evidence-snapshot/v1",
    entries: [], frozenAt: "2026-10-02T08:00:00.000Z", watermarkSha256: sha256("[]"),
  }) + "\n", { mode: 0o600 });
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
      created_at_utc: "2026-10-02T08:00:00.000000Z", from_local_date: date, to_local_date: date,
      idle_in_transaction_session_timeout: "30s", isolation_level: "repeatable read",
      lock_timeout: "5s", read_only: "on", statement_timeout: "5min",
    },
  };
  await buildAdjustmentEvaluationPackage({
    edgeSnapshotPath: snapshot, fromLocalDate: date,
    input: Readable.from([JSON.stringify(manifest) + "\n"]),
    packageRoot: join(root, "adjustment"), toLocalDate: date,
  });
}

// compare completed commands without rewriting either result
async function verifyReport(root, argv, output) {
  const result = run(native, [...argv, "--output", output], root);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, "");
  assert.equal(result.stderr, "");
  const nativePath = join(root, output);
  const bytes = await readFile(nativePath);
  const report = JSON.parse(bytes);
  assert.equal(report.family.supportState, "insufficient");
  assert.equal(report.family.comparisonState, "unscored");
  assert.equal(report.family.rainDiagnostics.thresholds.length, 3);
  assert.equal((await lstat(nativePath)).mode & 0o777, 0o600);
  return { bytes, report };
}

// compare one rejected output boundary without allowing a report write
async function verifyRejectedOutput(root, argv, output) {
  const nativeResult = run(native, [...argv, "--output", output], root);
  const nodeResult = run(process.execPath, [original, ...argv, "--output", output], root);
  assert.equal(nativeResult.status, 1);
  assert.equal(nodeResult.status, 1);
  assert.equal(nativeResult.stdout, "");
  assert.equal(nodeResult.stdout, "");
  assert.equal(nativeResult.stderr, nodeResult.stderr);
  await assert.rejects(lstat(output), { code: "ENOENT" });
  return nativeResult.stderr;
}

// run the original process and an actual clock-aligned original verifier path
async function main() {
  assert.ok(process.argv[2], "native binary path is required");
  const privateRoot = join(repository, ".weather-data");
  await mkdir(privateRoot, { recursive: true, mode: 0o700 });
  const root = await mkdtemp(join(privateRoot, "native-rain-evaluate-oracle-"));
  const outsideRoot = await mkdtemp(join(tmpdir(), "native-rain-evaluate-oracle-outside-"));
  try {
    // compare closed argument errors in actual process dispatch, before any package setup
    for (const argv of [[], ["not-a-command"], ["rain-evaluate", "--output"], ["rain-evaluate"],
      ["rain-evaluate", "--forecast-package", "forecast"]]) {
      const originalResult = run(process.execPath, [original, ...argv], root);
      const nativeResult = run(native, argv, root);
      assert.equal(originalResult.status, 1);
      assert.equal(nativeResult.status, 1);
      assert.equal(nativeResult.stdout, "");
      assert.equal(nativeResult.stderr, originalResult.stderr);
    }
    const forecastHash = await buildForecast(root);
    await buildAdjustment(root);
    const argv = ["rain-evaluate", "--forecast-package", "forecast", "--adjustment-package", "adjustment",
      "--source-revision", revision];
    const { bytes, report } = await verifyReport(root, argv, "native.json");
    assert.equal(report.inputs.forecastTrainingManifestSha256, forecastHash);
    assert.equal(report.sourceRevision, revision);
    const nodeResult = run(process.execPath, [original, ...argv, "--output", "node.json"], root);
    assert.equal(nodeResult.status, 0, nodeResult.stderr);
    assert.equal(nodeResult.stdout, "");
    const nodeReport = JSON.parse(await readFile(join(root, "node.json")));
    assert.deepEqual({ ...nodeReport, generatedAt: report.generatedAt }, report);
    // align only the original clock, keeping its genuine file and package effects
    const fixedOracle = run(process.execPath, ["--input-type=module", "--eval",
      `import {runForecastAdjustmentPerformanceCli} from ${JSON.stringify(pathToFileURL(original).href)};
       await runForecastAdjustmentPerformanceCli(JSON.parse(process.argv[1]), {now: () => new Date(process.argv[2])});`,
      JSON.stringify([...argv, "--output", "node-clock-aligned.json"]), report.generatedAt], root);
    assert.equal(fixedOracle.status, 0, fixedOracle.stderr);
    const nodeBytes = await readFile(join(root, "node-clock-aligned.json"));
    assert.deepEqual(bytes, nodeBytes, "native report differs from exact clock-aligned original bytes");
    // rerun the same output to prove exclusive publication never replaces existing bytes
    const duplicateNative = run(native, [...argv, "--output", "native.json"], root);
    const duplicateNode = run(process.execPath, [original, ...argv, "--output", "native.json"], root);
    assert.equal(duplicateNative.status, 1);
    assert.equal(duplicateNode.status, 1);
    assert.ok(duplicateNative.stderr.startsWith(prefix));
    assert.ok(duplicateNode.stderr.startsWith(prefix));
    assert.equal(duplicateNative.stderr, duplicateNode.stderr);
    assert.deepEqual(await readFile(join(root, "native.json")), bytes);
    // reject a bounded destination outside the two private roots
    const outside = join(outsideRoot, "unapproved.json");
    await verifyRejectedOutput(root, argv, outside);
    // reject an existing linked ancestor without writing through it
    const linkedParent = join(root, "linked-output");
    await symlink(outsideRoot, linkedParent, "dir");
    await verifyRejectedOutput(root, argv, join(linkedParent, "linked.json"));
    // reject an existing group-readable ancestor without creating its child
    const sharedParent = join(root, "shared-output");
    await mkdir(sharedParent, { mode: 0o700 });
    await chmod(sharedParent, 0o755);
    await verifyRejectedOutput(root, argv, join(sharedParent, "shared.json"));
    assert.deepEqual(await readdir(outsideRoot), []);
    // build and compare one genuine receipt-backed issued cohort
    const issuedFixture = await buildNonemptyRainFixture(root, forecastBuilder);
    const issuedArgv = [
      "rain-evaluate",
      "--forecast-package", "forecast-issued",
      "--adjustment-package", "adjustment-issued",
      "--source-revision", revision,
    ];
    const issued = await verifyReport(root, issuedArgv, "native-issued.json");
    assert.equal(issued.report.inputs.forecastTrainingManifestSha256,
      issuedFixture.forecastManifestSha256);
    assert.equal(issued.report.inputs.localDateFrom, "2026-09-13");
    assert.equal(issued.report.inputs.localDateTo, "2026-09-14");
    assert.equal(issued.report.family.evidenceClass, "as_issued");
    assert.equal(issued.report.family.qualificationState, "pending_support");
    assert.equal(issued.report.family.servingIdentitySha256, issuedFixture.modelSha256);
    assert.equal(issued.report.family.support.rowCount, 3);
    assert.equal(issued.report.family.support.targetRowCount, 1);
    assert.equal(issued.report.family.support.excludedCount, 2);
    assert.equal(issued.report.family.support.exclusionReasons.issued_after_valid, 1);
    assert.equal(issued.report.family.support.exclusionReasons.missing_target, 1);
    assert.equal(issued.report.developmentReference.evidenceClass, "development");
    assert.equal(issued.report.developmentReference.rowCount, 23);
    assert.equal(issued.report.family.rainDiagnostics.thresholds[0].reliability
      .reduce((sum, bin) => sum + bin.count, 0), 1);
    // align only the original clock for the genuine nonempty process fixture
    const issuedOracle = run(process.execPath, ["--input-type=module", "--eval",
      `import {runForecastAdjustmentPerformanceCli} from ${JSON.stringify(pathToFileURL(original).href)};
       await runForecastAdjustmentPerformanceCli(JSON.parse(process.argv[1]), {now: () => new Date(process.argv[2])});`,
      JSON.stringify([...issuedArgv, "--output", "node-issued-clock-aligned.json"]),
      issued.report.generatedAt], root);
    assert.equal(issuedOracle.status, 0, issuedOracle.stderr);
    const issuedNodeBytes = await readFile(join(root, "node-issued-clock-aligned.json"));
    assert.deepEqual(issued.bytes, issuedNodeBytes,
      "native nonempty report differs from exact clock-aligned original bytes");
    assert.deepEqual(issuedFixture.availabilitySpellings, [
      "2026-09-14T06:01:00.000000Z",
      "2026-09-14T06:01:00+00:00",
      "2026-09-14T06:01:00.000Z",
    ]);
    // verify the genuine implicit repository revision owner from a different cwd
    const fallback = await verifyReport(root, argv.slice(0, -2), "native-head.json");
    const head = run("git", ["rev-parse", "HEAD"], repository);
    assert.equal(head.status, 0, head.stderr);
    assert.equal(fallback.report.sourceRevision, head.stdout.trim());
    process.stdout.write(JSON.stringify({
      nativeExecutable: native, forecastManifestSha256: forecastHash, forecastRows: 264,
      adjustmentManifestSha256: report.inputs.adjustmentEvidenceManifestSha256,
      reportSha256: sha256(bytes), reportBytes: bytes.length, clockAlignedBytesEqual: true,
      supportState: report.family.supportState, errorStatusParity: true, exclusiveOutput: true,
      nonempty: {
        adjustmentRows: issuedFixture.adjustmentRows,
        captureCount: issuedFixture.captureCount,
        clockAlignedBytesEqual: true,
        edgePairs: issuedFixture.edgePairs,
        evidenceClass: issued.report.family.evidenceClass,
        forecastRows: issuedFixture.forecastRows,
        reportBytes: issued.bytes.length,
        reportSha256: sha256(issued.bytes),
        targetRowCount: issued.report.family.support.targetRowCount,
      },
      actualProcess: true, dedicatedCommandOnly: !sharedMode,
      nativeEligible: false, officialTarget: null,
    }) + "\n");
  } finally {
    // remove only these bounded ephemeral package and output trees
    await Promise.all([
      rm(root, { recursive: true, force: true }),
      rm(outsideRoot, { recursive: true, force: true }),
    ]);
  }
}

await main();
