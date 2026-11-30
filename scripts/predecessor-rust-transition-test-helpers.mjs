import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

// run one isolated fixture command and retain its diagnostic on failure
function runFixtureCommand(command, args, cwd) {
  const result = spawnSync(command, args, { cwd, encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.trim();
}

// write one disposable repository member with all parent directories
function writeRepositoryMember(repository, path) {
  const destination = join(repository, path);
  mkdirSync(dirname(destination), { recursive: true });
  writeFileSync(destination, `${path}\n`);
}

// create the smallest real Git-object transition admitted by the fixed adapter
export function createGitTransitionRepository(root) {
  const repository = join(root, "repository");
  mkdirSync(repository, { mode: 0o700 });
  runFixtureCommand("git", ["init", "--quiet", "--object-format=sha1"], repository);
  runFixtureCommand("git", ["config", "user.name", "fixture"], repository);
  runFixtureCommand("git", ["config", "user.email", "fixture@example.invalid"], repository);
  const retained = [
    "Dockerfile",
    "deploy/scripts/common.sh",
    "deploy/scripts/update.sh",
    "package-lock.json",
    "packages/database/migrations/0020_adjustment_revision_frontier.sql",
    "packages/database/migrations/0023_forecast_product_read_index.sql",
    "packages/forecast-adjustment/src/maintenance-capture-epoch.ts",
  ];
  // populate the complete predecessor sentinel surface
  for (const path of retained) {
    writeRepositoryMember(repository, path);
  }
  runFixtureCommand("git", ["add", "--all"], repository);
  runFixtureCommand("git", [
    "-c", "commit.gpgsign=false",
    "-c", "core.hooksPath=/dev/null",
    "commit", "--quiet", "-m", "predecessor",
  ], repository);
  const predecessorCommit = runFixtureCommand("git", ["rev-parse", "HEAD"], repository);
  const additions = [
    "config/backend-runtime-inventory.json",
    "rust/Cargo.lock",
    "rust/Cargo.toml",
    "rust/rust-toolchain.toml",
    "scripts/check-backend-runtime-inventory.mjs",
    "scripts/generate-rust-contracts.mjs",
    "packages/contracts/src/api.ts",
    "rust/apps/weather-migrate/src/lib.rs",
    "rust/crates/weather-adjustment/src/lib.rs",
    "rust/crates/weather-contracts/src/lib.rs",
    "rust/crates/weather-database/src/lib.rs",
    "rust/crates/weather-domain/src/lib.rs",
  ];
  // populate every fixed target-only file and root
  for (const path of additions) {
    writeRepositoryMember(repository, path);
  }
  runFixtureCommand("git", ["add", "--all"], repository);
  runFixtureCommand("git", [
    "-c", "commit.gpgsign=false",
    "-c", "core.hooksPath=/dev/null",
    "commit", "--quiet", "-m", "target",
  ], repository);
  const targetCommit = runFixtureCommand("git", ["rev-parse", "HEAD"], repository);
  return { predecessorCommit, repository, targetCommit };
}
