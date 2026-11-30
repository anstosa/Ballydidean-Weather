import {
  projectBackendPerformanceDirectNativeSlotMetrics,
} from "./backend-performance-direct-native-slot-metrics.mjs";
import {
  BACKEND_PERFORMANCE_FUNCTIONAL_DEFINITION_SHA256,
  BACKEND_PERFORMANCE_FUNCTIONAL_SCHEDULE_VERSION,
  buildBackendPerformanceFunctionalSchedule,
} from "./backend-performance-functional-schedule.mjs";
import { receiptSha256 } from "./backend-performance-receipts.mjs";

export const BACKEND_PERFORMANCE_PHYSICAL_SESSION_VERSION =
  "weather-backend-physical-performance-session/v2";
export const BACKEND_PERFORMANCE_PHYSICAL_RUN_SLOT_VERSION =
  "weather-backend-physical-performance-run-slot/v2";
export const BACKEND_PERFORMANCE_PHYSICAL_SESSION_VALIDATION_VERSION =
  "weather-backend-physical-performance-session-structural-validation/v2";

const EXPECTED_RUN_SLOT_IDS = Object.freeze([
  "run-slot-01",
  "run-slot-02",
  "run-slot-03",
  "run-slot-04",
  "run-slot-05",
]);
const EXPECTED_ATTEMPTS_PER_SLOT = 1255;
const EXPECTED_PLANNED_ATTEMPTS = 6275;
const SHA256_PATTERN = /^[0-9a-f]{64}$/u;
const SESSION_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/u;
const LIFECYCLE_KINDS = new Set(["disposable-fixture", "live-readonly"]);
const MANIFEST_KEYS = Object.freeze([
  "contractVersion",
  "generation",
  "measurement",
  "role",
  "sessionId",
  "source",
  "workload",
]);
const SOURCE_KEYS = Object.freeze([
  "configSha256",
  "dataSnapshotSha256",
  "deployedSourceProofSha256",
  "imageIdentitiesSha256",
  "inventorySha256",
  "liveStatusReceiptSha256",
  "measurementSourceReceiptSha256",
  "release",
  "releaseEnvironmentSha256",
  "runtimeMapSha256",
  "schemaRelease",
  "sourceRevision",
]);
const MEASUREMENT_KEYS = Object.freeze([
  "cachePolicySha256",
  "clientHostReceiptSha256",
  "clientRuntimeSha256",
  "clientSha256",
  "controllerSha256",
  "limitsSha256",
  "resourceCollectorSha256",
  "targetHostReceiptSha256",
  "topologySha256",
  "transportPolicySha256",
]);
const WORKLOAD_KEYS = Object.freeze([
  "attemptsPerRunSlot",
  "definitionSha256",
  "normalizedLogicalWorkloadSha256",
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
const SLOT_KEYS = Object.freeze([
  "completedAt",
  "contractVersion",
  "lifecycles",
  "manifestSha256",
  "runSlotId",
  "sourceAttemptIds",
  "sourceAttemptSetSha256",
  "startedAt",
  "terminalRowsSha256",
]);
const LIFECYCLE_KEYS = Object.freeze([
  "cachePolicySha256",
  "clientPacketSha256",
  "completedAt",
  "fixtureIdentitySha256",
  "kind",
  "lifecycleId",
  "limitsSha256",
  "resourceReceiptSha256s",
  "sourceAttemptIds",
  "startedAt",
  "targetPacketSha256",
  "topologySha256",
]);

// create one coded structural admission failure
function fail(code, message) {
  const error = new Error(message);
  error.code = code;
  throw error;
}

// require one structural admission invariant
function requireInvariant(condition, code, message) {
  // reject incomplete or drifting evidence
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

// identify one record-shaped input
function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

// require one exact closed record shape
function requireExactKeys(value, expectedKeys, path) {
  const actualKeys = isRecord(value)
    ? Object.keys(value).sort(compareText)
    : [];
  const sortedExpectedKeys = [...expectedKeys].sort(compareText);
  requireInvariant(
    isRecord(value)
      && Object.getOwnPropertySymbols(value).length === 0
      && JSON.stringify(actualKeys) === JSON.stringify(sortedExpectedKeys),
    "physical-session.schema",
    `${path} must have the exact closed schema`,
  );
}

// require one canonical sha256 identity
function requireSha256(value, path) {
  requireInvariant(
    typeof value === "string" && SHA256_PATTERN.test(value),
    "physical-session.schema",
    `${path} must be one lowercase sha256`,
  );
}

// require one bounded opaque source identity
function requireIdentity(value, path) {
  requireInvariant(
    typeof value === "string"
      && value.length > 0
      && value.length <= 256
      && value.trim() === value,
    "physical-session.schema",
    `${path} must be one bounded nonempty identity`,
  );
}

// require one canonical utc timestamp
function requireTimestamp(value, path) {
  requireInvariant(
    typeof value === "string"
      && Number.isFinite(Date.parse(value))
      && new Date(value).toISOString() === value,
    "physical-session.timestamp",
    `${path} must be one canonical UTC timestamp`,
  );
}

// compare one exact ordered text list
function sameTextList(left, right) {
  return Array.isArray(left)
    && left.length === right.length
    && left.every(
      // compare one ordered source identity
      (value, index) => typeof value === "string" && value === right[index],
    );
}

// freeze one complete structural result
function deepFreeze(value) {
  // freeze nested containers before their owner
  if (value !== null && typeof value === "object" && !Object.isFrozen(value)) {
    // visit every nested structural result
    for (const child of Object.values(value)) {
      deepFreeze(child);
    }
    Object.freeze(value);
  }
  return value;
}

// index the exact source schedule without creating execution authority
function buildSourceAttemptIndex() {
  const schedule = buildBackendPerformanceFunctionalSchedule();
  const attempts = schedule.runSlots.flatMap(
    // retain fixed run-slot and group order
    (runSlot) => runSlot.groups.flatMap(
      // retain every exact source attempt
      (group) => group.attempts,
    ),
  );
  return new Map(attempts.map(
    // index one immutable source-owned identity
    (attempt) => [attempt.attemptId, attempt],
  ));
}

// validate the closed session plan against the native kernel
function validateManifest(manifest, metrics) {
  requireExactKeys(manifest, MANIFEST_KEYS, "manifest");
  requireInvariant(
    manifest.contractVersion === BACKEND_PERFORMANCE_PHYSICAL_SESSION_VERSION
      && manifest.role === "baseline"
      && manifest.generation === "node-v1"
      && typeof manifest.sessionId === "string"
      && SESSION_ID_PATTERN.test(manifest.sessionId),
    "physical-session.manifest-identity",
    "physical session identity changed",
  );

  requireExactKeys(manifest.source, SOURCE_KEYS, "manifest.source");
  requireSha256(manifest.source.liveStatusReceiptSha256, "manifest.source.liveStatusReceiptSha256");
  requireIdentity(manifest.source.release, "manifest.source.release");
  requireIdentity(manifest.source.schemaRelease, "manifest.source.schemaRelease");
  requireIdentity(manifest.source.sourceRevision, "manifest.source.sourceRevision");
  // validate every content-addressed source identity
  for (const key of [
    "imageIdentitiesSha256",
    "dataSnapshotSha256",
    "configSha256",
    "deployedSourceProofSha256",
    "inventorySha256",
    "measurementSourceReceiptSha256",
    "releaseEnvironmentSha256",
    "runtimeMapSha256",
  ]) {
    requireSha256(manifest.source[key], `manifest.source.${key}`);
  }

  requireExactKeys(manifest.measurement, MEASUREMENT_KEYS, "manifest.measurement");
  // validate every content-addressed measurement condition
  for (const key of MEASUREMENT_KEYS) {
    requireSha256(manifest.measurement[key], `manifest.measurement.${key}`);
  }
  requireInvariant(
    manifest.measurement.clientHostReceiptSha256
      !== manifest.measurement.targetHostReceiptSha256,
    "physical-session.host-separation",
    "client and target host receipts must be distinct",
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
      && manifest.workload.normalizedLogicalWorkloadSha256
        === metrics.normalizedLogicalWorkloadSha256
      && manifest.workload.policy.concurrency === 1
      && manifest.workload.policy.pacingMs === 500
      && manifest.workload.policy.warmTimeoutMs === 60_000
      && manifest.workload.policy.noRetry === true
      && manifest.workload.policy.immediateIncompleteStop === true,
    "physical-session.workload",
    "physical workload identity or fixed execution policy changed",
  );
}

// validate one lifecycle partition without inferring physical execution
function validateLifecycle({
  lifecycle,
  lifecycleIndex,
  manifest,
  slot,
  sourceAttemptIndex,
}) {
  const path = `slotReceipts.${slot.runSlotId}.lifecycles.${String(lifecycleIndex)}`;
  requireExactKeys(lifecycle, LIFECYCLE_KEYS, path);
  requireInvariant(
    typeof lifecycle.lifecycleId === "string"
      && SESSION_ID_PATTERN.test(lifecycle.lifecycleId)
      && LIFECYCLE_KINDS.has(lifecycle.kind)
      && Array.isArray(lifecycle.sourceAttemptIds)
      && lifecycle.sourceAttemptIds.length > 0,
    "physical-session.lifecycle",
    `${path} identity, kind, or source attempt subset is invalid`,
  );
  requireTimestamp(lifecycle.startedAt, `${path}.startedAt`);
  requireTimestamp(lifecycle.completedAt, `${path}.completedAt`);
  requireInvariant(
    Date.parse(lifecycle.startedAt) <= Date.parse(lifecycle.completedAt),
    "physical-session.lifecycle-order",
    `${path} completed before it started`,
  );
  requireInvariant(
    lifecycle.topologySha256 === manifest.measurement.topologySha256
      && lifecycle.limitsSha256 === manifest.measurement.limitsSha256
      && lifecycle.cachePolicySha256 === manifest.measurement.cachePolicySha256,
    "physical-session.lifecycle-policy",
    `${path} measurement policy drifted from the session plan`,
  );
  requireSha256(lifecycle.clientPacketSha256, `${path}.clientPacketSha256`);
  requireSha256(lifecycle.targetPacketSha256, `${path}.targetPacketSha256`);
  requireInvariant(
    Array.isArray(lifecycle.resourceReceiptSha256s)
      && lifecycle.resourceReceiptSha256s.length > 0
      && lifecycle.resourceReceiptSha256s.every(
        // validate one resource receipt identity
        (sha256) => typeof sha256 === "string" && SHA256_PATTERN.test(sha256),
      )
      && new Set(lifecycle.resourceReceiptSha256s).size
        === lifecycle.resourceReceiptSha256s.length
      && sameTextList(
        lifecycle.resourceReceiptSha256s,
        [...lifecycle.resourceReceiptSha256s].sort(compareText),
      ),
    "physical-session.resource-receipts",
    `${path} resource receipt identities must be one nonempty canonical set`,
  );

  // separate live read-only observations from disposable fixture work
  if (lifecycle.kind === "live-readonly") {
    requireInvariant(
      lifecycle.fixtureIdentitySha256 === null,
      "physical-session.fixture-boundary",
      `${path} live read-only lifecycle cannot name a fixture`,
    );
    requireInvariant(
      lifecycle.sourceAttemptIds.every(
        // admit only public warm reads or the source-owned live-safe admin group
        (attemptId) => {
          const attempt = sourceAttemptIndex.get(attemptId);
          return attempt?.stratum === "warm"
            || attempt?.groupId === "group.admin-live-safe";
        },
      ),
      "physical-session.fixture-boundary",
      `${path} cold or stateful strata require a disposable fixture lifecycle`,
    );
  } else {
    requireSha256(lifecycle.fixtureIdentitySha256, `${path}.fixtureIdentitySha256`);
  }
}

// validate one complete run-slot receipt and its lifecycle cover
function validateSlotReceipt({
  lifecycleIds,
  manifest,
  manifestSha256,
  metricsSlot,
  slot,
  slotIndex,
  sourceAttemptIndex,
}) {
  const path = `slotReceipts.${String(slotIndex)}`;
  requireExactKeys(slot, SLOT_KEYS, path);
  requireInvariant(
    slot.contractVersion === BACKEND_PERFORMANCE_PHYSICAL_RUN_SLOT_VERSION
      && slot.manifestSha256 === manifestSha256
      && slot.runSlotId === EXPECTED_RUN_SLOT_IDS[slotIndex]
      && sameTextList(slot.sourceAttemptIds, metricsSlot.sourceAttemptIds)
      && slot.sourceAttemptSetSha256 === metricsSlot.sourceAttemptSetSha256
      && slot.terminalRowsSha256 === metricsSlot.terminalRowsSha256
      && Array.isArray(slot.lifecycles)
      && slot.lifecycles.length > 0,
    "physical-session.slot-binding",
    `${path} does not bind the exact native source slot`,
  );
  requireTimestamp(slot.startedAt, `${path}.startedAt`);
  requireTimestamp(slot.completedAt, `${path}.completedAt`);

  const assignedAttemptIds = new Set();
  const sourceOrder = new Map(slot.sourceAttemptIds.map(
    // index one exact slot-relative source position
    (attemptId, index) => [attemptId, index],
  ));
  let previousCompletedAt = null;
  let previousSourceIndex = -1;
  // validate every chronological lifecycle partition
  for (let index = 0; index < slot.lifecycles.length; index += 1) {
    const lifecycle = slot.lifecycles[index];
    validateLifecycle({
      lifecycle,
      lifecycleIndex: index,
      manifest,
      slot,
      sourceAttemptIndex,
    });
    requireInvariant(
      !lifecycleIds.has(lifecycle.lifecycleId),
      "physical-session.duplicate-lifecycle",
      `${path} repeats lifecycle ${lifecycle.lifecycleId}`,
    );
    lifecycleIds.add(lifecycle.lifecycleId);
    requireInvariant(
      previousCompletedAt === null
        || Date.parse(previousCompletedAt) <= Date.parse(lifecycle.startedAt),
      "physical-session.lifecycle-order",
      `${path} lifecycles are not chronological and disjoint`,
    );
    previousCompletedAt = lifecycle.completedAt;

    // bind each lifecycle attempt once in source order
    for (const attemptId of lifecycle.sourceAttemptIds) {
      const currentSourceIndex = sourceOrder.get(attemptId);
      requireInvariant(
        currentSourceIndex !== undefined
          && currentSourceIndex > previousSourceIndex
          && !assignedAttemptIds.has(attemptId),
        "physical-session.attempt-partition",
        `${path} lifecycle subsets overlap, duplicate, or leave source order`,
      );
      previousSourceIndex = currentSourceIndex;
      assignedAttemptIds.add(attemptId);
    }
  }
  requireInvariant(
    slot.startedAt === slot.lifecycles[0].startedAt
      && slot.completedAt === slot.lifecycles.at(-1).completedAt
      && assignedAttemptIds.size === slot.sourceAttemptIds.length,
    "physical-session.attempt-partition",
    `${path} lifecycles do not exactly cover the slot time and attempts`,
  );
}

// admit only one complete structural bundle without promoting physical authority
export function validateBackendPerformancePhysicalSessionBundle(input) {
  requireInvariant(
    arguments.length === 1,
    "physical-session.arguments",
    "physical session validation accepts one input record",
  );
  requireExactKeys(input, ["manifest", "slotReceipts", "terminalRows"], "input");
  requireInvariant(
    Array.isArray(input.slotReceipts)
      && input.slotReceipts.length === EXPECTED_RUN_SLOT_IDS.length,
    "physical-session.slot-count",
    "physical session requires the exact five ordered run-slot receipts",
  );
  const nativeSlotMetrics = projectBackendPerformanceDirectNativeSlotMetrics({
    enteredIncompleteAttemptIds: [],
    terminalRows: input.terminalRows,
  });
  validateManifest(input.manifest, nativeSlotMetrics);
  const manifestSha256 = receiptSha256(input.manifest);
  const sourceAttemptIndex = buildSourceAttemptIndex();
  const lifecycleIds = new Set();
  let previousSlotCompletedAt = null;
  // validate every fixed run slot independently
  for (let index = 0; index < input.slotReceipts.length; index += 1) {
    validateSlotReceipt({
      lifecycleIds,
      manifest: input.manifest,
      manifestSha256,
      metricsSlot: nativeSlotMetrics.slots[index],
      slot: input.slotReceipts[index],
      slotIndex: index,
      sourceAttemptIndex,
    });
    const slot = input.slotReceipts[index];
    requireInvariant(
      previousSlotCompletedAt === null
        || Date.parse(previousSlotCompletedAt) <= Date.parse(slot.startedAt),
      "physical-session.slot-order",
      "physical run slots are not chronological and disjoint",
    );
    previousSlotCompletedAt = slot.completedAt;
  }

  const terminalRowsByAttemptId = new Map(input.terminalRows.map(
    // index one strictly validated raw terminal row
    (row) => [row.attemptId, row],
  ));
  const orderedTerminalRows = nativeSlotMetrics.slots.flatMap(
    // recover each exact source slot in fixed order
    (slot) => slot.sourceAttemptIds.map(
      // bind one raw terminal row from the strictly validated input
      (attemptId) => terminalRowsByAttemptId.get(attemptId),
    ),
  );
  return deepFreeze({
    authorityGates: {
      canonicalSourceAuthority: "required",
      rawProducerCustody: "required",
      resourceEvidenceAuthority: "required",
    },
    contractVersion: BACKEND_PERFORMANCE_PHYSICAL_SESSION_VALIDATION_VERSION,
    manifestSha256,
    nativeEligible: false,
    nativeSlotMetrics,
    nativeSlotMetricsSha256: receiptSha256(nativeSlotMetrics),
    officialTarget: null,
    slotReceiptSha256s: input.slotReceipts.map(
      // retain one ordered structural slot receipt identity
      (slot) => receiptSha256(slot),
    ),
    structuralValid: true,
    terminalRowsSha256: receiptSha256(orderedTerminalRows),
  });
}
