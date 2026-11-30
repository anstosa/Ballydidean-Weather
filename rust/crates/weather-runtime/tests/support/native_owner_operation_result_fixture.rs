use sha2::{Digest, Sha256};

const AT: &str = "2026-11-25T12:00:00.000Z";

/// build one valid noncanonical access result with its derived native identity.
pub fn access_result() -> Vec<u8> {
    let (native, native_sha256) = native_access();
    ordered_object(vec![
        ("state", encoded_string("burned")),
        ("nativeAccessSha256", encoded_string(&native_sha256)),
        ("nativeAccess", native),
        ("localAccessSha256", encoded_string(&hash('9'))),
        (
            "contractVersion",
            encoded_string("adjustment-confirmation-access-burn-result/v3"),
        ),
    ])
    .into_bytes()
}

/// build one valid noncanonical terminal result with its complete nested row.
pub fn terminal_result() -> Vec<u8> {
    ordered_object(vec![
        ("terminalRecord", terminal_record()),
        ("state", encoded_string("recorded")),
        ("registrationSha256", encoded_string(&hash('b'))),
        ("reconciliationSha256", encoded_string(&hash('a'))),
        (
            "contractVersion",
            encoded_string("adjustment-shadow-terminal-record-result/v3"),
        ),
    ])
    .into_bytes()
}

/// build one valid noncanonical retirement result.
pub fn retirement_result() -> Vec<u8> {
    ordered_object(vec![
        ("state", encoded_string("retired")),
        ("registrationSha256", encoded_string(&hash('b'))),
        ("reconciliationSha256", encoded_string(&hash('a'))),
        (
            "contractVersion",
            encoded_string("adjustment-shadow-terminal-retirement-result/v3"),
        ),
    ])
    .into_bytes()
}

/// build one identity-complete native access row and return its derived identity.
fn native_access() -> (String, String) {
    let preimage = [
        "adjustment-confirmation-access/v2".to_owned(),
        hash('a'),
        hash('b'),
        hash('c'),
        hash('d'),
        hash('e'),
        hash('f'),
        hash('1'),
        hash('2'),
        hash('3'),
        AT.to_owned(),
    ]
    .join("\n");
    let access_sha256 = digest(preimage.as_bytes());
    let value = ordered_object(vec![
        ("accessSha256", encoded_string(&access_sha256)),
        ("accessedAt", encoded_string(AT)),
        ("eligiblePredictionSetSha256", encoded_string(&hash('e'))),
        ("expectedKeySetSha256", encoded_string(&hash('f'))),
        ("gateManifestSha256", encoded_string(&hash('d'))),
        ("journalHeadSha256", encoded_string(&hash('b'))),
        ("maintenanceAnchorSha256", encoded_string(&hash('c'))),
        ("metadataRootSha256", encoded_string(&hash('1'))),
        ("registrationSha256", encoded_string(&hash('a'))),
        ("revisionCatalogWatermarkSha256", encoded_string(&hash('3'))),
        (
            "targetComparatorSnapshotRootSha256",
            encoded_string(&hash('2')),
        ),
        ("targetCutoffAt", encoded_string(AT)),
    ]);
    (value, access_sha256)
}

/// build one complete owner terminal row for result projection.
fn terminal_record() -> String {
    ordered_object(vec![
        ("accessSha256", encoded_string(&hash('1'))),
        ("actionCompletedAt", encoded_string(AT)),
        ("actionDisposition", encoded_string("promoted_verified")),
        ("actionSha256", encoded_string(&hash('2'))),
        ("candidateSha256", encoded_string(&hash('3'))),
        (
            "contractVersion",
            encoded_string("adjustment-shadow-terminal-record/v3"),
        ),
        ("family", encoded_string("temperature")),
        ("finalizedMetadataRootSha256", encoded_string(&hash('4'))),
        ("finalizedPredictionCount", "7".to_owned()),
        ("maintenanceAnchorSha256", encoded_string(&hash('5'))),
        ("metadataGeneration", "2".to_owned()),
        ("recordedAt", encoded_string(AT)),
        ("reconciliationSha256", encoded_string(&hash('a'))),
        ("registrationSha256", encoded_string(&hash('b'))),
        ("reservedKeySha256", encoded_string(&hash('6'))),
        ("sourceSha256", encoded_string(&hash('7'))),
        ("terminalMemberSha256", encoded_string(&hash('8'))),
        ("terminalResultSha256", encoded_string(&hash('9'))),
    ])
}

/// encode one JSON object while preserving the declared fixture member order.
fn ordered_object(fields: Vec<(&str, String)>) -> String {
    let members = fields
        .into_iter()
        // retain every declared member without implicit sorting
        .map(|(name, value)| format!("{}:{value}", encoded_string(name)))
        .collect::<Vec<_>>()
        .join(",");
    format!("{{{members}}}")
}

/// encode one controlled fixture string with the standard JSON encoder.
fn encoded_string(value: &str) -> String {
    serde_json::to_string(value).expect("encode fixture string")
}

/// repeat one lowercase hexadecimal digit into a SHA-256 fixture.
fn hash(character: char) -> String {
    character.to_string().repeat(64)
}

/// hash exact fixture bytes as lowercase hexadecimal.
fn digest(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        // encode every digest byte in source order
        .map(|byte| format!("{byte:02x}"))
        .collect()
}
