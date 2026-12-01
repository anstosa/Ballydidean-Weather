import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import {
  RUNTIME_IMAGE_MATERIAL_INSPECTION_CLASS,
  buildRustRuntimeImageMaterial,
} from "../deploy/scripts/rust-runtime-image-material.mjs";
import {
  NATIVE_DASHBOARD_PUBLICATION_CONTRACT_VERSION,
  NATIVE_DASHBOARD_PUBLICATION_REQUEST_VERSION,
  prepareNativeDashboardPublication,
  validateNativeDashboardPublication,
} from "./prepare-native-dashboard-publication.mjs";
import {
  LEGACY_CONTRACT_VERSION,
  nativeCanonicalSha256,
  validateProtectedTrees,
} from "./schema-preserving-release.mjs";

const SCRIPT = new URL("./prepare-native-dashboard-publication.mjs", import.meta.url).pathname;
const INSTALLED_VALIDATOR = new URL("./schema-preserving-release.mjs", import.meta.url).pathname;
const MATERIAL_FIXTURE = new URL(
  "../deploy/scripts/rust-runtime-image-material.fixture.json",
  import.meta.url,
);
const CORE_COMMIT = "a".repeat(40);
const TARGET_COMMIT = "b".repeat(40);
const CORE_RELEASE = "2099.01.01-1";
const TARGET_RELEASE = "2099.01.01-2";

// build one independently inspected native image-material fixture
function inspectedMaterial(targetCommit) {
  const input = JSON.parse(readFileSync(MATERIAL_FIXTURE, "utf8"));
  input.source.commit = targetCommit;
  const material = buildRustRuntimeImageMaterial(input);
  material.artifactClass = RUNTIME_IMAGE_MATERIAL_INSPECTION_CLASS;
  material.inspection = {
    extractedFileBytes: true,
    provesBuildIdentity: false,
    provesElfArchitecture: true,
    provesImageIdentity: false,
    provesPlatform: false,
    provesSourceIdentity: false,
  };
  return material;
}

// retain the predecessor protected membership in canonical order
function protectedTree() {
  return [
    "Dockerfile",
    "deploy/scripts/common.sh",
    "deploy/scripts/update.sh",
    "package-lock.json",
    "packages/database/migrations/0020_adjustment_revision_frontier.sql",
    "packages/database/migrations/0023_forecast_product_read_index.sql",
    "packages/forecast-adjustment/src/maintenance-capture-epoch.ts",
  ].map((path, index) => ({ path, sha256: String(index + 1).repeat(64) }));
}

// build one complete web-only native publication request
function requestFixture(targetRelease = TARGET_RELEASE, targetCommit = TARGET_COMMIT) {
  const imageMaterial = inspectedMaterial(targetCommit);
  const releaseEvidence = {
    check: {
      conclusion: "success",
      databaseId: 301,
      event: "push",
      headSha: targetCommit,
      name: "Check",
      status: "completed",
      url: "https://github.com/anstosa/Ballydidean-Weather/actions/runs/301",
    },
    operatorSha256: "c".repeat(64),
    publish: {
      conclusion: "success",
      databaseId: 302,
      event: "push",
      headBranch: targetRelease,
      headSha: targetCommit,
      name: "Publish production images",
      status: "completed",
      url: "https://github.com/anstosa/Ballydidean-Weather/actions/runs/302",
    },
    serverImage: `ghcr.io/anstosa/weather-server@sha256:${"d".repeat(64)}`,
    serverImageId: `sha256:${"e".repeat(64)}`,
    targetCommit,
    targetRelease,
    validatorSha256: "f".repeat(64),
    webImage: `ghcr.io/anstosa/weather-web@sha256:${"1".repeat(64)}`,
    webImageId: `sha256:${"2".repeat(64)}`,
  };
  const imagePublicationProof = {
    contractVersion: "weather-native-image-publication-proof/v1",
    generation: "rust-v1",
    imageMaterial,
    imageMaterialSha256: nativeCanonicalSha256(imageMaterial),
    publishedImages: [
      {
        configId: releaseEvidence.serverImageId,
        materialManifestSha256: imageMaterial.images[0].materialManifestSha256,
        name: "server",
        reference: releaseEvidence.serverImage,
      },
      {
        configId: releaseEvidence.webImageId,
        materialManifestSha256: imageMaterial.images[1].materialManifestSha256,
        name: "web",
        reference: releaseEvidence.webImage,
      },
    ],
    release: targetRelease,
    sourceCommit: targetCommit,
  };
  const coreTree = protectedTree();
  return {
    coreCommit: CORE_COMMIT,
    corePublicationSha256: "3".repeat(64),
    coreRelease: CORE_RELEASE,
    coreTree,
    imagePublicationProof,
    releaseEvidence,
    requestVersion: NATIVE_DASHBOARD_PUBLICATION_REQUEST_VERSION,
    sourceCommit: CORE_COMMIT,
    sourcePublicationSha256: "3".repeat(64),
    sourceRelease: CORE_RELEASE,
    sourceWebImage: `ghcr.io/anstosa/weather-web@sha256:${"4".repeat(64)}`,
    sourceWebImageId: `sha256:${"5".repeat(64)}`,
    targetTree: structuredClone(coreTree),
  };
}

// bind the dashboard fixture to the reviewed rain-rate inventory refresh
function rainInventoryRequest(
  targetRelease = "2026.12.01-1",
  targetCommit = "9518ce533757eb4654e520769740a991667709bc",
) {
  const request = requestFixture(targetRelease, targetCommit);
  request.coreRelease = request.sourceRelease = "2026.11.30-2";
  request.coreCommit = request.sourceCommit = "c765fd81364cd71f81a7c6f6c3d39f387278acb0";
  request.corePublicationSha256 = request.sourcePublicationSha256 =
    "30f026d8c9b4764a8cf36599ed7cf08c7867b8c51e310852d26cfea11c2d6ae4";
  const path = "config/backend-runtime-inventory.json";
  request.coreTree.splice(1, 0, { path, sha256: "29ce35922f128f68bd2bb958667e4a7cc52430148ee2cb8778275eb5d7cc36fa" });
  request.targetTree.splice(1, 0, { path, sha256: "5869735946d551fdddb89eb58f2c08e3c021669ea60e97736c5fa391acce8e0a" });
  return request;
}

// write one private bounded request for the command interface
function privateJson(directory, value) {
  const path = join(directory, "request.json");
  writeFileSync(path, `${JSON.stringify(value)}\n`, { mode: 0o600 });
  chmodSync(path, 0o600);
  return path;
}

// prove the publication binds web identity while retaining the exact core tree
test("prepares one exact native dashboard publication", () => {
  const request = requestFixture();
  const publication = prepareNativeDashboardPublication(request);
  assert.equal(publication.contractVersion, NATIVE_DASHBOARD_PUBLICATION_CONTRACT_VERSION);
  assert.equal(publication.coreRelease, CORE_RELEASE);
  assert.equal(publication.sourceRelease, CORE_RELEASE);
  assert.equal(publication.targetRelease, TARGET_RELEASE);
  assert.deepEqual(publication.coreTree, publication.targetTree);
  assert.equal(
    validateNativeDashboardPublication(
      publication,
      TARGET_RELEASE,
      CORE_RELEASE,
      CORE_RELEASE,
    ),
    publication,
  );
});

// prove the installed cli admits the exact reviewed inventory refresh
test("CLI prepares validates and projects the rain-rate dashboard publication", () => {
  const request = rainInventoryRequest();
  const directory = mkdtempSync(join(tmpdir(), "native-dashboard-publication-"));
  try {
    const requestPath = privateJson(directory, request);
    const prepared = spawnSync(process.execPath, [SCRIPT, requestPath], { encoding: "utf8" });
    assert.equal(prepared.status, 0, prepared.stderr);
    const publication = JSON.parse(prepared.stdout);
    const publicationPath = join(directory, "publication.json");
    writeFileSync(publicationPath, `${JSON.stringify(publication)}\n`, { mode: 0o600 });
    const validated = spawnSync(process.execPath, [
      INSTALLED_VALIDATOR,
      "validate-dashboard-publication",
      publicationPath,
      request.releaseEvidence.targetRelease,
      request.coreRelease,
      request.sourceRelease,
    ], { encoding: "utf8" });
    assert.equal(validated.status, 0, validated.stderr);
    const field = spawnSync(process.execPath, [
      INSTALLED_VALIDATOR,
      "field",
      publicationPath,
      "targetWebImage",
    ], { encoding: "utf8" });
    assert.equal(field.status, 0, field.stderr);
    assert.equal(field.stdout.trim(), request.releaseEvidence.webImage);
  } finally {
    rmSync(directory, { force: true, recursive: true });
  }
});

// prove a dashboard publication cannot mutate core-protected source bytes
test("rejects protected tree and independent image drift", () => {
  const treeDrift = requestFixture();
  treeDrift.targetTree[0].sha256 = "9".repeat(64);
  assert.throws(
    () => prepareNativeDashboardPublication(treeDrift),
    /protected tree drifted/u,
  );

  const imageDrift = requestFixture();
  imageDrift.imagePublicationProof.publishedImages[1].configId = `sha256:${"8".repeat(64)}`;
  assert.throws(
    () => prepareNativeDashboardPublication(imageDrift),
    /publishedImages\[1\] differs/u,
  );
});

// admit only the exact approved inventory delta in the dashboard lane
test("admits the rain-rate inventory refresh only for its bound dashboard release", () => {
  const request = rainInventoryRequest();
  assert.equal(prepareNativeDashboardPublication(request).targetRelease, "2026.12.01-1");
  assert.throws(
    () => validateProtectedTrees(request.coreTree, request.targetTree, LEGACY_CONTRACT_VERSION),
    /protected tree drifted at config\/backend-runtime-inventory\.json/u,
  );

  // refuse arbitrary old or new inventory bytes and unrelated protected changes
  for (const [tree, index] of [["coreTree", 1], ["targetTree", 1], ["targetTree", 2]]) {
    const forged = rainInventoryRequest();
    forged[tree][index].sha256 = "9".repeat(64);
    assert.throws(() => prepareNativeDashboardPublication(forged), /protected tree drifted/u);
  }

  const differentCore = rainInventoryRequest();
  differentCore.coreCommit = differentCore.sourceCommit = CORE_COMMIT;
  assert.throws(() => prepareNativeDashboardPublication(differentCore), /protected tree drifted/u);
  const differentPublication = rainInventoryRequest();
  differentPublication.corePublicationSha256 = differentPublication.sourcePublicationSha256 = "9".repeat(64);
  assert.throws(() => prepareNativeDashboardPublication(differentPublication), /protected tree drifted/u);
  const differentSource = rainInventoryRequest();
  differentSource.sourceRelease = "2026.11.30-3";
  assert.throws(() => prepareNativeDashboardPublication(differentSource), /protected tree drifted/u);
  assert.throws(() => prepareNativeDashboardPublication(rainInventoryRequest("2026.12.01-2")), /protected tree drifted/u);
  assert.throws(() => prepareNativeDashboardPublication(rainInventoryRequest("2026.12.01-1", TARGET_COMMIT)), /protected tree drifted/u);
});
