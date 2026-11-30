//! actual-process differential for the three rolling maintenance ledgers.

#![cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]

use std::io::Write;
use std::process::{Command, Output, Stdio};

#[path = "support/native_maintenance_database_ledger_fixture.rs"]
mod fixture;

/// compare exact canonical ledger bytes through both actual command processes.
#[test]
fn native_maintenance_database_ledger_process_matches_node() {
    let fixtures = fixture::projection_fixtures();
    assert_eq!(fixtures.len(), 3);

    // exercise every admitted rolling generation through both executables
    for fixture in fixtures {
        let node = run_node(&fixture.input);
        let native = run_native(&fixture.input);
        assert!(
            node.status.success(),
            "Node generation {}: {}",
            fixture.generation,
            String::from_utf8_lossy(&node.stderr)
        );
        assert!(
            native.status.success(),
            "native generation {}: {}",
            fixture.generation,
            String::from_utf8_lossy(&native.stderr)
        );
        assert_eq!(
            node.stdout, fixture.expected,
            "generation {} Node stdout",
            fixture.generation
        );
        assert_eq!(
            native.stdout, fixture.expected,
            "generation {} native stdout",
            fixture.generation
        );
    }
}

/// run the original Node ledger CLI with one exact database envelope.
fn run_node(input: &[u8]) -> Output {
    let mut command = Command::new("node");
    command
        .arg(fixture::repository_root().join("deploy/scripts/adjustment-evaluation-package.mjs"))
        .arg("project-maintenance-ledger-v3");
    run_with_input(command, input)
}

/// run the native ledger CLI with one exact database envelope.
fn run_native(input: &[u8]) -> Output {
    let mut command = Command::new(env!("CARGO_BIN_EXE_weather-evidence"));
    command.arg("project-maintenance-ledger-v3");
    run_with_input(command, input)
}

/// complete one child process after closing its fixture stdin.
fn run_with_input(mut command: Command, input: &[u8]) -> Output {
    let mut child = command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("spawn maintenance ledger command");
    child
        .stdin
        .take()
        .expect("maintenance ledger stdin")
        .write_all(input)
        .expect("write maintenance ledger stdin");
    child
        .wait_with_output()
        .expect("finish maintenance ledger command")
}
