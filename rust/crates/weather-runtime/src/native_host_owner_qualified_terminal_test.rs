use std::io::{Read, Write};

use weather_contracts::JsonValue;
use weather_edge::{ArchiveWirePrimitives, RevisionArchiveCanonicalCodec};

use super::{
    finalized_anchor_matches, qualified_retirement_sql, qualified_terminal_sql, terminal_class,
};
use crate::native_maintenance_policy_comparison::{object, string};
use crate::native_maintenance_retirement_files_v2::format_digest;
use crate::{NativeMaintenanceOwnerTerminalClass, NativeWirePrimitives};

/// Bind qualified retirement to the exact finalized anchor without a shadow registration.
#[test]
fn qualified_retirement_binds_finalized_anchor_without_shadow_registration() {
    let proof = object(vec![
        ("actionSha256", string(&hash('1'))),
        ("fullMemberRootSha256", string(&hash('2'))),
        ("lifecycleLedgerRootSha256", string(&hash('3'))),
        ("policyReportSha256", string(&hash('4'))),
        ("sourceCommit", string(&"5".repeat(40))),
    ]);
    let proof_sha256 = format_digest(RevisionArchiveCanonicalCodec::sha256(
        &NativeWirePrimitives,
        &NativeWirePrimitives
            .encode_sorted_json(&proof)
            .expect("encode finalization proof fixture"),
    ));
    let anchor = object(vec![
        (
            "contractVersion",
            string("adjustment-maintenance-anchor/v3"),
        ),
        ("ctfState", string("finalized")),
        ("finalizationProofSha256", string(&proof_sha256)),
        ("actionSha256", string(&hash('1'))),
        ("fullMemberRootSha256", string(&hash('2'))),
        ("lifecycleLedgerRootSha256", string(&hash('3'))),
        ("policyReportSha256", string(&hash('4'))),
        ("sourceCommit", string(&"5".repeat(40))),
    ]);
    assert!(finalized_anchor_matches(&proof, &anchor));

    let request = object(vec![
        ("registrationSha256", string(&hash('6'))),
        (
            "terminalRecord",
            object(vec![
                ("reconciliationSha256", string(&hash('7'))),
                ("registrationSha256", string(&hash('6'))),
            ]),
        ),
    ]);
    assert!(qualified_retirement_sql(&request, &hash('8')).is_some());

    let changed_anchor = object(vec![
        (
            "contractVersion",
            string("adjustment-maintenance-anchor/v3"),
        ),
        ("ctfState", string("finalized")),
        ("finalizationProofSha256", string(&hash('9'))),
        ("actionSha256", string(&hash('1'))),
        ("fullMemberRootSha256", string(&hash('2'))),
        ("lifecycleLedgerRootSha256", string(&hash('3'))),
        ("policyReportSha256", string(&hash('4'))),
        ("sourceCommit", string(&"5".repeat(40))),
    ]);
    assert!(!finalized_anchor_matches(&proof, &changed_anchor));
}

/// Project all previously missing terminal classes into their exact source row spellings.
#[test]
fn qualified_terminal_projects_resource_and_operator_off_classes() {
    let resource = object(vec![(
        "actionDisposition",
        string("resource_refused_no_action"),
    )]);
    assert_eq!(
        terminal_class(&resource),
        Some(NativeMaintenanceOwnerTerminalClass::ResourceRefused),
    );
    let operator_off = object(vec![(
        "actionDisposition",
        string("operator_off_compensated"),
    )]);
    assert_eq!(
        terminal_class(&operator_off),
        Some(NativeMaintenanceOwnerTerminalClass::OperatorOffCompensated),
    );

    let request = record_request("resource_refused", "verified_no_action");
    let sql = qualified_terminal_sql(&request, &hash('8'), "2026-11-25T12:00:00.000Z")
        .expect("project qualified no-action terminal SQL");
    assert!(sql.contains("resource_refused_no_action"));
    assert!(sql.contains("weather_record_adjustment_shadow_terminal_result_v2"));
}

/// Check a normal no-action projection or emit the exact SQL for a disposable PostgreSQL fixture.
#[test]
fn qualified_terminal_disposable_postgres_projection() {
    // keep the default CI invocation independent of local fixture inputs
    let Some(mode) = std::env::var_os("WEATHER_LOCAL_TERMINAL_SQL_FIXTURE") else {
        let request = record_request("rejected", "verified_no_action");
        let sql = qualified_terminal_sql(&request, &hash('8'), "2026-11-25T12:00:00.000Z")
            .expect("project rejected no-action terminal SQL");
        assert!(sql.contains("rejected_no_action"));
        assert!(sql.ends_with("COMMIT;\n"));
        return;
    };
    let mut bytes = Vec::new();
    std::io::stdin()
        .lock()
        .take(64 * 1024 + 1)
        .read_to_end(&mut bytes)
        .expect("read disposable fixture request");
    assert!(bytes.len() <= 64 * 1024);
    let request = NativeWirePrimitives
        .decode_json(&bytes)
        .expect("decode disposable fixture request");
    let canonical = NativeWirePrimitives
        .encode_sorted_json(&request)
        .expect("canonical fixture request");
    assert_eq!(bytes, canonical);
    let identity = format_digest(RevisionArchiveCanonicalCodec::sha256(
        &NativeWirePrimitives,
        &bytes,
    ));
    // select only the two compiled projection functions without changing runtime admission
    let sql = match mode.to_str() {
        Some("terminal") => {
            let receipt = crate::maintenance_canonical_json::field(&request, "actionReceipt")
                .expect("fixture action receipt");
            let completed_at = crate::maintenance_canonical_json::text(receipt, "completedAt")
                .expect("fixture clock");
            qualified_terminal_sql(&request, &identity, &completed_at)
        }
        Some("retire") => qualified_retirement_sql(&request, &identity),
        _ => panic!("unsupported disposable fixture projection"),
    }
    .expect("project terminal fixture SQL");
    assert!(sql.starts_with("BEGIN;\n"));
    assert!(sql.ends_with("COMMIT;\n"));
    // frame only the generated SQL so the fixture runner can retain the exact bytes
    write!(
        std::io::stdout().lock(),
        "WEATHER-LOCAL-TERMINAL-SQL-BEGIN\n{sql}WEATHER-LOCAL-TERMINAL-SQL-END\n"
    )
    .expect("emit disposable fixture SQL");
}

/// Build only fields consumed by the already validated terminal SQL projection.
fn record_request(disposition: &str, receipt_state: &str) -> JsonValue {
    object(vec![
        (
            "finalizationProof",
            object(vec![
                ("actionSha256", string(&hash('1'))),
                ("fullMemberRootSha256", string(&hash('2'))),
                ("transferredAnchorSha256", string(&hash('3'))),
            ]),
        ),
        (
            "shadowRegistration",
            object(vec![
                ("artifactSha256", string(&hash('4'))),
                ("candidateSha256", string(&hash('5'))),
                ("family", string("rain")),
                ("registrationSha256", string(&hash('6'))),
                ("reservedKeySha256", string(&hash('7'))),
                ("sourceSha256", string(&hash('8'))),
            ]),
        ),
        (
            "nativeAccess",
            object(vec![
                ("accessSha256", string(&hash('9'))),
                ("accessedAt", string("2026-11-25T10:00:00.000Z")),
                ("eligiblePredictionSetSha256", string(&hash('a'))),
                ("expectedKeySetSha256", string(&hash('7'))),
                ("gateManifestSha256", string(&hash('b'))),
                ("journalHeadSha256", string(&hash('c'))),
                ("maintenanceAnchorSha256", string(&hash('d'))),
                ("metadataRootSha256", string(&hash('e'))),
                ("revisionCatalogWatermarkSha256", string(&hash('f'))),
                ("targetComparatorSnapshotRootSha256", string(&hash('0'))),
                ("targetCutoffAt", string("2026-11-25T11:00:00.000Z")),
            ]),
        ),
        (
            "localResult",
            object(vec![("disposition", string(disposition))]),
        ),
        (
            "actionReceipt",
            object(vec![("state", string(receipt_state))]),
        ),
        ("previousTombstone", JsonValue::Null),
    ])
}

/// Return one lowercase SHA-256-shaped fixture identity.
fn hash(character: char) -> String {
    std::iter::repeat_n(character, 64).collect()
}
