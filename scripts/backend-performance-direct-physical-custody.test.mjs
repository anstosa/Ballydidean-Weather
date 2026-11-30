import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import {
  chmod,
  link,
  mkdir,
  mkdtemp,
  open,
  realpath,
  rename,
  rm,
  symlink,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import {
  BACKEND_PERFORMANCE_PHYSICAL_CUSTODY_VERSION,
  readBackendPerformancePhysicalSession,
  readSyntheticBackendPerformancePhysicalSession,
} from "./backend-performance-direct-physical-custody.mjs";
import {
  BACKEND_PERFORMANCE_PHYSICAL_RUN_SLOT_VERSION,
  BACKEND_PERFORMANCE_PHYSICAL_SESSION_VERSION,
} from "./backend-performance-direct-physical-session.mjs";
import {
  projectBackendPerformanceDirectNativeSlotMetrics,
} from "./backend-performance-direct-native-slot-metrics.mjs";
import {
  BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256,
  BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION,
  buildBackendPerformanceFunctionalSchedule,
} from "./backend-performance-functional-schedule.mjs";
import {
  canonicalReceiptBytes,
  receiptSha256,
} from "./backend-performance-receipts.mjs";

// compute one fixture content address
function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

// create one stable synthetic digest
function digest(character) {
  return character.repeat(64);
}

// flatten the exact source-owned schedule
function plannedAttempts() {
  return buildBackendPerformanceFunctionalSchedule().runSlots.flatMap(
    // retain every fixed run slot in order
    (runSlot) => runSlot.groups.flatMap(
      // retain every source group in order
      (group) => group.attempts,
    ),
  );
}

const PLAN = plannedAttempts();
// build one complete synthetic terminal row
function terminalRow(attempt, index) {
  return {
    attemptId: attempt.attemptId,
    elapsedNanoseconds: 100_000 + index,
    errorCategory: null,
    httpStatus: 200,
    operationId: attempt.operationId,
    preparationClassification: attempt.stratum === "warm"
      ? "not-required"
      : `prepared-${attempt.stratum}`,
    requestBodyBytes: index % 19,
    responseBodyBytes: 500 + index % 101,
    runSlotId: attempt.runSlotId,
    semanticClassification: "ordinary-observed",
    stratum: attempt.stratum,
    terminalCategory: "completed",
  };
}

const TERMINAL_ROWS = PLAN.map(
  // build every exact terminal row once
  (attempt, index) => terminalRow(attempt, index),
);
const NATIVE_METRICS = projectBackendPerformanceDirectNativeSlotMetrics({
  enteredIncompleteAttemptIds: [],
  terminalRows: TERMINAL_ROWS,
});

// retain one exact raw artifact fixture
function artifactFactory() {
  const bytesBySha256 = new Map();
  return {
    bytesBySha256,
    // create one deterministic content-addressed artifact
    digest(label) {
      const bytes = Buffer.from(`physical-v2 artifact: ${label}\n`, "utf8");
      const identity = sha256(bytes);
      bytesBySha256.set(identity, bytes);
      return identity;
    },
  };
}

// build one complete synthetic custody bundle
function completeBundle() {
  const artifacts = artifactFactory();
  const topologySha256 = artifacts.digest("topology");
  const limitsSha256 = artifacts.digest("limits");
  const cachePolicySha256 = artifacts.digest("cache-policy");
  const source = {
    authority: "synthetic-test-only",
    canonicalEligible: false,
    receiptSha256: digest("f"),
    sourceIdentity: {
      deployedSourceProofSha256: digest("1"),
      imageIdentitiesSha256: digest("b"),
      inventorySha256: digest("e"),
      measurementSourceReceiptSha256: digest("2"),
      release: "release-2026-11-27",
      releaseEnvironmentSha256: digest("3"),
      runtimeMapSha256: digest("4"),
      schemaRelease: "schema-2026-11-27",
      sourceRevision: "62c233aa1c8246964b6562c59c7380867794eff3",
      targetHostReceiptSha256: digest("9"),
    },
  };
  const manifest = {
    contractVersion: BACKEND_PERFORMANCE_PHYSICAL_SESSION_VERSION,
    generation: "node-v1",
    measurement: {
      cachePolicySha256,
      clientHostReceiptSha256: artifacts.digest("client-host"),
      clientRuntimeSha256: artifacts.digest("client-runtime"),
      clientSha256: artifacts.digest("client"),
      controllerSha256: artifacts.digest("controller"),
      limitsSha256,
      resourceCollectorSha256: artifacts.digest("resource-collector"),
      targetHostReceiptSha256: source.sourceIdentity.targetHostReceiptSha256,
      topologySha256,
      transportPolicySha256: artifacts.digest("transport-policy"),
    },
    role: "baseline",
    sessionId: "physical-baseline-node-v1-20261127T000000Z",
    source: {
      configSha256: artifacts.digest("config"),
      dataSnapshotSha256: artifacts.digest("data-snapshot"),
      deployedSourceProofSha256: source.sourceIdentity.deployedSourceProofSha256,
      imageIdentitiesSha256: source.sourceIdentity.imageIdentitiesSha256,
      inventorySha256: source.sourceIdentity.inventorySha256,
      liveStatusReceiptSha256: source.receiptSha256,
      measurementSourceReceiptSha256:
        source.sourceIdentity.measurementSourceReceiptSha256,
      release: source.sourceIdentity.release,
      releaseEnvironmentSha256:
        source.sourceIdentity.releaseEnvironmentSha256,
      runtimeMapSha256: source.sourceIdentity.runtimeMapSha256,
      schemaRelease: source.sourceIdentity.schemaRelease,
      sourceRevision: source.sourceIdentity.sourceRevision,
    },
    workload: {
      attemptsPerRunSlot: 1255,
      definitionSha256: BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256,
      normalizedLogicalWorkloadSha256:
        NATIVE_METRICS.normalizedLogicalWorkloadSha256,
      plannedAttempts: 6275,
      policy: {
        concurrency: 1,
        immediateIncompleteStop: true,
        noRetry: true,
        pacingMs: 500,
        warmTimeoutMs: 60_000,
      },
      runSlotIds: [
        "run-slot-01",
        "run-slot-02",
        "run-slot-03",
        "run-slot-04",
        "run-slot-05",
      ],
      scheduleVersion: BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION,
    },
  };
  const manifestSha256 = receiptSha256(manifest);
  const slotReceipts = NATIVE_METRICS.slots.map(
    // bind one exact native slot to one contiguous fixture lifecycle
    (slot, slotIndex) => {
      const second = slotIndex * 2;
      const lifecycle = {
        cachePolicySha256,
        clientPacketSha256: artifacts.digest(
          `slot-${String(slotIndex)}-client-packet`,
        ),
        completedAt:
          `2026-11-27T00:00:${String(second + 1).padStart(2, "0")}.000Z`,
        fixtureIdentitySha256: artifacts.digest(
          `slot-${String(slotIndex)}-fixture`,
        ),
        kind: "disposable-fixture",
        lifecycleId:
          `physical-slot-${String(slotIndex + 1).padStart(2, "0")}-lifecycle-1`,
        limitsSha256,
        resourceReceiptSha256s: [artifacts.digest(
          `slot-${String(slotIndex)}-resource`,
        )],
        sourceAttemptIds: [...slot.sourceAttemptIds],
        startedAt:
          `2026-11-27T00:00:${String(second).padStart(2, "0")}.000Z`,
        targetPacketSha256: artifacts.digest(
          `slot-${String(slotIndex)}-target-packet`,
        ),
        topologySha256,
      };
      return {
        completedAt: lifecycle.completedAt,
        contractVersion: BACKEND_PERFORMANCE_PHYSICAL_RUN_SLOT_VERSION,
        lifecycles: [lifecycle],
        manifestSha256,
        runSlotId: slot.runSlotId,
        sourceAttemptIds: [...slot.sourceAttemptIds],
        sourceAttemptSetSha256: slot.sourceAttemptSetSha256,
        startedAt: lifecycle.startedAt,
        terminalRowsSha256: slot.terminalRowsSha256,
      };
    },
  );
  return {
    artifactBytesBySha256: artifacts.bytesBySha256,
    manifest,
    slotReceipts,
    source,
    terminalRowsDocument: {
      enteredIncompleteAttemptIds: [],
      terminalRows: TERMINAL_ROWS,
    },
  };
}

// write one exact owner-private custody fixture
async function writeFixture(bundle) {
  const rootDir = await mkdtemp(join(tmpdir(), "weather-physical-custody-"));
  await chmod(rootDir, 0o700);
  await mkdir(join(rootDir, "slots"), { mode: 0o700 });
  await mkdir(join(rootDir, "artifacts"), { mode: 0o700 });
  await writeFile(
    join(rootDir, "manifest.json"),
    canonicalReceiptBytes(bundle.manifest),
    { mode: 0o600 },
  );
  await writeFile(
    join(rootDir, "terminal-rows.json"),
    canonicalReceiptBytes(bundle.terminalRowsDocument),
    { mode: 0o600 },
  );
  // write every exact run-slot receipt
  for (const slot of bundle.slotReceipts) {
    await writeFile(
      join(rootDir, "slots", `${slot.runSlotId}.json`),
      canonicalReceiptBytes(slot),
      { mode: 0o600 },
    );
  }
  // write every exact content-addressed raw artifact
  for (const [identity, bytes] of bundle.artifactBytesBySha256) {
    await writeFile(
      join(rootDir, "artifacts", `${identity}.bin`),
      bytes,
      { mode: 0o600 },
    );
  }
  return rootDir;
}

// run one test with bounded disposable custody storage
async function withFixture(run) {
  const bundle = completeBundle();
  const rootDir = await writeFixture(bundle);

  try {
    return await run({ bundle, rootDir });
  } finally {
    await rm(rootDir, { force: true, recursive: true });
  }
}

test("admits exact raw custody without granting native or official authority", async () => {
  await withFixture(async ({ bundle, rootDir }) => {
    const result = await readSyntheticBackendPerformancePhysicalSession({
      rootDir,
      source: bundle.source,
    });

    assert.equal(result.contractVersion, BACKEND_PERFORMANCE_PHYSICAL_CUSTODY_VERSION);
    assert.equal(result.canonicalSourceBound, false);
    assert.equal(result.nativeEligible, false);
    assert.equal(result.officialTarget, null);
    assert.equal(result.structural.structuralValid, true);
    assert.equal(result.structural.nativeEligible, false);
    assert.equal(result.rawCustody.manifestBytes.equals(
      canonicalReceiptBytes(bundle.manifest),
    ), true);
    assert.equal(result.rawCustody.slotReceiptBytesByRunSlotId.size, 5);
    assert.equal(
      result.rawCustody.artifactBytesBySha256.size,
      bundle.artifactBytesBySha256.size,
    );
    assert.equal(
      result.artifactReferences.includes(bundle.manifest.source.dataSnapshotSha256),
      true,
    );
    assert.equal(
      result.artifactReferences.includes(
        bundle.source.sourceIdentity.deployedSourceProofSha256,
      ),
      false,
    );
    assert.equal(
      result.artifactReferences.includes(
        bundle.source.sourceIdentity.targetHostReceiptSha256,
      ),
      false,
    );
  });
});

test("production reader rejects caller-selected input before fixed custody access", async () => {
  await assert.rejects(
    readBackendPerformancePhysicalSession({ rootDir: "/tmp/not-authority" }),
    { code: "physical-custody.arguments" },
  );
});

test("synthetic reader rejects canonical source authority injection", async () => {
  const bundle = completeBundle();
  bundle.source.canonicalEligible = true;

  await assert.rejects(
    readSyntheticBackendPerformancePhysicalSession({
      rootDir: "/tmp/not-read",
      source: bundle.source,
    }),
    { code: "physical-custody.source-authority" },
  );
});

test("rejects noncanonical JSON before structural promotion", async () => {
  await withFixture(async ({ bundle, rootDir }) => {
    await writeFile(
      join(rootDir, "manifest.json"),
      `${JSON.stringify(bundle.manifest, null, 2)}\n`,
      { mode: 0o600 },
    );

    await assert.rejects(
      readSyntheticBackendPerformancePhysicalSession({
        rootDir,
        source: bundle.source,
      }),
      { code: "physical-custody.canonical-json" },
    );
  });
});

test("rejects any recorded incomplete response", async () => {
  await withFixture(async ({ bundle, rootDir }) => {
    bundle.terminalRowsDocument.enteredIncompleteAttemptIds = [
      bundle.terminalRowsDocument.terminalRows[0].attemptId,
    ];
    await writeFile(
      join(rootDir, "terminal-rows.json"),
      canonicalReceiptBytes(bundle.terminalRowsDocument),
      { mode: 0o600 },
    );

    await assert.rejects(
      readSyntheticBackendPerformancePhysicalSession({
        rootDir,
        source: bundle.source,
      }),
      { code: "physical-custody.incomplete" },
    );
  });
});

test("rejects source custody binding drift", async () => {
  await withFixture(async ({ bundle, rootDir }) => {
    bundle.source.sourceIdentity.release = "different-release";

    await assert.rejects(
      readSyntheticBackendPerformancePhysicalSession({
        rootDir,
        source: bundle.source,
      }),
      { code: "physical-custody.source-binding" },
    );
  });
});

test("rejects extra artifacts without raw producer promotion", async () => {
  await withFixture(async ({ bundle, rootDir }) => {
    const extra = Buffer.from("unreferenced artifact\n", "utf8");
    await writeFile(
      join(rootDir, "artifacts", `${sha256(extra)}.bin`),
      extra,
      { mode: 0o600 },
    );

    await assert.rejects(
      readSyntheticBackendPerformancePhysicalSession({
        rootDir,
        source: bundle.source,
      }),
      { code: "physical-custody.membership" },
    );
  });
});

test("rejects raw artifact digest drift", async () => {
  await withFixture(async ({ bundle, rootDir }) => {
    const [identity] = bundle.artifactBytesBySha256.keys();
    await writeFile(
      join(rootDir, "artifacts", `${identity}.bin`),
      Buffer.from("drifted artifact\n", "utf8"),
      { mode: 0o600 },
    );

    await assert.rejects(
      readSyntheticBackendPerformancePhysicalSession({
        rootDir,
        source: bundle.source,
      }),
      { code: "physical-custody.artifact-digest" },
    );
  });
});

test("rejects a symbolic link substituted for a private receipt", async () => {
  await withFixture(async ({ bundle, rootDir }) => {
    const manifestPath = join(rootDir, "manifest.json");
    await rm(manifestPath);
    await symlink(join(rootDir, "terminal-rows.json"), manifestPath);

    await assert.rejects(
      readSyntheticBackendPerformancePhysicalSession({ rootDir, source: bundle.source }),
      { code: "physical-custody.path-symlink" },
    );
  });
});

test("rejects a hard-linked private receipt", async () => {
  await withFixture(async ({ bundle, rootDir }) => {
    const manifestPath = join(rootDir, "manifest.json");
    await rm(manifestPath);
    await link(join(rootDir, "terminal-rows.json"), manifestPath);

    await assert.rejects(
      readSyntheticBackendPerformancePhysicalSession({ rootDir, source: bundle.source }),
      { code: "physical-custody.file" },
    );
  });
});

test("rejects nonprivate file and directory modes", async (testContext) => {
  await testContext.test("file", async () => {
    await withFixture(async ({ bundle, rootDir }) => {
      await chmod(join(rootDir, "manifest.json"), 0o644);
      await assert.rejects(
        readSyntheticBackendPerformancePhysicalSession({ rootDir, source: bundle.source }),
        { code: "physical-custody.file" },
      );
    });
  });
  await testContext.test("directory", async () => {
    await withFixture(async ({ bundle, rootDir }) => {
      await chmod(join(rootDir, "slots"), 0o755);
      await assert.rejects(
        readSyntheticBackendPerformancePhysicalSession({ rootDir, source: bundle.source }),
        { code: "physical-custody.path" },
      );
    });
  });
});

test("rejects exact-byte path replacement after an admitted receipt read", async (testContext) => {
  await withFixture(async ({ bundle, rootDir }) => {
    const manifestPath = join(rootDir, "manifest.json");
    const probe = await open(manifestPath, "r");
    const handlePrototype = Object.getPrototypeOf(probe);
    const originalRead = handlePrototype.read;
    await probe.close();
    let replaced = false;
    testContext.mock.method(handlePrototype, "read", async function (...args) {
      // replace an earlier receipt during a later artifact read without a timing race
      if (!replaced && (await realpath(`/proc/self/fd/${String(this.fd)}`)).startsWith(
        `${join(rootDir, "artifacts")}/`,
      )) {
        replaced = true;
        const replacement = join(rootDir, "replacement.json");
        await writeFile(replacement, canonicalReceiptBytes(bundle.manifest), { mode: 0o600 });
        await rename(replacement, manifestPath);
      }
      return originalRead.apply(this, args);
    });
    await assert.rejects(
      readSyntheticBackendPerformancePhysicalSession({ rootDir, source: bundle.source }),
      { code: "physical-custody.file" },
    );
    assert.equal(replaced, true);
  });
});
