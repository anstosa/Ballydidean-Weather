import assert from "node:assert/strict";
import { EventEmitter, once } from "node:events";
import test from "node:test";
import { setTimeout as pause } from "node:timers/promises";

import {
  OPEN_METEO_CURRENT_CASSETTE_VERSION,
  buildOpenMeteoCurrentFixture,
  expectedOpenMeteoCurrentQuery,
  startOpenMeteoCurrentCassetteForTest,
  validateOpenMeteoCurrentCassetteConfig,
} from "./native-benchmark-open-meteo-current-cassette.mjs";

// build one exact first-scenario configuration
function config() {
  return {
    contractVersion: OPEN_METEO_CURRENT_CASSETTE_VERSION,
    fixtureId: "rust-rewrite-0123456789abcdef",
    latitude: 47.950429954185445,
    lifecycleId: "rust-rewrite-0123456789abcdef:0123456789abcdef0123456789abcdef",
    longitude: -122.42797012608193,
    sourceId: "37",
    timezone: "America/Los_Angeles",
    validAt: "2026-08-22T13:30:00.000Z",
  };
}

// create one exact provider URL
function cassetteUrl(cassette, changes = () => {}) {
  const url = new URL(
    "/v1/forecast",
    `http://${cassette.address.host}:${String(cassette.address.port)}`,
  );
  const query = expectedOpenMeteoCurrentQuery(config());
  // append every exact installed-provider parameter
  for (const [key, value] of Object.entries(query)) {
    url.searchParams.set(key, value);
  }
  changes(url);
  return url;
}

// start one observable loopback cassette
async function start(options = {}) {
  const bus = new EventEmitter();
  const events = [];
  const cassette = await startOpenMeteoCurrentCassetteForTest({
    config: config(),
    eventWriter(event) {
      events.push(event);
      bus.emit(event.kind, event);
    },
    ...options,
  });
  return { bus, cassette, events };
}

// run one rejected request to terminal failure
async function rejectedRequest(changes, init = undefined) {
  const { cassette } = await start();
  const response = await fetch(cassetteUrl(cassette, changes), init);
  const outcome = await cassette.terminal;
  return { outcome, response };
}

test("builds the exact historical current query and canonical fixture", () => {
  const validated = validateOpenMeteoCurrentCassetteConfig(config());
  const query = expectedOpenMeteoCurrentQuery(validated);
  const fixture = buildOpenMeteoCurrentFixture(validated);

  assert.deepEqual(query, {
    current: "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,cloud_cover,wind_speed_10m,wind_gusts_10m,wind_direction_10m,surface_pressure",
    latitude: "47.950429954185445",
    longitude: "-122.42797012608193",
    precipitation_unit: "mm",
    temperature_unit: "celsius",
    timezone: "America/Los_Angeles",
    wind_speed_unit: "ms",
  });
  assert.equal(fixture.payload.current.time, "2026-08-22T06:30");
  assert.equal(fixture.payload.utc_offset_seconds, -25_200);
  assert.deepEqual(fixture.normalizedRecord, {
    apparentTemperatureC: 11.8,
    cloudCoverPercent: 35,
    precipitationMm: 0,
    pressureHpa: 1015.4,
    relativeHumidityPercent: 72,
    sourceId: "37",
    sourceKind: "model_current",
    temperatureC: 12.4,
    upstreamElevationM: 32,
    upstreamModel: "best_match",
    upstreamTimezone: "America/Los_Angeles",
    validAt: "2026-08-22T13:30:00.000Z",
    windDirectionDegrees: 240,
    windGustMps: 4.6,
    windSpeedMps: 2.8,
  });
  assert.equal(fixture.body.at(-1), 0x0a);
  assert.match(fixture.bodySha256, /^[0-9a-f]{64}$/u);
});

test("binds release control before publishing readiness", async () => {
  let bound = false;
  const cassette = await startOpenMeteoCurrentCassetteForTest({
    config: config(),
    // install the release control synchronously before the event is visible
    beforeReady() {
      bound = true;
    },
    // assert the readiness publication cannot race the release binding
    eventWriter(event) {
      if (event.kind === "ready") {
        assert.equal(bound, true);
      }
    },
  });
  cassette.rejectRelease();
  assert.equal((await cassette.terminal).status, "failed");
});

test("rejects configuration drift from the exact first scenario", () => {
  const extra = { ...config(), unexpected: true };
  assert.throws(
    () => validateOpenMeteoCurrentCassetteConfig(extra),
    { code: "cassette.config" },
  );
  assert.throws(
    () => validateOpenMeteoCurrentCassetteConfig({
      ...config(),
      validAt: "2026-08-22T13:30:01.000Z",
    }),
    { code: "cassette.config" },
  );
  assert.throws(
    () => validateOpenMeteoCurrentCassetteConfig({
      ...config(),
      sourceId: "0",
    }),
    { code: "cassette.config" },
  );
});

test("holds one exact request until release and emits a closed receipt", async () => {
  const { bus, cassette, events } = await start({ holdTimeoutMs: 500 });
  const accepted = once(bus, "request-accepted");
  let completed = false;
  const responsePromise = fetch(cassetteUrl(cassette)).then((response) => {
    completed = true;
    return response;
  });

  await accepted;
  await pause(10);
  assert.equal(completed, false);
  assert.equal(cassette.release(), true);
  const response = await responsePromise;
  const body = await response.text();
  const outcome = await cassette.terminal;

  assert.equal(response.status, 200);
  assert.equal(JSON.parse(body).current.temperature_2m, 12.4);
  assert.equal(outcome.status, "complete");
  assert.equal(outcome.receipt.requestCount, 1);
  assert.equal(outcome.receipt.request.method, "GET");
  assert.equal(outcome.receipt.request.path, "/v1/forecast");
  assert.deepEqual(outcome.receipt.request.query, expectedOpenMeteoCurrentQuery(config()));
  assert.equal(
    outcome.receipt.request.rawQuery,
    cassetteUrl(cassette).search.slice(1),
  );
  assert.equal(outcome.receipt.response.status, 200);
  assert.equal(outcome.receipt.responseFinished, true);
  assert.equal(outcome.receipt.nativeEligible, false);
  assert.equal(outcome.receipt.officialTarget, null);
  assert.deepEqual(events.map((event) => event.kind), [
    "ready",
    "request-accepted",
    "response-released",
    "response-finished",
    "terminal-receipt",
  ]);
  assert.deepEqual(events.map((event) => event.sequence), [0, 1, 2, 3, 4]);
  assert.deepEqual(events[0].expectedQuery, expectedOpenMeteoCurrentQuery(config()));
  assert.equal(events[0].sourceId, "37");
  assert.equal(events[1].request.rawQuery, outcome.receipt.request.rawQuery);
  await assert.rejects(fetch(cassetteUrl(cassette)));
});

test("rejects mismatched paths duplicate parameters and credentials", async (context) => {
  await context.test("path", async () => {
    const { outcome, response } = await rejectedRequest(
      // change only the exact provider path
      (url) => { url.pathname = "/v1/archive"; },
    );
    assert.equal(response.status, 400);
    assert.equal(outcome.status, "failed");
    assert.equal(outcome.events.at(-1).reason, "request-mismatch");
  });
  await context.test("duplicate", async () => {
    const { outcome, response } = await rejectedRequest(
      // append one duplicate query key
      (url) => { url.searchParams.append("latitude", "47.950429954185445"); },
    );
    assert.equal(response.status, 400);
    assert.equal(outcome.events.at(-1).reason, "request-mismatch");
  });
  await context.test("credential", async () => {
    const { outcome, response } = await rejectedRequest(
      () => {},
      { headers: { authorization: "Bearer not-allowed" } },
    );
    assert.equal(response.status, 400);
    assert.equal(outcome.events.at(-1).reason, "request-mismatch");
  });
  await context.test("proxy", async () => {
    const { outcome, response } = await rejectedRequest(
      () => {},
      { headers: { forwarded: "for=192.0.2.1" } },
    );
    assert.equal(response.status, 400);
    assert.equal(outcome.events.at(-1).reason, "request-mismatch");
  });
  await context.test("body", async () => {
    const { outcome, response } = await rejectedRequest(
      () => {},
      { body: "not-allowed", method: "POST" },
    );
    assert.equal(response.status, 400);
    assert.equal(outcome.events.at(-1).reason, "request-mismatch");
  });
});

test("rejects a second request while the accepted request is held", async () => {
  const { bus, cassette } = await start({ holdTimeoutMs: 500 });
  const accepted = once(bus, "request-accepted");
  const firstResponse = fetch(cassetteUrl(cassette)).catch(
    // retain the expected incomplete first response
    (error) => error,
  );
  await accepted;
  const secondResponse = await fetch(cassetteUrl(cassette));
  const outcome = await cassette.terminal;
  const firstResult = await firstResponse;

  assert.equal(secondResponse.status, 400);
  assert.ok(firstResult instanceof Error);
  assert.equal(outcome.status, "failed");
  assert.equal(outcome.events.at(-1).reason, "request-out-of-order");
});

test("rejects an early release without opening the response barrier", async () => {
  const { cassette } = await start();
  assert.throws(
    () => cassette.release(),
    { code: "cassette.release" },
  );
  const outcome = await cassette.terminal;
  assert.equal(outcome.status, "failed");
  assert.equal(outcome.events.at(-1).reason, "release-out-of-order");
});

test("rejects a repeated release before response completion", async () => {
  const { bus, cassette } = await start({ holdTimeoutMs: 500 });
  const accepted = once(bus, "request-accepted");
  const responsePromise = fetch(cassetteUrl(cassette)).catch((error) => error);
  await accepted;
  assert.equal(cassette.release(), true);
  assert.throws(
    () => cassette.release(),
    { code: "cassette.release" },
  );
  const outcome = await cassette.terminal;
  await responsePromise;
  assert.equal(outcome.status, "failed");
  assert.equal(outcome.events.at(-1).reason, "release-out-of-order");
});

test("times out an accepted request below the provider timeout", async () => {
  const { bus, cassette } = await start({ holdTimeoutMs: 20 });
  const accepted = once(bus, "request-accepted");
  const responsePromise = fetch(cassetteUrl(cassette));
  await accepted;
  await assert.rejects(responsePromise);
  const outcome = await cassette.terminal;
  assert.equal(outcome.status, "failed");
  assert.equal(outcome.events.at(-1).reason, "hold-timeout");
});

test("rejects an accepted client that closes before release", async () => {
  const { bus, cassette } = await start({ holdTimeoutMs: 500 });
  const accepted = once(bus, "request-accepted");
  const controller = new AbortController();
  const responsePromise = fetch(cassetteUrl(cassette), {
    signal: controller.signal,
  });
  await accepted;
  controller.abort();

  await assert.rejects(responsePromise, { name: "AbortError" });
  const outcome = await cassette.terminal;
  assert.equal(outcome.status, "failed");
  assert.equal(outcome.events.at(-1).reason, "response-closed");
});

test("rejects non-loopback test listeners and unbounded holds", async () => {
  await assert.rejects(
    startOpenMeteoCurrentCassetteForTest({
      config: config(),
      host: "0.0.0.0",
    }),
    { code: "cassette.test-host" },
  );
  await assert.rejects(
    startOpenMeteoCurrentCassetteForTest({
      config: config(),
      holdTimeoutMs: 10_000,
    }),
    { code: "cassette.adapters" },
  );
});
