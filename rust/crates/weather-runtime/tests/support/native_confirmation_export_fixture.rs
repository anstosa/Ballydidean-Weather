use std::fs;
use std::path::{Path, PathBuf};

use serde_json::{Value, json};
use sha2::{Digest, Sha256};

pub const REGISTRATION: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
pub const ACCESS: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

/// build one exact SQL function response using the reviewed migration files.
pub fn response(payload: Value, migration_count: usize) -> Vec<u8> {
    serde_json::to_vec(&json!({
        "databaseManifest": database_manifest(migration_count),
        "payload": payload,
        "transaction": {
            "created_at_utc": "2026-11-25T12:34:56.123456Z",
            "idle_in_transaction_session_timeout": "30s",
            "isolation_level": "repeatable read",
            "lock_timeout": "5s",
            "read_only": "on",
            "statement_timeout": "5min"
        }
    }))
    .expect("database response")
}

/// build the complete value-free availability payload in database order.
pub fn availability_payload() -> Value {
    json!({
        "contractVersion": "adjustment-confirmation-availability/v2",
        "expectedKeySetSha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
        "family": "rain",
        "finalizedMetadataRootSha256": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
        "finalizedPredictionCount": 9,
        "finalizedThroughAt": null,
        "hotPredictionCount": 2,
        "hotPredictions": [
            {
                "dueKey": "capture/2026-11-24T00:35:00.000Z",
                "maxValidAt": "2026-11-25T00:00:00.000Z",
                "minValidAt": "2026-11-24T01:00:00.000Z",
                "predictionSha256": "1111111111111111111111111111111111111111111111111111111111111111",
                "rowCount": 23
            },
            {
                "dueKey": "capture/2026-11-24T06:35:00.000Z",
                "maxValidAt": "2026-11-25T06:00:00.000Z",
                "minValidAt": "2026-11-24T07:00:00.000Z",
                "predictionSha256": "2222222222222222222222222222222222222222222222222222222222222222",
                "rowCount": 23
            }
        ],
        "hotSetRootSha256": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
        "intervalEndAt": "2026-11-26T00:00:00.000Z",
        "intervalStartAt": "2026-11-24T00:00:00.000Z",
        "metadataGeneration": 4,
        "missingExpectedDueKeys": null,
        "missingExpectedDueKeysStatus": "requires_anchored_cold_reconstruction",
        "registrationSha256": REGISTRATION,
        "targetCutoffAt": "2026-11-25T12:00:00.000Z"
    })
}

/// build one exact two-day rain authorization payload.
pub fn authorization_payload() -> Value {
    json!({
        "accessSha256": ACCESS,
        "chunkCount": 24,
        "chunkIndex": 3,
        "contractVersion": "adjustment-confirmation-export-authorization/v2",
        "eligiblePredictionSetSha256": "1111111111111111111111111111111111111111111111111111111111111111",
        "expectedKeySetSha256": "2222222222222222222222222222222222222222222222222222222222222222",
        "family": "rain",
        "fromLocalDate": "2026-11-01",
        "metadataRootSha256": "3333333333333333333333333333333333333333333333333333333333333333",
        "registrationSha256": REGISTRATION,
        "revisionCatalogWatermarkSha256": "4444444444444444444444444444444444444444444444444444444444444444",
        "targetComparatorSnapshotRootSha256": "5555555555555555555555555555555555555555555555555555555555555555",
        "targetCutoffAt": "2026-11-25T12:00:00.000Z",
        "toLocalDateExclusive": "2026-11-03"
    })
}

/// derive one exact reviewed database manifest from the retained migration bytes.
fn database_manifest(migration_count: usize) -> Value {
    let directory = repository_root().join("packages/database/migrations");
    let mut migrations = fs::read_dir(directory)
        .expect("migration directory")
        .map(|entry| entry.expect("migration entry").path())
        .filter(|path| {
            path.extension().and_then(|value| value.to_str()) == Some("sql")
                && path
                    .file_name()
                    .and_then(|value| value.to_str())
                    .is_some_and(|name| name.starts_with("00"))
        })
        .collect::<Vec<_>>();
    migrations.sort();
    migrations.truncate(migration_count);
    let names = migrations
        .iter()
        .map(|path| {
            path.file_name()
                .expect("migration name")
                .to_string_lossy()
                .into_owned()
        })
        .collect::<Vec<_>>();
    let checksums = migrations
        .iter()
        .map(|path| lower_hex(Sha256::digest(fs::read(path).expect("migration bytes"))))
        .collect::<Vec<_>>();
    let history = names
        .iter()
        .zip(&checksums)
        .map(|(name, checksum)| format!("{name}:{checksum}"))
        .collect::<Vec<_>>()
        .join("\n");
    json!({
        "contract_version": "adjustment-evaluation-export-manifest/v1",
        "migration_checksums": checksums,
        "migration_history_sha256": lower_hex(Sha256::digest(history)),
        "migration_names": names,
        "query_contract_sha256": "c860039c72818a9b813ed9f9d93f5d8e115f4144e99d698734e9159ca3457bd4",
        "query_contract_version": "adjustment-evaluation-export-query/v1",
        "row_schema_sha256": "c21782034130d003e4af48fada4c8f6545f6f1c4dff550f92d0523c7d96d20e2",
        "schema_migration": "0017_adjustment_evaluation_export.sql",
        "site_key": "ballydidean",
        "site_timezone": "America/Los_Angeles"
    })
}

/// resolve the repository root from the weather-runtime crate.
pub fn repository_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .canonicalize()
        .expect("repository root")
}

/// encode one digest as lowercase hexadecimal.
fn lower_hex(bytes: impl AsRef<[u8]>) -> String {
    let mut output = String::with_capacity(bytes.as_ref().len() * 2);
    // append both nibbles in source byte order
    for byte in bytes.as_ref() {
        use std::fmt::Write as _;
        write!(&mut output, "{byte:02x}").expect("hex digest");
    }
    output
}
