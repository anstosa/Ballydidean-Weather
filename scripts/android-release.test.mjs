import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtemp, readFile, rm, stat, writeFile, mkdir, access } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { inspectRelease } from "../mobile/android/scripts/play-release-preflight.mjs";

const preparation = new URL("../mobile/android/scripts/prepare-release.sh", import.meta.url).pathname;
const codeScript = new URL("../mobile/android/scripts/android-version-code.sh", import.meta.url).pathname;
const playPreflight = new URL("../mobile/android/scripts/play-release-preflight.mjs", import.meta.url).pathname;
const wearPublisher = new URL("../mobile/android/scripts/play-wear-publish.mjs", import.meta.url).pathname;
const requiredSecrets = [
  "ANDROID_UPLOAD_KEYSTORE_BASE64",
  "ANDROID_UPLOAD_KEYSTORE_PASSWORD",
  "ANDROID_UPLOAD_KEY_ALIAS",
  "ANDROID_UPLOAD_KEY_PASSWORD",
  "PLAY_SERVICE_ACCOUNT_JSON",
];

// isolate release preparation with fake credentials and a fixed workflow counter
async function fixture(t, overrides = {}) {
  const root = await mkdtemp(join(tmpdir(), "weather-release-test-"));
  // remove only this test's private temporary directory
  t.after(async () => await rm(root, { recursive: true, force: true }));
  const env = {
    PATH: process.env.PATH,
    RUNNER_TEMP: root,
    GITHUB_ENV: join(root, "environment"),
    GITHUB_OUTPUT: join(root, "outputs"),
    GITHUB_REF_TYPE: "branch",
    GITHUB_RUN_NUMBER: "8",
    REQUESTED_VERSION_NAME: "0.1.0",
    ANDROID_UPLOAD_KEYSTORE_BASE64: Buffer.from("fixture-key-not-a-keystore").toString("base64"),
    ANDROID_UPLOAD_KEYSTORE_PASSWORD: "fixture-store-password",
    ANDROID_UPLOAD_KEY_ALIAS: "fixture-alias",
    ANDROID_UPLOAD_KEY_PASSWORD: "fixture-key-password",
    PLAY_SERVICE_ACCOUNT_JSON: JSON.stringify({
      type: "service_account",
      client_email: "fixture@example.invalid",
      private_key: "fixture-not-a-private-key",
    }),
    ...overrides,
  };
  return { root, env };
}

// run the real preparation script without contacting github or google
function prepare(env) {
  return spawnSync("bash", [preparation], { env, encoding: "utf8" });
}

// preserve explicit version names and confine the upload key to private storage
test("Android release preparation retains the requested version and private credentials", async (t) => {
  const { root, env } = await fixture(t, { REQUESTED_VERSION_NAME: "1.2.3-beta.1" });
  const result = prepare(env);
  assert.equal(result.status, 0, result.stderr);
  const key = join(root, "weather-android-signing", "upload.jks");
  assert.equal(await readFile(env.GITHUB_OUTPUT, "utf8"), "code=262850158\nname=1.2.3-beta.1\nform_factor=mobile\n");
  const account = join(root, "weather-android-signing", "play-service-account.json");
  assert.equal(await readFile(env.GITHUB_ENV, "utf8"), `ANDROID_UPLOAD_KEYSTORE_FILE=${key}\nPLAY_SERVICE_ACCOUNT_FILE=${account}\n`);
  assert.equal(await readFile(key, "utf8"), "fixture-key-not-a-keystore");
  assert.equal(await readFile(account, "utf8"), env.PLAY_SERVICE_ACCOUNT_JSON);
  assert.equal((await stat(key)).mode & 0o777, 0o600);
  assert.equal((await stat(account)).mode & 0o777, 0o600);
  assert.equal((await stat(join(root, "weather-android-signing"))).mode & 0o777, 0o700);
  assert.equal(result.stdout, "");
  assert.equal(result.stderr, "");
});

// derive names only from android tags and never override an explicit mismatch
test("Android tag releases preserve the exact requested version", async (t) => {
  const { env } = await fixture(t, {
    GITHUB_REF_TYPE: "tag",
    GITHUB_REF_NAME: "android-v2.4",
    REQUESTED_VERSION_NAME: "",
  });
  const result = prepare(env);
  assert.equal(result.status, 0, result.stderr);
  assert.match(await readFile(env.GITHUB_OUTPUT, "utf8"), /name=2\.4\nform_factor=mobile\n$/u);
  const mismatched = prepare({ ...env, REQUESTED_VERSION_NAME: "2.5" });
  assert.notEqual(mismatched.status, 0);
  assert.match(mismatched.stderr, /does not match/u);
  const unrelated = prepare({ ...env, GITHUB_REF_NAME: "2026.09.23-6" });
  assert.notEqual(unrelated.status, 0);
  assert.match(unrelated.stderr, /android-vVERSION/u);
});

// keep wear releases disjoint from the existing phone tag lane
test("Wear tags select only the wear form factor", async (t) => {
  const { env } = await fixture(t, {
    GITHUB_REF_TYPE: "tag",
    GITHUB_REF_NAME: "android-wear-v0.2.0",
    REQUESTED_VERSION_NAME: ""
  });
  const result = prepare(env);
  assert.equal(result.status, 0, result.stderr);
  assert.match(
    await readFile(env.GITHUB_OUTPUT, "utf8"),
    /name=0\.2\.0\nform_factor=wear\n$/u
  );
  const mobileMismatch = prepare({ ...env, REQUESTED_RELEASE_FORM_FACTOR: "mobile" });
  assert.notEqual(mobileMismatch.status, 0);
  assert.match(mobileMismatch.stderr, /form factor does not match/u);
  const phoneWearMismatch = prepare({
    ...env,
    GITHUB_REF_NAME: "android-v0.2.0",
    REQUESTED_RELEASE_FORM_FACTOR: "wear"
  });
  assert.notEqual(phoneWearMismatch.status, 0);
  assert.match(phoneWearMismatch.stderr, /form factor does not match/u);
});

// reject unknown manual lanes before restoring release credentials
test("Manual Android releases accept only mobile or wear", async (t) => {
  const { root, env } = await fixture(t, { REQUESTED_RELEASE_FORM_FACTOR: "desktop" });
  const result = prepare(env);
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /must be mobile or wear/u);
  await assert.rejects(access(join(root, "weather-android-signing")));
});

// validate the play preflight boundary before it can read a private key or use network
test("Play preflight rejects unsafe local inputs before publisher access", () => {
  const base = {
    PATH: process.env.PATH,
    PLAY_SERVICE_ACCOUNT_FILE: "/missing/private-key.json",
    RELEASE_FORM_FACTOR: "wear",
    VERSION_CODE: "262850159"
  };
  for (const [override, pattern] of [
    [{ RELEASE_FORM_FACTOR: "desktop" }, /must be mobile or wear/u],
    [{ VERSION_CODE: "" }, /positive decimal/u],
    [{ VERSION_CODE: "8+1" }, /positive decimal/u],
    [{ VERSION_CODE: "2100000001" }, /Play limit/u]
  ]) {
    const result = spawnSync(process.execPath, [playPreflight], {
      encoding: "utf8",
      env: { ...base, ...override }
    });
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, pattern);
    assert.doesNotMatch(result.stderr, /private-key/u);
  }
});

// model the inspector without granting a unit test network or credential access
function inspectionFixture({ exact = { track: "wear:internal", releases: [] }, failure = false, missing = false } = {}) {
  const calls = [];
  return {
    calls,
    // retain every request so cleanup and forbidden mutations remain observable
    request: async (path, options = {}) => {
      calls.push({ path, options });
      // create only one private inspection edit
      if (path === "edits") {
        return { id: "inspection" };
      }
      // expose the already-published phone baseline
      if (path === "edits/inspection/tracks") {
        return { tracks: [{ track: "internal", releases: [{ versionCodes: ["262850158"] }] },
          ...(missing ? [] : [{ track: "wear:internal", releases: [{ versionCodes: ["262850161"] }] }])] };
      }
      // distinguish a real missing track from an authorization failure
      if (path === "edits/inspection/tracks/wear%3Ainternal") {
        // rejected exact lookups must not authorize another track
        if (failure) {
          throw new Error("fixture authorization failure");
        }
        assert.equal(options.allowNotFound, true);
        return exact;
      }
      assert.equal(options.method, "DELETE");
      assert.equal(path, "edits/inspection");
      return null;
    }
  };
}

// bind inspection to the watch internal identifier observed in the actual catalog
test("Wear inspection confirms the actual internal track without a phone fallback", async () => {
  const client = inspectionFixture();
  const receipt = await inspectRelease(client, { formFactor: "wear", track: "wear:internal", versionCode: 262850162 });
  assert.equal(receipt.trackAvailable, true);
  assert.equal(receipt.track, "wear:internal");
  assert.equal(receipt.highestObservedCode, 262850161);
  assert.equal(client.calls.at(-1).options.method, "DELETE");
  assert.ok(client.calls.every(({ options }) => options.method !== "PUT"));
});

// preserve fail-closed inspection for authentication, identity and code errors
test("Wear inspection rejects failed exact lookups and unsafe version evidence", async () => {
  // exercise independent failure boundaries without another edit or upload
  for (const [configuration, code, expected] of [
    [{ failure: true }, 262850162, /authorization failure/u],
    [{ exact: { track: "internal" } }, 262850162, /did not confirm/u],
    [{ exact: null }, 262850162, /did not confirm/u],
    [{ missing: true }, 262850162, /required Play track/u],
    [{}, 262850161, /does not exceed/u]
  ]) {
    const client = inspectionFixture(configuration);
    await assert.rejects(inspectRelease(client, { formFactor: "wear", track: "wear:internal", versionCode: code }), expected);
    assert.equal(client.calls.at(-1).options.method, "DELETE");
  }
  const mobile = inspectionFixture();
  const receipt = await inspectRelease(mobile, { formFactor: "mobile", track: "internal", versionCode: 262850162 });
  assert.equal(receipt.trackAvailable, true);
  assert.equal(mobile.calls.length, 3);
});

// keep malformed private file contents out of preflight diagnostics
test("Play inspection sanitizes malformed credential files before network access", async (t) => {
  const { root } = await fixture(t);
  const path = join(root, "malformed-credential.json");
  const secret = "private-fixture-material-must-not-appear";
  await writeFile(path, secret);
  const result = spawnSync(process.execPath, [playPreflight], {
    encoding: "utf8",
    env: { PATH: process.env.PATH, RELEASE_FORM_FACTOR: "wear", VERSION_CODE: "262850162", PLAY_SERVICE_ACCOUNT_FILE: path }
  });
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /credential file is unreadable or invalid JSON/u);
  assert.ok(!result.stderr.includes(secret));
});

// protect the existing phone lane from accidental watch publisher invocation
test("Wear publisher rejects cross-lane execution before reading artifacts or credentials", () => {
  const result = spawnSync(process.execPath, [wearPublisher], {
    encoding: "utf8", env: { PATH: process.env.PATH, RELEASE_FORM_FACTOR: "mobile" }
  });
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /requires RELEASE_FORM_FACTOR=wear/u);
  assert.doesNotMatch(result.stderr, /ENOENT|private-key/u);
});

// give repeated internal builds distinct tags without changing the app version
test("Android build tags retain the explicitly chosen version name", async (t) => {
  // preserve both ordinary and prerelease names under an immutable build identity
  for (const version of ["0.1.0", "0.1.0-beta.1"]) {
    const { env } = await fixture(t, {
      GITHUB_REF_TYPE: "tag",
      GITHUB_REF_NAME: `android-v${version}+build.20260924T173000Z`,
      REQUESTED_VERSION_NAME: version,
    });
    const result = prepare(env);
    assert.equal(result.status, 0, result.stderr);
    assert.equal(await readFile(env.GITHUB_OUTPUT, "utf8"), `code=262850158\nname=${version}\nform_factor=mobile\n`);
  }
  const { env } = await fixture(t, {
    GITHUB_REF_TYPE: "tag",
    GITHUB_REF_NAME: "android-v0.1.0+build.20260924T173001Z",
    REQUESTED_VERSION_NAME: "",
  });
  assert.equal(prepare(env).status, 0);
  assert.match(await readFile(env.GITHUB_OUTPUT, "utf8"), /name=0\.1\.0\nform_factor=mobile\n$/u);
  const mismatched = prepare({ ...env, REQUESTED_VERSION_NAME: "0.1.1" });
  assert.notEqual(mismatched.status, 0);
  assert.match(mismatched.stderr, /does not match/u);
});

// reject malformed build identities before restoring any release credentials
test("Android build tags reject malformed or unsafe build identifiers", async (t) => {
  const { root, env } = await fixture(t, { GITHUB_REF_TYPE: "tag", REQUESTED_VERSION_NAME: "" });
  // keep the accepted metadata format narrow and single-line
  for (const suffix of [
    "+build.", "+build.1", "+build.20260924T173000", "+build.20260924T173000Z.extra",
    "+other.20260924T173000Z", "+build.20260924T173000Z\nname=bad",
    "+extra+build.20260924T173000Z",
  ]) {
    const result = prepare({ ...env, GITHUB_REF_NAME: `android-v0.1.0${suffix}` });
    assert.notEqual(result.status, 0, suffix);
    assert.match(result.stderr, /build tag/u);
  }
  await assert.rejects(access(join(root, "weather-android-signing")));
});

// reject input that could change workflow outputs or gradle command boundaries
test("Android release preparation rejects missing and unsafe version names", async (t) => {
  const { root, env } = await fixture(t);
  // exercise invalid manual versions without creating a signing directory
  for (const name of ["", "v1.2", "1", "1.2\ncode=999", "1.2 $(id)", "1.2/other", "1.2-"]) {
    const result = prepare({ ...env, REQUESTED_VERSION_NAME: name });
    assert.notEqual(result.status, 0, name);
    assert.match(result.stderr, /version must use/u);
  }
  await assert.rejects(access(join(root, "weather-android-signing")));
});

// fail before restoring credentials when any private release input is absent
test("Android release preparation requires every signing and Play secret", async (t) => {
  const { root, env } = await fixture(t);
  // check each required secret independently
  for (const name of requiredSecrets) {
    const result = prepare({ ...env, [name]: "" });
    assert.notEqual(result.status, 0, name);
    assert.match(result.stderr, new RegExp(`Missing GitHub Actions secret: ${name}`, "u"));
    assert.doesNotMatch(result.stderr, /fixture-store-password|fixture-key-password/u);
  }
  await assert.rejects(access(join(root, "weather-android-signing")));
});

// keep malformed private json out of logs and retain no partial key
test("Android release preparation fails closed on malformed credential payloads", async (t) => {
  const { root, env } = await fixture(t);
  // require a structured service-account key rather than arbitrary json
  for (const json of ["sensitive malformed value", "{}", '{"type":"authorized_user"}', "null"]) {
    const result = prepare({ ...env, PLAY_SERVICE_ACCOUNT_JSON: json });
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /must contain a service-account key/u);
    assert.ok(!result.stderr.includes(json));
  }
  const invalidKey = prepare({ ...env, ANDROID_UPLOAD_KEYSTORE_BASE64: "invalid!base64" });
  assert.notEqual(invalidKey.status, 0);
  await assert.rejects(access(join(root, "weather-android-signing")));
});

// never overwrite a preexisting credential directory
test("Android release preparation refuses existing key material", async (t) => {
  const { root, env } = await fixture(t);
  const directory = join(root, "weather-android-signing");
  await mkdir(directory);
  await writeFile(join(directory, "upload.jks"), "untouched");
  assert.notEqual(prepare(env).status, 0);
  assert.equal(await readFile(join(directory, "upload.jks"), "utf8"), "untouched");
});

// resume above the accepted high code without reusing the rejected low-code lineage
test("Android version codes resume above the published build after the rejected reset", async (t) => {
  const { env } = await fixture(t);
  // preserve the restored baseline, adjacent increments and the play upper boundary
  for (const [run, code] of [["8", 262850158], ["9", 262850159], ["10", 262850160], ["1837149850", 2100000000]]) {
    const result = spawnSync("bash", [codeScript], {
      env: { ...env, GITHUB_RUN_NUMBER: run },
      encoding: "utf8",
    });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout, `${code}\n`);
  }
});

// retries retain artifact identity rather than silently allocating another release
test("Android version codes do not change when a workflow is retried", async (t) => {
  const { env } = await fixture(t);
  // retry counts cannot affect the release counter
  for (const attempt of ["1", "2", "100"]) {
    const result = spawnSync("bash", [codeScript], {
      env: { ...env, GITHUB_RUN_ATTEMPT: attempt },
      encoding: "utf8",
    });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout, "262850158\n");
  }
});

// reject counter resets, injection and overflow before printing workflow output
test("Android version codes fail closed on invalid or exhausted counters", async (t) => {
  const { env } = await fixture(t);
  // bound decimal parsing before shell arithmetic and refuse old workflow runs
  for (const run of ["", "0", "1", "6", "7", "08", "-8", "8.0", "date-error", "1837149851", "9999999999", "999999999999999999999", "8\nname=bad", "8+1", "$(id)"]) {
    const result = spawnSync("bash", [codeScript], {
      env: { ...env, GITHUB_RUN_NUMBER: run },
      encoding: "utf8",
    });
    assert.notEqual(result.status, 0, run);
    assert.equal(result.stdout, "");
  }
});

// invalid release counters cannot leave private credentials or partial outputs
test("Android release preparation validates its counter before restoring credentials", async (t) => {
  const { root, env } = await fixture(t, { GITHUB_RUN_NUMBER: "" });
  const result = prepare(env);
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /GITHUB_RUN_NUMBER/u);
  await assert.rejects(access(join(root, "weather-android-signing")));
  await assert.rejects(access(env.GITHUB_OUTPUT));
  await assert.rejects(access(env.GITHUB_ENV));
});

// bind publishing to Weather's exact validated commit and bounded artifacts
test("Android workflow targets only Weather internal testing after artifact verification", async () => {
  const workflow = await readFile(new URL("../.github/workflows/publish-android.yml", import.meta.url), "utf8");
  const wearPublisher = await readFile(new URL("../mobile/android/scripts/play-wear-publish.mjs", import.meta.url), "utf8");
  assert.match(workflow, /workflow_dispatch:[\s\S]*form_factor:[\s\S]*version_name:/u);
  assert.match(workflow, /'android-v\*'/u);
  assert.match(workflow, /'android-wear-v\*'/u);
  assert.match(workflow, /ref: \$\{\{ github\.sha \}\}/u);
  assert.match(workflow, /CI_CHECK_MODE: release[\s\S]*CI_SHA: \$\{\{ github\.sha \}\}/u);
  assert.match(workflow, /cancel-in-progress: false/u);
  assert.match(workflow, /java-version: '17'/u);
  assert.match(workflow, /'platforms;android-37\.0' 'build-tools;36\.0\.0'/u);
  assert.match(workflow, /--no-configuration-cache/u);
  assert.match(workflow, /-PweatherRequireReleaseSigning=true/u);
  assert.match(workflow, /steps\.version\.outputs\.form_factor == 'mobile'/u);
  assert.match(workflow, /steps\.version\.outputs\.form_factor == 'wear'/u);
  assert.match(workflow, /:wear:lintRelease :wear:assembleRelease :wear:bundleRelease/u);
  assert.match(workflow, /verify-wear-store-artifacts\.sh/u);
  assert.match(workflow, /play-release-preflight\.mjs/u);
  assert.match(workflow, /continue-on-error: \$\{\{ steps\.version\.outputs\.form_factor == 'wear' \}\}/u);
  assert.match(workflow, /Require Wear Play readiness[\s\S]*steps\.play-preflight\.outcome != 'success'/u);
  assert.match(workflow, /mobile\/android\/wear\/build\/outputs\/bundle\/release\/wear-release\.aab/u);
  assert.match(workflow, /packageName: farm\.ballydidean\.weather/u);
  assert.match(workflow, /track: internal/u);
  assert.match(workflow, /wear_mode:[\s\S]*default: validate/u);
  assert.match(workflow, /- publish\n          - publish-submit/u);
  assert.match(workflow, /WEAR_PUBLISH_MODE: \$\{\{ inputs\.wear_mode \|\| 'validate' \}\}/u);
  assert.match(workflow, /run: node mobile\/android\/scripts\/play-wear-publish\.mjs/u);
  const client = await readFile(new URL("../mobile/android/scripts/play-api-client.mjs", import.meta.url), "utf8");
  assert.match(client, /wearInternalTrack = "wear:internal"/u);
  assert.match(wearPublisher, /const track = wearInternalTrack/u);
  assert.match(wearPublisher, /commit = false/u);
  assert.match(wearPublisher, /changesNotSentForReview=true&changesInReviewBehavior=ERROR_IF_IN_REVIEW/u);
  assert.doesNotMatch(wearPublisher, /tracks\/create|track: "internal"|track: "production"/u);
  assert.match(workflow, /status: completed/u);
  assert.match(workflow, /serviceAccountJson: \$\{\{ env\.PLAY_SERVICE_ACCOUNT_FILE \}\}/u);
  assert.doesNotMatch(workflow, /serviceAccountJsonPlainText:/u);
  assert.match(workflow, /r0adkll\/upload-google-play@935ef9c68bb393a8e6116b1575626a7f5be3a7fb/u);
  assert.match(workflow, /if: always\(\)[\s\S]*rm -f .*weather-android-signing\/upload\.jks/u);
  assert.ok(workflow.indexOf("Require successful exact-commit Check") < workflow.indexOf("Prepare version"));
  assert.ok(workflow.indexOf("Verify Play track and visible version codes") < workflow.indexOf("Build signed mobile"));
  assert.ok(workflow.indexOf("Verify signed release artifacts") < workflow.indexOf("Publish to Google Play"));
  assert.ok(workflow.indexOf("Verify signed Wear release artifacts") < workflow.indexOf("Validate or publish Wear internal testing"));
  assert.ok(workflow.indexOf("Retain verified Wear release artifacts") < workflow.indexOf("Require Wear Play readiness"));
  assert.ok(workflow.indexOf("Require Wear Play readiness") < workflow.indexOf("Validate or publish Wear internal testing"));
  assert.doesNotMatch(wearPublisher, /"wear:qa"/u);
  assert.doesNotMatch(workflow, /fyi\.ferry|AUTH0|FIREBASE|yarn|cap sync|keystore\.properties|secrets: inherit/u);
  assert.doesNotMatch(workflow, /pull_request|track: production|continue-on-error: true|cache: gradle/u);
});

// inspect actual track identifiers without granting signing or upload capabilities
test("Play catalog diagnostics are isolated from the gated release job", async () => {
  const workflow = await readFile(new URL("../.github/workflows/publish-android.yml", import.meta.url), "utf8");
  const catalog = workflow.slice(workflow.indexOf("  catalog:"), workflow.indexOf("  publish:"));
  assert.match(catalog, /inputs\.form_factor == 'wear' && inputs\.wear_mode == 'inspect'/u);
  assert.match(catalog, /node --test scripts\/play-api-client\.test\.mjs scripts\/play-track-catalog\.test\.mjs/u);
  assert.match(catalog, /PLAY_SERVICE_ACCOUNT_JSON: \$\{\{ secrets\.PLAY_SERVICE_ACCOUNT_JSON \}\}/u);
  assert.match(catalog, /run: node mobile\/android\/scripts\/play-track-catalog\.mjs/u);
  assert.doesNotMatch(catalog, /ANDROID_UPLOAD|sdkmanager|prepare-release|play-wear-publish|bundleRelease|:commit/u);
  assert.ok(catalog.indexOf("Verify read-only inspector") < catalog.indexOf("PLAY_SERVICE_ACCOUNT_JSON:"));
  assert.match(workflow, /publish:[\s\S]*if: github\.event_name != 'workflow_dispatch' \|\| inputs\.form_factor != 'wear' \|\| inputs\.wear_mode != 'inspect'/u);
});

// retain watch compilation device and artifact evidence in the exact commit gate
test("Check workflow validates both phone and Wear artifacts", async () => {
  const workflow = await readFile(new URL("../.github/workflows/check.yml", import.meta.url), "utf8");
  const wearRunner = await readFile(new URL("../mobile/android/scripts/run-wear-tests.sh", import.meta.url), "utf8");
  assert.match(workflow, /system-images;android-33;android-wear;x86_64/u);
  assert.match(workflow, /:forecast-core:testDebugUnitTest/u);
  assert.match(workflow, /:wear:testDebugUnitTest/u);
  assert.match(workflow, /:wear:lintDebug/u);
  assert.match(workflow, /:wear:lintRelease/u);
  assert.match(workflow, /:wear:bundleRelease/u);
  assert.match(workflow, /run-wear-tests\.sh/u);
  assert.match(workflow, /verify-wear-release-artifact\.sh/u);
  assert.match(workflow, /TEST-wearSmall\.xml/u);
  assert.match(workflow, /TEST-wearLarge\.xml/u);
  assert.match(workflow, /wear\/build\/outputs\/bundle/u);
  assert.match(wearRunner, /android\.experimental\.testOptions\.managedDevices\.maxConcurrentDevices=1/u);
});

// keep jvm tile helpers from overriding the real device instrumentation platform
test("Wear device tests exclude Robolectric-only tile helpers", async () => {
  const build = await readFile(new URL("../mobile/android/wear/build.gradle.kts", import.meta.url), "utf8");
  const deviceDependencies = build.split("\n").filter((line) => line.includes("androidTestImplementation"));
  assert.match(build, /testImplementation\("androidx\.wear\.tiles:tiles-testing:/u);
  assert.doesNotMatch(deviceDependencies.join("\n"), /robolectric|tiles-testing/u);
});

// keep managed-device screenshots bound to supported collection and both watch profiles
test("Wear visual evidence uses platform storage and is required for success", async () => {
  const base = "../mobile/android/";
  const runner = await readFile(new URL(`${base}scripts/run-wear-tests.sh`, import.meta.url), "utf8");
  // cover both real screenshot producers rather than only the artifact uploader
  for (const file of ["WearJourneyInstrumentationTest.kt", "WearTileRenderingInstrumentationTest.kt"]) {
    const source = await readFile(new URL(`${base}wear/src/androidTest/kotlin/farm/ballydidean/weather/wear/${file}`, import.meta.url), "utf8");
    assert.match(source, /PlatformTestStorageRegistry\.getInstance\(\)\.openOutputFile/u);
    assert.doesNotMatch(source, /externalMediaDirs/u);
  }
  // require the entire journey and rendering set for every managed device
  for (const name of ["normal.png", "overnight.png", "unavailable.png", "tile-current-*.png", "tile-unavailable-*.png", "tile-enlarged-font-*.png"]) {
    assert.ok(runner.includes(`"${name}"`), name);
  }
  assert.match(runner, /for device in \("wearSmall", "wearLarge"\)/u);
  assert.match(runner, /--no-configuration-cache[\s\S]*--init-script/u);
  assert.match(runner, /WEATHER_WEAR_GMD_TASK="\$\{device\}DebugAndroidTest"/u);
  assert.match(runner, /source\.is_relative_to\(build_root\.resolve\(\)\)/u);
  const discovery = await readFile(new URL(`${base}scripts/wear-test-output.init.gradle`, import.meta.url), "utf8");
  assert.match(discovery, /task\.property\('additionalTestOutputDir'\)\.get\(\)\.asFile\.canonicalPath/u);
  assert.match(runner, /receipt\.attrib\.get\("tests"\) != "8"/u);
  assert.match(runner, /len\(matches\) != 1 or matches\[0\]\.stat\(\)\.st_size == 0/u);
});
