// Process-backed differential for the real native and original scorecard creators.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { lstat, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

import { families } from "./scorecard-oracle-fixtures.mjs";

const repository = resolve(import.meta.dirname, "../../../..");
const original = join(repository, "apps/worker/dist/forecast-adjustment-performance-cli.js");
const nodeOnly = process.argv[2] === "--node-only";
const native = nodeOnly ? null : resolve(process.argv[2] ?? "");
const sharedMode = process.argv[3] === "--shared";
const prefix = "forecast adjustment performance failed: ";
const sourceRevision = "1".repeat(40);
const ignoredWrapperBytes = 512 * 1_024 + 1;

// hash one exact retained file population
function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

// sort only ordinary JSON objects recursively
function canonicalize(value) {
  // preserve array ordering while canonicalizing each member
  if (Array.isArray(value)) {
    return value.map(canonicalize);
  }
  // sort every plain object by its string key
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort().map((key) =>
      [key, canonicalize(value[key])],
    ));
  }
  return value;
}

// serialize the original deterministic JSON framing
function canonicalJson(value) {
  return `${JSON.stringify(canonicalize(value))}\n`;
}

// run one bounded offline child process
function run(executable, argv, cwd) {
  const result = spawnSync(executable, argv, {
    cwd,
    encoding: "utf8",
    maxBuffer: 2 * 1_024 * 1_024,
    timeout: 30_000,
  });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
}

// run the original command through its installed entry point
function runOriginal(argv, cwd) {
  return run(process.execPath, [original, ...argv], cwd);
}

// run the dedicated native command when this is a differential pass
function runNative(argv, cwd) {
  assert.notEqual(native, null, "native binary path is required");
  return run(native, argv, cwd);
}

// run the original exported runner with only its process clock fixed
function runClockAlignedOriginal(argv, now, cwd) {
  return run(process.execPath, [
    "--input-type=module",
    "--eval",
    `import {runForecastAdjustmentPerformanceCli} from ${JSON.stringify(pathToFileURL(original).href)};
     await runForecastAdjustmentPerformanceCli(JSON.parse(process.argv[1]), {
       now: () => new Date(process.argv[2]),
     });`,
    JSON.stringify(argv),
    now,
  ], cwd);
}

// preserve the original timestamp normalization for createdAtUtc
function normalizedCutoff(value) {
  const parsed = Date.parse(value);
  assert.ok(Number.isFinite(parsed));
  const fraction = /\.(\d+)(?:Z|[+-])/u.exec(value)?.[1] ?? "";
  const remainder = /[1-9]/u.test(fraction.slice(3));
  return new Date(parsed + Number(remainder)).toISOString();
}

// write one exact JSON fixture with private file permissions
async function writeJson(root, name, value) {
  const bytes = Buffer.from(`${JSON.stringify(value)}\n`);
  await writeFile(join(root, name), bytes, { mode: 0o600 });
  return { bytes, name };
}

// materialize one exact forecast and adjustment manifest pair
async function writeManifestPair(root, label, forecast, adjustment) {
  const forecastFile = await writeJson(root, `${label}-forecast.json`, forecast);
  const adjustmentFile = await writeJson(root, `${label}-adjustment.json`, adjustment);
  return {
    adjustmentHash: sha256(adjustmentFile.bytes),
    adjustmentPath: adjustmentFile.name,
    forecastHash: sha256(forecastFile.bytes),
    forecastPath: forecastFile.name,
    from: forecast.fromLocalDate,
    targetCutoffAt: normalizedCutoff(forecast.createdAtUtc),
    to: forecast.toLocalDate,
    watermark: adjustment.edgeEvidence.watermarkSha256,
  };
}

// compose the original chronological package identity from exact pair bytes
function publicationInputs(pairs) {
  const chronological = [...pairs].sort((left, right) => left.from.localeCompare(right.from));
  const first = chronological[0];
  assert.notEqual(first, undefined);
  // retain direct hashes for the ordinary one-pair publication
  if (chronological.length === 1) {
    return {
      adjustmentEvidenceManifestSha256: first.adjustmentHash,
      adjustmentEvidenceWatermarkSha256: first.watermark,
      forecastTrainingManifestSha256: first.forecastHash,
      localDateFrom: first.from,
      localDateTo: first.to,
      targetCutoffAt: first.targetCutoffAt,
    };
  }
  return {
    adjustmentEvidenceManifestSha256: sha256(canonicalJson(
      chronological.map((pair) => pair.adjustmentHash),
    )),
    adjustmentEvidenceWatermarkSha256: sha256(canonicalJson(
      chronological.map((pair) => pair.watermark),
    )),
    forecastTrainingManifestSha256: sha256(canonicalJson(
      chronological.map((pair) => pair.forecastHash),
    )),
    localDateFrom: first.from,
    localDateTo: chronological.at(-1).to,
    targetCutoffAt: chronological.map((pair) => pair.targetCutoffAt).sort().at(-1),
  };
}

// write the three genuine family wrappers around one immutable input identity
async function writeReports(root, label, inputs, options = {}) {
  const cards = families();
  const paths = {};
  const bytes = {};
  // retain exact wrapper bytes independently for every family digest
  for (const family of ["temperature", "wind", "rain"]) {
    const reportInputs = options.inputsByFamily?.[family] ?? inputs;
    const wrapper = {
      contractVersion: "forecast-adjustment-performance-report/v1",
      family: cards[family],
      generatedAt: "2026-10-09T12:00:00.000Z",
      inputs: reportInputs,
      siteKey: "ballydidean",
      sourceRevision,
    };
    // prove creation has no verifier-only input ceiling through an ignored wrapper member
    if (options.oversizedFamily === family) {
      wrapper.ignoredWrapperPadding = "x".repeat(ignoredWrapperBytes);
    }
    const file = await writeJson(root, `${label}-${family}.json`, wrapper);
    paths[family] = file.name;
    bytes[family] = file.bytes;
  }
  return { bytes, cards, paths };
}

// build the original repeated manifest and singleton report options
function scorecardArgv(pairs, reports, output) {
  const argv = ["scorecard"];
  // preserve the caller-selected pair order for chronology tests
  for (const pair of pairs) {
    argv.push("--forecast-manifest", pair.forecastPath);
    argv.push("--adjustment-manifest", pair.adjustmentPath);
  }
  argv.push(
    "--temperature-report", reports.paths.temperature,
    "--wind-report", reports.paths.wind,
    "--rain-report", reports.paths.rain,
    "--output", output,
  );
  return argv;
}

// require one successful silent creator process
function assertSuccess(result) {
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, "");
  assert.equal(result.stderr, "");
}

// inspect one canonical private scorecard result
async function inspectOutput(root, output, expectedInputs, reports) {
  const path = join(root, output);
  const bytes = await readFile(path);
  const scorecard = JSON.parse(bytes);
  assert.deepEqual(bytes, Buffer.from(canonicalJson(scorecard)));
  assert.equal((await lstat(path)).mode & 0o777, 0o600);
  assert.deepEqual(scorecard.families, {
    rain: reports.cards.rain,
    temperature: reports.cards.temperature,
    wind: reports.cards.wind,
  });
  assert.deepEqual(scorecard.inputs, {
    ...expectedInputs,
    reportSha256s: {
      rain: sha256(reports.bytes.rain),
      temperature: sha256(reports.bytes.temperature),
      wind: sha256(reports.bytes.wind),
    },
    sourceRevision,
  });
  assert.equal(
    scorecard.validThrough,
    new Date(Date.parse(scorecard.generatedAt) + 7 * 86_400_000).toISOString(),
  );
  return { bytes, scorecard };
}

// compare actual process creation and exact clock-aligned original bytes
async function verifySuccessfulScenario(root, label, pairs, expectedInputs, reports) {
  const actualOutput = `${label}-node-actual.json`;
  const actualArgv = scorecardArgv(pairs, reports, actualOutput);
  const actualResult = runOriginal(actualArgv, root);
  assertSuccess(actualResult);
  const actual = await inspectOutput(root, actualOutput, expectedInputs, reports);

  const actualAlignedOutput = `${label}-node-actual-clock.json`;
  const actualAligned = runClockAlignedOriginal(
    scorecardArgv(pairs, reports, actualAlignedOutput),
    actual.scorecard.generatedAt,
    root,
  );
  assertSuccess(actualAligned);
  assert.deepEqual(await readFile(join(root, actualAlignedOutput)), actual.bytes);

  // finish fixture-only validation without manufacturing a native result
  if (nodeOnly) {
    return;
  }
  const nativeOutput = `${label}-native.json`;
  const nativeResult = runNative(scorecardArgv(pairs, reports, nativeOutput), root);
  assertSuccess(nativeResult);
  const nativeScorecard = await inspectOutput(root, nativeOutput, expectedInputs, reports);
  assert.deepEqual({
    ...actual.scorecard,
    generatedAt: nativeScorecard.scorecard.generatedAt,
    validThrough: nativeScorecard.scorecard.validThrough,
  }, nativeScorecard.scorecard);

  const nativeAlignedOutput = `${label}-node-native-clock.json`;
  const nativeAligned = runClockAlignedOriginal(
    scorecardArgv(pairs, reports, nativeAlignedOutput),
    nativeScorecard.scorecard.generatedAt,
    root,
  );
  assertSuccess(nativeAligned);
  assert.deepEqual(
    await readFile(join(root, nativeAlignedOutput)),
    nativeScorecard.bytes,
    `${label} native scorecard differs from exact clock-aligned original bytes`,
  );
}

// prove one closed original failure before requiring exact native parity
async function verifyFailure(root, argv, expectedMessage, absentOutput) {
  const originalResult = runOriginal(argv, root);
  assert.equal(originalResult.status, 1);
  assert.equal(originalResult.stdout, "");
  assert.equal(originalResult.stderr, `${prefix}${expectedMessage}\n`);
  // compare the actual native process unless this is the fixture-only pass
  if (!nodeOnly) {
    const nativeResult = runNative(argv, root);
    assert.equal(nativeResult.status, originalResult.status);
    assert.equal(nativeResult.stdout, originalResult.stdout);
    assert.equal(nativeResult.stderr, originalResult.stderr);
  }
  // require validation failures to leave their selected result absent
  if (absentOutput !== undefined) {
    await assert.rejects(lstat(join(root, absentOutput)), { code: "ENOENT" });
  }
}

// retain selected immutable input bytes and modes around every process
async function snapshotInputs(root, names) {
  const snapshot = [];
  // capture each explicitly selected input without observing output membership
  for (const name of [...new Set(names)].sort()) {
    const path = join(root, name);
    const metadata = await lstat(path);
    const bytes = await readFile(path);
    snapshot.push({ hash: sha256(bytes), mode: metadata.mode & 0o777, name, size: bytes.length });
  }
  return snapshot;
}

// compare real creators over genuine single, composed, and rejected publications
async function main() {
  assert.ok(nodeOnly || process.argv[2], "native binary path is required");
  const privateRoot = join(repository, ".weather-data");
  await mkdir(privateRoot, { recursive: true, mode: 0o700 });
  const root = await mkdtemp(join(privateRoot, "native-scorecard-oracle-"));
  const outsideRoot = await mkdtemp(join(tmpdir(), "native-scorecard-oracle-outside-"));
  try {
    const early = await writeManifestPair(root, "early", {
      createdAtUtc: "2026-10-07T03:00:00.123456-0700",
      fromLocalDate: "2026-10-07",
      marker: "early-forecast",
      toLocalDate: "2026-10-07",
    }, {
      edgeEvidence: { watermarkSha256: "2".repeat(64) },
      fromLocalDate: "2026-10-07",
      marker: "early-adjustment",
      toLocalDate: "2026-10-07",
    });
    const late = await writeManifestPair(root, "late", {
      createdAtUtc: "2026-10-08T05:00:00.987654-05:00",
      fromLocalDate: "2026-10-08",
      marker: "late-forecast",
      toLocalDate: "2026-10-08",
    }, {
      edgeEvidence: { watermarkSha256: "3".repeat(64) },
      fromLocalDate: "2026-10-08",
      marker: "late-adjustment",
      toLocalDate: "2026-10-08",
    });
    assert.notEqual(early.forecastHash, late.forecastHash);
    assert.notEqual(early.adjustmentHash, late.adjustmentHash);
    assert.equal(early.targetCutoffAt, "2026-10-07T10:00:00.124Z");
    assert.equal(late.targetCutoffAt, "2026-10-08T10:00:00.988Z");

    const singleInputs = publicationInputs([early]);
    const singleReports = await writeReports(root, "single", singleInputs, {
      oversizedFamily: "temperature",
    });
    assert.ok(singleReports.bytes.temperature.length > ignoredWrapperBytes);
    const multiInputs = publicationInputs([early, late]);
    const multiReports = await writeReports(root, "multi", multiInputs);
    const malformedInvalidEscape = "malformed-invalid-escape.json";
    // retain one private malformed input for exact ordinary escape diagnostics
    await writeFile(join(root, malformedInvalidEscape), '{"a":"\\x"}', { mode: 0o600 });
    const immutableNames = [
      early.forecastPath,
      early.adjustmentPath,
      late.forecastPath,
      late.adjustmentPath,
      ...Object.values(singleReports.paths),
      ...Object.values(multiReports.paths),
      malformedInvalidEscape,
    ];
    const before = await snapshotInputs(root, immutableNames);

    await verifySuccessfulScenario(root, "single", [early], singleInputs, singleReports);
    await verifySuccessfulScenario(root, "multi", [late, early], multiInputs, multiReports);

    await verifyFailure(root, [], "forecast adjustment performance command is required");
    await verifyFailure(
      root,
      ["not-a-command"],
      "unsupported forecast adjustment performance command: not-a-command",
    );
    await verifyFailure(
      root,
      ["scorecard", "--temperature-report"],
      "forecast adjustment performance options are invalid",
    );

    const malformedReports = {
      ...singleReports,
      paths: { ...singleReports.paths, temperature: malformedInvalidEscape },
    };
    await verifyFailure(
      root,
      scorecardArgv([early], malformedReports, "malformed-output.json"),
      "Bad escaped character in JSON at position 7 (line 1 column 8)",
      "malformed-output.json",
    );

    const staleInputs = { ...singleInputs, forecastTrainingManifestSha256: "0".repeat(64) };
    const staleReports = await writeReports(root, "stale", staleInputs);
    await verifyFailure(
      root,
      scorecardArgv([early], staleReports, "stale-output.json"),
      "family reports are stale or do not match publication manifests",
      "stale-output.json",
    );

    const mixedReports = await writeReports(root, "mixed", singleInputs, {
      inputsByFamily: {
        wind: { ...singleInputs, adjustmentEvidenceWatermarkSha256: "9".repeat(64) },
      },
    });
    await verifyFailure(
      root,
      scorecardArgv([early], mixedReports, "mixed-output.json"),
      "family reports do not bind the same input snapshot",
      "mixed-output.json",
    );

    const overlap = await writeManifestPair(root, "overlap", {
      createdAtUtc: "2026-10-08T10:00:00.000Z",
      fromLocalDate: "2026-10-07",
      marker: "overlap-forecast",
      toLocalDate: "2026-10-08",
    }, {
      edgeEvidence: { watermarkSha256: "4".repeat(64) },
      fromLocalDate: "2026-10-07",
      marker: "overlap-adjustment",
      toLocalDate: "2026-10-08",
    });
    await verifyFailure(
      root,
      scorecardArgv([early, overlap], multiReports, "overlap-output.json"),
      "publication manifest date intervals overlap",
      "overlap-output.json",
    );

    const outside = join(outsideRoot, "outside.json");
    await verifyFailure(
      root,
      scorecardArgv([early], singleReports, outside),
      "performance output is outside private research storage",
    );
    await assert.rejects(lstat(outside), { code: "ENOENT" });

    const duplicate = "duplicate.json";
    const duplicateBytes = Buffer.from("preserve-existing-scorecard\n");
    await writeFile(join(root, duplicate), duplicateBytes, { mode: 0o600 });
    await verifyFailure(
      root,
      scorecardArgv([early], singleReports, duplicate),
      `EEXIST: file already exists, open '${join(root, duplicate)}'`,
    );
    assert.deepEqual(await readFile(join(root, duplicate)), duplicateBytes);
    assert.equal((await lstat(join(root, duplicate))).mode & 0o777, 0o600);

    // prove the dedicated native entry point exposes no verifier or report verbs
    if (!nodeOnly && !sharedMode) {
      for (const command of ["verify-scorecard", "rain-evaluate", "temperature-data"]) {
        const result = runNative([command], root);
        assert.equal(result.status, 1);
        assert.equal(result.stdout, "");
        assert.equal(
          result.stderr,
          `${prefix}unsupported forecast adjustment performance command: ${command}\n`,
        );
      }
    }

    assert.deepEqual(await snapshotInputs(root, immutableNames), before);
    process.stdout.write(`${JSON.stringify({
      actualProcess: true,
      clockAlignedOriginalBytes: true,
      dedicatedCommandOnly: nodeOnly ? null : !sharedMode,
      exactBytesParity: nodeOnly ? null : true,
      exclusiveNoReplace: true,
      ignoredWrapperBytes,
      multiPairReverseOrder: true,
      nativeCompared: !nodeOnly,
      noFailureWrites: true,
      ordinaryInvalidEscapeDiagnosticParity: nodeOnly ? null : true,
      originalExecutable: original,
      outputMode: "0600",
      compactExplicitOffsetCutoff: true,
      submillisecondOffsetCutoff: true,
      unboundedCreationInput: nodeOnly ? null : true,
    })}\n`);
  } finally {
    // remove only the two bounded disposable fixture roots
    await rm(root, { force: true, recursive: true });
    await rm(outsideRoot, { force: true, recursive: true });
  }
}

await main();
