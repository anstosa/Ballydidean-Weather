// Process-backed differential for the native and original wind requalification commands.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  chmod, lstat, mkdir, mkdtemp, readFile, readdir, rm, symlink,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

import { buildWindRequalifyPair } from "./wind-requalify-fixture.mjs";

const repository = resolve(import.meta.dirname, "../../../..");
const original = join(repository, "apps/worker/dist/forecast-adjustment-performance-cli.js");
const nodeOnly = process.argv[2] === "--node-only";
const native = nodeOnly ? null : resolve(process.argv[2] ?? "");
const sharedMode = process.argv[3] === "--shared";
const revision = "d".repeat(64);
const activeBundle = "51f8efd63bef678a7f02d11bdab91405ec48f19808f64d3fe8354036c9b302a2";

// hash exact report bytes
function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

// run one bounded child
function run(executable, argv, cwd) {
  const result = spawnSync(executable, argv, {
    cwd, encoding: "utf8", maxBuffer: 2 * 1024 * 1024, timeout: 30_000,
  });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
}

// snapshot package inputs only
async function snapshotTree(root, relative = "") {
  const result = [];
  const names = (await readdir(join(root, relative), { withFileTypes: true }))
    .sort((left, right) => left.name.localeCompare(right.name));
  // walk only the fixture tree
  for (const entry of names) {
    const child = join(relative, entry.name);
    // descend through directories
    if (entry.isDirectory()) {
      result.push(...await snapshotTree(root, child));
    } else {
      assert.equal(entry.isFile(), true);
      result.push([child, sha256(await readFile(join(root, child)))]);
    }
  }
  return result;
}

// snapshot every verified package
async function snapshotPackages(root) {
  const result = [];
  // preserve stable package order
  for (const name of [
    "adjustment-empty", "adjustment-populated", "adjustment-raw",
    "forecast-empty", "forecast-populated", "forecast-raw",
  ]) {
    result.push([name, await snapshotTree(join(root, name))]);
  }
  return result;
}

// compare one ordinary process error
function compareError(root, argv, pattern) {
  const nodeResult = run(process.execPath, [original, ...argv], root);
  assert.equal(nodeResult.status, 1);
  assert.equal(nodeResult.stdout, "");
  // compare only when the candidate exists
  if (!nodeOnly) {
    const nativeResult = run(native, argv, root);
    assert.equal(nativeResult.status, 1);
    assert.equal(nativeResult.stdout, "");
    assert.equal(nativeResult.stderr, nodeResult.stderr);
  }
  // require the case-specific diagnostic
  if (pattern !== undefined) {
    assert.match(nodeResult.stderr, pattern);
  }
  return nodeResult;
}

// run one output-producing command
function runCommand(root, argv, output, executable) {
  const actualArgv = [...argv, "--output", output];
  const result = executable === process.execPath
    ? run(executable, [original, ...actualArgv], root)
    : run(executable, actualArgv, root);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, "");
  assert.equal(result.stderr, "");
  return readFile(join(root, output));
}

// invoke the exported original with one fixed clock
function runClockAlignedOriginal(root, argv, output, generatedAt) {
  const result = run(process.execPath, [
    "--input-type=module", "--eval",
    `import {runForecastAdjustmentPerformanceCli} from ${JSON.stringify(pathToFileURL(original).href)};
     await runForecastAdjustmentPerformanceCli(JSON.parse(process.argv[1]), {now: () => new Date(process.argv[2])});`,
    JSON.stringify([...argv, "--output", output]), generatedAt,
  ], root);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, "");
  return readFile(join(root, output));
}

// compare one successful actual report
async function compareReport(root, argv, stem) {
  const firstExecutable = nodeOnly ? process.execPath : native;
  const output = `${stem}-${nodeOnly ? "node" : "native"}.json`;
  const bytes = await runCommand(root, argv, output, firstExecutable);
  const report = JSON.parse(bytes);
  const aligned = await runClockAlignedOriginal(
    root, argv, `${stem}-node-clock-aligned.json`, report.generatedAt,
  );
  assert.deepEqual(bytes, aligned);
  assert.equal((await lstat(join(root, output))).mode & 0o777, 0o600);
  return { bytes, output, report };
}

// reject an output boundary without creating bytes
async function rejectOutput(root, argv, output) {
  const nodeResult = run(process.execPath, [original, ...argv, "--output", output], root);
  assert.equal(nodeResult.status, 1);
  assert.equal(nodeResult.stdout, "");
  // compare exact diagnostics when native is present
  if (!nodeOnly) {
    const nativeResult = run(native, [...argv, "--output", output], root);
    assert.equal(nativeResult.status, 1);
    assert.equal(nativeResult.stdout, "");
    assert.equal(nativeResult.stderr, nodeResult.stderr);
  }
  await assert.rejects(lstat(output), { code: "ENOENT" });
}

// exercise genuine package files
async function main() {
  assert.ok(nodeOnly || process.argv[2], "native binary path is required");
  const privateRoot = join(repository, ".weather-data");
  await mkdir(privateRoot, { recursive: true, mode: 0o700 });
  const root = await mkdtemp(join(privateRoot, "native-wind-requalify-oracle-"));
  const outsideRoot = await mkdtemp(join(tmpdir(), "native-wind-requalify-outside-"));
  try {
    const empty = await buildWindRequalifyPair(root, {
      date: "2026-10-05", name: "empty", suffix: "a",
      validAt: "2026-10-05T19:00:00.000000Z",
    });
    const populated = await buildWindRequalifyPair(root, {
      date: "2026-10-07", issued: true, name: "populated", populated: true, suffix: "b",
      validAt: "2026-10-07T19:00:00.000000Z",
    });
    const raw = await buildWindRequalifyPair(root, {
      date: "2026-10-09", name: "raw", populated: true, suffix: "c",
      validAt: "2026-10-09T19:00:00.000000Z",
    });
    const before = await snapshotPackages(root);

    // reject parse and matched-package errors before output effects
    for (const argv of [
      [], ["not-a-command"], ["wind-requalify", "--forecast-package"],
      ["wind-requalify"], ["wind-requalify", "--forecast-package", "forecast-empty"],
    ]) {
      compareError(root, argv);
    }
    const emptyArgv = [
      "wind-requalify", "--forecast-package", "forecast-empty",
      "--adjustment-package", "adjustment-empty", "--source-revision", revision,
    ];
    const emptyReport = await compareReport(root, emptyArgv, "empty");
    assert.equal(emptyReport.report.family.servingIdentitySha256, activeBundle);
    assert.equal(emptyReport.report.pairReviews.length, 13);
    assert.ok(emptyReport.report.pairReviews.every((review) => review.rowCount === 0));

    // preserve the predecessor's admitted-contract versus provider-adapter gap
    const rawReport = await compareReport(root, [
      "wind-requalify", "--forecast-package", "forecast-raw",
      "--adjustment-package", "adjustment-raw", "--source-revision", revision,
    ], "raw");
    assert.equal(rawReport.report.family.support.targetRowCount, 0);
    assert.ok(rawReport.report.pairReviews.every((review) => review.rowCount === 0));

    // exercise genuine issued evidence and regional targets
    const populatedArgv = [
      "wind-requalify", "--forecast-package", "forecast-populated",
      "--adjustment-package", "adjustment-populated", "--source-revision", revision,
    ];
    const populatedReport = await compareReport(root, populatedArgv, "populated");
    assert.equal(populatedReport.report.family.servingIdentitySha256, activeBundle);
    assert.equal(populatedReport.report.family.evidenceClass, "as_issued");
    assert.equal(populatedReport.report.family.qualificationState, "pending_support");
    assert.equal(populatedReport.report.family.support.targetRowCount, 2);
    assert.equal(populatedReport.report.family.support.rowCount, 2);

    // compose reverse package arguments into deterministic date order
    const reverse = await compareReport(root, [
      "wind-requalify",
      "--forecast-package", "forecast-populated",
      "--forecast-package", "forecast-empty",
      "--adjustment-package", "adjustment-populated",
      "--adjustment-package", "adjustment-empty",
      "--source-revision", revision,
    ], "reverse");
    assert.equal(reverse.report.inputs.localDateFrom, "2026-10-05");
    assert.equal(reverse.report.inputs.localDateTo, "2026-10-07");
    assert.equal(reverse.report.family.support.targetRowCount, 2);

    compareError(root, [
      ...populatedArgv.slice(0, -2), "--source-revision", "abc1234",
      "--output", "invalid-revision.json",
    ], /source revision is invalid/u);
    await assert.rejects(lstat(join(root, "invalid-revision.json")), { code: "ENOENT" });

    // prove exclusive publication preserves existing bytes
    compareError(root, [...populatedArgv, "--output", populatedReport.output], /EEXIST/u);
    assert.deepEqual(await readFile(join(root, populatedReport.output)), populatedReport.bytes);

    // reject paths outside private roots and unsafe ancestors
    await rejectOutput(root, populatedArgv, join(outsideRoot, "outside.json"));
    const linked = join(root, "linked-output");
    await symlink(outsideRoot, linked, "dir");
    await rejectOutput(root, populatedArgv, join(linked, "linked.json"));
    const shared = join(root, "shared-output");
    await mkdir(shared, { mode: 0o700 });
    await chmod(shared, 0o755);
    await rejectOutput(root, populatedArgv, join(shared, "shared.json"));
    assert.deepEqual(await readdir(outsideRoot), []);
    assert.deepEqual(await snapshotPackages(root), before);

    process.stdout.write(`${JSON.stringify({
      actualProcess: !nodeOnly,
      activeBundle,
      clockAlignedBytesParity: true,
      dedicatedCommandOnly: nodeOnly ? null : !sharedMode,
      emptyForecastRows: empty.rowCount,
      exactBytesParity: nodeOnly ? null : true,
      exclusiveNoReplace: true,
      immutableInputs: true,
      nativeCompared: !nodeOnly,
      noFailureWrites: true,
      outputMode: "0600",
      populatedForecastRows: populated.rowCount,
      rawForecastRows: raw.rowCount,
      reportBytes: populatedReport.bytes.length,
      reportSha256: sha256(populatedReport.bytes),
      reversePairComposition: true,
      productionCounterfactualRows: 0,
      predecessorAdapterMismatch: "forecast-daily/v4 vs open-meteo-forecast-daily/v4",
      targetRowCount: populatedReport.report.family.support.targetRowCount,
    })}\n`);
  } finally {
    // remove only the two bounded fixture roots
    await Promise.all([
      rm(root, { recursive: true, force: true }),
      rm(outsideRoot, { recursive: true, force: true }),
    ]);
  }
}

await main();
