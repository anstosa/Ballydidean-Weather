// aggregate actual-process differential for the shared native five-verb dispatcher.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readdir, rm } from "node:fs/promises";
import { join, resolve } from "node:path";

const repository = resolve(import.meta.dirname, "../../../..");
const original = join(repository, "apps/worker/dist/forecast-adjustment-performance-cli.js");
const candidate = resolve(process.argv[2] ?? "");
const prefix = "forecast adjustment performance failed: ";

// run one bounded child process without shell interpretation.
function run(executable, argv, cwd, timeout = 30_000) {
  const result = spawnSync(executable, argv, {
    cwd,
    encoding: "utf8",
    maxBuffer: 4 * 1024 * 1024,
    timeout,
  });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
}

// reuse a complete command-specific differential against the same shared binary.
function runCommandOracle(script) {
  const result = run(
    process.execPath,
    [join(import.meta.dirname, script), candidate, "--shared"],
    repository,
    240_000,
  );
  assert.equal(result.status, 0, `${script}: ${result.stderr}\n${result.stdout}`);
  assert.equal(result.stderr, "", `${script} emitted stderr`);
  const lines = result.stdout.trim().split("\n");
  assert.equal(lines.length, 1, `${script} did not emit one result document`);
  const evidence = JSON.parse(lines[0]);
  assert.equal(evidence.actualProcess, true);
  assert.equal(evidence.dedicatedCommandOnly, false);
  return evidence;
}

// prove common dispatcher errors match the original and produce no local output.
async function verifyCommonErrors() {
  const privateRoot = join(repository, ".weather-data");
  await mkdir(privateRoot, { recursive: true, mode: 0o700 });
  const root = await mkdtemp(join(privateRoot, "native-shared-performance-oracle-"));
  try {
    const before = await readdir(root);
    // compare common parser and dispatcher refusals
    for (const argv of [
      [],
      ["not-a-command"],
      ["scorecard", "--output"],
      ["temperature-data", "--forecast-package"],
    ]) {
      const nodeResult = run(process.execPath, [original, ...argv], root);
      const nativeResult = run(candidate, argv, root);
      assert.equal(nodeResult.status, 1);
      assert.equal(nativeResult.status, 1);
      assert.equal(nodeResult.stdout, "");
      assert.equal(nativeResult.stdout, "");
      assert.equal(nativeResult.stderr, nodeResult.stderr);
      assert.ok(nativeResult.stderr.startsWith(prefix));
    }
    assert.deepEqual(await readdir(root), before);
  } finally {
    // remove only the bounded disposable argument-error root.
    await rm(root, { recursive: true, force: true });
  }
}

// exercise every original command through one actual native process entry point.
async function main() {
  assert.ok(process.argv[2], "shared native binary path is required");
  const rain = runCommandOracle("rain-evaluate-node-oracle.mjs");
  const wind = runCommandOracle("wind-requalify-node-oracle.mjs");
  const temperature = runCommandOracle("temperature-data-node-oracle.mjs");
  const scorecard = runCommandOracle("scorecard-node-oracle.mjs");
  const verifier = runCommandOracle("verify-scorecard-node-oracle.mjs");
  await verifyCommonErrors();

  assert.equal(rain.clockAlignedBytesEqual, true);
  assert.equal(rain.nonempty.clockAlignedBytesEqual, true);
  assert.equal(wind.exactBytesParity, true);
  assert.equal(wind.targetRowCount, 2);
  assert.equal(wind.productionCounterfactualRows, 0);
  assert.equal(temperature.exactStdoutBytesParity, true);
  assert.equal(temperature.singletonUnicodeParity, true);
  assert.equal(temperature.unsupportedUnicodeFailsClosed, true);
  assert.equal(scorecard.exactBytesParity, true);
  assert.equal(scorecard.compactExplicitOffsetCutoff, true);
  assert.equal(scorecard.ordinaryInvalidEscapeDiagnosticParity, true);
  assert.equal(scorecard.unboundedCreationInput, true);
  assert.equal(verifier.rawDigestParity, true);
  assert.equal(verifier.contractDiagnosticParity, true);
  assert.equal(verifier.boundedJsonSyntaxMatrixCaseCount, 17);
  assert.equal(verifier.boundedJsonSyntaxMatrixParity, true);
  assert.equal(verifier.ordinaryInvalidEscapeDiagnosticParity, true);

  process.stdout.write(`${JSON.stringify({
    actualProcess: true,
    allFiveCommands: true,
    commonErrorParity: true,
    noCommonErrorWrites: true,
    rainReportBytes: rain.reportBytes,
    scorecardExactBytes: scorecard.exactBytesParity,
    scorecardCompactOffsetCutoff: scorecard.compactExplicitOffsetCutoff,
    temperatureStdoutBytes: temperature.stdoutBytes,
    verifierBoundedSyntaxMatrixCaseCount: verifier.boundedJsonSyntaxMatrixCaseCount,
    verifierBoundedSyntaxMatrixParity: verifier.boundedJsonSyntaxMatrixParity,
    ordinaryInvalidEscapeDiagnosticParity: true,
    windProductionCounterfactualRows: wind.productionCounterfactualRows,
    windReportBytes: wind.reportBytes,
  })}\n`);
}

await main();
