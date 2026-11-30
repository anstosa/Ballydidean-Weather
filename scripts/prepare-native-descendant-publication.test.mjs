import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import {
  prepareNativeDescendantPublication,
} from "./prepare-native-descendant-publication.mjs";
import {
  NATIVE_DESCENDANT_PUBLICATION_CONTRACT_VERSION,
  validatePublication,
} from "./schema-preserving-release.mjs";
import {
  SOURCE_COMMIT,
  TARGET_COMMIT,
  TARGET_RELEASE,
  nativeDescendantRequestFixture,
} from "./native-descendant-publication.fixture.mjs";

const SCRIPT = new URL("./prepare-native-descendant-publication.mjs", import.meta.url).pathname;
const requestFixture = nativeDescendantRequestFixture;

// write one bounded request for the actual command interface
function privateJson(directory, value) {
  const path = join(directory, "request.json");
  writeFileSync(path, `${JSON.stringify(value)}\n`, { mode: 0o600 });
  chmodSync(path, 0o600);
  return path;
}

// prove the pure projection binds direct source identity and equal protected trees
test("prepares one exact ordinary native descendant", () => {
  const request = requestFixture();
  const publication = prepareNativeDescendantPublication(request);
  assert.equal(
    publication.contractVersion,
    NATIVE_DESCENDANT_PUBLICATION_CONTRACT_VERSION,
  );
  assert.equal(publication.sourceGeneration, "rust-v1");
  assert.equal(publication.targetGeneration, "rust-v1");
  assert.equal(publication.sourceCommit, SOURCE_COMMIT);
  assert.equal(publication.sourcePublicationSha256, request.sourcePublicationSha256);
  assert.deepEqual(publication.sourceTree, publication.targetTree);
  assert.equal(validatePublication(publication, TARGET_RELEASE), publication);
});

// prove the actual CLI emits the same admitted descendant document
test("CLI emits the same deterministic native descendant", () => {
  const request = requestFixture();
  const directory = mkdtempSync(join(tmpdir(), "native-descendant-publication-"));
  try {
    const result = spawnSync(process.execPath, [SCRIPT, privateJson(directory, request)], {
      encoding: "utf8",
    });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(JSON.parse(result.stdout), prepareNativeDescendantPublication(request));
  } finally {
    rmSync(directory, { force: true, recursive: true });
  }
});

// prove the installed shared validator CLI admits the new closed contract
test("installed validator CLI accepts the native descendant", () => {
  const publication = prepareNativeDescendantPublication(requestFixture());
  const directory = mkdtempSync(join(tmpdir(), "native-descendant-validator-"));
  const installed = new URL("./schema-preserving-release.mjs", import.meta.url).pathname;
  try {
    const path = join(directory, "publication.json");
    writeFileSync(path, `${JSON.stringify(publication, null, 2)}\n`, { mode: 0o600 });
    chmodSync(path, 0o600);
    const result = spawnSync(process.execPath, [
      installed,
      "validate-publication",
      path,
      TARGET_RELEASE,
    ], { encoding: "utf8" });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(JSON.parse(result.stdout), publication);
  } finally {
    rmSync(directory, { force: true, recursive: true });
  }
});

// prove protected membership and bytes cannot drift between native releases
test("rejects every protected tree change", () => {
  const changed = requestFixture();
  changed.targetTree[0].sha256 = "9".repeat(64);
  assert.throws(
    () => prepareNativeDescendantPublication(changed),
    /protected tree drifted/u,
  );

  const removed = requestFixture();
  removed.targetTree.pop();
  assert.throws(
    () => prepareNativeDescendantPublication(removed),
    /missing required path|length drifted/u,
  );
});

// prove source, workflow and image identities cannot be self-rebound
test("rejects source and independent publication evidence drift", () => {
  const sameCommit = requestFixture();
  sameCommit.sourceCommit = TARGET_COMMIT;
  assert.throws(
    () => prepareNativeDescendantPublication(sameCommit),
    /identity differs/u,
  );

  const failedCheck = requestFixture();
  failedCheck.releaseEvidence.check.conclusion = "failure";
  assert.throws(
    () => prepareNativeDescendantPublication(failedCheck),
    /exact successful target push/u,
  );

  const changedImage = requestFixture();
  changedImage.imagePublicationProof.publishedImages[0].configId = `sha256:${"8".repeat(64)}`;
  assert.throws(
    () => prepareNativeDescendantPublication(changedImage),
    /publishedImages\[0\] differs/u,
  );
});
