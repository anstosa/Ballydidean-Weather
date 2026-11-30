import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

import {
  assembleBackendPerformanceDirectNativeCohort,
} from "./backend-performance-direct-native-cohort.mjs";
import {
  BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256,
  BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION,
  buildBackendPerformanceFunctionalSchedule,
} from "./backend-performance-functional-schedule.mjs";
import { receiptSha256 } from "./backend-performance-receipts.mjs";

export const BACKEND_PERFORMANCE_DIRECT_NATIVE_SLOT_METRICS_VERSION =
  "weather-backend-performance-direct-native-slot-metrics/v1";

const EXPECTED_RUN_SLOT_IDS = Object.freeze([
  "run-slot-01",
  "run-slot-02",
  "run-slot-03",
  "run-slot-04",
  "run-slot-05",
]);
const EXPECTED_ATTEMPTS_PER_SLOT = 1255;
const EXPECTED_GROUPS_PER_SLOT = 59;
const EXPECTED_PLANNED_ATTEMPTS = 6275;
const WORKLOAD_SHA256 = "b44eb296f1145a55202e941e24e750c0b0d5a4c37075c6f8e9ca346470bca53f";
const WORKLOAD_URL = new URL("../config/backend-performance-workload-v2.json", import.meta.url);
const EXPECTED_STRATUM_COUNTS = Object.freeze({
  "application-cache-cold": 3,
  "db-os-cold": 28,
  "once-per-run": 76,
  "process-pool-cold": 28,
  warm: 1120,
});
const MEASURED_STRATA = new Set([
  "application-cache-cold",
  "db-os-cold",
  "process-pool-cold",
  "warm",
]);
const COLD_STRATA = new Set([
  "application-cache-cold",
  "db-os-cold",
  "process-pool-cold",
]);

// create one coded slot projection error
function fail(code, message) {
  const error = new Error(message);
  error.code = code;
  throw error;
}

// require one slot projection invariant
function requireInvariant(condition, code, message) {
  // fail closed on incomplete or drifting source evidence
  if (!condition) {
    fail(code, message);
  }
}

// compare text by code units
function compareText(left, right) {
  // preserve equal text
  if (left === right) {
    return 0;
  }
  return left < right ? -1 : 1;
}

// freeze one complete projection
function deepFreeze(value) {
  // freeze nested values first
  if (value !== null && typeof value === "object" && !Object.isFrozen(value)) {
    // visit every nested child
    for (const child of Object.values(value)) {
      deepFreeze(child);
    }
    Object.freeze(value);
  }
  return value;
}

// flatten one source run slot
function flattenRunSlot(runSlot) {
  return runSlot.groups.flatMap(
    // retain each exact source group order
    (group) => group.attempts,
  );
}

// count one source run slot by stratum
function countStrata(attempts) {
  const counts = new Map();
  // retain every source attempt once
  for (const attempt of attempts) {
    counts.set(attempt.stratum, (counts.get(attempt.stratum) ?? 0) + 1);
  }
  return Object.fromEntries([...counts.entries()].sort(
    // stabilize exact stratum identities
    ([left], [right]) => compareText(left, right),
  ));
}

// verify the fixed five-slot v4 source shape
function verifyScheduleShape(schedule) {
  requireInvariant(
    schedule.contractVersion === BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION
      && schedule.definition?.sha256 === BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256
      && schedule.totals?.plannedAttempts === EXPECTED_PLANNED_ATTEMPTS
      && schedule.runSlots.length === EXPECTED_RUN_SLOT_IDS.length,
    "direct-native-slot-metrics.schedule",
    "authoritative v4 schedule identity or total changed",
  );
  // verify every ordered run slot independently
  for (let index = 0; index < schedule.runSlots.length; index += 1) {
    const runSlot = schedule.runSlots[index];
    const attempts = flattenRunSlot(runSlot);
    requireInvariant(
      runSlot.id === EXPECTED_RUN_SLOT_IDS[index]
        && runSlot.order === index + 1
        && runSlot.groups.length === EXPECTED_GROUPS_PER_SLOT
        && attempts.length === EXPECTED_ATTEMPTS_PER_SLOT
        && JSON.stringify(countStrata(attempts))
          === JSON.stringify(EXPECTED_STRATUM_COUNTS),
      "direct-native-slot-metrics.schedule",
      `authoritative v4 run slot ${String(index + 1)} changed shape`,
    );
  }
}

// remove physical attempt identity from one logical attempt
function normalizeLogicalAttempt(attempt) {
  return {
    deadlineMs: attempt.deadlineMs,
    groupId: attempt.groupId,
    operationId: attempt.operationId,
    ordinal: attempt.ordinal,
    originalOrdinal: attempt.originalOrdinal,
    originalOrderWithinGroup: attempt.originalOrderWithinGroup,
    projectedOrderWithinGroup: attempt.projectedOrderWithinGroup,
    stratum: attempt.stratum,
    timeoutPolicy: attempt.timeoutPolicy,
  };
}

// derive one slot-independent complete logical group plan
function normalizeLogicalRunSlot(runSlot) {
  return {
    groups: runSlot.groups.map(
      // retain exact group order and restoration semantics
      (group) => ({
        attempts: group.attempts.map(
          // retain exact logical attempt order and constraints
          (attempt) => normalizeLogicalAttempt(attempt),
        ),
        dependsOnGroupId: group.dependsOnGroupId,
        finalRestore: group.finalRestore,
        id: group.id,
        operationOrder: group.operationOrder,
        order: group.order,
        originalOrder: group.originalOrder,
        preState: group.preState,
      }),
    ),
  };
}

// load the pinned logical operation definitions
function loadWorkloadOperations() {
  const bytes = readFileSync(WORKLOAD_URL);
  requireInvariant(
    createHash("sha256").update(bytes).digest("hex") === WORKLOAD_SHA256,
    "direct-native-slot-metrics.workload",
    "backend performance workload identity changed",
  );
  const workload = JSON.parse(bytes.toString("utf8"));
  requireInvariant(
    Array.isArray(workload.operations),
    "direct-native-slot-metrics.workload",
    "backend performance workload operations are missing",
  );
  return new Map(workload.operations.map(
    // index one pinned logical operation
    (operation) => [operation.id, operation],
  ));
}

// derive exact measured HTTP and functional oracle semantics
function buildLogicalOperations(schedule, workloadOperationById) {
  const measuredAttempts = flattenRunSlot(schedule.runSlots[0]).filter(
    // retain target-measured warm and cold operations
    (attempt) => MEASURED_STRATA.has(attempt.stratum),
  );
  const operationIds = [...new Set(measuredAttempts.map(
    // retain one logical operation identity
    (attempt) => attempt.operationId,
  ))];
  const oracleById = new Map(schedule.functionalOracles.operations.map(
    // index one reviewed functional oracle
    (oracle) => [oracle.operationId, oracle],
  ));
  const httpOperations = operationIds.map(
    // bind exact source HTTP semantics without an origin or generation
    (operationId) => {
      const workloadOperation = workloadOperationById.get(operationId);
      requireInvariant(
        workloadOperation !== undefined
          && workloadOperation.exactHttp !== null
          && workloadOperation.nodeArgv === null,
        "direct-native-slot-metrics.workload",
        `${operationId} does not expose exact measured HTTP semantics`,
      );
      const matchingAttempts = measuredAttempts.filter(
        // retain every measured stratum for one operation
        (attempt) => attempt.operationId === operationId,
      );
      requireInvariant(
        matchingAttempts.every(
          // require source attempt and operation timeout agreement
          (attempt) => attempt.timeoutPolicy === workloadOperation.timeoutPolicy,
        ),
        "direct-native-slot-metrics.workload",
        `${operationId} timeout policy differs from the logical workload`,
      );
      return {
        http: workloadOperation.exactHttp,
        operationId,
      };
    },
  );
  const functionalOperations = operationIds.map(
    // retain one complete reviewed oracle row
    (operationId) => oracleById.get(operationId),
  );
  requireInvariant(
    functionalOperations.every(
      // require one exact oracle for every measured operation
      (oracle) => oracle !== undefined,
    ),
    "direct-native-slot-metrics.workload",
    "measured logical operations do not have complete functional oracles",
  );
  return {
    functionalOracles: {
      contractVersion: schedule.functionalOracles.contractVersion,
      dataHandlingConventions: schedule.functionalOracles.dataHandlingConventions,
      operations: functionalOperations,
    },
    httpOperations,
  };
}

// derive and prove one common normalized logical workload identity
function buildNormalizedLogicalWorkloadIdentity(schedule) {
  const normalizedRunSlots = schedule.runSlots.map(
    // retain every fixed schedule field after slot normalization
    (runSlot) => normalizeLogicalRunSlot(runSlot),
  );
  const normalizedSlotSha256 = receiptSha256(normalizedRunSlots[0]);
  // prove all physical slots carry the same complete logical plan
  for (let index = 1; index < normalizedRunSlots.length; index += 1) {
    requireInvariant(
      receiptSha256(normalizedRunSlots[index]) === normalizedSlotSha256,
      "direct-native-slot-metrics.logical-schedule",
      `run slot ${String(index + 1)} differs from the common logical schedule`,
    );
  }
  const logicalOperations = buildLogicalOperations(schedule, loadWorkloadOperations());
  return receiptSha256({
    definitionSha256: BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256,
    functionalOracles: logicalOperations.functionalOracles,
    groups: normalizedRunSlots[0].groups,
    httpOperations: logicalOperations.httpOperations,
    scheduleContractVersion: BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION,
  });
}

// select one raw nearest-rank percentile
function nearestRank(values, percentile) {
  const sorted = [...values].sort(
    // sort exact integer observations
    (left, right) => left - right,
  );
  return sorted[Math.ceil((percentile * sorted.length) / 100) - 1];
}

// create one exact lower-is-better target metric
function buildMetric(operationId, stratum, statistic, suffix, value) {
  return {
    identity: {
      metricId: `${operationId}.${stratum}.${suffix}`,
      scope: "bound-origin",
      service: operationId.split(".")[0],
      statistic,
      stratum,
      unit: "nanoseconds",
      workload: operationId,
    },
    physicalLowerBound: 0,
    value,
  };
}

// derive one measured operation-stratum latency record
function buildLatencyDiagnostic(summary, terminalById) {
  const elapsedValues = summary.sourceAttemptIds.map(
    // recover one validated terminal duration in source order
    (attemptId) => terminalById.get(attemptId).elapsedNanoseconds,
  );
  const p50 = nearestRank(elapsedValues, 50);
  const p95 = nearestRank(elapsedValues, 95);
  requireInvariant(
    p95 === summary.elapsedNanoseconds.p95,
    "direct-native-slot-metrics.latency",
    `${summary.operationId} ${summary.stratum} p95 differs from cohort custody`,
  );
  return {
    elapsedNanoseconds: {
      coldMaximum: COLD_STRATA.has(summary.stratum)
        ? Math.max(...elapsedValues)
        : null,
      p50,
      p95,
    },
    observedAttempts: summary.denominator.terminalAttempts,
    operationId: summary.operationId,
    plannedAttempts: summary.denominator.plannedAttempts,
    sourceAttemptIds: summary.sourceAttemptIds,
    statistics: {
      p50: "nearest-rank-p50",
      p95: "nearest-rank-p95",
    },
    stratum: summary.stratum,
    unit: "nanoseconds",
  };
}

// derive exact p50 and p95 target-shaped metrics
function buildTargetReadyMetrics(diagnostics) {
  return diagnostics.flatMap(
    // retain exact source-derived lower-is-better statistics
    (diagnostic) => {
      const metrics = [buildMetric(
        diagnostic.operationId,
        diagnostic.stratum,
        diagnostic.statistics.p50,
        "p50",
        diagnostic.elapsedNanoseconds.p50,
      ), buildMetric(
        diagnostic.operationId,
        diagnostic.stratum,
        diagnostic.statistics.p95,
        "p95",
        diagnostic.elapsedNanoseconds.p95,
      )];
      // retain the required cold maximum diagnostic as a target metric
      if (diagnostic.elapsedNanoseconds.coldMaximum !== null) {
        metrics.push(buildMetric(
          diagnostic.operationId,
          diagnostic.stratum,
          "maximum",
          "max",
          diagnostic.elapsedNanoseconds.coldMaximum,
        ));
      }
      return metrics;
    },
  );
}

// bind one complete physical slot to its raw terminal rows
function buildSlotRecord({
  cohort,
  normalizedLogicalWorkloadSha256,
  runSlot,
  terminalById,
}) {
  const summary = cohort.summaries.runSlots.find(
    // select the exact source slot summary
    (candidate) => candidate.runSlotId === runSlot.id,
  );
  const operationStrata = cohort.summaries.runSlotOperationStrata.filter(
    // retain all per-operation and stratum denominators for this slot
    (candidate) => candidate.runSlotId === runSlot.id,
  );
  const sourceAttemptIds = flattenRunSlot(runSlot).map(
    // retain one exact source attempt identity
    (attempt) => attempt.attemptId,
  );
  const terminalRows = sourceAttemptIds.map(
    // bind one exact validated terminal row
    (attemptId) => terminalById.get(attemptId),
  );
  const latencyDiagnostics = operationStrata.filter(
    // expose measured warm and cold strata only
    (candidate) => MEASURED_STRATA.has(candidate.stratum),
  ).map(
    // derive one source-order latency diagnostic
    (candidate) => buildLatencyDiagnostic(candidate, terminalById),
  );
  requireInvariant(
    summary !== undefined
      && summary.denominator.complete
      && summary.denominator.plannedAttempts === EXPECTED_ATTEMPTS_PER_SLOT
      && operationStrata.every(
        // require every detailed bucket to be complete
        (candidate) => candidate.denominator.complete,
      )
      && terminalRows.every(
        // require every exact source row to be present
        (row) => row !== undefined,
      ),
    "direct-native-slot-metrics.denominator",
    `${runSlot.id} does not have a complete physical denominator`,
  );
  return {
    latencyDiagnostics,
    logicalWorkloadSha256: normalizedLogicalWorkloadSha256,
    operationStrata,
    order: runSlot.order,
    runSlotId: runSlot.id,
    sourceAttemptIds,
    sourceAttemptSetSha256: receiptSha256([...sourceAttemptIds].sort(compareText)),
    sourceAttemptTerminalRowsSha256: receiptSha256(sourceAttemptIds.map(
      // retain exact source identity and terminal row pairs
      (attemptId) => ({ attemptId, terminalRow: terminalById.get(attemptId) }),
    )),
    summary,
    targetReadyMetrics: buildTargetReadyMetrics(latencyDiagnostics),
    terminalRowsSha256: receiptSha256(terminalRows),
  };
}

// project one complete five-slot cohort into non-authoritative slot metrics
export function projectBackendPerformanceDirectNativeSlotMetrics(input) {
  requireInvariant(
    arguments.length === 1,
    "direct-native-slot-metrics.arguments",
    "native slot metric projection accepts one input record",
  );
  const cohort = assembleBackendPerformanceDirectNativeCohort(input);
  requireInvariant(
    cohort.attemptCustody.complete
      && cohort.attemptCustody.plannedAttempts === EXPECTED_PLANNED_ATTEMPTS
      && cohort.attemptCustody.terminalAttempts === EXPECTED_PLANNED_ATTEMPTS
      && cohort.attemptCustody.enteredIncompleteAttemptIds.length === 0
      && cohort.attemptCustody.missingAttemptIds.length === 0,
    "direct-native-slot-metrics.incomplete-custody",
    "native slot metric projection requires all 6275 terminal rows",
  );
  const schedule = buildBackendPerformanceFunctionalSchedule();
  verifyScheduleShape(schedule);
  const normalizedLogicalWorkloadSha256 =
    buildNormalizedLogicalWorkloadIdentity(schedule);
  const terminalById = new Map(input.terminalRows.map(
    // index one strictly validated terminal row
    (row) => [row.attemptId, row],
  ));
  const slots = schedule.runSlots.map(
    // bind one ordered complete source slot
    (runSlot) => buildSlotRecord({
      cohort,
      normalizedLogicalWorkloadSha256,
      runSlot,
      terminalById,
    }),
  );
  return deepFreeze({
    contractVersion: BACKEND_PERFORMANCE_DIRECT_NATIVE_SLOT_METRICS_VERSION,
    normalizedLogicalWorkloadSha256,
    schedule: {
      attemptsPerRunSlot: EXPECTED_ATTEMPTS_PER_SLOT,
      contractVersion: BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION,
      definitionSha256: BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256,
      plannedAttempts: EXPECTED_PLANNED_ATTEMPTS,
      runSlotIds: [...EXPECTED_RUN_SLOT_IDS],
    },
    slots,
  });
}
