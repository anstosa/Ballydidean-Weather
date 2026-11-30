import assert from "node:assert/strict";
import test from "node:test";

import {
  BACKEND_PERFORMANCE_DIRECT_NATIVE_SLOT_METRICS_VERSION,
  projectBackendPerformanceDirectNativeSlotMetrics,
} from "./backend-performance-direct-native-slot-metrics.mjs";
import { buildBackendPerformanceFunctionalSchedule } from
  "./backend-performance-functional-schedule.mjs";
import { receiptSha256 } from "./backend-performance-receipts.mjs";

// flatten the exact v4 source schedule
function plannedAttempts() {
  return buildBackendPerformanceFunctionalSchedule().runSlots.flatMap(
    // retain every source group in slot order
    (runSlot) => runSlot.groups.flatMap(
      // retain every exact source attempt
      (group) => group.attempts,
    ),
  );
}

const PLAN = plannedAttempts();

// build one complete raw terminal row
function terminalRow(attempt, index, terminalCategory = "completed") {
  return {
    attemptId: attempt.attemptId,
    elapsedNanoseconds: 10_000 + ((index * 7919) % 1_000_003),
    errorCategory: terminalCategory === "completed" ? null : "http",
    httpStatus: terminalCategory === "completed" ? 200 : 502,
    operationId: attempt.operationId,
    preparationClassification: attempt.stratum === "warm"
      ? "not-required"
      : `prepared-${attempt.stratum}`,
    requestBodyBytes: index % 17,
    responseBodyBytes: 500 + index % 113,
    runSlotId: attempt.runSlotId,
    semanticClassification: terminalCategory === "completed"
      ? "ordinary-observed"
      : "ordinary-http-error",
    stratum: attempt.stratum,
    terminalCategory,
  };
}

// build complete rows with intentionally different per-slot error counts
function completeRows() {
  const indexWithinSlot = new Map();
  return PLAN.map(
    // retain every exact source attempt once
    (attempt, index) => {
      const slotIndex = indexWithinSlot.get(attempt.runSlotId) ?? 0;
      indexWithinSlot.set(attempt.runSlotId, slotIndex + 1);
      const slotNumber = Number(attempt.runSlotId.at(-1));
      return terminalRow(
        attempt,
        index,
        slotIndex < slotNumber ? "error" : "completed",
      );
    },
  );
}

const COMPLETE_ROWS = completeRows();

// calculate one independent nearest-rank statistic
function nearestRank(values, percentile) {
  const sorted = [...values].sort(
    // sort exact integer observations
    (left, right) => left - right,
  );
  return sorted[Math.ceil((sorted.length * percentile) / 100) - 1];
}

test("projects complete exact five-slot native metrics without eligibility authority", () => {
  const projection = projectBackendPerformanceDirectNativeSlotMetrics({
    enteredIncompleteAttemptIds: [],
    terminalRows: COMPLETE_ROWS,
  });

  assert.equal(
    projection.contractVersion,
    BACKEND_PERFORMANCE_DIRECT_NATIVE_SLOT_METRICS_VERSION,
  );
  assert.deepEqual(projection.schedule.runSlotIds, [
    "run-slot-01",
    "run-slot-02",
    "run-slot-03",
    "run-slot-04",
    "run-slot-05",
  ]);
  assert.equal(projection.schedule.plannedAttempts, 6275);
  assert.equal(projection.schedule.attemptsPerRunSlot, 1255);
  assert.equal(projection.slots.length, 5);
  assert.deepEqual(projection.slots.map(
    // retain exact source slot order
    (slot) => [slot.runSlotId, slot.order],
  ), [
    ["run-slot-01", 1],
    ["run-slot-02", 2],
    ["run-slot-03", 3],
    ["run-slot-04", 4],
    ["run-slot-05", 5],
  ]);
  assert.ok(projection.slots.every(
    // require one common complete logical schedule identity
    (slot) => slot.logicalWorkloadSha256
      === projection.normalizedLogicalWorkloadSha256,
  ));
  assert.ok(projection.slots.every(
    // require every exact source identity in authoritative order
    (slot) => slot.sourceAttemptIds.length === 1255
      && slot.sourceAttemptSetSha256
        === receiptSha256([...slot.sourceAttemptIds].sort()),
  ));
  assert.equal(new Set(projection.slots.map(
    // retain one physical source attempt set identity
    (slot) => slot.sourceAttemptSetSha256,
  )).size, 5);
  assert.deepEqual(projection.slots.map(
    // retain intentionally unequal ordinary error counts
    (slot) => slot.summary.terminalCounts.error,
  ), [1, 2, 3, 4, 5]);
  assert.ok(projection.slots.every(
    // require complete slot and detailed denominators
    (slot) => slot.summary.denominator.complete
      && slot.summary.denominator.plannedAttempts === 1255
      && slot.operationStrata.every(
        // require each operation and stratum denominator
        (summary) => summary.denominator.complete,
      ),
  ));
  assert.equal(Object.hasOwn(projection, "nativeEligible"), false);
  assert.equal(Object.hasOwn(projection, "officialTarget"), false);
  assert.equal(Object.hasOwn(projection, "resourceEvidence"), false);
  assert.equal(Object.isFrozen(projection), true);
  assert.equal(Object.isFrozen(projection.slots[0].targetReadyMetrics), true);
});

test("denies the historical-shaped partial native cohort", () => {
  const warmRows = COMPLETE_ROWS.filter(
    // retain the 5600 exact warm terminal rows
    (row) => row.stratum === "warm",
  );
  const firstSlotDbCold = COMPLETE_ROWS.filter(
    // retain first-slot database cold rows in source order
    (row) => row.runSlotId === "run-slot-01" && row.stratum === "db-os-cold",
  );
  const terminalRows = [...warmRows, ...firstSlotDbCold.slice(0, 18)];
  const incompleteAttemptId = firstSlotDbCold[18].attemptId;

  assert.equal(terminalRows.length, 5618);
  assert.throws(
    () => projectBackendPerformanceDirectNativeSlotMetrics({
      enteredIncompleteAttemptIds: [incompleteAttemptId],
      terminalRows,
    }),
    { code: "direct-native-slot-metrics.incomplete-custody" },
  );
});

test("inherits strict duplicate terminal row rejection", () => {
  assert.throws(
    () => projectBackendPerformanceDirectNativeSlotMetrics({
      enteredIncompleteAttemptIds: [],
      terminalRows: [...COMPLETE_ROWS, { ...COMPLETE_ROWS[0] }],
    }),
    { code: "direct-native-cohort.duplicate-attempt" },
  );
});

test("canonicalizes caller row order into source slot order", () => {
  const forward = projectBackendPerformanceDirectNativeSlotMetrics({
    enteredIncompleteAttemptIds: [],
    terminalRows: COMPLETE_ROWS,
  });
  const reversed = projectBackendPerformanceDirectNativeSlotMetrics({
    enteredIncompleteAttemptIds: [],
    terminalRows: [...COMPLETE_ROWS].reverse(),
  });

  assert.deepEqual(reversed, forward);
  const firstSlotRows = COMPLETE_ROWS.slice(0, 1255);
  assert.equal(
    forward.slots[0].terminalRowsSha256,
    receiptSha256(firstSlotRows),
  );
  assert.equal(
    forward.slots[0].sourceAttemptTerminalRowsSha256,
    receiptSha256(firstSlotRows.map(
      // retain exact source identity and terminal row pairs
      (terminal) => ({ attemptId: terminal.attemptId, terminalRow: terminal }),
    )),
  );
});

test("derives exact p50 p95 cold maxima and target-shaped measured metrics", () => {
  const projection = projectBackendPerformanceDirectNativeSlotMetrics({
    enteredIncompleteAttemptIds: [],
    terminalRows: COMPLETE_ROWS,
  });
  const slot = projection.slots[0];
  const rowsById = new Map(COMPLETE_ROWS.map(
    // index one terminal duration
    (row) => [row.attemptId, row],
  ));
  const warm = slot.latencyDiagnostics.find(
    // select one multi-observation warm bucket
    (diagnostic) => diagnostic.stratum === "warm"
      && diagnostic.plannedAttempts > 1,
  );
  const cold = slot.latencyDiagnostics.find(
    // select one measured cold bucket
    (diagnostic) => diagnostic.stratum === "db-os-cold",
  );
  assert.ok(warm);
  assert.ok(cold);
  const warmValues = warm.sourceAttemptIds.map(
    // recover one exact source duration
    (attemptId) => rowsById.get(attemptId).elapsedNanoseconds,
  );
  const coldValues = cold.sourceAttemptIds.map(
    // recover one exact cold duration
    (attemptId) => rowsById.get(attemptId).elapsedNanoseconds,
  );
  assert.deepEqual(warm.elapsedNanoseconds, {
    coldMaximum: null,
    p50: nearestRank(warmValues, 50),
    p95: nearestRank(warmValues, 95),
  });
  assert.deepEqual(cold.elapsedNanoseconds, {
    coldMaximum: Math.max(...coldValues),
    p50: nearestRank(coldValues, 50),
    p95: nearestRank(coldValues, 95),
  });
  assert.ok(slot.latencyDiagnostics.every(
    // retain measured warm and cold strata only
    (diagnostic) => diagnostic.stratum === "warm"
      || diagnostic.stratum.endsWith("-cold"),
  ));
  const coldDiagnosticCount = slot.latencyDiagnostics.filter(
    // count each cold maximum metric
    (diagnostic) => diagnostic.elapsedNanoseconds.coldMaximum !== null,
  ).length;
  assert.equal(
    slot.targetReadyMetrics.length,
    (slot.latencyDiagnostics.length * 2) + coldDiagnosticCount,
  );
  const warmP50 = slot.targetReadyMetrics.find(
    // select the exact warm p50 identity
    (metric) => metric.identity.metricId
      === `${warm.operationId}.warm.p50`,
  );
  assert.deepEqual(warmP50, {
    identity: {
      metricId: `${warm.operationId}.warm.p50`,
      scope: "bound-origin",
      service: warm.operationId.split(".")[0],
      statistic: "nearest-rank-p50",
      stratum: "warm",
      unit: "nanoseconds",
      workload: warm.operationId,
    },
    physicalLowerBound: 0,
    value: warm.elapsedNanoseconds.p50,
  });
  assert.ok(slot.targetReadyMetrics.every(
    // exclude once-per-run and retain only measured latency statistics
    (metric) => metric.identity.stratum !== "once-per-run"
      && ["nearest-rank-p50", "nearest-rank-p95", "maximum"].includes(
        metric.identity.statistic,
      ),
  ));
  const coldMaximum = slot.targetReadyMetrics.find(
    // select the exact cold maximum identity
    (metric) => metric.identity.metricId
      === `${cold.operationId}.${cold.stratum}.max`,
  );
  assert.deepEqual(coldMaximum, {
    identity: {
      metricId: `${cold.operationId}.${cold.stratum}.max`,
      scope: "bound-origin",
      service: cold.operationId.split(".")[0],
      statistic: "maximum",
      stratum: cold.stratum,
      unit: "nanoseconds",
      workload: cold.operationId,
    },
    physicalLowerBound: 0,
    value: cold.elapsedNanoseconds.coldMaximum,
  });
});
