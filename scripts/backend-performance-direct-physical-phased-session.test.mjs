import assert from "node:assert/strict";
import test from "node:test";

import {
  BACKEND_PERFORMANCE_PHYSICAL_PHASE_COMPARISON_CONTRACT_SHA256,
  BACKEND_PERFORMANCE_PHYSICAL_PHASE_COMPARISON_VERSION,
  BACKEND_PERFORMANCE_PHYSICAL_PHASE_SET_VALIDATION_VERSION,
  BACKEND_PERFORMANCE_PHYSICAL_PHASE_SET_VERSION,
  BACKEND_PERFORMANCE_PHYSICAL_PHASE_PLAN_VERSION,
  BACKEND_PERFORMANCE_PHYSICAL_PHASE_VERSION,
  validateBackendPerformancePhysicalPhaseSet,
} from "./backend-performance-direct-physical-phased-session.mjs";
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

// flatten the exact v4 schedule
function plannedAttempts() {
  return buildBackendPerformanceFunctionalSchedule().runSlots.flatMap(
    // retain every source group in run-slot order
    (runSlot) => runSlot.groups.flatMap(
      // retain every exact source attempt
      (group) => group.attempts,
    ),
  );
}

const PLAN = plannedAttempts();

// build one strict terminal row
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

const TERMINAL_BY_ID = new Map(PLAN.map(
  // index one source-bound terminal row
  (attempt, index) => [attempt.attemptId, terminalRow(attempt, index)],
));

// build the immutable source constraints shared by every phase
function commonSource() {
  return {
    imageIdentitiesSha256: digest("b"),
    inventorySha256: digest("e"),
    release: "release-2026-11-28",
    releaseEnvironmentSha256: digest("3"),
    runtimeMapSha256: digest("4"),
    schemaRelease: "schema-2026-11-28",
    sourceRevision: "62c233aa1c8246964b6562c59c7380867794eff3",
  };
}

// build the common measurement policy shared by every phase
function commonMeasurement() {
  return {
    clientHostIdentitySha256: digest("1"),
    comparisonContractSha256:
      BACKEND_PERFORMANCE_PHYSICAL_PHASE_COMPARISON_CONTRACT_SHA256,
    limitsPolicySha256: digest("7"),
    targetHostIdentitySha256: digest("2"),
  };
}

// build the fixed execution policy
function executionPolicy() {
  return {
    concurrency: 1,
    immediateIncompleteStop: true,
    noRetry: true,
    pacingMs: 500,
    warmTimeoutMs: 60_000,
  };
}

// derive one stable phase-kind comparison policy identity
function comparisonDigest(kind, field) {
  return receiptSha256({ field, kind });
}

// build one closed phase-kind comparison projection
function comparisonFor(kind) {
  return {
    cachePolicySha256: comparisonDigest(kind, "cache"),
    clientConfigPolicySha256: comparisonDigest(kind, "client-config"),
    clientHostIdentitySha256: commonMeasurement().clientHostIdentitySha256,
    clientImplementationPolicySha256:
      comparisonDigest(kind, "client-implementation"),
    clientRuntimePolicySha256: comparisonDigest(kind, "client-runtime"),
    collectorPolicySha256: comparisonDigest(kind, "collector"),
    contractVersion: BACKEND_PERFORMANCE_PHYSICAL_PHASE_COMPARISON_VERSION,
    dataPolicySha256: comparisonDigest(kind, "data"),
    limitsPolicySha256: commonMeasurement().limitsPolicySha256,
    phaseKind: kind,
    sourceConfigPolicySha256: comparisonDigest(kind, "source-config"),
    targetHostIdentitySha256: commonMeasurement().targetHostIdentitySha256,
    topologyPolicySha256: comparisonDigest(kind, "topology"),
    transportPolicySha256: comparisonDigest(kind, "transport"),
    workloadPolicySha256: receiptSha256(executionPolicy()),
  };
}

// derive one phase-specific actual receipt identity
function actualDigest(index, field) {
  return receiptSha256({ field, index });
}

// build the exact closed phase-set manifest
function manifest(phasePlanReceiptSha256s = [digest("b")]) {
  return {
    contractVersion: BACKEND_PERFORMANCE_PHYSICAL_PHASE_SET_VERSION,
    generation: "node-v1",
    measurement: commonMeasurement(),
    phasePlanReceiptSha256s,
    role: "baseline",
    sessionId: "phased-baseline-node-v1-20261128T000000Z",
    source: commonSource(),
    workload: {
      attemptsPerRunSlot: 1255,
      definitionSha256: BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256,
      plannedAttempts: 6275,
      policy: executionPolicy(),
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
}

// build one globally ordered physical phase receipt
function phase({ attemptIds, index, kind, missing = [] }) {
  const opened = index * 3;
  const rows = attemptIds.map(
    // recover one exact terminal row
    (attemptId) => TERMINAL_BY_ID.get(attemptId),
  );
  const measurement = {
    cacheReceiptSha256: actualDigest(index, "cache"),
    clientHostReceiptSha256: actualDigest(index, "client-host"),
    clientRuntimeSha256: actualDigest(index, "client-runtime"),
    clientSha256: actualDigest(index, "client"),
    controllerSha256: actualDigest(index, "controller"),
    limitsReceiptSha256: actualDigest(index, "limits"),
    resourceCollectorSha256: actualDigest(index, "collector"),
    targetHostReceiptSha256: actualDigest(index, "target-host"),
    topologyReceiptSha256: actualDigest(index, "topology"),
    transportReceiptSha256: actualDigest(index, "transport"),
  };
  const source = {
    ...commonSource(),
    configReceiptSha256: actualDigest(index, "source-config"),
    dataSnapshotReceiptSha256: actualDigest(index, "data"),
    deployedSourceProofSha256: actualDigest(index, "deployed-source"),
    liveStatusReceiptSha256: actualDigest(index, "live-status"),
    measurementSourceReceiptSha256: actualDigest(index, "measurement-source"),
  };
  return {
    artifactSealSha256: digest("1"),
    authorityMissing: [...missing].sort(),
    canonicalCustodyReceiptSha256: missing.includes("canonical-custody")
      ? null
      : digest("2"),
    cleanupReceiptSha256: digest("3"),
    clientReceiptSha256: measurement.clientHostReceiptSha256,
    completedAt: `2026-11-28T00:00:${String(opened + 2).padStart(2, "0")}.000Z`,
    comparison: comparisonFor(kind),
    contractVersion: BACKEND_PERFORMANCE_PHYSICAL_PHASE_VERSION,
    enteredGrantRowsSha256: receiptSha256(attemptIds.map(
      // build one exact source-ordered admission grant
      (attemptId, grantIndex) => ({
        attemptId,
        grantedAt:
          `2026-11-28T00:00:${String(opened + 1).padStart(2, "0")}.000Z`,
        ordinal: grantIndex + 1,
      }),
    )),
    enteredGrants: attemptIds.map(
      // build one exact source-ordered admission grant
      (attemptId, grantIndex) => ({
        attemptId,
        grantedAt:
          `2026-11-28T00:00:${String(opened + 1).padStart(2, "0")}.000Z`,
        ordinal: grantIndex + 1,
      }),
    ),
    enteredGrantJournalSha256: digest("5"),
    measurement,
    openedAt: `2026-11-28T00:00:${String(opened).padStart(2, "0")}.000Z`,
    phaseId: `physical-phase-${String(index + 1).padStart(2, "0")}`,
    phaseKind: kind,
    phasePlanReceiptSha256: null,
    rawProducerReceiptSha256: missing.includes("raw-producer-custody")
      ? null
      : digest("6"),
    requestPlanSha256: digest("7"),
    resourceReceiptSha256s: missing.includes("fixed-work-resource-evidence")
      ? []
      : [digest("8")],
    sourceAttemptIds: attemptIds,
    source,
    sourceReceiptSha256: source.measurementSourceReceiptSha256,
    targetReceiptSha256: measurement.targetHostReceiptSha256,
    terminalRowsSha256: receiptSha256(rows),
    trafficAdmittedAt:
      `2026-11-28T00:00:${String(opened + 1).padStart(2, "0")}.000Z`,
  };
}

// build one typed independently predeclared plan and bind its receipt
function planFor(receipt, { chronologyMissing = false } = {}) {
  const openedAt = Date.parse(receipt.openedAt);
  const plan = {
    comparisonBindingSha256: receiptSha256(receipt.comparison),
    contractVersion: BACKEND_PERFORMANCE_PHYSICAL_PHASE_PLAN_VERSION,
    controllerSha256: receipt.measurement.controllerSha256,
    createdAt: chronologyMissing
      ? null
      : new Date(openedAt - 1_000).toISOString(),
    measurementBindingSha256: receiptSha256(receipt.measurement),
    phaseId: receipt.phaseId,
    phaseKind: receipt.phaseKind,
    policy: executionPolicy(),
    requestPlanSha256: receipt.requestPlanSha256,
    sourceAttemptIds: [...receipt.sourceAttemptIds],
    sourceBindingSha256: receiptSha256(receipt.source),
  };
  receipt.phasePlanReceiptSha256 = receiptSha256(plan);
  return plan;
}

// replace one synthetic plan after an intentional phase mutation
function rebindPlan(bundle, index, chronologyMissing = index === 0) {
  const plan = planFor(bundle.phases[index], { chronologyMissing });
  bundle.phasePlans[index] = plan;
  refreshPlanReceipt(bundle, index);
}

// refresh one phase plan receipt after an intentional plan mutation
function refreshPlanReceipt(bundle, index) {
  const plan = bundle.phasePlans[index];
  bundle.phases[index].phasePlanReceiptSha256 = receiptSha256(plan);
  bundle.manifest.phasePlanReceiptSha256s[index] = receiptSha256(plan);
}

// select source attempts by one stratum
function attemptsFor(stratum) {
  return PLAN.filter(
    // select one exact stratum
    (attempt) => attempt.stratum === stratum,
  ).map(
    // retain one source identity
    (attempt) => attempt.attemptId,
  );
}

const WARM_IDS = attemptsFor("warm");

// build one proper warm-only structural prefix
function warmPrefix() {
  const warm = phase({
    attemptIds: WARM_IDS,
    index: 0,
    kind: "warm-public-sweep",
    missing: [
      "canonical-custody",
      "fixed-work-resource-evidence",
      "preexecution-plan-chronology",
      "raw-producer-custody",
    ],
  });
  const warmPlan = planFor(warm, { chronologyMissing: true });
  return {
    enteredIncompleteAttemptIds: [],
    manifest: manifest([receiptSha256(warmPlan)]),
    phasePlans: [warmPlan],
    phases: [warm],
    terminalRows: WARM_IDS.map(
      // retain exact warm terminal custody
      (attemptId) => ({ ...TERMINAL_BY_ID.get(attemptId) }),
    ),
  };
}

// append one independently planned phase and its exact terminal custody
function appendPlannedPhase(bundle, receipt) {
  const plan = planFor(receipt);
  bundle.phases.push(receipt);
  bundle.phasePlans.push(plan);
  bundle.manifest.phasePlanReceiptSha256s.push(receiptSha256(plan));
  bundle.terminalRows.push(...receipt.sourceAttemptIds.map(
    // retain one exact appended terminal row
    (attemptId) => ({ ...TERMINAL_BY_ID.get(attemptId) }),
  ));
}

// build one complete five-phase partition
function completeBundle() {
  const phases = [
    phase({
      attemptIds: WARM_IDS,
      index: 0,
      kind: "warm-public-sweep",
      missing: [
        "canonical-custody",
        "fixed-work-resource-evidence",
        "preexecution-plan-chronology",
        "raw-producer-custody",
      ],
    }),
    phase({
      attemptIds: attemptsFor("application-cache-cold"),
      index: 1,
      kind: "application-cache-cold",
    }),
    phase({
      attemptIds: attemptsFor("process-pool-cold"),
      index: 2,
      kind: "process-pool-cold",
    }),
    phase({
      attemptIds: attemptsFor("db-os-cold"),
      index: 3,
      kind: "db-os-cold",
    }),
    phase({
      attemptIds: attemptsFor("once-per-run"),
      index: 4,
      kind: "once-per-run",
    }),
  ];
  const phasePlans = phases.map(
    // predeclare each real phase independently
    (entry, index) => planFor(entry, { chronologyMissing: index === 0 }),
  );
  return {
    enteredIncompleteAttemptIds: [],
    manifest: manifest(phasePlans.map(
      // retain independently predeclared plan receipt order
      (entry) => receiptSha256(entry),
    )),
    phasePlans,
    phases,
    terminalRows: PLAN.map(
      // retain one exact terminal row
      (attempt) => ({ ...TERMINAL_BY_ID.get(attempt.attemptId) }),
    ),
  };
}

test("admits the exact 5,600 warm sweep as one nonpromotable proper prefix", () => {
  const result = validateBackendPerformancePhysicalPhaseSet(warmPrefix());

  assert.equal(
    result.contractVersion,
    BACKEND_PERFORMANCE_PHYSICAL_PHASE_SET_VALIDATION_VERSION,
  );
  assert.equal(result.structuralValid, true);
  assert.equal(result.status, "structurally-partial");
  assert.equal(result.assignedAttempts, 5600);
  assert.equal(result.remainingAttempts, 675);
  assert.equal(result.complete, false);
  assert.equal(result.nativeEligible, false);
  assert.equal(result.officialTarget, null);
  assert.deepEqual(result.missingAuthorityCategories, [
    "canonical-custody",
    "fixed-work-resource-evidence",
    "preexecution-plan-chronology",
    "raw-producer-custody",
  ]);
  assert.deepEqual(result.pendingGates, [
    "complete-phase-coverage",
    "canonical-source-authority",
    "independent-authority-adjudication",
    "preexecution-plan-chronology",
    "raw-producer-custody",
    "resource-semantics",
    "target-chronology",
  ]);
  assert.equal(Object.hasOwn(result, "nativeSlotMetrics"), false);
  assert.equal(Object.isFrozen(result), true);
});

test("rejects overlapping real phase intervals", () => {
  const bundle = completeBundle();
  bundle.phases[1].openedAt = bundle.phases[0].trafficAdmittedAt;

  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(bundle),
    { code: "physical-phase-set.phase-order" },
  );
});

test("rejects DB cold before each slot's application and process prefixes", () => {
  const bundle = warmPrefix();
  const dbIds = attemptsFor("db-os-cold");
  const dbPhase = phase({
    attemptIds: dbIds,
    index: 1,
    kind: "db-os-cold",
  });
  const dbPlan = planFor(dbPhase);
  bundle.phases.push(dbPhase);
  bundle.phasePlans.push(dbPlan);
  bundle.manifest.phasePlanReceiptSha256s.push(
    receiptSha256(dbPlan),
  );
  bundle.terminalRows.push(...dbIds.map(
    // retain one attempted DB cold row
    (attemptId) => TERMINAL_BY_ID.get(attemptId),
  ));

  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(bundle),
    { code: "physical-phase-set.slot-source-order" },
  );
});

test("rejects duplicate assignment and contradictory proof gaps", () => {
  const duplicate = completeBundle();
  duplicate.phases[2].sourceAttemptIds.unshift(
    duplicate.phases[1].sourceAttemptIds[0],
  );
  duplicate.phases[2].enteredGrants = duplicate.phases[2].sourceAttemptIds.map(
    // rebuild exact grants for the intentionally duplicated source identity
    (attemptId, index) => ({
      attemptId,
      grantedAt: duplicate.phases[2].trafficAdmittedAt,
      ordinal: index + 1,
    }),
  );
  duplicate.phases[2].enteredGrantRowsSha256 = receiptSha256(
    duplicate.phases[2].enteredGrants,
  );
  rebindPlan(duplicate, 2);
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(duplicate),
    { code: "physical-phase-set.attempt-assignment" },
  );

  const contradictory = warmPrefix();
  contradictory.phases[0].rawProducerReceiptSha256 = digest("f");
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(contradictory),
    { code: "physical-phase-set.authority" },
  );
});

test("rejects execution policy drift", () => {
  const bundle = warmPrefix();
  bundle.manifest.workload.policy.concurrency = 2;

  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(bundle),
    { code: "physical-phase-set.workload" },
  );
});

test("admits a complete exact partition without promoting it", () => {
  const bundle = completeBundle();
  const result = validateBackendPerformancePhysicalPhaseSet(bundle);

  assert.equal(result.structuralValid, true);
  assert.equal(result.status, "structurally-complete-nonpromotable");
  assert.equal(result.complete, true);
  assert.equal(result.assignedAttempts, 6275);
  assert.equal(result.remainingAttempts, 0);
  assert.equal(result.nativeEligible, false);
  assert.equal(result.officialTarget, null);
  assert.equal(result.phaseReceiptSha256s.length, 5);
  assert.equal(result.phaseComparisonSha256s.length, 5);
  assert.notEqual(
    bundle.phases[0].measurement.clientSha256,
    bundle.phases[1].measurement.clientSha256,
  );
  assert.notEqual(
    bundle.phases[0].measurement.resourceCollectorSha256,
    bundle.phases[1].measurement.resourceCollectorSha256,
  );
  assert.notEqual(
    bundle.phases[0].measurement.transportReceiptSha256,
    bundle.phases[1].measurement.transportReceiptSha256,
  );
  assert.notEqual(
    bundle.phases[0].measurement.topologyReceiptSha256,
    bundle.phases[1].measurement.topologyReceiptSha256,
  );
  assert.notEqual(
    bundle.phases[0].source.configReceiptSha256,
    bundle.phases[1].source.configReceiptSha256,
  );
  assert.notEqual(
    bundle.phases[0].source.dataSnapshotReceiptSha256,
    bundle.phases[1].source.dataSnapshotReceiptSha256,
  );
  assert.equal(
    bundle.phases[0].comparison.clientHostIdentitySha256,
    bundle.phases[1].comparison.clientHostIdentitySha256,
  );
  assert.equal(
    bundle.phases[0].comparison.limitsPolicySha256,
    bundle.phases[1].comparison.limitsPolicySha256,
  );
  assert.notEqual(
    result.executionTerminalRowsSha256,
    result.sourceOrderedTerminalRowsSha256,
  );
  assert.deepEqual(result.missingAuthorityCategories, [
    "canonical-custody",
    "fixed-work-resource-evidence",
    "preexecution-plan-chronology",
    "raw-producer-custody",
  ]);
  assert.deepEqual(result.pendingGates, [
    "canonical-source-authority",
    "independent-authority-adjudication",
    "preexecution-plan-chronology",
    "raw-producer-custody",
    "resource-semantics",
    "target-chronology",
  ]);
  assert.equal(Object.hasOwn(result, "nativeSlotMetrics"), false);
});

test("rejects a missing terminal row and a forged phase terminal digest", () => {
  const missing = warmPrefix();
  missing.terminalRows.pop();
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(missing),
    { code: "physical-phase-set.terminal-assignment" },
  );

  const forged = warmPrefix();
  forged.phases[0].terminalRowsSha256 = digest("f");
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(forged),
    { code: "physical-phase-set.terminal-digest" },
  );
});

test("retains complete HTTP errors and rejects inconsistent terminal rows", () => {
  const retained = warmPrefix();
  const row = retained.terminalRows[10];
  row.errorCategory = "http";
  row.httpStatus = 502;
  row.semanticClassification = "ordinary-http-error";
  row.terminalCategory = "error";
  retained.phases[0].terminalRowsSha256 = receiptSha256(retained.terminalRows);
  assert.equal(
    validateBackendPerformancePhysicalPhaseSet(retained).assignedAttempts,
    5600,
  );

  const incomplete = warmPrefix();
  incomplete.terminalRows[10].errorCategory = "transport";
  incomplete.terminalRows[10].terminalCategory = "completed";
  incomplete.phases[0].terminalRowsSha256 = receiptSha256(incomplete.terminalRows);
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(incomplete),
    { code: "direct-native-cohort.terminal" },
  );
});

test("rejects grant ordinal, digest, and chronology drift", () => {
  const ordinal = warmPrefix();
  ordinal.phases[0].enteredGrants[10].ordinal = 12;
  ordinal.phases[0].enteredGrantRowsSha256 = receiptSha256(
    ordinal.phases[0].enteredGrants,
  );
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(ordinal),
    { code: "physical-phase-set.grants" },
  );

  const digestDrift = warmPrefix();
  digestDrift.phases[0].enteredGrantRowsSha256 = digest("f");
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(digestDrift),
    { code: "physical-phase-set.grants" },
  );

  const chronology = warmPrefix();
  chronology.phases[0].enteredGrants[0].grantedAt =
    chronology.phases[0].openedAt;
  chronology.phases[0].enteredGrantRowsSha256 = receiptSha256(
    chronology.phases[0].enteredGrants,
  );
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(chronology),
    { code: "physical-phase-set.grants" },
  );
});

test("passes actual incomplete IDs to cohort and rejects the phase without retry", () => {
  const bundle = warmPrefix();
  const incompleteId = bundle.phases[0].sourceAttemptIds[10];
  bundle.enteredIncompleteAttemptIds.push(incompleteId);
  bundle.terminalRows = bundle.terminalRows.filter(
    // remove only the exact entered response that never completed
    (row) => row.attemptId !== incompleteId,
  );

  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(bundle),
    { code: "physical-phase-set.incomplete-response" },
  );
});

test("accepts exact Python UTC grant chronology without timestamp projection", () => {
  const bundle = warmPrefix();
  const phaseReceipt = bundle.phases[0];
  phaseReceipt.openedAt = "2026-11-28T00:00:00.000000+00:00";
  phaseReceipt.trafficAdmittedAt = "2026-11-28T00:00:01.000000+00:00";
  phaseReceipt.completedAt = "2026-11-28T00:00:02.000000+00:00";
  phaseReceipt.enteredGrants = phaseReceipt.enteredGrants.map(
    // preserve one exact microsecond-resolution supervisor grant
    (grant) => ({
      ...grant,
      grantedAt: "2026-11-28T00:00:01.123456+00:00",
    }),
  );
  phaseReceipt.enteredGrantRowsSha256 = receiptSha256(
    phaseReceipt.enteredGrants,
  );

  assert.equal(
    validateBackendPerformancePhysicalPhaseSet(bundle).assignedAttempts,
    5600,
  );
});

test("rejects common source, comparison, and planned actual drift", () => {
  const source = warmPrefix();
  source.phases[0].source.imageIdentitiesSha256 = digest("0");
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(source),
    { code: "physical-phase-set.source-binding" },
  );

  const measurement = warmPrefix();
  measurement.phases[0].measurement.limitsReceiptSha256 = digest("0");
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(measurement),
    { code: "physical-phase-set.phase-plan-binding" },
  );

  const comparison = warmPrefix();
  comparison.phases[0].comparison.limitsPolicySha256 = digest("0");
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(comparison),
    { code: "physical-phase-set.comparison-binding" },
  );

  const host = warmPrefix();
  host.phases[0].comparison.clientHostIdentitySha256 = digest("0");
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(host),
    { code: "physical-phase-set.comparison-binding" },
  );

  const controller = warmPrefix();
  controller.phases[0].measurement.controllerSha256 = digest("0");
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(controller),
    { code: "physical-phase-set.phase-plan-binding" },
  );
});

test("requires one canonical comparison projection for split phases of one kind", () => {
  const applicationIds = attemptsFor("application-cache-cold");
  const firstPerSlot = applicationIds.filter(
    // retain the next single application attempt from every slot
    (_attemptId, index) => index % 3 === 0,
  );
  const remainderPerSlot = applicationIds.filter(
    // retain the remaining application attempts from every slot
    (_attemptId, index) => index % 3 !== 0,
  );
  const bundle = warmPrefix();
  appendPlannedPhase(bundle, phase({
    attemptIds: firstPerSlot,
    index: 1,
    kind: "application-cache-cold",
  }));
  appendPlannedPhase(bundle, phase({
    attemptIds: remainderPerSlot,
    index: 2,
    kind: "application-cache-cold",
  }));
  assert.equal(
    validateBackendPerformancePhysicalPhaseSet(bundle).assignedAttempts,
    5615,
  );

  bundle.phases[2].comparison.cachePolicySha256 = digest("0");
  rebindPlan(bundle, 2, false);
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(bundle),
    { code: "physical-phase-set.phase-comparison-drift" },
  );
});

test("rejects fabricated or late pre-execution plan chronology", () => {
  const fabricated = warmPrefix();
  fabricated.phasePlans[0].createdAt = fabricated.phases[0].openedAt;
  refreshPlanReceipt(fabricated, 0);
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(fabricated),
    { code: "physical-phase-set.phase-plan-chronology" },
  );

  const late = completeBundle();
  late.phasePlans[1].createdAt = late.phases[1].openedAt;
  refreshPlanReceipt(late, 1);
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(late),
    { code: "physical-phase-set.phase-plan-chronology" },
  );
});

test("rejects phase plan attempt, request, and policy drift", () => {
  const attempts = warmPrefix();
  attempts.phasePlans[0].sourceAttemptIds = [
    ...attempts.phasePlans[0].sourceAttemptIds,
  ].reverse();
  refreshPlanReceipt(attempts, 0);
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(attempts),
    { code: "physical-phase-set.phase-plan-binding" },
  );

  const request = warmPrefix();
  request.phasePlans[0].requestPlanSha256 = digest("0");
  refreshPlanReceipt(request, 0);
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(request),
    { code: "physical-phase-set.phase-plan-binding" },
  );

  const policy = warmPrefix();
  policy.phasePlans[0].policy.pacingMs = 501;
  refreshPlanReceipt(policy, 0);
  assert.throws(
    () => validateBackendPerformancePhysicalPhaseSet(policy),
    { code: "physical-phase-set.phase-plan-binding" },
  );
});

test("retains the same comparison projection surface for a future Rust candidate", () => {
  const candidate = warmPrefix();
  candidate.manifest.generation = "rust-v1";
  candidate.manifest.role = "candidate";
  const result = validateBackendPerformancePhysicalPhaseSet(candidate);

  assert.equal(result.nativeEligible, false);
  assert.equal(result.officialTarget, null);
  assert.equal(
    result.phaseComparisonSha256s[0].comparisonSha256,
    receiptSha256(candidate.phases[0].comparison),
  );
});
