#!/usr/bin/env node

import { access, mkdir, mkdtemp, readFile, readlink, rm, writeFile } from "node:fs/promises";
import { constants as fsConstants } from "node:fs";
import assert from "node:assert/strict";
import { createConnection } from "node:net";
import { createServer } from "node:http";
import { once } from "node:events";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawn, spawnSync } from "node:child_process";
import { createForecastAdjustmentProxyFixture } from "../deploy/test/fixtures/forecast-adjustment-proxy.mjs";
import { createForecastFixture } from "./widget-fixtures.mjs";
import { projectWidgetForecast, WIDGET_FORECAST_MAX_BYTES } from "../apps/web/dist/widget-forecast.js";
import { projectWidgetForecastV2 } from "../apps/web/dist/widget-forecast-v2.js";
import { projectWidgetForecastV3 } from "../apps/web/dist/widget-forecast-v3.js";

const SCRIPT_PATH = fileURLToPath(import.meta.url);
const REPOSITORY_ROOT = resolve(dirname(SCRIPT_PATH), "..");
const PORT = 38_082;
const UPSTREAM_PORT = 38_083;
const READY_DEADLINE_MS = 10_000;
const DRAIN_DEADLINE_MS = 10_000;
const WORKER_DEADLINE_MS = 5_000;
const OUTER_DEADLINE_MS = 60_000;
const PRODUCT_REQUEST_DEADLINE_MS = 5_000;
const MAX_HTTP_BYTES = 4 * 1024 * 1024;
const FORECAST_PATH = "/api/v1/sites/ballydidean/forecast";
const CURRENT_PATH = "/api/v1/sites/ballydidean/current";
const CURRENT_FILTER_PATH = `${CURRENT_PATH}?station=open-meteo-virtual&source=open-meteo-current-v1`;
const TIDES_PATH = "/api/v1/sites/ballydidean/tides";
const FORECAST_OBSERVATIONS_PATH = "/api/v1/sites/ballydidean/forecast-observations";
const SOLAR_CLOUD_EVIDENCE_PATH = "/api/v1/sites/ballydidean/solar-cloud-evidence";
const RAIN_COLLECTION_PATH = "/api/v1/sites/ballydidean/rain-collection";
const DAILY_WIDGET_UPSTREAM = `${FORECAST_PATH}?days=1`;
const OVERNIGHT_WIDGET_UPSTREAM = `${FORECAST_PATH}?window=overnight`;
const ADMIN_SETTINGS_PATH = "/api/v1/admin/sites/ballydidean/forecast-adjustment-settings";
const FIXTURE_BOOTSTRAP_TOKEN = "fixture-only-admin-bootstrap-token";
const FIXTURE_PASSWORD = "fixture-only-admin-password";
const FIXTURE_MAP_CLIENT = "fixture-map-client";
const FIXTURE_MAP_SECRET = "fixture-map-secret";
const FIXTURE_USAGE_PATH = "/var/lib/weather/xweather/usage.json";
const MAP_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
  "base64",
);
const EXPECTED_WORKER_DIAGNOSTIC =
  "worker supports only the optional --once flag\n";
const SUCCESS = "native-web-worker-candidate-smoke: ok\n";

// pause between bounded listener probes
function delay(milliseconds) {
  // settle after the requested interval
  return new Promise((resolveDelay) => setTimeout(resolveDelay, milliseconds));
}

// run one namespace preparation command
function requireCommand(command, arguments_) {
  const result = spawnSync(command, arguments_, {
    encoding: "utf8",
    stdio: ["ignore", "pipe", "pipe"],
  });

  // stop before candidate startup on isolation failure
  if (result.status !== 0) {
    throw new Error(`${command} failed: ${result.stderr.trim()}`);
  }
}

// exchange one static-shell request inside private networking
function exchangeForecastShell() {
  // retain one socket through its close-delimited response
  return new Promise((resolveExchange, rejectExchange) => {
    const chunks = [];
    let received = 0;
    const socket = createConnection({ host: "127.0.0.1", port: PORT });
    socket.setTimeout(1_000);
    // request only the source-owned static forecast shell
    socket.once("connect", () => {
      socket.write(
        "GET /forecast HTTP/1.1\r\n" +
          "Host: weather.invalid\r\n" +
          "Connection: close\r\n\r\n",
      );
    });
    // bound candidate response capture
    socket.on("data", (chunk) => {
      received += chunk.length;
      // reject an unexpected response before retaining it
      if (received > MAX_HTTP_BYTES) {
        socket.destroy(new Error("weather-web response exceeded the smoke bound"));
        return;
      }
      chunks.push(chunk);
    });
    // decode only the complete response
    socket.once("end", () => resolveExchange(Buffer.concat(chunks).toString("utf8")));
    // fail a stalled response
    socket.once("timeout", () => socket.destroy(new Error("weather-web response timed out")));
    // preserve the first socket failure
    socket.once("error", rejectExchange);
  });
}

// wait for the public listener or startup failure
async function awaitForecastShell(child, stderr) {
  const deadline = Date.now() + READY_DEADLINE_MS;
  let lastError = new Error("listener was not probed");

  // retry only loopback connection startup
  while (Date.now() < deadline) {
    // preserve candidate startup diagnostics
    if (child.exitCode !== null || child.signalCode !== null) {
      throw new Error(`weather-web exited during startup: ${stderr.join("")}`);
    }

    try {
      return await exchangeForecastShell();
    } catch (error) {
      // retain the last connection-only failure
      lastError = error;
      await delay(50);
    }
  }

  throw new Error(`weather-web listener deadline expired: ${lastError.message}`);
}

// wait for one child without allowing shutdown to hang
function awaitExit(child, deadlineMilliseconds, label) {
  // preserve an exit observed before listener registration
  if (child.exitCode !== null || child.signalCode !== null) {
    return Promise.resolve({ code: child.exitCode, signal: child.signalCode });
  }
  // settle on process close or the fixed deadline
  return new Promise((resolveExit, rejectExit) => {
    // reject retained work after the deadline
    const timeout = setTimeout(
      () => rejectExit(new Error(`${label} deadline expired`)),
      deadlineMilliseconds,
    );
    // cancel the deadline after all process resources close
    child.once("close", (code, signal) => {
      clearTimeout(timeout);
      resolveExit({ code, signal });
    });
  });
}

// verify the genuine development forecast shell
function requireForecastShell(response) {
  const separator = response.indexOf("\r\n\r\n");

  // require one complete HTTP head
  if (separator < 0) {
    throw new Error(`weather-web returned an incomplete response: ${response}`);
  }
  const head = response.slice(0, separator).toLowerCase();
  const body = response.slice(separator + 4);

  // retain the source shell status and media type
  if (
    !head.startsWith("http/1.1 200") ||
    !head.includes("\r\ncontent-type: text/html; charset=utf-8") ||
    !body.includes("/assets/development/")
  ) {
    throw new Error(`weather-web returned an unexpected forecast shell: ${response}`);
  }
}

// exchange one bounded supported product request inside the private namespace
async function exchangePublic(path, options = {}) {
  const response = await fetch(`http://127.0.0.1:${PORT}${path}`, {
    ...options,
    headers: { ...options.headers, connection: "close" },
    redirect: "manual",
    signal: AbortSignal.timeout(PRODUCT_REQUEST_DEADLINE_MS),
  });
  const chunks = [];
  let received = 0;
  // consume and bound the complete response before continuing the lifecycle
  if (response.body !== null) {
    // retain bounded response chunks
    for await (const chunk of response.body) {
      received += chunk.byteLength;
      // reject an oversized response without retaining private content in diagnostics
      if (received > MAX_HTTP_BYTES) {
        throw new Error("weather-web product response exceeded the smoke bound");
      }
      chunks.push(chunk);
    }
  }
  const bytes = Buffer.concat(chunks);
  return {
    body: bytes.toString("utf8"),
    bytes,
    headers: response.headers,
    status: response.status,
  };
}

// build the original complete day and overnight widget fixture populations
function createWidgetUpstreams() {
  const options = {
    date: "2026-09-12",
    generatedAt: "2026-09-12T15:15:00.000Z",
    generic: true,
    rain: true,
    temperature: true,
    // preserve real source rows while adding the v2 condition fields
    row(index, record) {
      return {
        ...record,
        metrics: {
          ...record.metrics,
          cloudCoverPercent: 20 + index,
          windSpeedMps: 4 + index / 10,
        },
      };
    },
  };
  const daily = createForecastFixture(options).input;
  const next = createForecastFixture({ ...options, date: "2026-09-13" }).input;
  // use the reviewed generic wind correction fixture from the v3 predecessor tests
  for (const document of [daily, next]) {
    document.adjustmentRuntime.enabledMetrics = ["windSpeedMps"];
    // keep row identities unchanged while retargeting only the generic correction
    for (const record of document.data) {
      record.adjustment.adjustedMetrics = { windSpeedMps: record.metrics.windSpeedMps + 3 };
      record.adjustment.appliedMetrics = ["windSpeedMps"];
    }
  }
  return {
    daily,
    overnight: { ...daily, data: [...daily.data, ...next.data.slice(0, 7)] },
  };
}

// bind the ordinary supported map frame routes to exact synthetic provider paths
function createMapUpstreams() {
  const now = Date.now();
  const historyTime = new Date(Math.floor(now / 600_000) * 600_000 - 600_000)
    .toISOString().replace(/[-:T.Z]/gu, "").slice(0, 14);
  const forecastTime = new Date(Math.floor(now / 3_600_000) * 3_600_000 + 7_200_000)
    .toISOString().replace(/[-:T.Z]/gu, "").slice(0, 14);
  const publicGeometry = "10/256x168/47.950430,-122.427970.png";
  const providerGeometry = "256x168/47.950430,-122.427970,10";
  const providerRoot = `/${FIXTURE_MAP_CLIENT}_${FIXTURE_MAP_SECRET}`;
  return {
    history: {
      path: `/maps/xweather/history/radar/${historyTime}/${publicGeometry}`,
      upstreamPath: `${providerRoot}/radar/${providerGeometry}/${historyTime}.png`,
    },
    forecast: {
      path: `/maps/xweather/forecast/wind/${forecastTime}/${publicGeometry}`,
      upstreamPath: `${providerRoot}/fwind-speeds/${providerGeometry}/${forecastTime}.png`,
    },
  };
}

// serve the original bounded fixture only on isolated loopback
async function startProductUpstream() {
  const forecast = createForecastAdjustmentProxyFixture();
  const widgets = createWidgetUpstreams();
  const maps = createMapUpstreams();
  const current = { data: [], site: widgets.daily.site };
  const currentFixture = {
    bytes: Buffer.from(JSON.stringify(current)), media: "application/json", allowHead: true,
  };
  const bodies = new Map([
    [FORECAST_PATH, { bytes: Buffer.from(JSON.stringify(forecast)), media: "application/json" }],
    [CURRENT_PATH, currentFixture],
    [CURRENT_FILTER_PATH, currentFixture],
    [RAIN_COLLECTION_PATH, {
      bytes: Buffer.from(JSON.stringify({
        data: { modelEnabled: true, qualificationEnabled: false, receipts: 1 },
      })),
      media: "application/json",
    }],
    [DAILY_WIDGET_UPSTREAM, { bytes: Buffer.from(JSON.stringify(widgets.daily)), media: "application/json" }],
    [OVERNIGHT_WIDGET_UPSTREAM, { bytes: Buffer.from(JSON.stringify(widgets.overnight)), media: "application/json" }],
    [maps.history.upstreamPath, { bytes: MAP_PNG, media: "image/png" }],
    [maps.forecast.upstreamPath, { bytes: MAP_PNG, media: "image/png" }],
  ]);
  const successfulRequests = new Map();
  const server = createServer((request, response) => {
    const fixture = bodies.get(request.url);
    // accept only the selected body-free product reads and ordinary unprojected HEAD
    if (fixture === undefined ||
        (request.method !== "GET" && !(request.method === "HEAD" && fixture.allowHead === true)) ||
        Number(request.headers["content-length"] ?? 0) !== 0 ||
        request.headers["transfer-encoding"] !== undefined) {
      response.writeHead(404, { connection: "close" }).end();
      return;
    }
    const requestIdentity = `${request.method} ${request.url}`;
    successfulRequests.set(requestIdentity, (successfulRequests.get(requestIdentity) ?? 0) + 1);
    response.writeHead(200, {
      connection: "close",
      "content-length": fixture.bytes.length,
      "content-type": fixture.media,
    }).end(request.method === "HEAD" ? undefined : fixture.bytes);
  });
  server.requestTimeout = PRODUCT_REQUEST_DEADLINE_MS;
  server.headersTimeout = PRODUCT_REQUEST_DEADLINE_MS;
  server.listen(UPSTREAM_PORT, "127.0.0.1");
  await once(server, "listening");
  return {
    forecast,
    current,
    widgets,
    maps,
    server,
    successfulRequests: (path, method = "GET") => successfulRequests.get(`${method} ${path}`) ?? 0,
    // switch only the disposable upstream from the HTTP oracle to the full rendered forecast
    useBrowserForecast() {
      const generatedAt = widgets.daily.generatedAt;
      bodies.set(FORECAST_PATH, {
        bytes: Buffer.from(JSON.stringify(widgets.daily)), media: "application/json",
      });
      bodies.set(TIDES_PATH, {
        bytes: Buffer.from(JSON.stringify({ data: [], generatedAt, site: widgets.daily.site })),
        media: "application/json",
      });
      bodies.set(FORECAST_OBSERVATIONS_PATH, {
        bytes: Buffer.from(JSON.stringify({ data: [], generatedAt })), media: "application/json",
      });
      bodies.set(SOLAR_CLOUD_EVIDENCE_PATH, {
        bytes: Buffer.from(JSON.stringify({
          contractVersion: "solar-cloud-evidence/v1", evidence: null, generatedAt,
        })),
        media: "application/json",
      });
      return generatedAt;
    },
  };
}

// prove the ordinary unprojected current filter preserves bytes and upstream HEAD
async function requireCurrentProxy(upstream) {
  const expected = Buffer.from(JSON.stringify(upstream.current));
  const getBefore = upstream.successfulRequests(CURRENT_FILTER_PATH);
  const headBefore = upstream.successfulRequests(CURRENT_FILTER_PATH, "HEAD");
  const cache = "public, max-age=15, s-maxage=30, stale-while-revalidate=30";
  const response = await exchangePublic(CURRENT_FILTER_PATH);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("content-type"), "application/json");
  assert.equal(response.headers.get("cache-control"), cache);
  assert.equal(response.headers.get("vary"), "Accept");
  assert.deepEqual(response.bytes, expected);
  assert.equal(Number(response.headers.get("content-length")), expected.byteLength);
  const head = await exchangePublic(CURRENT_FILTER_PATH, { method: "HEAD" });
  assert.equal(head.status, 200);
  assert.equal(head.headers.get("content-type"), "application/json");
  assert.equal(head.headers.get("cache-control"), cache);
  assert.equal(head.headers.get("vary"), "Accept");
  assert.equal(head.bytes.byteLength, 0);
  assert.equal(Number(head.headers.get("content-length")), expected.byteLength);
  assert.equal(upstream.successfulRequests(CURRENT_FILTER_PATH), getBefore + 1);
  assert.equal(upstream.successfulRequests(CURRENT_FILTER_PATH, "HEAD"), headBefore + 1);
}

// prove public forecast projection across the original administrator bootstrap defaults
async function requireForecastProjection(upstream, enabled) {
  const before = upstream.successfulRequests(FORECAST_PATH);
  const response = await exchangePublic(FORECAST_PATH);
  assert.equal(response.status, 200, "weather-web public forecast status");
  assert.equal(response.headers.get("content-type"), "application/json; charset=utf-8");
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(response.headers.get("vary"), "Accept");
  assert.ok(response.body.endsWith("\n"), "weather-web forecast must retain the original LF");
  const document = JSON.parse(response.body);
  const settings = { version: 1, temperature: enabled, wind: enabled, rain: enabled };
  assert.deepEqual(document.adjustmentSettings, settings);
  assert.equal(document.data.length, 1);
  const row = document.data[0];
  assert.deepEqual(row.metrics, upstream.forecast.data[0].metrics);
  assert.deepEqual(row.provenance, upstream.forecast.data[0].provenance);
  const state = enabled ? "active" : "disabled";
  assert.equal(document.adjustmentRuntime.state, state);
  assert.equal(document.temperatureAdjustmentRuntime.state, state);
  assert.equal(document.rainAdjustmentRuntime.state, state);
  assert.equal(row.adjustment.state, state);
  assert.equal(row.temperatureAdjustment.state, state);
  assert.equal(row.rainAdjustment.state, state);
  // retain exact predecessor bytes when all three correction switches are enabled
  if (enabled) {
    assert.equal(response.body, `${JSON.stringify({ ...upstream.forecast, adjustmentSettings: settings })}\n`);
    assert.equal(row.adjustment.adjustedMetrics.windSpeedMps, 4);
    assert.equal(row.temperatureAdjustment.correctedTemperatureC, 13);
    assert.equal(row.rainAdjustment.correctedPrecipitationMm, 1.5);
  } else {
    assert.equal(row.adjustment.adjustedMetrics?.windSpeedMps, undefined);
    assert.equal(row.temperatureAdjustment.correctedTemperatureC, null);
    assert.equal(row.rainAdjustment.correctedPrecipitationMm, null);
  }
  // projected HEAD must fetch the same representation but return no downstream body
  const head = await exchangePublic(FORECAST_PATH, { method: "HEAD" });
  assert.equal(head.status, 200);
  assert.equal(head.body, "");
  assert.equal(Number(head.headers.get("content-length")), Buffer.byteLength(response.body));
  assert.ok(upstream.successfulRequests(FORECAST_PATH) >= before + 2,
    "weather-web GET and projected HEAD did not both reach the fixture");
}

// prove the actual rain collection projection and complete projected HEAD
async function requireRainCollectionProjection(upstream, enabled) {
  const before = upstream.successfulRequests(RAIN_COLLECTION_PATH);
  const expected = `${JSON.stringify({
    data: { modelEnabled: enabled, qualificationEnabled: false, receipts: 1 },
  })}\n`;
  const response = await exchangePublic(RAIN_COLLECTION_PATH);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("content-type"), "application/json; charset=utf-8");
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(response.headers.get("vary"), "Accept");
  assert.equal(response.body, expected);
  const head = await exchangePublic(RAIN_COLLECTION_PATH, { method: "HEAD" });
  assert.equal(head.status, 200);
  assert.equal(head.bytes.byteLength, 0);
  assert.equal(Number(head.headers.get("content-length")), Buffer.byteLength(expected));
  assert.equal(upstream.successfulRequests(RAIN_COLLECTION_PATH), before + 2);
}

// compare all three real widget routes with the original compiled projection and actual receipt
async function requireWidgetProjections(upstream) {
  const settings = { version: 1, temperature: true, wind: true, rain: true };
  const cases = [
    [1, DAILY_WIDGET_UPSTREAM, upstream.widgets.daily, projectWidgetForecast, 24],
    [2, DAILY_WIDGET_UPSTREAM, upstream.widgets.daily, projectWidgetForecastV2, 24],
    [3, OVERNIGHT_WIDGET_UPSTREAM, upstream.widgets.overnight, projectWidgetForecastV3, 31],
  ];
  // pass each version's complete upstream population through the native process
  for (const [version, upstreamPath, forecast, project, hourCount] of cases) {
    const path = `/api/v${version}/sites/ballydidean/widget-forecast`;
    const before = upstream.successfulRequests(upstreamPath);
    const requestStarted = Date.now();
    const response = await exchangePublic(path);
    const requestFinished = Date.now();
    assert.equal(response.status, 200, `weather-web widget v${version} status`);
    assert.equal(response.headers.get("content-type"), "application/json; charset=utf-8");
    assert.equal(response.headers.get("cache-control"), "no-store");
    const snapshot = JSON.parse(response.body);
    const receivedAt = Date.parse(snapshot.receivedAt);
    assert.ok(receivedAt >= requestStarted && receivedAt <= requestFinished,
      `weather-web widget v${version} did not use the actual request receipt clock`);
    const expected = project({ ...forecast, adjustmentSettings: settings }, snapshot.receivedAt);
    assert.deepEqual(snapshot, expected, `weather-web widget v${version} projection`);
    assert.equal(response.body, `${JSON.stringify(expected)}\n`);
    assert.equal(snapshot.schemaVersion, `weather-widget/v${version}`);
    assert.equal(snapshot.hours.length, hourCount);
    assert.ok(Buffer.byteLength(response.body) <= WIDGET_FORECAST_MAX_BYTES);
    // require the ordinary projected HEAD to retain the complete representation length
    const head = await exchangePublic(path, { method: "HEAD" });
    assert.equal(head.status, 200);
    assert.equal(head.body, "");
    assert.equal(Number(head.headers.get("content-length")), Buffer.byteLength(response.body));
    assert.ok(upstream.successfulRequests(upstreamPath) >= before + 2,
      `weather-web widget v${version} did not fetch the expected GET and HEAD source`);
  }
}

// prove ordinary map frame caching, head projection and disposable usage accounting
async function requireMapProjection(upstream) {
  const history = upstream.maps.history;
  const forecast = upstream.maps.forecast;
  const first = await exchangePublic(history.path);
  assert.equal(first.status, 200);
  assert.equal(first.headers.get("content-type"), "image/png");
  assert.equal(first.headers.get("x-weather-tile-cache"), "miss");
  assert.match(first.headers.get("cache-control"), /immutable/u);
  assert.deepEqual(first.bytes, MAP_PNG);
  const cached = await exchangePublic(history.path);
  assert.equal(cached.status, 200);
  assert.equal(cached.headers.get("x-weather-tile-cache"), "hit");
  assert.deepEqual(cached.bytes, MAP_PNG);
  assert.equal(upstream.successfulRequests(history.upstreamPath), 1);

  const head = await exchangePublic(forecast.path, { method: "HEAD" });
  assert.equal(head.status, 200);
  assert.equal(head.headers.get("x-weather-tile-cache"), "miss");
  assert.equal(head.headers.get("cache-control"), "no-store");
  assert.equal(Number(head.headers.get("content-length")), MAP_PNG.byteLength);
  assert.equal(head.bytes.byteLength, 0);
  const retained = await exchangePublic(forecast.path);
  assert.equal(retained.status, 200);
  assert.equal(retained.headers.get("x-weather-tile-cache"), "hit");
  assert.equal(retained.headers.get("cache-control"), "no-store");
  assert.deepEqual(retained.bytes, MAP_PNG);
  assert.equal(upstream.successfulRequests(forecast.upstreamPath), 1);

  const usage = JSON.parse(await readFile(FIXTURE_USAGE_PATH, "utf8"));
  assert.equal(usage.dayUnits, 2);
  assert.equal(usage.monthUnits, 2);
}

// require one completed response status without exposing its private body or headers
function requireAdminStatus(response, status, label) {
  assert.equal(response.status, status, `weather-web administrator ${label} status`);
}

// exercise the normal administrator lifecycle using only disposable local state
async function requireAdminLifecycle() {
  const bootstrap = await exchangePublic("/api/v1/admin/bootstrap", {
    body: JSON.stringify({ password: FIXTURE_PASSWORD }),
    headers: {
      "content-type": "application/json",
      "x-weather-admin-bootstrap": FIXTURE_BOOTSTRAP_TOKEN,
    },
    method: "POST",
  });
  requireAdminStatus(bootstrap, 201, "bootstrap");

  const login = await exchangePublic("/admin/login", {
    body: new URLSearchParams({ password: FIXTURE_PASSWORD }),
    headers: {
      "content-type": "application/x-www-form-urlencoded",
      "x-forwarded-proto": "https",
    },
    method: "POST",
  });
  requireAdminStatus(login, 303, "login");
  assert.equal(login.headers.get("location"), "/admin");
  const cookieHeader = login.headers.get("set-cookie") ?? "";
  const cookie = cookieHeader.split(";", 1)[0];
  // do not put the generated test session in an assertion diagnostic
  assert.ok(/^weather_admin_session=[A-Za-z0-9_-]{43}$/u.test(cookie),
    "weather-web administrator login did not issue the expected session cookie");
  // require the predecessor's ordinary secure session attributes
  for (const attribute of ["HttpOnly", "Max-Age=43200", "SameSite=None", "Secure", "Partitioned"]) {
    assert.ok(cookieHeader.split(";").some((part) => part.trim() === attribute),
      `weather-web administrator session omitted ${attribute}`);
  }

  const settings = await exchangePublic(ADMIN_SETTINGS_PATH, { headers: { cookie } });
  requireAdminStatus(settings, 200, "settings read");
  assert.deepEqual(JSON.parse(settings.body), {
    data: { version: 1, temperature: true, wind: true, rain: true },
  });

  const logout = await exchangePublic("/admin/logout", {
    headers: { cookie, "x-forwarded-proto": "https" },
    method: "POST",
  });
  requireAdminStatus(logout, 303, "logout");
  assert.equal(logout.headers.get("location"), "/admin");
  assert.ok((logout.headers.get("set-cookie") ?? "").split(";")
    .some((part) => part.trim() === "Max-Age=0"),
  "weather-web administrator logout did not expire the session");

  const afterLogout = await exchangePublic(ADMIN_SETTINGS_PATH, { headers: { cookie } });
  requireAdminStatus(afterLogout, 401, "read after logout");
}

// prove invalid worker grammar before configuration or database startup
function requireWorkerArgumentRefusal(worker, repository) {
  const result = spawnSync("/usr/bin/env", ["-i", worker, "--watch"], {
    cwd: repository,
    encoding: "utf8",
    maxBuffer: 64 * 1024,
    stdio: ["ignore", "pipe", "pipe"],
    timeout: WORKER_DEADLINE_MS,
  });

  // reject spawn and deadline failures separately
  if (result.error !== undefined) {
    throw result.error;
  }
  // require an ordinary process exit
  if (result.signal !== null) {
    throw new Error(`weather-worker argument check ended by ${result.signal}`);
  }
  // require the candidate's exact argument-only refusal
  if (
    result.status !== 1 ||
    result.stdout !== "" ||
    result.stderr !== EXPECTED_WORKER_DIAGNOSTIC
  ) {
    throw new Error(
      `weather-worker returned an unexpected argument refusal: status=${result.status} ` +
        `stdout=${JSON.stringify(result.stdout)} stderr=${JSON.stringify(result.stderr)}`,
    );
  }
}

// run both candidates after namespace isolation is proven
async function runInner(
  web,
  worker,
  fixture,
  repository,
  hostNetworkNamespace,
  hostUserNamespace,
  hostMountNamespace,
  browserSmoke,
) {
  const networkNamespace = await readlink("/proc/self/ns/net");
  const userNamespace = await readlink("/proc/self/ns/user");
  const mountNamespace = await readlink("/proc/self/ns/mnt");

  // refuse any host network, user, or mount namespace
  if (
    networkNamespace === hostNetworkNamespace ||
    userNamespace === hostUserNamespace ||
    mountNamespace === hostMountNamespace
  ) {
    throw new Error("candidate smoke requires private network, user, and mount namespaces");
  }
  requireCommand("mount", ["--bind", join(fixture, "var-lib"), "/var/lib"]);
  requireCommand("mount", ["--bind", join(fixture, "run"), "/run"]);
  requireCommand("ip", ["link", "set", "lo", "up"]);

  const upstream = await startProductUpstream();
  const stderr = [];
  const child = spawn(
    "/usr/bin/env",
    [
      "-i",
      `PORT=${PORT}`,
      "NODE_ENV=development",
      "WEATHER_RELEASE=development",
      "WEATHER_WEB_REVISION=development",
      `WEATHER_API_ORIGIN=http://127.0.0.1:${UPSTREAM_PORT}`,
      "WEATHER_ADJUSTMENT_EVIDENCE_ROOT=/var/lib/weather/xweather/adjustment-evidence",
      "WEATHER_ADMIN_AUTH_PATH=/var/lib/weather/xweather/admin-auth.json",
      "WEATHER_ADMIN_BOOTSTRAP_TOKEN_PATH=/run/secrets/weather_admin_bootstrap_token",
      "WEATHER_PROPERTY_SENSOR_LAYOUT_PATH=/var/lib/weather/xweather/property-sensor-layout.json",
      `WEATHER_SITE_CONFIG_PATH=${join(repository, "config/sites/ballydidean.json")}`,
      "WEATHER_XWEATHER_CLIENT_ID_FILE=/run/secrets/weather_xweather_client_id",
      "WEATHER_XWEATHER_CLIENT_SECRET_FILE=/run/secrets/weather_xweather_client_secret",
      `WEATHER_XWEATHER_MAP_ORIGIN=http://127.0.0.1:${UPSTREAM_PORT}`,
      `WEATHER_XWEATHER_USAGE_PATH=${FIXTURE_USAGE_PATH}`,
      web,
    ],
    { cwd: repository, stdio: ["ignore", "ignore", "pipe"] },
  );
  child.stderr.setEncoding("utf8");
  // retain bounded startup diagnostics for failures
  child.stderr.on("data", (chunk) => stderr.push(chunk));

  // serve and stop the public candidate before checking worker grammar
  try {
    const response = await awaitForecastShell(child, stderr);
    requireForecastShell(response);
    await requireCurrentProxy(upstream);
    await requireForecastProjection(upstream, false);
    await requireRainCollectionProjection(upstream, false);
    await requireAdminLifecycle();
    await requireForecastProjection(upstream, true);
    await requireRainCollectionProjection(upstream, true);
    await requireWidgetProjections(upstream);
    await requireMapProjection(upstream);
    // launch the optional rendered workflow only after private isolation and fixture bootstrap
    if (browserSmoke) {
      const { requireNativeAdminBrowser } = await import("./native-web-worker-candidate-browser.mjs");
      const forecastClock = upstream.useBrowserForecast();
      await requireNativeAdminBrowser(`http://127.0.0.1:${PORT}`, FIXTURE_PASSWORD, forecastClock);
    }

    // use the production service-manager signal
    if (!child.kill("SIGTERM")) {
      throw new Error("weather-web rejected SIGTERM");
    }
    const exit = await awaitExit(child, DRAIN_DEADLINE_MS, "weather-web drain");

    // require coordinated shutdown rather than signal termination
    if (exit.code !== 0 || exit.signal !== null) {
      throw new Error(
        `weather-web did not drain cleanly: code=${exit.code} signal=${exit.signal} ${stderr.join("")}`,
      );
    }
  } finally {
    // contain every web failure inside the namespace
    if (child.exitCode === null && child.signalCode === null) {
      child.kill("SIGKILL");
      // ignore only cleanup after a retained failure
      await awaitExit(child, 2_000, "weather-web cleanup").catch(() => undefined);
    }
    // dispose the private fixture server after the web child drains or is killed
    upstream.server.closeAllConnections();
    await new Promise((resolveClose) => upstream.server.close(resolveClose));
  }

  requireWorkerArgumentRefusal(worker, repository);
}

// create disposable fixed-path inputs before namespace entry
async function runOuter(webArgument, workerArgument, browserSmoke) {
  const web = resolve(webArgument);
  const worker = resolve(workerArgument);
  await access(web, fsConstants.X_OK);
  await access(worker, fsConstants.X_OK);
  const fixture = await mkdtemp(join(tmpdir(), "weather-native-web-worker-smoke-"));
  let child;

  // retain all fixture and namespace cleanup in the outer owner
  try {
    await mkdir(join(fixture, "run", "secrets"), { recursive: true });
    await writeFile(join(fixture, "run", "secrets", "weather_admin_bootstrap_token"),
      FIXTURE_BOOTSTRAP_TOKEN, { flag: "wx", mode: 0o600 });
    await writeFile(join(fixture, "run", "secrets", "weather_xweather_client_id"),
      FIXTURE_MAP_CLIENT, { flag: "wx", mode: 0o600 });
    await writeFile(join(fixture, "run", "secrets", "weather_xweather_client_secret"),
      FIXTURE_MAP_SECRET, { flag: "wx", mode: 0o600 });
    await mkdir(join(fixture, "var-lib", "weather", "xweather", "adjustment-evidence"), {
      recursive: true,
    });
    const hostNetworkNamespace = await readlink("/proc/self/ns/net");
    const hostUserNamespace = await readlink("/proc/self/ns/user");
    const hostMountNamespace = await readlink("/proc/self/ns/mnt");
    child = spawn(
      "unshare",
      [
        "-Urnm",
        "--propagation",
        "private",
        "--",
        process.execPath,
        SCRIPT_PATH,
        "--inner",
        web,
        worker,
        fixture,
        REPOSITORY_ROOT,
        hostNetworkNamespace,
        hostUserNamespace,
        hostMountNamespace,
        ...(browserSmoke ? ["--browser"] : []),
      ],
      { detached: true, stdio: ["ignore", "pipe", "pipe"] },
    );
    const stdout = [];
    const stderr = [];
    // retain isolated output for failure reporting
    child.stdout.on("data", (chunk) => stdout.push(chunk));
    // retain isolated diagnostics for failure reporting
    child.stderr.on("data", (chunk) => stderr.push(chunk));
    const exit = await awaitExit(
      child, browserSmoke ? OUTER_DEADLINE_MS + 30_000 : OUTER_DEADLINE_MS, "isolated candidate smoke",
    );

    // expose private diagnostics only on failure
    if (exit.code !== 0 || exit.signal !== null) {
      throw new Error(
        `isolated candidate smoke failed: code=${exit.code} signal=${exit.signal}\n` +
          Buffer.concat(stderr).toString("utf8") +
          Buffer.concat(stdout).toString("utf8"),
      );
    }
    process.stdout.write(SUCCESS);
    // distinguish the additional actual rendered proof from the ordinary HTTP smoke
    if (browserSmoke) {
      process.stdout.write("native-web-worker-candidate-browser: desktop and mobile admin/forecast ok\n");
    }
  } finally {
    // terminate the complete private group after failure or deadline
    if (child !== undefined && child.exitCode === null && child.signalCode === null) {
      process.kill(-child.pid, "SIGKILL");
      // ignore only cleanup after the retained result
      await awaitExit(child, 2_000, "isolated cleanup").catch(() => undefined);
    }
    await rm(fixture, { force: true, recursive: true });
  }
}

// select the namespace worker without candidate fixture modes
if (process.argv[2] === "--inner") {
  // require all isolated ownership inputs
  if (process.argv.length !== 10 &&
      (process.argv.length !== 11 || process.argv[10] !== "--browser")) {
    throw new Error("private namespace smoke arguments are incomplete");
  }
  const [
    ,
    ,
    ,
    web,
    worker,
    fixture,
    repository,
    hostNetworkNamespace,
    hostUserNamespace,
    hostMountNamespace,
    browserMode,
  ] = process.argv;
  await runInner(
    web,
    worker,
    fixture,
    repository,
    hostNetworkNamespace,
    hostUserNamespace,
    hostMountNamespace,
    browserMode === "--browser",
  );
} else {
  const web = process.argv[2];
  const worker = process.argv[3];

  // require both prebuilt candidate artifacts
  const browserMode = process.argv[4];
  if (web === undefined || worker === undefined ||
      (process.argv.length !== 4 && (process.argv.length !== 5 || browserMode !== "--browser"))) {
    throw new Error(
      `usage: ${process.argv[1]} /path/to/weather-web /path/to/weather-worker [--browser]`,
    );
  }
  await runOuter(web, worker, browserMode === "--browser");
}
