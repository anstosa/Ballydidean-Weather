#!/usr/bin/env node

import assert from "node:assert/strict";
import { access, chmod, mkdir, mkdtemp, open, readFile, readlink, readdir, rm, writeFile } from "node:fs/promises";
import { constants as fsConstants } from "node:fs";
import { spawn, spawnSync } from "node:child_process";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createRegistrationLifecycleFixture } from "../rust/crates/weather-runtime/tests/registration-lifecycle-fixture.mjs";

const SCRIPT = fileURLToPath(import.meta.url);
const REPOSITORY = resolve(dirname(SCRIPT), "..");
const EVIDENCE_ROOT = "/var/lib/weather/xweather/adjustment-evidence";
const AUTHORITY_PATH = "/opt/weather/current/deploy/state/adjustment-capture-epoch.json";
const POINTERS = new Map([
  ["current.json", "a".repeat(64)],
  ["v2-current.json", "b".repeat(64)],
  ["v2-previous.json", "c".repeat(64)],
  ["v2-pending.json", "d".repeat(64)],
]);
const MAX_OUTPUT = 1024 * 1024;
const COMMAND_DEADLINE_MS = 5_000;
const OUTER_DEADLINE_MS = 45_000;

// run a namespace setup command before the native process is permitted to start
function requireSetup(command, argv) {
  const result = spawnSync(command, argv, {
    encoding: "utf8", timeout: COMMAND_DEADLINE_MS, maxBuffer: MAX_OUTPUT,
  });
  assert.ifError(result.error);
  assert.equal(result.status, 0, `${command} failed: ${result.stderr}`);
}

// read one original valid pointer using the predecessor's ordinary file contract
async function readOriginalPointer(path) {
  const handle = await open(path, fsConstants.O_RDONLY | fsConstants.O_NOFOLLOW);
  try {
    const details = await handle.stat();
    assert.ok(details.isFile() && (details.mode & 0o777) === 0o600 && details.size <= 128);
    const pointer = JSON.parse((await handle.readFile()).toString("utf8"));
    assert.ok(pointer !== null && !Array.isArray(pointer) && typeof pointer === "object");
    assert.deepEqual(Object.keys(pointer), ["sha256"]);
    assert.match(pointer.sha256, /^[a-f0-9]{64}$/u);
    return Buffer.from(`${pointer.sha256}\n`);
  } finally {
    await handle.close();
  }
}

// execute one actual read-only native verb with only the fixture-owned process input
function runNative(binary, argv, input = Buffer.alloc(0)) {
  const result = spawnSync(binary, argv, {
    cwd: REPOSITORY,
    env: { WEATHER_ADJUSTMENT_EVIDENCE_ROOT: EVIDENCE_ROOT },
    input,
    maxBuffer: MAX_OUTPUT,
    timeout: COMMAND_DEADLINE_MS,
  });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  assert.equal(result.status, 0, result.stderr.toString("utf8"));
  assert.deepEqual(result.stderr, Buffer.alloc(0));
  return result.stdout;
}

// exercise the literal installed read paths only after all namespace identities differ
async function runInner(binary, fixture, hostNet, hostUser, hostMount, hostUid, hostGid) {
  const actual = await Promise.all([
    readlink("/proc/self/ns/net"),
    readlink("/proc/self/ns/user"),
    readlink("/proc/self/ns/mnt"),
  ]);
  assert.notEqual(actual[0], hostNet);
  assert.notEqual(actual[1], hostUser);
  assert.notEqual(actual[2], hostMount);
  // require the exact single-id mapped root rather than the initial host user namespace
  assert.equal(process.getuid(), 0);
  assert.equal(process.getgid(), 0);
  assert.deepEqual((await readFile("/proc/self/uid_map", "utf8")).trim().split(/\s+/u), ["0", hostUid, "1"]);
  assert.deepEqual((await readFile("/proc/self/gid_map", "utf8")).trim().split(/\s+/u), ["0", hostGid, "1"]);
  requireSetup("mount", ["--bind", join(fixture, "var-lib"), "/var/lib"]);
  requireSetup("mount", ["--bind", join(fixture, "opt"), "/opt"]);

  const witness = await readFile(AUTHORITY_PATH);
  const expectedNames = [...POINTERS.keys()].sort();
  assert.deepEqual((await readdir(EVIDENCE_ROOT)).sort(), expectedNames);
  // compare every normal fixed pointer with the original read-only projection
  for (const [name, hash] of POINTERS) {
    const original = await readOriginalPointer(join(EVIDENCE_ROOT, name));
    assert.deepEqual(original, Buffer.from(`${hash}\n`));
    assert.deepEqual(runNative(binary, ["read-scorecard-install-pointer", name]), original);
    assert.deepEqual(await readFile(join(EVIDENCE_ROOT, name)), Buffer.from(`{"sha256":"${hash}"}\n`));
  }
  const expectedSql = await readFile(join(fixture, "lifecycle.sql"));
  const input = await readFile(join(fixture, "lifecycle-envelope.json"));
  const expected = await readFile(join(fixture, "lifecycle-expected.json"));
  assert.deepEqual(runNative(binary, ["registration-lifecycle-status-sql-v4"]), expectedSql);
  assert.deepEqual(runNative(binary, ["project-registration-lifecycle-status-v4"], input), expected);
  assert.deepEqual(await readFile(AUTHORITY_PATH), witness);
  assert.deepEqual((await readdir(EVIDENCE_ROOT)).sort(), expectedNames);
}

// observe process and stream closure immediately after spawn
function observeClose(child) {
  return new Promise((resolveClose, rejectClose) => {
    // settle only after the process and its captured streams have closed
    child.once("close", (code, signal) => resolveClose({ code, signal }));
    // preserve a spawn failure independently of leader exit fields
    child.once("error", rejectClose);
  });
}

// bound a wait on the same registered close observation
function awaitExit(completion, deadline) {
  return new Promise((resolveExit, rejectExit) => {
    const timer = setTimeout(() => rejectExit(new Error("isolated read-only evidence smoke deadline expired")), deadline);
    // cancel the deadline when the original close observation settles
    completion.then(
      (result) => {
        clearTimeout(timer);
        resolveExit(result);
      },
      (error) => {
        clearTimeout(timer);
        rejectExit(error);
      },
    );
  });
}

// terminate only the detached isolated group, including any bounded child process
function stopGroup(child) {
  // a spawn failure has no process group to terminate
  if (child?.pid === undefined) {
    return;
  }
  try {
    process.kill(-child.pid, "SIGKILL");
  } catch (error) {
    // the exact group may already have exited during failure cleanup
    if (error.code !== "ESRCH") {
      throw error;
    }
  }
}

// prepare only a disposable source-valid operator witness and valid pointer files
async function runOuter(binaryArgument) {
  const binary = resolve(binaryArgument);
  await access(binary, fsConstants.X_OK);
  const fixture = await mkdtemp(join(tmpdir(), "weather-native-evidence-readonly-"));
  let child;
  let completion;
  let completedSuccessfully = false;
  try {
    const evidence = join(fixture, "var-lib", "weather", "xweather", "adjustment-evidence");
    const authority = join(fixture, "opt", "weather", "current", "deploy", "state");
    await mkdir(evidence, { recursive: true, mode: 0o700 });
    await mkdir(authority, { recursive: true, mode: 0o755 });
    const materials = await createRegistrationLifecycleFixture(REPOSITORY);
    const witnessPath = join(authority, "adjustment-capture-epoch.json");
    await writeFile(witnessPath, materials.witness, { flag: "wx", mode: 0o644 });
    await chmod(witnessPath, 0o644);
    await writeFile(join(fixture, "lifecycle.sql"), materials.sql, { flag: "wx", mode: 0o600 });
    await writeFile(join(fixture, "lifecycle-envelope.json"), materials.envelope, { flag: "wx", mode: 0o600 });
    await writeFile(join(fixture, "lifecycle-expected.json"), materials.expected, { flag: "wx", mode: 0o600 });
    // create only the normal fixture-owned pointer documents
    for (const [name, hash] of POINTERS) {
      await writeFile(join(evidence, name), `{"sha256":"${hash}"}\n`, { flag: "wx", mode: 0o600 });
    }
    const host = await Promise.all([
      readlink("/proc/self/ns/net"),
      readlink("/proc/self/ns/user"),
      readlink("/proc/self/ns/mnt"),
    ]);
    child = spawn("unshare", [
      "-Urnm", "--propagation", "private", "--", process.execPath, SCRIPT,
      "--inner", binary, fixture, ...host, String(process.getuid()), String(process.getgid()),
    ], { detached: true, stdio: ["ignore", "pipe", "pipe"] });
    completion = observeClose(child);
    const diagnostics = [];
    let received = 0;
    // bound combined isolated diagnostics before retaining them
    for (const stream of [child.stdout, child.stderr]) {
      stream.on("data", (chunk) => {
        received += chunk.length;
        // fail closed if an unexpected process floods the fixture diagnostics
        if (received > MAX_OUTPUT) {
          stopGroup(child);
          return;
        }
        diagnostics.push(chunk);
      });
    }
    const result = await awaitExit(completion, OUTER_DEADLINE_MS);
    assert.equal(result.signal, null);
    assert.equal(result.code, 0, Buffer.concat(diagnostics).toString("utf8"));
    assert.ok(received <= MAX_OUTPUT);
    completedSuccessfully = true;
    process.stdout.write("native-evidence-readonly-process-smoke: ok\n");
  } finally {
    // contain every exceptional path even if the detached leader has already exited
    if (child !== undefined && !completedSuccessfully) {
      stopGroup(child);
      // reuse the original close observation and retain the primary failure
      await awaitExit(completion, 2_000).catch(() => undefined);
    }
    await rm(fixture, { recursive: true, force: true });
  }
}

// admit only the fixed outer or isolated inner command grammar
if (process.argv[2] === "--inner") {
  assert.equal(process.argv.length, 10);
  await runInner(...process.argv.slice(3));
} else {
  assert.equal(process.argv.length, 3);
  await runOuter(process.argv[2]);
}
