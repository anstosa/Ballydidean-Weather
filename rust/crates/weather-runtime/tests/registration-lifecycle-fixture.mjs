import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// build the original lifecycle projection fixture from checked predecessor sources
export async function createRegistrationLifecycleFixture(repositoryRoot) {
  const root = repositoryRoot;
  const source = await import(pathToFileURL(join(root, "deploy/scripts/adjustment-evaluation-package.mjs")));
  const rolling = await import(pathToFileURL(join(root, "scripts/research/adjustment_rolling_schedule.mjs")));
  const archive = await import(pathToFileURL(join(root, "scripts/research/adjustment_plaintext_archive.mjs")));
  const digest = (bytes) => createHash("sha256").update(bytes).digest("hex");
  const migrationRoot = join(root, "packages/database/migrations");
  const names = readdirSync(migrationRoot).filter((name) => name.endsWith(".sql")).sort();
  const checksums = names.map((name) => digest(readFileSync(join(migrationRoot, name))));
  const history = digest(Buffer.from(names.map((name, index) => `${name}:${checksums[index]}`).join("\n")));
  const retainedEnd = names.indexOf("0021_adjustment_rolling_registration.sql");
  const retainedHistory = digest(Buffer.from(names.slice(0, retainedEnd + 1).map(
    (name, index) => `${name}:${checksums[index]}`,
  ).join("\n")));
  const epochAt = "2026-10-09T04:10:45.000Z";
  const unsigned = {
    activationKind: "inert_v14_pre_activation",
    archiveCommitOrdinal: "0",
    catalogFrontierSha256: digest(Buffer.from("adjustment-revision-frontier/v1\n0\n")),
    contractVersion: "adjustment-revision-capture-epoch-witness/v1",
    controlPlaneSha256: "a".repeat(64),
    controlPlaneVersion: "14",
    databaseMigrationHistorySha256: retainedHistory,
    epochAt,
    servingSnapshotSha256: "b".repeat(64),
    sourceCommit: "c".repeat(40),
    sourceRelease: "2026.10.09-3",
    sourceServerImageDigest: `sha256:${"d".repeat(64)}`,
    sourceWebImageDigest: `sha256:${"e".repeat(64)}`,
  };
  const witness = { ...unsigned, witnessSha256: digest(archive.canonicalJsonBytes(unsigned)) };
  const bootstrap = rolling.buildAdjustmentRollingScheduleBootstrap({
    epochAt,
    epochWitnessSha256: witness.witnessSha256,
  });
  const envelope = {
    databaseManifest: {
      contract_version: "adjustment-evaluation-export-manifest/v1",
      migration_checksums: checksums,
      migration_history_sha256: history,
      migration_names: names,
      query_contract_sha256: "c860039c72818a9b813ed9f9d93f5d8e115f4144e99d698734e9159ca3457bd4",
      query_contract_version: "adjustment-evaluation-export-query/v1",
      row_schema_sha256: "c21782034130d003e4af48fada4c8f6545f6f1c4dff550f92d0523c7d96d20e2",
      schema_migration: "0017_adjustment_evaluation_export.sql",
      site_key: "ballydidean",
      site_timezone: "America/Los_Angeles",
    },
    payload: ["temperature", "wind", "rain"].map((family) => ({
      activeRegistration: null,
      latestRegistrationSha256: null,
      metadata: null,
      predecessor: null,
      slot: {
        contractVersion: "adjustment-shadow-registration-slot/v3",
        epochWitnessSha256: witness.witnessSha256,
        family,
        horizonEndAt: bootstrap.horizonEndAt,
        registrationSha256: null,
        scheduleContractSha256: rolling.ADJUSTMENT_ROLLING_SCHEDULE_SHA256,
        state: "free",
        terminalAt: null,
      },
    })),
    transaction: {
      created_at_utc: "2028-01-01T08:00:00.000Z",
      idle_in_transaction_session_timeout: "30s",
      isolation_level: "repeatable read",
      lock_timeout: "5s",
      read_only: "on",
      statement_timeout: "5min",
    },
  };
  const identityFields = ["siteKey", "family", "candidateSha256", "artifactSha256", "policySha256",
    "cohortSha256", "reservedKeySha256", "sourceSha256", "epochWitnessSha256", "scheduleContractSha256",
    "predecessorRegistrationSha256", "intervalStartAt", "intervalEndAt", "targetCutoffAt", "terminalAt"];
  const registration = {
    siteKey: "ballydidean",
    family: "temperature",
    candidateSha256: "a".repeat(64),
    artifactSha256: "b".repeat(64),
    policySha256: "c".repeat(64),
    cohortSha256: "d".repeat(64),
    reservedKeySha256: "e".repeat(64),
    sourceSha256: "f".repeat(64),
    epochWitnessSha256: witness.witnessSha256,
    scheduleContractSha256: rolling.ADJUSTMENT_ROLLING_SCHEDULE_SHA256,
    predecessorRegistrationSha256: null,
    intervalStartAt: "2026-11-01T07:00:00.000Z",
    intervalEndAt: "2027-11-02T07:00:00.000Z",
    targetCutoffAt: "2027-11-09T07:00:00.000Z",
    terminalAt: "2027-11-09T07:00:00.000Z",
  };
  registration.registrationSha256 = digest(Buffer.from([
    "adjustment-shadow-registration/v3",
    ...identityFields.map((key) => registration[key] ?? "none"),
  ].join("\n") + "\n"));
  const active = envelope.payload[0];
  active.activeRegistration = registration;
  active.latestRegistrationSha256 = registration.registrationSha256;
  active.slot.state = "busy_v3";
  active.slot.registrationSha256 = registration.registrationSha256;
  active.slot.terminalAt = registration.terminalAt;
  active.metadata = {
    generation: 0,
    rootSha256: "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    finalizedPredictionCount: 0,
    throughAt: null,
    lastAnchorSha256: null,
  };
  const sql = Buffer.from(source.buildAdjustmentRegistrationLifecycleStatusSqlV4());
  const expected = source.projectAdjustmentRegistrationLifecycleStatusV4(envelope, witness);
  return {
    sql,
    envelope: archive.canonicalJsonBytes(envelope),
    witness: archive.canonicalJsonBytes(witness),
    expected: archive.canonicalJsonBytes(expected),
  };
}

// expose the original newline-framed base64 protocol only for direct execution
if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const { sql, envelope, witness, expected } = await createRegistrationLifecycleFixture(
    process.argv[2],
  );
  // emit exact canonical fixture frames without an intermediate serialization
  for (const bytes of [sql, envelope, witness, expected]) {
    process.stdout.write(`${bytes.toString("base64")}\n`);
  }
}
