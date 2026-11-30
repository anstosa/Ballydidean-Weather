//! actual-process differential for the three owner result projections.

#![cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]

use std::io::Write;
use std::process::{Command, Output, Stdio};

use weather_edge::ArchiveWirePrimitives;
use weather_runtime::NativeWirePrimitives;

#[path = "support/native_owner_operation_result_fixture.rs"]
mod fixture;

/// compare exact canonical stdout and status for every closed owner result kind.
#[test]
fn native_owner_operation_results_match_node_processes() {
    let cases = [
        ("access", fixture::access_result()),
        ("terminal", fixture::terminal_result()),
        ("retire", fixture::retirement_result()),
    ];

    // exercise every closed result grammar through both actual executables
    for (kind, input) in cases {
        let value = NativeWirePrimitives
            .decode_json(&input)
            .expect("decode owner result fixture");
        let canonical = NativeWirePrimitives
            .encode_sorted_json(&value)
            .expect("canonical owner result fixture");
        assert_ne!(input, canonical, "{kind} fixture must be noncanonical");

        let node = run_node(kind, &input);
        let native = run_native(kind, &input);
        assert!(
            node.status.success(),
            "Node {kind}: {}",
            String::from_utf8_lossy(&node.stderr)
        );
        assert!(
            native.status.success(),
            "native {kind}: {}",
            String::from_utf8_lossy(&native.stderr)
        );
        assert_eq!(node.stdout, canonical, "{kind} canonical stdout");
        assert_eq!(native.stdout, node.stdout, "{kind} stdout");
    }
}

/// run one original Node owner-result projection with exact stdin bytes.
fn run_node(kind: &str, input: &[u8]) -> Output {
    let repository = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let mut command = Command::new("node");
    command
        .arg(repository.join("deploy/scripts/adjustment-evaluation-package.mjs"))
        .arg("owner-operation-result-v3")
        .arg(kind);
    run_with_input(command, input)
}

/// run one native owner-result projection with exact stdin bytes.
fn run_native(kind: &str, input: &[u8]) -> Output {
    let mut command = Command::new(env!("CARGO_BIN_EXE_weather-evidence"));
    command.arg("owner-operation-result-v3").arg(kind);
    run_with_input(command, input)
}

/// complete one child process after closing its fixture stdin.
fn run_with_input(mut command: Command, input: &[u8]) -> Output {
    let mut child = command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("spawn owner result command");
    child
        .stdin
        .take()
        .expect("owner result stdin")
        .write_all(input)
        .expect("write owner result stdin");
    child
        .wait_with_output()
        .expect("finish owner result command")
}
