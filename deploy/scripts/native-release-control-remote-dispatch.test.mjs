import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { chmod, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  TARGET_RELEASE,
  nativeDescendantRequestFixture,
} from "../../scripts/native-descendant-publication.fixture.mjs";

const dispatcher = fileURLToPath(
  new URL("./native-release-control-remote-dispatch.sh", import.meta.url),
);
const preparer = fileURLToPath(
  new URL("../../scripts/prepare-native-descendant-publication.mjs", import.meta.url),
);
const installer = fileURLToPath(
  new URL("../../scripts/install-native-descendant-publication.sh", import.meta.url),
);
const validatorSource = fileURLToPath(
  new URL("../../scripts/schema-preserving-release.mjs", import.meta.url),
);
const operatorSource = fileURLToPath(
  new URL("../../scripts/schema-preserving-release.sh", import.meta.url),
);
const release = TARGET_RELEASE;

// calculate one exact byte identity
function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

// Source the actual dispatcher with only its external owner functions replaced.
function run(body, args = [], source = dispatcher) {
  return spawnSync(
    "bash",
    ["-c", `source "$1"\n${body}`, "native-release-control-test", source, ...args],
    { encoding: "utf8" },
  );
}

// Prove every original release-control verb is intercepted before legacy dispatch.
test("classifies the complete release-control surface", () => {
  const body = String.raw`
# verify every declared release-control verb
for action in rollback recover status preflight stage activate yolo dashboard-release dashboard-rollback dashboard-rollback-core; do
  native_release_control_handles "$action" || exit 20
done
native_release_control_handles forecast-training-export && exit 21
true
`;
  const result = run(body);
  assert.equal(result.status, 0, result.stderr);
});

// Prove the preparer and installer supply exact bytes to retry-safe native staging.
test("prepares, installs and stages one fixed native descendant publication", async () => {
  const root = await mkdtemp(join(tmpdir(), "weather-native-publication-owner-"));
  const operators = join(root, "operators");
  const publicationRoot = join(operators, "native-publications");
  const schemaRoot = join(operators, "schema-preserving-release");
  const releaseRoot = join(publicationRoot, "by-release", release);
  const stageRoot = join(root, "stages");
  const log = join(root, "operations");
  const dispatcherFixture = join(root, "native-release-control-remote-dispatch.sh");
  const installerFixture = join(root, "install-native-descendant-publication.sh");
  const requestPath = join(root, "request.json");
  const publication = join(releaseRoot, "publication.json");
  try {
    await mkdir(schemaRoot, { recursive: true, mode: 0o755 });
    await mkdir(stageRoot, { mode: 0o700 });
    await Promise.all([chmod(operators, 0o755), chmod(schemaRoot, 0o755)]);
    const validatorBytes = await readFile(validatorSource);
    const operatorBytes = await readFile(operatorSource);
    const validatorSha = sha256(validatorBytes);
    const operatorSha = sha256(operatorBytes);
    const bundleManifest = `${validatorSha}  schema-preserving-release.mjs\n` +
      `${operatorSha}  schema-preserving-release.sh\n`;
    const bundleSha = sha256(bundleManifest);
    const bundle = join(schemaRoot, bundleSha);
    await mkdir(bundle, { mode: 0o755 });
    await writeFile(join(bundle, "schema-preserving-release.mjs"), validatorBytes, { mode: 0o644 });
    await writeFile(join(bundle, "schema-preserving-release.sh"), operatorBytes, { mode: 0o755 });
    await Promise.all([
      chmod(bundle, 0o755),
      chmod(join(bundle, "schema-preserving-release.mjs"), 0o644),
      chmod(join(bundle, "schema-preserving-release.sh"), 0o755),
    ]);
    const request = nativeDescendantRequestFixture({
      operatorSha256: operatorSha,
      validatorSha256: validatorSha,
    });
    await writeFile(
      requestPath,
      `${JSON.stringify(request)}\n`,
      { mode: 0o600 },
    );
    const prepared = spawnSync(process.execPath, [preparer, requestPath], { encoding: "utf8" });
    assert.equal(prepared.status, 0, prepared.stderr);
    const preparedBytes = Buffer.from(prepared.stdout);
    const digest = sha256(preparedBytes);
    const preparedPath = join(root, "publication.json");
    await writeFile(preparedPath, preparedBytes, { mode: 0o600 });
    const installerBytes = (await readFile(installer, "utf8"))
      .replace(
        "readonly native_publication_owner=0",
        `readonly native_publication_owner=${process.getuid()}`,
      )
      .replace(
        "readonly native_publication_group=0",
        `readonly native_publication_group=${process.getgid()}`,
      )
      .replace("/opt/weather/operators/native-publications", publicationRoot)
      .replace("/opt/weather/operators/schema-preserving-release", schemaRoot);
    await writeFile(installerFixture, installerBytes, { mode: 0o755 });
    // invoke the same rewritten installer for first publication and exact retry
    const install = () => spawnSync(
      "bash",
      [installerFixture, preparedPath, digest, bundleSha],
      { encoding: "utf8" },
    );
    // reject a bundle mode the release operator cannot use before publishing bytes
    await chmod(bundle, 0o700);
    const unusableBundle = install();
    assert.equal(unusableBundle.status, 1, unusableBundle.stderr);
    assert.match(unusableBundle.stderr, /native descendant publication directory differs/u);
    await assert.rejects(readFile(publication), { code: "ENOENT" });
    await chmod(bundle, 0o755);
    const firstInstall = install();
    assert.equal(firstInstall.status, 0, firstInstall.stderr);
    assert.match(
      firstInstall.stdout,
      new RegExp(`Installed native descendant publication ${digest}`, "u"),
    );
    const retry = install();
    assert.equal(retry.status, 0, retry.stderr);
    const retainedBytes = await readFile(publication);
    assert.deepEqual(retainedBytes, preparedBytes);
    assert.equal(
      await readFile(join(releaseRoot, "publication.sha256"), "utf8"),
      `${digest}  publication.json\n`,
    );
    const driftPath = join(root, "drift-publication.json");
    const driftBytes = Buffer.concat([preparedBytes, Buffer.from("\n")]);
    await writeFile(driftPath, driftBytes, { mode: 0o600 });
    const drift = spawnSync(
      "bash",
      [installerFixture, driftPath, sha256(driftBytes), bundleSha],
      { encoding: "utf8" },
    );
    assert.equal(drift.status, 1, drift.stderr);
    assert.match(drift.stderr, /installed native descendant publication differs/u);
    assert.deepEqual(await readFile(publication), preparedBytes);

    const rewritten = (await readFile(dispatcher, "utf8")).replace(
      "/opt/weather/operators/native-publications",
      publicationRoot,
    );
    await writeFile(dispatcherFixture, rewritten, { mode: 0o600 });
    const body = String.raw`
log=$2
sp_root=$3
expected_release=$4
sp_module=$5
active_release=2099.01.01-1
# accept only the selected fixture release
validate_release() { [[ "$1" == "$expected_release" ]]; }
# keep fixed paths canonical in the disposable namespace
realpath() { printf '%s\n' "$3"; }
# project root-owned private directory metadata
stat() { printf '0:0:700\n'; }
# admit only fixture regular files
sp_private() { [[ -f "$1" && ! -L "$1" ]]; }
# hash exact installed fixture bytes
sp_sha() { sha256sum -- "$1" | awk '{print $1}'; }
# use the actual installed validator field projection
sp_field() { node --max-old-space-size=64 "$sp_module" field "$1" "$2"; }
# retain the first exact staged publication
sp_stage() {
  printf 'stage:%s:%s:%s\n' "$1" "$2" "$3" >>"$log"
  mkdir -p "$sp_root/$1"
  cp -- "$2" "$sp_root/$1/publication.json"
  : >"$sp_root/$1/stage.json"
}
# record retained stage admission
sp_target() { printf 'target:%s\n' "$1" >>"$log"; }
# expose one current source environment
sp_source() { printf '/fixture/source.env\n'; }
# expose the selected active release
env_value() { printf '%s\n' "$active_release"; }
# record active-release retry health
sp_health() { printf 'health:%s\n' "$1" >>"$log"; }
# record exact native activation
sp_activate() { printf 'activate:%s\n' "$1" >>"$log"; }
native_release_control_dispatch stage "$expected_release"
native_release_control_dispatch stage "$expected_release"
native_release_control_dispatch yolo "$expected_release"
active_release=$expected_release
native_release_control_dispatch yolo "$expected_release"
`;
    const result = run(
      body,
      [log, stageRoot, release, join(bundle, "schema-preserving-release.mjs")],
      dispatcherFixture,
    );
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stderr, "");
    const events = await readFile(log, "utf8");
    assert.equal(events.match(/^stage:/gmu)?.length, 1, events);
    assert.equal(events.match(/^target:/gmu)?.length, 2, events);
    assert.equal(events.match(/^activate:/gmu)?.length, 1, events);
    assert.match(events, new RegExp(`stage:${release}:${publication}:${digest}`, "u"));
    assert.match(events, /health:\/fixture\/source\.env/u);
    assert.doesNotMatch(events, /legacy/u);
    assert.deepEqual(
      await readFile(join(stageRoot, release, "publication.json")),
      preparedBytes,
    );
  } finally {
    await rm(root, { force: true, recursive: true });
  }
});

// Prove the ordinary descendant owner still excludes historical publication contracts.
test("rejects a non-descendant publication before native staging", async () => {
  const root = await mkdtemp(join(tmpdir(), "weather-native-publication-contract-"));
  const publicationRoot = join(root, "native-publications");
  const releaseRoot = join(publicationRoot, "by-release", release);
  const dispatcherFixture = join(root, "native-release-control-remote-dispatch.sh");
  try {
    await mkdir(releaseRoot, { recursive: true, mode: 0o700 });
    const bytes = Buffer.from('{"contractVersion":"weather-schema-preserving-publication/v2"}\n');
    const digest = sha256(bytes);
    await writeFile(join(releaseRoot, "publication.json"), bytes, { mode: 0o600 });
    await writeFile(
      join(releaseRoot, "publication.sha256"),
      `${digest}  publication.json\n`,
      { mode: 0o600 },
    );
    const rewritten = (await readFile(dispatcher, "utf8")).replace(
      "/opt/weather/operators/native-publications",
      publicationRoot,
    );
    await writeFile(dispatcherFixture, rewritten, { mode: 0o600 });
    const body = String.raw`
expected_release=$2
# accept only the selected fixture release
validate_release() { [[ "$1" == "$expected_release" ]]; }
# keep fixed paths canonical in the disposable namespace
realpath() { printf '%s\n' "$3"; }
# project root-owned private directory metadata
stat() { printf '0:0:700\n'; }
# admit only fixture regular files
sp_private() { [[ -f "$1" && ! -L "$1" ]]; }
# hash exact installed fixture bytes
sp_sha() { sha256sum -- "$1" | awk '{print $1}'; }
# expose the deliberately historical contract
sp_field() { printf 'weather-schema-preserving-publication/v2\n'; }
# fail visibly if a rejected contract reaches either downstream owner
node() { exit 91; }
sp_stage() { exit 92; }
native_release_control_dispatch stage "$expected_release"
[[ "$?" == 1 ]]
`;
    const result = run(body, [release], dispatcherFixture);
    assert.equal(result.status, 0, result.stderr);
    assert.equal(
      result.stderr,
      "error: native release-control publication differs: ordinary descendant contract\n",
    );
  } finally {
    await rm(root, { force: true, recursive: true });
  }
});

// Prove concrete native controls preserve the exact auxiliary and host owners.
test("dispatches rollback recovery activation status and preflight to exact owners", async () => {
  const root = await mkdtemp(join(tmpdir(), "weather-native-release-control-"));
  const scripts = join(root, "scripts");
  const log = join(root, "operations");
  try {
    await mkdir(scripts);
    await writeFile(
      join(scripts, "status.sh"),
      `#!/usr/bin/env bash\nprintf 'status:%s\\n' "$#" >>"${log}"\n`,
    );
    await writeFile(
      join(scripts, "preflight-capacity.sh"),
      `#!/usr/bin/env bash\nprintf 'preflight:%s\\n' "$*" >>"${log}"\n`,
    );
    await Promise.all([
      chmod(join(scripts, "status.sh"), 0o755),
      chmod(join(scripts, "preflight-capacity.sh"), 0o755),
    ]);
    const body = String.raw`
deploy_dir=$2
log=$3
expected_release=$4
sp_rollback() { printf 'rollback\n' >>"$log"; }
sp_system_recover() { printf 'recover\n' >>"$log"; }
sp_source() { printf 'source\n' >>"$log"; printf '/fixture/release.env\n'; }
sp_activate() { printf 'activate:%s\n' "$1" >>"$log"; }
validate_release() { [[ "$1" == "$expected_release" ]]; }
native_release_control_dispatch rollback
native_release_control_dispatch recover
native_release_control_dispatch status
native_release_control_dispatch preflight
native_release_control_dispatch activate "$4"
`;
    const result = run(body, [root, log, release]);
    assert.equal(result.status, 0, result.stderr);
    assert.equal(
      await readFile(log, "utf8"),
      "rollback\nrecover\nsource\nstatus:0\n" +
        "preflight:--sample-seconds 900 --json /var/lib/weather/preflight-v13-resource.json\n" +
        `activate:${release}\n`,
    );
  } finally {
    await rm(root, { force: true, recursive: true });
  }
});

// Prove dashboard operations select only the native web-only controller.
test("dispatches dashboard mutations to the native controller", () => {
  const body = String.raw`
expected_release=$2
validate_release() { [[ "$1" == "$expected_release" ]]; }
native_dashboard_release() { printf 'release:%s:%s:%s\n' "$1" "$2" "$3"; }
native_dashboard_rollback() { printf 'rollback:%s\n' "$1"; }
native_release_control_dispatch dashboard-release "$2" "$2" "$2"
# check dashboard rollback operations
native_release_control_dispatch dashboard-rollback
native_release_control_dispatch dashboard-rollback-core
`;
  const result = run(body, [release]);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(
    result.stdout,
    `release:${release}:${release}:${release}\nrollback:previous\nrollback:core\n`,
  );
  assert.equal(result.stderr, "");
});

// Prove malformed and unrelated calls remain distinguishable to the gateway.
test("retains invalid-argument and unrelated-operation return classes", () => {
  const body = String.raw`
sp_rollback() { printf 'rollback-called\n'; exit 90; }
native_release_control_dispatch activate invalid-release
printf 'invalid=%s\n' "$?"
native_release_control_dispatch rollback unexpected
printf 'rollback-invalid=%s\n' "$?"
native_release_control_dispatch unrelated
printf 'unrelated=%s\n' "$?"
`;
  const result = run(body);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, "invalid=2\nrollback-invalid=2\nunrelated=64\n");
  assert.match(result.stderr, /invalid native release-control arguments/u);
});
