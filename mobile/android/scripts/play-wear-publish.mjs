#!/usr/bin/env node

import { createHash } from "node:crypto";
import { appendFile, readFile } from "node:fs/promises";
import { pathToFileURL } from "node:url";
import { createPlayClient, packageName, wearInternalTrack } from "./play-api-client.mjs";

const track = wearInternalTrack;
const encodedTrack = encodeURIComponent(track);

// reject malformed or exhausted version codes rather than silently ignoring evidence
function version(value) {
  const text = String(value);
  // accept only exact positive decimal codes within play's limit
  if (!/^[1-9][0-9]{0,9}$/u.test(text) || Number(text) > 2_100_000_000) {
    throw new Error("Play returned an invalid version code");
  }
  return Number(text);
}

// require collection shapes while accepting omitted empty protobuf collections
function collection(document, key) {
  const values = document?.[key] ?? [];
  // reject malformed successful responses before authorizing another mutation
  if (!document || typeof document !== "object" || !Array.isArray(values)) {
    throw new Error(`Play returned an invalid ${key} collection`);
  }
  return values;
}

// bind every endpoint to the edit actually created by google
function editPath(document) {
  // prevent malformed edit identifiers from changing endpoint scope
  if (typeof document?.id !== "string" || !/^[A-Za-z0-9_-]+$/u.test(document.id)) {
    throw new Error("Play returned an invalid edit identity");
  }
  return `edits/${document.id}`;
}

// require the exact completed watch release rather than any successful track response
function verifyTrack(document, versionCode, versionName) {
  const releases = collection(document, "releases");
  const matching = releases.some((release) =>
    release?.status === "completed" && release.name === versionName &&
    Array.isArray(release.versionCodes) && release.versionCodes.length === 1 &&
    version(release.versionCodes[0]) === versionCode);
  // never certify a phone track or a different watch build
  if (document.track !== track || !matching) {
    throw new Error("Play did not confirm the exact completed Wear release");
  }
}

// validate the reviewed screenshot before any publisher request
function verifyScreenshot(bytes) {
  const image = Buffer.from(bytes ?? []);
  const signature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
  // accept only a bounded square png with the required wear dimensions
  if (image.length < 33 || image.length > 8 * 1024 * 1024 ||
      !image.subarray(0, 8).equals(signature) || image.readUInt32BE(8) !== 13 ||
      image.toString("ascii", 12, 16) !== "IHDR" || image.readUInt32BE(16) < 384 ||
      image.readUInt32BE(16) > 3840 || image.readUInt32BE(16) !== image.readUInt32BE(20)) {
    throw new Error("Wear screenshot must be a square PNG between 384 and 3840 pixels");
  }
  return image;
}

// reject wrong artifacts and unsafe inputs before creating a private edit
function validateRelease({ versionCode, versionName, bundle, screenshot }) {
  // require a numeric allocator output rather than coercing caller input
  if (!Number.isSafeInteger(versionCode) || version(versionCode) !== versionCode) {
    throw new Error("Wear versionCode must be a positive bounded integer");
  }
  // keep release names single-line and aligned with prepare-release
  if (typeof versionName !== "string" || !/^[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:-[A-Za-z0-9][A-Za-z0-9.-]*)?$/u.test(versionName)) {
    throw new Error("Wear versionName must be an explicit Android version");
  }
  const bytes = Buffer.from(bundle ?? []);
  // signed artifact verification remains a required workflow prerequisite
  if (bytes.length < 4 || bytes.length > 128 * 1024 * 1024 || bytes.readUInt32LE(0) !== 0x04034b50) {
    throw new Error("Wear bundle must be the verified bounded AAB artifact");
  }
  return { bundle: bytes, screenshot: verifyScreenshot(screenshot) };
}

// preserve existing localized artwork and fill only missing wear screenshot slots
async function ensureScreenshots(client, root, screenshot) {
  const listings = collection(await client.request(`${root}/listings`), "listings");
  const languages = listings.map((listing) => listing?.language);
  // require explicit unique listing languages before attempting localized uploads
  if (languages.length === 0 || new Set(languages).size !== languages.length ||
      languages.some((language) => typeof language !== "string" || !/^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$/u.test(language))) {
    throw new Error("Wear publication requires valid localized store listings");
  }
  let uploads = 0;
  const digest = createHash("sha1").update(screenshot).digest("hex");
  // add one reviewed screenshot only where the listing has no wear screenshot
  for (const language of languages) {
    const path = `${root}/listings/${encodeURIComponent(language)}/wearScreenshots`;
    const existing = collection(await client.request(path), "images");
    // never delete or replace a user's existing listing images
    if (existing.length > 0) {
      continue;
    }
    const uploaded = await client.request(path, { method: "POST", media: screenshot, contentType: "image/png" });
    // bind google's image response to the exact reviewed bytes
    if (typeof uploaded?.image?.id !== "string" || !uploaded.image.id || uploaded.image.sha1 !== digest) {
      throw new Error("Play did not verify the uploaded Wear screenshot");
    }
    const confirmed = collection(await client.request(path), "images");
    // require the new image to be present inside this same edit
    if (!confirmed.some((image) => image.id === uploaded.image.id && image.sha1 === digest)) {
      throw new Error("Play did not retain the uploaded Wear screenshot");
    }
    uploads += 1;
  }
  return uploads;
}

// compare allocated codes with assigned releases and unassigned uploaded artifacts
async function highestUploadedCode(client, root) {
  const tracks = collection(await client.request(`${root}/tracks`), "tracks");
  const bundles = collection(await client.request(`${root}/bundles`), "bundles");
  const apks = collection(await client.request(`${root}/apks`), "apks");
  // require the exact existing internal watch track before uploading any bytes
  if (!tracks.some((item) => item?.track === track)) {
    throw new Error("Play catalog does not contain the confirmed Wear internal track");
  }
  let highest = 0;
  // include every form factor without modifying any of those tracks
  for (const item of tracks) {
    // require actual track names before trusting the version evidence
    if (typeof item?.track !== "string" || !item.track) {
      throw new Error("Play returned an invalid track identity");
    }
    // inspect all releases including draft and inactive entries
    for (const release of collection(item, "releases")) {
      // reject malformed release collections instead of hiding used codes
      if (!Array.isArray(release?.versionCodes)) {
        throw new Error("Play returned invalid release version codes");
      }
      // retain the greatest assigned version code
      for (const code of release.versionCodes) {
        highest = Math.max(highest, version(code));
      }
    }
  }
  // detect consumed uploads even when no track currently references them
  for (const artifact of [...bundles, ...apks]) {
    highest = Math.max(highest, version(artifact?.versionCode));
  }
  return highest;
}

// update only the catalogued wear internal track within one validated transaction
export async function publishWearRelease({
  client,
  versionCode,
  versionName,
  bundle,
  screenshot,
  commit = false,
  submitForReview = false,
  onEvent = () => {}
}) {
  // publication requires a deliberate operator decision about console-ready changes
  if (typeof commit !== "boolean") {
    throw new Error("Wear commit confirmation must be a boolean");
  }
  // review submission requires a separate explicit boolean and a committed edit
  if (typeof submitForReview !== "boolean" || (submitForReview && !commit)) {
    throw new Error("Wear review submission requires an explicit committed release");
  }
  const bytes = validateRelease({ versionCode, versionName, bundle, screenshot });
  const root = editPath(await client.request("edits", { method: "POST", body: {} }));
  let committed = false;
  let stage = "inspect";
  let failure;
  try {
    const highest = await highestUploadedCode(client, root);
    // refuse reuse without guessing that an unreferenced upload is available again
    if (versionCode <= highest) {
      throw new Error(`allocated version code ${versionCode} must exceed visible uploaded code ${highest}`);
    }
    const current = await client.request(`${root}/tracks/${encodedTrack}`, { allowNotFound: true });
    // a missing or mismatched identity never authorizes another track
    if (current?.track !== track) {
      throw new Error("Play did not confirm the catalogued Wear internal track");
    }
    onEvent({ stage, highestUploadedCode: highest, versionCode, track });
    stage = "screenshots";
    onEvent({ stage });
    const screenshotUploads = await ensureScreenshots(client, root, bytes.screenshot);
    stage = "upload-bundle";
    onEvent({ stage, versionCode });
    const uploaded = await client.request(`${root}/bundles`, { method: "POST", media: bytes.bundle });
    const digest = createHash("sha1").update(bytes.bundle).digest("hex");
    // reject an unexpected code or digest before changing any release track
    if (uploaded?.versionCode !== versionCode || uploaded.sha1 !== digest) {
      throw new Error("Play did not verify the exact uploaded Wear bundle");
    }
    stage = "update-track";
    onEvent({ stage, track });
    const release = { name: versionName, status: "completed", versionCodes: [String(versionCode)] };
    const updated = await client.request(`${root}/tracks/${encodedTrack}`, {
      method: "PUT", body: { track, releases: [release] }
    });
    verifyTrack(updated, versionCode, versionName);
    verifyTrack(await client.request(`${root}/tracks/${encodedTrack}`), versionCode, versionName);
    stage = "validate";
    onEvent({ stage });
    await client.request(`${root}:validate`, { method: "POST" });
    // prove upload acceptance without submitting any console-ready changes
    if (!commit) {
      return { packageName, track, versionCode, versionName, status: "validated", screenshotUploads, committed: false };
    }
    stage = "commit";
    onEvent({ stage });
    // select the one deliberate review behavior before the commit request
    const commitQuery = submitForReview
      ? "changesInReviewBehavior=ERROR_IF_IN_REVIEW"
      : "changesNotSentForReview=true&changesInReviewBehavior=ERROR_IF_IN_REVIEW";
    // submit only on the explicit path and never retry with different flags
    await client.request(`${root}:commit?${commitQuery}`, { method: "POST" });
    committed = true;
    stage = "readback";
    onEvent({ stage });
    const readback = editPath(await client.request("edits", { method: "POST", body: {} }));
    try {
      verifyTrack(await client.request(`${readback}/tracks/${encodedTrack}`), versionCode, versionName);
    } finally {
      // close the separate readback edit after the committed edit has been consumed
      await client.request(readback, { method: "DELETE" });
    }
    // distinguish deliberate review submission from the legacy deferred path
    const review = submitForReview
      ? { reviewSubmissionDeferred: false, reviewSubmissionRequested: true }
      : { reviewSubmissionDeferred: true };
    return {
      packageName,
      track,
      versionCode,
      versionName,
      status: "completed",
      screenshotUploads,
      committed: true,
      ...review
    };
  } catch (error) {
    failure = new Error(`Wear publication failed at ${stage}${committed ? " after commit; do not reuse this version code" : "; do not retry an attempted upload with this version code"}: ${error.message}`);
    throw failure;
  } finally {
    // abandon every uncommitted edit without retrying uploads or ambiguous commits
    if (!committed) {
      try {
        await client.request(root, { method: "DELETE" });
      } catch {
        // preserve the original diagnostic while still reporting cleanup failure
        if (failure) {
          failure.message += "; Play edit cleanup also failed";
        } else {
          throw new Error("Play edit cleanup failed");
        }
      }
    }
  }
}

// keep optional summary failures from invalidating a verified irreversible commit
export async function writeReleaseSummary(receipt, {
  path = process.env.GITHUB_STEP_SUMMARY,
  append = appendFile,
  warn = (message) => process.stderr.write(message)
} = {}) {
  // stdout remains the canonical receipt when no summary file is configured
  if (!path) {
    return;
  }
  try {
    await append(path, `Wear API release receipt: \`${JSON.stringify(receipt)}\`\n`);
  } catch {
    warn("Wear receipt verified; optional workflow summary unavailable\n");
  }
}

// keep credentials in private workflow files and expose only the release receipt
async function main() {
  // reject cross-lane invocation before reading any signing or play credential
  if (process.env.RELEASE_FORM_FACTOR !== "wear") {
    throw new Error("Wear publisher requires RELEASE_FORM_FACTOR=wear");
  }
  const mode = process.env.WEAR_PUBLISH_MODE ?? "validate";
  // require an explicit mode rather than silently committing an experiment
  if (mode !== "validate" && mode !== "publish" && mode !== "publish-submit") {
    throw new Error("WEAR_PUBLISH_MODE must be validate, publish or publish-submit");
  }
  const versionCode = version(process.env.VERSION_CODE);
  const versionName = process.env.VERSION_NAME;
  const bundle = await readFile(new URL("../wear/build/outputs/bundle/release/wear-release.aab", import.meta.url));
  const screenshot = await readFile(new URL("../play/wear-screenshots/forecast.png", import.meta.url));
  validateRelease({ versionCode, versionName, bundle, screenshot });
  let account;
  try {
    account = JSON.parse(await readFile(process.env.PLAY_SERVICE_ACCOUNT_FILE, "utf8"));
  } catch {
    throw new Error("Play credential file is unreadable or invalid JSON");
  }
  const client = await createPlayClient(account);
  const receipt = await publishWearRelease({
    client,
    versionCode,
    versionName,
    bundle,
    screenshot,
    commit: mode !== "validate",
    submitForReview: mode === "publish-submit",
    // log bounded stage evidence without private edit identities or api bodies
    onEvent: (event) => process.stdout.write(`${JSON.stringify(event)}\n`)
  });
  process.stdout.write(`${JSON.stringify(receipt)}\n`);
  await writeReleaseSummary(receipt);
}

// allow request-contract tests to import the publisher without contacting google
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await main();
  } catch (error) {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 1;
  }
}
