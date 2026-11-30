import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import {
  evaluateRetainedForecastAdjustmentSnapshot,
} from "../dist/index.js";
import {
  createSufficientSnapshot,
} from "./retained-development-fixtures.mjs";

test("retained snapshot fits, burns, scores, and promotes without holdout leakage", { timeout: 60_000 }, async () => {
  const evidenceRoot = await mkdtemp(join(tmpdir(), "weather-retained-e2e-"));
  const redundancyRoot = await mkdtemp("/dev/shm/weather-retained-redundancy-");
  const snapshotPath = await createSufficientSnapshot(evidenceRoot);
  const result = await evaluateRetainedForecastAdjustmentSnapshot({
    evidenceRoot,
    redundancyRoot,
    snapshotPath,
  });
  assert.equal(result.state, "promoted");
  const markerIndex = result.accessTrace.findIndex((entry) =>
    entry.startsWith("holdout_marker_durable:"),
  );
  const openIndex = result.accessTrace.findIndex((entry) =>
    entry.startsWith("fs_opened:holdout:"),
  );
  assert.ok(markerIndex >= 0 && markerIndex < openIndex);
  assert.equal(
    result.accessTrace.slice(0, markerIndex).some((entry) =>
      entry.startsWith("fs_opened:holdout:") ||
      entry.startsWith("fs_read:holdout:"),
    ),
    false,
  );
  assert.equal(
    result.accessTrace.some((entry) => entry.includes("2026-09-01")),
    false,
  );
  await assert.rejects(
    evaluateRetainedForecastAdjustmentSnapshot(
      { evidenceRoot, snapshotPath },
      {
        evaluateHoldout: async () => assert.fail("fake scorer reached holdout"),
        fitDevelopment: async ({ snapshotManifestSha256 }) => ({
          contractVersion: "forecast-adjustment-insufficient-data/v1",
          failedGates: ["fabricated"],
          reportSha256: "f".repeat(64),
          snapshotManifestSha256,
          state: "insufficient_data",
        }),
      },
    ),
    /disagrees with authoritative fit/u,
  );
});
