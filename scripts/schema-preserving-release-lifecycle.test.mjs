import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readFile, readdir, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import test from "node:test";

const repoRoot = resolve(import.meta.dirname, "..");
const sourcePath = join(repoRoot, "scripts/schema-preserving-release.sh");
const modulePath = join(repoRoot, "scripts/schema-preserving-release.mjs");

// copy the real operator while redirecting only its fixed production paths
async function fixture() {
  const root = await mkdtemp(join(tmpdir(), "weather-schema-preserving-"));
  const scripts = join(root, "scripts");
  const state = join(root, "deploy/state");
  const releases = join(root, "deploy/releases");
  const data = join(root, "var/lib/weather/xweather");
  await Promise.all([
    mkdir(scripts, { recursive: true }),
    mkdir(state, { recursive: true }),
    mkdir(releases, { recursive: true }),
    mkdir(data, { recursive: true }),
  ]);
  const operator = join(scripts, "schema-preserving-release.sh");
  const rewritten = (await readFile(sourcePath, "utf8"))
    .replace("/opt/weather/current/deploy/state/schema-preserving-release-v1", join(state, "schema-preserving-release-v1"))
    .replace("/opt/weather/current/deploy/scripts/update.sh", join(root, "deploy/scripts/update.sh"))
    .replaceAll("/opt/weather/current/deploy/state", state)
    .replaceAll("/opt/weather/current/deploy/releases", releases)
    .replace("/var/lib/weather/xweather/forecast-adjustment-settings.json", join(data, "forecast-adjustment-settings.json"));
  await writeFile(operator, rewritten, { mode: 0o755 });
  await writeFile(join(scripts, "schema-preserving-release.mjs"), await readFile(modulePath), { mode: 0o644 });
  return { root, operator, state, releases, spRoot: join(state, "schema-preserving-release-v1") };
}

// source the copied operator and execute one isolated scenario
function runBash(context, body, args = []) {
  return spawnSync("bash", ["-c", `source "$1"\n${body}`, "schema-preserving-test", context.operator, ...args], {
    encoding: "utf8",
    env: process.env,
  });
}

// reject altered sourced code before any of its top-level actions run
test("runtime authenticates the entire control bundle before sourcing common", async () => {
  const context = await fixture();
  const deploy = join(context.root, "deploy");
  const scripts = join(deploy, "scripts");
  const sentinel = join(context.root, "sourced-sentinel");
  // hash the same closed fixture bytes as the installed control algorithm
  const hash = (bytes) => createHash("sha256").update(bytes).digest("hex");
  try {
    await mkdir(scripts, { recursive: true });
    // keep every control root present without involving production paths
    for (const directory of ["postgres", "systemd", "sudoers"]) {
      await mkdir(join(deploy, directory));
    }
    const updater = 'source "$(dirname "${BASH_SOURCE[0]}")/common.sh"\n';
    const common = `printf verified >"${sentinel}"\nreturn 7\n`;
    const compose = "fixture compose\n";
    await writeFile(join(scripts, "update.sh"), updater, { mode: 0o755 });
    await writeFile(join(scripts, "common.sh"), common);
    await writeFile(join(deploy, "compose.yaml"), compose);
    const digest = hash(`deploy/scripts/common.sh\0${hash(common)}\ndeploy/scripts/update.sh\0${hash(updater)}\ndeploy/compose.yaml\0${hash(compose)}\n`);
    const source = (await readFile(context.operator, "utf8"))
      // adapt only the fixture's identity and file pins, not the integrity-check ordering
      .replace('"$EUID" == 0', '"$EUID" == "$(id -u)"')
      .replace(/readonly sp_update_sha=[a-f0-9]+/u, `readonly sp_update_sha=${hash(updater)}`)
      .replace(/readonly sp_control_sha=[a-f0-9]+/u, `readonly sp_control_sha=${digest}`);
    await writeFile(context.operator, source, { mode: 0o755 });
    const body = 'stat() { printf "0:0:755:1\\n"; }; sp_load';
    const verified = runBash(context, body);
    assert.equal(verified.status, 7, verified.stderr);
    assert.equal(await readFile(sentinel, "utf8"), "verified");
    await rm(sentinel);
    await writeFile(join(scripts, "common.sh"), `printf tampered >"${sentinel}"\nreturn 7\n`);
    const tampered = runBash(context, body);
    assert.notEqual(tampered.status, 0);
    await assert.rejects(readFile(sentinel));
    assert.deepEqual(await readdir(context.state), []);
    assert.deepEqual(await readdir(context.releases), []);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

// keep the retained dashboard's duplicate base fix isolated from other calls
test("dashboard compose compatibility removes only the exact repeated base argument", async () => {
  const context = await fixture();
  const base = join(context.root, "compose.yaml");
  const overlay = join(context.state, ".native-dashboard-compose.Abc123.yaml");
  const environment = join(context.releases, "fixture.web.env");
  const script = String.raw`
set -euo pipefail
compose_file=$3
state_dir=$4
WEATHER_ENV_FILE=$5
WEATHER_COMPOSE_PROJECT_NAME=weather
compose() { printf '%s\n' original "$@"; }
require_file() { [[ "$1" == "$WEATHER_ENV_FILE" && -f "$1" ]]; }
docker() { printf '%s\n' "$@"; }
sp_use_dashboard_compose_compat "$2"
shift 5
compose "$@"
`;
  try {
    await writeFile(environment, "WEATHER_RELEASE=fixture\n", { mode: 0o600 });
    const command = ["ps", "-q", "web"];
    const retained = ["-f", base, "-f", overlay, ...command];
    const prefix = ["compose", "--project-name", "weather", "--env-file", environment, "-f", base];
    const cases = [
      ["--dashboard-override", retained, [...prefix, "-f", overlay, ...command]],
      ["--inherited-dashboard-lock", retained, [...prefix, "-f", overlay, ...command]],
      ["--dashboard-override", ["-f", overlay, ...command], [...prefix, "-f", overlay, ...command]],
      ["--dashboard-override", command, [...prefix, ...command]],
      ["--dashboard-override", ["-f", base, "-f", overlay + ".other", ...command], [...prefix, "-f", base, "-f", overlay + ".other", ...command]],
      ["--dashboard-override", ["-f", overlay, "-f", base, ...command], [...prefix, "-f", overlay, "-f", base, ...command]],
      ...["", "--inherited-family-lock", "--committed-dashboard-context", "--system-recovery"].map(
        // leave every non-dashboard lock mode on the original helper
        (mode) => [mode, retained, ["original", ...retained]],
      ),
    ];
    // verify the full docker argument vector for each mode and input
    for (const [mode, args, expected] of cases) {
      const result = runBash(context, script, [mode, base, context.state, environment, ...args]);
      assert.equal(result.status, 0, result.stderr);
      assert.deepEqual(result.stdout.trimEnd().split("\n"), expected, JSON.stringify([mode, args]));
    }
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

// provide safe boundaries and fatal sentinels for every mutation class
const guards = String.raw`
log=$2
root=$3
die() { printf 'die:%s\n' "$*" >>"$log"; exit 70; }
dashboard_override_present() { return 1; }
forbidden() { printf 'FORBIDDEN:%s\n' "\${FUNCNAME[1]}" >>"$log"; exit 91; }
backup_release_database() { forbidden; }
create_database_fixture_clone() { forbidden; }
run_migration() { forbidden; }
apply_runtime_database_acl() { forbidden; }
start_postgres() { forbidden; }
validate_release() { [[ "$1" =~ ^[0-9]{4}\.[0-9]{2}\.[0-9]{2}-[0-9]+$ ]] || die 'bad release'; }
sp_private() { printf 'private:%s\n' "$1" >>"$log"; [[ -f "$1" ]] || die 'unsafe input'; }
sp_sha() { printf '%064d\n' 1; }
sp_field() {
  case "$2" in
    operatorSha256|validatorSha256) printf '%064d\n' 1 ;;
    serverImage) printf 'server-image\n' ;;
    webImage) printf 'web-image\n' ;;
    serverImageId) printf 'sha256:%064d\n' 2 ;;
    webImageId) printf 'sha256:%064d\n' 3 ;;
    targetCommit) printf '%040d\n' 4 ;;
    contractVersion)
      # minimal legacy publication fixtures intentionally stub the pure validation boundary
      if [[ "$1" == */publication.json ]]; then printf 'weather-schema-preserving-publication/v2\n'; else command node "$sp_module" field "$1" "$2"; fi ;;
    *) command node "$sp_module" field "$1" "$2" ;;
  esac
}
node() {
  if [[ "$*" == *validate-publication* ]]; then return 0; fi
  if [[ "$1" == --input-type=module ]]; then
    shift 2
    cat >/dev/null
    if (($# == 7)); then
      printf '{"sourceRelease":"%s","targetRelease":"%s","previousRelease":"%s","stageSha256":"%s","stageRelease":"%s","protectedSnapshot":"%s","protectedSha256":"%s"}\n' "$@"
    else
      printf '{}\n'
    fi
    return 0
  fi
  command node "$@"
}
env_value() {
  case "$2" in
    WEATHER_RELEASE) if [[ "$1" == */environment.env ]]; then basename "$(dirname "$1")"; else basename "$1" .env; fi ;;
    POSTGRES_IMAGE) printf 'postgres-image\n' ;;
    CLOUDFLARED_IMAGE) printf 'cloudflare-image\n' ;;
    WEATHER_DATABASE_NAME) printf 'weather\n' ;;
    WEATHER_SERVER_IMAGE) printf 'server-image\n' ;;
    WEATHER_WEB_IMAGE) printf 'web-image\n' ;;
    *) printf 'fixed\n' ;;
  esac
}
release_env() { printf '%s/deploy/releases/%s.env\n' "$root" "$1"; }
install() { local destination; destination=$(printf '%s\n' "$@" | tail -n1); mkdir -p "$destination"; chmod 700 "$destination"; printf 'mkdir:%s\n' "$destination" >>"$log"; }
write_release_env() { printf 'WEATHER_RELEASE=%s\n' "$3" >"$2"; chmod 600 "$2"; }
sp_publish() { cat >"$1"; chmod 600 "$1"; printf 'publish:%s\n' "$1" >>"$log"; }
sp_capacity() { printf 'capacity\n' >>"$log"; }
sp_image() { printf 'image:%s\n' "$1" >>"$log"; }
sp_snapshot() { printf 'snapshot:%s\n' "$1" >>"$log"; printf protected >"$2"; chmod 600 "$2"; }
sp_unchanged() { printf 'unchanged:%s\n' "$1" >>"$log"; }
docker() {
  printf 'docker:%s\n' "$*" >>"$log"
  if [[ "$1 $2" == 'image inspect' && "$*" == *revision* ]]; then printf '%040d\n' 4; fi
}
compose() { printf 'compose:%s\n' "$*" >>"$log"; }
`;

// read a transcript only after the command has created it
async function transcript(path) {
  return readFile(path, "utf8");
}

test("stage rejects bad publication, source, and ledger before mutation", async () => {
  // prove each independent gate precedes staging side effects
  for (const failure of ["publication", "source", "ledger"]) {
    const context = await fixture();
    const log = join(context.root, `${failure}.log`);
    const publication = join(context.root, "publication.json");
    await writeFile(publication, "{}\n", { mode: 0o600 });
    const body = `${guards}\n${String.raw`
failure=$4; publication=$5
sp_private() { printf 'private:%s\n' "$1" >>"$log"; [[ "$failure" != publication ]] || die 'bad publication'; }
sp_source() { printf source-check >>"$log"; [[ "$failure" != source ]] || die 'bad source'; release_env 2026.11.03-3; }
sp_health() { printf health-check >>"$log"; }
sp_database() { printf ledger-check >>"$log"; [[ "$failure" != ledger ]] || die 'bad ledger'; }
sp_stage 2026.11.04-1 "$publication" "$(sp_sha "$publication")"
`}`;
    try {
      const result = runBash(context, body, [log, context.root, failure, publication]);
      assert.notEqual(result.status, 0, `${failure} unexpectedly succeeded`);
      const output = await transcript(log);
      assert.doesNotMatch(output, /mkdir:|docker:|snapshot:|compose:|FORBIDDEN:/u);
    } finally {
      await rm(context.root, { force: true, recursive: true });
    }
  }
});

test("stage remains private and read-only across source and target readiness", async () => {
  const context = await fixture();
  const log = join(context.root, "stage.log");
  const publication = join(context.root, "publication.json");
  await writeFile(publication, "{}\n", { mode: 0o600 });
  await mkdir(context.spRoot, { mode: 0o700 });
  const body = `${guards}\n${String.raw`
source_env="$root/deploy/releases/2026.11.03-3.env"
printf source >"$source_env"
sp_source() { printf '%s\n' "$source_env"; }
sp_health() { printf 'health:%s\n' "$1" >>"$log"; }
sp_database() { printf 'database:%s\n' "$1" >>"$log"; }
sp_readiness() { printf 'readiness:%s:readonly\n' "$1" >>"$log"; }
sp_stage 2026.11.04-1 "$4" "$(sp_sha "$4")"
stat -c 'stage-mode:%a' "$sp_root/2026.11.04-1" >>"$log"
`}`;
  try {
    const result = runBash(context, body, [log, context.root, publication]);
    assert.equal(result.status, 0, result.stderr);
    const output = await transcript(log);
    assert.match(output, /readiness:.*2026\.11\.03-3\.env:readonly/u);
    assert.match(output, /readiness:.*environment\.env:readonly/u);
    assert.match(output, /docker:pull server-image[\s\S]*docker:pull web-image/u);
    assert.match(output, /stage-mode:700/u);
    assert.equal((output.match(/database:/gu) ?? []).length, 2);
    assert.equal((output.match(/unchanged:/gu) ?? []).length, 1);
    assert.doesNotMatch(output, /docker:pull (?:postgres|cloudflare)|FORBIDDEN:/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

test("readiness requires a cached ARM64 image before Compose run without pull", async () => {
  // cover the compatible cache plus both absent and wrong-architecture failures
  for (const scenario of ["cached", "missing", "wrong-arch"]) {
    const context = await fixture();
    const log = join(context.root, `readiness-${scenario}.log`);
    const program = join(context.root, `readiness-${scenario}.mjs`);
    const body = `${guards}\n${String.raw`
scenario=$4; program=$5
docker() {
  printf 'docker:%s\n' "$*" >>"$log"
  [[ "$scenario" != missing ]] || return 1
  # the predecessor image has no runtime-generation label
  if [[ "$*" == *org.weather.runtime.generation* ]]; then return 0; fi
  [[ "$scenario" != wrong-arch ]] && printf 'linux/arm64\n' || printf 'linux/amd64\n'
}
compose() { printf 'compose:%s\n' "$*" >>"$log"; cat >"$program"; }
sp_readiness /2026.11.03-3.env
`}`;
    try {
      const result = runBash(context, body, [log, context.root, scenario, program]);
      const output = await transcript(log);
      // only the valid cached image may reach the one-off container
      if (scenario !== "cached") {
        assert.notEqual(result.status, 0);
        assert.doesNotMatch(output, /compose:/u);
        continue;
      }
      assert.equal(result.status, 0, result.stderr);
      assert.match(output, /docker:image inspect[\s\S]*compose:run --rm -T --no-deps --entrypoint node api/u);
      assert.doesNotMatch(output, /compose:run[^\n]*--pull/u);
      const readinessProgram = await readFile(program, "utf8");
      assert.match(readinessProgram, /BEGIN READ ONLY/u);
      assert.match(readinessProgram, /ROLLBACK/u);
    } finally {
      await rm(context.root, { force: true, recursive: true });
    }
  }
});

// create the files used by forward and reverse transaction tests
async function transactionFiles(context) {
  const directory = join(context.spRoot, "2026.11.04-1");
  await mkdir(directory, { recursive: true, mode: 0o700 });
  await writeFile(join(directory, "stage.json"), `${JSON.stringify(stageReceipt())}\n`, { mode: 0o600 });
  await writeFile(join(directory, "protected.json"), "protected\n", { mode: 0o600 });
  await writeFile(join(context.releases, "2026.11.03-3.env"), "source\n", { mode: 0o600 });
  await writeFile(join(context.releases, "2026.11.04-1.env"), "target\n", { mode: 0o600 });
  return directory;
}

// construct one closed-shape stage receipt for validator boundary tests
function stageReceipt(overrides = {}) {
  return {
    contractVersion: "weather-schema-preserving-stage/v1",
    sourceRelease: "2026.11.03-3",
    targetRelease: "2026.11.04-1",
    sourceEnvironmentSha256: "1".repeat(64),
    targetEnvironmentSha256: "2".repeat(64),
    publicationSha256: "3".repeat(64),
    protectedSha256: "4".repeat(64),
    ...overrides,
  };
}

test("stage validation rejects malformed target and ready receipts before side effects", async () => {
  const cases = [
    { name: "target-contract", action: "activate", receipt: stageReceipt({ contractVersion: "wrong" }) },
    { name: "ready-target", action: "source", receipt: stageReceipt({ targetRelease: "2026.11.05-1" }) },
    { name: "target-extra", action: "target-substitution", receipt: stageReceipt({ targetEnvironmentSha256: "1".repeat(64), publicationSha256: "1".repeat(64), protectedSha256: "1".repeat(64), extra: true }) },
    { name: "ready-extra", action: "source-substitution", receipt: stageReceipt({ targetEnvironmentSha256: "1".repeat(64), extra: true }) },
  ];
  // exercise both staged activation and committed ancestry validation
  for (const scenario of cases) {
    const context = await fixture();
    const log = join(context.root, `${scenario.name}.log`);
    const directory = join(context.spRoot, "2026.11.04-1");
    const environment = join(context.releases, "2026.11.04-1.env");
    await mkdir(directory, { recursive: true, mode: 0o700 });
    await writeFile(join(directory, scenario.action.startsWith("source") ? "ready.json" : "stage.json"), `${JSON.stringify(scenario.receipt)}\n`, { mode: 0o600 });
    await writeFile(join(directory, "publication.json"), "{}\n", { mode: 0o600 });
    await writeFile(environment, "target\n", { mode: 0o600 });
    await symlink(environment, join(context.state, "active.env"));
    const body = `${guards}\n${String.raw`
action=$4
sp_sha() { printf '%s\n' '1111111111111111111111111111111111111111111111111111111111111111'; }
sp_environment() { printf 'environment:%s\n' "$1" >>"$log"; release_env "$1"; }
sp_image() { printf 'UNSAFE-IMAGE\n' >>"$log"; }
sp_transaction() { printf 'UNSAFE-TRANSACTION\n' >>"$log"; }
read_release_state() { [[ "$1" == *schema-release ]] && printf '2026.11.03-3\n' || printf '2026.11.04-1\n'; }
# preserve rejection inside the command substitutions used by actual callers
case "$action" in
  activate) sp_source() { release_env 2026.11.03-3; }; sp_activate 2026.11.04-1 ;;
  target-substitution) target_environment=$(sp_target 2026.11.04-1) ;;
  source-substitution) source_environment=$(sp_source) ;;
  source) sp_source ;;
esac
`}`;
    try {
      const result = runBash(context, body, [log, context.root, scenario.action]);
      assert.notEqual(result.status, 0, `${scenario.name} receipt unexpectedly accepted`);
      const output = await transcript(log);
      assert.doesNotMatch(output, /UNSAFE-IMAGE|UNSAFE-TRANSACTION/u);
      assert.equal((output.match(/environment:/gu) ?? []).length, scenario.action.startsWith("source") ? 1 : 0);
    } finally {
      await rm(context.root, { force: true, recursive: true });
    }
  }
});

test("activation switches api and worker before web and commits after snapshots", async () => {
  const context = await fixture();
  const log = join(context.root, "activate.log");
  await transactionFiles(context);
  const body = `${guards}\n${String.raw`
sp_source() { release_env 2026.11.03-3; }
sp_target() { :; }
sp_environment() { release_env "$1"; }
sp_database() { printf 'database:%s\n' "$1" >>"$log"; }
sp_health() { printf 'health:%s\n' "$1" >>"$log"; }
read_release_state() { printf '2026.11.03-2\n'; }
record_release_success() { printf 'marker:%s:%s\n' "$1" "$2" >>"$log"; }
sp_activate 2026.11.04-1
`}`;
  try {
    const result = runBash(context, body, [log, context.root]);
    assert.equal(result.status, 0, result.stderr);
    const events = (await transcript(log)).trim().split("\n");
    const apiWorker = events.findIndex((line) => /compose:.*up .*api worker$/u.test(line));
    const web = events.findIndex((line) => /compose:.*up .*web$/u.test(line));
    const targetDatabase = events.findIndex((line) => /database:.*2026\.11\.04-1/u.test(line));
    const finalSnapshot = events.findLastIndex((line) => /unchanged:.*2026\.11\.04-1/u.test(line));
    const marker = events.findIndex((line) => line.startsWith("marker:"));
    assert.ok(apiWorker >= 0 && apiWorker < web);
    assert.ok(web < targetDatabase && targetDatabase < finalSnapshot && finalSnapshot < marker);
    assert.doesNotMatch(events.join("\n"), /schema-release|FORBIDDEN:/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

test("target health failure restores source with the current marker unchanged", async () => {
  const context = await fixture();
  const log = join(context.root, "health-failure.log");
  await transactionFiles(context);
  const body = `${guards}\n${String.raw`
sp_source() { release_env 2026.11.03-3; }
sp_target() { :; }
sp_environment() { release_env "$1"; }
sp_database() { :; }
read_release_state() { [[ "$1" == *current-release ]] && printf '2026.11.03-3\n' || printf '2026.11.03-2\n'; }
write_active_symlink() { printf 'active:%s\n' "$1" >>"$log"; }
write_private_state() { printf 'previous:%s\n' "$2" >>"$log"; }
record_release_success() { printf 'UNSAFE-MARKER\n' >>"$log"; }
sp_health() { if [[ "$1" == *2026.11.04-1.env ]]; then printf 'target-health-failed\n' >>"$log"; return 12; fi; printf 'source-health-ok\n' >>"$log"; }
sp_activate 2026.11.04-1
`}`;
  try {
    const result = runBash(context, body, [log, context.root]);
    assert.notEqual(result.status, 0);
    const output = await transcript(log);
    assert.match(output, /target-health-failed[\s\S]*source-health-ok[\s\S]*active:2026\.11\.03-3/u);
    assert.doesNotMatch(output, /UNSAFE-MARKER|FORBIDDEN:/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

test("nested recovery marker failure aborts and retains the journal", async () => {
  const context = await fixture();
  const log = join(context.root, "nested-recovery-failure.log");
  await transactionFiles(context);
  const body = `${guards}\n${String.raw`
sp_source() { release_env 2026.11.03-3; }
sp_target() { :; }
sp_environment() { release_env "$1"; }
sp_database() { :; }
read_release_state() { [[ "$1" == *current-release ]] && printf '2026.11.03-3\n' || printf '2026.11.03-2\n'; }
write_active_symlink() { printf 'active-failed:%s\n' "$1" >>"$log"; return 22; }
write_private_state() { printf 'UNSAFE-PREVIOUS\n' >>"$log"; }
record_release_success() { printf 'UNSAFE-SUCCESS\n' >>"$log"; }
sp_health() { [[ "$1" != *2026.11.04-1.env ]] || return 12; }
sp_activate 2026.11.04-1
`}`;
  try {
    const result = runBash(context, body, [log, context.root]);
    assert.equal(result.status, 1, result.stderr);
    assert.match(result.stderr, /recovery requires operator attention/u);
    assert.match(await transcript(log), /active-failed:2026\.11\.03-3/u);
    assert.doesNotMatch(await transcript(log), /UNSAFE-PREVIOUS|UNSAFE-SUCCESS/u);
    assert.match(await readFile(join(context.spRoot, "journal.json"), "utf8"), /sourceRelease/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

test("reconcile follows valid commit points and rejects an unrelated pair", async () => {
  const cases = [
    { current: "2026.11.03-3", source: "2026.11.03-3", succeeds: true },
    { current: "2026.11.04-1", source: "2026.11.03-3", succeeds: true },
    { current: "2026.11.03-2", source: "2026.11.03-2", succeeds: false },
  ];
  // exercise both commit points and one unrelated journal pair
  for (const { current, source, succeeds } of cases) {
    const context = await fixture();
    const log = join(context.root, `recover-${current}.log`);
    const directory = await transactionFiles(context);
    await writeFile(join(context.spRoot, "journal.json"), JSON.stringify({
      sourceRelease: source,
      targetRelease: "2026.11.04-1",
      previousRelease: "2026.11.03-2",
      stageSha256: "1".padStart(64, "0"),
      stageRelease: "2026.11.04-1",
      protectedSnapshot: join(directory, "protected.json"),
      protectedSha256: "1".padStart(64, "0"),
    }), { mode: 0o600 });
    const body = `${guards}\n${String.raw`
sp_target() { :; }
sp_environment() { release_env "$1"; }
sp_database() { :; }
sp_switch() { printf 'switch:%s\n' "$1" >>"$log"; }
current_marker=$4
read_release_state() { printf '%s\n' "$current_marker"; }
write_active_symlink() { printf 'active:%s\n' "$1" >>"$log"; }
write_private_state() { printf 'previous:%s\n' "$2" >>"$log"; }
sp_reconcile
`}`;
    try {
      const result = runBash(context, body, [log, context.root, current]);
      // reject a journal that is not the staged forward or reverse pair
      if (!succeeds) {
        assert.notEqual(result.status, 0);
        assert.doesNotMatch(await transcript(log), /switch:/u);
        continue;
      }
      assert.equal(result.status, 0, result.stderr);
      const output = await transcript(log);
      assert.match(output, new RegExp(`switch:.*${current.replaceAll(".", "\\.")}`));
      assert.equal(output.includes("previous:2026.11.03-2"), current === "2026.11.03-3");
    } finally {
      await rm(context.root, { force: true, recursive: true });
    }
  }
});

test("rollback takes a fresh protected snapshot before using the retained pair", async () => {
  const context = await fixture();
  const log = join(context.root, "rollback.log");
  const directory = await transactionFiles(context);
  const body = `${guards}\n${String.raw`
sp_source() { release_env 2026.11.04-1; }
sp_environment() { release_env "$1"; }
read_release_state() { printf '2026.11.03-3\n'; }
sp_target() { :; }
sp_database() { printf 'database:%s\n' "$1" >>"$log"; }
sp_transaction() { printf 'transaction:%s:%s:%s\n' "$1" "$2" "$3" >>"$log"; }
sp_rollback
`}`;
  try {
    const result = runBash(context, body, [log, context.root]);
    assert.equal(result.status, 0, result.stderr);
    const output = await transcript(log);
    assert.match(output, /database:.*2026\.11\.04-1\.env[\s\S]*snapshot:.*2026\.11\.04-1\.env/u);
    assert.match(output, /transaction:2026\.11\.03-3:2026\.11\.04-1:.*rollback-protected-[0-9]+-[0-9]+\.json/u);
    assert.doesNotMatch(output, /FORBIDDEN:/u);
    assert.equal((await readFile(join(directory, "stage.json"), "utf8")).includes("2026.11.03-3"), true);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

// exercise the documented auxiliary operator path across both retained generations
test("retained native rollback can reactivate the exact staged Rust release", async () => {
  const context = await fixture();
  const log = join(context.root, "native-reactivation.log");
  const directory = join(context.spRoot, "2026.11.04-1");
  const sourceEnvironment = join(context.releases, "2026.11.03-3.env");
  const targetEnvironment = join(context.releases, "2026.11.04-1.env");
  const schemaGuard = join(context.state, "schema-release");
  const dataGuard = join(context.root, "retained-data");
  const nodeServer = `ghcr.io/anstosa/weather-server@sha256:${"a".repeat(64)}`;
  const nodeWeb = `ghcr.io/anstosa/weather-web@sha256:${"b".repeat(64)}`;
  const rustServer = `ghcr.io/anstosa/weather-server@sha256:${"c".repeat(64)}`;
  const rustWeb = `ghcr.io/anstosa/weather-web@sha256:${"d".repeat(64)}`;
  const nodeServerId = `sha256:${"e".repeat(64)}`;
  const nodeWebId = `sha256:${"f".repeat(64)}`;
  const rustServerId = `sha256:${"1".repeat(64)}`;
  const rustWebId = `sha256:${"2".repeat(64)}`;
  const sourceBytes = `WEATHER_RELEASE=2026.11.03-3\nWEATHER_SERVER_IMAGE=${nodeServer}\nWEATHER_WEB_IMAGE=${nodeWeb}\n`;
  const targetBytes = `WEATHER_RELEASE=2026.11.04-1\nWEATHER_SERVER_IMAGE=${rustServer}\nWEATHER_WEB_IMAGE=${rustWeb}\n`;
  const dataBytes = "retained application data\n";
  // hash exact fixture bytes using the operator's digest algorithm
  const hash = (bytes) => createHash("sha256").update(bytes).digest("hex");
  const protectedBytes = `${hash("2026.11.03-3\n")}  ${schemaGuard}\n${hash(dataBytes)}  ${dataGuard}\n`;
  const publication = {
    contractVersion: "weather-schema-preserving-publication/v3",
    serverImage: rustServer,
    serverImageId: rustServerId,
    targetCommit: "3".repeat(40),
    targetRelease: "2026.11.04-1",
    webImage: rustWeb,
    webImageId: rustWebId,
  };
  const publicationBytes = `${JSON.stringify(publication)}\n`;
  const runtimeMetadata = {
    contractVersion: "weather-runtime-generation/v1",
    generation: "rust-v1",
    materialManifestSha256: "4".repeat(64),
    publicationSha256: hash(publicationBytes),
    release: "2026.11.04-1",
    serverImage: rustServer,
    serverImageId: rustServerId,
    webImage: rustWeb,
    webImageId: rustWebId,
  };
  const runtimeBytes = `${JSON.stringify(runtimeMetadata)}\n`;
  const receipt = stageReceipt({
    contractVersion: "weather-schema-preserving-stage/v2",
    sourceEnvironmentSha256: hash(sourceBytes),
    targetEnvironmentSha256: hash(targetBytes),
    publicationSha256: hash(publicationBytes),
    protectedSha256: hash(protectedBytes),
    runtimeMetadataSha256: hash(runtimeBytes),
  });
  await mkdir(directory, { recursive: true, mode: 0o700 });
  await Promise.all([
    writeFile(sourceEnvironment, sourceBytes, { mode: 0o600 }),
    writeFile(targetEnvironment, targetBytes, { mode: 0o600 }),
    writeFile(join(directory, "publication.json"), publicationBytes, { mode: 0o600 }),
    writeFile(join(directory, "runtime-generation.json"), runtimeBytes, { mode: 0o600 }),
    writeFile(join(directory, "stage.json"), `${JSON.stringify(receipt)}\n`, { mode: 0o600 }),
    writeFile(join(directory, "ready.json"), `${JSON.stringify(receipt)}\n`, { mode: 0o600 }),
    writeFile(join(directory, "protected.json"), protectedBytes, { mode: 0o600 }),
    writeFile(schemaGuard, "2026.11.03-3\n", { mode: 0o600 }),
    writeFile(join(context.state, "current-release"), "2026.11.04-1\n", { mode: 0o600 }),
    writeFile(join(context.state, "previous-release"), "2026.11.03-3\n", { mode: 0o600 }),
    writeFile(dataGuard, dataBytes, { mode: 0o600 }),
  ]);
  await symlink(targetEnvironment, join(context.state, "active.env"));
  const body = String.raw`
log=$2; root=$3; schema_guard=$4; data_guard=$5
node_server=$6; node_web=$7; rust_server=$8; rust_web=$9
node_server_id=sha256:$(printf 'e%.0s' {1..64})
node_web_id=sha256:$(printf 'f%.0s' {1..64})
rust_server_id=sha256:$(printf '1%.0s' {1..64})
rust_web_id=sha256:$(printf '2%.0s' {1..64})

# report one isolated lifecycle failure
die() { printf 'die:%s\n' "$*" >>"$log"; exit 70; }
# retain the real validator except for the separately covered publication shape
node() { [[ "$*" != *validate-publication* ]] || return 0; command node "$@"; }
# accept only private regular fixture files
sp_private() { [[ -f "$1" && ! -L "$1" && "$(stat -c '%a:%h' "$1")" == 600:1 ]] || die "unsafe fixture input: $1"; }
# retain exact file hashing throughout both transactions
sp_sha() { sha256sum -- "$1" | awk '{print $1}'; }
# map one fixture release to its retained environment
release_env() { printf '%s/deploy/releases/%s.env\n' "$root" "$1"; }
# accept only the two reviewed fixture release names
validate_release() { [[ "$1" =~ ^2026\.11\.(03-3|04-1)$ ]] || die "invalid fixture release"; }
# load one existing release environment without changing it
sp_environment() { validate_release "$1"; [[ -f "$(release_env "$1")" ]] || die "missing fixture environment"; release_env "$1"; }
# read one private marker used by the real lifecycle functions
read_release_state() { cat -- "$1"; }
# replace one private marker at its original boundary
write_private_state() { printf '%s\n' "$2" >"$1"; chmod 600 "$1"; }
# replace the active link with the selected retained environment
write_active_symlink() { ln -sfn "$(release_env "$1")" "$state_dir/active.env"; }
# commit the selected release and its exact predecessor
record_release_success() { write_private_state "$state_dir/current-release" "$1"; write_private_state "$state_dir/previous-release" "$2"; write_active_symlink "$1"; printf 'commit:%s:%s\n' "$1" "$2" >>"$log"; }
# read only the three environment values used by this lifecycle
env_value() {
  case "$2" in
    WEATHER_RELEASE) sed -n 's/^WEATHER_RELEASE=//p' "$1" ;;
    WEATHER_SERVER_IMAGE) sed -n 's/^WEATHER_SERVER_IMAGE=//p' "$1" ;;
    WEATHER_WEB_IMAGE) sed -n 's/^WEATHER_WEB_IMAGE=//p' "$1" ;;
    *) die "unexpected fixture environment field" ;;
  esac
}
# return the retained image identifier for one immutable digest
fixture_image_id() {
  case "$1" in
    "$node_server") printf '%s\n' "$node_server_id" ;;
    "$node_web") printf '%s\n' "$node_web_id" ;;
    "$rust_server") printf '%s\n' "$rust_server_id" ;;
    "$rust_web") printf '%s\n' "$rust_web_id" ;;
    *) die "unexpected fixture image" ;;
  esac
}
# expose only the image metadata queried by the real generation selector
docker() {
  case "$4" in
    '{{.Id}}') fixture_image_id "$5" ;;
    '{{.Id}}|{{.Os}}/{{.Architecture}}') printf '%s|linux/arm64\n' "$(fixture_image_id "$5")" ;;
    '{{index .Config.Labels "org.weather.runtime.generation"}}')
      case "$5" in "$rust_server"|"$rust_web") printf 'rust-v1\n' ;; *) printf '\n' ;; esac
      ;;
    *) die "unexpected fixture image query" ;;
  esac
}
# publish one private journal through the real transaction function
sp_publish() { cat >"$1"; chmod 600 "$1"; }
# retain the original protected schema and data bytes in every snapshot
sp_snapshot() { sha256sum -- "$schema_guard" "$data_guard" >"$2"; chmod 600 "$2"; }
# compare the live protected bytes with the transaction snapshot
sp_unchanged() { cmp -s "$2" <(sha256sum -- "$schema_guard" "$data_guard") || die "protected fixture changed"; printf 'unchanged:%s\n' "$(env_value "$1" WEATHER_RELEASE)" >>"$log"; }
# record the read-only database boundary without introducing mutation authority
sp_database() { printf 'database-readonly:%s\n' "$(env_value "$1" WEATHER_RELEASE)" >>"$log"; }
# keep capacity outside this lifecycle-only fixture
sp_capacity() { printf 'capacity\n' >>"$log"; }
# exercise generation and image identity before each isolated service switch
sp_switch() {
  local generation release server web
  generation=$(sp_runtime_generation "$1")
  release=$(env_value "$1" WEATHER_RELEASE)
  server=$(env_value "$1" WEATHER_SERVER_IMAGE)
  web=$(env_value "$1" WEATHER_WEB_IMAGE)
  sp_image "$server" "$(fixture_image_id "$server")"
  sp_image "$web" "$(fixture_image_id "$web")"
  printf 'switch:%s:%s:%s:%s:%s:%s\n' "$release" "$generation" "$server" "$web" \
    "$(fixture_image_id "$server")" "$(fixture_image_id "$web")" >>"$log"
}

printf 'generation:initial:%s\n' "$(sp_runtime_generation "$(release_env 2026.11.04-1)")" >>"$log"
sp_rollback
[[ "$(read_release_state "$state_dir/current-release")" == 2026.11.03-3 ]] || die "rollback marker differs"
[[ "$(sp_runtime_generation "$(sp_source)")" == node-v1 ]] || die "rollback generation differs"
# use the accepted direct auxiliary operator action, not the generation gateway
sp_activate 2026.11.04-1
printf 'generation:final:%s\n' "$(sp_runtime_generation "$(sp_source)")" >>"$log"
`;
  const schemaBefore = await readFile(schemaGuard);
  const dataBefore = await readFile(dataGuard);
  try {
    const result = runBash(context, body, [
      log, context.root, schemaGuard, dataGuard,
      nodeServer, nodeWeb, rustServer, rustWeb,
    ]);
    assert.equal(result.status, 0, `${result.stderr}\n${result.stdout}`);
    const output = await transcript(log);
    assert.match(output, /generation:initial:rust-v1/u);
    assert.ok(output.includes(`switch:2026.11.03-3:node-v1:${nodeServer}:${nodeWeb}:${nodeServerId}:${nodeWebId}`));
    assert.ok(output.includes(`switch:2026.11.04-1:rust-v1:${rustServer}:${rustWeb}:${rustServerId}:${rustWebId}`));
    assert.match(output, /commit:2026\.11\.03-3:2026\.11\.04-1[\s\S]*commit:2026\.11\.04-1:2026\.11\.03-3/u);
    assert.match(output, /generation:final:rust-v1/u);
    assert.equal((output.match(/database-readonly:/gu) ?? []).length, 5);
    assert.equal(await readFile(join(context.state, "current-release"), "utf8"), "2026.11.04-1\n");
    assert.equal(await readFile(join(context.state, "previous-release"), "utf8"), "2026.11.03-3\n");
    assert.equal(await readFile(join(context.state, "active.env"), "utf8"), targetBytes);
    assert.deepEqual(await readFile(schemaGuard), schemaBefore);
    assert.deepEqual(await readFile(dataGuard), dataBefore);
    assert.equal(hash(await readFile(join(directory, "runtime-generation.json"))), receipt.runtimeMetadataSha256);
    assert.equal(hash(await readFile(join(directory, "publication.json"))), receipt.publicationSha256);
    assert.equal(hash(await readFile(targetEnvironment)), receipt.targetEnvironmentSha256);
    assert.deepEqual(
      JSON.parse(await readFile(join(directory, "ready.json"), "utf8")),
      JSON.parse(await readFile(join(directory, "stage.json"), "utf8")),
    );
    await assert.rejects(readFile(join(context.spRoot, "journal.json")));
    assert.doesNotMatch(output, /FORBIDDEN:|migrat|clone|backup/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

test("retire quarantines partial stages before, after, and orphaned at environment publication", async () => {
  const scenarios = [
    { name: "before", hasStage: true, targetPublished: false },
    { name: "after", hasStage: true, targetPublished: true },
    { name: "orphan", hasStage: false, targetPublished: true },
  ];
  // verify every interrupted stage publication namespace
  for (const scenario of scenarios) {
    const context = await fixture();
    const log = join(context.root, `retire-${scenario.name}.log`);
    const release = "2026.11.04-1";
    const directory = join(context.spRoot, release);
    // create stage-local evidence only when publication reached that namespace
    if (scenario.hasStage) {
      await mkdir(directory, { recursive: true, mode: 0o700 });
      await writeFile(join(directory, "publication.json"), "{}\n", { mode: 0o600 });
      await writeFile(join(directory, "protected.json"), "protected\n", { mode: 0o600 });
      if (!scenario.targetPublished) await writeFile(join(directory, "environment.env"), "target\n", { mode: 0o600 });
    }
    if (scenario.targetPublished) await writeFile(join(context.releases, `${release}.env`), "target\n", { mode: 0o600 });
    const body = `${guards}\n${String.raw`
sp_source() { :; }
read_release_state() { [[ "$1" == *current-release ]] && printf '2026.11.03-3\n' || printf '2026.11.03-2\n'; }
sp_environment() { printf 'environment-validated:%s\n' "$1" >>"$log"; release_env "$1"; }
stat() { if [[ "$1 $2" == '-c %u:%g:%a' ]]; then printf '0:0:700\n'; else command stat "$@"; fi; }
sp_retire_stage 2026.11.04-1
[[ ! -e "$sp_root/2026.11.04-1" && ! -e "$(release_env 2026.11.04-1)" ]] || exit 88
printf 'namespace-clear\n' >>"$log"
find "$sp_root/retired" -mindepth 2 -maxdepth 2 -printf 'retired:%f\n' | sort >>"$log"
`}`;
    try {
      const result = runBash(context, body, [log, context.root]);
      assert.equal(result.status, 0, result.stderr);
      const output = await transcript(log);
      assert.match(output, /namespace-clear/u);
      assert.equal(output.includes("retired:stage"), scenario.hasStage);
      assert.equal(output.includes("retired:environment.env"), scenario.targetPublished);
      assert.equal(output.includes("environment-validated:2026.11.04-1"), scenario.targetPublished);
      assert.doesNotMatch(output, /docker:|FORBIDDEN:/u);
    } finally {
      await rm(context.root, { force: true, recursive: true });
    }
  }
});

test("retire refuses symlinked or foreign quarantine roots", async () => {
  // prove an existing quarantine namespace is never followed or claimed
  for (const kind of ["symlink", "foreign"]) {
    const context = await fixture();
    const log = join(context.root, `retire-root-${kind}.log`);
    const directory = join(context.spRoot, "2026.11.04-1");
    const retired = join(context.spRoot, "retired");
    await mkdir(directory, { recursive: true, mode: 0o700 });
    await writeFile(join(directory, "publication.json"), "{}\n", { mode: 0o600 });
    if (kind === "symlink") {
      const outside = join(context.root, "outside");
      await mkdir(outside, { mode: 0o700 });
      await symlink(outside, retired);
    } else {
      await mkdir(retired, { mode: 0o755 });
    }
    const body = `${guards}\n${String.raw`
kind=$4
sp_source() { :; }
read_release_state() { [[ "$1" == *current-release ]] && printf '2026.11.03-3\n' || printf '2026.11.03-2\n'; }
stat() { if [[ "$1 $2" == '-c %u:%g:%a' ]]; then [[ "$kind" == foreign && "$3" == "$sp_root/retired" ]] && printf '1000:1000:755\n' || printf '0:0:700\n'; else command stat "$@"; fi; }
sp_retire_stage 2026.11.04-1
`}`;
    try {
      const result = runBash(context, body, [log, context.root, kind]);
      assert.notEqual(result.status, 0, `${kind} quarantine unexpectedly accepted`);
      assert.match(await transcript(log), /stage quarantine root differs/u);
      assert.deepEqual(await readdir(directory), ["publication.json"]);
    } finally {
      await rm(context.root, { force: true, recursive: true });
    }
  }
});

test("retire refuses retained, committed, journaled, and unexpected stages", async () => {
  const cases = [
    { name: "current", release: "2026.11.04-1", current: "2026.11.04-1", previous: "2026.11.03-2", error: /retained or active/u },
    { name: "previous", release: "2026.11.04-1", current: "2026.11.03-3", previous: "2026.11.04-1", error: /retained or active/u },
    { name: "anchor", release: "2026.11.03-3", current: "2026.11.03-2", previous: "2026.11.03-1", error: /retained or active/u },
    { name: "ready", release: "2026.11.04-1", current: "2026.11.03-3", previous: "2026.11.03-2", error: /committed application evidence/u },
    { name: "journal", release: "2026.11.04-1", current: "2026.11.03-3", previous: "2026.11.03-2", error: /retained or active/u },
    { name: "unexpected", release: "2026.11.04-1", current: "2026.11.03-3", previous: "2026.11.03-2", error: /unexpected object/u },
  ];
  // preserve every namespace that is not an uncommitted recognized partial stage
  for (const scenario of cases) {
    const context = await fixture();
    const log = join(context.root, `retire-${scenario.name}.log`);
    const directory = join(context.spRoot, scenario.release);
    await mkdir(directory, { recursive: true, mode: 0o700 });
    if (scenario.name === "ready") await writeFile(join(directory, "ready.json"), "{}\n", { mode: 0o600 });
    if (scenario.name === "unexpected") await writeFile(join(directory, "surprise"), "x\n", { mode: 0o600 });
    if (scenario.name === "journal") await writeFile(join(context.spRoot, "journal.json"), "{}\n", { mode: 0o600 });
    const body = `${guards}\n${String.raw`
marker_current=$4; marker_previous=$5; release=$6
sp_source() { :; }
read_release_state() { [[ "$1" == *current-release ]] && printf '%s\n' "$marker_current" || printf '%s\n' "$marker_previous"; }
stat() { if [[ "$1 $2" == '-c %u:%g:%a' ]]; then printf '0:0:700\n'; else command stat "$@"; fi; }
sp_retire_stage "$release"
`}`;
    try {
      const result = runBash(context, body, [log, context.root, scenario.current, scenario.previous, scenario.release]);
      assert.notEqual(result.status, 0, `${scenario.name} unexpectedly retired`);
      assert.match(await transcript(log), scenario.error);
      assert.ok(Array.isArray(await readdir(directory)));
    } finally {
      await rm(context.root, { force: true, recursive: true });
    }
  }
});

test("retained infrastructure identity failures occur before either container starts", async () => {
  // cover missing containers plus configuration and cached-image identity drift
  for (const scenario of ["missing", "wrong-config", "wrong-image-id"]) {
    const context = await fixture();
    const log = join(context.root, `infrastructure-${scenario}.log`);
    const body = `${guards}\n${String.raw`
scenario=$4
postgres_id=$(printf 'a%.0s' {1..64}); cloudflared_id=$(printf 'b%.0s' {1..64})
postgres_image_id=sha256:$(printf 'c%.0s' {1..64}); cloudflared_image_id=sha256:$(printf 'd%.0s' {1..64})
compose() {
  printf 'compose:%s\n' "$*" >>"$log"
  [[ "$4" != postgres ]] || printf '%s\n' "$postgres_id"
  [[ "$4" != cloudflared || "$scenario" == missing ]] || printf '%s\n' "$cloudflared_id"
}
docker() {
  printf 'docker:%s\n' "$*" >>"$log"
  if [[ "$1 $2" == 'image inspect' ]]; then [[ "$5" == postgres-image ]] && printf '%s\n' "$postgres_image_id" || printf '%s\n' "$cloudflared_image_id"; return; fi
  if [[ "$1" == inspect && "$4" == "$postgres_id" ]]; then printf '%s|postgres-image|%s|weather|postgres\n' "$postgres_id" "$postgres_image_id"; return; fi
  if [[ "$1" == inspect && "$4" == "$cloudflared_id" ]]; then
    [[ "$scenario" != wrong-config ]] || { printf '%s|wrong-image|%s|weather|cloudflared\n' "$cloudflared_id" "$cloudflared_image_id"; return; }
    printf '%s|cloudflare-image|sha256:%064d|weather|cloudflared\n' "$cloudflared_id" 9
  fi
}
sp_start_infrastructure /fixture.env
`}`;
    try {
      const result = runBash(context, body, [log, context.root, scenario]);
      assert.notEqual(result.status, 0, `${scenario} infrastructure unexpectedly accepted`);
      assert.doesNotMatch(await transcript(log), /docker:start/u);
    } finally {
      await rm(context.root, { force: true, recursive: true });
    }
  }
});

test("retained infrastructure can become healthy after the former ninety-second bound", async () => {
  const context = await fixture();
  const log = join(context.root, "infrastructure-delayed-health.log");
  const healthCount = join(context.root, "cloudflared-health-count");
  await writeFile(healthCount, "");
  const body = `${guards}\n${String.raw`
health_count=$4
postgres_id=$(printf 'a%.0s' {1..64}); cloudflared_id=$(printf 'b%.0s' {1..64})
postgres_image_id=sha256:$(printf 'c%.0s' {1..64}); cloudflared_image_id=sha256:$(printf 'd%.0s' {1..64})
compose() { [[ "$4" == postgres ]] && printf '%s\n' "$postgres_id" || printf '%s\n' "$cloudflared_id"; }
docker() {
  if [[ "$1 $2" == 'image inspect' ]]; then [[ "$5" == postgres-image ]] && printf '%s\n' "$postgres_image_id" || printf '%s\n' "$cloudflared_image_id"; return; fi
  if [[ "$1" == start ]]; then printf 'start:%s\n' "$2" >>"$log"; return; fi
  if [[ "$1" == inspect && "$3" == *State.Running* ]]; then
    [[ "$4" == "$postgres_id" ]] && { printf 'true|healthy\n'; return; }
    printf x >>"$health_count"
    (($(wc -c <"$health_count") >= 47)) && printf 'true|healthy\n' || printf 'true|starting\n'
    return
  fi
  [[ "$4" == "$postgres_id" ]] && printf '%s|postgres-image|%s|weather|postgres\n' "$postgres_id" "$postgres_image_id" || printf '%s|cloudflare-image|%s|weather|cloudflared\n' "$cloudflared_id" "$cloudflared_image_id"
}
sleep() { printf 'sleep:%s\n' "$1" >>"$log"; }
sp_start_infrastructure /fixture.env
`}`;
  try {
    const result = runBash(context, body, [log, context.root, healthCount]);
    assert.equal(result.status, 0, result.stderr);
    const output = await transcript(log);
    assert.equal((output.match(/sleep:2/gu) ?? []).length, 46);
    assert.match(output, /start:a{64}[\s\S]*start:b{64}/u);
    assert.doesNotMatch(output, /compose:up/u);
    assert.match(await readFile(context.operator, "utf8"), /for \(\(attempt=0; attempt<100; attempt\+\+\)\)/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

test("system recovery boots retained infrastructure then the application trio", async () => {
  const context = await fixture();
  const log = join(context.root, "system-recover.log");
  await mkdir(context.spRoot, { mode: 0o700 });
  const environment = join(context.releases, "2026.11.03-3.env");
  await writeFile(environment, "source\n", { mode: 0o600 });
  await symlink(environment, join(context.state, "active.env"));
  const body = `${guards}\n${String.raw`
sp_environment() { release_env "$1"; }
read_release_state() { printf '2026.11.03-3\n'; }
sp_source() { release_env 2026.11.03-3; }
sp_start_infrastructure() { printf 'retained-start:%s\n' "$1" >>"$log"; }
sp_database() { printf 'database-readonly\n' >>"$log"; }
sp_health() { printf 'app-health\n' >>"$log"; }
docker() { printf 'docker:%s\n' "$*" >>"$log"; if [[ "$*" != *org.weather.runtime.generation* ]]; then printf 'true|healthy\n'; fi; }
compose() { printf 'compose:%s\n' "$*" >>"$log"; [[ "$1" != ps ]] || printf 'container\n'; }
sp_system_recover
`}`;
  try {
    const result = runBash(context, body, [log, context.root]);
    assert.equal(result.status, 0, result.stderr);
    const output = await transcript(log);
    assert.match(output, /retained-start:.*2026\.11\.03-3\.env[\s\S]*database-readonly[\s\S]*compose:up -d --no-deps --no-build --pull never --wait api worker[\s\S]*compose:up -d --no-deps --no-build --pull never --wait web/u);
    assert.doesNotMatch(output, /compose:up .*postgres|compose:up .*cloudflared/u);
    assert.doesNotMatch(output, /FORBIDDEN:|volume|clone|migrat/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

// recover the committed native core before delegating only its dashboard web image
test("system recovery retains the native dashboard web override", async () => {
  const context = await fixture();
  const log = join(context.root, "dashboard-recover.log");
  await mkdir(context.spRoot, { mode: 0o700 });
  const environment = join(context.releases, "2026.11.04-3.env");
  await writeFile(environment, "source\n", { mode: 0o600 });
  await symlink(environment, join(context.state, "active.env"));
  // replace only the fixed remote gateway executable with the fixture's recorded owner
  const source = (await readFile(context.operator, "utf8")).replace(
    "/usr/local/sbin/weather-remote-ops --dashboard-recover-native-unlocked",
    "dashboard_recovery_fixture --dashboard-recover-native-unlocked",
  );
  await writeFile(context.operator, source, { mode: 0o755 });
  const body = `${guards}\n${String.raw`
release_transaction_lock_fd=42
dashboard_override_present() { return 0; }
sp_environment() { release_env "$1"; }
read_release_state() { [[ "$1" == *schema-release ]] && printf '2026.11.03-3\n' || printf '2026.11.04-3\n'; }
sp_source() { release_env 2026.11.04-3; }
sp_runtime_generation() { printf 'rust-v1\n'; }
sp_start_infrastructure() { printf 'retained-start:%s\n' "$1" >>"$log"; }
sp_database() { printf 'database-readonly\n' >>"$log"; }
sp_compose() { printf 'native-compose:%s\n' "$*" >>"$log"; }
sp_health_services() { printf 'core-health:%s\n' "$*" >>"$log"; }
sp_switch() { forbidden; }
sp_native_family_boot_recovery() { forbidden; }
dashboard_recovery_fixture() { printf 'dashboard-recover:%s:%s\n' "$WEATHER_RELEASE_LOCK_FD" "$1" >>"$log"; }
docker() { printf 'true|healthy\n'; }
compose() { [[ "$1" == ps ]] && printf 'container\n'; }
sp_system_recover
`}`;
  try {
    const result = runBash(context, body, [log, context.root]);
    assert.equal(result.status, 0, result.stderr);
    const output = await transcript(log);
    assert.match(output, /retained-start:.*2026\.11\.04-3\.env[\s\S]*database-readonly[\s\S]*native-compose:.*up -d --no-deps --no-build --pull never --wait api worker[\s\S]*core-health:.*api worker[\s\S]*dashboard-recover:42:--dashboard-recover-native-unlocked/u);
    assert.doesNotMatch(output, /native-compose:.*\bweb\b|FORBIDDEN:/u);
    // block conflicting core and dashboard journals before starting anything
    await writeFile(join(context.spRoot, "journal.json"), "{}\n", { mode: 0o600 });
    await writeFile(log, "");
    const conflict = runBash(context, body, [log, context.root]);
    assert.notEqual(conflict.status, 0);
    assert.match(await transcript(log), /^die:dashboard recovery requires the committed native core\n$/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

test("wrong schema, source, or preexisting journal fails before side effects", async () => {
  // verify authority failures precede container or stage creation
  for (const failure of ["schema", "source", "journal"]) {
    const context = await fixture();
    const log = join(context.root, `${failure}.log`);
    await mkdir(context.spRoot, { mode: 0o700 });
    if (failure === "journal") await writeFile(join(context.spRoot, "journal.json"), "{}\n", { mode: 0o600 });
    const publication = join(context.root, "publication.json");
    await writeFile(publication, "{}\n", { mode: 0o600 });
    const body = `${guards}\n${String.raw`
failure=$4; publication=$5
sp_environment() { release_env "$1"; }
read_release_state() { if [[ "$1" == *schema-release && "$failure" == schema ]]; then printf wrong; else printf '2026.11.03-3'; fi; printf '\n'; }
sp_source() { [[ "$failure" != source ]] || die 'bad source'; release_env 2026.11.03-3; }
if [[ "$failure" == journal ]]; then sp_stage 2026.11.04-1 "$publication" "$(sp_sha "$publication")"; else sp_system_recover; fi
`}`;
    try {
      const result = runBash(context, body, [log, context.root, failure, publication]);
      assert.notEqual(result.status, 0);
      const output = await transcript(log);
      assert.doesNotMatch(output, /compose:|docker:|mkdir:|FORBIDDEN:/u);
    } finally {
      await rm(context.root, { force: true, recursive: true });
    }
  }
});

test("database verifier uses read-only SQL and adapts only the index checksum", async () => {
  const context = await fixture();
  const log = join(context.root, "database.log");
  const sql = join(context.root, "database.sql");
  const body = String.raw`
log=$2; sql=$3
die() { printf 'die:%s\n' "$*" >&2; exit 70; }
env_value() { printf 'weather\n'; }
compose() { cat >"$sql"; printf 't\n'; }
verify_forecast_product_read_index() { : e637542cb2e742fe8f22f60313a11f00adbc1d140a811ee718524849fcece12a; }
verify_runtime_database_acl() { declare -f verify_forecast_product_read_index >>"$log"; }
before=$(declare -f verify_forecast_product_read_index)
sp_database /fixture.env
after=$(declare -f verify_forecast_product_read_index)
[[ "$before" == "$after" ]] || die 'original verifier changed'
`;
  try {
    const result = runBash(context, body, [log, sql]);
    assert.equal(result.status, 0, result.stderr);
    const query = await readFile(sql, "utf8");
    assert.match(query, /BEGIN READ ONLY;/u);
    assert.match(query, /total=23 AND digest='1cfd6251/u);
    assert.equal((query.match(/adjustment_revision_receipt_check/gu) ?? []).length, 4);
    assert.match(query, /NOT EXISTS[\s\S]*constraint_row\.contype<>'c'[\s\S]*constraint_row\.convalidated/u);
    assert.match(query, /weather_adjustment_revision_receipt_valid_v1\(adjustment_revision_receipt\)/u);
    assert.doesNotMatch(query, /\b(?:ALTER|CREATE|DELETE|DROP|INSERT|TRUNCATE|UPDATE)\b/iu);
    const output = await transcript(log);
    assert.match(output, /7e48acb14710a625cdcbb796bf1bf49ab4e00bf1aeb9bb763ac86410e08663e0/u);
    assert.doesNotMatch(output, /e637542cb2e742fe8f22f60313a11f00adbc1d140a811ee718524849fcece12a/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

// exercise the actual generation-aware composition using retained stage material
test("mixed generations select their own executable and health commands", async () => {
  const context = await fixture();
  const log = join(context.root, "mixed-generation.log");
  const directory = await transactionFiles(context);
  const hash = "0".repeat(63) + "1";
  const server = `ghcr.io/anstosa/weather-server@sha256:${"a".repeat(64)}`;
  const web = `ghcr.io/anstosa/weather-web@sha256:${"b".repeat(64)}`;
  const serverId = `sha256:${"c".repeat(64)}`;
  const webId = `sha256:${"d".repeat(64)}`;
  const target = "2026.11.04-1";
  await writeFile(join(directory, "publication.json"), "{}\n", { mode: 0o600 });
  await writeFile(join(directory, "runtime-generation.json"), JSON.stringify({
    contractVersion: "weather-runtime-generation/v1",
    generation: "rust-v1",
    materialManifestSha256: "e".repeat(64),
    publicationSha256: hash,
    release: target,
    serverImage: server,
    serverImageId: serverId,
    webImage: web,
    webImageId: webId,
  }), { mode: 0o600 });
  await writeFile(join(directory, "stage.json"), JSON.stringify(stageReceipt({
    contractVersion: "weather-schema-preserving-stage/v2",
    publicationSha256: hash,
    runtimeMetadataSha256: hash,
  })), { mode: 0o600 });
  const body = `${guards}\n${String.raw`
fixture_server=$4; fixture_web=$5; fixture_server_id=$6; fixture_web_id=$7
env_value() {
  case "$2" in
    WEATHER_RELEASE) basename "$1" .env ;;
    WEATHER_SERVER_IMAGE) printf '%s\n' "$fixture_server" ;;
    WEATHER_WEB_IMAGE) printf '%s\n' "$fixture_web" ;;
  esac
}
docker() {
  # model the actual image coordinates and record the rendered native override
  if [[ "$1 $2" == 'image inspect' ]]; then
    if [[ "$3 $4" == *org.weather.runtime.generation* ]]; then printf '%s\n' "$generation_marker"; return; fi
    if [[ "$5" == "$fixture_server" ]]; then printf '%s\n' "$fixture_server_id"; else printf '%s\n' "$fixture_web_id"; fi
    return
  fi
  printf 'docker:%s\n' "$*" >>"$log"
  cat "$9" >>"$log"
}
generation_marker=''
sp_compose "$(release_env 2026.11.03-3)" config --quiet
generation_marker=rust-v1
sp_runtime_stage_metadata "$sp_root/2026.11.04-1/stage.json"
sp_compose "$(release_env 2026.11.04-1)" config --quiet
`}`;
  try {
    const result = runBash(context, body, [log, context.root, server, web, serverId, webId]);
    assert.equal(result.status, 0, result.stderr);
    const output = await transcript(log);
    assert.match(output, /compose:config --quiet[\s\S]*docker:compose --project-name weather/u);
    assert.match(output, /"command":\["\/opt\/weather\/bin\/weather-api"\]/u);
    assert.match(output, /"command":\["\/opt\/weather\/bin\/weather-web"\]/u);
    assert.match(output, /"test":\["CMD","\/opt\/weather\/bin\/weather-web-health","web"\]/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

// prove a native publication cannot reach image pulling before completed bootstrap recovery
test("native stage waits for the retained predecessor recovery proof", async () => {
  const context = await fixture();
  const log = join(context.root, "native-stage.log");
  const publication = join(context.root, "publication.json");
  await writeFile(publication, JSON.stringify({
    contractVersion: "weather-schema-preserving-publication/v3",
    transitionSha256: "a".repeat(64),
    sourceRelease: "2026.11.03-3",
  }), { mode: 0o600 });
  const body = `${guards}\n${String.raw`
sp_bundle="$root/$(printf '%064d' 1)"
sp_source() { release_env 2026.11.03-3; }
sp_health() { printf 'health\n' >>"$log"; }
sp_database() { printf 'database\n' >>"$log"; }
sp_installation_receipt() { printf '%s/installation.json\n' "$root"; }
sp_field() {
  case "$2" in
    operatorSha256|validatorSha256) printf '%064d\n' 1 ;;
    *) command node "$sp_module" field "$1" "$2" ;;
  esac
}
sp_stage 2026.11.04-1 "$4" "$(sp_sha "$4")"
`}`;
  try {
    const result = runBash(context, body, [log, context.root, publication]);
    assert.notEqual(result.status, 0);
    const output = await transcript(log);
    assert.match(output, /native-bootstrap-a{64}\/proof\.json/u);
    assert.doesNotMatch(output, /mkdir:|docker:pull|snapshot:|compose:|FORBIDDEN:/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

// retain exact publication/image coordinates when staging native runtime metadata
test("native stage writes create-once runtime generation metadata", async () => {
  const context = await fixture();
  const directory = join(context.spRoot, "2026.11.04-1");
  const publication = join(directory, "publication.json");
  await mkdir(directory, { recursive: true, mode: 0o700 });
  const fields = {
    targetRelease: "2026.11.04-1",
    materialManifestSha256: "e".repeat(64),
    serverImage: `ghcr.io/anstosa/weather-server@sha256:${"a".repeat(64)}`,
    serverImageId: `sha256:${"b".repeat(64)}`,
    webImage: `ghcr.io/anstosa/weather-web@sha256:${"c".repeat(64)}`,
    webImageId: `sha256:${"d".repeat(64)}`,
  };
  const bytes = JSON.stringify(fields);
  await writeFile(publication, bytes, { mode: 0o600 });
  try {
    const result = runBash(context, 'sp_native_runtime_metadata "$2" "$3"', [publication, directory]);
    assert.equal(result.status, 0, result.stderr);
    const metadataPath = join(directory, "runtime-generation.json");
    const metadata = JSON.parse(await readFile(metadataPath, "utf8"));
    assert.deepEqual(metadata, {
      contractVersion: "weather-runtime-generation/v1",
      generation: "rust-v1",
      materialManifestSha256: fields.materialManifestSha256,
      publicationSha256: createHash("sha256").update(bytes).digest("hex"),
      release: fields.targetRelease,
      serverImage: fields.serverImage,
      serverImageId: fields.serverImageId,
      webImage: fields.webImage,
      webImageId: fields.webImageId,
    });
    const repeated = runBash(context, 'sp_native_runtime_metadata "$2" "$3"', [publication, directory]);
    assert.notEqual(repeated.status, 0);
    assert.deepEqual(JSON.parse(await readFile(metadataPath, "utf8")), metadata);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});

// exercise paired preparation and its measured capacity-before-stage ordering
test("native family stages measure the complete pair before either stage", async () => {
  const context = await fixture();
  const log = join(context.root, "family-pair.log");
  await mkdir(context.spRoot, { mode: 0o700 });
  const target = join(context.root, "target.json");
  const compensation = join(context.root, "compensation.json");
  const action = "a".repeat(64);
  const document = {
    contractVersion: "weather-schema-preserving-family-publication/v1",
    sourceRelease: "2026.11.03-3",
    sourceCommit: "b".repeat(40),
    sourcePublicationSha256: "c".repeat(64),
    family: "rain",
    familyActionSha256: action,
    serverImage: "fixture-server",
    webImage: "fixture-web",
  };
  await writeFile(target, JSON.stringify({ ...document, targetRelease: "2026.11.04-1", pairedRelease: "2026.11.04-2", familyRole: "target" }) + "\n", { mode: 0o600 });
  await writeFile(compensation, JSON.stringify({ ...document, targetRelease: "2026.11.04-2", pairedRelease: "2026.11.04-1", familyRole: "compensation" }) + "\n", { mode: 0o600 });
  const body = `${guards}\n${String.raw`
target=$4; compensation=$5
sp_source() { release_env 2026.11.03-3; }
sp_native_family_stage_admission() { printf 'admission:%s\n' "$1" >>"$log"; }
sp_field() { command node "$sp_module" field "$1" "$2"; }
ensure_adjustment_family_private_state_root() { mkdir -p -m 700 "$1"; }
sp_native_family_measure_capacity() { printf 'capacity-pair:%s\n' "$*" >>"$log"; printf '{"state":"capacity_ready"}\n'; }
sp_stage() { printf 'stage:%s:%s\n' "$1" "$4" >>"$log"; }
sp_native_family_pair() { printf 'paired:%s:%s\n' "$1" "$2" >>"$log"; }
sp_stage_family_pair "$target" "$(sp_sha "$target")" "$compensation" "$(sp_sha "$compensation")"
`}`;
  try {
    const result = runBash(context, body, [log, context.root, target, compensation]);
    assert.equal(result.status, 0, result.stderr);
    const events = await transcript(log);
    assert.match(events, /capacity-pair:.*\nstage:2026\.11\.04-1:family-pair\nstage:2026\.11\.04-2:family-pair\npaired:2026\.11\.04-1:2026\.11\.04-2/u);
  } finally {
    await rm(context.root, { force: true, recursive: true });
  }
});
