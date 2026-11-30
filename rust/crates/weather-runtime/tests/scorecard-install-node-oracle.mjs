// Process differential for native scorecard installation admission without publication.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { access, mkdtemp, readdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

import {
  FORECAST_ADJUSTMENT_SCORECARD_V1_CONTRACT_VERSION,
  FORECAST_ADJUSTMENT_SCORECARD_V2_CONTRACT_VERSION,
  parseForecastAdjustmentScorecard,
} from "../../../../deploy/scripts/forecast-adjustment-scorecard-contract.mjs";
import { clockFixture, scorecardV1, scorecardV2 } from "./scorecard-oracle-fixtures.mjs";

const native = resolve(process.argv[2] ?? "");
const nativePrefix = "weather-evidence: ";

// hash the exact raw input spelling used by the original installer
function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

// produce one distinct lowercase digest without changing its accepted grammar
function differentDigest(value) {
  const first = value[0] === "0" ? "1" : "0";
  return `${first}${value.slice(1)}`;
}

// project the original parser, raw digest and generation-specific shell checks
function projectOriginalAdmission(input, mode, expected, now) {
  const scorecard = parseForecastAdjustmentScorecard(input, { now });
  const actual = sha256(input);
  // retain the predecessor's digest check before its generation check
  if (actual !== expected) {
    throw new Error("scorecard bytes differ from the requested SHA-256");
  }
  const required = mode === "v2"
    ? FORECAST_ADJUSTMENT_SCORECARD_V2_CONTRACT_VERSION
    : FORECAST_ADJUSTMENT_SCORECARD_V1_CONTRACT_VERSION;
  // retain the predecessor's generation-specific rejection text as reference evidence
  if (scorecard.contractVersion !== required) {
    const message = mode === "v2"
      ? "v2 scorecard operation requires a v2 document"
      : "legacy scorecard operation requires a v1 document";
    throw new Error(message);
  }
  return Buffer.from(input);
}

// run the actual native read-only admission verb against one disposable absent root
function runNative(root, input, mode, expected) {
  const result = spawnSync(native, ["validate-scorecard-install", mode, expected], {
    cwd: root,
    env: {
      ...process.env,
      WEATHER_ADJUSTMENT_EVIDENCE_ROOT: join(root, "unused-evidence-root"),
    },
    input,
    maxBuffer: 1024 * 1024,
    timeout: 30_000,
  });
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
}

// prove one fresh document retains its byte-for-byte raw spelling through stdout
function verifyAccepted(root, input, mode, now) {
  const expected = sha256(input);
  const original = projectOriginalAdmission(input, mode, expected, now);
  assert.deepEqual(original, input);
  const result = runNative(root, input, mode, expected);
  assert.equal(result.status, 0, result.stderr.toString("utf8"));
  assert.deepEqual(result.stdout, original);
  assert.deepEqual(result.stderr, Buffer.alloc(0));
}

// prove one closed native failure emits no document bytes
function verifyNativeFailure(root, input, mode, expected, message) {
  const result = runNative(root, input, mode, expected);
  assert.equal(result.status, 1);
  assert.deepEqual(result.stdout, Buffer.alloc(0));
  assert.equal(result.stderr.toString("utf8"), `${nativePrefix}${message}\n`);
}

// compare fresh acceptance and ordinary closed rejection without invoking publication
async function main() {
  assert.ok(process.argv[2], "native binary path is required");
  const root = await mkdtemp(join(tmpdir(), "weather-scorecard-install-oracle-"));
  const evidenceRoot = join(root, "unused-evidence-root");
  try {
    const clock = clockFixture();
    const now = new Date().toISOString();
    const v1 = Buffer.from(` \r\n${JSON.stringify(scorecardV1(clock))}\n`);
    const v2 = Buffer.from(`${JSON.stringify(scorecardV2(clock), null, 2)}\n \t`);
    const staleV1 = Buffer.from(JSON.stringify(scorecardV1(clock, {
      generatedAt: clock.staleGeneratedAt,
      validThrough: clock.staleValidThrough,
    })));
    const staleV2 = Buffer.from(JSON.stringify(scorecardV2(clock, {
      generatedAt: clock.staleGeneratedAt,
      validThrough: clock.staleValidThrough,
    }), null, 2));
    const before = await readdir(root);
    assert.deepEqual(before, []);
    await assert.rejects(access(evidenceRoot), { code: "ENOENT" });

    verifyAccepted(root, v1, "v1", now);
    verifyAccepted(root, v2, "v2", now);

    const v1Digest = sha256(v1);
    const v2Digest = sha256(v2);
    assert.throws(
      () => projectOriginalAdmission(v1, "v1", differentDigest(v1Digest), now),
      { message: "scorecard bytes differ from the requested SHA-256" },
    );
    verifyNativeFailure(
      root,
      v1,
      "v1",
      differentDigest(v1Digest),
      "scorecard bytes differ from the requested SHA-256",
    );
    assert.throws(
      () => projectOriginalAdmission(v1, "v2", v1Digest, now),
      { message: "v2 scorecard operation requires a v2 document" },
    );
    verifyNativeFailure(
      root,
      v1,
      "v2",
      v1Digest,
      "v2 scorecard operation requires a v2 document",
    );
    assert.throws(
      () => projectOriginalAdmission(v2, "v1", v2Digest, now),
      { message: "legacy scorecard operation requires a v1 document" },
    );
    verifyNativeFailure(
      root,
      v2,
      "v1",
      v2Digest,
      "legacy scorecard operation requires a v1 document",
    );

    // preserve the predecessor's digest-first diagnostic when both identities differ
    assert.throws(
      () => projectOriginalAdmission(v1, "v2", differentDigest(v1Digest), now),
      { message: "scorecard bytes differ from the requested SHA-256" },
    );
    verifyNativeFailure(
      root,
      v1,
      "v2",
      differentDigest(v1Digest),
      "scorecard bytes differ from the requested SHA-256",
    );

    assert.throws(
      () => projectOriginalAdmission(staleV1, "v1", sha256(staleV1), now),
      { message: "forecast adjustment scorecard is stale" },
    );
    verifyNativeFailure(
      root,
      staleV1,
      "v1",
      sha256(staleV1),
      "forecast adjustment scorecard is stale",
    );
    assert.throws(
      () => projectOriginalAdmission(staleV2, "v2", sha256(staleV2), now),
      { message: "forecast adjustment scorecard is stale" },
    );
    verifyNativeFailure(
      root,
      staleV2,
      "v2",
      sha256(staleV2),
      "forecast adjustment scorecard is stale",
    );

    assert.deepEqual(await readdir(root), before);
    await assert.rejects(access(evidenceRoot), { code: "ENOENT" });
    process.stdout.write(`${JSON.stringify({
      actualProcess: true,
      evidenceRootUnused: true,
      freshV1Accepted: true,
      freshV2Accepted: true,
      nativeCompared: true,
      originalContractParser: true,
      originalPrivilegedInstallerExecuted: false,
      originalAdmissionDiagnosticParity: true,
      originalShellDiagnosticParity: false,
      rawBytesPreserved: true,
      staleSemanticFailureNoOutput: true,
      versionAndDigestFailureNoOutput: true,
    })}\n`);
  } finally {
    // remove only this bounded disposable observation directory
    await rm(root, { force: true, recursive: true });
  }
}

await main();
