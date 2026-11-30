use std::path::{Path, PathBuf};
use std::process::Command;

const ORACLE: &str = r#"
import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
const root=process.argv[2], migrationRoot=join(root,"packages/database/migrations");
const {projectAdjustmentMaintenanceDatabaseLedgerV3}=await import(pathToFileURL(join(root,"deploy/scripts/adjustment-evaluation-package.mjs")));
const {canonicalJsonBytes}=await import(pathToFileURL(join(root,"scripts/research/adjustment_plaintext_archive.mjs")));
const hash=(value)=>createHash("sha256").update(value).digest("hex");
// retain sorted migration names and bytes
const names=readdirSync(migrationRoot).filter(name=>name.endsWith(".sql")).sort();
const checksums=names.map(name=>hash(readFileSync(join(migrationRoot,name))));
const transaction={created_at_utc:"2026-10-08T12:00:01.000Z",idle_in_transaction_session_timeout:"30s",isolation_level:"repeatable read",lock_timeout:"5s",read_only:"on",statement_timeout:"5min"};
// emit every admitted rolling generation
for (const n of [21,22,23]) {
  const prefixNames=names.slice(0,n), prefixChecksums=checksums.slice(0,n);
  const databaseManifest={
    contract_version:"adjustment-evaluation-export-manifest/v1",
    migration_checksums:prefixChecksums,
    migration_history_sha256:hash(prefixNames.map((name,index)=>name+":"+prefixChecksums[index]).join("\n")),
    migration_names:prefixNames,
    query_contract_sha256:"c860039c72818a9b813ed9f9d93f5d8e115f4144e99d698734e9159ca3457bd4",
    query_contract_version:"adjustment-evaluation-export-query/v1",
    row_schema_sha256:"c21782034130d003e4af48fada4c8f6545f6f1c4dff550f92d0523c7d96d20e2",
    schema_migration:"0017_adjustment_evaluation_export.sql",site_key:"ballydidean",site_timezone:"America/Los_Angeles",
  };
  const envelope={databaseManifest,payload:null,transaction};
  process.stdout.write(JSON.stringify(envelope)+"\n");
  process.stdout.write(canonicalJsonBytes(projectAdjustmentMaintenanceDatabaseLedgerV3(envelope)));
}
"#;

/// one exact database envelope and canonical ledger projection.
pub struct LedgerProjectionFixture {
    pub generation: usize,
    pub input: Vec<u8>,
    pub expected: Vec<u8>,
}

/// run the retained Node projector and return its exact three input-output pairs.
pub fn projection_fixtures() -> Vec<LedgerProjectionFixture> {
    let output = Command::new("node")
        .args(["--input-type=module", "-e", ORACLE, "weather-ledger-oracle"])
        .arg(repository_root())
        .output()
        .expect("run maintenance ledger fixture oracle");
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let lines = output
        .stdout
        .split_inclusive(|byte| *byte == b'\n')
        .collect::<Vec<_>>();
    assert_eq!(lines.len(), 6);
    [21, 22, 23]
        .into_iter()
        .zip(lines.chunks_exact(2))
        // retain each oracle pair under its rolling generation
        .map(|(generation, pair)| LedgerProjectionFixture {
            generation,
            input: pair[0].to_vec(),
            expected: pair[1].to_vec(),
        })
        .collect()
}

/// resolve the repository root from the weather-runtime crate.
pub fn repository_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .canonicalize()
        .expect("repository root")
}
