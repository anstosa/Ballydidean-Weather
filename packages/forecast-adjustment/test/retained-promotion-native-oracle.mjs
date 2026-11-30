import { strict as assert } from "node:assert";
import { cp, link, lstat, mkdir, readFile, writeFile } from "node:fs/promises";
import { basename, dirname, join } from "node:path";

import {
  canonicalJsonBytes,
  createForecastAdjustmentRuntimeBundle,
  evaluateRetainedForecastAdjustmentSnapshot,
  loadVerifiedForecastAdjustmentEvidenceAtRoot,
  stageForecastAdjustmentRuntimeBundleAtRoot,
  verifyForecastAdjustmentEvidenceAtRoot,
} from "../dist/index.js";
import { createSufficientSnapshot } from "./retained-development-fixtures.mjs";

const [scratch, replicaScratch] = process.argv.slice(2);
const nodePrimary = join(scratch, "node");
const nativePrimary = join(scratch, "native");
const manualPrimary = join(scratch, "manual");
const nodeSecondary = join(replicaScratch, "node");
const nativeSecondary = join(replicaScratch, "native");
await Promise.all(
  [nodePrimary, nativePrimary, manualPrimary, nodeSecondary, nativeSecondary].map((directory) =>
    mkdir(directory, { mode: 0o700 })),
);

const nodeSnapshot = await createSufficientSnapshot(nodePrimary, {
  maxPublishedBytes: 16 * 1024 * 1024,
  trainingHourCount: 17,
});
const snapshotSha = basename(nodeSnapshot);
// share immutable synthetic source inodes but never a ledger or published object
async function linkTree(source, destination) {
  await cp(source, destination, {
    recursive: true,
    errorOnExist: true,
    force: false,
    // share only regular fixture bytes while recreating each directory
    async filter(source, destination) {
      const status = await lstat(source);
      if (status.isFile()) {
        await mkdir(dirname(destination), { recursive: true, mode: 0o700 });
        await link(source, destination);
        return false;
      }
      return status.isDirectory();
    },
  });
}

await linkTree(join(nodePrimary, "snapshots"), join(nativePrimary, "snapshots"));
await linkTree(join(nodePrimary, "snapshots"), join(manualPrimary, "snapshots"));

const FixedInstant = "2026-11-28T00:00:00.000Z";
const OriginalDate = Date;
globalThis.Date = class extends OriginalDate {
  // freeze no-argument receipt clocks without changing any parsed timestamps
  constructor(...args) {
    super(...(args.length === 0 ? [FixedInstant] : args));
  }
  static now() {
    return OriginalDate.parse(FixedInstant);
  }
};

const result = await evaluateRetainedForecastAdjustmentSnapshot({
  evidenceRoot: nodePrimary,
  redundancyRoot: nodeSecondary,
  snapshotPath: nodeSnapshot,
});
assert.equal(result.state, "promoted");
const ids = {
  candidateArtifactSha256: result.candidateArtifactSha256,
  evaluationReportSha256: result.evaluationReportSha256,
  qualificationReceiptSha256: result.qualificationReceiptSha256,
};
const verified = await verifyForecastAdjustmentEvidenceAtRoot(
  nodePrimary, ids, nodeSecondary,
);
const triple = await loadVerifiedForecastAdjustmentEvidenceAtRoot(
  nodePrimary, ids, nodeSecondary,
);
const bundle = createForecastAdjustmentRuntimeBundle(triple);
const staged = await stageForecastAdjustmentRuntimeBundleAtRoot(
  nodePrimary, join(nodePrimary, ".weather-models", "bundle-staging"), ids, nodeSecondary,
);
for (const child of ["staging", "attestations"]) {
  await linkTree(join(nodePrimary, child), join(manualPrimary, child));
}
const [markerLine] = (await readFile(join(nodePrimary, "ledger.jsonl"), "utf8")).split("\n");
await writeFile(join(manualPrimary, "ledger.jsonl"), `${markerLine}\n`, { mode: 0o600 });
process.stdout.write(canonicalJsonBytes({
  bundle: canonicalJsonBytes(bundle),
  verified: canonicalJsonBytes(verified),
  ids,
  staged,
  manualPrimary,
  qualificationSha: ids.qualificationReceiptSha256,
  fixedInstant: FixedInstant,
  nativePrimary,
  nativeSecondary,
  nodePrimary,
  nodeSecondary,
  result: canonicalJsonBytes(result),
  snapshotSha,
}));
