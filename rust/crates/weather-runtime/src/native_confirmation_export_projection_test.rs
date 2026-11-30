use std::io::Write;
use std::process::{Command, Stdio};

use serde_json::json;

#[path = "../tests/support/native_confirmation_export_fixture.rs"]
mod fixture;
use fixture::{
    ACCESS, REGISTRATION, authorization_payload, availability_payload, repository_root, response,
};

use super::{
    admit_native_adjustment_confirmation_authorization_v2,
    frame_native_adjustment_confirmation_authorization_v2,
    frame_native_adjustment_confirmation_availability_v2,
    read_native_adjustment_confirmation_authorization_dates,
};

/// match the source availability frame for one nonempty value-free projection.
#[test]
fn availability_matches_source_projection() {
    let input = response(availability_payload(), 23);
    let native =
        frame_native_adjustment_confirmation_availability_v2(input.as_slice(), REGISTRATION)
            .expect("native availability");
    let source = source_command("frame-v2-availability", &[REGISTRATION], &input);
    assert_eq!(native, source);
}

/// match the source authorization frame and inclusive date projection.
#[test]
fn authorization_matches_source_projection_and_dates() {
    let input = response(authorization_payload(), 23);
    let native = frame_native_adjustment_confirmation_authorization_v2(
        input.as_slice(),
        REGISTRATION,
        ACCESS,
        3,
    )
    .expect("native authorization");
    let source = source_command(
        "frame-v2-authorization",
        &[REGISTRATION, ACCESS, "3"],
        &input,
    );
    assert_eq!(native, source);
    admit_native_adjustment_confirmation_authorization_v2(&native).expect("admitted authorization");
    assert_eq!(
        read_native_adjustment_confirmation_authorization_dates(&native)
            .expect("authorization dates"),
        ("2026-11-01".to_owned(), "2026-11-02".to_owned())
    );
}

/// refuse legacy migration prefixes and payload count drift.
#[test]
fn projection_requires_complete_manifest_and_exact_payload() {
    let legacy = response(availability_payload(), 17);
    assert!(
        frame_native_adjustment_confirmation_availability_v2(legacy.as_slice(), REGISTRATION)
            .is_err()
    );

    // admit each reviewed complete additive ledger
    for migration_count in 18..=23 {
        let complete = response(availability_payload(), migration_count);
        assert!(
            frame_native_adjustment_confirmation_availability_v2(
                complete.as_slice(),
                REGISTRATION,
            )
            .is_ok(),
            "migration count {migration_count}"
        );
    }

    let mut payload = availability_payload();
    payload["hotPredictionCount"] = json!(1);
    let drifted = response(payload, 23);
    assert!(
        frame_native_adjustment_confirmation_availability_v2(drifted.as_slice(), REGISTRATION)
            .is_err()
    );
}

/// execute one retained source projection with fixture stdin.
fn source_command(command: &str, arguments: &[&str], input: &[u8]) -> Vec<u8> {
    let source = repository_root().join("deploy/scripts/adjustment-evaluation-package.mjs");
    let mut child = Command::new("node")
        .arg(source)
        .arg(command)
        .args(arguments)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("source projection process");
    child
        .stdin
        .take()
        .expect("source projection stdin")
        .write_all(input)
        .expect("source projection request");
    let output = child.wait_with_output().expect("source projection result");
    assert!(
        output.status.success(),
        "source projection failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    output.stdout
}
