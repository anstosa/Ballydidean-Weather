import assert from "node:assert/strict";
import { mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import { evaluateForecastAdjustmentSnapshot } from "../dist/index.js";
import {
  createLongSparseSnapshot,
  createShortSnapshot,
} from "./snapshot-evaluate-fixtures.mjs";

test("snapshot evaluation verifies all member hashes then emits deterministic insufficiency", async () => {
  const root = await mkdtemp(join(tmpdir(), "weather-snapshot-"));
  const { memberPath, snapshot } = await createShortSnapshot(root);
  const outputPath = join(root, ".weather-models", "run-1");
  const result = await evaluateForecastAdjustmentSnapshot({
    outputPath,
    snapshotPath: snapshot,
  });
  assert.equal(result.state, "insufficient_data");
  assert.equal(result.exitCode, 2);
  assert.deepEqual(result.failedGates, [
    "epoch_402_local_dates",
    "network_330_local_dates",
  ]);
  assert.ok(
    result.accessTrace.indexOf("member_metadata_verified") <
      result.accessTrace.indexOf(`member_hash_verified:${memberPath}`),
  );
  assert.equal(result.accessTrace.at(-1), "insufficient_data_emitted");
});

test("snapshot evaluation fails before reporting when a member is substituted", async () => {
  const root = await mkdtemp(join(tmpdir(), "weather-snapshot-tamper-"));
  const { memberPath, snapshot } = await createShortSnapshot(root);
  await writeFile(join(snapshot, memberPath), "tampered");
  await assert.rejects(
    evaluateForecastAdjustmentSnapshot({
      outputPath: join(root, ".weather-models", "run-1"),
      snapshotPath: snapshot,
    }),
    /checksum or size mismatch/u,
  );
});

test("snapshot evaluation does not treat sparse Ecowitt coverage as a hard veto", async () => {
  const root = await mkdtemp(join(tmpdir(), "weather-snapshot-sparse-"));
  const snapshot = await createLongSparseSnapshot(root);
  await assert.rejects(
    evaluateForecastAdjustmentSnapshot({
      outputPath: join(root, ".weather-models", "run-1"),
      snapshotPath: snapshot,
    }),
    /durable external retention/u,
  );
});

test("snapshot evaluation requires 330 live-v4 dates inside a long envelope", async () => {
  const root = await mkdtemp(join(tmpdir(), "weather-snapshot-live-v4-sparse-"));
  const snapshot = await createLongSparseSnapshot(root, {
    envelopeDays: 450,
    liveV4DateCount: 7,
  });
  const result = await evaluateForecastAdjustmentSnapshot({
    outputPath: join(root, ".weather-models", "run-1"),
    snapshotPath: snapshot,
  });
  assert.equal(result.state, "insufficient_data");
  assert.deepEqual(result.failedGates, ["network_330_local_dates"]);
});

test("snapshot evaluation rejects station metric coverage schema drift", async () => {
  const root = await mkdtemp(join(tmpdir(), "weather-snapshot-coverage-schema-"));
  const { snapshot } = await createShortSnapshot(root, (manifest) => {
    manifest.stationMetricCoverage[0].eligibleMetricNonNullLocalDates.extra = 0;
  });
  await assert.rejects(
    evaluateForecastAdjustmentSnapshot({
      outputPath: join(root, ".weather-models", "run-1"),
      snapshotPath: snapshot,
    }),
    /station metric coverage counts has unexpected fields/u,
  );
});
