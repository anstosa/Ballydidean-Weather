import {
  assembleBackendPerformanceDirectNativeCohort,
} from "./backend-performance-direct-native-cohort.mjs";
import {
  BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256,
  BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION,
  buildBackendPerformanceFunctionalSchedule,
} from "./backend-performance-functional-schedule.mjs";
import { receiptSha256 } from "./backend-performance-receipts.mjs";

export const BACKEND_PERFORMANCE_PHYSICAL_PHASE_VERSION =
  "weather-backend-physical-performance-phase/v2";
export const BACKEND_PERFORMANCE_PHYSICAL_PHASE_PLAN_VERSION =
  "weather-backend-physical-performance-phase-plan/v2";
export const BACKEND_PERFORMANCE_PHYSICAL_PHASE_SET_VERSION =
  "weather-backend-physical-performance-phase-set/v2";
export const BACKEND_PERFORMANCE_PHYSICAL_PHASE_SET_VALIDATION_VERSION =
  "weather-backend-physical-performance-phase-set-structural-validation/v2";
export const BACKEND_PERFORMANCE_PHYSICAL_PHASE_COMPARISON_VERSION =
  "weather-backend-physical-performance-phase-comparison/v1";

const EXPECTED_RUN_SLOT_IDS = Object.freeze([
  "run-slot-01",
  "run-slot-02",
  "run-slot-03",
  "run-slot-04",
  "run-slot-05",
]);
const EXPECTED_ATTEMPTS_PER_SLOT = 1255;
const EXPECTED_PLANNED_ATTEMPTS = 6275;
const EXPECTED_WARM_ATTEMPTS = 5600;
const SHA256_PATTERN = /^[0-9a-f]{64}$/u;
const ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/u;
const PHASE_KINDS = new Set([
  "application-cache-cold",
  "db-os-cold",
  "once-per-run",
  "process-pool-cold",
  "warm-public-sweep",
]);
const AUTHORITY_MISSING = Object.freeze([
  "canonical-custody",
  "fixed-work-resource-evidence",
  "preexecution-plan-chronology",
  "raw-producer-custody",
]);
const MANIFEST_KEYS = Object.freeze([
  "contractVersion",
  "generation",
  "measurement",
  "phasePlanReceiptSha256s",
  "role",
  "sessionId",
  "source",
  "workload",
]);
const SOURCE_KEYS = Object.freeze([
  "imageIdentitiesSha256",
  "inventorySha256",
  "release",
  "releaseEnvironmentSha256",
  "runtimeMapSha256",
  "schemaRelease",
  "sourceRevision",
]);
const PHASE_SOURCE_KEYS = Object.freeze([
  ...SOURCE_KEYS,
  "configReceiptSha256",
  "dataSnapshotReceiptSha256",
  "deployedSourceProofSha256",
  "liveStatusReceiptSha256",
  "measurementSourceReceiptSha256",
]);
const MEASUREMENT_KEYS = Object.freeze([
  "clientHostIdentitySha256",
  "comparisonContractSha256",
  "limitsPolicySha256",
  "targetHostIdentitySha256",
]);
const PHASE_MEASUREMENT_KEYS = Object.freeze([
  "cacheReceiptSha256",
  "clientHostReceiptSha256",
  "clientRuntimeSha256",
  "clientSha256",
  "controllerSha256",
  "limitsReceiptSha256",
  "resourceCollectorSha256",
  "targetHostReceiptSha256",
  "topologyReceiptSha256",
  "transportReceiptSha256",
]);
const COMPARISON_KEYS = Object.freeze([
  "cachePolicySha256",
  "clientConfigPolicySha256",
  "clientHostIdentitySha256",
  "clientImplementationPolicySha256",
  "clientRuntimePolicySha256",
  "collectorPolicySha256",
  "contractVersion",
  "dataPolicySha256",
  "limitsPolicySha256",
  "phaseKind",
  "sourceConfigPolicySha256",
  "targetHostIdentitySha256",
  "topologyPolicySha256",
  "transportPolicySha256",
  "workloadPolicySha256",
]);
export const BACKEND_PERFORMANCE_PHYSICAL_PHASE_COMPARISON_CONTRACT_SHA256 =
  receiptSha256({
    contractVersion: BACKEND_PERFORMANCE_PHYSICAL_PHASE_COMPARISON_VERSION,
    fields: COMPARISON_KEYS,
  });
const WORKLOAD_KEYS = Object.freeze([
  "attemptsPerRunSlot",
  "definitionSha256",
  "plannedAttempts",
  "policy",
  "runSlotIds",
  "scheduleVersion",
]);
const POLICY_KEYS = Object.freeze([
  "concurrency",
  "immediateIncompleteStop",
  "noRetry",
  "pacingMs",
  "warmTimeoutMs",
]);
const PHASE_KEYS = Object.freeze([
  "artifactSealSha256",
  "authorityMissing",
  "canonicalCustodyReceiptSha256",
  "cleanupReceiptSha256",
  "clientReceiptSha256",
  "completedAt",
  "comparison",
  "contractVersion",
  "enteredGrantRowsSha256",
  "enteredGrants",
  "enteredGrantJournalSha256",
  "measurement",
  "openedAt",
  "phaseId",
  "phaseKind",
  "phasePlanReceiptSha256",
  "rawProducerReceiptSha256",
  "requestPlanSha256",
  "resourceReceiptSha256s",
  "sourceAttemptIds",
  "source",
  "sourceReceiptSha256",
  "targetReceiptSha256",
  "terminalRowsSha256",
  "trafficAdmittedAt",
]);
const PHASE_PLAN_KEYS = Object.freeze([
  "comparisonBindingSha256",
  "contractVersion",
  "controllerSha256",
  "createdAt",
  "measurementBindingSha256",
  "phaseId",
  "phaseKind",
  "policy",
  "requestPlanSha256",
  "sourceAttemptIds",
  "sourceBindingSha256",
]);
const GRANT_KEYS = Object.freeze(["attemptId", "grantedAt", "ordinal"]);

// create one coded phased-session failure
function fail(code, message) {
  const error = new Error(message);
  error.code = code;
  throw error;
}

// require one phased-session invariant
function requireInvariant(condition, code, message) {
  // reject incomplete or drifting structural evidence
  if (!condition) {
    fail(code, message);
  }
}

// identify one plain parsed-json record
function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    && (Object.getPrototypeOf(value) === Object.prototype
      || Object.getPrototypeOf(value) === null);
}

// compare text by code units
function compareText(left, right) {
  // preserve equal text
  if (left === right) {
    return 0;
  }
  return left < right ? -1 : 1;
}

// require one exact closed record shape
function requireExactKeys(value, expectedKeys, path) {
  const actual = isRecord(value) ? Object.keys(value).sort(compareText) : [];
  const expected = [...expectedKeys].sort(compareText);
  requireInvariant(
    isRecord(value)
      && Object.getOwnPropertySymbols(value).length === 0
      && JSON.stringify(actual) === JSON.stringify(expected),
    "physical-phase-set.schema",
    `${path} must have the exact closed schema`,
  );
}

// require one lowercase sha256 identity
function requireSha256(value, path) {
  requireInvariant(
    typeof value === "string" && SHA256_PATTERN.test(value),
    "physical-phase-set.schema",
    `${path} must be one lowercase sha256`,
  );
}

// require one nullable lowercase sha256 identity
function requireNullableSha256(value, path) {
  requireInvariant(
    value === null || (typeof value === "string" && SHA256_PATTERN.test(value)),
    "physical-phase-set.schema",
    `${path} must be null or one lowercase sha256`,
  );
}

// require one bounded opaque source identity
function requireIdentity(value, path) {
  requireInvariant(
    typeof value === "string"
      && value.length > 0
      && value.length <= 256
      && value.trim() === value,
    "physical-phase-set.schema",
    `${path} must be one bounded nonempty identity`,
  );
}

// parse one exact producer UTC timestamp to epoch microseconds
function timestamp(value, path) {
  const javascript = typeof value === "string"
    ? /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{3}))?Z$/u.exec(value)
    : null;
  const python = typeof value === "string"
    ? /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?\+00:00$/u.exec(value)
    : null;
  const match = javascript ?? python;
  const wholeSecond = match === null ? Number.NaN : Date.parse(`${match[1]}Z`);
  requireInvariant(
    match !== null
      && Number.isFinite(wholeSecond)
      && new Date(wholeSecond).toISOString().slice(0, 19) === match[1],
    "physical-phase-set.timestamp",
    `${path} must be one canonical UTC timestamp`,
  );
  const microseconds = (match[2] ?? "").padEnd(6, "0");
  return BigInt(wholeSecond) * 1000n + BigInt(microseconds);
}

// compare one exact ordered text list
function sameTextList(left, right) {
  return Array.isArray(left)
    && left.length === right.length
    && left.every(
      // compare one ordered member
      (value, index) => typeof value === "string" && value === right[index],
    );
}

// freeze one complete structural result
function deepFreeze(value) {
  // freeze nested values before their owner
  if (value !== null && typeof value === "object" && !Object.isFrozen(value)) {
    // visit every nested structural result
    for (const child of Object.values(value)) {
      deepFreeze(child);
    }
    Object.freeze(value);
  }
  return value;
}

// flatten the exact source schedule and its slot projections
function buildRequirements() {
  const schedule = buildBackendPerformanceFunctionalSchedule();
  const attempts = schedule.runSlots.flatMap(
    // retain every source group in run-slot order
    (runSlot) => runSlot.groups.flatMap(
      // retain every source attempt in group order
      (group) => group.attempts,
    ),
  );
  requireInvariant(
    schedule.contractVersion === BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION
      && schedule.definition?.sha256
        === BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256
      && schedule.totals?.plannedAttempts === EXPECTED_PLANNED_ATTEMPTS
      && schedule.runSlots.length === EXPECTED_RUN_SLOT_IDS.length,
    "physical-phase-set.schedule",
    "authoritative v4 schedule identity changed",
  );
  const slots = new Map();
  // bind every exact slot to its canonical source order
  for (let index = 0; index < schedule.runSlots.length; index += 1) {
    const runSlot = schedule.runSlots[index];
    const sourceAttempts = runSlot.groups.flatMap(
      // retain exact source group order
      (group) => group.attempts,
    );
    requireInvariant(
      runSlot.id === EXPECTED_RUN_SLOT_IDS[index]
        && sourceAttempts.length === EXPECTED_ATTEMPTS_PER_SLOT,
      "physical-phase-set.schedule",
      `authoritative v4 run slot ${String(index + 1)} changed`,
    );
    slots.set(runSlot.id, sourceAttempts);
  }
  const attemptById = new Map(attempts.map(
    // index one immutable source attempt
    (attempt) => [attempt.attemptId, attempt],
  ));
  const warmAttemptIds = attempts.filter(
    // retain the fixed cross-slot warm sweep
    (attempt) => attempt.stratum === "warm",
  ).map(
    // retain one source identity
    (attempt) => attempt.attemptId,
  );
  requireInvariant(
    attemptById.size === EXPECTED_PLANNED_ATTEMPTS
      && warmAttemptIds.length === EXPECTED_WARM_ATTEMPTS,
    "physical-phase-set.schedule",
    "authoritative v4 schedule denominator changed",
  );
  return deepFreeze({ attemptById, attempts, slots, warmAttemptIds });
}

const REQUIREMENTS = buildRequirements();

// validate one closed source and measurement manifest
function validateManifest(manifest) {
  requireExactKeys(manifest, MANIFEST_KEYS, "manifest");
  requireInvariant(
    manifest.contractVersion === BACKEND_PERFORMANCE_PHYSICAL_PHASE_SET_VERSION
      && ((manifest.role === "baseline" && manifest.generation === "node-v1")
        || (manifest.role === "candidate" && manifest.generation === "rust-v1"))
      && typeof manifest.sessionId === "string"
      && ID_PATTERN.test(manifest.sessionId),
    "physical-phase-set.manifest",
    "phase-set manifest identity differs",
  );
  requireInvariant(
    Array.isArray(manifest.phasePlanReceiptSha256s)
      && manifest.phasePlanReceiptSha256s.length > 0
      && manifest.phasePlanReceiptSha256s.every(
        // validate one independently predeclared phase plan receipt
        (value) => typeof value === "string" && SHA256_PATTERN.test(value),
      )
      && new Set(manifest.phasePlanReceiptSha256s).size
        === manifest.phasePlanReceiptSha256s.length,
    "physical-phase-set.phase-plan",
    "manifest phase plan receipt identities differ",
  );
  requireExactKeys(manifest.source, SOURCE_KEYS, "manifest.source");
  requireIdentity(manifest.source.release, "manifest.source.release");
  requireIdentity(manifest.source.schemaRelease, "manifest.source.schemaRelease");
  requireIdentity(manifest.source.sourceRevision, "manifest.source.sourceRevision");
  // validate every content-addressed source identity
  for (const key of SOURCE_KEYS.filter(
    // retain only source digest fields
    (key) => key.endsWith("Sha256"),
  )) {
    requireSha256(manifest.source[key], `manifest.source.${key}`);
  }
  requireExactKeys(manifest.measurement, MEASUREMENT_KEYS, "manifest.measurement");
  // validate every content-addressed measurement identity
  for (const key of MEASUREMENT_KEYS) {
    requireSha256(manifest.measurement[key], `manifest.measurement.${key}`);
  }
  requireInvariant(
    manifest.measurement.comparisonContractSha256
      === BACKEND_PERFORMANCE_PHYSICAL_PHASE_COMPARISON_CONTRACT_SHA256
      && manifest.measurement.clientHostIdentitySha256
        !== manifest.measurement.targetHostIdentitySha256,
    "physical-phase-set.host-separation",
    "comparison contract or stable host identities differ",
  );
  requireExactKeys(manifest.workload, WORKLOAD_KEYS, "manifest.workload");
  requireExactKeys(manifest.workload.policy, POLICY_KEYS, "manifest.workload.policy");
  requireInvariant(
    manifest.workload.definitionSha256
      === BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256
      && manifest.workload.scheduleVersion
        === BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION
      && sameTextList(manifest.workload.runSlotIds, EXPECTED_RUN_SLOT_IDS)
      && manifest.workload.plannedAttempts === EXPECTED_PLANNED_ATTEMPTS
      && manifest.workload.attemptsPerRunSlot === EXPECTED_ATTEMPTS_PER_SLOT
      && manifest.workload.policy.concurrency === 1
      && manifest.workload.policy.pacingMs === 500
      && manifest.workload.policy.warmTimeoutMs === 60_000
      && manifest.workload.policy.noRetry === true
      && manifest.workload.policy.immediateIncompleteStop === true,
    "physical-phase-set.workload",
    "physical workload identity or execution policy changed",
  );
}

// compare two closed typed records by canonical receipt identity
function sameClosedValue(left, right) {
  return receiptSha256(left) === receiptSha256(right);
}

// validate exact per-phase source and measurement bindings
function validatePhaseBindings(phase, plan, manifest, path) {
  requireExactKeys(phase.source, PHASE_SOURCE_KEYS, `${path}.source`);
  requireExactKeys(
    phase.measurement,
    PHASE_MEASUREMENT_KEYS,
    `${path}.measurement`,
  );
  requireExactKeys(phase.comparison, COMPARISON_KEYS, `${path}.comparison`);
  // prohibit drift in every common immutable source constraint
  for (const key of SOURCE_KEYS) {
    requireInvariant(
      phase.source[key] === manifest.source[key],
      "physical-phase-set.source-binding",
      `${path}.source.${key} differs from the manifest`,
    );
  }
  // require exact phase-specific source receipt identities
  for (const key of PHASE_SOURCE_KEYS.filter(
    // retain only phase source digest fields
    (key) => key.endsWith("Sha256"),
  )) {
    requireSha256(phase.source[key], `${path}.source.${key}`);
  }
  // require every actual phase measurement receipt identity
  for (const key of PHASE_MEASUREMENT_KEYS) {
    requireSha256(phase.measurement[key], `${path}.measurement.${key}`);
  }
  // require every normalized comparison policy identity
  for (const key of COMPARISON_KEYS.filter(
    // retain only comparison digest fields
    (key) => key.endsWith("Sha256"),
  )) {
    requireSha256(phase.comparison[key], `${path}.comparison.${key}`);
  }
  requireInvariant(
    phase.comparison.contractVersion
      === BACKEND_PERFORMANCE_PHYSICAL_PHASE_COMPARISON_VERSION
      && phase.comparison.phaseKind === phase.phaseKind
      && phase.comparison.clientHostIdentitySha256
        === manifest.measurement.clientHostIdentitySha256
      && phase.comparison.targetHostIdentitySha256
        === manifest.measurement.targetHostIdentitySha256
      && phase.comparison.limitsPolicySha256
        === manifest.measurement.limitsPolicySha256
      && phase.comparison.workloadPolicySha256
        === receiptSha256(manifest.workload.policy),
    "physical-phase-set.comparison-binding",
    `${path} canonical comparison projection differs`,
  );
  requireInvariant(
    plan.comparisonBindingSha256 === receiptSha256(phase.comparison)
      && plan.sourceBindingSha256 === receiptSha256(phase.source)
      && plan.measurementBindingSha256 === receiptSha256(phase.measurement)
      && plan.controllerSha256 === phase.measurement.controllerSha256
      && phase.sourceReceiptSha256
        === phase.source.measurementSourceReceiptSha256
      && phase.clientReceiptSha256
        === phase.measurement.clientHostReceiptSha256
      && phase.targetReceiptSha256
        === phase.measurement.targetHostReceiptSha256,
    "physical-phase-set.phase-plan-binding",
    `${path} source, measurement, or controller differs from its plan`,
  );
}

// validate one independently predeclared phase plan receipt
function validatePhasePlan(plan, phase, manifest, path, openedAt) {
  requireExactKeys(plan, PHASE_PLAN_KEYS, `${path}.plan`);
  requireExactKeys(plan.policy, POLICY_KEYS, `${path}.plan.policy`);
  requireInvariant(
    plan.contractVersion === BACKEND_PERFORMANCE_PHYSICAL_PHASE_PLAN_VERSION
      && plan.phaseId === phase.phaseId
      && plan.phaseKind === phase.phaseKind
      && sameTextList(plan.sourceAttemptIds, phase.sourceAttemptIds)
      && plan.requestPlanSha256 === phase.requestPlanSha256
      && sameClosedValue(plan.policy, manifest.workload.policy),
    "physical-phase-set.phase-plan-binding",
    `${path} differs from its exact pre-execution plan`,
  );
  requireSha256(plan.controllerSha256, `${path}.plan.controllerSha256`);
  requireSha256(
    plan.comparisonBindingSha256,
    `${path}.plan.comparisonBindingSha256`,
  );
  requireSha256(
    plan.measurementBindingSha256,
    `${path}.plan.measurementBindingSha256`,
  );
  requireSha256(plan.sourceBindingSha256, `${path}.plan.sourceBindingSha256`);
  const missing = new Set(phase.authorityMissing);
  const chronologyMissing = missing.has("preexecution-plan-chronology");
  requireInvariant(
    (plan.createdAt === null) === chronologyMissing,
    "physical-phase-set.phase-plan-chronology",
    `${path} plan chronology authority declaration differs`,
  );
  // validate a real preregistration timestamp only when one was retained
  if (plan.createdAt !== null) {
    requireInvariant(
      timestamp(plan.createdAt, `${path}.plan.createdAt`) < openedAt,
      "physical-phase-set.phase-plan-chronology",
      `${path} plan was not created before its phase opened`,
    );
  }
  validatePhaseBindings(phase, plan, manifest, path);
}

// validate one exact ordered entered/grant journal projection
function validateEnteredGrants(phase, path, trafficAdmittedAt, completedAt) {
  requireInvariant(
    Array.isArray(phase.enteredGrants)
      && phase.enteredGrants.length === phase.sourceAttemptIds.length,
    "physical-phase-set.grants",
    `${path} must have one grant per planned phase attempt`,
  );
  let previousGrantedAt = trafficAdmittedAt;
  // bind every grant to source order and actual wall-clock chronology
  for (let index = 0; index < phase.enteredGrants.length; index += 1) {
    const grant = phase.enteredGrants[index];
    const grantPath = `${path}.enteredGrants.${String(index)}`;
    requireExactKeys(grant, GRANT_KEYS, grantPath);
    const grantedAt = timestamp(grant.grantedAt, `${grantPath}.grantedAt`);
    requireInvariant(
      grant.ordinal === index + 1
        && grant.attemptId === phase.sourceAttemptIds[index]
        && previousGrantedAt <= grantedAt
        && grantedAt <= completedAt,
      "physical-phase-set.grants",
      `${grantPath} ordinal, identity, or chronology differs`,
    );
    previousGrantedAt = grantedAt;
  }
  requireInvariant(
    phase.enteredGrantRowsSha256 === receiptSha256(phase.enteredGrants),
    "physical-phase-set.grants",
    `${path} parsed grant row digest differs`,
  );
}

// match one phase kind to its exact source stratum
function expectedPhaseKind(attempt) {
  return attempt.stratum === "warm" ? "warm-public-sweep" : attempt.stratum;
}

// validate one explicit missing-authority declaration
function validateAuthorityMissing(phase, path) {
  requireInvariant(
    Array.isArray(phase.authorityMissing)
      && sameTextList(
        phase.authorityMissing,
        [...phase.authorityMissing].sort(compareText),
      )
      && new Set(phase.authorityMissing).size === phase.authorityMissing.length
      && phase.authorityMissing.every(
        // admit only the closed authority vocabulary
        (value) => AUTHORITY_MISSING.includes(value),
      ),
    "physical-phase-set.authority",
    `${path}.authorityMissing is not one canonical authority set`,
  );
  const missing = new Set(phase.authorityMissing);
  requireInvariant(
    (phase.canonicalCustodyReceiptSha256 === null)
      === missing.has("canonical-custody")
      && (phase.rawProducerReceiptSha256 === null)
        === missing.has("raw-producer-custody")
      && (phase.resourceReceiptSha256s.length === 0)
        === missing.has("fixed-work-resource-evidence"),
    "physical-phase-set.authority",
    `${path} authority declarations contradict retained receipts`,
  );
}

// validate one globally ordered physical phase
function validatePhase(phase, plan, index, manifest, previousCompletedAt) {
  const path = `phases.${String(index)}`;
  requireExactKeys(phase, PHASE_KEYS, path);
  requireInvariant(
    phase.contractVersion === BACKEND_PERFORMANCE_PHYSICAL_PHASE_VERSION
      && typeof phase.phaseId === "string"
      && ID_PATTERN.test(phase.phaseId)
      && PHASE_KINDS.has(phase.phaseKind)
      && phase.phasePlanReceiptSha256 !== phase.requestPlanSha256
      && phase.phasePlanReceiptSha256 !== phase.artifactSealSha256
      && Array.isArray(phase.sourceAttemptIds)
      && phase.sourceAttemptIds.length > 0,
    "physical-phase-set.phase",
    `${path} identity, kind, plan, or source attempts differ`,
  );
  const openedAt = timestamp(phase.openedAt, `${path}.openedAt`);
  const trafficAdmittedAt = timestamp(
    phase.trafficAdmittedAt,
    `${path}.trafficAdmittedAt`,
  );
  const completedAt = timestamp(phase.completedAt, `${path}.completedAt`);
  requireInvariant(
    openedAt <= trafficAdmittedAt
      && trafficAdmittedAt <= completedAt
      && (previousCompletedAt === null || previousCompletedAt <= openedAt),
    "physical-phase-set.phase-order",
    `${path} is not globally chronological and disjoint`,
  );
  // validate every required retained digest
  for (const key of [
    "artifactSealSha256",
    "cleanupReceiptSha256",
    "clientReceiptSha256",
    "enteredGrantRowsSha256",
    "enteredGrantJournalSha256",
    "phasePlanReceiptSha256",
    "requestPlanSha256",
    "sourceReceiptSha256",
    "targetReceiptSha256",
    "terminalRowsSha256",
  ]) {
    requireSha256(phase[key], `${path}.${key}`);
  }
  requireNullableSha256(
    phase.canonicalCustodyReceiptSha256,
    `${path}.canonicalCustodyReceiptSha256`,
  );
  requireNullableSha256(
    phase.rawProducerReceiptSha256,
    `${path}.rawProducerReceiptSha256`,
  );
  requireInvariant(
    Array.isArray(phase.resourceReceiptSha256s)
      && phase.resourceReceiptSha256s.every(
        // validate one fixed-work resource receipt
        (value) => typeof value === "string" && SHA256_PATTERN.test(value),
      )
      && new Set(phase.resourceReceiptSha256s).size
        === phase.resourceReceiptSha256s.length
      && sameTextList(
        phase.resourceReceiptSha256s,
        [...phase.resourceReceiptSha256s].sort(compareText),
      ),
    "physical-phase-set.resource-receipts",
    `${path}.resourceReceiptSha256s is not one canonical receipt set`,
  );
  validateAuthorityMissing(phase, path);
  validatePhasePlan(plan, phase, manifest, path, openedAt);
  validateEnteredGrants(phase, path, trafficAdmittedAt, completedAt);
  return completedAt;
}

// validate phase assignment against exact per-slot next prefixes
function assignPhaseAttempts(phase, cursors, assignedAttemptIds) {
  // advance each actual phase attempt once
  for (const attemptId of phase.sourceAttemptIds) {
    const attempt = REQUIREMENTS.attemptById.get(attemptId);
    requireInvariant(
      attempt !== undefined && !assignedAttemptIds.has(attemptId),
      "physical-phase-set.attempt-assignment",
      `phase ${phase.phaseId} repeats or invents attempt ${attemptId}`,
    );
    requireInvariant(
      expectedPhaseKind(attempt) === phase.phaseKind,
      "physical-phase-set.phase-kind",
      `phase ${phase.phaseId} crosses its declared stratum`,
    );
    const slotAttempts = REQUIREMENTS.slots.get(attempt.runSlotId);
    const cursor = cursors.get(attempt.runSlotId);
    requireInvariant(
      slotAttempts[cursor]?.attemptId === attemptId,
      "physical-phase-set.slot-source-order",
      `phase ${phase.phaseId} is not the next ${attempt.runSlotId} source prefix`,
    );
    cursors.set(attempt.runSlotId, cursor + 1);
    assignedAttemptIds.add(attemptId);
  }
}

// verify exact first-phase warm sweep semantics
function validateWarmSweep(phase) {
  requireInvariant(
    phase.phaseKind === "warm-public-sweep"
      && sameTextList(phase.sourceAttemptIds, REQUIREMENTS.warmAttemptIds)
      && sameTextList(phase.authorityMissing, AUTHORITY_MISSING)
      && phase.canonicalCustodyReceiptSha256 === null
      && phase.rawProducerReceiptSha256 === null
      && phase.resourceReceiptSha256s.length === 0,
    "physical-phase-set.warm-sweep",
    "first phase must be the exact non-authoritative 5,600-attempt warm sweep",
  );
}

// order terminal rows by exact phase assignment
function phaseTerminalRows(phase, terminalById) {
  return phase.sourceAttemptIds.map(
    // recover one strictly validated terminal observation
    (attemptId) => terminalById.get(attemptId),
  );
}

// validate one phased structural bundle without granting physical authority
export function validateBackendPerformancePhysicalPhaseSet(input) {
  requireInvariant(
    arguments.length === 1,
    "physical-phase-set.arguments",
    "physical phase-set validation accepts one input record",
  );
  requireExactKeys(
    input,
    [
      "enteredIncompleteAttemptIds",
      "manifest",
      "phasePlans",
      "phases",
      "terminalRows",
    ],
    "input",
  );
  validateManifest(input.manifest);
  requireInvariant(
    Array.isArray(input.phases) && input.phases.length > 0
      && Array.isArray(input.phasePlans)
      && input.phasePlans.length === input.phases.length
      && Array.isArray(input.terminalRows)
      && Array.isArray(input.enteredIncompleteAttemptIds),
    "physical-phase-set.schema",
    "physical phase-set plans, phases, incomplete IDs, and rows must be arrays",
  );
  requireInvariant(
    sameTextList(
      input.manifest.phasePlanReceiptSha256s,
      input.phasePlans.map(
        // bind actual phase order to independently predeclared typed plan receipts
        (plan) => receiptSha256(plan),
      ),
    ),
    "physical-phase-set.phase-plan",
    "manifest does not bind the exact ordered phase plan receipts",
  );
  const phaseIds = new Set();
  // retain one canonical comparison projection per phase kind
  const comparisonByKind = new Map();
  const assignedAttemptIds = new Set();
  const cursors = new Map(EXPECTED_RUN_SLOT_IDS.map(
    // initialize one independent slot cursor
    (runSlotId) => [runSlotId, 0],
  ));
  let previousCompletedAt = null;
  // validate every real phase in wall-clock order
  for (let index = 0; index < input.phases.length; index += 1) {
    const phase = input.phases[index];
    const plan = input.phasePlans[index];
    requireInvariant(
      phase.phasePlanReceiptSha256 === receiptSha256(plan),
      "physical-phase-set.phase-plan",
      `phases.${String(index)} plan receipt digest differs`,
    );
    previousCompletedAt = validatePhase(
      phase,
      plan,
      index,
      input.manifest,
      previousCompletedAt,
    );
    requireInvariant(
      !phaseIds.has(phase.phaseId),
      "physical-phase-set.duplicate-phase",
      `physical phase ${phase.phaseId} is repeated`,
    );
    phaseIds.add(phase.phaseId);
    const comparisonSha256 = receiptSha256(phase.comparison);
    const priorComparisonSha256 = comparisonByKind.get(phase.phaseKind);
    requireInvariant(
      priorComparisonSha256 === undefined
        || priorComparisonSha256 === comparisonSha256,
      "physical-phase-set.phase-comparison-drift",
      `physical phase kind ${phase.phaseKind} changed comparison policy`,
    );
    comparisonByKind.set(phase.phaseKind, comparisonSha256);
    // reserve the exact approved first phase shape
    if (index === 0) {
      validateWarmSweep(phase);
    } else {
      requireInvariant(
        phase.phaseKind !== "warm-public-sweep",
        "physical-phase-set.warm-sweep",
        "warm-public-sweep may appear only as the first phase",
      );
    }
    assignPhaseAttempts(phase, cursors, assignedAttemptIds);
  }
  const incompleteIds = new Set();
  // validate exact entered attempts that failed before a terminal result
  for (const attemptId of input.enteredIncompleteAttemptIds) {
    requireInvariant(
      typeof attemptId === "string"
        && assignedAttemptIds.has(attemptId)
        && !incompleteIds.has(attemptId),
      "physical-phase-set.incomplete-assignment",
      "entered incomplete IDs must uniquely belong to retained phases",
    );
    incompleteIds.add(attemptId);
  }
  const terminalIds = new Set();
  // reject duplicate or unassigned raw rows before cohort projection
  for (const row of input.terminalRows) {
    const attemptId = isRecord(row) ? row.attemptId : null;
    requireInvariant(
      typeof attemptId === "string"
        && assignedAttemptIds.has(attemptId)
        && !incompleteIds.has(attemptId)
        && !terminalIds.has(attemptId),
      "physical-phase-set.terminal-assignment",
      "terminal rows must exactly and uniquely belong to retained phases",
    );
    terminalIds.add(attemptId);
  }
  requireInvariant(
    terminalIds.size + incompleteIds.size === assignedAttemptIds.size,
    "physical-phase-set.terminal-assignment",
    "retained phases do not have one terminal row per assigned attempt",
  );
  const cohort = assembleBackendPerformanceDirectNativeCohort({
    enteredIncompleteAttemptIds: input.enteredIncompleteAttemptIds,
    terminalRows: input.terminalRows,
  });
  requireInvariant(
    incompleteIds.size === 0,
    "physical-phase-set.incomplete-response",
    "one entered phase attempt lacked a complete terminal response; no retry is allowed",
  );
  const terminalById = new Map(input.terminalRows.map(
    // index one validated raw terminal row
    (row) => [row.attemptId, row],
  ));
  // bind every phase to its plan-ordered terminal rows
  for (let index = 0; index < input.phases.length; index += 1) {
    const phase = input.phases[index];
    requireInvariant(
      phase.terminalRowsSha256
        === receiptSha256(phaseTerminalRows(phase, terminalById)),
      "physical-phase-set.terminal-digest",
      `phases.${String(index)} terminal row digest differs`,
    );
  }
  const complete = assignedAttemptIds.size === EXPECTED_PLANNED_ATTEMPTS;
  requireInvariant(
    !complete || cohort.attemptCustody.complete,
    "physical-phase-set.complete-custody",
    "complete phase assignment lacks exact terminal cohort custody",
  );
  const missingAuthorityCategories = AUTHORITY_MISSING.filter(
    // retain every authority absent from at least one phase
    (authority) => input.phases.some(
      // inspect one phase authority declaration
      (phase) => phase.authorityMissing.includes(authority),
    ),
  );
  const orderedTerminalRows = REQUIREMENTS.attempts.filter(
    // retain only assigned source attempts in canonical schedule order
    (attempt) => assignedAttemptIds.has(attempt.attemptId),
  ).map(
    // recover one exact terminal observation
    (attempt) => terminalById.get(attempt.attemptId),
  );
  const executionTerminalRows = input.phases.flatMap(
    // retain exact wall-clock phase and within-phase source order
    (phase) => phaseTerminalRows(phase, terminalById),
  );
  return deepFreeze({
    assignedAttempts: assignedAttemptIds.size,
    complete,
    contractVersion: BACKEND_PERFORMANCE_PHYSICAL_PHASE_SET_VALIDATION_VERSION,
    executionTerminalRowsSha256: receiptSha256(executionTerminalRows),
    manifestSha256: receiptSha256(input.manifest),
    missingAuthorityCategories,
    nativeEligible: false,
    officialTarget: null,
    pendingGates: [
      ...(!complete ? ["complete-phase-coverage"] : []),
      "canonical-source-authority",
      "independent-authority-adjudication",
      ...(missingAuthorityCategories.includes("preexecution-plan-chronology")
        ? ["preexecution-plan-chronology"]
        : []),
      "raw-producer-custody",
      "resource-semantics",
      "target-chronology",
    ],
    phaseComparisonSha256s: input.phases.map(
      // retain one phase-kind comparison identity for future A/B matching
      (phase) => ({
        comparisonSha256: receiptSha256(phase.comparison),
        phaseId: phase.phaseId,
        phaseKind: phase.phaseKind,
      }),
    ),
    phaseReceiptSha256s: input.phases.map(
      // bind one phase receipt in actual execution order
      (phase) => receiptSha256(phase),
    ),
    remainingAttempts: EXPECTED_PLANNED_ATTEMPTS - assignedAttemptIds.size,
    status: complete ? "structurally-complete-nonpromotable" : "structurally-partial",
    structuralValid: true,
    sourceOrderedTerminalRowsSha256: receiptSha256(orderedTerminalRows),
  });
}
