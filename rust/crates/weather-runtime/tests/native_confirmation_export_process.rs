//! actual-process differential for confirmation export framing and readiness.

#![cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]

use std::fs;
use std::io::Write;
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};

use serde_json::Value;

#[path = "support/native_confirmation_export_fixture.rs"]
mod fixture;
use fixture::{
    ACCESS, REGISTRATION, authorization_payload, availability_payload, repository_root, response,
};

static NEXT_FIXTURE: AtomicU64 = AtomicU64::new(0);

/// compare actual confirmation framing, readiness, and date projection processes.
#[test]
fn native_confirmation_export_processes_match_node() {
    let availability = response(availability_payload(), 23);
    assert_success_parity(
        "frame-v2-availability",
        run_node("frame-v2-availability", &[REGISTRATION], &availability),
        run_native("frame-v2-availability", &[REGISTRATION], &availability),
    );

    let authorization = response(authorization_payload(), 23);
    let node_authorization = run_node(
        "frame-v2-authorization",
        &[REGISTRATION, ACCESS, "3"],
        &authorization,
    );
    let native_authorization = run_native(
        "frame-v2-authorization",
        &[REGISTRATION, ACCESS, "3"],
        &authorization,
    );
    let authorization_bytes = node_authorization.stdout.clone();
    assert_success_parity(
        "frame-v2-authorization",
        node_authorization,
        native_authorization,
    );

    let readiness = response(Value::Null, 23);
    assert_success_parity(
        "verify-v2-readiness",
        run_node("verify-v2-readiness", &[], &readiness),
        run_native("verify-v2-readiness", &[], &readiness),
    );

    let fixture = FixtureRoot::new();
    let authorization_path = fixture.path.join("authorization.json");
    write_private_document(&authorization_path, &authorization_bytes);
    let argument = authorization_path.to_str().expect("authorization path");
    let node_dates = run_node("v2-authorization-dates", &[argument], &[]);
    assert_eq!(
        fs::read(&authorization_path).expect("reread authorization after Node"),
        authorization_bytes
    );
    let native_dates = run_native("v2-authorization-dates", &[argument], &[]);
    assert_success_parity("v2-authorization-dates", node_dates, native_dates);
    assert_eq!(
        fs::read(&authorization_path).expect("reread authorization"),
        authorization_bytes
    );
}

/// compare ordinary invalid payload and argument rejection across both processes.
#[test]
fn native_confirmation_export_processes_match_node_rejection() {
    let invalid_readiness = response(availability_payload(), 23);
    assert_failure_parity(
        "verify-v2-readiness payload",
        run_node("verify-v2-readiness", &[], &invalid_readiness),
        run_native("verify-v2-readiness", &[], &invalid_readiness),
    );

    let invalid_arguments = [
        ("frame-v2-availability", Vec::new()),
        ("frame-v2-authorization", vec![REGISTRATION, ACCESS, "03"]),
        ("verify-v2-readiness", vec!["extra"]),
        ("v2-authorization-dates", Vec::new()),
    ];
    // exercise each command's ordinary argument boundary
    for (action, arguments) in invalid_arguments {
        assert_failure_parity(
            action,
            run_node(action, &arguments, &[]),
            run_native(action, &arguments, &[]),
        );
    }
}

/// run the original Node package command with exact stdin bytes.
fn run_node(action: &str, arguments: &[&str], input: &[u8]) -> Output {
    let mut command = Command::new("node");
    command
        .arg(repository_root().join("deploy/scripts/adjustment-evaluation-package.mjs"))
        .arg(action)
        .args(arguments);
    run_with_input(command, input)
}

/// run the native evidence executable with exact stdin bytes.
fn run_native(action: &str, arguments: &[&str], input: &[u8]) -> Output {
    let mut command = Command::new(env!("CARGO_BIN_EXE_weather-evidence"));
    command.arg(action).args(arguments);
    run_with_input(command, input)
}

/// complete one child process after closing its fixture stdin.
fn run_with_input(mut command: Command, input: &[u8]) -> Output {
    let mut child = command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("spawn confirmation export command");
    child
        .stdin
        .take()
        .expect("confirmation export stdin")
        .write_all(input)
        .expect("write confirmation export stdin");
    child
        .wait_with_output()
        .expect("finish confirmation export command")
}

/// require exact successful status and stdout parity.
fn assert_success_parity(action: &str, expected: Output, actual: Output) {
    assert!(
        expected.status.success(),
        "Node {action}: {}",
        String::from_utf8_lossy(&expected.stderr)
    );
    assert!(
        actual.status.success(),
        "native {action}: {}",
        String::from_utf8_lossy(&actual.stderr)
    );
    assert_eq!(actual.stdout, expected.stdout, "{action} stdout");
}

/// require exact ordinary failure status and empty stdout parity.
fn assert_failure_parity(action: &str, expected: Output, actual: Output) {
    assert!(
        !expected.status.success(),
        "Node {action} unexpectedly passed"
    );
    assert!(
        !actual.status.success(),
        "native {action} unexpectedly passed"
    );
    assert_eq!(actual.status, expected.status, "{action} status");
    assert_eq!(actual.stdout, expected.stdout, "{action} stdout");
    assert!(actual.stdout.is_empty(), "{action} produced failure output");
}

/// write one owner-private authorization without replacement semantics.
fn write_private_document(path: &Path, bytes: &[u8]) {
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(path)
        .expect("create authorization fixture");
    file.write_all(bytes).expect("write authorization fixture");
}

/// disposable authorization document root.
struct FixtureRoot {
    path: PathBuf,
}

impl FixtureRoot {
    /// create one unique process-owned temporary root.
    fn new() -> Self {
        let sequence = NEXT_FIXTURE.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!(
            "weather-native-confirmation-export-differential-{}-{sequence}",
            std::process::id()
        ));
        fs::create_dir(&path).expect("create confirmation export fixture root");
        Self { path }
    }
}

impl Drop for FixtureRoot {
    /// remove only this test's process-owned temporary tree.
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.path);
    }
}
