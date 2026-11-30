#!/usr/bin/env node

import { createHash } from "node:crypto";
import { constants } from "node:fs";
import { open, realpath } from "node:fs/promises";
import { createServer } from "node:http";
import { pathToFileURL } from "node:url";

export const OPEN_METEO_CURRENT_CASSETTE_VERSION =
  "weather-native-open-meteo-current-cassette/v1";
export const OPEN_METEO_CURRENT_CASSETTE_EVENT_VERSION =
  "weather-native-open-meteo-current-cassette-event/v1";
export const OPEN_METEO_CURRENT_CASSETTE_RECEIPT_VERSION =
  "weather-native-open-meteo-current-cassette-receipt/v1";

const CONFIG_PATH = "/run/weather-benchmark/cassette.json";
const PRODUCTION_HOST = "0.0.0.0";
const PRODUCTION_PORT = 3002;
const PRODUCTION_HOLD_TIMEOUT_MS = 5_000;
const MAX_HOLD_TIMEOUT_MS = 9_000;
const MAX_CONFIG_BYTES = 4_096;
const MAX_RESPONSE_BODY_BYTES = 4_096;
const FIXTURE_ID_PATTERN = /^rust-rewrite-[0-9a-f]{16}$/u;
const LIFECYCLE_ID_PATTERN = /^rust-rewrite-[0-9a-f]{16}:[0-9a-f]{32}$/u;
const SOURCE_ID_PATTERN = /^[1-9]\d{0,18}$/u;
const VALID_AT_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:00\.000Z$/u;
const MAX_SIGNED_BIGINT = 9_223_372_036_854_775_807n;
const CONFIG_KEYS = Object.freeze([
  "contractVersion",
  "fixtureId",
  "latitude",
  "lifecycleId",
  "longitude",
  "sourceId",
  "timezone",
  "validAt",
]);
const CURRENT_VARIABLES = Object.freeze([
  "temperature_2m",
  "apparent_temperature",
  "relative_humidity_2m",
  "precipitation",
  "cloud_cover",
  "wind_speed_10m",
  "wind_gusts_10m",
  "wind_direction_10m",
  "surface_pressure",
]);
const EXACT_SITE = Object.freeze({
  latitude: 47.950429954185445,
  longitude: -122.42797012608193,
  timezone: "America/Los_Angeles",
});
const METRIC_UNITS = Object.freeze({
  apparent_temperature: "°C",
  cloud_cover: "%",
  precipitation: "mm",
  relative_humidity_2m: "%",
  surface_pressure: "hPa",
  temperature_2m: "°C",
  time: "iso8601",
  wind_direction_10m: "°",
  wind_gusts_10m: "m/s",
  wind_speed_10m: "m/s",
});
const FORBIDDEN_REQUEST_HEADERS = Object.freeze([
  "authorization",
  "cookie",
  "forwarded",
  "proxy-connection",
  "proxy-authorization",
  "via",
  "x-api-key",
  "x-auth-token",
  "x-forwarded-for",
  "x-forwarded-host",
  "x-forwarded-proto",
]);

// create one classified cassette failure
function fail(code, message) {
  const error = new Error(message);
  error.code = code;
  return error;
}

// require one cassette invariant
function requireInvariant(condition, code, message) {
  // reject invalid cassette evidence
  if (!condition) {
    throw fail(code, message);
  }
}

// sort one json value recursively
function canonicalize(value) {
  // preserve arrays in source order
  if (Array.isArray(value)) {
    return value.map(canonicalize);
  }
  // preserve scalar values
  if (value === null || typeof value !== "object") {
    return value;
  }
  const output = {};
  // sort record keys exactly
  for (const key of Object.keys(value).sort()) {
    output[key] = canonicalize(value[key]);
  }
  return output;
}

// encode one canonical json document
function canonicalBytes(value) {
  return Buffer.from(`${JSON.stringify(canonicalize(value))}\n`, "utf8");
}

// hash one retained byte sequence
function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

// compare one exact record shape
function hasExactKeys(value, keys) {
  return value !== null
    && typeof value === "object"
    && !Array.isArray(value)
    && JSON.stringify(Object.keys(value).sort())
      === JSON.stringify([...keys].sort());
}

// calculate the provider offset at one fixed instant
function offsetSeconds(validAt, timezone) {
  const instant = new Date(validAt);
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      day: "2-digit",
      hour: "2-digit",
      hourCycle: "h23",
      minute: "2-digit",
      month: "2-digit",
      second: "2-digit",
      timeZone: timezone,
      year: "numeric",
    }).formatToParts(instant).filter(
      // retain only calendar fields
      (part) => part.type !== "literal",
    ).map(
      // bind one unique field value
      (part) => [part.type, Number(part.value)],
    ),
  );
  const localAsUtc = Date.UTC(
    parts.year,
    parts.month - 1,
    parts.day,
    parts.hour,
    parts.minute,
    parts.second,
  );
  return (localAsUtc - instant.getTime()) / 1_000;
}

// format one provider-local current timestamp
function providerLocalMinute(validAt, timezone) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      day: "2-digit",
      hour: "2-digit",
      hourCycle: "h23",
      minute: "2-digit",
      month: "2-digit",
      timeZone: timezone,
      year: "numeric",
    }).formatToParts(new Date(validAt)).filter(
      // retain only calendar fields
      (part) => part.type !== "literal",
    ).map(
      // bind one formatted field
      (part) => [part.type, part.value],
    ),
  );
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
}

// validate one closed cassette configuration
export function validateOpenMeteoCurrentCassetteConfig(value) {
  requireInvariant(
    hasExactKeys(value, CONFIG_KEYS)
      && value.contractVersion === OPEN_METEO_CURRENT_CASSETTE_VERSION
      && typeof value.fixtureId === "string"
      && FIXTURE_ID_PATTERN.test(value.fixtureId)
      && typeof value.lifecycleId === "string"
      && LIFECYCLE_ID_PATTERN.test(value.lifecycleId)
      && value.lifecycleId.startsWith(`${value.fixtureId}:`)
      && typeof value.sourceId === "string"
      && SOURCE_ID_PATTERN.test(value.sourceId)
      && BigInt(value.sourceId) <= MAX_SIGNED_BIGINT
      && Object.is(value.latitude, EXACT_SITE.latitude)
      && Object.is(value.longitude, EXACT_SITE.longitude)
      && value.timezone === EXACT_SITE.timezone
      && typeof value.validAt === "string"
      && VALID_AT_PATTERN.test(value.validAt)
      && Number.isFinite(Date.parse(value.validAt))
      && new Date(value.validAt).toISOString() === value.validAt,
    "cassette.config",
    "Open-Meteo current cassette configuration differs",
  );
  // prove the configured timezone is implemented
  try {
    new Intl.DateTimeFormat("en", { timeZone: value.timezone }).format(
      new Date(value.validAt),
    );
  } catch (cause) {
    throw fail("cassette.config", `cassette timezone is invalid: ${cause.message}`);
  }
  return Object.freeze({ ...value });
}

// build the exact installed-provider query
export function expectedOpenMeteoCurrentQuery(config) {
  const validated = validateOpenMeteoCurrentCassetteConfig(config);
  return Object.freeze({
    latitude: String(validated.latitude),
    longitude: String(validated.longitude),
    current: CURRENT_VARIABLES.join(","),
    temperature_unit: "celsius",
    wind_speed_unit: "ms",
    precipitation_unit: "mm",
    timezone: validated.timezone,
  });
}

// build the one deterministic provider response
export function buildOpenMeteoCurrentFixture(config) {
  const validated = validateOpenMeteoCurrentCassetteConfig(config);
  const payload = {
    current: {
      apparent_temperature: 11.8,
      cloud_cover: 35,
      interval: 900,
      precipitation: 0,
      relative_humidity_2m: 72,
      surface_pressure: 1015.4,
      temperature_2m: 12.4,
      time: providerLocalMinute(validated.validAt, validated.timezone),
      wind_direction_10m: 240,
      wind_gusts_10m: 4.6,
      wind_speed_10m: 2.8,
    },
    current_units: { ...METRIC_UNITS, interval: "seconds" },
    elevation: 32,
    generationtime_ms: 0,
    latitude: 47.95043,
    longitude: -122.42797,
    timezone: validated.timezone,
    timezone_abbreviation: "fixture",
    utc_offset_seconds: offsetSeconds(validated.validAt, validated.timezone),
  };
  const body = canonicalBytes(payload);
  return Object.freeze({
    body,
    bodySha256: sha256(body),
    normalizedRecord: Object.freeze({
      apparentTemperatureC: 11.8,
      cloudCoverPercent: 35,
      precipitationMm: 0,
      pressureHpa: 1015.4,
      relativeHumidityPercent: 72,
      sourceId: validated.sourceId,
      sourceKind: "model_current",
      temperatureC: 12.4,
      upstreamElevationM: 32,
      upstreamModel: "best_match",
      upstreamTimezone: validated.timezone,
      validAt: validated.validAt,
      windDirectionDegrees: 240,
      windGustMps: 4.6,
      windSpeedMps: 2.8,
    }),
    payload: Object.freeze(payload),
  });
}

// validate the one credential-free provider request
function validateRequest(request, config) {
  // reject credential-bearing and proxy request headers
  for (const name of FORBIDDEN_REQUEST_HEADERS) {
    requireInvariant(
      request.headers[name] === undefined,
      "cassette.request",
      "cassette request included proxy or credential-bearing headers",
    );
  }
  requireInvariant(
    request.method === "GET"
      && request.headers["transfer-encoding"] === undefined
      && [undefined, "0"].includes(request.headers["content-length"]),
    "cassette.request",
    "cassette request method or body framing differs",
  );
  let url;
  try {
    url = new URL(request.url ?? "", "http://cassette.invalid");
  } catch {
    throw fail("cassette.request", "cassette request URL is invalid");
  }
  const expected = expectedOpenMeteoCurrentQuery(config);
  const actualKeys = [...url.searchParams.keys()].sort();
  const expectedKeys = Object.keys(expected).sort();
  requireInvariant(
    url.pathname === "/v1/forecast"
      && url.origin === "http://cassette.invalid"
      && url.hash === ""
      && url.username === ""
      && url.password === ""
      && JSON.stringify(actualKeys) === JSON.stringify(expectedKeys)
      && expectedKeys.every(
        // require one unique exact parameter
        (key) => url.searchParams.getAll(key).length === 1
          && url.searchParams.get(key) === expected[key],
      ),
    "cassette.request",
    "cassette request path or query differs",
  );
  return Object.freeze({
    canonicalQuery: new URLSearchParams(
      Object.entries(expected).sort(
        // sort the safe accepted parameter names
        ([left], [right]) => left.localeCompare(right),
      ),
    ).toString(),
    method: "GET",
    path: "/v1/forecast",
    query: expected,
    rawQuery: url.search.slice(1),
  });
}

// create one closed cassette event
function eventRecord(config, kind, sequence, details = {}) {
  return Object.freeze({
    contractVersion: OPEN_METEO_CURRENT_CASSETTE_EVENT_VERSION,
    fixtureId: config.fixtureId,
    kind,
    lifecycleId: config.lifecycleId,
    nativeEligible: false,
    officialTarget: null,
    sequence,
    sourceId: config.sourceId,
    ...details,
  });
}

// start one bounded single-use cassette
async function startCassette({ beforeReady, config, eventWriter, holdTimeoutMs, host, port }) {
  const validated = validateOpenMeteoCurrentCassetteConfig(config);
  requireInvariant(
    typeof beforeReady === "function"
      && typeof eventWriter === "function"
      && typeof host === "string"
      && Number.isSafeInteger(port)
      && port >= 0
      && port <= 65_535
      && Number.isSafeInteger(holdTimeoutMs)
      && holdTimeoutMs >= 1
      && holdTimeoutMs <= MAX_HOLD_TIMEOUT_MS,
    "cassette.adapters",
    "cassette listener adapters differ",
  );
  const fixture = buildOpenMeteoCurrentFixture(validated);
  const expectedQuery = expectedOpenMeteoCurrentQuery(validated);
  requireInvariant(
    fixture.body.length <= MAX_RESPONSE_BODY_BYTES,
    "cassette.response-body",
    "cassette response body exceeded its fixed bound",
  );
  const expectedQuerySha256 = sha256(canonicalBytes(expectedQuery));
  let sequence = 0;
  let state = "starting";
  let acceptedRequest = null;
  let acceptedResponse = null;
  let holdTimer = null;
  let terminalResolve;
  const terminal = new Promise((resolve) => {
    terminalResolve = resolve;
  });
  const events = [];

  // emit one bounded event
  function emit(kind, details = {}) {
    const event = eventRecord(validated, kind, sequence, details);
    sequence += 1;
    events.push(event);
    eventWriter(event);
    return event;
  }

  // close the listener once
  function closeListener() {
    // stop admitting requests without interrupting an accepted response
    if (server.listening) {
      server.close();
    }
  }

  // fail without exposing rejected request material
  function rejectCassette(reason, response = null) {
    // retain only the first terminal failure
    if (state === "failed" || state === "finished") {
      // close any raced request without adding evidence after terminal state
      if (response !== null && !response.writableEnded) {
        response.destroy();
      }
      return false;
    }
    state = "failed";
    // cancel the accepted response deadline
    if (holdTimer !== null) {
      clearTimeout(holdTimer);
      holdTimer = null;
    }
    emit("failure", { reason });
    // return one fixed rejection body
    if (response !== null && !response.headersSent) {
      const body = Buffer.from('{"error":"cassette_request_rejected"}\n', "utf8");
      response.writeHead(400, {
        "Cache-Control": "no-store",
        "Content-Length": String(body.length),
        "Content-Type": "application/json; charset=utf-8",
      });
      response.end(body);
    }
    // terminate a distinct accepted response on any lifecycle failure
    if (acceptedResponse !== null
      && acceptedResponse !== response
      && !acceptedResponse.writableEnded) {
      acceptedResponse.destroy();
    }
    closeListener();
    terminalResolve(Object.freeze({ events: Object.freeze([...events]), status: "failed" }));
    return true;
  }

  const server = createServer((request, response) => {
    // reject every request after the one accepted request
    if (state !== "ready") {
      rejectCassette("request-out-of-order", response);
      return;
    }
    let requestEvidence;
    try {
      requestEvidence = validateRequest(request, validated);
    } catch {
      rejectCassette("request-mismatch", response);
      return;
    }
    state = "awaiting-release";
    acceptedRequest = requestEvidence;
    acceptedResponse = response;
    emit("request-accepted", {
      expectedQuerySha256,
      request: requestEvidence,
      validAt: validated.validAt,
    });
    // fail if the accepted client abandons an incomplete response
    response.once("close", () => {
      // preserve the successfully finished response lifecycle
      if (state !== "finished" && !response.writableFinished) {
        rejectCassette("response-closed");
      }
    });
    // bound the instrumentation hold below the provider timeout
    holdTimer = setTimeout(() => {
      rejectCassette("hold-timeout");
    }, holdTimeoutMs);
  });

  // fail one listener error
  server.on("error", () => {
    rejectCassette("listener-error");
  });

  // await the exact listener admission
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, () => {
      server.off("error", reject);
      resolve();
    });
  });
  const address = server.address();
  requireInvariant(
    address !== null && typeof address !== "string",
    "cassette.listener",
    "cassette listener address differs",
  );
  state = "ready";
  const session = Object.freeze({
    address: Object.freeze({ host, port: address.port }),
    events,
    // release the accepted response once
    release() {
      // fail closed on an early or repeated release
      if (state !== "awaiting-release" || acceptedResponse === null) {
        rejectCassette("release-out-of-order");
        throw fail("cassette.release", "cassette release was early or repeated");
      }
      state = "released";
      clearTimeout(holdTimer);
      holdTimer = null;
      closeListener();
      emit("response-released", { bodySha256: fixture.bodySha256 });
      acceptedResponse.writeHead(200, {
        "Cache-Control": "no-store",
        "Content-Length": String(fixture.body.length),
        "Content-Type": "application/json; charset=utf-8",
      });
      acceptedResponse.end(fixture.body, () => {
        // finish only after all response bytes flush
        if (state === "released") {
          state = "finished";
          emit("response-finished", {
            bodyBytes: fixture.body.length,
            bodySha256: fixture.bodySha256,
            status: 200,
          });
          const receipt = Object.freeze({
            contractVersion: OPEN_METEO_CURRENT_CASSETTE_RECEIPT_VERSION,
            fixtureId: validated.fixtureId,
            lifecycleId: validated.lifecycleId,
            nativeEligible: false,
            officialTarget: null,
            request: Object.freeze({
              ...acceptedRequest,
              querySha256: expectedQuerySha256,
            }),
            requestCount: 1,
            response: Object.freeze({
              bodyBytes: fixture.body.length,
              bodySha256: fixture.bodySha256,
              normalizedRecord: fixture.normalizedRecord,
              status: 200,
            }),
            responseFinished: true,
            sourceId: validated.sourceId,
            validAt: validated.validAt,
          });
          emit("terminal-receipt", { receipt });
          closeListener();
          terminalResolve(Object.freeze({
            events: Object.freeze([...events]),
            receipt,
            status: "complete",
          }));
        }
      });
      return true;
    },
    // reject one explicit invalid release
    rejectRelease(reason = "release-out-of-order") {
      return rejectCassette(reason);
    },
    terminal,
  });
  // bind the release control before the controller can observe readiness
  try {
    beforeReady(session);
  } catch (error) {
    rejectCassette("release-binding-failed");
    throw error;
  }
  if (state === "ready") {
    emit("ready", {
      bodySha256: fixture.bodySha256,
      expectedQuery,
      expectedQuerySha256,
      host,
      normalizedRecord: fixture.normalizedRecord,
      port: address.port,
      validAt: validated.validAt,
    });
  }
  return session;
}

// start one loopback-only cassette for isolated tests
export async function startOpenMeteoCurrentCassetteForTest({
  beforeReady = () => {},
  config,
  eventWriter = () => {},
  holdTimeoutMs = 250,
  host = "127.0.0.1",
  port = 0,
}) {
  requireInvariant(
    host === "127.0.0.1" || host === "::1",
    "cassette.test-host",
    "cassette test listener must use loopback",
  );
  return startCassette({ beforeReady, config, eventWriter, holdTimeoutMs, host, port });
}

// read the fixed stable production configuration
async function readProductionConfig() {
  const path = await realpath(CONFIG_PATH);
  requireInvariant(
    path === CONFIG_PATH,
    "cassette.config-path",
    "cassette configuration path differs",
  );
  const handle = await open(
    CONFIG_PATH,
    constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK,
  );
  try {
    const before = await handle.stat();
    const bytes = await handle.readFile();
    const after = await handle.stat();
    requireInvariant(
      before.isFile()
        && before.uid === 10_002
        && before.gid === 10_002
        && before.nlink === 1
        && (before.mode & 0o7777) === 0o400
        && before.size > 0
        && before.size <= MAX_CONFIG_BYTES
        && bytes.length === before.size
        && before.dev === after.dev
        && before.ino === after.ino
        && before.size === after.size
        && before.mtimeMs === after.mtimeMs,
      "cassette.config-file",
      "cassette configuration file differs",
    );
    let value;
    try {
      value = JSON.parse(bytes.toString("utf8"));
    } catch {
      throw fail("cassette.config", "cassette configuration is not JSON");
    }
    requireInvariant(
      bytes.equals(canonicalBytes(value)),
      "cassette.config",
      "cassette configuration is not canonical JSON",
    );
    return validateOpenMeteoCurrentCassetteConfig(value);
  } finally {
    await handle.close();
  }
}

// run the fixed internal cassette process
async function runCli() {
  requireInvariant(
    process.argv.length === 2
      && process.execArgv.every(
        // reserve Node signals without enabling an inspector
        (argument) => !/^--inspect(?:-brk|-port)?(?:=|$)/u.test(argument),
      ),
    "cassette.arguments",
    "Open-Meteo cassette accepts no arguments or inspector",
  );
  const config = await readProductionConfig();
  let releaseOnSignal;
  const cassette = await startCassette({
    // install the production signal handler before publishing the ready event
    beforeReady(session) {
      let signalSeen = false;
      releaseOnSignal = () => {
        try {
          requireInvariant(
            signalSeen === false,
            "cassette.release",
            "cassette release signal repeated",
          );
          signalSeen = true;
          session.release();
        } catch {
          session.rejectRelease("release-out-of-order");
        }
      };
      process.on("SIGUSR2", releaseOnSignal);
    },
    config,
    eventWriter(event) {
      process.stdout.write(canonicalBytes(event));
    },
    holdTimeoutMs: PRODUCTION_HOLD_TIMEOUT_MS,
    host: PRODUCTION_HOST,
    port: PRODUCTION_PORT,
  });
  const outcome = await cassette.terminal;
  process.off("SIGUSR2", releaseOnSignal);
  // fail the container on any incomplete cassette lifecycle
  if (outcome.status !== "complete") {
    process.exitCode = 1;
  }
}

// execute only as the direct production entrypoint
if (process.argv[1] !== undefined
  && import.meta.url === pathToFileURL(process.argv[1]).href) {
  runCli().catch(
    // emit only one bounded startup failure
    (error) => {
      process.stderr.write(`native Open-Meteo cassette failed: ${error.code ?? "cassette.error"}\n`);
      process.exitCode = 1;
    },
  );
}
