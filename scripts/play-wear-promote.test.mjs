import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import test from "node:test";

import {
  promoteWearRelease,
  readWearReleaseLifecycle
} from "../mobile/android/scripts/play-wear-promote.mjs";

const VERSION_CODE = 262850168;
const VERSION_NAME = "0.2.0";
const INTERNAL = "wear:internal";
const PRODUCTION = "wear:production";
const EDIT = "promotion-edit";
const READBACK = "readback-edit";
const INTERNAL_PATH = `edits/${EDIT}/tracks/wear%3Ainternal`;
const PRODUCTION_PATH = `edits/${EDIT}/tracks/wear%3Aproduction`;
const READBACK_PRODUCTION_PATH = `edits/${READBACK}/tracks/wear%3Aproduction`;
const COMMIT_PATH = `edits/${EDIT}:commit?changesInReviewBehavior=ERROR_IF_IN_REVIEW`;
const script = new URL("../mobile/android/scripts/play-wear-promote.mjs", import.meta.url).pathname;

// construct one normalized completed release fixture
function release(name, code, status = "completed") {
  return { name, status, versionCodes: [String(code)] };
}

// clone fixture responses so promoter validation cannot mutate shared state
function clone(value) {
  return value === null ? null : structuredClone(value);
}

// model the exact publisher requests allowed during one production promotion
function playFixture(overrides = {}) {
  const calls = [];
  const internal = {
    track: INTERNAL,
    releases: [release(VERSION_NAME, VERSION_CODE)]
  };
  const initialProduction = {
    track: PRODUCTION,
    releases: []
  };
  const phoneInternal = {
    track: "internal",
    releases: [release("0.1.2", 262850158)]
  };
  const phoneProduction = {
    track: "production",
    releases: [release("0.1.2", 262850158)]
  };
  const state = {
    createCount: 0,
    production: clone(overrides.production ?? initialProduction),
    updated: false
  };
  const configuration = {
    bundles: [{ versionCode: VERSION_CODE }],
    catalog: [phoneInternal, phoneProduction, internal, overrides.production ?? initialProduction],
    failCommit: false,
    failOriginalDelete: false,
    failReadbackDelete: false,
    failReadbackTrack: false,
    invalidEdit: false,
    production: initialProduction,
    putResponse: null,
    readbackCatalog: null,
    source: internal,
    updatedCatalog: null,
    ...overrides
  };

  // serve only the fixed edit, track, validation and commit protocol
  async function request(path, options = {}) {
    calls.push({ path, options });
    const method = options.method ?? "GET";
    // allocate one original edit and one post-commit readback edit
    if (path === "edits" && method === "POST") {
      state.createCount += 1;
      return { id: configuration.invalidEdit ? "../unsafe" : (state.createCount === 1 ? EDIT : READBACK) };
    }
    // provide the original full catalog before mutation
    if (path === `edits/${EDIT}/tracks` && method === "GET") {
      return {
        tracks: clone(state.updated && configuration.updatedCatalog
          ? configuration.updatedCatalog
          : configuration.catalog)
      };
    }
    // bind the source release to its exact internal endpoint
    if (path === INTERNAL_PATH && method === "GET") {
      return clone(configuration.source);
    }
    // expose production before and after the one allowed update
    if (path === PRODUCTION_PATH && method === "GET") {
      return clone(state.updated ? state.production : configuration.production);
    }
    // prove the target bundle was already uploaded by the internal publisher
    if (path === `edits/${EDIT}/bundles` && method === "GET") {
      return { bundles: clone(configuration.bundles) };
    }
    // accept only the exact production track assignment
    if (path === PRODUCTION_PATH && method === "PUT") {
      state.updated = true;
      state.production = clone(options.body);
      return clone(configuration.putResponse ?? state.production);
    }
    // validate the complete edit without another payload
    if (path === `edits/${EDIT}:validate` && method === "POST") {
      return {};
    }
    // commit only with the review-requesting flags
    if (path === COMMIT_PATH && method === "POST") {
      if (configuration.failCommit) {
        throw new Error("bounded commit failure");
      }
      return {};
    }
    // expose all unchanged tracks plus the new target in an independent edit
    if (path === `edits/${READBACK}/tracks` && method === "GET") {
      const defaultCatalog = configuration.catalog.map((track) =>
        track.track === PRODUCTION ? state.production : track);
      return { tracks: clone(configuration.readbackCatalog ?? defaultCatalog) };
    }
    // verify the target from the independent exact endpoint
    if (path === READBACK_PRODUCTION_PATH && method === "GET") {
      if (configuration.failReadbackTrack) {
        throw new Error("bounded readback failure");
      }
      return clone(state.production);
    }
    // clean each private edit only at its permitted lifecycle boundary
    if ((path === `edits/${EDIT}` || path === `edits/${READBACK}`) && method === "DELETE") {
      if ((path === `edits/${EDIT}` && configuration.failOriginalDelete) ||
          (path === `edits/${READBACK}` && configuration.failReadbackDelete)) {
        throw new Error("bounded cleanup failure");
      }
      return null;
    }
    throw new Error(`unexpected fixture request: ${method} ${path}`);
  }

  return { calls, client: { request } };
}

// execute the standard explicitly confirmed promotion
function promote(client) {
  return promoteWearRelease({
    client,
    versionCode: VERSION_CODE,
    versionName: VERSION_NAME,
    consoleConfirmed: true
  });
}

// promote only the exact uploaded wear release and retain every other track
test("Wear production promoter commits one isolated exact track assignment", async () => {
  const fixture = playFixture();
  const receipt = await promote(fixture.client);
  assert.deepEqual(receipt, {
    packageName: "farm.ballydidean.weather",
    track: PRODUCTION,
    versionCode: VERSION_CODE,
    versionName: VERSION_NAME,
    status: "completed",
    committed: true,
    reviewSubmissionRequested: true,
    publicAvailabilityVerified: false
  });
  const writes = fixture.calls.filter((call) => ["POST", "PUT"].includes(call.options.method));
  assert.equal(writes.filter((call) => call.options.method === "PUT").length, 1);
  assert.deepEqual(writes.find((call) => call.options.method === "PUT"), {
    path: PRODUCTION_PATH,
    options: {
      method: "PUT",
      body: {
        track: PRODUCTION,
        releases: [release(VERSION_NAME, VERSION_CODE)]
      }
    }
  });
  assert.equal(fixture.calls.filter((call) => call.path === COMMIT_PATH).length, 1);
  assert.equal(fixture.calls.at(-1).path, `edits/${READBACK}`);
  assert.equal(fixture.calls.at(-1).options.method, "DELETE");
  assert.ok(fixture.calls.every((call) => call.options.media === undefined));
  assert.ok(fixture.calls.every((call) => !/listings|screenshots|apks|upload/iu.test(call.path)));
  assert.ok(fixture.calls.every((call) => call.path !== `edits/${EDIT}` || call.options.method !== "DELETE"));
});

// reject unsafe release inputs and missing console confirmation before any request
test("Wear production promoter validates every operator input before Play access", async () => {
  const invalid = [
    { versionCode: 0, versionName: VERSION_NAME, consoleConfirmed: true },
    { versionCode: VERSION_CODE, versionName: "v0.2.0", consoleConfirmed: true },
    { versionCode: VERSION_CODE, versionName: VERSION_NAME, consoleConfirmed: false },
    { versionCode: VERSION_CODE, versionName: VERSION_NAME, consoleConfirmed: "true" }
  ];
  // exercise independent validation boundaries against a request-counting client
  for (const input of invalid) {
    const calls = [];
    await assert.rejects(
      promoteWearRelease({ client: { request: async (...args) => calls.push(args) }, ...input }),
      /version.?code|version.?name|Console isolation/iu
    );
    assert.equal(calls.length, 0);
  }
});

// ensure the executable checks confirmation before reading or authenticating credentials
test("Wear promotion CLI rejects missing confirmation before credential access", () => {
  const result = spawnSync(process.execPath, [script], {
    encoding: "utf8",
    env: {
      PATH: process.env.PATH,
      VERSION_CODE: String(VERSION_CODE),
      VERSION_NAME,
      PLAY_CONSOLE_CONFIRMED: "false",
      PLAY_SERVICE_ACCOUNT_JSON: "private malformed value"
    }
  });
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /Console isolation/u);
  assert.doesNotMatch(result.stderr, /credential|private malformed/u);
  assert.equal(result.stdout, "");
});

// keep malformed private account material out of executable diagnostics
test("Wear promotion CLI reports a generic credential error after confirmation", () => {
  const result = spawnSync(process.execPath, [script], {
    encoding: "utf8",
    env: {
      PATH: process.env.PATH,
      VERSION_CODE: String(VERSION_CODE),
      VERSION_NAME,
      PLAY_CONSOLE_CONFIRMED: "true",
      PLAY_SERVICE_ACCOUNT_JSON: "private malformed value"
    }
  });
  assert.notEqual(result.status, 0);
  assert.equal(result.stderr, "Play credential is unavailable or invalid\n");
  assert.doesNotMatch(result.stderr, /private malformed/u);
  assert.equal(result.stdout, "");
});

// fail closed on unsafe source, target, bundle and catalog evidence
test("Wear production promoter rejects incomplete or ambiguous Play evidence", async () => {
  const cases = [
    [{ source: { track: INTERNAL, releases: [release("0.1.2", VERSION_CODE)] } }, /exact wear:internal/u],
    [{ source: { track: "internal", releases: [release(VERSION_NAME, VERSION_CODE)] } }, /exact wear:internal/u],
    [{ production: { track: PRODUCTION, releases: [release("old", VERSION_CODE, "inProgress")] } },
      /not safely replaceable/u],
    [{ production: { track: PRODUCTION, releases: [release(VERSION_NAME, VERSION_CODE)] } },
      /not safely replaceable/u],
    [{ bundles: [{ versionCode: 262850167 }] }, /bundle inventory/u],
    [{ catalog: [] }, /track catalog/u],
    [{ catalog: [
      { track: INTERNAL, releases: [release(VERSION_NAME, VERSION_CODE)] },
      { track: INTERNAL, releases: [release(VERSION_NAME, VERSION_CODE)] },
      { track: PRODUCTION, releases: [] }
    ] }, /ambiguous/u],
    [{ invalidEdit: true }, /edit identity/u]
  ];
  // require failure before any track update or commit for each evidence defect
  for (const [configuration, pattern] of cases) {
    const fixture = playFixture(configuration);
    await assert.rejects(promote(fixture.client), pattern);
    assert.ok(fixture.calls.every((call) => call.options.method !== "PUT"));
    assert.ok(fixture.calls.every((call) => call.path !== COMMIT_PATH));
  }
});

// reject a response that does not bind the successful update to the exact release
test("Wear production promoter verifies update identity before validation", async () => {
  const fixture = playFixture({
    putResponse: { track: "production", releases: [release(VERSION_NAME, VERSION_CODE)] }
  });
  await assert.rejects(promote(fixture.client), /exact completed Wear production/u);
  assert.equal(fixture.calls.filter((call) => call.options.method === "PUT").length, 1);
  assert.ok(fixture.calls.every((call) => call.path !== COMMIT_PATH));
  assert.deepEqual(fixture.calls.at(-1), { path: `edits/${EDIT}`, options: { method: "DELETE" } });
});

// stop before commit when the edit unexpectedly changes any non-target track
test("Wear production promoter checks in-edit track isolation before commit", async () => {
  const fixture = playFixture({
    updatedCatalog: [
      { track: "internal", releases: [release("0.1.2", 262850169)] },
      { track: "production", releases: [release("0.1.2", 262850158)] },
      { track: INTERNAL, releases: [release(VERSION_NAME, VERSION_CODE)] },
      { track: PRODUCTION, releases: [release(VERSION_NAME, VERSION_CODE)] }
    ]
  });
  await assert.rejects(promote(fixture.client), /before commit.*non-production/u);
  assert.equal(fixture.calls.filter((call) => call.options.method === "PUT").length, 1);
  assert.ok(fixture.calls.every((call) => call.path !== COMMIT_PATH));
  assert.deepEqual(fixture.calls.at(-1), {
    path: `edits/${EDIT}`,
    options: { method: "DELETE" }
  });
});

// preserve phone and internal track isolation through independent post-commit readback
test("Wear production promoter rejects any non-target readback mutation after commit", async () => {
  const fixture = playFixture({
    readbackCatalog: [
      { track: "internal", releases: [release("0.1.2", 262850169)] },
      { track: "production", releases: [release("0.1.2", 262850158)] },
      { track: INTERNAL, releases: [release(VERSION_NAME, VERSION_CODE)] },
      { track: PRODUCTION, releases: [release(VERSION_NAME, VERSION_CODE)] }
    ]
  });
  await assert.rejects(promote(fixture.client), /after commit.*non-production/u);
  assert.equal(fixture.calls.filter((call) => call.path === COMMIT_PATH).length, 1);
  assert.ok(fixture.calls.every((call) => call.path !== `edits/${EDIT}` || call.options.method !== "DELETE"));
  assert.deepEqual(fixture.calls.at(-1), { path: `edits/${READBACK}`, options: { method: "DELETE" } });
});

// never retry or weaken an ambiguous commit, and clean only the uncommitted edit
test("Wear production promoter makes one commit attempt with no fallback", async () => {
  const fixture = playFixture({ failCommit: true });
  await assert.rejects(promote(fixture.client), /commit outcome unverified; do not retry.*bounded commit/u);
  assert.equal(fixture.calls.filter((call) => call.path.includes(":commit")).length, 1);
  assert.equal(fixture.calls.filter((call) => call.path === COMMIT_PATH).length, 1);
  assert.deepEqual(fixture.calls.at(-1), { path: `edits/${EDIT}`, options: { method: "DELETE" } });
});

// keep a verified commit irreversible when its fresh readback cannot be completed
test("Wear production promoter reports readback failure without retrying committed state", async () => {
  const fixture = playFixture({ failReadbackTrack: true });
  await assert.rejects(promote(fixture.client), /failed at readback after commit; do not retry/u);
  assert.equal(fixture.calls.filter((call) => call.path === COMMIT_PATH).length, 1);
  assert.ok(fixture.calls.every((call) => call.path !== `edits/${EDIT}` || call.options.method !== "DELETE"));
  assert.deepEqual(fixture.calls.at(-1), { path: `edits/${READBACK}`, options: { method: "DELETE" } });
});

// surface uncommitted cleanup uncertainty without obscuring the promotion failure
test("Wear production promoter retains primary failure when edit cleanup also fails", async () => {
  const fixture = playFixture({ bundles: [], failOriginalDelete: true });
  await assert.rejects(promote(fixture.client), /bundle inventory.*cleanup also failed/u);
});

// read one exact published lifecycle without creating an edit or mutation
test("Wear lifecycle readback verifies exact public availability", async () => {
  const calls = [];
  const client = {
    // return the documented non-edit release lifecycle response
    request: async (path, options = {}) => {
      calls.push({ path, options });
      return {
        releases: [{
          releaseName: VERSION_NAME,
          track: PRODUCTION,
          activeArtifacts: [{ versionCode: VERSION_CODE }],
          releaseLifecycleState: "RELEASE_LIFECYCLE_STATE_PUBLISHED"
        }]
      };
    }
  };
  assert.deepEqual(await readWearReleaseLifecycle(client, {
    versionCode: VERSION_CODE,
    versionName: VERSION_NAME
  }), {
    lifecycleState: "RELEASE_LIFECYCLE_STATE_PUBLISHED",
    publicAvailabilityVerified: true
  });
  assert.deepEqual(calls, [{ path: "tracks/wear%3Aproduction/releases", options: {} }]);
});

// distinguish submitted review from confirmed public distribution
test("Wear lifecycle readback retains in-review state without claiming availability", async () => {
  const client = {
    // return one exact accepted but unpublished lifecycle
    request: async () => ({
      releases: [{
        releaseName: VERSION_NAME,
        track: PRODUCTION,
        activeArtifacts: [{ versionCode: VERSION_CODE }],
        releaseLifecycleState: "RELEASE_LIFECYCLE_STATE_IN_REVIEW"
      }]
    })
  };
  const receipt = await readWearReleaseLifecycle(client, {
    versionCode: VERSION_CODE,
    versionName: VERSION_NAME
  });
  assert.equal(receipt.lifecycleState, "RELEASE_LIFECYCLE_STATE_IN_REVIEW");
  assert.equal(receipt.publicAvailabilityVerified, false);
});

// reject wrong, duplicate and malformed lifecycle evidence without any mutation
test("Wear lifecycle readback fails closed on non-exact evidence", async () => {
  const documents = [
    { releases: [] },
    { releases: [{ releaseName: VERSION_NAME, track: "production", activeArtifacts: [{ versionCode: VERSION_CODE }],
      releaseLifecycleState: "RELEASE_LIFECYCLE_STATE_PUBLISHED" }] },
    { releases: [{ releaseName: VERSION_NAME, track: PRODUCTION, activeArtifacts: [{ versionCode: String(VERSION_CODE) }],
      releaseLifecycleState: "RELEASE_LIFECYCLE_STATE_PUBLISHED" }] },
    { releases: [{ releaseName: VERSION_NAME, track: PRODUCTION, activeArtifacts: [{ versionCode: VERSION_CODE }],
      releaseLifecycleState: "RELEASE_LIFECYCLE_STATE_UNSPECIFIED" }] },
    { releases: {} },
    { releases: [{ releaseName: VERSION_NAME, track: PRODUCTION, activeArtifacts: [{ versionCode: VERSION_CODE }],
      releaseLifecycleState: "RELEASE_LIFECYCLE_STATE_PUBLISHED" }], nextPageToken: "another-page" },
    { releases: [
      { releaseName: VERSION_NAME, track: PRODUCTION, activeArtifacts: [{ versionCode: VERSION_CODE }],
        releaseLifecycleState: "RELEASE_LIFECYCLE_STATE_PUBLISHED" },
      { releaseName: "broken", track: PRODUCTION, activeArtifacts: [],
        releaseLifecycleState: "RELEASE_LIFECYCLE_STATE_PUBLISHED" }
    ] }
  ];
  // verify every malformed document is read once and never mutated
  for (const document of documents) {
    const calls = [];
    const client = {
      request: async (path, options = {}) => {
        calls.push({ path, options });
        return document;
      }
    };
    await assert.rejects(readWearReleaseLifecycle(client, {
      versionCode: VERSION_CODE,
      versionName: VERSION_NAME
    }), /lifecycle|collection/u);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].options.method, undefined);
  }
});

// propagate bounded lifecycle permission failure without attempting another request
test("Wear lifecycle readback does not mutate or retry on permission failure", async () => {
  let calls = 0;
  const client = {
    request: async () => {
      calls += 1;
      throw new Error("bounded permission failure");
    }
  };
  await assert.rejects(readWearReleaseLifecycle(client, {
    versionCode: VERSION_CODE,
    versionName: VERSION_NAME
  }), /bounded permission/u);
  assert.equal(calls, 1);
});
