import assert from "node:assert/strict";
import test from "node:test";

import {
  BACKEND_PERFORMANCE_PHYSICAL_RUN_SLOT_VERSION,
  BACKEND_PERFORMANCE_PHYSICAL_SESSION_VALIDATION_VERSION,
  BACKEND_PERFORMANCE_PHYSICAL_SESSION_VERSION,
  validateBackendPerformancePhysicalSessionBundle,
} from "./backend-performance-direct-physical-session.mjs";
import {
  projectBackendPerformanceDirectNativeSlotMetrics,
} from "./backend-performance-direct-native-slot-metrics.mjs";
import {
  BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256,
  BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION,
  buildBackendPerformanceFunctionalSchedule,
} from "./backend-performance-functional-schedule.mjs";
import { receiptSha256 } from "./backend-performance-receipts.mjs";

// create one stable synthetic digest
function digest(character) {
  return character.repeat(64);
}

// flatten the exact source-owned v4 schedule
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
  // build one exact terminal row for each planned attempt
  (attempt, index) => terminalRow(attempt, index),
);
const NATIVE_METRICS = projectBackendPerformanceDirectNativeSlotMetrics({
  enteredIncompleteAttemptIds: [],
  terminalRows: TERMINAL_ROWS,
});
const ATTEMPT_BY_ID = new Map(PLAN.map(
  // index one source-owned attempt
  (attempt) => [attempt.attemptId, attempt],
));

// create one lifecycle receipt over an exact source subset
function lifecycle({ attemptIds, kind, ordinal, slotIndex }) {
  const second = slotIndex * 10 + ordinal * 2;
  return {
    cachePolicySha256: digest("8"),
    clientPacketSha256: digest((1 + slotIndex).toString(16)),
    completedAt: `2026-11-27T00:00:${String(second + 1).padStart(2, "0")}.000Z`,
    fixtureIdentitySha256: kind === "live-readonly"
      ? null
      : digest((10 + ordinal).toString(16)),
    kind,
    lifecycleId: `physical-slot-${String(slotIndex + 1).padStart(2, "0")}-lifecycle-${String(ordinal + 1)}`,
    limitsSha256: digest("7"),
    resourceReceiptSha256s: [digest((12 + ordinal).toString(16))],
    sourceAttemptIds: attemptIds,
    startedAt: `2026-11-27T00:00:${String(second).padStart(2, "0")}.000Z`,
    targetPacketSha256: digest((6 + slotIndex).toString(16)),
    topologySha256: digest("6"),
  };
}

// build one complete structural bundle without physical authority
function completeBundle() {
  const manifest = {
    contractVersion: BACKEND_PERFORMANCE_PHYSICAL_SESSION_VERSION,
    generation: "node-v1",
    measurement: {
      cachePolicySha256: digest("8"),
      clientHostReceiptSha256: digest("1"),
      clientRuntimeSha256: digest("3"),
      clientSha256: digest("5"),
      controllerSha256: digest("4"),
      limitsSha256: digest("7"),
      resourceCollectorSha256: digest("9"),
      targetHostReceiptSha256: digest("2"),
      topologySha256: digest("6"),
      transportPolicySha256: digest("a"),
    },
    role: "baseline",
    sessionId: "physical-baseline-node-v1-20261127T000000Z",
    source: {
      configSha256: digest("d"),
      dataSnapshotSha256: digest("c"),
      deployedSourceProofSha256: digest("1"),
      imageIdentitiesSha256: digest("b"),
      inventorySha256: digest("e"),
      liveStatusReceiptSha256: digest("f"),
      measurementSourceReceiptSha256: digest("2"),
      release: "release-2026-11-27",
      releaseEnvironmentSha256: digest("3"),
      runtimeMapSha256: digest("4"),
      schemaRelease: "schema-2026-11-27",
      sourceRevision: "62c233aa1c8246964b6562c59c7380867794eff3",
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
    // bind one exact source slot to three independent lifecycles
    (slot, slotIndex) => {
      const warmIds = [];
      const coldIds = [];
      const onceIds = [];
      // partition without changing order inside any lifecycle
      for (const attemptId of slot.sourceAttemptIds) {
        const stratum = ATTEMPT_BY_ID.get(attemptId).stratum;
        // separate warm live observations
        if (stratum === "warm") {
          warmIds.push(attemptId);
        // separate cold disposable observations
        } else if (stratum.endsWith("-cold")) {
          coldIds.push(attemptId);
        } else {
          onceIds.push(attemptId);
        }
      }
      const lifecycles = [
        lifecycle({ attemptIds: warmIds, kind: "live-readonly", ordinal: 0, slotIndex }),
        lifecycle({ attemptIds: coldIds, kind: "disposable-fixture", ordinal: 1, slotIndex }),
        lifecycle({ attemptIds: onceIds, kind: "disposable-fixture", ordinal: 2, slotIndex }),
      ];
      return {
        completedAt: lifecycles.at(-1).completedAt,
        contractVersion: BACKEND_PERFORMANCE_PHYSICAL_RUN_SLOT_VERSION,
        lifecycles,
        manifestSha256,
        runSlotId: slot.runSlotId,
        sourceAttemptIds: [...slot.sourceAttemptIds],
        sourceAttemptSetSha256: slot.sourceAttemptSetSha256,
        startedAt: lifecycles[0].startedAt,
        terminalRowsSha256: slot.terminalRowsSha256,
      };
    },
  );
  return { manifest, slotReceipts, terminalRows: TERMINAL_ROWS };
}

test("admits one complete structural session without native or official authority", () => {
  const bundle = completeBundle();
  const result = validateBackendPerformancePhysicalSessionBundle(bundle);

  assert.equal(
    result.contractVersion,
    BACKEND_PERFORMANCE_PHYSICAL_SESSION_VALIDATION_VERSION,
  );
  assert.equal(result.structuralValid, true);
  assert.equal(result.nativeEligible, false);
  assert.equal(result.officialTarget, null);
  assert.deepEqual(result.authorityGates, {
    canonicalSourceAuthority: "required",
    rawProducerCustody: "required",
    resourceEvidenceAuthority: "required",
  });
  assert.equal(result.manifestSha256, receiptSha256(bundle.manifest));
  assert.equal(result.slotReceiptSha256s.length, 5);
  assert.equal(result.nativeSlotMetrics.slots.length, 5);
  assert.equal(Object.isFrozen(result), true);
  assert.equal(Object.isFrozen(result.nativeSlotMetrics), true);
});

test("rejects an incomplete raw terminal cohort", () => {
  const bundle = completeBundle();
  bundle.terminalRows = bundle.terminalRows.slice(0, -1);

  assert.throws(
    () => validateBackendPerformancePhysicalSessionBundle(bundle),
    { code: "direct-native-slot-metrics.incomplete-custody" },
  );
});

test("rejects a duplicate raw terminal attempt", () => {
  const bundle = completeBundle();
  bundle.terminalRows = [...bundle.terminalRows, { ...bundle.terminalRows[0] }];

  assert.throws(
    () => validateBackendPerformancePhysicalSessionBundle(bundle),
    { code: "direct-native-cohort.duplicate-attempt" },
  );
});

test("rejects an overlapping lifecycle partition", () => {
  const bundle = completeBundle();
  bundle.slotReceipts[0].lifecycles[1].sourceAttemptIds.push(
    bundle.slotReceipts[0].lifecycles[0].sourceAttemptIds[0],
  );

  assert.throws(
    () => validateBackendPerformancePhysicalSessionBundle(bundle),
    { code: "physical-session.attempt-partition" },
  );
});

test("rejects a complete lifecycle partition that inverts source order", () => {
  const bundle = completeBundle();
  const [, cold, once] = bundle.slotReceipts[0].lifecycles;
  [cold.sourceAttemptIds, once.sourceAttemptIds] = [once.sourceAttemptIds, cold.sourceAttemptIds];

  assert.throws(
    () => validateBackendPerformancePhysicalSessionBundle(bundle),
    { code: "physical-session.attempt-partition" },
  );
});

test("rejects individually valid slots with overlapping execution times", () => {
  const bundle = completeBundle();
  const [first, second] = bundle.slotReceipts;

  // retain the second slot's internal chronology while moving it over the first
  for (let index = 0; index < second.lifecycles.length; index += 1) {
    second.lifecycles[index].startedAt = first.lifecycles[index].startedAt;
    second.lifecycles[index].completedAt = first.lifecycles[index].completedAt;
  }
  second.startedAt = first.startedAt;
  second.completedAt = first.completedAt;

  assert.throws(
    () => validateBackendPerformancePhysicalSessionBundle(bundle),
    { code: "physical-session.slot-order" },
  );
});

test("rejects a lifecycle subset that does not cover its slot", () => {
  const bundle = completeBundle();
  bundle.slotReceipts[0].lifecycles[0].sourceAttemptIds.pop();

  assert.throws(
    () => validateBackendPerformancePhysicalSessionBundle(bundle),
    { code: "physical-session.attempt-partition" },
  );
});

test("rejects terminal row digest drift", () => {
  const bundle = completeBundle();
  bundle.slotReceipts[0].terminalRowsSha256 = digest("0");

  assert.throws(
    () => validateBackendPerformancePhysicalSessionBundle(bundle),
    { code: "physical-session.slot-binding" },
  );
});

test("rejects fixed session policy drift", () => {
  const bundle = completeBundle();
  bundle.manifest.workload.policy.pacingMs = 501;

  assert.throws(
    () => validateBackendPerformancePhysicalSessionBundle(bundle),
    { code: "physical-session.workload" },
  );
});
