import assert from "node:assert/strict";
import { createVerify, generateKeyPairSync } from "node:crypto";
import test from "node:test";

import {
  createPlayClient,
  packageName,
  PlayApiError
} from "../mobile/android/scripts/play-api-client.mjs";

// create one real rsa account for jwt contract tests
function accountFixture() {
  const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2_048 });
  return {
    account: {
      type: "service_account",
      client_email: "publisher@example.invalid",
      private_key: privateKey.export({ format: "pem", type: "pkcs8" })
    },
    publicKey
  };
}

// return one json response without external network access
function jsonResponse(document, status = 200) {
  return new Response(JSON.stringify(document), {
    headers: { "content-type": "application/json" },
    status
  });
}

// decode one jwt member for assertion inspection
function jwtMember(encoded) {
  return JSON.parse(Buffer.from(encoded, "base64url").toString("utf8"));
}

// authenticate with a real signature and send fixed-origin json
test("Play client signs OAuth assertions and confines JSON requests", async () => {
  const { account, publicKey } = accountFixture();
  const calls = [];
  // capture the complete mock request sequence
  const fetchImpl = async (url, options) => {
    calls.push({ url: String(url), options });
    // return a token only for the first request
    if (calls.length === 1) {
      return jsonResponse({ access_token: "bounded-token" });
    }
    return jsonResponse({ id: "edit-result" });
  };
  const client = await createPlayClient(account, { fetchImpl });
  const result = await client.request("edits", { method: "POST", body: { test: true } });
  assert.deepEqual(result, { id: "edit-result" });
  assert.equal(calls[0].url, "https://oauth2.googleapis.com/token");
  assert.equal(calls[0].options.method, "POST");
  assert.ok(calls[0].options.signal instanceof AbortSignal);
  const oauth = new URLSearchParams(calls[0].options.body);
  const assertion = oauth.get("assertion");
  assert.equal(oauth.get("grant_type"), "urn:ietf:params:oauth:grant-type:jwt-bearer");
  const [header, claims, signature] = assertion.split(".");
  assert.deepEqual(jwtMember(header), { alg: "RS256", typ: "JWT" });
  assert.equal(jwtMember(claims).aud, "https://oauth2.googleapis.com/token");
  assert.equal(jwtMember(claims).iss, account.client_email);
  assert.equal(jwtMember(claims).scope, "https://www.googleapis.com/auth/androidpublisher");
  const verifier = createVerify("RSA-SHA256");
  verifier.update(`${header}.${claims}`);
  verifier.end();
  assert.equal(verifier.verify(publicKey, signature, "base64url"), true);
  assert.equal(calls[1].url, `https://androidpublisher.googleapis.com/androidpublisher/v3/applications/${packageName}/edits`);
  assert.equal(calls[1].options.headers.authorization, "Bearer bounded-token");
  assert.equal(calls[1].options.headers["content-type"], "application/json");
  assert.equal(calls[1].options.body, '{"test":true}');
  assert.ok(calls[1].options.signal instanceof AbortSignal);
});

// route byte payloads only through google's media upload origin
test("Play client sends media with caller-selected content type", async () => {
  const { account } = accountFixture();
  const calls = [];
  // retain request evidence in memory only
  const fetchImpl = async (url, options) => {
    calls.push({ url: String(url), options });
    return calls.length === 1
      ? jsonResponse({ access_token: "media-token" })
      : jsonResponse({ versionCode: "262850161" });
  };
  const client = await createPlayClient(account, { fetchImpl });
  const media = Buffer.from("signed-aab-fixture");
  const result = await client.request("edits/edit-id/bundles?ackBundleInstallationWarning=false", {
    method: "POST",
    media
  });
  assert.deepEqual(result, { versionCode: "262850161" });
  assert.equal(
    calls[1].url,
    `https://androidpublisher.googleapis.com/upload/androidpublisher/v3/applications/${packageName}/edits/edit-id/bundles?ackBundleInstallationWarning=false&uploadType=media`
  );
  assert.equal(calls[1].options.headers["content-type"], "application/octet-stream");
  assert.equal(calls[1].options.body, media);
});

// support empty success and explicitly allowed missing-resource responses
test("Play client returns null only for empty success or allowed 404", async () => {
  const { account } = accountFixture();
  const responses = [
    jsonResponse({ access_token: "null-token" }),
    new Response(null, { status: 204 }),
    jsonResponse({ error: { status: "NOT_FOUND" } }, 404)
  ];
  // consume exactly one mock response per request
  const fetchImpl = async () => responses.shift();
  const client = await createPlayClient(account, { fetchImpl });
  assert.equal(await client.request("edits/edit-id", { method: "DELETE" }), null);
  assert.equal(await client.request("edits/edit-id/tracks/wear%3Aqa", { allowNotFound: true }), null);
});

// expose only allowlisted error classifications and redact raw messages
test("Play client sanitizes publisher and network failures", async () => {
  const { account } = accountFixture();
  const secret = "private-response-secret";
  const responses = [
    jsonResponse({ access_token: "error-token" }),
    jsonResponse({
      error: {
        message: secret,
        status: "FAILED_PRECONDITION",
        errors: [{ domain: "androidpublisher", reason: "trackMissing", message: secret }],
        details: [{
          "@type": "type.googleapis.com/google.rpc.ErrorInfo",
          reason: "TRACK_NOT_FOUND",
          domain: "androidpublisher.googleapis.com",
          metadata: { method: "google.play.TrackUpdate", secret }
        }]
      }
    }, 400)
  ];
  // return the bounded oauth and publisher fixtures
  const fetchImpl = async () => responses.shift();
  const client = await createPlayClient(account, { fetchImpl });
  await assert.rejects(
    client.request("edits/edit-id/tracks/wear%3Aqa"),
    (error) => {
      assert.ok(error instanceof PlayApiError);
      assert.equal(error.status, 400);
      assert.equal(error.googleStatus, "FAILED_PRECONDITION");
      assert.equal(error.reason, "TRACK_NOT_FOUND");
      assert.equal(error.domain, "androidpublisher.googleapis.com");
      assert.equal(error.method, "google.play.TrackUpdate");
      assert.ok(!JSON.stringify(error).includes(secret));
      assert.ok(!error.message.includes(secret));
      assert.ok(!error.message.includes("edit-id"));
      return true;
    }
  );

  const networkSecret = "network-cause-secret";
  let networkCalls = 0;
  const networkClient = await createPlayClient(account, {
    fetchImpl: async () => {
      networkCalls += 1;
      // fail only the publisher request after successful oauth
      if (networkCalls > 1) {
        throw new Error(networkSecret);
      }
      return jsonResponse({ access_token: "network-token" });
    }
  });
  await assert.rejects(
    networkClient.request("edits", { method: "POST", body: {} }),
    (error) => {
      assert.ok(error instanceof PlayApiError);
      assert.equal(error.reason, "NETWORK_ERROR");
      assert.ok(!String(error).includes(networkSecret));
      return true;
    }
  );
});

// reject malformed credentials, paths and payload boundaries before api access
test("Play client rejects unsafe local configuration", async () => {
  const { account } = accountFixture();
  // check account shape without attempting oauth
  for (const invalid of [null, {}, { ...account, type: "authorized_user" }, { ...account, private_key: "bad key" }]) {
    await assert.rejects(
      createPlayClient(invalid, { fetchImpl: async () => assert.fail("unexpected network") }),
      PlayApiError
    );
  }
  const fetchImpl = async (url) => String(url).includes("oauth2")
    ? jsonResponse({ access_token: "validation-token" })
    : jsonResponse({ ok: true });
  const client = await createPlayClient(account, { fetchImpl });
  // reject every path that can escape or reinterpret the fixed root
  for (const path of [
    "", "/edits", "https://example.invalid/edits", "../edits", "edits/../tracks",
    "edits/%2e%2e/tracks", "edits/%252e%252e/tracks", "edits/%2ftracks", "edits/%0atracks",
    "edits\\tracks", "edits#fragment",
    "edits?uploadType=media"
  ]) {
    await assert.rejects(client.request(path), PlayApiError, path);
  }
  await assert.rejects(client.request("edits", { method: "PATCH" }), PlayApiError);
  await assert.rejects(client.request("edits", { method: "GET", body: {} }), PlayApiError);
  await assert.rejects(client.request("edits/id", { method: "DELETE", body: {} }), PlayApiError);
  await assert.rejects(client.request("edits", { method: "POST", body: {}, media: Buffer.from("x") }), PlayApiError);
  await assert.rejects(client.request("edits", { method: "POST", media: "not-bytes" }), PlayApiError);
  await assert.rejects(client.request("edits", { method: "DELETE", media: Buffer.from("x") }), PlayApiError);
  await assert.rejects(client.request("edits", { method: "POST", media: Buffer.from("x"), contentType: "bad\nheader" }), PlayApiError);
  await assert.rejects(client.request("edits", { method: "POST", body: new Date() }), PlayApiError);
  const circular = {};
  circular.self = circular;
  await assert.rejects(client.request("edits", { method: "POST", body: circular }), PlayApiError);
});

// fail closed on malformed successful oauth and publisher documents
test("Play client rejects malformed success documents", async () => {
  const { account } = accountFixture();
  await assert.rejects(
    createPlayClient(account, { fetchImpl: async () => new Response("not-json", { status: 200 }) }),
    (error) => error instanceof PlayApiError && error.reason === "MALFORMED_RESPONSE"
  );
  const responses = [jsonResponse({ access_token: "json-token" }), new Response("not-json", { status: 200 })];
  const client = await createPlayClient(account, { fetchImpl: async () => responses.shift() });
  await assert.rejects(
    client.request("edits"),
    (error) => error instanceof PlayApiError && error.reason === "MALFORMED_RESPONSE"
  );
});

// retain useful commit-mode classifications without leaking arbitrary response text
test("Play client classifies known review rejections without exposing private messages", async () => {
  const { account } = accountFixture();
  const privateText = "private-console-details";
  const responses = [
    jsonResponse({ access_token: "classification-token" }),
    jsonResponse({ error: { status: "INVALID_ARGUMENT", message: `Changes are sent for review automatically. The query parameter changesNotSentForReview must not be set. ${privateText}` } }, 400),
    jsonResponse({ error: { status: "INVALID_ARGUMENT", message: `Changes are already in review. ${privateText}` } }, 400),
    jsonResponse({ error: { status: "INVALID_ARGUMENT", message: privateText } }, 400)
  ];
  const client = await createPlayClient(account, {
    // return only the scheduled OAuth and bounded error fixtures
    fetchImpl: async () => responses.shift()
  });
  // unknown messages remain redacted rather than becoming new diagnostic fields
  for (const reason of ["REVIEW_DEFERRAL_NOT_ALLOWED", "CHANGES_ALREADY_IN_REVIEW", undefined]) {
    await assert.rejects(client.request("edits/fixture:commit", { method: "POST" }), (error) => {
      assert.equal(error.reason, reason);
      assert.equal(error.googleStatus, "INVALID_ARGUMENT");
      assert.ok(!error.message.includes(privateText));
      assert.ok(!JSON.stringify(error).includes(privateText));
      return true;
    });
  }
});
