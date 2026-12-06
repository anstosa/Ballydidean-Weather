import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";

import { publishWearRelease, writeReleaseSummary } from "../mobile/android/scripts/play-wear-publish.mjs";

const PACKAGE_NAME = "farm.ballydidean.weather";
const TRACK = "wear:internal";
const VERSION_CODE = 262850162;
const VERSION_NAME = "0.2.0";
const EDIT = "publication-edit";
const READBACK_EDIT = "readback-edit";
const TRACK_PATH = `edits/${EDIT}/tracks/wear%3Ainternal`;
const READBACK_TRACK_PATH = `edits/${READBACK_EDIT}/tracks/wear%3Ainternal`;
const COMMIT_PATH = `edits/${EDIT}:commit?changesNotSentForReview=true&changesInReviewBehavior=ERROR_IF_IN_REVIEW`;
const SUBMIT_COMMIT_PATH = `edits/${EDIT}:commit?changesInReviewBehavior=ERROR_IF_IN_REVIEW`;
const bundle = Buffer.from("PK\u0003\u0004signed-wear-bundle", "binary");
const screenshot = pngHeader(454, 454);

// preserve successful publication when optional github presentation fails
test("Wear publication summary failures cannot invalidate the canonical receipt", async () => {
  const warnings = [];
  const receipt = { committed: true, track: TRACK, versionCode: VERSION_CODE };
  await writeReleaseSummary(receipt, {
    path: "fixture-summary",
    // simulate a private filesystem diagnostic that must not reach logs
    append: async () => { throw new Error("fixture-private-details"); },
    warn: (message) => warnings.push(message)
  });
  assert.deepEqual(warnings, ["Wear receipt verified; optional workflow summary unavailable\n"]);
  let recorded;
  await writeReleaseSummary(receipt, {
    path: "fixture-summary",
    // retain only the non-secret canonical receipt on successful presentation
    append: async (path, content) => { recorded = { path, content }; }
  });
  assert.equal(recorded.path, "fixture-summary");
  assert.ok(recorded.content.includes(JSON.stringify(receipt)));
});

// encode one minimal png header for dimension validation
function pngHeader(width, height) {
  const bytes = Buffer.alloc(33);
  Buffer.from("89504e470d0a1a0a0000000d49484452", "hex").copy(bytes);
  bytes.writeUInt32BE(width, 16);
  bytes.writeUInt32BE(height, 20);
  bytes[24] = 8;
  bytes[25] = 6;
  return bytes;
}

// hash one fixture exactly as the publisher must verify it
function sha1(bytes) {
  return createHash("sha1").update(bytes).digest("hex");
}

// construct one completed wear release response
function completedTrack(code = VERSION_CODE) {
  return {
    track: TRACK,
    releases: [{
      name: VERSION_NAME,
      status: "completed",
      versionCodes: [String(code)]
    }]
  };
}

// construct one configurable in-memory publisher transport
function playFixture(overrides = {}) {
  const calls = [];
  const initialTrack = {
    track: TRACK,
    releases: [{ name: VERSION_NAME, status: "completed", versionCodes: ["262850161"] }]
  };
  const state = {
    createCount: 0,
    imageUploaded: false,
    // model absent and mismatched exact responses independently of catalog presence
    track: overrides.trackExists === false ? null : (overrides.exactTrack ?? initialTrack),
    trackUpdated: false
  };
  const configuration = {
    apks: [],
    bundles: [],
    existingImages: false,
    failCommit: false,
    failDelete: false,
    failReadback: false,
    failTrackUpdate: false,
    imageShaMismatch: false,
    malformedListings: false,
    malformedTracks: false,
    noListings: false,
    shaMismatch: false,
    trackExists: true,
    tracks: [
      { track: "internal", releases: [{ versionCodes: ["262850160"] }] },
      initialTrack
    ],
    ...overrides
  };

  // emulate only documented requests used by the transactional publisher
  async function request(path, options = {}) {
    calls.push({ path, options });
    const method = options.method ?? "GET";

    // create bounded original and readback edits
    if (path === "edits" && method === "POST") {
      state.createCount += 1;
      return { id: state.createCount === 1 ? EDIT : READBACK_EDIT };
    }
    // expose visible track codes before mutation
    if (path === `edits/${EDIT}/tracks` && method === "GET") {
      return configuration.malformedTracks ? { tracks: {} } : { tracks: configuration.tracks };
    }
    // expose unassigned bundle codes before mutation
    if (path === `edits/${EDIT}/bundles` && method === "GET") {
      return { bundles: configuration.bundles };
    }
    // expose uploaded apk codes before mutation
    if (path === `edits/${EDIT}/apks` && method === "GET") {
      return { apks: configuration.apks };
    }
    // distinguish missing and existing wear tracks
    if (path === TRACK_PATH && method === "GET") {
      return configuration.trackExists || state.trackUpdated ? state.track : null;
    }
    // expose every listing language before image changes
    if (path === `edits/${EDIT}/listings` && method === "GET") {
      return configuration.malformedListings
        ? { listings: {} }
        : { listings: configuration.noListings ? [] : [{ language: "en-US" }] };
    }
    // list existing or newly uploaded wear screenshots
    if (path === `edits/${EDIT}/listings/en-US/wearScreenshots` && method === "GET") {
      const images = configuration.existingImages || state.imageUploaded
        ? [{ id: "wear-image", sha1: sha1(screenshot) }]
        : [];
      return { images };
    }
    // upload only a missing wear screenshot
    if (path === `edits/${EDIT}/listings/en-US/wearScreenshots` && method === "POST") {
      state.imageUploaded = true;
      return {
        image: {
          id: "wear-image",
          sha1: configuration.imageShaMismatch ? "0".repeat(40) : sha1(screenshot)
        }
      };
    }
    // upload the exact signed wear bundle
    if (path === `edits/${EDIT}/bundles` && method === "POST") {
      return {
        sha1: configuration.shaMismatch ? "0".repeat(40) : sha1(bundle),
        versionCode: VERSION_CODE
      };
    }
    // update only the exact dedicated wear track
    if (path === TRACK_PATH && method === "PUT") {
      // reject the authenticated update when configured
      if (configuration.failTrackUpdate) {
        throw new Error("track update rejected");
      }
      state.trackUpdated = true;
      state.track = options.body;
      return options.body;
    }
    // validate the same uncommitted edit
    if (path === `edits/${EDIT}:validate` && method === "POST") {
      return { id: EDIT };
    }
    // commit only once after validation
    if ((path === COMMIT_PATH || path === SUBMIT_COMMIT_PATH) && method === "POST") {
      // preserve ambiguous commit failures
      if (configuration.failCommit) {
        throw new Error("commit transport failed");
      }
      return { id: EDIT };
    }
    // verify the committed track in a fresh edit
    if (path === READBACK_TRACK_PATH && method === "GET") {
      return configuration.failReadback ? completedTrack(VERSION_CODE - 1) : state.track;
    }
    // clean either edit without widening scope
    if ((path === `edits/${EDIT}` || path === `edits/${READBACK_EDIT}`) && method === "DELETE") {
      // expose cleanup failures to the caller
      if (configuration.failDelete) {
        throw new Error("edit cleanup failed");
      }
      return null;
    }
    throw new Error(`unexpected request ${method} ${path}`);
  }

  return { calls, client: { request } };
}

// invoke the publisher with one valid fixed release
function publish(client, overrides = {}) {
  return publishWearRelease({
    bundle,
    client,
    commit: true,
    screenshot,
    versionCode: VERSION_CODE,
    versionName: VERSION_NAME,
    ...overrides
  });
}

// select calls matching one path and optional method
function callsFor(calls, path, method) {
  return calls.filter((call) => call.path === path && (method === undefined || (call.options.method ?? "GET") === method));
}

test("Wear publisher updates authenticated wear:internal in one verified edit", async () => {
  const fixture = playFixture({ trackExists: true });
  const receipt = await publish(fixture.client);
  assert.equal(receipt.packageName, PACKAGE_NAME);
  assert.equal(receipt.screenshotUploads, 1);
  assert.equal(receipt.status, "completed");
  assert.equal(receipt.track, TRACK);
  assert.equal(receipt.versionCode, VERSION_CODE);
  assert.equal(receipt.versionName, VERSION_NAME);
  assert.equal(receipt.reviewSubmissionDeferred, true);
  assert.equal(receipt.reviewSubmissionRequested, undefined);
  const trackProbe = callsFor(fixture.calls, TRACK_PATH, "GET")[0];
  assert.equal(trackProbe.options.allowNotFound, true);

  const imageUpload = callsFor(
    fixture.calls,
    `edits/${EDIT}/listings/en-US/wearScreenshots`,
    "POST"
  )[0];
  assert.ok(imageUpload);
  assert.equal(imageUpload.options.contentType, "image/png");
  assert.deepEqual(Buffer.from(imageUpload.options.media), screenshot);

  const bundleUpload = callsFor(fixture.calls, `edits/${EDIT}/bundles`, "POST")[0];
  assert.equal(bundleUpload.options.contentType ?? "application/octet-stream", "application/octet-stream");
  assert.deepEqual(Buffer.from(bundleUpload.options.media), bundle);

  const trackUpdate = callsFor(fixture.calls, TRACK_PATH, "PUT")[0];
  assert.deepEqual(trackUpdate.options.body, completedTrack());
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}:validate`, "POST").length, 1);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 1);
  assert.equal(callsFor(fixture.calls, READBACK_TRACK_PATH, "GET").length, 1);
  assert.equal(callsFor(fixture.calls, `edits/${READBACK_EDIT}`, "DELETE").length, 1);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 0);
  assert.equal(fixture.calls.some((call) => /(?:^|\/)(?:internal|production|tracks\/create)(?:$|\?)/u.test(call.path)), false);
  assert.equal(fixture.calls.some((call) => call.path.includes("wear%3Aqa")), false);
});

// submit review only through the separate explicit commit path
test("Wear publisher explicitly submits one committed internal release for review", async () => {
  const fixture = playFixture({ trackExists: true });
  const receipt = await publish(fixture.client, { submitForReview: true });
  assert.equal(receipt.committed, true);
  assert.equal(receipt.reviewSubmissionDeferred, false);
  assert.equal(receipt.reviewSubmissionRequested, true);
  assert.equal(callsFor(fixture.calls, SUBMIT_COMMIT_PATH, "POST").length, 1);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 0);
  assert.equal(fixture.calls.filter((call) => call.path.includes(":commit")).length, 1);
});

test("Wear publisher validates and abandons the edit by default", async () => {
  const fixture = playFixture({ trackExists: true });
  const receipt = await publishWearRelease({
    bundle,
    client: fixture.client,
    screenshot,
    versionCode: VERSION_CODE,
    versionName: VERSION_NAME
  });
  assert.equal(receipt.status, "validated");
  assert.equal(receipt.committed, false);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}:validate`, "POST").length, 1);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 0);
  assert.equal(callsFor(fixture.calls, "edits", "POST").length, 1);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 1);
});

test("Wear publisher updates an existing track without replacing screenshots", async () => {
  const fixture = playFixture({ existingImages: true, trackExists: true });
  const receipt = await publish(fixture.client);
  assert.equal(receipt.screenshotUploads, 0);
  assert.equal(fixture.calls.some((call) => call.options.contentType === "image/png"), false);
  assert.equal(callsFor(fixture.calls, TRACK_PATH, "PUT").length, 1);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 1);
});

test("Wear publisher rejects invalid inputs before creating an edit", async () => {
  const invalid = [
    { versionCode: 0 },
    { versionCode: 2_100_000_001 },
    { versionCode: 1.5 },
    { versionName: "v0.2.0" },
    { bundle: Buffer.from("not-a-zip") },
    { screenshot: pngHeader(383, 383) },
    { screenshot: pngHeader(454, 400) },
    { commit: false, submitForReview: true },
    { submitForReview: "true" }
  ];
  // reject every malformed boundary before external mutation
  for (const override of invalid) {
    const fixture = playFixture();
    await assert.rejects(publish(fixture.client, override));
    assert.equal(fixture.calls.length, 0);
  }
});

test("Wear publisher rejects duplicate codes from tracks bundles and apks", async () => {
  const cases = [
    { tracks: [{ track: TRACK, releases: [{ versionCodes: [String(VERSION_CODE)] }] }] },
    { bundles: [{ versionCode: VERSION_CODE }] },
    { apks: [{ versionCode: VERSION_CODE }] }
  ];
  // inspect every Play code inventory before uploading
  for (const configuration of cases) {
    const fixture = playFixture(configuration);
    await assert.rejects(publish(fixture.client), /version code|visible|exceed|already/u);
    assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 1);
    assert.equal(fixture.calls.some((call) => call.options.media !== undefined), false);
    assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 0);
  }
});

test("Wear publisher requires wear:internal in the authenticated track catalog", async () => {
  const fixture = playFixture({
    tracks: [{ track: "internal", releases: [{ versionCodes: ["262850160"] }] }]
  });
  await assert.rejects(publish(fixture.client), /track|catalog|wear.*internal|unavailable|missing/u);
  assert.equal(fixture.calls.some((call) => call.options.media !== undefined), false);
  assert.equal(callsFor(fixture.calls, TRACK_PATH, "PUT").length, 0);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 1);
});

test("Wear publisher rejects a missing authenticated track before media upload", async () => {
  const fixture = playFixture({ trackExists: false });
  await assert.rejects(publish(fixture.client), /track|wear.*internal|unavailable|missing/u);
  assert.equal(callsFor(fixture.calls, TRACK_PATH, "GET").length, 1);
  assert.equal(fixture.calls.some((call) => call.options.media !== undefined), false);
  assert.equal(callsFor(fixture.calls, TRACK_PATH, "PUT").length, 0);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 1);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 0);
});

// reject phone-track responses even when the watch catalog entry exists
test("Wear publisher rejects a mismatched exact track before media upload", async () => {
  const fixture = playFixture({ exactTrack: { track: "internal", releases: [] } });
  await assert.rejects(publish(fixture.client), /did not confirm/u);
  assert.equal(fixture.calls.some((call) => call.options.media !== undefined), false);
  assert.equal(callsFor(fixture.calls, TRACK_PATH, "PUT").length, 0);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 1);
});

test("Wear publisher deletes the edit when authenticated track update is refused", async () => {
  const fixture = playFixture({ failTrackUpdate: true, trackExists: true });
  await assert.rejects(publish(fixture.client), /track update rejected/u);
  assert.equal(callsFor(fixture.calls, TRACK_PATH, "PUT").length, 1);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 1);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 0);
});

test("Wear publisher deletes the edit when uploaded bundle integrity differs", async () => {
  const fixture = playFixture({ shaMismatch: true });
  await assert.rejects(publish(fixture.client), /sha|integrity|digest|exact uploaded/u);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 1);
  assert.equal(callsFor(fixture.calls, TRACK_PATH, "PUT").length, 0);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 0);
});

test("Wear publisher deletes the edit when uploaded screenshot integrity differs", async () => {
  const fixture = playFixture({ imageShaMismatch: true });
  await assert.rejects(publish(fixture.client), /screenshot|sha|integrity|verify/u);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 1);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}/bundles`, "POST").length, 0);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 0);
});

test("Wear publisher does not retry an ambiguous commit", async () => {
  const fixture = playFixture({ failCommit: true });
  await assert.rejects(publish(fixture.client), /commit transport failed/u);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 1);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 1);
  assert.equal(callsFor(fixture.calls, "edits", "POST").length, 1);
});

// never weaken flags or retry after an ambiguous review-submitting commit
test("Wear publisher does not fall back after an ambiguous review-submitting commit", async () => {
  const fixture = playFixture({ failCommit: true });
  await assert.rejects(
    publish(fixture.client, { submitForReview: true }),
    /commit transport failed/u
  );
  assert.equal(callsFor(fixture.calls, SUBMIT_COMMIT_PATH, "POST").length, 1);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 0);
  assert.equal(fixture.calls.filter((call) => call.path.includes(":commit")).length, 1);
});

test("Wear publisher requires post-commit readback and cleans its readback edit", async () => {
  const fixture = playFixture({ failReadback: true });
  await assert.rejects(publish(fixture.client), /readback|version|release|track/u);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 1);
  assert.equal(callsFor(fixture.calls, READBACK_TRACK_PATH, "GET").length, 1);
  assert.equal(callsFor(fixture.calls, `edits/${READBACK_EDIT}`, "DELETE").length, 1);
  assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 0);
});

test("Wear publisher fails closed on malformed Play collections", async () => {
  // reject malformed tracks and listings instead of treating them as empty
  for (const configuration of [
    { malformedTracks: true },
    { malformedListings: true },
    { noListings: true }
  ]) {
    const fixture = playFixture(configuration);
    await assert.rejects(publish(fixture.client));
    assert.equal(callsFor(fixture.calls, `edits/${EDIT}`, "DELETE").length, 1);
    assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 0);
  }
});

test("Wear publisher reports cleanup failure instead of false success", async () => {
  const fixture = playFixture({ failDelete: true });
  await assert.rejects(publish(fixture.client), /cleanup|delete|edit/u);
  assert.equal(callsFor(fixture.calls, COMMIT_PATH, "POST").length, 1);
  assert.equal(callsFor(fixture.calls, `edits/${READBACK_EDIT}`, "DELETE").length, 1);
});
