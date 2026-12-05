import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import test from "node:test";

import { packageName } from "../mobile/android/scripts/play-api-client.mjs";
import { readTrackCatalog } from "../mobile/android/scripts/play-track-catalog.mjs";

const catalogModule = new URL("../mobile/android/scripts/play-track-catalog.mjs", import.meta.url);

// provide one request recorder with deterministic response fixtures
function clientFixture(responses, calls) {
  return {
    // reject unexpected calls instead of inventing api behavior
    async request(path, options = {}) {
      calls.push({ path, options });
      assert.notEqual(options.method, "PUT");
      assert.equal(options.media, undefined);
      assert.doesNotMatch(path, /:commit|tracks\/create/u);
      const response = responses.shift();
      // surface fixture errors through the same request boundary
      if (response instanceof Error) {
        throw response;
      }
      return response;
    }
  };
}

// preserve exact track names while filtering all private release metadata
test("Track catalog retains only track status and version-code evidence", async () => {
  const secret = "tester-or-release-secret";
  const calls = [];
  const client = clientFixture([
    { id: "bounded-edit" },
    {
      tracks: [
        {
          track: "wear:internal",
          releases: [{
            status: "completed",
            versionCodes: ["262850161"],
            name: secret,
            releaseNotes: [{ language: "en-US", text: secret }],
            testers: [secret]
          }]
        },
        { track: "wearqa", releases: [{ status: "draft", versionCodes: ["262850162"] }] },
        { track: "wear:qa" }
      ],
      secret
    },
    null
  ], calls);
  const receipt = await readTrackCatalog(client);
  assert.deepEqual(receipt, {
    packageName,
    tracks: [
      { track: "wear:internal", releases: [{ status: "completed", versionCodes: ["262850161"] }] },
      { track: "wearqa", releases: [{ status: "draft", versionCodes: ["262850162"] }] },
      { track: "wear:qa", releases: [] }
    ]
  });
  assert.ok(!JSON.stringify(receipt).includes(secret));
  assert.deepEqual(calls, [
    { path: "edits", options: { method: "POST", body: {} } },
    { path: "edits/bounded-edit/tracks", options: {} },
    { path: "edits/bounded-edit", options: { method: "DELETE" } }
  ]);
});

// propagate cleanup failure rather than reporting an unclosed diagnostic edit
test("Track catalog fails when edit cleanup fails", async () => {
  const calls = [];
  const cleanupFailure = new Error("bounded cleanup failure");
  const client = clientFixture([
    { id: "cleanup-edit" },
    { tracks: [] },
    cleanupFailure
  ], calls);
  await assert.rejects(readTrackCatalog(client), cleanupFailure);
  assert.equal(calls.at(-1).options.method, "DELETE");
});

// reject malformed api collections while still deleting every valid edit
test("Track catalog rejects malformed response shapes and values", async () => {
  const malformed = [
    null,
    {},
    { tracks: null },
    { tracks: [{}] },
    { tracks: [{ track: "\u0000bad" }] },
    { tracks: [{ track: "wear:qa", releases: {} }] },
    { tracks: [{ track: "wear:qa", releases: [{ status: "unknown", versionCodes: ["1"] }] }] },
    { tracks: [{ track: "wear:qa", releases: [{ status: "completed", versionCodes: [1] }] }] },
    { tracks: [{ track: "wear:qa", releases: [{ status: "completed", versionCodes: ["0"] }] }] },
    { tracks: [{ track: "wear:qa", releases: [{ status: "completed", versionCodes: ["2100000001"] }] }] }
  ];
  // exercise every malformed document in its own disposable edit
  for (const [index, document] of malformed.entries()) {
    const calls = [];
    const client = clientFixture([{ id: `edit-${index}` }, document, null], calls);
    await assert.rejects(readTrackCatalog(client), /response is invalid/u);
    assert.equal(calls.at(-1).options.method, "DELETE");
  }
});

// leave invalid edit identities unused because they cannot form a safe path
test("Track catalog rejects unsafe edit identities before another request", async () => {
  const calls = [];
  const client = clientFixture([{ id: "../unsafe-edit" }], calls);
  await assert.rejects(readTrackCatalog(client), /response is invalid/u);
  assert.equal(calls.length, 1);
});

// importing the module cannot parse credentials, print output or contact google
test("Track catalog import guard has no side effects", () => {
  const secret = "credential-json-secret";
  const result = spawnSync(process.execPath, ["--input-type=module", "--eval", `import(${JSON.stringify(catalogModule.href)})`], {
    encoding: "utf8",
    env: { ...process.env, PLAY_SERVICE_ACCOUNT_JSON: secret }
  });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, "");
  assert.equal(result.stderr, "");
  assert.ok(!result.stdout.includes(secret));
  assert.ok(!result.stderr.includes(secret));
});

// malformed credential input fails before network and never echoes the secret
test("Track catalog CLI rejects malformed credential JSON generically", () => {
  const secret = "malformed-private-credential";
  const result = spawnSync(process.execPath, [catalogModule.pathname], {
    encoding: "utf8",
    env: { ...process.env, PLAY_SERVICE_ACCOUNT_JSON: secret }
  });
  assert.notEqual(result.status, 0);
  assert.equal(result.stdout, "");
  assert.equal(result.stderr, "Play track catalog failed\n");
  assert.ok(!result.stderr.includes(secret));
});
