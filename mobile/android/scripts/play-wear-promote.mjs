#!/usr/bin/env node

import { pathToFileURL } from "node:url";

import { createPlayClient, packageName, wearInternalTrack } from "./play-api-client.mjs";

const productionTrack = "wear:production";
const encodedInternalTrack = encodeURIComponent(wearInternalTrack);
const encodedProductionTrack = encodeURIComponent(productionTrack);
const releaseStatuses = new Set(["completed", "draft", "halted", "inProgress"]);
const lifecycleStates = new Set([
  "DRAFT",
  "NOT_SENT_FOR_REVIEW",
  "IN_REVIEW",
  "APPROVED_NOT_PUBLISHED",
  "NOT_APPROVED",
  "PUBLISHED"
].map((state) => `RELEASE_LIFECYCLE_STATE_${state}`));

// require one positive publisher version code without coercing unsafe input
function version(value) {
  const text = String(value);
  // reject zero, fractions, overflow and the publisher ceiling
  if (!/^[1-9][0-9]{0,9}$/u.test(text) || Number(text) > 2_100_000_000) {
    throw new Error("Play returned an invalid version code");
  }
  return Number(text);
}

// validate every irreversible promotion input before opening a play edit
function validatePromotion({ client, versionCode, versionName, consoleConfirmed }) {
  // require the fixed request interface rather than accepting an implicit global client
  if (!client || typeof client.request !== "function") {
    throw new Error("Wear production promotion client is invalid");
  }
  // bind promotion to one exact allocator result
  if (!Number.isSafeInteger(versionCode) || version(versionCode) !== versionCode) {
    throw new Error("Wear production versionCode must be a positive bounded integer");
  }
  // retain the same version-name grammar as signed release preparation
  if (typeof versionName !== "string" ||
      !/^[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:-[A-Za-z0-9][A-Za-z0-9.-]*)?$/u.test(versionName)) {
    throw new Error("Wear production versionName must be an explicit Android version");
  }
  // require the operator's current publishing-overview and concurrency confirmation
  if (consoleConfirmed !== true) {
    throw new Error("Wear production promotion requires confirmed Play Console isolation");
  }
}

// bind every request to the edit identity returned by google
function editPath(document) {
  // exclude malformed identifiers from request paths and diagnostics
  if (typeof document?.id !== "string" || !/^[A-Za-z0-9_-]+$/u.test(document.id)) {
    throw new Error("Play returned an invalid edit identity");
  }
  return `edits/${document.id}`;
}

// require a documented collection while permitting an omitted empty protobuf field
function collection(document, key) {
  const values = document?.[key] ?? [];
  // fail closed on malformed successful publisher responses
  if (!document || typeof document !== "object" || Array.isArray(document) || !Array.isArray(values)) {
    throw new Error(`Play returned an invalid ${key} collection`);
  }
  return values;
}

// normalize only release identity fields needed to prove track isolation
function checkedRelease(release) {
  // reject missing or future statuses instead of hiding active rollout state
  if (!release || typeof release !== "object" || Array.isArray(release) ||
      !releaseStatuses.has(release.status) || !Array.isArray(release.versionCodes)) {
    throw new Error("Play returned an invalid track release");
  }
  // require every release to identify at least one bounded artifact
  if (release.versionCodes.length === 0) {
    throw new Error("Play returned an invalid track release");
  }
  const name = release.name ?? null;
  // retain only a bounded optional release name for comparison
  if (name !== null && (typeof name !== "string" || name.length < 1 || name.length > 160 || /[\u0000-\u001f\u007f]/u.test(name))) {
    throw new Error("Play returned an invalid track release");
  }
  return {
    name,
    status: release.status,
    versionCodes: release.versionCodes.map((code) => version(code))
  };
}

// normalize one track and reject duplicate version codes inside a release
function checkedTrack(track) {
  // require one exact bounded publisher track name
  if (!track || typeof track !== "object" || Array.isArray(track) ||
      typeof track.track !== "string" || track.track.length < 1 || track.track.length > 160 ||
      /[\u0000-\u001f\u007f]/u.test(track.track)) {
    throw new Error("Play returned an invalid track identity");
  }
  const releases = collection(track, "releases").map(checkedRelease);
  // reject ambiguous duplicate artifact assignments within any release
  if (releases.some((release) => new Set(release.versionCodes).size !== release.versionCodes.length)) {
    throw new Error("Play returned duplicate track version codes");
  }
  return { track: track.track, releases };
}

// reduce the full catalog to unique track release state
function checkedCatalog(document) {
  const tracks = collection(document, "tracks").map(checkedTrack);
  const names = tracks.map((track) => track.track);
  // reject duplicate or missing track records before comparing isolation
  if (tracks.length === 0 || new Set(names).size !== names.length) {
    throw new Error("Play returned an ambiguous track catalog");
  }
  return tracks;
}

// compare normalized publisher documents without relying on object key order
function sameTrack(left, right) {
  return JSON.stringify(left) === JSON.stringify(right);
}

// retain every non-production track as an immutable transaction snapshot
function nonTargetSnapshot(tracks) {
  return tracks
    .filter((track) => track.track !== productionTrack)
    .sort((left, right) => left.track.localeCompare(right.track));
}

// require one catalog entry to equal its exact track endpoint
function exactTrack(tracks, document, expectedTrack) {
  const catalog = tracks.find((track) => track.track === expectedTrack);
  const exact = checkedTrack(document);
  // never substitute phone, missing or inconsistent form-factor state
  if (!catalog || exact.track !== expectedTrack || !sameTrack(catalog, exact)) {
    throw new Error(`Play did not confirm exact ${expectedTrack} state`);
  }
  return exact;
}

// require the source track to contain only the signed release being promoted
function verifyInternalSource(track, versionCode, versionName) {
  const matching = track.releases.length === 1 &&
    track.releases[0].status === "completed" &&
    track.releases[0].name === versionName &&
    track.releases[0].versionCodes.length === 1 &&
    track.releases[0].versionCodes[0] === versionCode;
  // reject draft, mixed, old or differently named internal releases
  if (!matching) {
    throw new Error("Play internal track does not contain the exact completed Wear release");
  }
}

// allow promotion only into an empty track or over one older completed release
function verifyProductionTarget(track, versionCode) {
  // accept the first production release without inventing a staged rollout
  if (track.releases.length === 0) {
    return;
  }
  const current = track.releases[0];
  const normal = track.releases.length === 1 && current.status === "completed" &&
    current.versionCodes.length === 1 && current.versionCodes[0] < versionCode;
  // reject drafts, in-progress rollouts, multiple releases and equal/newer codes
  if (!normal) {
    throw new Error("Wear production track is not safely replaceable by this release");
  }
}

// prove the source code remains present in Play's uploaded bundle inventory
function verifyBundle(document, versionCode) {
  const bundles = collection(document, "bundles");
  // require every bundle record to have a bounded code before searching it
  const codes = bundles.map((bundle) => version(bundle?.versionCode));
  if (!codes.includes(versionCode)) {
    throw new Error("Play bundle inventory does not contain the Wear release");
  }
}

// verify one exact completed production assignment
function verifyProductionRelease(document, versionCode, versionName) {
  const track = checkedTrack(document);
  const matching = track.track === productionTrack && track.releases.length === 1 &&
    track.releases[0].status === "completed" && track.releases[0].name === versionName &&
    track.releases[0].versionCodes.length === 1 && track.releases[0].versionCodes[0] === versionCode;
  // never certify another form factor, rollout or version
  if (!matching) {
    throw new Error("Play did not confirm the exact completed Wear production release");
  }
  return track;
}

// prove that the independent readback preserved all non-production tracks
function verifyUnchangedTracks(before, document) {
  const after = nonTargetSnapshot(checkedCatalog(document));
  // detect any phone, internal or testing-track mutation included by the commit
  if (!sameTrack(before, after)) {
    throw new Error("Play changed a non-production track during Wear promotion");
  }
}

// promote one already uploaded internal Wear release without uploading or editing listings
export async function promoteWearRelease({ client, versionCode, versionName, consoleConfirmed = false }) {
  validatePromotion({ client, versionCode, versionName, consoleConfirmed });
  const root = editPath(await client.request("edits", { method: "POST", body: {} }));
  let committed = false;
  let commitAttempted = false;
  let stage = "inspect";
  let failure;
  try {
    const tracks = checkedCatalog(await client.request(`${root}/tracks`));
    const before = nonTargetSnapshot(tracks);
    const internal = exactTrack(
      tracks,
      await client.request(`${root}/tracks/${encodedInternalTrack}`),
      wearInternalTrack
    );
    const production = exactTrack(
      tracks,
      await client.request(`${root}/tracks/${encodedProductionTrack}`),
      productionTrack
    );
    verifyInternalSource(internal, versionCode, versionName);
    verifyProductionTarget(production, versionCode);
    verifyBundle(await client.request(`${root}/bundles`), versionCode);
    stage = "update-production";
    const release = { name: versionName, status: "completed", versionCodes: [String(versionCode)] };
    verifyProductionRelease(await client.request(`${root}/tracks/${encodedProductionTrack}`, {
      method: "PUT",
      body: { track: productionTrack, releases: [release] }
    }), versionCode, versionName);
    verifyProductionRelease(
      await client.request(`${root}/tracks/${encodedProductionTrack}`),
      versionCode,
      versionName
    );
    verifyUnchangedTracks(before, await client.request(`${root}/tracks`));
    stage = "validate";
    await client.request(`${root}:validate`, { method: "POST" });
    stage = "commit";
    commitAttempted = true;
    await client.request(
      `${root}:commit?changesInReviewBehavior=ERROR_IF_IN_REVIEW`,
      { method: "POST" }
    );
    committed = true;
    stage = "readback";
    const readback = editPath(await client.request("edits", { method: "POST", body: {} }));
    let readbackFailure;
    try {
      const readbackCatalog = await client.request(`${readback}/tracks`);
      verifyUnchangedTracks(before, readbackCatalog);
      verifyProductionRelease(
        await client.request(`${readback}/tracks/${encodedProductionTrack}`),
        versionCode,
        versionName
      );
    } catch (error) {
      readbackFailure = error;
      throw error;
    } finally {
      try {
        await client.request(readback, { method: "DELETE" });
      } catch {
        // do not hide a stronger post-commit verification failure
        if (!readbackFailure) {
          throw new Error("Play production readback edit cleanup failed");
        }
      }
    }
    return {
      packageName,
      track: productionTrack,
      versionCode,
      versionName,
      status: "completed",
      committed: true,
      reviewSubmissionRequested: true,
      publicAvailabilityVerified: false
    };
  } catch (error) {
    const boundary = committed
      ? " after commit; do not retry this promotion"
      : commitAttempted
        ? "; commit outcome unverified; do not retry this promotion"
        : " before commit";
    failure = new Error(`Wear production promotion failed at ${stage}${boundary}: ${error.message}`);
    throw failure;
  } finally {
    // abandon only an edit that was definitely not committed
    if (!committed) {
      try {
        await client.request(root, { method: "DELETE" });
      } catch {
        // retain the primary bounded failure while recording cleanup uncertainty
        if (failure) {
          failure.message += "; Play edit cleanup also failed";
        } else {
          throw new Error("Play edit cleanup failed");
        }
      }
    }
  }
}

// validate one documented lifecycle record before comparing release identity
function checkedLifecycleRelease(release) {
  // require bounded identities, a known state and a nonempty artifact collection
  if (!release || typeof release !== "object" || Array.isArray(release) ||
      typeof release.releaseName !== "string" || release.releaseName.length < 1 ||
      release.releaseName.length > 160 || /[\u0000-\u001f\u007f]/u.test(release.releaseName) ||
      typeof release.track !== "string" || release.track.length < 1 || release.track.length > 160 ||
      /[\u0000-\u001f\u007f]/u.test(release.track) ||
      !lifecycleStates.has(release.releaseLifecycleState) ||
      !Array.isArray(release.activeArtifacts) || release.activeArtifacts.length === 0) {
    throw new Error("Play returned an invalid Wear production lifecycle");
  }
  const artifacts = release.activeArtifacts.map((artifact) => artifact?.versionCode);
  // the lifecycle API documents numeric artifact codes, not edit-style strings
  if (artifacts.some((code) => !Number.isSafeInteger(code) || version(code) !== code) ||
      new Set(artifacts).size !== artifacts.length) {
    throw new Error("Play returned an invalid Wear production lifecycle");
  }
  return {
    releaseName: release.releaseName,
    track: release.track,
    activeArtifacts: artifacts,
    releaseLifecycleState: release.releaseLifecycleState
  };
}

// read the non-edit release lifecycle without mutating any Play state
export async function readWearReleaseLifecycle(client, { versionCode, versionName }) {
  validatePromotion({ client, versionCode, versionName, consoleConfirmed: true });
  const document = await client.request(`tracks/${encodedProductionTrack}/releases`);
  const releases = collection(document, "releases").map(checkedLifecycleRelease);
  // refuse an incomplete lifecycle page rather than hiding another matching record
  if (document.nextPageToken !== undefined && document.nextPageToken !== "") {
    throw new Error("Play returned an incomplete Wear production lifecycle");
  }
  // require one unambiguous lifecycle record for the exact production release
  const matching = releases.filter((release) =>
    release.releaseName === versionName && release.track === productionTrack &&
    release.activeArtifacts.length === 1 && release.activeArtifacts[0] === versionCode);
  if (matching.length !== 1) {
    throw new Error("Play did not return one exact Wear production lifecycle");
  }
  return {
    lifecycleState: matching[0].releaseLifecycleState,
    publicAvailabilityVerified:
      matching[0].releaseLifecycleState === "RELEASE_LIFECYCLE_STATE_PUBLISHED"
  };
}

// execute promotion only after validating public inputs and private credential shape
async function main() {
  const versionCode = version(process.env.VERSION_CODE);
  const versionName = process.env.VERSION_NAME;
  const consoleConfirmed = process.env.PLAY_CONSOLE_CONFIRMED === "true";
  // validate confirmation and release identity before parsing credentials or using network
  validatePromotion({ client: { request() {} }, versionCode, versionName, consoleConfirmed });
  let account;
  try {
    account = JSON.parse(process.env.PLAY_SERVICE_ACCOUNT_JSON);
  } catch {
    throw new Error("Play credential is unavailable or invalid");
  }
  // reject non-service-account documents before OAuth without echoing private fields
  if (!account || account.type !== "service_account" ||
      typeof account.client_email !== "string" || account.client_email.length < 1 ||
      typeof account.private_key !== "string" || account.private_key.length < 1) {
    throw new Error("Play credential is unavailable or invalid");
  }
  const client = await createPlayClient(account);
  const receipt = await promoteWearRelease({ client, versionCode, versionName, consoleConfirmed });
  try {
    const lifecycle = await readWearReleaseLifecycle(client, { versionCode, versionName });
    process.stdout.write(`${JSON.stringify({ ...receipt, ...lifecycle })}\n`);
  } catch {
    // a diagnostic endpoint cannot invalidate or retry a verified irreversible commit
    process.stdout.write(`${JSON.stringify({ ...receipt, lifecycleState: "unavailable" })}\n`);
  }
}

// allow request-contract tests to import the promoter without contacting google
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await main();
  } catch (error) {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 1;
  }
}
