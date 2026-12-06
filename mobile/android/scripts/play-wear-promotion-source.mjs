#!/usr/bin/env node

import { appendFile } from "node:fs/promises";
import { pathToFileURL } from "node:url";

// bind promotion to retained wear artifacts from a successful main release run
export function verifyPromotionSource({ run, artifacts, repository, repositoryId, versionCode, versionName }) {
  // reject unsafe dispatch values before selecting release evidence
  if (typeof versionCode !== "string" || typeof versionName !== "string" ||
      !/^[1-9][0-9]{0,9}$/u.test(versionCode) || Number(versionCode) > 2_100_000_000 ||
      !/^[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:-[A-Za-z0-9][A-Za-z0-9.-]*)?$/u.test(versionName ?? "")) {
    throw new Error("Promotion requires an explicit bounded version code and name");
  }
  // require the exact trusted publisher and a successful same-repository main build
  if (run?.path !== ".github/workflows/publish-android.yml" || run.status !== "completed" ||
      run.conclusion !== "success" || run.event !== "workflow_dispatch" || run.head_branch !== "main" ||
      !/^[a-f0-9]{40}$/u.test(run.head_sha ?? "") ||
      run.repository?.full_name !== repository || String(run.repository?.id) !== repositoryId ||
      run.head_repository?.full_name !== repository || String(run.head_repository?.id) !== repositoryId) {
    throw new Error("Promotion source is not a successful Weather main publisher run");
  }
  const name = `ballydidean-weather-wear-${versionName}-${versionCode}`;
  // reject truncated artifact inventories and ambiguous or expired build evidence
  if (!Array.isArray(artifacts?.artifacts) || artifacts.total_count !== artifacts.artifacts.length) {
    throw new Error("Promotion source artifact inventory is incomplete");
  }
  const matching = artifacts.artifacts.filter((artifact) => artifact.name === name);
  // require one retained nonempty artifact with a valid github sha256 digest
  if (matching.length !== 1 || matching[0].expired !== false ||
      !Number.isSafeInteger(matching[0].size_in_bytes) || matching[0].size_in_bytes <= 0 ||
      !/^sha256:[a-f0-9]{64}$/u.test(matching[0].digest ?? "") ||
      !Number.isSafeInteger(matching[0].id) || matching[0].id <= 0) {
    throw new Error("Promotion source does not contain the exact retained Wear build");
  }
  return { sourceSha: run.head_sha, artifactId: matching[0].id, artifactDigest: matching[0].digest };
}

// fetch only bounded github evidence from the configured repository
async function github(path, repository, token) {
  const response = await fetch(`https://api.github.com/repos/${repository}/${path}`, {
    headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json" },
    signal: AbortSignal.timeout(15_000)
  });
  // never expose authenticated response bodies on failure
  if (!response.ok) {
    throw new Error(`Promotion source lookup failed with HTTP ${response.status}`);
  }
  return response.json();
}

// inspect the explicit release run without granting access to play credentials
async function main() {
  const { GITHUB_REPOSITORY: repository, GITHUB_REPOSITORY_ID: repositoryId,
    GITHUB_TOKEN: token, RELEASE_RUN_ID: runId, VERSION_CODE: versionCode,
    VERSION_NAME: versionName } = process.env;
  // keep run inputs out of urls until their exact bounded shape is established
  if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/u.test(repository ?? "") ||
      !/^[1-9][0-9]*$/u.test(repositoryId ?? "") || !/^[1-9][0-9]{0,15}$/u.test(runId ?? "") || !token) {
    throw new Error("Promotion source configuration is invalid");
  }
  const run = await github(`actions/runs/${runId}`, repository, token);
  const artifacts = await github(`actions/runs/${runId}/artifacts?per_page=100`, repository, token);
  const receipt = verifyPromotionSource({ run, artifacts, repository, repositoryId, versionCode, versionName });
  await appendFile(process.env.GITHUB_OUTPUT, `source_sha=${receipt.sourceSha}\n`);
  process.stdout.write(`${JSON.stringify(receipt)}\n`);
}

// permit network-free imports by the promotion contract tests
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await main();
  } catch (error) {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 1;
  }
}
