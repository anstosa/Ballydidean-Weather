#!/usr/bin/env node

import { pathToFileURL } from "node:url";

import { createPlayClient, packageName, PlayApiError } from "./play-api-client.mjs";

const editIdPattern = /^[A-Za-z0-9_-]{1,160}$/u;
const releaseStatuses = new Set(["completed", "draft", "halted", "inProgress"]);
const maximumVersionCode = 2_100_000_000;

// stop on malformed catalog evidence without including response data
function invalidCatalog() {
  throw new Error("Play track catalog response is invalid");
}

// retain one exact bounded track name without normalizing form-factor prefixes
function checkedTrackName(value) {
  // accept printable custom names while excluding empty or control-only names
  if (typeof value !== "string" || value.length > 160 || value.trim().length < 1 ||
    /[\u0000-\u001f\u007f]/u.test(value)) {
    invalidCatalog();
  }
  return value;
}

// retain one documented publisher release status
function checkedStatus(value) {
  // reject future or malformed values rather than inventing release state
  if (typeof value !== "string" || value.length > 32 || !releaseStatuses.has(value)) {
    invalidCatalog();
  }
  return value;
}

// retain one exact positive decimal code within google play's limit
function checkedVersionCode(value) {
  // require the string representation returned by the publisher api
  if (typeof value !== "string" || !/^[1-9][0-9]{0,9}$/u.test(value)) {
    invalidCatalog();
  }
  const code = Number.parseInt(value, 10);
  // enforce the published positive version-code ceiling
  if (!Number.isSafeInteger(code) || code > maximumVersionCode) {
    invalidCatalog();
  }
  return value;
}

// reduce one release to status and version-code evidence only
function checkedRelease(release) {
  // require one record with an explicit version-code collection
  if (!release || typeof release !== "object" || Array.isArray(release) ||
    !Array.isArray(release.versionCodes)) {
    invalidCatalog();
  }
  return {
    status: checkedStatus(release.status),
    versionCodes: release.versionCodes.map(checkedVersionCode)
  };
}

// reduce one track without names, notes, testers or other release metadata
function checkedTrack(track) {
  // accept omitted releases only for an empty visible track
  if (!track || typeof track !== "object" || Array.isArray(track) ||
    (track.releases !== undefined && !Array.isArray(track.releases))) {
    invalidCatalog();
  }
  return {
    track: checkedTrackName(track.track),
    releases: (track.releases ?? []).map(checkedRelease)
  };
}

// read the complete visible track catalog inside one disposable edit
export async function readTrackCatalog(client) {
  // require only the fixed request interface supplied by the shared client
  if (!client || typeof client.request !== "function") {
    throw new Error("Play track catalog client is invalid");
  }
  const edit = await client.request("edits", { method: "POST", body: {} });
  // validate the edit identity before using it in a fixed-root request path
  if (!edit || typeof edit.id !== "string" || !editIdPattern.test(edit.id)) {
    invalidCatalog();
  }
  const editPath = `edits/${edit.id}`;
  try {
    const document = await client.request(`${editPath}/tracks`);
    // require the documented track collection before reducing its fields
    if (!document || typeof document !== "object" || Array.isArray(document) ||
      !Array.isArray(document.tracks)) {
      invalidCatalog();
    }
    return {
      packageName,
      tracks: document.tracks.map(checkedTrack)
    };
  } finally {
    // abandon the diagnostic edit even when validation or listing fails
    await client.request(editPath, { method: "DELETE" });
  }
}

// parse the actions-only service account without echoing private content
function accountFromEnvironment(environment) {
  const serialized = environment.PLAY_SERVICE_ACCOUNT_JSON;
  // require the existing secret only in the metadata process environment
  if (typeof serialized !== "string" || serialized.length < 1) {
    throw new Error("Play track catalog credential is unavailable");
  }
  let account;
  try {
    account = JSON.parse(serialized);
  } catch {
    throw new Error("Play track catalog credential is invalid");
  }
  // fail generically before oauth when required fields are absent
  if (!account || account.type !== "service_account" ||
    typeof account.client_email !== "string" || account.client_email.length < 1 ||
    typeof account.private_key !== "string" || account.private_key.length < 1) {
    throw new Error("Play track catalog credential is invalid");
  }
  return account;
}

// print one filtered read-only receipt for actions diagnostics
async function main() {
  const account = accountFromEnvironment(process.env);
  const client = await createPlayClient(account);
  const receipt = await readTrackCatalog(client);
  process.stdout.write(`${JSON.stringify(receipt)}\n`);
}

// run network diagnostics only when invoked as the program entry point
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await main();
  } catch (error) {
    // retain only the shared client's bounded diagnostics
    const message = error instanceof PlayApiError
      ? error.message
      : "Play track catalog failed";
    process.stderr.write(`${message}\n`);
    process.exitCode = 1;
  }
}
