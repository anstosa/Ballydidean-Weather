import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { constants } from "node:fs";
import { chmod, copyFile, lstat, mkdir, mkdtemp, readFile, rm, symlink } from "node:fs/promises";
import { tmpdir } from "node:os";
import { basename, dirname, isAbsolute, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import {
  createLongSparseSnapshot,
  createShortSnapshot,
} from "./snapshot-evaluate-fixtures.mjs";

const binary = process.argv[2];
const scratchBase = resolve(process.argv[3] ?? tmpdir());

// require one exact executable path and existing private-fixture parent
if (binary === undefined || !isAbsolute(binary)) {
  throw new Error("native snapshot evaluator path must be absolute");
}
const scratchMetadata = await lstat(scratchBase);

// refuse a nondirectory scratch owner
if (!scratchMetadata.isDirectory() || scratchMetadata.isSymbolicLink()) {
  throw new Error("snapshot evaluator scratch base must be a directory");
}

const root = await mkdtemp(join(scratchBase, "weather-snapshot-native-oracle-"));
const genericFailure = "forecast-adjustment evaluation failed\n";
const repository = fileURLToPath(new URL("../../../", import.meta.url));
const originalEntry = "apps/worker/dist/forecast-adjustment-evaluate-cli.js";
const nativeEntry = join(root, "bin/weather-snapshot-evaluate");
const callerDirectory = join(root, "caller");

// give both unmodified entrypoints their expected layout without invoking a build
async function stageCommands() {
  await mkdir(dirname(join(root, originalEntry)), { recursive: true });
  await copyFile(join(repository, originalEntry), join(root, originalEntry));
  await copyFile(join(repository, "apps/worker/package.json"), join(root, "apps/worker/package.json"));
  await symlink(join(repository, "node_modules"), join(root, "node_modules"), "dir");
  await mkdir(dirname(nativeEntry));
  await mkdir(callerDirectory);
  const site = "config/sites/ballydidean.json";
  await mkdir(dirname(join(root, site)), { recursive: true });
  await copyFile(join(repository, site), join(root, site));
  const nativeMetadata = await lstat(binary);
  assert.ok(nativeMetadata.isFile() && nativeMetadata.size <= 384 * 1024 * 1024);
  // prefer a copy-on-write clone when the two paths share a filesystem
  await copyFile(binary, nativeEntry, constants.COPYFILE_FICLONE);
  await chmod(nativeEntry, 0o700);
}

// exercise an actual entrypoint without treating its documented exit two as an exception
async function runEvaluator(engine, snapshot, outputLeaf) {
  const [executable, ...entry] = engine === "node" ? [process.execPath, join(root, originalEntry)] : [nativeEntry];
  const child = spawn(
    executable,
    [
      ...entry,
      "--snapshot",
      `.weather-data/${basename(snapshot)}`,
      "--output",
      `.weather-models/${outputLeaf}`,
    ],
    { cwd: callerDirectory, env: { PATH: "/usr/bin:/bin" }, stdio: ["ignore", "pipe", "pipe"] },
  );
  let stdout = "";
  let stderr = "";
  child.stdout.on("data", (chunk) => {
    stdout += chunk;
  });
  child.stderr.on("data", (chunk) => {
    stderr += chunk;
  });
  const timeout = setTimeout(() => child.kill("SIGKILL"), 20_000);
  timeout.unref();
  const [exitCode, signal] = await once(child, "close");
  clearTimeout(timeout);
  assert.equal(signal, null, `${engine} snapshot evaluator ended by ${String(signal)}`);
  return { exitCode, stderr, stdout };
}

// compare one manifest-insufficient result and both immutable report files
async function verifyInsufficient(label, snapshot, failedGates) {
  const nodeLeaf = `node-${label}`;
  const rustLeaf = `rust-${label}`;
  const original = await runEvaluator("node", snapshot, nodeLeaf);
  const native = await runEvaluator("rust", snapshot, rustLeaf);
  assert.deepEqual(native, original);
  assert.equal(original.exitCode, 2);
  assert.equal(original.stderr, "");
  const result = JSON.parse(original.stdout);
  assert.equal(result.state, "insufficient_data");
  assert.equal(result.exitCode, 2);
  assert.deepEqual(result.failedGates, failedGates);
  assert.equal(result.outputFile, "insufficient-data.json");
  const nodeFile = await readFile(
    join(root, ".weather-models", nodeLeaf, result.outputFile),
  );
  const rustFile = await readFile(
    join(root, ".weather-models", rustLeaf, result.outputFile),
  );
  assert.equal(nodeFile.toString(), original.stdout);
  assert.deepEqual(rustFile, nodeFile);
  const originalReplay = await runEvaluator("node", snapshot, nodeLeaf);
  const nativeReplay = await runEvaluator("rust", snapshot, rustLeaf);
  assert.deepEqual(nativeReplay, originalReplay);
  assert.deepEqual(originalReplay, {
    exitCode: 1,
    stderr: genericFailure,
    stdout: "",
  });
  // retain both immutable first publications after the refused exact replay
  assert.deepEqual(
    await readFile(join(root, ".weather-models", nodeLeaf, result.outputFile)),
    nodeFile,
  );
  assert.deepEqual(
    await readFile(join(root, ".weather-models", rustLeaf, result.outputFile)),
    rustFile,
  );
  return {
    failedGates,
    manifestSha256: basename(snapshot),
    outputBytes: nodeFile.byteLength,
    replayRefusedWithoutChange: true,
  };
}

// require the ordinary sufficient local path to retain the predecessor refusal
async function verifyDurableRetentionRefusal(snapshot) {
  const original = await runEvaluator("node", snapshot, "node-sufficient");
  const native = await runEvaluator("rust", snapshot, "rust-sufficient");
  assert.deepEqual(native, original);
  assert.deepEqual(original, {
    exitCode: 1,
    stderr: genericFailure,
    stdout: "",
  });
  return { manifestSha256: basename(snapshot), refusal: "durable_external_retention" };
}

try {
  await stageCommands();
  const short = await createShortSnapshot(root);
  const sparse = await createLongSparseSnapshot(root, {
    envelopeDays: 450,
    liveV4DateCount: 7,
  });
  const sufficient = await createLongSparseSnapshot(root);
  const results = [
    await verifyInsufficient("short", short.snapshot, [
      "epoch_402_local_dates",
      "network_330_local_dates",
    ]),
    await verifyInsufficient("sparse-live-v4", sparse, [
      "network_330_local_dates",
    ]),
    await verifyDurableRetentionRefusal(sufficient),
  ];
  console.log(JSON.stringify({
    exactNodeNativeResults: 3,
    originalLocalEvaluator: true,
    callerDirectoryIndependent: true,
    results,
  }));
} finally {
  // remove only the unique root returned by this invocation's mkdtemp
  assert.ok(basename(root).startsWith("weather-snapshot-native-oracle-"));
  await rm(root, { force: true, recursive: true });
}
