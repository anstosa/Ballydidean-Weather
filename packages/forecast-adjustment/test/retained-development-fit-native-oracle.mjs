import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import {
  lstat,
  mkdir,
  readFile,
  readdir,
  realpath,
} from "node:fs/promises";
import { registerHooks } from "node:module";
import { basename, join, relative, resolve } from "node:path";

const MATERIAL_CAP_BYTES = 32 * 1024 * 1024;
const evidenceUrl = new URL("../dist/evidence.js", import.meta.url).href;

// expose only the compiled phase reader to this one oracle process
registerHooks({
  load(url, context, nextLoad) {
    const loaded = nextLoad(url, context);

    // leave every module except the pinned evidence implementation unchanged
    if (url !== evidenceUrl) {
      return loaded;
    }
    const source = Buffer.from(loaded.source).toString("utf8");

    // fail if the exact original phase boundary moves
    if (!source.includes("async function readSnapshotPhaseRows(")) {
      throw new Error("retained phase reader owner changed");
    }
    return {
      ...loaded,
      source: `${source}\nexport { readSnapshotPhaseRows as __nativeOracleReadSnapshotPhaseRows };\n`,
    };
  },
});

const evidence = await import(evidenceUrl);
const forecastAdjustment = await import("../dist/index.js");
const calendar = await import("../dist/calendar.js");
const candidate = await import("../dist/candidate.js");
const fixtures = await import("./retained-development-fixtures.mjs");
const readSnapshotPhaseRows = evidence.__nativeOracleReadSnapshotPhaseRows;
const {
  canonicalJsonBytes,
  createDefaultRetainedForecastAdjustmentEngine,
} = forecastAdjustment;
const { createQualificationCalendarEpoch } = calendar;
const { deepFreeze } = candidate;
const { createSufficientSnapshot } = fixtures;

assert.equal(typeof readSnapshotPhaseRows, "function");

const rawScratch = process.argv[2];

// require exactly one canonical fresh fixture directory
if (process.argv.length !== 3 || rawScratch === undefined) {
  throw new Error("retained development fit oracle requires one scratch root");
}
const scratch = resolve(rawScratch);
const scratchMetadata = await lstat(scratch);

// reject aliases and nondirectories before publishing any material
if (
  rawScratch !== scratch ||
  (await realpath(scratch)) !== scratch ||
  scratchMetadata.isSymbolicLink() ||
  !scratchMetadata.isDirectory()
) {
  throw new Error("retained development fit scratch root must be canonical");
}

// hash exact canonical fixture bytes
function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

// emit one bounded diagnostic line around each memory-relevant phase
function phaseWitness(phase) {
  process.stderr.write(
    `${JSON.stringify({ phase, rssBytes: process.memoryUsage.rss() })}\n`,
  );
}

// inventory one fixture tree without reading member contents
async function inventoryTree(root) {
  const entries = [];
  const pending = [{ absolute: root, path: "" }];
  let allocatedBytes = 0;

  // visit each published path exactly once
  while (pending.length > 0) {
    const current = pending.pop();
    assert.ok(current !== undefined);
    const metadata = await lstat(current.absolute);
    allocatedBytes += metadata.blocks * 512;
    entries.push({
      path: current.path,
      size: metadata.size,
      type: metadata.isDirectory() ? "directory" : "file",
    });

    // enqueue stable child identities for directories only
    if (metadata.isDirectory()) {
      const children = await readdir(current.absolute, { withFileTypes: true });

      // reverse lexical order because the pending stack is last-in first-out
      for (const child of children.sort((left, right) =>
        right.name.localeCompare(left.name))) {
        pending.push({
          absolute: join(current.absolute, child.name),
          path: join(current.path, child.name),
        });
      }
    }
  }
  return { allocatedBytes, entries };
}

const root = join(scratch, "retained-development-fit");
const evidenceRoot = join(root, "evidence");
await mkdir(root, { mode: 0o700 });
await mkdir(evidenceRoot, { mode: 0o700 });
phaseWitness("fixture:start");
const snapshotPath = await createSufficientSnapshot(evidenceRoot, {
  maxPublishedBytes: MATERIAL_CAP_BYTES,
  publishHoldoutBytes: false,
  trainingHourCount: 17,
});
phaseWitness("fixture:complete");
const before = await inventoryTree(root);
assert.ok(before.allocatedBytes < MATERIAL_CAP_BYTES);

const manifestBytes = await readFile(join(snapshotPath, "manifest.json"));
const manifestSha256 = sha256(manifestBytes);
const checksumBytes = await readFile(join(snapshotPath, "manifest.sha256"), "utf8");
assert.equal(basename(snapshotPath), manifestSha256);
assert.equal(checksumBytes, `${manifestSha256}  manifest.json\n`);
const manifest = JSON.parse(manifestBytes.toString("utf8"));
assert.ok(
  manifestBytes.equals(Buffer.from(canonicalJsonBytes(manifest))),
  "retained development manifest canonical bytes differ",
);
const epoch = createQualificationCalendarEpoch(manifest.toLocalDate);
const publishedPaths = new Set(before.entries.map((entry) => entry.path));
const snapshotRelative = relative(root, snapshotPath);
const holdoutMembers = manifest.members.filter((member) =>
  epoch.holdout.localDates.includes(member.localDate));
assert.ok(holdoutMembers.length > 0);

// prove every holdout member is metadata-only before fitting starts
for (const member of holdoutMembers) {
  assert.equal(
    publishedPaths.has(join(snapshotRelative, member.path)),
    false,
  );
}

const preHoldoutMembers = manifest.members.filter(
  (member) =>
    member.localDate >= epoch.finalTraining.startLocalDate &&
    member.localDate <= epoch.finalTraining.endLocalDate,
);
const accessTrace = [];
phaseWitness("read:start");
const preHoldoutRows = await readSnapshotPhaseRows(
  snapshotPath,
  preHoldoutMembers,
  "preholdout",
  accessTrace,
);
phaseWitness("read:complete");
assert.ok(accessTrace.length > 0);
assert.equal(
  accessTrace.every(
    (entry) =>
      entry.startsWith("fs_opened:preholdout:") ||
      entry.startsWith("fs_read:preholdout:") ||
      entry.startsWith("preholdout_member_hash_verified:") ||
      entry.startsWith("preholdout_member_parsed:"),
  ),
  true,
);
assert.equal(accessTrace.some((entry) => entry.startsWith("fs_opened:holdout:")), false);
assert.equal(accessTrace.some((entry) => entry.startsWith("fs_read:holdout:")), false);

const engine = createDefaultRetainedForecastAdjustmentEngine();
phaseWitness("fit:start");
const fit = await engine.fitDevelopment({
  manifest: deepFreeze(manifest),
  preHoldoutRows,
  snapshotManifestSha256: manifestSha256,
});
phaseWitness("fit:complete");
assert.equal(fit.state, "sufficient");
assert.deepEqual(fit.candidate.enabledMetricBands, [
  { leadBand: "001-024", metric: "temperatureC" },
]);
assert.ok(fit.developmentReport !== undefined);
assert.ok(fit.lineage !== undefined);
assert.ok(fit.preregistration !== undefined);

// prove the original phase read and fit did not write into the fixture
const after = await inventoryTree(root);
assert.equal(
  sha256(Buffer.from(JSON.stringify(after))),
  sha256(Buffer.from(JSON.stringify(before))),
  "retained development fixture inventory changed",
);

const output = {
  fit: canonicalJsonBytes(fit).toString("utf8"),
  path: snapshotPath,
  root: evidenceRoot,
};
process.stdout.write(canonicalJsonBytes(output));
