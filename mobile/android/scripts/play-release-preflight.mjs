#!/usr/bin/env node

import { createSign } from "node:crypto";
import { appendFile, readFile } from "node:fs/promises";

const packageName = "farm.ballydidean.weather";
const oauthAudience = "https://oauth2.googleapis.com/token";
const publisherRoot = `https://androidpublisher.googleapis.com/androidpublisher/v3/applications/${packageName}`;

// encode one jwt member without padded or non-url-safe base64
function base64Url(value) {
  return Buffer.from(value).toString("base64url");
}

// sign one bounded service-account assertion
function serviceAssertion(account, nowSeconds) {
  const header = base64Url(JSON.stringify({ alg: "RS256", typ: "JWT" }));
  const claims = base64Url(JSON.stringify({
    aud: oauthAudience,
    exp: nowSeconds + 600,
    iat: nowSeconds,
    iss: account.client_email,
    scope: "https://www.googleapis.com/auth/androidpublisher"
  }));
  const unsigned = `${header}.${claims}`;
  const signer = createSign("RSA-SHA256");
  signer.update(unsigned);
  signer.end();
  return `${unsigned}.${signer.sign(account.private_key, "base64url")}`;
}

// require one successful json response without logging credentials or bodies
async function jsonRequest(url, options, label) {
  const response = await fetch(url, options);
  // expose only the status boundary on publisher failures
  if (!response.ok) {
    throw new Error(`${label} failed with HTTP ${response.status}`);
  }
  return response.json();
}

// exchange a short-lived signed assertion for an android publisher token
async function accessToken(account) {
  const assertion = serviceAssertion(account, Math.floor(Date.now() / 1000));
  const body = new URLSearchParams({
    assertion,
    grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer"
  });
  const token = await jsonRequest(oauthAudience, {
    body,
    headers: { "content-type": "application/x-www-form-urlencoded" },
    method: "POST"
  }, "Play OAuth exchange");
  // reject malformed success responses before contacting publisher endpoints
  if (typeof token.access_token !== "string" || token.access_token.length < 1) {
    throw new Error("Play OAuth exchange returned no access token");
  }
  return token.access_token;
}

// collect the greatest version code referenced by every visible track release
function highestVisibleCode(tracks) {
  let highest = 0;
  // inspect every visible form-factor track conservatively
  for (const track of tracks) {
    // inspect every active or inactive release represented by the tracks endpoint
    for (const release of track.releases ?? []) {
      // parse every decimal code without trusting implicit numeric coercion
      for (const rawCode of release.versionCodes ?? []) {
        const code = Number.parseInt(rawCode, 10);
        // retain only exact bounded decimal codes
        if (String(code) === rawCode && code > highest) {
          highest = code;
        }
      }
    }
  }
  return highest;
}

// validate release inputs before reading credentials
function inputs(environment) {
  const formFactor = environment.RELEASE_FORM_FACTOR ?? "";
  const codeText = environment.VERSION_CODE ?? "";
  const credentialPath = environment.PLAY_SERVICE_ACCOUNT_FILE ?? "";
  // accept only the two publisher lanes
  if (formFactor !== "mobile" && formFactor !== "wear") {
    throw new Error("RELEASE_FORM_FACTOR must be mobile or wear");
  }
  // reject ambiguous or out-of-range codes
  if (!/^[1-9][0-9]{0,9}$/u.test(codeText)) {
    throw new Error("VERSION_CODE must be a positive decimal");
  }
  const versionCode = Number.parseInt(codeText, 10);
  // retain the Play version-code ceiling
  if (versionCode > 2_100_000_000) {
    throw new Error("VERSION_CODE exceeds the Play limit");
  }
  // require the private file created by prepare-release
  if (!credentialPath) {
    throw new Error("PLAY_SERVICE_ACCOUNT_FILE is required");
  }
  return {
    credentialPath,
    formFactor,
    track: formFactor === "wear" ? "wear:qa" : "internal",
    versionCode
  };
}

// verify the selected track and bounded visible version-code evidence
async function main() {
  const release = inputs(process.env);
  const account = JSON.parse(await readFile(release.credentialPath, "utf8"));
  // accept only the validated service-account shape used by preparation
  if (account.type !== "service_account" || !account.client_email || !account.private_key) {
    throw new Error("Play credential is not a service-account key");
  }
  const token = await accessToken(account);
  const headers = {
    authorization: `Bearer ${token}`,
    "content-type": "application/json"
  };
  const edit = await jsonRequest(`${publisherRoot}/edits`, {
    body: "{}",
    headers,
    method: "POST"
  }, "Play edit creation");
  // reject malformed edit identities before constructing another endpoint
  if (typeof edit.id !== "string" || !/^[A-Za-z0-9_-]+$/u.test(edit.id)) {
    throw new Error("Play edit creation returned an invalid id");
  }
  const editRoot = `${publisherRoot}/edits/${edit.id}`;
  try {
    const result = await jsonRequest(`${editRoot}/tracks`, { headers }, "Play track listing");
    const tracks = Array.isArray(result.tracks) ? result.tracks : [];
    // require the exact form-factor track with no fallback
    if (!tracks.some((track) => track.track === release.track)) {
      throw new Error(`required Play track ${release.track} is unavailable`);
    }
    const highestObservedCode = highestVisibleCode(tracks);
    // prevent a release already known to be non-increasing
    if (release.versionCode <= highestObservedCode) {
      throw new Error(
        `computed version code ${release.versionCode} does not exceed highest visible code ${highestObservedCode}`
      );
    }
    const receipt = {
      formFactor: release.formFactor,
      highestObservedCode,
      note: "visible Play tracks only; outside or retired uploads require separate evidence",
      packageName,
      track: release.track,
      versionCode: release.versionCode
    };
    process.stdout.write(`${JSON.stringify(receipt)}\n`);
    // expose only non-secret preflight evidence to later workflow steps
    if (process.env.GITHUB_OUTPUT) {
      await appendFile(
        process.env.GITHUB_OUTPUT,
        `track=${release.track}\nhighest_observed_code=${highestObservedCode}\n`,
        "utf8"
      );
    }
  } finally {
    // abandon the read-only temporary edit even after a bounded validation failure
    const response = await fetch(editRoot, { headers, method: "DELETE" });
    // fail if private edit cleanup did not complete
    if (!response.ok) {
      throw new Error(`Play edit cleanup failed with HTTP ${response.status}`);
    }
  }
}

await main();
