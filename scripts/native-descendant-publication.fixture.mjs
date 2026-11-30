import { readFileSync } from "node:fs";
import {
  RUNTIME_IMAGE_MATERIAL_INSPECTION_CLASS,
  buildRustRuntimeImageMaterial,
} from "../deploy/scripts/rust-runtime-image-material.mjs";
import { NATIVE_DESCENDANT_PUBLICATION_REQUEST_VERSION } from "./prepare-native-descendant-publication.mjs";
import { nativeCanonicalSha256 } from "./schema-preserving-release.mjs";

const MATERIAL_FIXTURE = new URL(
  "../deploy/scripts/rust-runtime-image-material.fixture.json",
  import.meta.url,
);
export const SOURCE_COMMIT = "a".repeat(40);
export const TARGET_COMMIT = "b".repeat(40);
export const SOURCE_RELEASE = "2099.01.01-1";
export const TARGET_RELEASE = "2099.01.01-2";

// build one inspected native image-material fixture
function inspectedMaterial() {
  const input = JSON.parse(readFileSync(MATERIAL_FIXTURE, "utf8"));
  input.source.commit = TARGET_COMMIT;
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

// build the original closed protected-root membership in canonical order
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

// build one complete ordinary Rust descendant request
export function nativeDescendantRequestFixture({
  operatorSha256 = "c".repeat(64),
  validatorSha256 = "f".repeat(64),
} = {}) {
  const imageMaterial = inspectedMaterial();
  const releaseEvidence = {
    check: {
      conclusion: "success",
      databaseId: 201,
      event: "push",
      headSha: TARGET_COMMIT,
      name: "Check",
      status: "completed",
      url: "https://github.com/anstosa/Ballydidean-Weather/actions/runs/201",
    },
    operatorSha256,
    publish: {
      conclusion: "success",
      databaseId: 202,
      event: "push",
      headBranch: TARGET_RELEASE,
      headSha: TARGET_COMMIT,
      name: "Publish production images",
      status: "completed",
      url: "https://github.com/anstosa/Ballydidean-Weather/actions/runs/202",
    },
    serverImage: `ghcr.io/anstosa/weather-server@sha256:${"d".repeat(64)}`,
    serverImageId: `sha256:${"e".repeat(64)}`,
    targetCommit: TARGET_COMMIT,
    targetRelease: TARGET_RELEASE,
    validatorSha256,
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
    release: TARGET_RELEASE,
    sourceCommit: TARGET_COMMIT,
  };
  const sourceTree = protectedTree();
  return {
    imagePublicationProof,
    releaseEvidence,
    requestVersion: NATIVE_DESCENDANT_PUBLICATION_REQUEST_VERSION,
    sourceCommit: SOURCE_COMMIT,
    sourcePublicationSha256: "3".repeat(64),
    sourceRelease: SOURCE_RELEASE,
    sourceTree,
    targetTree: structuredClone(sourceTree),
  };
}
