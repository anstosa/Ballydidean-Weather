import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import {
  chmod,
  mkdir,
  mkdtemp,
  readFile,
  rm,
  symlink,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  RUNTIME_IMAGE_MATERIAL_INSPECTION_CLASS,
  buildRustRuntimeImageMaterial,
} from "./rust-runtime-image-material.mjs";
import {
  BOOTSTRAP_APPROVAL_ARTIFACT_VERSION,
  NATIVE_PUBLICATION_REQUEST_VERSION,
  canonicalJsonBytes,
  prepareNativeSchemaPreservingPublication,
} from "../../scripts/prepare-native-schema-preserving-publication.mjs";
import {
  DECLARED_TRANSITION_CONTRACT_VERSION,
  buildReviewedTransitionDeclaration,
  canonicalSha256sumManifest,
  nativeCanonicalSha256,
  sha256,
} from "../../scripts/schema-preserving-release.mjs";

const repoRoot = resolve(import.meta.dirname, "../..");
const gateway = fileURLToPath(new URL("./native-generation-remote-ops.sh", import.meta.url));
const releaseDispatch = fileURLToPath(
  new URL("./native-release-control-remote-dispatch.sh", import.meta.url),
);
const materialFixture = join(repoRoot, "deploy/scripts/rust-runtime-image-material.fixture.json");
const transitionFixture = join(repoRoot, "scripts/predecessor-rust-transition.fixture.json");
const schemaModule = join(repoRoot, "scripts/schema-preserving-release.mjs");
const schemaShell = join(repoRoot, "scripts/schema-preserving-release.sh");
const commit = "a".repeat(40);

// execute the actual gateway dispatch with isolated application owners
function run(body, args = [], source = gateway) {
  return spawnSync("bash", ["-c", `source "$1"\n${body}`, "native-gateway-test", source, ...args], {
    encoding: "utf8",
  });
}

// hash one exact installed fixture byte sequence
function hash(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

// derive the content-addressed two-file operator identity
function operatorBundle(moduleBytes, shellBytes) {
  const members = [
    { path: "schema-preserving-release.mjs", sha256: sha256(moduleBytes) },
    { path: "schema-preserving-release.sh", sha256: sha256(shellBytes) },
  ];
  const sha256sum = canonicalSha256sumManifest(members);
  return {
    contractVersion: "weather-operator-bundle-manifest/v1",
    manifestSha256: sha256(Buffer.from(sha256sum, "utf8")),
    members,
    sha256sum,
  };
}

// bind the reviewed finite transition to the installed fixture operator and source
function finiteTransition(bundle, controlSha256, sourceEnvironmentSha256) {
  const transition = JSON.parse(readFileSync(transitionFixture, "utf8"));
  transition.contractVersion = DECLARED_TRANSITION_CONTRACT_VERSION;
  transition.predecessor.bundleSha256 = bundle.manifestSha256;
  transition.predecessor.controlSha256 = controlSha256;
  transition.predecessor.release = "2026.11.03-3";
  transition.predecessor.sourceEnvironmentSha256 = sourceEnvironmentSha256;
  transition.target.release = "2026.11.04-1";
  const operatorMembers = bundle.members.map(
    // preserve the exact repository paths used by the finite transition
    (member) => ({ path: `scripts/${member.path}`, sha256: member.sha256 }),
  );
  transition.predecessorMembers.push(...structuredClone(operatorMembers));
  transition.targetMembers.push(...structuredClone(operatorMembers));
  transition.predecessorMembers.sort(
    // retain canonical predecessor member order
    (left, right) => left.path < right.path ? -1 : 1,
  );
  transition.targetMembers.sort(
    // retain canonical target member order
    (left, right) => left.path < right.path ? -1 : 1,
  );
  const predecessorDocker = transition.predecessorMembers.find(
    // select the retained member used by this content-addressed review
    (member) => member.path === "Dockerfile",
  );
  const targetDocker = transition.targetMembers.find(
    // select the corresponding exact target member
    (member) => member.path === "Dockerfile",
  );
  targetDocker.sha256 = "2".repeat(64);
  transition.changedMembers = [{
    path: "Dockerfile",
    predecessorSha256: predecessorDocker.sha256,
    targetSha256: targetDocker.sha256,
  }];
  transition.reviewedDeclaration = buildReviewedTransitionDeclaration({
    addedFiles: [],
    changedMembers: structuredClone(transition.changedMembers),
    predecessorCommit: transition.predecessor.commit,
    targetCommit: transition.target.commit,
  });
  return transition;
}

// bind the existing inspected-material grammar to one fixture target commit
function inspectedMaterial(targetCommit) {
  const input = JSON.parse(readFileSync(materialFixture, "utf8"));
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

// prepare one genuine native publication for the installed fixture bundle
function nativePublication(transition, bundle) {
  const transitionSha256 = nativeCanonicalSha256(transition);
  const imageMaterial = inspectedMaterial(transition.target.commit);
  const releaseEvidence = {
    check: {
      conclusion: "success",
      databaseId: 401,
      event: "push",
      headSha: transition.target.commit,
      name: "Check",
      status: "completed",
      url: "https://github.com/anstosa/Ballydidean-Weather/actions/runs/401",
    },
    operatorSha256: bundle.members[1].sha256,
    publish: {
      conclusion: "success",
      databaseId: 402,
      event: "push",
      headBranch: transition.target.release,
      headSha: transition.target.commit,
      name: "Publish production images",
      status: "completed",
      url: "https://github.com/anstosa/Ballydidean-Weather/actions/runs/402",
    },
    serverImage: `ghcr.io/anstosa/weather-server@sha256:${"a".repeat(64)}`,
    serverImageId: `sha256:${"c".repeat(64)}`,
    targetCommit: transition.target.commit,
    targetRelease: transition.target.release,
    validatorSha256: bundle.members[0].sha256,
    webImage: `ghcr.io/anstosa/weather-web@sha256:${"b".repeat(64)}`,
    webImageId: `sha256:${"d".repeat(64)}`,
  };
  const imagePublicationProof = {
    contractVersion: "weather-native-image-publication-proof/v1",
    generation: "rust-v1",
    imageMaterial,
    imageMaterialSha256: sha256(canonicalJsonBytes(imageMaterial)),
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
    release: transition.target.release,
    sourceCommit: transition.target.commit,
  };
  return prepareNativeSchemaPreservingPublication({
    bootstrapArtifact: {
      approvalClass: "operator-reviewed-finite-transition",
      approvedTransitionSha256: transitionSha256,
      artifactVersion: BOOTSTRAP_APPROVAL_ARTIFACT_VERSION,
      targetOperatorBundleSha256: bundle.manifestSha256,
      transition,
    },
    imagePublicationProof,
    releaseEvidence,
    requestVersion: NATIVE_PUBLICATION_REQUEST_VERSION,
    sourceGeneration: "node-v1",
    targetGeneration: "rust-v1",
  });
}

// execute one fixture-only command and retain its diagnostic on failure
function runFixtureCommand(command, args, cwd = undefined) {
  const result = spawnSync(command, args, { cwd, encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.trim();
}

// write one exact private fixture document
async function writePrivate(path, value) {
  await writeFile(path, `${JSON.stringify(value, null, 2)}\n`, { mode: 0o600 });
  await chmod(path, 0o600);
}

// create one installed-like native context entirely beneath a disposable root
async function createInstalledNativeContext() {
  const root = await mkdtemp(join(tmpdir(), "weather-native-gateway-context-"));
  const deploy = join(root, "deploy");
  const scripts = join(deploy, "scripts");
  const state = join(deploy, "state");
  const releases = join(deploy, "releases");
  const spRoot = join(state, "schema-preserving-release-v1");
  const operators = join(root, "operators/schema-preserving-release");
  const units = join(root, "systemd");
  // create only the fixed local roots consumed by the real controller
  for (const [directory, mode] of [
    [scripts, 0o755],
    [join(deploy, "postgres"), 0o755],
    [join(deploy, "sudoers"), 0o755],
    [join(deploy, "systemd"), 0o755],
    [state, 0o755],
    [releases, 0o755],
    [spRoot, 0o700],
    [join(spRoot, "installations"), 0o700],
    [operators, 0o755],
    [join(units, "weather-compose.service.d"), 0o755],
  ]) {
    await mkdir(directory, { mode, recursive: true });
    await chmod(directory, mode);
  }
  const updatePath = join(scripts, "update.sh");
  const commonPath = join(scripts, "common.sh");
  const statusPath = join(scripts, "status.sh");
  const updateBytes = await readFile(join(repoRoot, "deploy/scripts/update.sh"));
  await writeFile(updatePath, updateBytes, { mode: 0o755 });
  await writeFile(commonPath, await readFile(join(repoRoot, "deploy/scripts/common.sh")), {
    mode: 0o644,
  });
  await writeFile(join(deploy, "compose.yaml"), await readFile(join(repoRoot, "deploy/compose.yaml")), {
    mode: 0o644,
  });
  await writeFile(statusPath, "#!/usr/bin/env bash\nprintf 'fixture-status\\n'\n", { mode: 0o755 });
  await Promise.all([
    chmod(updatePath, 0o755),
    chmod(commonPath, 0o644),
    chmod(statusPath, 0o755),
  ]);
  const controlSha256 = runFixtureCommand("bash", [
    "-c",
    'source "$1"; control_plane_digest',
    "native-gateway-control-digest",
    commonPath,
  ]);
  const sourceRelease = "2026.11.03-3";
  const targetRelease = "2026.11.04-1";
  const serverImage = `ghcr.io/anstosa/weather-server@sha256:${"a".repeat(64)}`;
  const webImage = `ghcr.io/anstosa/weather-web@sha256:${"b".repeat(64)}`;
  // render one complete immutable release environment
  const environment = (release) => [
    `WEATHER_RELEASE=${release}`,
    `WEATHER_SERVER_IMAGE=${serverImage}`,
    `WEATHER_WEB_IMAGE=${webImage}`,
    `POSTGRES_IMAGE=postgres@sha256:${"e".repeat(64)}`,
    `CLOUDFLARED_IMAGE=cloudflared@sha256:${"f".repeat(64)}`,
    "WEATHER_DATABASE_NAME=weather",
    "WEATHER_POSTGRES_DIR=/var/lib/weather/postgres",
    "WEATHER_FORECAST_ADJUSTMENT_WIND_CANARY_KILL_SWITCH=0",
    "WEATHER_FORECAST_ADJUSTMENT_TEMPERATURE_CANARY_KILL_SWITCH=0",
    `WEATHER_CONTROL_PLANE_SHA256=${controlSha256}`,
    "WEATHER_CONTROL_PLANE_VERSION=17",
    "",
  ].join("\n");
  const sourceBytes = environment(sourceRelease);
  const targetBytes = environment(targetRelease);
  const sourceEnvironment = join(releases, `${sourceRelease}.env`);
  const targetEnvironment = join(releases, `${targetRelease}.env`);
  await writeFile(sourceEnvironment, sourceBytes, { mode: 0o600 });
  await writeFile(targetEnvironment, targetBytes, { mode: 0o600 });
  await chmod(sourceEnvironment, 0o600);
  await chmod(targetEnvironment, 0o600);
  const dropIn = join(units, "weather-compose.service.d/10-schema-preserving-release.conf");
  const baseUnit = join(units, "weather-compose.service");
  const shellSource = await readFile(schemaShell, "utf8");
  const rewrittenShell = shellSource
    .replace(/readonly sp_anchor_env_sha=[a-f0-9]+/u, `readonly sp_anchor_env_sha=${hash(sourceBytes)}`)
    .replace(/readonly sp_control_sha=[a-f0-9]+/u, `readonly sp_control_sha=${controlSha256}`)
    .replace(/readonly sp_update_sha=[a-f0-9]+/u, `readonly sp_update_sha=${hash(updateBytes)}`)
    .replaceAll("/opt/weather/current/deploy", deploy)
    .replaceAll("/opt/weather/operators/schema-preserving-release", operators)
    .replaceAll(
      "/etc/systemd/system/weather-compose.service.d/10-schema-preserving-release.conf",
      dropIn,
    )
    .replaceAll("/etc/systemd/system/weather-compose.service", baseUnit)
    .replace('"$EUID" == 0', '"$EUID" == "$(id -u)"');
  const shellBytes = Buffer.from(rewrittenShell, "utf8");
  const moduleBytes = await readFile(schemaModule);
  const bundle = operatorBundle(moduleBytes, shellBytes);
  const bundlePath = join(operators, bundle.manifestSha256);
  await mkdir(bundlePath, { mode: 0o755 });
  await writeFile(join(bundlePath, "schema-preserving-release.mjs"), moduleBytes, { mode: 0o644 });
  await writeFile(join(bundlePath, "schema-preserving-release.sh"), shellBytes, { mode: 0o755 });
  await chmod(bundlePath, 0o755);
  await chmod(join(bundlePath, "schema-preserving-release.mjs"), 0o644);
  await chmod(join(bundlePath, "schema-preserving-release.sh"), 0o755);
  const transition = finiteTransition(bundle, controlSha256, hash(sourceBytes));
  const publication = nativePublication(transition, bundle);
  assert.equal(publication.contractVersion, "weather-schema-preserving-publication/v3");
  assert.equal(publication.operatorBundle.manifestSha256, bundle.manifestSha256);
  const publicationBytes = `${JSON.stringify(publication, null, 2)}\n`;
  const publicationSha256 = hash(publicationBytes);
  const serverImageId = publication.serverImageId;
  const webImageId = publication.webImageId;
  const runtimeMetadata = {
    contractVersion: "weather-runtime-generation/v1",
    generation: "rust-v1",
    materialManifestSha256: publication.materialManifestSha256,
    publicationSha256,
    release: targetRelease,
    serverImage,
    serverImageId,
    webImage,
    webImageId,
  };
  const runtimeBytes = `${JSON.stringify(runtimeMetadata, null, 2)}\n`;
  const stage = {
    contractVersion: "weather-schema-preserving-stage/v2",
    protectedSha256: "9".repeat(64),
    publicationSha256,
    runtimeMetadataSha256: hash(runtimeBytes),
    sourceEnvironmentSha256: hash(sourceBytes),
    sourceRelease,
    targetEnvironmentSha256: hash(targetBytes),
    targetRelease,
  };
  const releaseRoot = join(spRoot, targetRelease);
  await mkdir(releaseRoot, { mode: 0o700 });
  await chmod(releaseRoot, 0o700);
  await writeFile(join(releaseRoot, "publication.json"), publicationBytes, { mode: 0o600 });
  await writeFile(join(releaseRoot, "runtime-generation.json"), runtimeBytes, { mode: 0o600 });
  await writePrivate(join(releaseRoot, "stage.json"), stage);
  await writePrivate(join(releaseRoot, "ready.json"), stage);
  await Promise.all([
    chmod(join(releaseRoot, "publication.json"), 0o600),
    chmod(join(releaseRoot, "runtime-generation.json"), 0o600),
  ]);
  await writeFile(join(state, "current-release"), `${targetRelease}\n`, { mode: 0o600 });
  await writeFile(join(state, "schema-release"), `${sourceRelease}\n`, { mode: 0o600 });
  await chmod(join(state, "current-release"), 0o600);
  await chmod(join(state, "schema-release"), 0o600);
  await symlink(`../releases/${targetRelease}.env`, join(state, "active.env"));
  const legacyPath = join(root, "legacy-compose");
  const baseUnitBytes = `[Service]\nExecStart=${legacyPath} start\nExecReload=${legacyPath} reload\nExecStop=${legacyPath} stop\n`;
  const dropInBytes = `[Service]\nExecStart=\nExecStart=${join(bundlePath, "schema-preserving-release.sh")} system-recover\nExecReload=\nExecReload=${join(bundlePath, "schema-preserving-release.sh")} system-recover\nTimeoutStartSec=600\n`;
  await writeFile(baseUnit, baseUnitBytes, { mode: 0o644 });
  await writeFile(dropIn, dropInBytes, { mode: 0o644 });
  await chmod(baseUnit, 0o644);
  await chmod(dropIn, 0o644);
  const helper = join(bundlePath, "schema-preserving-release.sh");
  const receipt = {
    baseUnitSha256: hash(baseUnitBytes),
    bundleSha256: bundle.manifestSha256,
    dropInSha256: hash(dropInBytes),
    execReload: `${helper}|${helper} system-recover`,
    execStart: `${helper}|${helper} system-recover`,
    execStop: `${legacyPath}|${legacyPath} stop`,
    timeoutStartSec: 600,
  };
  await writePrivate(join(spRoot, `installations/${bundle.manifestSha256}.json`), receipt);
  const gatewayPath = join(root, "native-generation-remote-ops.sh");
  const gatewayBytes = (await readFile(gateway, "utf8"))
    .replaceAll("/opt/weather/operators/schema-preserving-release", operators);
  await writeFile(gatewayPath, gatewayBytes, { mode: 0o755 });
  await chmod(gatewayPath, 0o755);
  return {
    baseUnit,
    commit: publication.targetCommit,
    dropIn,
    gatewayPath,
    helper,
    legacyPath,
    releaseDispatch,
    root,
    serverImage,
    serverImageId,
    targetEnvironment,
    webImage,
    webImageId,
  };
}

// select the exact application generation while retaining the chosen lock mode
const context = String.raw`
native_gateway_context() {
  # identify the exact context used by the gateway
  if (($#)); then printf 'context:%s\n' "$1"; else printf 'context:ordinary\n'; fi
  native_active_generation=rust-v1
  native_active_commit=$expected_commit
}
`;

// dashboard mutations and ordinary reads use distinct contexts from core staging
test("native gateway selects dashboard and committed contexts separately from core actions", () => {
  const body = `${context}\n${String.raw`
expected_commit=$2
dashboard_override_present() { return 0; }
native_dashboard_context_admission() { printf 'dashboard-admission\n'; }
native_release_control_handles() { return 0; }
native_release_control_dispatch() { printf 'dispatch:%s\n' "$1"; }
native_gateway_execute "$expected_commit" dashboard-release 2099.01.01-2 2099.01.01-1 2099.01.01-1
native_gateway_execute "$expected_commit" dashboard-rollback
native_gateway_execute "$expected_commit" dashboard-rollback-core
native_gateway_execute "$expected_commit" status
native_gateway_execute "$expected_commit" stage 2099.01.01-3
`}`;
  const result = run(body, [commit]);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout,
    "context:--dashboard-override\ndashboard-admission\ndispatch:dashboard-release\n" +
    "context:--dashboard-override\ndashboard-admission\ndispatch:dashboard-rollback\n" +
    "context:--dashboard-override\ndashboard-admission\ndispatch:dashboard-rollback-core\n" +
    "context:--committed-dashboard-context\ndashboard-admission\ndispatch:status\n" +
    "context:ordinary\ndispatch:stage\n");
});

// boot recovery selects the authenticated dashboard controller for the current native commit
test("native gateway recovers dashboard web under the inherited lock", async () => {
  const root = await mkdtemp(join(tmpdir(), "weather-native-dashboard-gateway-"));
  try {
    await writeFile(join(root, "native-dashboard-release-control.sh"),
      "native_dashboard_system_recover() { printf 'recover-web\\n'; }\n");
    const body = `${context}\n${String.raw`
expected_commit=$2
fixture_directory=$3
native_gateway_package() { printf 'package:%s\n' "$1"; native_evidence_package=$fixture_directory; }
native_gateway_dashboard_recover
`}`;
    const result = run(body, [commit, root]);
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout, `context:--inherited-dashboard-lock\npackage:${commit}\nrecover-web\n`);
  } finally {
    await rm(root, { force: true, recursive: true });
  }
});

// join the real installed context and validator to the ordinary status owner
test("native gateway validates the installed Rust context before ordinary status routing", async () => {
  const fixture = await createInstalledNativeContext();
  try {
    const body = String.raw`
expected_commit=$2
target_environment=$3
server_image=$4
server_image_id=$5
web_image=$6
web_image_id=$7
release_dispatch=$8
shift 8
fixture_helper=$1
fixture_base_unit=$2
fixture_drop_in=$3
fixture_legacy_path=$4

# project only root ownership while retaining the fixture's actual paths and modes
stat() {
  local path mode
  # retain the final operand regardless of optional stat flags
  for path do :; done
  # project root-owned regular file metadata
  if [[ "$*" == *'%u:%g:%a:%h'* ]]; then
    mode=$(command stat -c '%a' -- "$path")
    printf '0:0:%s:1\n' "$mode"
    return
  fi
  # project root-owned directory metadata
  if [[ "$*" == *'%u:%g:%a'* ]]; then
    mode=$(command stat -c '%a' -- "$path")
    printf '0:0:%s\n' "$mode"
    return
  fi
  command stat "$@"
}

# expose only the installed recovery vectors required by the actual context
systemctl() {
  # select the exact requested service property
  case "$*" in
    *'--property=ExecStart'*)
      printf '{ path=%s ; argv[]=%s system-recover ; ignore_errors=no ; }\n' \
        "$fixture_helper" "$fixture_helper"
      ;;
    *'--property=ExecReload'*)
      printf '{ path=%s ; argv[]=%s system-recover ; ignore_errors=no ; }\n' \
        "$fixture_helper" "$fixture_helper"
      ;;
    *'--property=ExecStop'*)
      printf '{ path=%s ; argv[]=%s stop ; ignore_errors=no ; }\n' \
        "$fixture_legacy_path" "$fixture_legacy_path"
      ;;
    *'--property=TimeoutStartUSec'*)
      printf '10min\n'
      ;;
    *)
      return 91
      ;;
  esac
}

# expose the exact retained native image identities without contacting Docker
docker() {
  # select only the image reads used by runtime-generation validation
  case "$*" in
    *'org.weather.runtime.generation'*)
      printf 'rust-v1\n'
      ;;
    *'{{.Id}}'*"$server_image")
      printf '%s\n' "$server_image_id"
      ;;
    *'{{.Id}}'*"$web_image")
      printf '%s\n' "$web_image_id"
      ;;
    *)
      return 92
      ;;
  esac
}

# load the actual release classifier while leaving its status executable local
source "$release_dispatch"
(
  native_gateway_context --committed-dashboard-context
  printf 'context:%s\t%s\t%s\n' \
    "$native_active_generation" "$native_active_commit" "$native_active_environment"
)
native_gateway_generation --committed-dashboard-context
native_gateway_execute "$expected_commit" status
`;
    const result = run(body, [
      fixture.commit,
      fixture.targetEnvironment,
      fixture.serverImage,
      fixture.serverImageId,
      fixture.webImage,
      fixture.webImageId,
      fixture.releaseDispatch,
      fixture.helper,
      fixture.baseUnit,
      fixture.dropIn,
      fixture.legacyPath,
    ], fixture.gatewayPath);
    assert.equal(result.status, 0, `${result.stderr}\n${result.stdout}`);
    assert.equal(
      result.stdout,
      `context:rust-v1\t${fixture.commit}\t${fixture.targetEnvironment}\n` +
        `rust-v1\t${fixture.commit}\n` +
        "fixture-status\n",
    );
  } finally {
    await rm(fixture.root, { force: true, recursive: true });
  }
});
