#!/usr/bin/env node

import { appendFile, readFile } from "node:fs/promises";
import { pathToFileURL } from "node:url";
import { createPlayClient, packageName } from "./play-api-client.mjs";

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

// inspect codes early while permitting only an exact wear bootstrap experiment
export async function inspectRelease(client, release) {
  const edit = await client.request("edits", { method: "POST", body: {} });
  // reject malformed edit identities before constructing another endpoint
  if (typeof edit?.id !== "string" || !/^[A-Za-z0-9_-]+$/u.test(edit.id)) {
    throw new Error("Play edit creation returned an invalid id");
  }
  const root = `edits/${edit.id}`;
  try {
    const result = await client.request(`${root}/tracks`);
    const tracks = result.tracks ?? [];
    // malformed catalogs cannot authorize either release lane
    if (!Array.isArray(tracks)) {
      throw new Error("Play track listing returned an invalid collection");
    }
    let trackAvailable = tracks.some((item) => item.track === release.track);
    // distinguish an absent wear track from catalog or authorization failure
    if (!trackAvailable && release.formFactor === "wear") {
      const exact = await client.request(`${root}/tracks/${encodeURIComponent(release.track)}`, { allowNotFound: true });
      // accept only the requested dedicated track from a successful exact lookup
      if (exact !== null) {
        // refuse a mismatched response instead of falling back to a phone track
        if (exact.track !== release.track) {
          throw new Error("Play returned a different dedicated Wear track");
        }
        tracks.push(exact);
        trackAvailable = true;
      }
    }
    // preserve the existing phone-lane requirement without inventing another track
    if (!trackAvailable && release.formFactor !== "wear") {
      throw new Error(`required Play track ${release.track} is unavailable`);
    }
    const highestObservedCode = highestVisibleCode(tracks);
    // stop non-increasing codes before a signed artifact is built
    if (release.versionCode <= highestObservedCode) {
      throw new Error(`computed version code ${release.versionCode} does not exceed highest visible code ${highestObservedCode}`);
    }
    return {
      formFactor: release.formFactor,
      highestObservedCode,
      note: "visible tracks only; the Wear transaction also checks uploaded bundles and APKs",
      packageName,
      track: release.track,
      trackAvailable,
      bootstrapRequired: !trackAvailable,
      versionCode: release.versionCode
    };
  } finally {
    // discard this inspection edit before building or opening the publication transaction
    await client.request(root, { method: "DELETE" });
  }
}

// authenticate only after local release inputs pass validation
async function main() {
  const release = inputs(process.env);
  let account;
  try {
    account = JSON.parse(await readFile(release.credentialPath, "utf8"));
  } catch {
    throw new Error("Play credential file is unreadable or invalid JSON");
  }
  const receipt = await inspectRelease(await createPlayClient(account), release);
  process.stdout.write(`${JSON.stringify(receipt)}\n`);
  // expose only non-secret evidence to later workflow steps
  if (process.env.GITHUB_OUTPUT) {
    await appendFile(process.env.GITHUB_OUTPUT,
      `track=${release.track}\nhighest_observed_code=${receipt.highestObservedCode}\ntrack_available=${receipt.trackAvailable}\n`, "utf8");
  }
}

// let regression tests import the inspector without opening a play edit
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await main();
  } catch (error) {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 1;
  }
}
