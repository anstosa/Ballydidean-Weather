// Process-backed differential for the real native and original scorecard verifier.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtemp, readFile, readdir, rm, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

import { clockFixture, scorecardV1, scorecardV2 } from "./scorecard-oracle-fixtures.mjs";

const repository = resolve(import.meta.dirname, "../../../..");
const original = join(repository, "apps/worker/dist/forecast-adjustment-performance-cli.js");
const nodeOnly = process.argv[2] === "--node-only";
const native = nodeOnly ? null : resolve(process.argv[2] ?? "");
const sharedMode = process.argv[3] === "--shared";
const prefix = "forecast adjustment performance failed: ";
const v1MaximumBytes = 512 * 1_024;
const v2MaximumBytes = 128 * 1_024;

// hash exact retained source bytes
function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

// run one bounded offline child process
function run(executable, argv, cwd) {
  const result = spawnSync(executable, argv, {
    cwd,
    encoding: "utf8",
    maxBuffer: 1024 * 1_024,
    timeout: 30_000,
  });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
}

// pad valid JSON with insignificant bytes to one exact boundary violation
function oversized(value, length) {
  const json = Buffer.from(JSON.stringify(value));
  assert.ok(json.length < length);
  return Buffer.concat([json, Buffer.alloc(length - json.length, 0x20)]);
}

// retain directory membership, modes, sizes, times, and bytes around read-only commands
async function snapshot(root) {
  const result = [];
  const names = (await readdir(root)).sort();
  // capture every flat fixture without relying on access-time behavior
  for (const name of names) {
    const path = join(root, name);
    const metadata = await stat(path);
    result.push({
      bytes: sha256(await readFile(path)),
      mode: metadata.mode & 0o777,
      mtimeMs: metadata.mtimeMs,
      name,
      size: metadata.size,
    });
  }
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

// prove exact raw-byte digest behavior through one successful input spelling
function verifyValid(root, input, bytes) {
  const argv = ["verify-scorecard", "--input", input];
  const expected = `${sha256(bytes)}\n`;
  const originalResult = runOriginal(argv, root);
  assert.equal(originalResult.status, 0, originalResult.stderr);
  assert.equal(originalResult.stdout, expected);
  assert.equal(originalResult.stderr, "");
  // compare the actual native process unless this is the explicit fixture-only pass
  if (!nodeOnly) {
    const nativeResult = runNative(argv, root);
    assert.equal(nativeResult.status, originalResult.status);
    assert.equal(nativeResult.stdout, originalResult.stdout);
    assert.equal(nativeResult.stderr, originalResult.stderr);
  }
}

// prove one closed original diagnostic before requiring exact native parity
function verifyFailure(root, argv, expectedMessage) {
  const originalResult = runOriginal(argv, root);
  assert.equal(originalResult.status, 1);
  assert.equal(originalResult.stdout, "");
  assert.equal(originalResult.stderr, `${prefix}${expectedMessage}\n`);
  // compare genuine argument and contract errors byte for byte
  if (!nodeOnly) {
    const nativeResult = runNative(argv, root);
    assert.equal(nativeResult.status, originalResult.status);
    assert.equal(nativeResult.stdout, originalResult.stdout);
    assert.equal(nativeResult.stderr, originalResult.stderr);
  }
}

// require one original V8 syntax diagnostic from the native verifier byte for byte
function verifyMalformedSyntax(root, input, expectedMessage) {
  const argv = ["verify-scorecard", "--input", input];
  const originalResult = runOriginal(argv, root);
  assert.equal(originalResult.status, 1);
  assert.equal(originalResult.stdout, "");
  assert.equal(originalResult.stderr, `${prefix}${expectedMessage}\n`);
  // finish the fixture-only pass without manufacturing a native result
  if (nodeOnly) {
    return {
      nativeDiagnostic: null,
      nodeDiagnostic: originalResult.stderr,
      parity: null,
    };
  }
  const nativeResult = runNative(argv, root);
  assert.equal(nativeResult.status, 1);
  assert.equal(nativeResult.stdout, "");
  assert.equal(nativeResult.stderr, originalResult.stderr);
  return {
    nativeDiagnostic: nativeResult.stderr,
    nodeDiagnostic: originalResult.stderr,
    parity: true,
  };
}

// compare real processes over genuine fresh, rejected, and boundary documents
async function main() {
  assert.ok(nodeOnly || process.argv[2], "native binary path is required");
  const root = await mkdtemp(join(tmpdir(), "weather-verify-scorecard-oracle-"));
  try {
    const clock = clockFixture();
    const v1 = Buffer.from(`${JSON.stringify(scorecardV1(clock))}\n`);
    const v2 = Buffer.from(`${JSON.stringify(scorecardV2(clock), null, 2)}\n \n`);
    const stale = Buffer.from(JSON.stringify(scorecardV1(clock, {
      generatedAt: clock.staleGeneratedAt,
      validThrough: clock.staleValidThrough,
    })));
    const invalidSchema = Buffer.from(JSON.stringify(scorecardV1(clock, { servingChanged: true })));
    const privateDocument = scorecardV2(clock);
    privateDocument.history[0].reservedMemberResults = ["not-public"];
    const fixtures = new Map([
      ["v1.json", v1],
      ["v2.json", v2],
      ["stale.json", stale],
      ["invalid-schema.json", invalidSchema],
      ["private.json", Buffer.from(JSON.stringify(privateDocument))],
      ["oversize-v1.json", oversized(scorecardV1(clock), v1MaximumBytes + 1)],
      ["oversize-v2.json", oversized(scorecardV2(clock), v2MaximumBytes + 1)],
      ["empty.json", Buffer.alloc(0)],
      ["malformed-invalid-key.json", Buffer.from("{x}")],
      ["malformed-missing-comma.json", Buffer.from('{"a":1 "b":2}')],
      ["malformed-unterminated-string.json", Buffer.from('{"a":"x}')],
      ["malformed-trailing-token.json", Buffer.from('{"a":1} true')],
      ["malformed-unexpected-eof.json", Buffer.from('{"a":')],
      ["malformed-unicode-position.json", Buffer.from('{"😀":1 x}')],
      ["malformed-cr-position.json", Buffer.from('{\r"a":1 x}')],
      ["malformed-crlf-position.json", Buffer.from('{\r\n"a":1 x}')],
      ["malformed-array-comma.json", Buffer.from("[1 2]")],
      ["malformed-object-start-eof.json", Buffer.from("{")],
      ["malformed-object-delimiter-eof.json", Buffer.from('{"a":1')],
      ["malformed-array-delimiter-eof.json", Buffer.from("[1")],
      ["malformed-dangling-slash-eof.json", Buffer.from([0x22, 0x5c])],
      ["malformed-array-start-eof.json", Buffer.from("[")],
      ["malformed-object-trailing-comma.json", Buffer.from('{"a":1,}')],
      ["malformed-multiline-unicode-position.json", Buffer.from('{\n"😀":1 x}')],
      ["malformed-invalid-escape.json", Buffer.from('{"a":"\\x"}')],
    ]);
    // materialize only the bounded disposable fixture files before process observation
    for (const [name, bytes] of fixtures) {
      await writeFile(join(root, name), bytes, { mode: 0o600 });
    }
    const before = await snapshot(root);

    verifyValid(root, "v1.json", v1);
    verifyValid(root, join(root, "v2.json"), v2);
    verifyFailure(root, [], "forecast adjustment performance command is required");
    verifyFailure(
      root,
      ["not-a-command"],
      "unsupported forecast adjustment performance command: not-a-command",
    );
    verifyFailure(root, ["verify-scorecard"], "--input is required exactly once");
    verifyFailure(
      root,
      ["verify-scorecard", "--input"],
      "forecast adjustment performance options are invalid",
    );
    verifyFailure(
      root,
      ["verify-scorecard", "--input", "v1.json", "--input", "v2.json"],
      "--input is required exactly once",
    );
    verifyFailure(
      root,
      ["verify-scorecard", "--input", "absent.json"],
      `ENOENT: no such file or directory, open '${join(root, "absent.json")}'`,
    );
    verifyFailure(
      root,
      ["verify-scorecard", "--input", "stale.json"],
      "forecast adjustment scorecard is stale",
    );
    verifyFailure(root, ["verify-scorecard", "--input", "invalid-schema.json"],
      "servingChanged is invalid");
    verifyFailure(root, ["verify-scorecard", "--input", "private.json"],
      "scorecard.history[0].reservedMemberResults is private");
    verifyFailure(root, ["verify-scorecard", "--input", "oversize-v1.json"],
      "forecast adjustment scorecard is too large");
    verifyFailure(root, ["verify-scorecard", "--input", "oversize-v2.json"],
      "forecast adjustment scorecard v2 is too large");
    verifyFailure(
      root,
      ["verify-scorecard", "--input", "empty.json"],
      "Unexpected end of JSON input",
    );
    const malformed = [
      ["malformed-invalid-key.json",
        "Expected property name or '}' in JSON at position 1 (line 1 column 2)"],
      ["malformed-missing-comma.json",
        "Expected ',' or '}' after property value in JSON at position 7 (line 1 column 8)"],
      ["malformed-unterminated-string.json",
        "Unterminated string in JSON at position 8 (line 1 column 9)"],
      ["malformed-trailing-token.json",
        "Unexpected non-whitespace character after JSON at position 8 (line 1 column 9)"],
      ["malformed-unexpected-eof.json", "Unexpected end of JSON input"],
      ["malformed-unicode-position.json",
        "Expected ',' or '}' after property value in JSON at position 8 (line 1 column 9)"],
      ["malformed-cr-position.json",
        "Expected ',' or '}' after property value in JSON at position 8 (line 2 column 7)"],
      ["malformed-crlf-position.json",
        "Expected ',' or '}' after property value in JSON at position 9 (line 2 column 7)"],
      ["malformed-array-comma.json",
        "Expected ',' or ']' after array element in JSON at position 3 (line 1 column 4)"],
      ["malformed-object-start-eof.json",
        "Expected property name or '}' in JSON at position 1 (line 1 column 2)"],
      ["malformed-object-delimiter-eof.json",
        "Expected ',' or '}' after property value in JSON at position 6 (line 1 column 7)"],
      ["malformed-array-delimiter-eof.json",
        "Expected ',' or ']' after array element in JSON at position 2 (line 1 column 3)"],
      ["malformed-dangling-slash-eof.json", "Unexpected end of JSON input"],
      ["malformed-array-start-eof.json", "Unexpected end of JSON input"],
      ["malformed-object-trailing-comma.json",
        "Expected double-quoted property name in JSON at position 7 (line 1 column 8)"],
      ["malformed-multiline-unicode-position.json",
        "Expected ',' or '}' after property value in JSON at position 9 (line 2 column 8)"],
      ["malformed-invalid-escape.json",
        "Bad escaped character in JSON at position 7 (line 1 column 8)"],
    ].map(([input, diagnostic]) => verifyMalformedSyntax(root, input, diagnostic));

    // prove the dedicated native entry point exposes no sibling command verbs
    if (!nodeOnly && !sharedMode) {
      for (const command of ["scorecard", "rain-evaluate", "temperature-data"]) {
        const result = runNative([command], root);
        assert.equal(result.status, 1);
        assert.equal(result.stdout, "");
        assert.equal(result.stderr,
          `${prefix}unsupported forecast adjustment performance command: ${command}\n`);
      }
    }

    assert.deepEqual(await snapshot(root), before, "verification processes changed fixture files");
    process.stdout.write(`${JSON.stringify({
      actualProcess: true,
      contractDiagnosticParity: nodeOnly ? null : true,
      dedicatedCommandOnly: nodeOnly ? null : !sharedMode,
      emptyJsonDiagnosticParity: nodeOnly ? null : true,
      ordinaryInvalidEscapeDiagnosticParity: nodeOnly ? null : true,
      boundedJsonSyntaxMatrixCaseCount: malformed.length,
      boundedJsonSyntaxMatrixParity:
        nodeOnly ? null : malformed.every((result) => result.parity),
      boundedJsonSyntaxMatrixNativeDiagnostics:
        malformed.map((result) => result.nativeDiagnostic),
      boundedJsonSyntaxMatrixNodeDiagnostics:
        malformed.map((result) => result.nodeDiagnostic),
      nativeCompared: !nodeOnly,
      noWrites: true,
      originalExecutable: original,
      rawDigestParity: nodeOnly ? null : true,
      verifiedAbsolutePath: true,
      verifiedRelativePath: true,
    })}\n`);
  } finally {
    // remove only this bounded disposable input tree
    await rm(root, { force: true, recursive: true });
  }
}

await main();
