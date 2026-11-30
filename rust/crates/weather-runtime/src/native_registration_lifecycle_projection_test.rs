use std::io::Cursor;
use std::path::Path;
use std::process::Command;

use base64::{Engine as _, engine::general_purpose::STANDARD};

use super::{
    build_native_registration_lifecycle_status_sql_v4,
    project_native_registration_lifecycle_status_v4,
    project_native_registration_lifecycle_status_v4_from_operator,
};
use crate::{CaptureEpochOperatorFile, CaptureEpochOperatorFiles, CaptureEpochOperatorReadError};

struct FixtureOperator {
    witness: Vec<u8>,
}

impl CaptureEpochOperatorFiles for FixtureOperator {
    /// Return only the fixed witness requested by the lifecycle projector.
    fn read(
        &mut self,
        artifact: CaptureEpochOperatorFile,
    ) -> Result<Vec<u8>, CaptureEpochOperatorReadError> {
        match artifact {
            CaptureEpochOperatorFile::Witness => Ok(self.witness.clone()),
            CaptureEpochOperatorFile::Snapshot => Err(CaptureEpochOperatorReadError::Arguments),
        }
    }
}

/// Match both fixed SQL and active lifecycle output against the checked predecessor source.
#[test]
fn native_registration_lifecycle_projection_matches_predecessor() {
    let fixture = predecessor_fixture();
    assert_eq!(
        build_native_registration_lifecycle_status_sql_v4(),
        fixture.sql
    );
    let actual = project_native_registration_lifecycle_status_v4(
        Cursor::new(&fixture.envelope),
        &fixture.witness,
    )
    .unwrap();
    assert_eq!(actual, fixture.expected);

    let mut operator = FixtureOperator {
        witness: fixture.witness.clone(),
    };
    let installed = project_native_registration_lifecycle_status_v4_from_operator(
        Cursor::new(&fixture.envelope),
        &mut operator,
    )
    .unwrap();
    assert_eq!(installed, fixture.expected);

    let mut drift = String::from_utf8(fixture.envelope).unwrap();
    drift = drift.replacen(
        "\"sourceSha256\":\"ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff\"",
        "\"sourceSha256\":\"1111111111111111111111111111111111111111111111111111111111111111\"",
        1,
    );
    assert!(
        project_native_registration_lifecycle_status_v4(
            Cursor::new(drift.into_bytes()),
            &fixture.witness,
        )
        .is_err()
    );
}

struct ProjectionFixture {
    envelope: Vec<u8>,
    expected: Vec<u8>,
    sql: Vec<u8>,
    witness: Vec<u8>,
}

/// Execute the original source only as a differential fixture producer.
fn predecessor_fixture() -> ProjectionFixture {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let output = Command::new("node")
        .arg(root.join("rust/crates/weather-runtime/tests/registration-lifecycle-fixture.mjs"))
        .arg(root)
        .output()
        .expect("node predecessor lifecycle fixture");
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let encoded = String::from_utf8(output.stdout).unwrap();
    let mut lines = encoded.lines();
    let sql = decode_base64(lines.next().unwrap());
    let envelope = decode_base64(lines.next().unwrap());
    let witness = decode_base64(lines.next().unwrap());
    let expected = decode_base64(lines.next().unwrap());
    assert!(lines.next().is_none());
    ProjectionFixture {
        envelope,
        expected,
        sql,
        witness,
    }
}

/// Decode one standard padded fixture frame through the already approved codec.
fn decode_base64(value: &str) -> Vec<u8> {
    STANDARD.decode(value).unwrap()
}
