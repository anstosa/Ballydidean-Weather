import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { createInterface } from "node:readline";
import { setTimeout as delay } from "node:timers/promises";
import { createHash } from "node:crypto";
import { mkdtemp, rm, writeFile, chmod } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { PassThrough, Writable } from "node:stream";

import {
  buildBackendPerformanceDirectNativeColdTunnelArguments,
  createJsonLineTransport,
  runBackendPerformanceDirectNativeColdClient,
} from "./backend-performance-direct-native-cold-client.mjs";
import {
  BACKEND_PERFORMANCE_DIRECT_EXCLUSIVE_PRESTART_PROOF_VERSION,
} from "./backend-performance-direct-native-http-client.mjs";
import { buildBackendPerformanceFunctionalSchedule } from
  "./backend-performance-functional-schedule.mjs";
import { canonicalReceiptBytes, receiptSha256 } from
  "./backend-performance-receipts.mjs";

// select one exact source attempt from one stratum
function attemptFor(stratum) {
  return buildBackendPerformanceFunctionalSchedule().runSlots.flatMap(
    // retain run-slot order
    (runSlot) => runSlot.groups.flatMap(
      // retain group order
      (group) => group.attempts,
    ),
  ).find(
    // select the first exact stratum member
    (attempt) => attempt.stratum === stratum,
  );
}

// select one exact operation from one stratum
function attemptForOperation(stratum, operationId) {
  return buildBackendPerformanceFunctionalSchedule().runSlots.flatMap(
    // retain run-slot order
    (runSlot) => runSlot.groups.flatMap(
      // retain group order
      (group) => group.attempts,
    ),
  ).find(
    // select the exact source operation and stratum
    (attempt) => attempt.stratum === stratum && attempt.operationId === operationId,
  );
}

// build one sanitized actual-shape D-loop proof
function coldProof(fixtureId) {
  const root = `/var/lib/weather-native-benchmark/${fixtureId}`;
  const volumeNames = Array.from(
    { length: 5 },
    // retain the exact five-slot namespace
    (_unused, index) => `weather-native-benchmark-${fixtureId}-slot-${String(index + 1).padStart(2, "0")}`,
  );
  return {
    completedAt: "2026-11-27T00:00:00.000Z",
    contractVersion: "weather-page-d-loop-cold-proof/v1",
    inner: {
      completedAt: "2026-11-26T23:59:59.000Z",
      completedFiles: 1_502,
      fadviseCompleted: true,
      fallbackUsed: false,
      mincoreCompleted: true,
      startedAt: "2026-11-26T23:59:58.000Z",
      totalPages: 3_308_765,
      totalResidentAfter: 0,
    },
    outer: {
      backingFileBytes: 19_864_223_744,
      completedAt: "2026-11-27T00:00:00.000Z",
      completedFiles: 1,
      fadviseCompleted: true,
      fallbackUsed: false,
      mincoreCompleted: true,
      startedAt: "2026-11-26T23:59:59.000Z",
      totalPages: 4_849_664,
      totalResidentAfter: 0,
    },
    startedAt: "2026-11-26T23:59:58.000Z",
    storageIdentity: {
      backingFile: `${root}/fixture.ext4`,
      backingFileBytes: 19_864_223_744,
      loopDevice: "/dev/loop1",
      loopUuid: "e2386e28-d95b-40b5-978f-59d5161a1db3",
      mount: `${root}/mnt`,
      mountSource: "/dev/loop1",
      volumeNames,
    },
    target: {
      fileCount: 1_502,
      inventoryAfterSha256: "e".repeat(64),
      inventoryBeforeSha256: "e".repeat(64),
      pgdataRoot: `${root}/mnt/docker-volumes/${volumeNames[0]}`,
      postmasterPidAbsent: true,
      totalBytes: 13_552_629_161,
      volumeName: volumeNames[0],
    },
    volumes: volumeNames.map(
      // retain one detached record per exact slot
      (name) => ({ name, runningAttachments: [] }),
    ),
  };
}

// encode one exact proof byte sequence
function proofBytes(proof) {
  return canonicalReceiptBytes(proof);
}

// create one exact initial protocol packet
function startPacket(knownHostsFile, attemptId, fixtureId = "rust-rewrite-0123456789abcdef") {
  const bytes = proofBytes(coldProof(fixtureId));
  return {
    attemptId,
    coldProofBase64: bytes.toString("base64"),
    coldProofSha256: createHash("sha256").update(bytes).digest("hex"),
    fixtureId,
    knownHostsFile,
    sourceReceiptSha256: "a".repeat(64),
    type: "start",
  };
}

// create one exact non-database initial protocol packet
function exclusiveStartPacket(
  knownHostsFile,
  attempt,
  fixtureId = "rust-rewrite-0123456789abcdef",
) {
  return {
    attemptId: attempt.attemptId,
    fixtureId,
    knownHostsFile,
    preparationKind: attempt.stratum,
    sourceReceiptSha256: "a".repeat(64),
    type: "start",
  };
}

// create one exact exclusive prestart proof
function prestartProof(
  attempt,
  fixtureId = "rust-rewrite-0123456789abcdef",
  overrides = {},
) {
  return {
    attemptId: attempt.attemptId,
    cleanupIdentitySha256: "b".repeat(64),
    completedAt: "2026-11-27T00:00:00.000Z",
    contractVersion: BACKEND_PERFORMANCE_DIRECT_EXCLUSIVE_PRESTART_PROOF_VERSION,
    fixtureId,
    openingPacketSha256: "1".repeat(64),
    processIdentitySha256: "f".repeat(64),
    profile: "api-web",
    rawStartSha256: "2".repeat(64),
    readyPacketSha256: "3".repeat(64),
    sliceRecordSha256: "4".repeat(64),
    sourceBindingSha256: "5".repeat(64),
    sourceReceiptSha256: "a".repeat(64),
    stratum: attempt.stratum,
    webOrdinaryPagePrefetched: false,
    webProductionMountsUsed: false,
    webReadinessPaths: ["/api/v1/health"],
    ...overrides,
  };
}

// create one reviewed prepared packet
function preparedPacket(
  attemptId,
  fixtureId = "rust-rewrite-0123456789abcdef",
  port = 3_001,
) {
  return {
    api: {
      bridgeIpv4: "172.20.0.3",
      cleanupIdentitySha256: "b".repeat(64),
      endpointIdSha256: "c".repeat(64),
      networkIdSha256: "d".repeat(64),
      port,
      processIdentitySha256: "f".repeat(64),
      readyAt: "2026-11-27T00:00:02.000Z",
      startedAt: "2026-11-27T00:00:01.000Z",
    },
    attemptId,
    fixtureId,
    sourceReceiptSha256: "a".repeat(64),
    type: "prepared",
  };
}

// create one reviewed non-database prepared packet
function exclusivePreparedPacket(
  attempt,
  fixtureId = "rust-rewrite-0123456789abcdef",
  overrides = {},
) {
  return {
    ...preparedPacket(attempt.attemptId, fixtureId, 3_000),
    prestartProof: prestartProof(attempt, fixtureId, overrides),
  };
}

// create one exact cleanup acknowledgement
function cleanedPacket(attemptId, fixtureId = "rust-rewrite-0123456789abcdef") {
  return {
    attemptId,
    cleanupIdentitySha256: "b".repeat(64),
    fixtureId,
    stoppedAt: "2026-11-27T00:00:03.000Z",
    type: "cleaned",
  };
}

// create one deterministic in-memory packet transport
function transport(packets) {
  const readTimeouts = [];
  const writes = [];
  return {
    packets: [...packets],
    readTimeouts,
    writes,
    // read one queued controller packet
    async readLine(timeoutMs) {
      readTimeouts.push(timeoutMs);
      return this.packets.shift() ?? null;
    },
    // retain one client packet
    async writeLine(packet) {
      writes.push(packet);
    },
  };
}

// create one private pinned known-hosts file
async function knownHostsFixture() {
  const directory = await mkdtemp(join(tmpdir(), "weather-native-cold-client-"));
  const path = join(directory, "known_hosts");
  await writeFile(path, "192.168.11.94 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestOnly\n");
  await chmod(path, 0o600);
  return { directory, path };
}

test("runs one exact db-os-cold request through the reviewed protocol", async () => {
  const fixture = await knownHostsFixture();
  try {
    const attempt = attemptForOperation("db-os-cold", "api.current");
    const lineTransport = transport([
      startPacket(fixture.path, attempt.attemptId),
      preparedPacket(attempt.attemptId),
      cleanedPacket(attempt.attemptId),
    ]);
    const tunnels = [];
    let fetches = 0;
    const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
      async closeTunnel(child) {
        child.closed = true;
      },
      async fetch(url) {
        fetches += 1;
        assert.equal(String(url).startsWith("http://127.0.0.1:13001/"), true);
        return new Response('{"ok":true}', {
          headers: { "content-type": "application/json" },
          status: 200,
        });
      },
      monotonicMilliseconds: () => 1_000,
      spawnTunnel(knownHostsFile, bridgeIpv4, remotePort) {
        const child = { bridgeIpv4, closed: false, knownHostsFile, remotePort };
        tunnels.push(child);
        return child;
      },
      async waitTunnel() {},
    });

    assert.equal(terminal.type, "terminal");
    assert.deepEqual(Object.keys(terminal).sort(), [
      "attemptId",
      "cleanup",
      "coldProofSha256",
      "contractVersion",
      "controllerEvidence",
      "result",
      "type",
    ]);
    assert.equal(terminal.result.status, "complete");
    assert.equal(terminal.result.nativeEligibility, "requires-external-proof-adjudication");
    assert.equal(terminal.result.operationReceipts[0].nativeEligible, false);
    assert.deepEqual(terminal.cleanup, { code: null, message: null, status: "complete" });
    assert.equal(terminal.coldProofSha256, receiptSha256(coldProof(
      "rust-rewrite-0123456789abcdef",
    )));
    assert.deepEqual(terminal.controllerEvidence, {
      cleanedPacketSha256: receiptSha256(cleanedPacket(attempt.attemptId)),
      endpointIdSha256: "c".repeat(64),
      knownHostsSha256: createHash("sha256").update(
        "192.168.11.94 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestOnly\n",
      ).digest("hex"),
      networkIdSha256: "d".repeat(64),
      preparedPacketSha256: receiptSha256(preparedPacket(attempt.attemptId)),
      remotePort: 3_001,
    });
    assert.equal(fetches, 1);
    assert.equal(tunnels.length, 1);
    assert.equal(tunnels[0].bridgeIpv4, "172.20.0.3");
    assert.equal(tunnels[0].knownHostsFile, fixture.path);
    assert.equal(tunnels[0].remotePort, 3_001);
    assert.equal(tunnels[0].closed, true);
    assert.deepEqual(lineTransport.writes.map(
      // retain protocol state order
      (packet) => packet.type,
    ), ["prepare", "cleanup", "terminal"]);
    assert.equal(lineTransport.writes[0].attemptId, attempt.attemptId);
    assert.equal(lineTransport.writes[1].cleanupIdentitySha256, "b".repeat(64));
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("runs both exclusive non-database cold paths through the reviewed protocol", async () => {
  const fixture = await knownHostsFixture();
  try {
    const cases = [
      [attemptFor("application-cache-cold"), "application/json", '{"ok":true}'],
      [attemptFor("process-pool-cold"), "text/html", "<!doctype html><html></html>"],
    ];
    // exercise one actual transport tunnel and fetch adapter path per source stratum
    for (const [attempt, contentType, body] of cases) {
      const prepared = exclusivePreparedPacket(attempt);
      const lineTransport = transport([
        exclusiveStartPacket(fixture.path, attempt),
        prepared,
        cleanedPacket(attempt.attemptId),
      ]);
      const tunnels = [];
      let fetches = 0;
      const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
        async closeTunnel(child) {
          child.closed = true;
        },
        async fetch(url) {
          fetches += 1;
          assert.equal(String(url).startsWith("http://127.0.0.1:13001/"), true);
          return new Response(body, {
            headers: { "content-type": contentType },
            status: 200,
          });
        },
        monotonicMilliseconds: () => 1_000,
        spawnTunnel(knownHostsFile, bridgeIpv4, remotePort) {
          const child = { bridgeIpv4, closed: false, knownHostsFile, remotePort };
          tunnels.push(child);
          return child;
        },
        async waitTunnel() {},
      });

      assert.equal(terminal.result.status, "complete");
      assert.equal(terminal.coldProofSha256, null);
      assert.equal(terminal.preparationKind, attempt.stratum);
      assert.equal(terminal.prestartProofSha256, receiptSha256(prepared.prestartProof));
      assert.equal(
        terminal.controllerEvidence.prestartProofSha256,
        receiptSha256(prepared.prestartProof),
      );
      assert.equal(
        terminal.result.preparationEvidence[0].sourceProofSha256,
        receiptSha256(prepared.prestartProof),
      );
      assert.equal(fetches, 1);
      assert.equal(tunnels.length, 1);
      assert.equal(tunnels[0].remotePort, 3_000);
      assert.equal(tunnels[0].closed, true);
      assert.deepEqual(lineTransport.writes.map(
        // retain the exact preparation cleanup terminal protocol order
        (packet) => packet.type,
      ), ["prepare", "cleanup", "terminal"]);
    }
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("rejects mismatched non-database mode before preparation or fetch", async () => {
  const fixture = await knownHostsFixture();
  try {
    const attempt = attemptFor("process-pool-cold");
    const start = exclusiveStartPacket(fixture.path, attempt);
    start.preparationKind = "application-cache-cold";
    const lineTransport = transport([start]);
    let fetches = 0;

    await assert.rejects(
      runBackendPerformanceDirectNativeColdClient(lineTransport, {
        async fetch() {
          fetches += 1;
          return new Response("unused");
        },
      }),
      { code: "native-cold-client.attempt" },
    );
    assert.equal(fetches, 0);
    assert.deepEqual(lineTransport.writes, []);
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("rejects malformed prestart proof before fetch and retains cleanup", async () => {
  const fixture = await knownHostsFixture();
  try {
    const attempt = attemptFor("application-cache-cold");
    const lineTransport = transport([
      exclusiveStartPacket(fixture.path, attempt),
      exclusivePreparedPacket(attempt, "rust-rewrite-0123456789abcdef", {
        webProductionMountsUsed: true,
      }),
      cleanedPacket(attempt.attemptId),
    ]);
    let fetches = 0;
    const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
      async closeTunnel() {},
      async fetch() {
        fetches += 1;
        return new Response("unused");
      },
      monotonicMilliseconds: () => 1_000,
      spawnTunnel() {
        assert.fail("must not open a tunnel for malformed prestart proof");
      },
    });

    assert.equal(terminal.result.status, "stopped");
    assert.equal(terminal.result.attempts[0].errorCategory, "process");
    assert.equal(terminal.cleanup.status, "complete");
    assert.equal(terminal.prestartProofSha256, null);
    assert.equal(Object.hasOwn(terminal.controllerEvidence, "prestartProofSha256"), false);
    assert.equal(fetches, 0);
    assert.deepEqual(lineTransport.writes.map(
      // retain cleanup before the stopped terminal packet
      (packet) => packet.type,
    ), ["prepare", "cleanup", "terminal"]);
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("constructs only the fixed strict-host-key no-command tunnel", () => {
  const apiArguments = buildBackendPerformanceDirectNativeColdTunnelArguments(
    "/tmp/pinned-known-hosts",
    "172.20.0.3",
  );

  assert.deepEqual(apiArguments, [
    "-N",
    "-T",
    "-o", "BatchMode=yes",
    "-o", "ExitOnForwardFailure=yes",
    "-o", "IdentitiesOnly=yes",
    "-o", "StrictHostKeyChecking=yes",
    "-o", "UserKnownHostsFile=/tmp/pinned-known-hosts",
    "-L", "127.0.0.1:13001:172.20.0.3:3001",
    "admin@192.168.11.94",
  ]);
  const webArguments = buildBackendPerformanceDirectNativeColdTunnelArguments(
    "/tmp/pinned-known-hosts",
    "172.20.0.4",
    3_000,
  );
  assert.equal(webArguments.at(-2), "127.0.0.1:13001:172.20.0.4:3000");
  assert.throws(
    () => buildBackendPerformanceDirectNativeColdTunnelArguments(
      "/tmp/pinned-known-hosts",
      "172.20.0.4",
      3_002,
    ),
    { code: "native-cold-client.tunnel" },
  );
});

test("requires immutable page edge and API service port profiles", async () => {
  const fixture = await knownHostsFixture();
  try {
    const cases = [
      [attemptForOperation("db-os-cold", "page.home"), 3_001],
      [attemptForOperation("db-os-cold", "edge.viewer-context"), 3_001],
      [attemptForOperation("db-os-cold", "api.current"), 3_000],
    ];
    // reject each cross-profile port before opening SSH
    for (const [attempt, port] of cases) {
      const lineTransport = transport([
        startPacket(fixture.path, attempt.attemptId),
        preparedPacket(attempt.attemptId, "rust-rewrite-0123456789abcdef", port),
      ]);
      let tunnels = 0;
      const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
        monotonicMilliseconds: () => 1_000,
        spawnTunnel() {
          tunnels += 1;
          return {};
        },
      });

      assert.equal(terminal.result.status, "stopped");
      assert.equal(terminal.result.attempts[0].errorCategory, "process");
      assert.equal(tunnels, 0);
    }
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("permits reviewed page and edge profiles only on fixed web port 3000", async () => {
  const fixture = await knownHostsFixture();
  try {
    const operations = ["page.home", "edge.viewer-context"];
    // exercise both immutable web operation categories
    for (const operationId of operations) {
      const attempt = attemptForOperation("db-os-cold", operationId);
      const lineTransport = transport([
        startPacket(fixture.path, attempt.attemptId),
        preparedPacket(attempt.attemptId, "rust-rewrite-0123456789abcdef", 3_000),
        cleanedPacket(attempt.attemptId),
      ]);
      const ports = [];
      const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
        async closeTunnel() {},
        async fetch() {
          // return the exact response family expected by the operation category
          if (operationId.startsWith("page.")) {
            return new Response("<!doctype html><html></html>", {
              headers: { "content-type": "text/html" },
              status: 200,
            });
          }
          return new Response('{"ok":true}', {
            headers: { "content-type": "application/json" },
            status: 200,
          });
        },
        monotonicMilliseconds: () => 1_000,
        spawnTunnel(_knownHostsFile, _bridgeIpv4, remotePort) {
          ports.push(remotePort);
          return {};
        },
        async waitTunnel() {},
      });

      assert.equal(terminal.result.status, "complete");
      assert.equal(terminal.controllerEvidence.remotePort, 3_000);
      assert.deepEqual(ports, [3_000]);
    }
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("rejects any non-db-os-cold source attempt before preparation", async () => {
  const fixture = await knownHostsFixture();
  try {
    const attempt = attemptFor("warm");
    const lineTransport = transport([startPacket(fixture.path, attempt.attemptId)]);

    await assert.rejects(
      runBackendPerformanceDirectNativeColdClient(lineTransport),
      { code: "native-http-client.fixture-scope" },
    );
    assert.deepEqual(lineTransport.writes, []);
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("rejects a public prepared endpoint without opening a tunnel", async () => {
  const fixture = await knownHostsFixture();
  try {
    const attempt = attemptForOperation("db-os-cold", "api.current");
    const prepared = preparedPacket(attempt.attemptId);
    prepared.api.bridgeIpv4 = "8.8.8.8";
    const lineTransport = transport([
      startPacket(fixture.path, attempt.attemptId),
      prepared,
    ]);
    let tunnels = 0;
    const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
      monotonicMilliseconds: () => 1_000,
      spawnTunnel() {
        tunnels += 1;
        return {};
      },
    });

    assert.equal(terminal.result.status, "stopped");
    assert.equal(terminal.result.attempts[0].errorCategory, "process");
    assert.equal(terminal.result.operationReceipts.length, 0);
    assert.equal(terminal.controllerEvidence, null);
    assert.equal(terminal.cleanup.status, "failed");
    assert.match(terminal.cleanup.message, /controller-owned cleanup is unconfirmed/u);
    assert.equal(tunnels, 0);
    assert.deepEqual(lineTransport.writes.map(
      // retain fail-closed protocol output
      (packet) => packet.type,
    ), ["prepare", "terminal"]);
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("retains unconfirmed cleanup when the prepare response is lost", async () => {
  const fixture = await knownHostsFixture();
  try {
    const attempt = attemptForOperation("db-os-cold", "api.current");
    const lineTransport = transport([startPacket(fixture.path, attempt.attemptId)]);
    const readInitial = lineTransport.readLine;
    // simulate a controller that may have allocated the fixture but lost its handoff
    lineTransport.readLine = async function (timeoutMs) {
      // lose only the preparation response
      if (this.packets.length === 0) {
        throw new Error("controller packet timeout");
      }
      return readInitial.call(this, timeoutMs);
    };
    const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
      monotonicMilliseconds: () => 1_000,
      // fail on any unadmitted client tunnel
      spawnTunnel() {
        assert.fail("must not open a tunnel without validated preparation");
      },
    });
    assert.equal(terminal.result.status, "stopped");
    assert.equal(terminal.result.attempts.length, 1);
    assert.equal(terminal.result.operationReceipts.length, 0);
    assert.equal(terminal.cleanup.status, "failed");
    assert.match(terminal.cleanup.message, /controller-owned cleanup is unconfirmed/u);
    assert.deepEqual(lineTransport.writes.map(
      // retain the terminal handoff without inventing a cleanup identity
      (packet) => packet.type,
    ), ["prepare", "terminal"]);
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("fails a mismatched cleanup acknowledgement without native credit", async () => {
  const fixture = await knownHostsFixture();
  try {
    const attempt = attemptForOperation("db-os-cold", "api.current");
    const cleaned = cleanedPacket(attempt.attemptId);
    cleaned.cleanupIdentitySha256 = "0".repeat(64);
    const lineTransport = transport([
      startPacket(fixture.path, attempt.attemptId),
      preparedPacket(attempt.attemptId),
      cleaned,
    ]);
    const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
      async closeTunnel() {},
      async fetch() {
        return new Response('{"ok":true}', {
          headers: { "content-type": "application/json" },
          status: 200,
        });
      },
      monotonicMilliseconds: () => 1_000,
      spawnTunnel() {
        return {};
      },
      async waitTunnel() {},
    });

    assert.equal(terminal.result.status, "stopped");
    assert.equal(terminal.result.operationReceipts.length, 0);
    assert.equal(terminal.result.attempts.length, 1);
    assert.equal(terminal.result.terminalCounts.completed, 1);
    assert.equal(terminal.result.nativeEligibility, "requires-external-proof-adjudication");
    assert.equal(terminal.cleanup.status, "failed");
    assert.match(terminal.result.stopReason, /^fixture cleanup failed:/u);
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("uses a fresh cleanup deadline after the request deadline elapsed", async () => {
  const fixture = await knownHostsFixture();
  try {
    const attempt = attemptForOperation("db-os-cold", "api.current");
    const lineTransport = transport([
      startPacket(fixture.path, attempt.attemptId),
      preparedPacket(attempt.attemptId),
      cleanedPacket(attempt.attemptId),
    ]);
    const readings = [0, 0, 40_000, 40_000];
    const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
      async closeTunnel() {},
      async fetch() {
        return new Response('{"error":"ordinary"}', {
          headers: { "content-type": "application/json" },
          status: 503,
        });
      },
      monotonicMilliseconds() {
        return readings.shift() ?? 40_000;
      },
      spawnTunnel() {
        return {};
      },
      async waitTunnel() {},
    });

    assert.equal(terminal.result.status, "complete");
    assert.equal(terminal.result.attempts.length, 1);
    assert.equal(terminal.result.attempts[0].errorCategory, "http");
    assert.deepEqual(terminal.result.terminalCounts, { completed: 0, error: 1, timeout: 0 });
    assert.equal(terminal.cleanup.status, "complete");
    assert.deepEqual(lineTransport.readTimeouts, [60_000, 30_000, 120_000]);
    assert.equal(lineTransport.writes.at(-1).type, "terminal");
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("retains one timeout denominator row through acknowledged cleanup", async (context) => {
  const fixture = await knownHostsFixture();
  const nativeSetTimeout = globalThis.setTimeout;
  context.mock.method(
    globalThis,
    "setTimeout",
    // accelerate only the immutable 30-second evaluator deadline
    (callback, delay, ...argumentsList) => nativeSetTimeout(
      callback,
      delay === 30_000 ? 0 : delay,
      ...argumentsList,
    ),
  );
  try {
    const attempt = attemptForOperation("db-os-cold", "api.current");
    const lineTransport = transport([
      startPacket(fixture.path, attempt.attemptId),
      preparedPacket(attempt.attemptId),
      cleanedPacket(attempt.attemptId),
    ]);
    const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
      async closeTunnel() {},
      async fetch(_url, options) {
        await new Promise((resolve, reject) => {
          // reject only when the evaluator aborts this request
          if (options.signal.aborted) {
            reject(new Error("aborted"));
            return;
          }
          options.signal.addEventListener("abort", () => reject(new Error("aborted")), {
            once: true,
          });
        });
      },
      monotonicMilliseconds: () => 1_000,
      spawnTunnel() {
        return {};
      },
      async waitTunnel() {},
    });

    assert.equal(terminal.result.status, "stopped");
    assert.equal(terminal.result.attempts.length, 1);
    assert.equal(terminal.result.attempts[0].terminalCategory, "timeout");
    assert.deepEqual(terminal.result.terminalCounts, { completed: 0, error: 0, timeout: 1 });
    assert.equal(terminal.cleanup.status, "complete");
    assert.equal(lineTransport.writes.at(-1).type, "terminal");
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("retains the request row but denies completion on cleanup timeout", async () => {
  const fixture = await knownHostsFixture();
  try {
    const attempt = attemptForOperation("db-os-cold", "api.current");
    const packets = [
      startPacket(fixture.path, attempt.attemptId),
      preparedPacket(attempt.attemptId),
    ];
    const lineTransport = transport([]);
    let reads = 0;
    const readTimeouts = [];
    lineTransport.readLine = async (timeoutMs) => {
      reads += 1;
      readTimeouts.push(timeoutMs);
      // simulate the bounded controller acknowledgement timeout
      if (reads === 3) {
        throw new Error("controller packet timeout");
      }
      return packets.shift();
    };
    const terminal = await runBackendPerformanceDirectNativeColdClient(lineTransport, {
      async closeTunnel() {},
      async fetch() {
        return new Response('{"ok":true}', {
          headers: { "content-type": "application/json" },
          status: 200,
        });
      },
      monotonicMilliseconds: () => 1_000,
      spawnTunnel() {
        return {};
      },
      async waitTunnel() {},
    });

    assert.equal(terminal.result.status, "stopped");
    assert.equal(terminal.result.attempts.length, 1);
    assert.equal(terminal.result.terminalCounts.completed, 1);
    assert.deepEqual(terminal.result.operationReceipts, []);
    assert.equal(terminal.cleanup.status, "failed");
    assert.match(terminal.cleanup.message, /controller packet timeout/u);
    assert.deepEqual(readTimeouts, [60_000, 30_000, 120_000]);
    assert.equal(lineTransport.writes.at(-1).type, "terminal");
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

test("requires one canonical owner-private pinned known-hosts file", async () => {
  const fixture = await knownHostsFixture();
  try {
    await chmod(fixture.path, 0o644);
    const attempt = attemptFor("db-os-cold");
    const lineTransport = transport([startPacket(fixture.path, attempt.attemptId)]);

    await assert.rejects(
      runBackendPerformanceDirectNativeColdClient(lineTransport),
      { code: "native-cold-client.known-hosts" },
    );
    assert.deepEqual(lineTransport.writes, []);
  } finally {
    await rm(fixture.directory, { force: true, recursive: true });
  }
});

// reject an incomplete final controller frame even when its JSON text is valid
test("cold client stream refuses EOF without a complete LF frame", async () => {
  const input = new PassThrough();
  const output = new PassThrough();
  const transport = createJsonLineTransport(input, output);
  try {
    const pending = transport.readLine(1_000);
    input.end(Buffer.from('{"type":"cleaned"}', "utf8"));
    await assert.rejects(pending, /incomplete controller frame/u);
  } finally {
    transport.close();
    input.destroy();
    output.destroy();
  }
});

// preserve split UTF-8 frames and ordinary clean EOF through the actual stream owner
test("cold client stream retains an exact complete fragmented frame", async () => {
  const input = new PassThrough();
  const output = new PassThrough();
  const transport = createJsonLineTransport(input, output);
  try {
    const packet = { type: "cleaned", label: "café" };
    const raw = Buffer.from(`${JSON.stringify(packet)}\n`, "utf8");
    const split = raw.indexOf(0xc3) + 1;
    const pending = transport.readLine(1_000);
    input.write(raw.subarray(0, split));
    input.end(raw.subarray(split));
    assert.deepEqual(await pending, packet);
    await assert.rejects(transport.readLine(1_000), /controller input is closed/u);
    const chunks = [];
    // retain one exact outbound JSON frame without ending the stream
    output.on("data", (chunk) => chunks.push(chunk));
    await transport.writeLine({ type: "terminal" });
    assert.equal(Buffer.concat(chunks).toString("utf8"), '{"type":"terminal"}\n');
  } finally {
    transport.close();
    input.destroy();
    output.destroy();
  }
});

// refuse a late replacement after a timed-out read
test("cold client stream timeout is terminal for the input protocol", async () => {
  const input = new PassThrough();
  const output = new PassThrough();
  const transport = createJsonLineTransport(input, output);
  try {
    await assert.rejects(transport.readLine(5), /controller packet timeout/u);
    input.write('{"type":"cleaned"}\n');
    await assert.rejects(transport.readLine(1_000), /controller packet timeout/u);
  } finally {
    transport.close();
    input.destroy();
    output.destroy();
  }
});

// retain stream errors rather than leaving an unhandled error or pending reader
test("cold client stream error closes the pending packet read", async () => {
  const input = new PassThrough();
  const output = new PassThrough();
  const transport = createJsonLineTransport(input, output);
  try {
    const pending = transport.readLine(1_000);
    input.destroy(new Error("injected controller stream failure"));
    await assert.rejects(pending, /controller input stream failed/u);
    await assert.rejects(transport.readLine(1_000), /controller input stream failed/u);
  } finally {
    transport.close();
    input.destroy();
    output.destroy();
  }
});

// surface output write failures even when the writable emits a subsequent error event
test("cold client stream refuses a broken output acknowledgement and later writes", async () => {
  const input = new PassThrough();
  const output = new Writable({
    // fail one write through the actual writable error path
    write(_chunk, _encoding, callback) {
      const error = new Error("injected pipe failure");
      error.code = "EPIPE";
      callback(error);
    },
  });
  const transport = createJsonLineTransport(input, output);
  try {
    const pendingRead = assert.rejects(transport.readLine(1_000), /controller output stream failed/u);
    await assert.rejects(transport.writeLine({ type: "cleanup" }), /controller output stream failed/u);
    await pendingRead;
    await assert.rejects(transport.writeLine({ type: "terminal" }), /controller output stream failed/u);
  } finally {
    transport.close();
    input.destroy();
    output.destroy();
  }
});

// reject malformed UTF-8 and oversized or excessive queued frames without parsing them
test("cold client stream bounds and validates raw input framing", async () => {
  const cases = [
    [Buffer.from([0xff, 0x0a]), /not UTF-8/u],
    [Buffer.alloc(24 * 1024 * 1024, 0x20), /byte bound/u],
    [Buffer.from('{}\n{}\n{}\n'), /unexpected queued controller frame/u],
    [Buffer.from([0xef, 0xbb, 0xbf, 0x7b, 0x7d, 0x0a]), /not JSON/u],
  ];
  // use fresh streams so every malformed capture reaches its own terminal boundary
  for (const [raw, expected] of cases) {
    const input = new PassThrough();
    const output = new PassThrough();
    const transport = createJsonLineTransport(input, output);
    try {
      const pending = transport.readLine(1_000);
      input.write(raw);
      await assert.rejects(pending, expected);
    } finally {
      transport.close();
      input.destroy();
      output.destroy();
    }
  }
});

// exercise the real CLI with an incomplete initial frame before any fixture or network action
test("cold client CLI emits one terminal refusal for an unterminated controller packet", () => {
  const script = new URL("./backend-performance-direct-native-cold-client.mjs", import.meta.url);
  const child = spawnSync(process.execPath, [script.pathname], {
    input: '{"type":"start"}',
    encoding: "utf8",
    maxBuffer: 1024 * 1024,
    timeout: 5_000,
  });
  assert.ifError(child.error);
  assert.equal(child.status, 1);
  assert.equal(child.signal, null);
  assert.equal(child.stderr, "");
  const terminal = JSON.parse(child.stdout);
  assert.deepEqual(terminal, {
    code: "native-cold-client.protocol",
    message: "incomplete controller frame at EOF",
    status: "error",
    type: "terminal",
  });
  assert.equal(child.stdout.trim().split("\n").length, 1);
});

// prove a real child keeps its cleanup acknowledgement read open over OS pipes
test("cold protocol child waits for a delayed cleanup acknowledgement", { timeout: 5_000 }, async () => {
  const moduleUrl = new URL("./backend-performance-direct-native-cold-client.mjs", import.meta.url);
  const source = `
    import { createJsonLineTransport } from ${JSON.stringify(moduleUrl.href)};
    const transport = createJsonLineTransport(process.stdin, process.stdout);
    try {
      await transport.writeLine({type:"cleanup"});
      const cleaned = await transport.readLine(1000);
      await transport.writeLine({type:"terminal",cleaned});
    } finally {
      transport.close();
    }
  `;
  const child = spawn(process.execPath, ["--input-type=module", "--eval", source], {
    stdio: ["pipe", "pipe", "pipe"],
  });
  const exited = once(child, "exit");
  const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
  const stderr = [];
  // retain the child's bounded diagnostic stream for the exit assertion
  child.stderr.on("data", (chunk) => stderr.push(chunk));
  try {
    const [cleanup] = await once(lines, "line");
    assert.deepEqual(JSON.parse(cleanup), { type: "cleanup" });
    await delay(50);
    assert.equal(child.exitCode, null);
    const terminal = once(lines, "line");
    child.stdin.write('{"type":"cleaned"}\n');
    const [raw] = await terminal;
    assert.deepEqual(JSON.parse(raw), { type: "terminal", cleaned: { type: "cleaned" } });
    const [code, signal] = await exited;
    assert.equal(code, 0);
    assert.equal(signal, null);
    assert.equal(Buffer.concat(stderr).toString("utf8"), "");
  } finally {
    lines.close();
    child.stdin.destroy();
    // terminate only the exact test child if it failed before normal exit
    if (child.exitCode === null && child.signalCode === null) {
      child.kill();
    }
    await exited;
  }
});
