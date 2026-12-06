import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { verifyPromotionSource } from "../mobile/android/scripts/play-wear-promotion-source.mjs";

// create a public github evidence fixture without private credentials
function fixture() {
  const repository = "anstosa/Ballydidean-Weather";
  return {
    repository, repositoryId: "123", versionCode: "262850168", versionName: "0.2.0",
    run: {
      path: ".github/workflows/publish-android.yml", status: "completed", conclusion: "success",
      event: "workflow_dispatch", head_branch: "main", head_sha: "a".repeat(40),
      repository: { id: 123, full_name: repository }, head_repository: { id: 123, full_name: repository }
    },
    artifacts: { total_count: 1, artifacts: [{
      id: 42, name: "ballydidean-weather-wear-0.2.0-262850168", expired: false,
      size_in_bytes: 1000, digest: `sha256:${"b".repeat(64)}`
    }] }
  };
}

// require the same trusted source and retained artifact identity
test("Wear promotion source binds the exact main release artifact", () => {
  assert.deepEqual(verifyPromotionSource(fixture()), {
    sourceSha: "a".repeat(40), artifactId: 42, artifactDigest: `sha256:${"b".repeat(64)}`
  });
});

// reject all source run failures before granting play mutation authority
test("Wear promotion rejects untrusted and unsuccessful release runs", () => {
  // vary every trusted run field independently
  for (const patch of [
    { path: ".github/workflows/other.yml" }, { status: "in_progress" }, { conclusion: "failure" },
    { event: "pull_request" }, { head_branch: "feature" }, { head_sha: "main" },
    { repository: { id: 999, full_name: "anstosa/Ballydidean-Weather" } },
    { head_repository: { id: 123, full_name: "someone/fork" } }
  ]) {
    const input = fixture();
    Object.assign(input.run, patch);
    assert.throws(() => verifyPromotionSource(input), /successful Weather main/u);
  }
});

// reject missing wrong expired and ambiguous retained wear artifacts
test("Wear promotion rejects incomplete or mismatched artifact inventories", () => {
  // vary each artifact integrity field independently
  for (const patch of [
    { name: "ballydidean-weather-android-0.2.0-262850168" }, { expired: true },
    { digest: null }, { id: 0 }, { size_in_bytes: 0 }
  ]) {
    const input = fixture();
    Object.assign(input.artifacts.artifacts[0], patch);
    assert.throws(() => verifyPromotionSource(input), /exact retained Wear/u);
  }
  const incomplete = fixture();
  incomplete.artifacts.total_count = 2;
  assert.throws(() => verifyPromotionSource(incomplete), /incomplete/u);
  const duplicate = fixture();
  duplicate.artifacts.artifacts.push(duplicate.artifacts.artifacts[0]);
  duplicate.artifacts.total_count = 2;
  assert.throws(() => verifyPromotionSource(duplicate), /exact retained Wear/u);
});

// reject injected or out-of-range dispatch versions
test("Wear promotion rejects malformed release identity", () => {
  // bound both numeric and human-readable versions
  for (const patch of [
    { versionCode: "0" }, { versionCode: "2100000001" }, { versionCode: "1\nsource_sha=bad" },
    { versionName: "0.2.0\nnext=bad" }, { versionName: "" }
  ]) {
    assert.throws(() => verifyPromotionSource({ ...fixture(), ...patch }), /explicit bounded/u);
  }
});

// keep promotion manually confirmed serialized tested and exact-commit gated
test("Wear production workflow preserves release authorization and isolation", async () => {
  const workflow = await readFile(new URL("../.github/workflows/promote-wear.yml", import.meta.url), "utf8");
  assert.match(workflow, /workflow_dispatch:/u);
  assert.match(workflow, /console_confirmed:[\s\S]*default: false/u);
  assert.match(workflow, /if: github\.ref == 'refs\/heads\/main' && inputs\.console_confirmed/u);
  assert.match(workflow, /group: android-internal-release\n  cancel-in-progress: false/u);
  assert.equal((workflow.match(/run: node scripts\/await-check\.mjs/gu) ?? []).length, 2);
  assert.match(workflow, /CI_SHA: \$\{\{ github\.sha \}\}/u);
  assert.match(workflow, /CI_SHA: \$\{\{ steps\.source\.outputs\.source_sha \}\}/u);
  assert.match(workflow, /PLAY_CONSOLE_CONFIRMED: \$\{\{ inputs\.console_confirmed \}\}/u);
  assert.match(workflow, /node --test scripts\/play-api-client\.test\.mjs scripts\/play-wear-promotion-source\.test\.mjs scripts\/play-wear-promote\.test\.mjs/u);
  assert.ok(workflow.indexOf("Verify retained Wear build provenance") < workflow.indexOf("PLAY_SERVICE_ACCOUNT_JSON:"));
  assert.ok(workflow.indexOf("Require successful exact source commit Check") < workflow.indexOf("PLAY_SERVICE_ACCOUNT_JSON:"));
  assert.doesNotMatch(workflow, /ANDROID_UPLOAD|continue-on-error|pull_request|bundleRelease|:commit/u);
});
