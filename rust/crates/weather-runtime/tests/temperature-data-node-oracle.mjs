// Process-backed differential for the native and original temperature-data commands.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, mkdtemp, readFile, readdir, rm } from "node:fs/promises";
import { join, resolve } from "node:path";

import { buildTemperatureDataPair } from "./temperature-data-fixture.mjs";

const repository = resolve(import.meta.dirname, "../../../..");
const original = join(repository, "apps/worker/dist/forecast-adjustment-performance-cli.js");
const nodeOnly = process.argv[2] === "--node-only";
const native = nodeOnly ? null : resolve(process.argv[2] ?? "");
const sharedMode = process.argv[3] === "--shared";

// hash one exact output population
function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

// run one bounded offline child process
function run(executable, argv, cwd) {
  const result = spawnSync(executable, argv, {
    cwd, encoding: "utf8", maxBuffer: 2 * 1024 * 1024, timeout: 30_000,
  });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
}

// snapshot fixture file names and bytes without following unknown paths
async function snapshotTree(root, relative = "") {
  const result = [];
  const names = (await readdir(join(root, relative), { withFileTypes: true }))
    .sort((left, right) => left.name.localeCompare(right.name));

  // hash every regular fixture file recursively
  for (const entry of names) {
    const child = join(relative, entry.name);
    // descend only into fixture directories
    if (entry.isDirectory()) {
      result.push(...await snapshotTree(root, child));
    } else {
      assert.equal(entry.isFile(), true);
      result.push([child, sha256(await readFile(join(root, child)))]);
    }
  }
  return result;
}

// require exact process parity without accepting partial stdout
function compare(root, argv, expectedStatus = 0) {
  const nodeResult = run(process.execPath, [original, ...argv], root);
  assert.equal(nodeResult.status, expectedStatus, nodeResult.stderr);
  // compare the candidate only when supplied
  if (!nodeOnly) {
    const nativeResult = run(native, argv, root);
    assert.equal(nativeResult.status, expectedStatus, nativeResult.stderr);
    assert.equal(nativeResult.stdout, nodeResult.stdout);
    assert.equal(nativeResult.stderr, nodeResult.stderr);
  }
  return nodeResult;
}

// exercise real package files through both dedicated processes
async function main() {
  assert.ok(nodeOnly || process.argv[2], "native binary path is required");
  const privateRoot = join(repository, ".weather-data");
  await mkdir(privateRoot, { recursive: true, mode: 0o700 });
  const root = await mkdtemp(join(privateRoot, "native-temperature-data-oracle-"));
  try {
    const first = await buildTemperatureDataPair(root, {
      date: "2026-10-08", name: "first", suffix: "a",
      validAt: "2026-10-08T13:00:00.000000Z",
    });
    const second = await buildTemperatureDataPair(root, {
      date: "2026-10-10", name: "second", suffix: "b",
      validAt: "2026-10-10T13:00:00.000000Z",
    });
    await buildTemperatureDataPair(root, {
      date: "2026-10-12", name: "missing-run", omitRun: true, suffix: "c",
      validAt: "2026-10-12T13:00:00.000000Z",
    });
    await buildTemperatureDataPair(root, {
      date: "2026-10-14", name: "unicode-revision", suffix: "d",
      unicodeRevision: true, validAt: "2026-10-14T13:00:00.000000Z",
    });
    await buildTemperatureDataPair(root, {
      additionalAsciiRevision: true, date: "2026-10-16",
      name: "unicode-multi-revision", suffix: "e", unicodeRevision: true,
      validAt: "2026-10-16T13:00:00.000000Z",
    });
    const before = await snapshotTree(root);

    // reject argument failures before opening package owners
    for (const argv of [[], ["not-a-command"], ["temperature-data", "--forecast-package"],
      ["temperature-data"], ["temperature-data", "--forecast-package", "forecast-first"]]) {
      compare(root, argv, 1);
    }
    const singleArgv = [
      "temperature-data", "--forecast-package", "forecast-first",
      "--adjustment-package", "adjustment-first",
    ];
    const single = compare(root, singleArgv);
    assert.equal(single.stderr, "");
    assert.ok(single.stdout.endsWith("\n"));
    assert.equal(single.stdout.endsWith("\n\n"), false);
    const document = JSON.parse(single.stdout);
    assert.equal(document.rows.length, 1);
    assert.equal(document.rows[0].actualTemperatureC, 11);
    assert.equal(document.rows[0].targetMaxReceiptAt, "2026-10-08T14:00:00.000Z");
    assert.equal(document.rows[0].scoredPairMetadata.evidenceClass,
      "retrospective_counterfactual");
    assert.equal(document.rows[0].recordedRuntimeResult, null);
    assert.deepEqual(document.actualServingFallbacks, []);
    assert.equal(document.inputs.forecastTrainingManifestSha256,
      first.forecastManifestSha256);

    // compose reverse argument order into deterministic disjoint date order
    const reverse = compare(root, [
      "temperature-data",
      "--forecast-package", "forecast-second",
      "--forecast-package", "forecast-first",
      "--adjustment-package", "adjustment-second",
      "--adjustment-package", "adjustment-first",
    ]);
    const composed = JSON.parse(reverse.stdout);
    assert.equal(composed.rows.length, 2);
    assert.deepEqual(composed.rows.map((row) => row.validAt.slice(0, 10)),
      ["2026-10-08", "2026-10-10"]);
    assert.equal(second.adjustmentRows, 3);

    // reject a verified hour that lacks its immutable run without stdout bytes
    const missingRun = compare(root, [
      "temperature-data", "--forecast-package", "forecast-missing-run",
      "--adjustment-package", "adjustment-missing-run",
    ], 1);
    assert.equal(missingRun.stdout, "");
    assert.match(missingRun.stderr, /temperature hour is missing its immutable run/u);

    // preserve exact singleton unicode parity because no locale comparison is needed
    const unicodeSingletonArgv = [
      "temperature-data", "--forecast-package", "forecast-unicode-revision",
      "--adjustment-package", "adjustment-unicode-revision",
    ];
    const unicodeSingleton = compare(root, unicodeSingletonArgv);
    assert.equal(JSON.parse(unicodeSingleton.stdout).rows.length, 1);

    // keep the finite native collation profile explicit instead of faking unicode weights
    const unicodeMultiArgv = [
      "temperature-data", "--forecast-package", "forecast-unicode-multi-revision",
      "--adjustment-package", "adjustment-unicode-multi-revision",
    ];
    const unicodeNode = run(process.execPath, [original, ...unicodeMultiArgv], root);
    assert.equal(unicodeNode.status, 0, unicodeNode.stderr);
    assert.ok(unicodeNode.stdout.endsWith("\n"));
    // prove the candidate fails closed without partial stdout
    if (!nodeOnly) {
      const unicodeNative = run(native, unicodeMultiArgv, root);
      assert.equal(unicodeNative.status, 1);
      assert.equal(unicodeNative.stdout, "");
      assert.match(unicodeNative.stderr,
        /temperature target locale collation is unsupported/u);
    }
    assert.deepEqual(await snapshotTree(root), before);
    process.stdout.write(`${JSON.stringify({
      actualProcess: !nodeOnly,
      dedicatedCommandOnly: nodeOnly ? null : !sharedMode,
      exactStdoutBytesParity: nodeOnly ? null : true,
      immutableInputs: true,
      missingRunParity: nodeOnly ? null : true,
      nativeCompared: !nodeOnly,
      noOutputFiles: true,
      regionalTarget: document.rows[0].actualTemperatureC,
      reversePairComposition: true,
      revisionEvidence: document.rows[0].targetMaxReceiptAt,
      rowCount: composed.rows.length,
      stdoutBytes: Buffer.byteLength(single.stdout),
      stdoutSha256: sha256(single.stdout),
      trailingLf: true,
      singletonUnicodeParity: nodeOnly ? null : true,
      unsupportedUnicodeFailsClosed: nodeOnly ? null : true,
    })}\n`);
  } finally {
    // remove only the bounded disposable fixture root
    await rm(root, { recursive: true, force: true });
  }
}

await main();
