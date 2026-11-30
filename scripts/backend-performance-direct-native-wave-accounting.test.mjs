import assert from "node:assert/strict";
import test from "node:test";

import {
  BACKEND_PERFORMANCE_DIRECT_NATIVE_WAVE_ACCOUNTING_INPUT_VERSION,
  evaluateBackendPerformanceDirectNativeWaveAccounting,
} from "./backend-performance-direct-native-wave-accounting.mjs";
import { receiptSha256 } from "./backend-performance-receipts.mjs";

const SOURCE_SHA256 = "a".repeat(64);
const ROLES = ["api", "web", "worker", "postgres"];
const ALL_ROLES = [...ROLES, "cloudflared"];
const IDS = Object.freeze({
  api: "1".repeat(64),
  cloudflared: "5".repeat(64),
  postgres: "4".repeat(64),
  web: "2".repeat(64),
  worker: "3".repeat(64),
});
const NAMES = Object.freeze({
  api: "weather-api-1",
  cloudflared: "weather-cloudflared-1",
  postgres: "weather-postgres-1",
  web: "weather-web-1",
  worker: "weather-worker-1",
});
const LIMITS = Object.freeze({
  api: [268_435_456, 536_870_912, 500_000_000, 96],
  cloudflared: [134_217_728, 268_435_456, 250_000_000, 64],
  postgres: [536_870_912, 1_073_741_824, 1_000_000_000, 128],
  web: [402_653_184, 805_306_368, 250_000_000, 64],
  worker: [268_435_456, 536_870_912, 500_000_000, 96],
});

// build one exact UTC clock
function clock(monotonicMs, micros = 0) {
  return {
    monotonicMs,
    utc: `2026-11-27T21:28:02.${String(monotonicMs * 1_000 + micros).padStart(6, "0")}+00:00`,
  };
}

// build one stable source-owned container identity
function container(role) {
  const [memory, memorySwap, nanoCpus, pids] = LIMITS[role];
  return {
    cgroup: `0::/docker.slice/docker-workload.slice/docker-${IDS[role]}.scope`,
    health: "healthy",
    id: IDS[role],
    imageArchitecture: "arm64",
    imageConfigId: `sha256:${IDS[role]}`,
    imageOs: "linux",
    limits: {
      CpuPeriod: 0,
      CpuQuota: 0,
      Memory: memory,
      MemorySwap: memorySwap,
      NanoCpus: nanoCpus,
      PidsLimit: pids,
    },
    name: NAMES[role],
    pid: 100 + ALL_ROLES.indexOf(role),
    processStartTicks: String(1_000 + ALL_ROLES.indexOf(role)),
    repoDigest: role === "api" || role === "worker"
      ? `example/server@sha256:${IDS.api}`
      : `example/${role}@sha256:${IDS[role]}`,
    revisionLabel: null,
    running: true,
    startedAt: "2026-11-20T19:47:13.000000000Z",
  };
}

// build one exact installation observation
function installation() {
  return {
    containers: Object.fromEntries(ALL_ROLES.map(
      // retain every installed role
      (role) => [role, container(role)],
    )),
    host: {
      architecture: "aarch64",
      bootId: "00000000-0000-0000-0000-000000000000",
      cgroupVersion: "2",
      dockerVersion: "28.0.0",
      hostname: "blueberry",
      kernel: "6.12.0",
      machineIdSha256: "b".repeat(64),
    },
    release: {
      environmentSha256: "c".repeat(64),
      images: {
        CLOUDFLARED_IMAGE: container("cloudflared").repoDigest,
        POSTGRES_IMAGE: container("postgres").repoDigest,
        WEATHER_CONTROL_PLANE_SHA256: "d".repeat(64),
        WEATHER_CONTROL_PLANE_VERSION: "v1",
        WEATHER_RELEASE: "2026.11.20-1",
        WEATHER_SERVER_IMAGE: container("api").repoDigest,
        WEATHER_WEB_IMAGE: container("web").repoDigest,
      },
      release: "2026.11.20-1",
      schemaRelease: "2026.11.20-1",
    },
  };
}

// build one retained cgroup directory identity
function directory(role) {
  return {
    device: "25",
    inode: String(6_000 + ALL_ROLES.indexOf(role)),
    mode: "0o755",
    mountDevice: "25",
  };
}

// build one exact measured scope
function scope(role) {
  const value = container(role);
  return {
    cgroupMembership: value.cgroup,
    directory: directory(role),
    path: `/sys/fs/cgroup/${value.cgroup.slice(4)}`,
    peakSemantics: "individual-service-lifetime-not-additive",
    pid: value.pid,
    processStartTicks: value.processStartTicks,
    scopeClass: role === "postgres" ? "database" : "application",
  };
}

// format one exact cpu.stat file
function cpuStat(base) {
  return [
    ["usage_usec", base + 30],
    ["user_usec", base + 20],
    ["system_usec", 10],
    ["nice_usec", 0],
    ["nr_periods", base + 4],
    ["nr_throttled", base + 2],
    ["throttled_usec", base + 5],
    ["nr_bursts", 0],
    ["burst_usec", 0],
  ];
}

// format one exact memory.events file
function memoryEvents(base) {
  return [
    ["low", 0],
    ["high", 0],
    ["max", base],
    ["oom", 0],
    ["oom_kill", 0],
    ["oom_group_kill", 0],
  ];
}

// build one raw and parsed service sample
function sample(role, waveIndex, openedMs) {
  const limits = container(role).limits;
  const cpu = cpuStat(waveIndex * 100 + ROLES.indexOf(role) * 10);
  const events = memoryEvents(waveIndex);
  const current = 100_000 + ROLES.indexOf(role) * 10_000 + waveIndex * 1_000;
  const peak = 150_000 + ROLES.indexOf(role) * 10_000 + waveIndex * 1_000;
  const quota = Math.floor(limits.NanoCpus * 100_000 / 1_000_000_000);
  const binding = {
    cgroupMembership: container(role).cgroup,
    directory: directory(role),
    pid: container(role).pid,
    processStartTicks: container(role).processStartTicks,
  };
  return {
    closed: clock(openedMs + 1, 300),
    identity: {
      after: { binding: structuredClone(binding), observedAt: clock(openedMs + 1, 600) },
      before: { binding: structuredClone(binding), observedAt: clock(openedMs, 100) },
    },
    opened: clock(openedMs, 200),
    parsed: {
      cpuMax: { periodUsec: 100_000, quotaUsec: quota },
      cpuStat: Object.fromEntries(cpu),
      memoryCurrentBytes: current,
      memoryEvents: Object.fromEntries(events),
      memoryMaxBytes: limits.Memory,
      memoryPeakBytes: peak,
      memorySwapMaxBytes: limits.MemorySwap - limits.Memory,
      pidsCurrent: 10,
      pidsMax: limits.PidsLimit,
    },
    raw: {
      "cpu.max": `${String(quota)} 100000`,
      "cpu.stat": cpu.map(([name, value]) => `${name} ${String(value)}`).join("\n"),
      "memory.current": String(current),
      "memory.events": events.map(([name, value]) => `${name} ${String(value)}`).join("\n"),
      "memory.max": String(limits.Memory),
      "memory.peak": String(peak),
      "memory.swap.max": String(limits.MemorySwap - limits.Memory),
      "pids.current": "10",
      "pids.max": String(limits.PidsLimit),
    },
  };
}

// build one host proc stat snapshot
function procStat(index) {
  const base = 100 + index * 10;
  return `cpu  ${String(base)} 0 ${String(base)} ${String(base)} 0 0 0 0 0 0\n`
    + "intr 1\nctxt 1\nbtime 1\nprocesses 1\nprocs_running 1\nprocs_blocked 0\n";
}

// build one complete coordinator wave
function wave(index) {
  const start = 10 + index * 100;
  const samples = {};

  // preserve fixed collector role order
  for (let roleIndex = 0; roleIndex < ROLES.length; roleIndex += 1) {
    samples[ROLES[roleIndex]] = sample(ROLES[roleIndex], index, start + roleIndex * 2);
  }
  return {
    closed: clock(start + 10, 900),
    host: {
      closed: clock(start + 10, 600),
      meminfo: "MemTotal: 1000000 kB\nMemFree: 400000 kB\nMemAvailable: 500000 kB\nSwapTotal: 1000 kB\nSwapFree: 1000 kB\n",
      opened: clock(start + 9, 800),
      procStat: procStat(index),
    },
    opened: clock(start, 0),
    samples,
    waveId: `ambient-preflight:${SOURCE_SHA256.slice(0, 16)}:wave-${String(index + 1).padStart(4, "0")}`,
  };
}

// build one exact physical v1 receipt fixture
function resourceReceipt() {
  const openedInstallation = installation();
  const roleChildren = Object.fromEntries(ALL_ROLES.map(
    // derive one topology child name
    (role) => [role, `docker-${IDS[role]}.scope`],
  ));
  return {
    authority: {
      captureKind: "physical-linux-read-only-ambient-preflight",
      nativeEligible: false,
      physicalCapture: true,
      promotable: false,
      readOnly: true,
      workloadTrafficGenerated: false,
    },
    bounds: {
      maxDurationMs: 3_600_000,
      maxSampleCount: 4_096,
      maxSampleSpacingMs: 60_000,
      maxWaveMs: 5_000,
    },
    cgroupMount: {
      device: "25",
      inode: "1",
      mountLineSha256: "d".repeat(64),
      path: "/sys/fs/cgroup",
    },
    closed: clock(300, 0),
    collectorBindings: {
      liveObservationHelperSha256: "e".repeat(64),
      resourceWaveCollectorSha256: "f".repeat(64),
    },
    contractVersion: "weather-backend-service-resource-waves/v1",
    installationObservations: {
      closed: structuredClone(openedInstallation),
      opened: openedInstallation,
    },
    limitations: [
      "ambient preflight only; no workload denominator or result digest",
      "service lifetime peaks are independent and are never summed",
      "shared parent is not an exclusive application aggregate",
      "no cgroup peak counter was reset",
    ],
    measuredScopes: Object.fromEntries(ROLES.map(
      // retain every measured role
      (role) => [role, scope(role)],
    )),
    opened: clock(0, 0),
    sessionId: `ambient-preflight:${SOURCE_SHA256.slice(0, 16)}`,
    sourceBinding: {
      fileIdentity: {
        changedNanoseconds: "1",
        device: "8",
        inode: "9",
        linkCount: 1,
        mode: "0o600",
        modifiedNanoseconds: "1",
        ownerUserId: "1000",
        sizeBytes: 1_000,
      },
      kind: "exact-private-live-observation-file",
      sha256: SOURCE_SHA256,
    },
    topology: {
      applicationAggregatePeakSupported: false,
      applicationRoles: ["api", "web", "worker"],
      databaseRole: "postgres",
      directory: { device: "25", inode: "2" },
      excludedSiblingRoles: ["cloudflared"],
      limitation: "shared parent includes PostgreSQL and cloudflared; service peaks are distinct lifetimes and are never summed",
      parentExclusiveToApplication: false,
      path: "/sys/fs/cgroup/docker.slice/docker-workload.slice",
      roleChildren,
      scopeChildren: Object.values(roleChildren).sort(),
    },
    waves: [wave(0), wave(1), wave(2)],
    workload: null,
  };
}

// build one accounting input
function input() {
  return {
    contractVersion: BACKEND_PERFORMANCE_DIRECT_NATIVE_WAVE_ACCOUNTING_INPUT_VERSION,
    resourceReceipt: resourceReceipt(),
    sourceReceiptSha256: SOURCE_SHA256,
  };
}

test("derives exact numeric service app and host ambient accounting without peak promotion", () => {
  const value = input();
  const result = evaluateBackendPerformanceDirectNativeWaveAccounting(value);

  assert.equal(result.identity.resourceReceiptSha256, receiptSha256(value.resourceReceipt));
  assert.equal(result.identity.sourceReceiptSha256, SOURCE_SHA256);
  assert.equal(result.authority.nativeEligible, false);
  assert.equal(result.authority.promotable, false);
  assert.equal(result.services.api.cpu.intervals.length, 2);
  assert.deepEqual(result.services.api.cpu.intervals[0].startObservationBracket, {
    opened: wave(0).samples.api.opened,
    closed: wave(0).samples.api.closed,
  });
  assert.deepEqual(result.services.api.cpu.intervals[0].endObservationBracket, {
    opened: wave(1).samples.api.opened,
    closed: wave(1).samples.api.closed,
  });
  assert.deepEqual(result.services.api.cpu.intervals[0].counters, {
    burst_usec: 0,
    nice_usec: 0,
    nr_bursts: 0,
    nr_periods: 100,
    nr_throttled: 100,
    system_usec: 0,
    throttled_usec: 100,
    usage_usec: 100,
    user_usec: 100,
  });
  assert.equal(result.services.api.memory.steady.sampledMaximumBytes, 102_000);
  assert.equal(result.services.api.memory.lifetimePeak.intervalPeak, false);
  assert.equal(result.services.api.memory.lifetimePeak.valueBytes, 152_000);
  assert.deepEqual(result.services.api.memory.lifetimePeak.observationBracket, {
    opened: wave(2).samples.api.opened,
    closed: wave(2).samples.api.closed,
  });
  assert.deepEqual(result.application.memory.steady.waves.map(
    // retain every exact same-wave application sum
    (item) => item.memoryCurrentBytes,
  ), [330_000, 333_000, 336_000]);
  assert.equal(result.application.memory.steady.sampledMaximumBytes, 336_000);
  assert.equal(result.application.memory.lifetimePeak.componentPeaksSummed, false);
  assert.equal(result.application.memory.lifetimePeak.valueBytes, null);
  assert.equal(result.host.accounting.cpu.intervals.length, 2);
  assert.equal(
    result.host.accountingClockSemantics,
    "read-bracket-upper-bound-projection-not-counter-read-instants",
  );
  assert.equal(result.host.captureClocks[0].closed.utc, wave(0).host.closed.utc);
  assert.equal(result.gaps.workload.includes("no workload"), true);
  assert.equal(Object.isFrozen(result.services.api.cpu.intervals[0].counters), true);

  // require every derived measurement leaf to remain numeric
  for (const role of ROLES) {
    assert.equal(typeof result.services[role].memory.steady.sampledMaximumBytes, "number");
    assert.equal(typeof result.services[role].memory.lifetimePeak.valueBytes, "number");

    // inspect every interval counter
    for (const interval of result.services[role].cpu.intervals) {
      assert.equal(Object.values(interval.counters).every(Number.isSafeInteger), true);
    }
  }
});

test("rejects raw parsed and source ceiling drift", () => {
  const rawDrift = input();
  rawDrift.resourceReceipt.waves[1].samples.api.raw["memory.current"] = "999";
  assert.throws(
    () => evaluateBackendPerformanceDirectNativeWaveAccounting(rawDrift),
    (error) => error?.code === "native-wave.parsed-drift"
      && error?.path.endsWith("samples.api.parsed"),
  );

  const parsedDrift = input();
  parsedDrift.resourceReceipt.waves[1].samples.web.parsed.cpuStat.usage_usec += 1;
  assert.throws(
    () => evaluateBackendPerformanceDirectNativeWaveAccounting(parsedDrift),
    (error) => error?.code === "native-wave.parsed-drift",
  );

  const ceilingDrift = input();
  ceilingDrift.resourceReceipt.waves[0].samples.worker.raw["memory.max"] = "1";
  ceilingDrift.resourceReceipt.waves[0].samples.worker.parsed.memoryMaxBytes = 1;
  assert.throws(
    () => evaluateBackendPerformanceDirectNativeWaveAccounting(ceilingDrift),
    (error) => error?.code === "native-wave.ceiling-drift",
  );
});

test("rejects missing scopes identity drift and session drift", () => {
  const missingScope = input();
  delete missingScope.resourceReceipt.measuredScopes.worker;
  assert.throws(
    () => evaluateBackendPerformanceDirectNativeWaveAccounting(missingScope),
    (error) => error?.code === "native-wave.schema"
      && error?.path === "$.resourceReceipt.measuredScopes",
  );

  const identityDrift = input();
  identityDrift.resourceReceipt.waves[1].samples.postgres.identity.after.binding.pid += 1;
  assert.throws(
    () => evaluateBackendPerformanceDirectNativeWaveAccounting(identityDrift),
    (error) => error?.code === "native-wave.identity-drift",
  );

  const sessionDrift = input();
  sessionDrift.resourceReceipt.sessionId = "ambient-preflight:wrong";
  assert.throws(
    () => evaluateBackendPerformanceDirectNativeWaveAccounting(sessionDrift),
    (error) => error?.code === "native-wave.session",
  );
});

test("rejects source ordering and cumulative regressions", () => {
  const badCalendar = input();
  badCalendar.resourceReceipt.opened.utc = "2026-02-30T00:00:00Z";
  assert.throws(
    () => evaluateBackendPerformanceDirectNativeWaveAccounting(badCalendar),
    (error) => error?.code === "native-wave.clock",
  );
  const orderDrift = input();
  orderDrift.resourceReceipt.waves[1].samples.web.identity.before.observedAt.monotonicMs = 1;
  assert.throws(
    () => evaluateBackendPerformanceDirectNativeWaveAccounting(orderDrift),
    (error) => error?.code === "native-wave.order",
  );

  const cumulativeDrift = input();
  const regressed = cumulativeDrift.resourceReceipt.waves[0].samples.api.parsed.cpuStat.usage_usec - 1;
  cumulativeDrift.resourceReceipt.waves[1].samples.api.parsed.cpuStat.usage_usec = regressed;
  cumulativeDrift.resourceReceipt.waves[1].samples.api.raw["cpu.stat"] =
    cumulativeDrift.resourceReceipt.waves[1].samples.api.raw["cpu.stat"].replace(
      /^usage_usec [0-9]+/u,
      `usage_usec ${String(regressed)}`,
    );
  assert.throws(
    () => evaluateBackendPerformanceDirectNativeWaveAccounting(cumulativeDrift),
    (error) => error?.code === "native-wave.cumulative-regression"
      && error?.path.endsWith("cpuStat.usage_usec"),
  );
});
