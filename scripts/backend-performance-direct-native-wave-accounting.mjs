import { isDeepStrictEqual } from "node:util";

import {
  BACKEND_PERFORMANCE_DIRECT_HOST_ACCOUNTING_INPUT_VERSION,
  evaluateBackendPerformanceDirectHostAccounting,
} from "./backend-performance-direct-host-accounting.mjs";
import { receiptSha256 } from "./backend-performance-receipts.mjs";

export const BACKEND_PERFORMANCE_DIRECT_NATIVE_WAVE_ACCOUNTING_INPUT_VERSION =
  "weather-backend-performance-direct-native-wave-accounting-input/v1";
export const BACKEND_PERFORMANCE_DIRECT_NATIVE_WAVE_ACCOUNTING_VERSION =
  "weather-backend-performance-direct-native-wave-accounting/v1";

const RESOURCE_RECEIPT_VERSION = "weather-backend-service-resource-waves/v1";
const RESOURCE_ROLES = Object.freeze(["api", "web", "worker", "postgres"]);
const APPLICATION_ROLES = Object.freeze(["api", "web", "worker"]);
const INSTALLATION_ROLES = Object.freeze([...RESOURCE_ROLES, "cloudflared"]);
const ROLE_NAMES = Object.freeze({
  api: "weather-api-1",
  cloudflared: "weather-cloudflared-1",
  postgres: "weather-postgres-1",
  web: "weather-web-1",
  worker: "weather-worker-1",
});
const CPU_STAT_FIELDS = Object.freeze([
  "usage_usec",
  "user_usec",
  "system_usec",
  "nice_usec",
  "nr_periods",
  "nr_throttled",
  "throttled_usec",
  "nr_bursts",
  "burst_usec",
]);
const MEMORY_EVENT_FIELDS = Object.freeze([
  "low", "high", "max", "oom", "oom_kill", "oom_group_kill",
]);
const RAW_FIELDS = Object.freeze([
  "cpu.max",
  "cpu.stat",
  "memory.current",
  "memory.events",
  "memory.max",
  "memory.peak",
  "memory.swap.max",
  "pids.current",
  "pids.max",
]);
const LIMIT_FIELDS = Object.freeze([
  "Memory", "MemorySwap", "NanoCpus", "CpuQuota", "CpuPeriod", "PidsLimit",
]);
const RELEASE_IMAGE_FIELDS = Object.freeze([
  "CLOUDFLARED_IMAGE",
  "POSTGRES_IMAGE",
  "WEATHER_CONTROL_PLANE_SHA256",
  "WEATHER_CONTROL_PLANE_VERSION",
  "WEATHER_RELEASE",
  "WEATHER_SERVER_IMAGE",
  "WEATHER_WEB_IMAGE",
]);
const DIGEST_PATTERN = /^[a-f0-9]{64}$/u;
const DECIMAL_PATTERN = /^(?:0|[1-9][0-9]*)$/u;
const SESSION_PATTERN = /^[A-Za-z0-9._:-]{1,160}$/u;
const MAX_RAW_BYTES = 1024 * 1024;

// create one coded accounting failure
function fail(code, message, path) {
  const error = new Error(message);
  error.code = code;
  error.path = path;
  throw error;
}

// require one accounting invariant
function requireInvariant(condition, code, message, path) {
  // reject malformed or widened evidence
  if (!condition) {
    fail(code, message, path);
  }
}

// identify one plain evidence record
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

// require one exact record shape
function requireExactKeys(value, expected, path) {
  requireInvariant(isRecord(value), "native-wave.schema", `${path} must be a record`, path);
  requireInvariant(
    JSON.stringify(Object.keys(value).sort(compareText))
      === JSON.stringify([...expected].sort(compareText)),
    "native-wave.schema",
    `${path} keys are invalid`,
    path,
  );
}

// compare one exact ordered list
function sameList(actual, expected) {
  return Array.isArray(actual) && actual.length === expected.length && actual.every(
    // compare one ordered member
    (value, index) => value === expected[index],
  );
}

// require one nonnegative safe integer
function counter(value, path) {
  requireInvariant(
    Number.isSafeInteger(value) && value >= 0,
    "native-wave.counter",
    `${path} is not one nonnegative safe integer`,
    path,
  );
  return value;
}

// add two counters without precision loss
function addCounter(left, right, path) {
  return counter(left + right, path);
}

// validate one bounded text value
function boundedText(value, maximumBytes, path) {
  requireInvariant(
    typeof value === "string" && value.length > 0
      && Buffer.byteLength(value, "utf8") <= maximumBytes,
    "native-wave.schema",
    `${path} must be bounded nonempty text`,
    path,
  );
  return value;
}

// parse one exact UTC timestamp to nanoseconds
function utcNanoseconds(value, path) {
  const match = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|\+00:00)$/u.exec(
    typeof value === "string" ? value : "",
  );
  requireInvariant(match !== null, "native-wave.clock", `${path} is not UTC`, path);
  const seconds = Date.parse(`${match[1]}Z`);
  requireInvariant(
    Number.isFinite(seconds) && new Date(seconds).toISOString().slice(0, 19) === match[1],
    "native-wave.clock",
    `${path} is invalid`,
    path,
  );
  const fraction = BigInt((match[2] ?? "").padEnd(9, "0"));
  return BigInt(seconds) * 1_000_000n + fraction;
}

// parse one paired monotonic and UTC clock
function parseClock(value, path) {
  requireExactKeys(value, ["monotonicMs", "utc"], path);
  return {
    monotonicMs: counter(value.monotonicMs, `${path}.monotonicMs`),
    utc: boundedText(value.utc, 128, `${path}.utc`),
    utcNanoseconds: utcNanoseconds(value.utc, `${path}.utc`),
  };
}

// require one ordered paired-clock boundary
function requireClockOrder(before, after, path, maximumMilliseconds = null) {
  const elapsed = after.monotonicMs - before.monotonicMs;
  requireInvariant(
    elapsed >= 0 && after.utcNanoseconds >= before.utcNanoseconds
      && (maximumMilliseconds === null || elapsed <= maximumMilliseconds),
    "native-wave.order",
    `${path} clocks are not ordered within their bound`,
    path,
  );
  return elapsed;
}

// project the upper bound of one read bracket to the host reducer contract
function canonicalHostTimestamp(value, path) {
  const milliseconds = Date.parse(value);
  requireInvariant(
    Number.isFinite(milliseconds),
    "native-wave.clock",
    `${path} cannot be projected to the host reducer clock`,
    path,
  );
  return new Date(milliseconds).toISOString();
}

// preserve the bounded read window rather than inventing a counter read instant
function observationBracket(sample) {
  return {
    closed: { monotonicMs: sample.closed.monotonicMs, utc: sample.closed.utc },
    opened: { monotonicMs: sample.opened.monotonicMs, utc: sample.opened.utc },
  };
}

// parse one canonical decimal or max ceiling
function parseCeiling(value, path) {
  boundedText(value, MAX_RAW_BYTES, path);

  // preserve one explicit unlimited ceiling
  if (value === "max") {
    return null;
  }
  requireInvariant(
    DECIMAL_PATTERN.test(value),
    "native-wave.raw-counter",
    `${path} is not a canonical ceiling`,
    path,
  );
  return counter(Number(value), path);
}

// parse one exact ordered named counter file
function parseNamedCounters(value, fields, path) {
  boundedText(value, MAX_RAW_BYTES, path);
  const lines = value.split("\n");
  requireInvariant(
    lines.length === fields.length,
    "native-wave.raw-counter",
    `${path} counter count changed`,
    path,
  );
  const parsed = {};

  // parse every required counter row independently
  for (let index = 0; index < fields.length; index += 1) {
    const match = /^([a-z_]+) ((?:0|[1-9][0-9]*))$/u.exec(lines[index]);
    requireInvariant(
      match !== null && match[1] === fields[index],
      "native-wave.raw-counter",
      `${path} row ${String(index)} changed`,
      path,
    );
    parsed[match[1]] = parseCeiling(match[2], `${path}.${match[1]}`);
  }
  return parsed;
}

// independently parse one complete raw cgroup sample
function parseRawSample(raw, path) {
  requireExactKeys(raw, RAW_FIELDS, path);
  const cpuMax = boundedText(raw["cpu.max"], MAX_RAW_BYTES, `${path}.cpu.max`).split(" ");
  requireInvariant(
    cpuMax.length === 2,
    "native-wave.raw-counter",
    `${path}.cpu.max must contain quota and period`,
    `${path}.cpu.max`,
  );
  return {
    cpuMax: {
      quotaUsec: parseCeiling(cpuMax[0], `${path}.cpu.max.quotaUsec`),
      periodUsec: parseCeiling(cpuMax[1], `${path}.cpu.max.periodUsec`),
    },
    cpuStat: parseNamedCounters(raw["cpu.stat"], CPU_STAT_FIELDS, `${path}.cpu.stat`),
    memoryCurrentBytes: parseCeiling(raw["memory.current"], `${path}.memory.current`),
    memoryEvents: parseNamedCounters(
      raw["memory.events"],
      MEMORY_EVENT_FIELDS,
      `${path}.memory.events`,
    ),
    memoryMaxBytes: parseCeiling(raw["memory.max"], `${path}.memory.max`),
    memoryPeakBytes: parseCeiling(raw["memory.peak"], `${path}.memory.peak`),
    memorySwapMaxBytes: parseCeiling(
      raw["memory.swap.max"],
      `${path}.memory.swap.max`,
    ),
    pidsCurrent: parseCeiling(raw["pids.current"], `${path}.pids.current`),
    pidsMax: parseCeiling(raw["pids.max"], `${path}.pids.max`),
  };
}

// validate one collector parsed projection
function validateParsedSample(value, rawParsed, path) {
  requireExactKeys(value, [
    "cpuMax",
    "cpuStat",
    "memoryCurrentBytes",
    "memoryEvents",
    "memoryMaxBytes",
    "memoryPeakBytes",
    "memorySwapMaxBytes",
    "pidsCurrent",
    "pidsMax",
  ], path);
  requireExactKeys(value.cpuMax, ["periodUsec", "quotaUsec"], `${path}.cpuMax`);
  requireExactKeys(value.cpuStat, CPU_STAT_FIELDS, `${path}.cpuStat`);
  requireExactKeys(value.memoryEvents, MEMORY_EVENT_FIELDS, `${path}.memoryEvents`);
  requireInvariant(
    isDeepStrictEqual(value, rawParsed),
    "native-wave.parsed-drift",
    `${path} differs from independently parsed raw counters`,
    path,
  );
  requireInvariant(
    value.memoryCurrentBytes !== null && value.memoryPeakBytes !== null
      && value.pidsCurrent !== null && value.memoryPeakBytes >= value.memoryCurrentBytes,
    "native-wave.counter-consistency",
    `${path} current peak or pid counters are inconsistent`,
    path,
  );
  return value;
}

// validate one retained cgroup directory identity
function validateDirectory(value, path, includeMode = true) {
  const fields = includeMode
    ? ["device", "inode", "mode", "mountDevice"]
    : ["device", "inode"];
  requireExactKeys(value, fields, path);
  requireInvariant(
    DECIMAL_PATTERN.test(value.device) && DECIMAL_PATTERN.test(value.inode)
      && (!includeMode || (DECIMAL_PATTERN.test(value.mountDevice)
        && /^0o[0-7]{3,4}$/u.test(value.mode))),
    "native-wave.identity",
    `${path} is not one cgroup directory identity`,
    path,
  );
  return value;
}

// validate one opening installation observation
function validateInstallation(value, path) {
  requireExactKeys(value, ["containers", "host", "release"], path);
  requireExactKeys(value.containers, INSTALLATION_ROLES, `${path}.containers`);

  // validate every source-owned container identity
  for (const role of INSTALLATION_ROLES) {
    const containerPath = `${path}.containers.${role}`;
    const container = value.containers[role];
    requireExactKeys(container, [
      "cgroup",
      "health",
      "id",
      "imageArchitecture",
      "imageConfigId",
      "imageOs",
      "limits",
      "name",
      "pid",
      "processStartTicks",
      "repoDigest",
      "revisionLabel",
      "running",
      "startedAt",
    ], containerPath);
    requireExactKeys(container.limits, LIMIT_FIELDS, `${containerPath}.limits`);
    requireInvariant(
      container.name === ROLE_NAMES[role] && DIGEST_PATTERN.test(container.id)
        && container.cgroup.startsWith("0::/") && container.cgroup.includes(container.id)
        && counter(container.pid, `${containerPath}.pid`) > 0
        && DECIMAL_PATTERN.test(container.processStartTicks)
        && container.running === true && container.health === "healthy"
        && container.imageArchitecture === "arm64" && container.imageOs === "linux"
        && /^sha256:[a-f0-9]{64}$/u.test(container.imageConfigId)
        && /^[a-zA-Z0-9._/-]+@sha256:[a-f0-9]{64}$/u.test(container.repoDigest)
        && (container.revisionLabel === null
          || /^[a-f0-9]{40}$/u.test(container.revisionLabel))
        && Number.isFinite(Date.parse(container.startedAt)),
      "native-wave.identity",
      `${containerPath} source identity is invalid`,
      containerPath,
    );

    // validate every fixed source limit
    for (const field of LIMIT_FIELDS) {
      counter(container.limits[field], `${containerPath}.limits.${field}`);
    }
  }
  requireExactKeys(value.host, [
    "architecture",
    "bootId",
    "cgroupVersion",
    "dockerVersion",
    "hostname",
    "kernel",
    "machineIdSha256",
  ], `${path}.host`);
  requireInvariant(
    value.host.hostname === "blueberry" && value.host.architecture === "aarch64"
      && value.host.cgroupVersion === "2" && DIGEST_PATTERN.test(value.host.machineIdSha256)
      && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/u.test(value.host.bootId),
    "native-wave.identity",
    `${path}.host identity is invalid`,
    `${path}.host`,
  );
  requireExactKeys(value.release, ["environmentSha256", "images", "release", "schemaRelease"], `${path}.release`);
  requireExactKeys(value.release.images, RELEASE_IMAGE_FIELDS, `${path}.release.images`);
  requireInvariant(
    DIGEST_PATTERN.test(value.release.environmentSha256)
      && typeof value.release.release === "string"
      && typeof value.release.schemaRelease === "string"
      && value.release.images.WEATHER_RELEASE === value.release.release
      && value.release.images.WEATHER_SERVER_IMAGE === value.containers.api.repoDigest
      && value.release.images.WEATHER_SERVER_IMAGE === value.containers.worker.repoDigest
      && value.release.images.WEATHER_WEB_IMAGE === value.containers.web.repoDigest
      && value.release.images.POSTGRES_IMAGE === value.containers.postgres.repoDigest
      && value.release.images.CLOUDFLARED_IMAGE === value.containers.cloudflared.repoDigest
      && DIGEST_PATTERN.test(value.release.images.WEATHER_CONTROL_PLANE_SHA256)
      && typeof value.release.images.WEATHER_CONTROL_PLANE_VERSION === "string",
    "native-wave.identity",
    `${path}.release identity is invalid`,
    `${path}.release`,
  );
  return value;
}

// validate the exact retained scope set against installation identity
function validateScopes(receipt, installation) {
  requireExactKeys(receipt.measuredScopes, RESOURCE_ROLES, "$.resourceReceipt.measuredScopes");
  const scopes = {};

  // bind every measured scope to its source-owned container
  for (const role of RESOURCE_ROLES) {
    const path = `$.resourceReceipt.measuredScopes.${role}`;
    const scope = receipt.measuredScopes[role];
    const container = installation.containers[role];
    requireExactKeys(scope, [
      "cgroupMembership",
      "directory",
      "path",
      "peakSemantics",
      "pid",
      "processStartTicks",
      "scopeClass",
    ], path);
    validateDirectory(scope.directory, `${path}.directory`);
    requireInvariant(
      scope.cgroupMembership === container.cgroup && scope.pid === container.pid
        && scope.processStartTicks === container.processStartTicks
        && scope.path === `/sys/fs/cgroup/${container.cgroup.slice(4)}`
        && scope.scopeClass === (role === "postgres" ? "database" : "application")
        && scope.peakSemantics === "individual-service-lifetime-not-additive",
      "native-wave.scope",
      `${path} differs from source installation identity`,
      path,
    );
    scopes[role] = scope;
  }
  return scopes;
}

// validate one retained process and cgroup binding
function validateBinding(value, scope, path) {
  requireExactKeys(value, [
    "cgroupMembership", "directory", "pid", "processStartTicks",
  ], path);
  validateDirectory(value.directory, `${path}.directory`);
  requireInvariant(
    value.cgroupMembership === scope.cgroupMembership
      && isDeepStrictEqual(value.directory, scope.directory)
      && value.pid === scope.pid && value.processStartTicks === scope.processStartTicks,
    "native-wave.identity-drift",
    `${path} differs from the fixed measured scope`,
    path,
  );
  return value;
}

// validate one fixed sample against its source and raw counters
function validateSample(value, role, scope, container, path) {
  requireExactKeys(value, ["closed", "identity", "opened", "parsed", "raw"], path);
  const opened = parseClock(value.opened, `${path}.opened`);
  const closed = parseClock(value.closed, `${path}.closed`);
  requireClockOrder(opened, closed, `${path}.capture`, 5_000);
  requireExactKeys(value.identity, ["after", "before"], `${path}.identity`);
  const endpoints = {};

  // bind both retained lifetime endpoints independently
  for (const endpoint of ["before", "after"]) {
    const endpointPath = `${path}.identity.${endpoint}`;
    requireExactKeys(value.identity[endpoint], ["binding", "observedAt"], endpointPath);
    endpoints[endpoint] = {
      binding: validateBinding(
        value.identity[endpoint].binding,
        scope,
        `${endpointPath}.binding`,
      ),
      observedAt: parseClock(value.identity[endpoint].observedAt, `${endpointPath}.observedAt`),
    };
  }
  requireInvariant(
    isDeepStrictEqual(endpoints.before.binding, endpoints.after.binding),
    "native-wave.identity-drift",
    `${path} lifetime changed during capture`,
    `${path}.identity`,
  );
  requireClockOrder(endpoints.before.observedAt, opened, `${path}.source-before`);
  requireClockOrder(closed, endpoints.after.observedAt, `${path}.source-after`);
  const rawParsed = parseRawSample(value.raw, `${path}.raw`);
  const parsed = validateParsedSample(value.parsed, rawParsed, `${path}.parsed`);
  const limits = container.limits;
  const periodUsec = limits.CpuPeriod || 100_000;
  const quotaUsec = limits.CpuQuota
    || (limits.NanoCpus > 0 ? Math.floor(limits.NanoCpus * periodUsec / 1_000_000_000) : null);
  const memoryMaxBytes = limits.Memory || null;
  const memorySwapMaxBytes = limits.MemorySwap > 0
    ? limits.MemorySwap - limits.Memory
    : null;
  requireInvariant(
    isDeepStrictEqual(parsed.cpuMax, { periodUsec, quotaUsec })
      && parsed.memoryMaxBytes === memoryMaxBytes
      && parsed.memorySwapMaxBytes === memorySwapMaxBytes
      && parsed.pidsMax === (limits.PidsLimit || null),
    "native-wave.ceiling-drift",
    `${path} ceilings differ from source installation limits`,
    `${path}.parsed`,
  );
  return { closed, endpoints, opened, parsed, role };
}

// subtract one complete cumulative counter family
function subtractCounters(before, after, fields, path) {
  const delta = {};

  // subtract every exact field independently
  for (const field of fields) {
    requireInvariant(
      after[field] >= before[field],
      "native-wave.cumulative-regression",
      `${path}.${field} regressed`,
      `${path}.${field}`,
    );
    delta[field] = after[field] - before[field];
  }
  return delta;
}

// validate one complete retained wave
function validateWave(value, index, receipt, scopes, installation) {
  const path = `$.resourceReceipt.waves[${String(index)}]`;
  requireExactKeys(value, ["closed", "host", "opened", "samples", "waveId"], path);
  const opened = parseClock(value.opened, `${path}.opened`);
  const closed = parseClock(value.closed, `${path}.closed`);
  requireClockOrder(opened, closed, `${path}.bounds`, receipt.bounds.maxWaveMs);
  requireInvariant(
    value.waveId === `${receipt.sessionId}:wave-${String(index + 1).padStart(4, "0")}`,
    "native-wave.session",
    `${path}.waveId differs from its session position`,
    `${path}.waveId`,
  );
  requireExactKeys(value.samples, RESOURCE_ROLES, `${path}.samples`);
  const samples = {};
  let precedingClock = opened;

  // preserve the collector's fixed source order
  for (const role of RESOURCE_ROLES) {
    const sample = validateSample(
      value.samples[role],
      role,
      scopes[role],
      installation.containers[role],
      `${path}.samples.${role}`,
    );
    requireClockOrder(precedingClock, sample.endpoints.before.observedAt, `${path}.${role}.order`);
    precedingClock = sample.endpoints.after.observedAt;
    samples[role] = sample;
  }
  requireExactKeys(value.host, ["closed", "meminfo", "opened", "procStat"], `${path}.host`);
  const hostOpened = parseClock(value.host.opened, `${path}.host.opened`);
  const hostClosed = parseClock(value.host.closed, `${path}.host.closed`);
  requireClockOrder(precedingClock, hostOpened, `${path}.host.order`);
  requireClockOrder(hostOpened, hostClosed, `${path}.host.capture`, receipt.bounds.maxWaveMs);
  requireClockOrder(hostClosed, closed, `${path}.close-order`);
  boundedText(value.host.procStat, MAX_RAW_BYTES, `${path}.host.procStat`);
  boundedText(value.host.meminfo, MAX_RAW_BYTES, `${path}.host.meminfo`);
  return {
    closed,
    host: {
      closed: hostClosed,
      meminfo: value.host.meminfo,
      opened: hostOpened,
      procStat: value.host.procStat,
    },
    opened,
    samples,
    waveId: value.waveId,
  };
}

// validate source collector session and topology boundaries
function validateReceiptEnvelope(receipt, sourceReceiptSha256) {
  requireExactKeys(receipt, [
    "authority",
    "bounds",
    "cgroupMount",
    "closed",
    "collectorBindings",
    "contractVersion",
    "installationObservations",
    "limitations",
    "measuredScopes",
    "opened",
    "sessionId",
    "sourceBinding",
    "topology",
    "waves",
    "workload",
  ], "$.resourceReceipt");
  requireInvariant(
    receipt.contractVersion === RESOURCE_RECEIPT_VERSION,
    "native-wave.version",
    "resource receipt version is invalid",
    "$.resourceReceipt.contractVersion",
  );
  requireExactKeys(receipt.authority, [
    "captureKind",
    "nativeEligible",
    "physicalCapture",
    "promotable",
    "readOnly",
    "workloadTrafficGenerated",
  ], "$.resourceReceipt.authority");
  requireInvariant(
    isDeepStrictEqual(receipt.authority, {
      captureKind: "physical-linux-read-only-ambient-preflight",
      nativeEligible: false,
      physicalCapture: true,
      promotable: false,
      readOnly: true,
      workloadTrafficGenerated: false,
    }) && receipt.workload === null,
    "native-wave.authority",
    "only the physical workload-free ambient receipt is accepted",
    "$.resourceReceipt.authority",
  );
  requireExactKeys(receipt.bounds, [
    "maxDurationMs", "maxSampleCount", "maxSampleSpacingMs", "maxWaveMs",
  ], "$.resourceReceipt.bounds");
  requireInvariant(
    isDeepStrictEqual(receipt.bounds, {
      maxDurationMs: 3_600_000,
      maxSampleCount: 4_096,
      maxSampleSpacingMs: 60_000,
      maxWaveMs: 5_000,
    }),
    "native-wave.bounds",
    "resource receipt bounds differ from the v1 collector",
    "$.resourceReceipt.bounds",
  );
  requireExactKeys(receipt.sourceBinding, ["fileIdentity", "kind", "sha256"], "$.resourceReceipt.sourceBinding");
  requireInvariant(
    receipt.sourceBinding.kind === "exact-private-live-observation-file"
      && receipt.sourceBinding.sha256 === sourceReceiptSha256,
    "native-wave.source",
    "resource receipt source identity differs",
    "$.resourceReceipt.sourceBinding",
  );
  requireExactKeys(receipt.sourceBinding.fileIdentity, [
    "changedNanoseconds",
    "device",
    "inode",
    "linkCount",
    "mode",
    "modifiedNanoseconds",
    "ownerUserId",
    "sizeBytes",
  ], "$.resourceReceipt.sourceBinding.fileIdentity");
  requireInvariant(
    DECIMAL_PATTERN.test(receipt.sourceBinding.fileIdentity.changedNanoseconds)
      && DECIMAL_PATTERN.test(receipt.sourceBinding.fileIdentity.device)
      && DECIMAL_PATTERN.test(receipt.sourceBinding.fileIdentity.inode)
      && counter(
        receipt.sourceBinding.fileIdentity.linkCount,
        "$.resourceReceipt.sourceBinding.fileIdentity.linkCount",
      ) > 0
      && /^0o[0-7]{3,4}$/u.test(receipt.sourceBinding.fileIdentity.mode)
      && DECIMAL_PATTERN.test(receipt.sourceBinding.fileIdentity.modifiedNanoseconds)
      && DECIMAL_PATTERN.test(receipt.sourceBinding.fileIdentity.ownerUserId)
      && counter(
        receipt.sourceBinding.fileIdentity.sizeBytes,
        "$.resourceReceipt.sourceBinding.fileIdentity.sizeBytes",
      ) > 0,
    "native-wave.source",
    "source file identity is invalid",
    "$.resourceReceipt.sourceBinding.fileIdentity",
  );
  requireExactKeys(receipt.collectorBindings, [
    "liveObservationHelperSha256", "resourceWaveCollectorSha256",
  ], "$.resourceReceipt.collectorBindings");
  requireInvariant(
    DIGEST_PATTERN.test(receipt.collectorBindings.liveObservationHelperSha256)
      && DIGEST_PATTERN.test(receipt.collectorBindings.resourceWaveCollectorSha256),
    "native-wave.collector",
    "collector byte identities are invalid",
    "$.resourceReceipt.collectorBindings",
  );
  requireInvariant(
    SESSION_PATTERN.test(receipt.sessionId)
      && receipt.sessionId === `ambient-preflight:${sourceReceiptSha256.slice(0, 16)}`,
    "native-wave.session",
    "ambient session identity differs from its source binding",
    "$.resourceReceipt.sessionId",
  );
  requireExactKeys(receipt.cgroupMount, ["device", "inode", "mountLineSha256", "path"], "$.resourceReceipt.cgroupMount");
  requireInvariant(
    receipt.cgroupMount.path === "/sys/fs/cgroup"
      && DECIMAL_PATTERN.test(receipt.cgroupMount.device)
      && DECIMAL_PATTERN.test(receipt.cgroupMount.inode)
      && DIGEST_PATTERN.test(receipt.cgroupMount.mountLineSha256),
    "native-wave.identity",
    "cgroup mount identity is invalid",
    "$.resourceReceipt.cgroupMount",
  );
  requireExactKeys(receipt.topology, [
    "applicationAggregatePeakSupported",
    "applicationRoles",
    "databaseRole",
    "directory",
    "excludedSiblingRoles",
    "limitation",
    "parentExclusiveToApplication",
    "path",
    "roleChildren",
    "scopeChildren",
  ], "$.resourceReceipt.topology");
  validateDirectory(receipt.topology.directory, "$.resourceReceipt.topology.directory", false);
  requireExactKeys(receipt.topology.roleChildren, INSTALLATION_ROLES, "$.resourceReceipt.topology.roleChildren");
  requireInvariant(
    sameList(receipt.topology.applicationRoles, APPLICATION_ROLES)
      && receipt.topology.databaseRole === "postgres"
      && sameList(receipt.topology.excludedSiblingRoles, ["cloudflared"])
      && receipt.topology.applicationAggregatePeakSupported === false
      && receipt.topology.parentExclusiveToApplication === false
      && Array.isArray(receipt.topology.scopeChildren),
    "native-wave.scope",
    "resource topology does not preserve the fixed application boundary",
    "$.resourceReceipt.topology",
  );
  requireInvariant(
    sameList(receipt.limitations, [
      "ambient preflight only; no workload denominator or result digest",
      "service lifetime peaks are independent and are never summed",
      "shared parent is not an exclusive application aggregate",
      "no cgroup peak counter was reset",
    ]),
    "native-wave.authority",
    "resource receipt limitations differ from the ambient v1 collector",
    "$.resourceReceipt.limitations",
  );

  // bind every retained topology child to its measured or excluded role
  for (const role of INSTALLATION_ROLES) {
    const child = receipt.topology.roleChildren[role];
    requireInvariant(
      typeof child === "string" && receipt.topology.scopeChildren.includes(child),
      "native-wave.scope",
      `${role} topology child is missing`,
      `$.resourceReceipt.topology.roleChildren.${role}`,
    );
  }
}

// detach and freeze one derived accounting result
function deepFreeze(value) {
  // freeze nested evidence first
  if (value !== null && typeof value === "object" && !Object.isFrozen(value)) {
    // visit every nested child
    for (const child of Object.values(value)) {
      deepFreeze(child);
    }
    Object.freeze(value);
  }
  return value;
}

// derive exact ambient accounting from one source-bound physical wave receipt
export function evaluateBackendPerformanceDirectNativeWaveAccounting(input) {
  requireInvariant(
    arguments.length === 1,
    "native-wave.arguments",
    "native wave accounting accepts exactly one input",
    "$",
  );
  requireExactKeys(input, ["contractVersion", "resourceReceipt", "sourceReceiptSha256"], "$" );
  requireInvariant(
    input.contractVersion === BACKEND_PERFORMANCE_DIRECT_NATIVE_WAVE_ACCOUNTING_INPUT_VERSION,
    "native-wave.version",
    "native wave accounting input version is invalid",
    "$.contractVersion",
  );
  requireInvariant(
    DIGEST_PATTERN.test(input.sourceReceiptSha256 ?? ""),
    "native-wave.source",
    "source receipt digest is invalid",
    "$.sourceReceiptSha256",
  );
  const receipt = input.resourceReceipt;
  validateReceiptEnvelope(receipt, input.sourceReceiptSha256);
  requireExactKeys(receipt.installationObservations, ["closed", "opened"], "$.resourceReceipt.installationObservations");
  const installation = validateInstallation(
    receipt.installationObservations.opened,
    "$.resourceReceipt.installationObservations.opened",
  );
  validateInstallation(
    receipt.installationObservations.closed,
    "$.resourceReceipt.installationObservations.closed",
  );
  requireInvariant(
    isDeepStrictEqual(receipt.installationObservations.opened, receipt.installationObservations.closed),
    "native-wave.identity-drift",
    "installation identity changed across the resource session",
    "$.resourceReceipt.installationObservations",
  );
  const scopes = validateScopes(receipt, installation);

  // bind every measured child basename to the retained parent topology
  for (const role of RESOURCE_ROLES) {
    requireInvariant(
      scopes[role].path.startsWith(`${receipt.topology.path}/`)
        && scopes[role].path.slice(receipt.topology.path.length + 1)
          === receipt.topology.roleChildren[role],
      "native-wave.scope",
      `${role} scope differs from the retained topology child`,
      `$.resourceReceipt.measuredScopes.${role}.path`,
    );
  }
  const sessionOpened = parseClock(receipt.opened, "$.resourceReceipt.opened");
  const sessionClosed = parseClock(receipt.closed, "$.resourceReceipt.closed");
  requireInvariant(
    Array.isArray(receipt.waves) && receipt.waves.length >= 2
      && receipt.waves.length <= receipt.bounds.maxSampleCount
      && Object.keys(receipt.waves).length === receipt.waves.length,
    "native-wave.waves",
    "native wave accounting requires two to 4096 dense waves",
    "$.resourceReceipt.waves",
  );
  const waves = receipt.waves.map(
    // validate every exact retained source wave
    (wave, index) => validateWave(wave, index, receipt, scopes, installation),
  );
  requireClockOrder(sessionOpened, waves[0].opened, "$.resourceReceipt.session-open");

  // preserve cross-wave order and cumulative lifetime continuity
  for (let index = 1; index < waves.length; index += 1) {
    requireClockOrder(
      waves[index - 1].closed,
      waves[index].opened,
      `$.resourceReceipt.waves[${String(index)}].spacing`,
      receipt.bounds.maxSampleSpacingMs,
    );

    // retain every service in its exact process lifetime
    for (const role of RESOURCE_ROLES) {
      const previous = waves[index - 1].samples[role];
      const current = waves[index].samples[role];
      requireInvariant(
        isDeepStrictEqual(previous.endpoints.after.binding, current.endpoints.before.binding),
        "native-wave.identity-drift",
        `${role} lifetime changed between waves`,
        `$.resourceReceipt.waves[${String(index)}].samples.${role}.identity`,
      );
      subtractCounters(
        previous.parsed.cpuStat,
        current.parsed.cpuStat,
        CPU_STAT_FIELDS,
        `$.resourceReceipt.waves[${String(index)}].samples.${role}.parsed.cpuStat`,
      );
      subtractCounters(
        previous.parsed.memoryEvents,
        current.parsed.memoryEvents,
        MEMORY_EVENT_FIELDS,
        `$.resourceReceipt.waves[${String(index)}].samples.${role}.parsed.memoryEvents`,
      );
      requireInvariant(
        current.parsed.memoryPeakBytes >= previous.parsed.memoryPeakBytes,
        "native-wave.cumulative-regression",
        `${role} lifetime memory peak regressed`,
        `$.resourceReceipt.waves[${String(index)}].samples.${role}.parsed.memoryPeakBytes`,
      );
    }
  }
  requireClockOrder(waves.at(-1).closed, sessionClosed, "$.resourceReceipt.session-close");
  requireClockOrder(
    sessionOpened,
    sessionClosed,
    "$.resourceReceipt.session-bounds",
    receipt.bounds.maxDurationMs,
  );
  const services = {};

  // derive each service independently without peak aggregation
  for (const role of RESOURCE_ROLES) {
    const intervals = [];

    // derive every adjacent cumulative CPU interval
    for (let index = 1; index < waves.length; index += 1) {
      intervals.push({
        endObservationBracket: observationBracket(waves[index].samples[role]),
        counters: subtractCounters(
          waves[index - 1].samples[role].parsed.cpuStat,
          waves[index].samples[role].parsed.cpuStat,
          CPU_STAT_FIELDS,
          `$.services.${role}.cpu.intervals[${String(index - 1)}]`,
        ),
        fromWaveId: waves[index - 1].waveId,
        startObservationBracket: observationBracket(waves[index - 1].samples[role]),
        toWaveId: waves[index].waveId,
      });
    }
    const memorySamples = waves.map(
      // expose one current-memory sample in its coordinator wave
      (wave) => ({
        memoryCurrentBytes: wave.samples[role].parsed.memoryCurrentBytes,
        observationBracket: observationBracket(wave.samples[role]),
        waveClosed: wave.closed.utc,
        waveId: wave.waveId,
        waveOpened: wave.opened.utc,
      }),
    );
    const finalSample = waves.at(-1).samples[role];
    services[role] = {
      cpu: {
        counterUnit: "microseconds-or-event-count-as-named",
        intervalMethod: "adjacent-cumulative-cgroup-v2-cpu.stat-delta",
        intervals,
      },
      identity: scopes[role],
      memory: {
        lifetimePeak: {
          intervalPeak: false,
          peakSemantics: "individual-service-lifetime-not-additive",
          observationBracket: observationBracket(finalSample),
          valueBytes: finalSample.parsed.memoryPeakBytes,
        },
        steady: {
          definition: "ambient-memory.current-samples-bounded-by-coordinator-waves",
          sampledMaximumBytes: Math.max(...memorySamples.map(
            // select one service current sample
            (sample) => sample.memoryCurrentBytes,
          )),
          samples: memorySamples,
        },
      },
      role,
      scopeClass: role === "postgres" ? "database" : "application",
    };
  }
  const applicationWaves = waves.map(
    // sum only application current memory inside one common wave
    (wave) => ({
      memoryCurrentBytes: APPLICATION_ROLES.reduce(
        // add one nonoverlapping application scope
        (total, role) => addCounter(
          total,
          wave.samples[role].parsed.memoryCurrentBytes,
          `$.application.memory.waves.${wave.waveId}`,
        ),
        0,
      ),
      waveClosed: wave.closed.utc,
      waveId: wave.waveId,
      waveOpened: wave.opened.utc,
    }),
  );
  const hostSnapshots = waves.map(
    // project the read bracket upper bound into the existing reducer
    (wave, index) => ({
      capturedAt: canonicalHostTimestamp(
        wave.host.closed.utc,
        `$.resourceReceipt.waves[${String(index)}].host.closed.utc`,
      ),
      meminfo: wave.host.meminfo,
      monotonicMilliseconds: wave.host.closed.monotonicMs,
      procStat: wave.host.procStat,
    }),
  );
  const hostAccounting = evaluateBackendPerformanceDirectHostAccounting({
    clockId: `resource-session-host-close:${receipt.sessionId}`,
    contractVersion: BACKEND_PERFORMANCE_DIRECT_HOST_ACCOUNTING_INPUT_VERSION,
    snapshots: hostSnapshots,
  });
  return deepFreeze({
    application: {
      memory: {
        lifetimePeak: {
          componentPeaksSummed: false,
          reason: "no exclusive application parent interval peak was captured",
          supported: false,
          valueBytes: null,
        },
        steady: {
          aggregateMethod: "sum-api-web-worker-memory.current-within-each-bounded-wave",
          roles: [...APPLICATION_ROLES],
          sampledMaximumBytes: Math.max(...applicationWaves.map(
            // select one same-wave application current sum
            (wave) => wave.memoryCurrentBytes,
          )),
          waves: applicationWaves,
        },
      },
    },
    authority: {
      collectionAuthority: "collector-asserted-physical-linux-read-only-ambient-preflight",
      evidenceClass: "ambient-preflight-only",
      nativeEligible: false,
      promotable: false,
      readOnly: true,
      trafficGenerated: false,
    },
    contractVersion: BACKEND_PERFORMANCE_DIRECT_NATIVE_WAVE_ACCOUNTING_VERSION,
    gaps: {
      canonicalSource: "source bytes were not supplied to this offline kernel",
      intervalPeak: "no reset or private exclusive parent memory peak spans a workload interval",
      workload: "receipt has no workload request result or denominator binding",
    },
    host: {
      accounting: hostAccounting,
      accountingClockSemantics: "read-bracket-upper-bound-projection-not-counter-read-instants",
      captureClocks: waves.map(
        // retain the exact original sub-millisecond source clock brackets
        (wave) => ({
          closed: { monotonicMs: wave.host.closed.monotonicMs, utc: wave.host.closed.utc },
          opened: { monotonicMs: wave.host.opened.monotonicMs, utc: wave.host.opened.utc },
          reducerCapturedAt: canonicalHostTimestamp(wave.host.closed.utc, "$.host.captureClocks"),
          waveId: wave.waveId,
        }),
      ),
    },
    identity: {
      collectorBindings: { ...receipt.collectorBindings },
      resourceReceiptSha256: receiptSha256(receipt),
      resourceReceiptSha256Semantics: "canonicalized-resource-receipt-object",
      sessionId: receipt.sessionId,
      sourceReceiptSha256: input.sourceReceiptSha256,
      sourceReceiptSha256Semantics: "collector-bound-exact-source-file-not-reloaded",
    },
    metadataKind: "performance-direct-native-wave-accounting-offline-noncanonical",
    services,
  });
}
