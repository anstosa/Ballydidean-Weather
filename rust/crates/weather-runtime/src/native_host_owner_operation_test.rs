use std::{path::Path, process::Command};

use weather_contracts::JsonValue;
use weather_edge::ArchiveWirePrimitives;

#[path = "../tests/support/native_owner_operation_result_fixture.rs"]
mod fixture;

use super::{
    NativeHostOwnerOperationKind, access_burn_sql, project_native_host_owner_operation_result,
};
use crate::NativeWirePrimitives;

const AT: &str = "2026-11-25T12:00:00.000Z";

/// Project all three genuine result grammars into canonical response bytes.
#[test]
fn owner_result_projection_closes_access_terminal_and_retirement() {
    let access_input = fixture::access_result();
    let access = decode_fixture(&access_input);
    let access_result = project_native_host_owner_operation_result(
        NativeHostOwnerOperationKind::Access,
        &access_input,
    )
    .expect("project access result");
    assert_eq!(
        access_result.canonical_bytes,
        NativeWirePrimitives
            .encode_sorted_json(&access)
            .expect("canonical access fixture"),
    );

    let terminal_input = fixture::terminal_result();
    let terminal = decode_fixture(&terminal_input);
    let terminal_result = project_native_host_owner_operation_result(
        NativeHostOwnerOperationKind::Terminal,
        &terminal_input,
    )
    .expect("project terminal result");
    assert_eq!(terminal_result.value, terminal);

    let retirement_input = fixture::retirement_result();
    assert!(
        project_native_host_owner_operation_result(
            NativeHostOwnerOperationKind::Retire,
            &retirement_input,
        )
        .is_ok(),
    );
}

/// Refuse a native access result whose server-derived identity was caller-selected.
#[test]
fn owner_result_projection_recomputes_native_access_identity() {
    let mut result = decode_fixture(&fixture::access_result());
    let native = required_member_mut(&mut result, "nativeAccess");
    replace(native, "accessSha256", string(&hash('0')));
    replace(&mut result, "nativeAccessSha256", string(&hash('0')));
    assert!(
        project_native_host_owner_operation_result(
            NativeHostOwnerOperationKind::Access,
            &NativeWirePrimitives
                .encode_sorted_json(&result)
                .expect("encode invalid access fixture"),
        )
        .is_err(),
    );
}

/// Keep the fixed access SQL free of caller-selected identifiers or operation kinds.
#[test]
fn access_sql_projects_only_fixed_transaction_members() {
    let request_sha256 = hash('8');
    let request = object(vec![
        (
            "archive",
            object(vec![("eligiblePredictionSetSha256", string(&hash('e')))]),
        ),
        ("journalHeadSha256", string(&hash('b'))),
        (
            "localBurn",
            object(vec![
                ("accessSha256", string(&hash('9'))),
                ("expectedKeySetSha256", string(&hash('f'))),
                ("gateManifestSha256", string(&hash('d'))),
                ("revisionCatalogWatermarkSha256", string(&hash('3'))),
                ("targetComparatorSnapshotRootSha256", string(&hash('2'))),
                ("targetCutoffAt", string(AT)),
            ]),
        ),
        (
            "metadata",
            object(vec![
                ("finalizedPredictionCount", JsonValue::Number(7.0)),
                ("generation", JsonValue::Number(2.0)),
                ("lastAnchorSha256", string(&hash('6'))),
                ("rootSha256", string(&hash('1'))),
                ("throughAt", string(AT)),
            ]),
        ),
        (
            "shadowRegistration",
            object(vec![
                ("artifactSha256", string(&hash('1'))),
                ("candidateSha256", string(&hash('2'))),
                ("cohortSha256", string(&hash('3'))),
                ("epochWitnessSha256", string(&hash('4'))),
                ("family", string("temperature")),
                ("intervalEndAt", string(AT)),
                ("intervalStartAt", string(AT)),
                ("policySha256", string(&hash('5'))),
                ("predecessorRegistrationSha256", JsonValue::Null),
                ("registrationSha256", string(&hash('a'))),
                ("reservedKeySha256", string(&hash('6'))),
                ("scheduleContractSha256", string(&hash('7'))),
                ("siteKey", string("ballydidean")),
                ("sourceSha256", string(&hash('8'))),
                ("targetCutoffAt", string(AT)),
                ("terminalAt", string(AT)),
            ]),
        ),
    ]);
    let sql = access_burn_sql(&request, &request_sha256).expect("project access SQL");
    assert!(sql.starts_with("BEGIN;\nSET LOCAL statement_timeout = '30s';\n"));
    assert!(sql.contains(&format!(
        "SET LOCAL weather.adjustment_maintenance_anchor_sha256 = '{request_sha256}';"
    )));
    assert!(sql.contains("PERFORM weather_record_adjustment_confirmation_access_v2(argument);"));
    assert!(sql.ends_with("COMMIT;\n"));
    assert!(!sql.contains("unsupported"));
}

/// Compare the complete mature owner transaction before exercising it on PostgreSQL.
#[test]
fn access_sql_matches_predecessor_matured_transaction() {
    let oracle =
        Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/native-owner-access-sql-node-oracle.mjs");
    let source = Command::new("node")
        .arg(oracle)
        .output()
        .expect("Node oracle");
    assert!(
        source.status.success(),
        "{}",
        String::from_utf8_lossy(&source.stderr)
    );
    let source = String::from_utf8(source.stdout).expect("Node fixture UTF-8");
    let mut parts = source.splitn(3, '\n');
    let canonical_request = format!("{}\n", parts.next().expect("canonical request"));
    let request_sha256 = parts.next().expect("request digest");
    let original = parts.next().expect("original SQL");
    let request = decode_fixture(canonical_request.as_bytes());
    let native = access_burn_sql(&request, request_sha256).expect("native SQL");
    assert_eq!(comparable_sql(&native), comparable_sql(original));
    // expose only this synthetic test transaction for the separate disposable database run
    println!("WEATHER-NATIVE-OWNER-SQL-FIXTURE\n{native}WEATHER-NATIVE-OWNER-SQL-END");
}

/// Ignore only indentation and equivalent newline spellings in the fixture's escape strings.
fn comparable_sql(sql: &str) -> String {
    sql.replace("\\n", "\n")
        .lines()
        .map(str::trim_start)
        .collect::<Vec<_>>()
        .join("\n")
}

/// Replace one known fixture member.
fn replace(value: &mut JsonValue, name: &str, replacement: JsonValue) {
    let JsonValue::Object(fields) = value else {
        panic!("fixture object");
    };
    let (_, member) = fields
        .iter_mut()
        .find(|(key, _)| key.iter().copied().eq(name.encode_utf16()))
        .expect("fixture member");
    *member = replacement;
}

/// decode one shared ordered JSON fixture through the production wire primitive.
fn decode_fixture(bytes: &[u8]) -> JsonValue {
    NativeWirePrimitives
        .decode_json(bytes)
        .expect("decode owner result fixture")
}

/// borrow one known mutable fixture member.
fn required_member_mut<'a>(value: &'a mut JsonValue, name: &str) -> &'a mut JsonValue {
    let JsonValue::Object(fields) = value else {
        panic!("fixture object");
    };
    &mut fields
        .iter_mut()
        .find(|(key, _)| key.iter().copied().eq(name.encode_utf16()))
        .expect("fixture member")
        .1
}

/// Construct one generated JSON object.
fn object(fields: Vec<(&str, JsonValue)>) -> JsonValue {
    JsonValue::Object(
        fields
            .into_iter()
            .map(|(name, value)| (name.encode_utf16().collect(), value))
            .collect(),
    )
}

/// Construct one generated JSON string.
fn string(value: &str) -> JsonValue {
    JsonValue::String(value.encode_utf16().collect())
}

/// Repeat one lowercase hexadecimal digit into a SHA-256 fixture.
fn hash(character: char) -> String {
    character.to_string().repeat(64)
}
