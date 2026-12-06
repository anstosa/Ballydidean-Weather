import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmod, mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

const verifier = new URL(
  "../mobile/android/scripts/verify-wear-release-artifact.sh",
  import.meta.url
).pathname;
const endpoint = "https://weather.ballydidean.farm/api/v3/sites/ballydidean/widget-forecast";
const cleanManifest = `<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
  <uses-permission android:name="android.permission.INTERNET" />
  <uses-feature android:name="android.hardware.type.watch" android:required="true" />
  <application android:usesCleartextTraffic="false">
    <meta-data android:name="com.google.android.wearable.standalone" android:value="true" />
    <activity android:name="farm.ballydidean.weather.wear.ForecastActivity" />
    <service
      android:name="farm.ballydidean.weather.wear.WeatherTileService"
      android:permission="com.google.android.wearable.permission.BIND_TILE_PROVIDER">
      <intent-filter>
        <action android:name="androidx.wear.tiles.action.BIND_TILE_PROVIDER" />
      </intent-filter>
    </service>
  </application>
</manifest>
`;

// create one isolated apk and analyzer boundary for the release scanner
async function artifactFixture(t, { dexMarker = "", manifest = cleanManifest } = {}) {
  const root = await mkdtemp(join(tmpdir(), "weather-wear-release-test-"));
  // remove only this test's private temporary directory
  t.after(async () => await rm(root, { recursive: true, force: true }));
  const apk = join(root, "wear-release.apk");
  const manifestPath = join(root, "manifest.xml");
  const sdk = join(root, "sdk");
  const analyzer = join(sdk, "cmdline-tools", "latest", "bin", "apkanalyzer");
  await mkdir(join(sdk, "cmdline-tools", "latest", "bin"), { recursive: true });
  await writeFile(manifestPath, manifest);
  await writeFile(
    analyzer,
    `#!/usr/bin/env bash
set -euo pipefail
test "\${1:-}" = manifest
test "\${2:-}" = print
cat "\${WEATHER_TEST_MANIFEST}"
`
  );
  await chmod(analyzer, 0o700);
  const archive = spawnSync(
    "python3",
    [
      "-c",
      "import sys, zipfile; archive = zipfile.ZipFile(sys.argv[1], 'w'); archive.writestr('classes.dex', sys.argv[2]); archive.close()",
      apk,
      `${endpoint}\n${dexMarker}\n`
    ],
    { encoding: "utf8" }
  );
  assert.equal(archive.status, 0, archive.stderr);
  return { apk, manifestPath, sdk };
}

// run the production scanner against the controlled apk and analyzer
function scan({ apk, manifestPath, sdk }) {
  return spawnSync("bash", [verifier, apk], {
    encoding: "utf8",
    env: {
      ...process.env,
      ANDROID_HOME: sdk,
      ANDROID_SDK_ROOT: sdk,
      WEATHER_TEST_MANIFEST: manifestPath
    }
  });
}

// prove a release-shaped artifact retains the required positive contracts
test("Wear release isolation accepts a clean standalone artifact", async (t) => {
  const result = scan(await artifactFixture(t));
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /Wear release isolation scan passed/u);
});

// keep the debug-only preview implementation out of release bytecode
test("Wear release isolation rejects the tile preview bytecode marker", async (t) => {
  const result = scan(await artifactFixture(t, { dexMarker: "TilePreviewActivity" }));
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /forbidden/u);
});

// keep the debug clock preference key out of release bytecode
test("Wear release isolation rejects the debug clock preference key", async (t) => {
  const result = scan(await artifactFixture(t, { dexMarker: "weather-wear-debug" }));
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /forbidden/u);
});

// reject a preview activity even when bytecode strings remain clean
test("Wear release isolation rejects a manifest-only tile preview activity", async (t) => {
  const manifest = cleanManifest.replace(
    "  </application>",
    "    <activity android:name=\"farm.ballydidean.weather.wear.TilePreviewActivity\" />\n  </application>"
  );
  const result = scan(await artifactFixture(t, { manifest }));
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /capability/u);
});
