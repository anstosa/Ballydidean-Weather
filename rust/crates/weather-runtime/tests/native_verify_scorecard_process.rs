//! File-only differential through the dedicated native and original scorecard verifiers.

#![cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]

#[path = "support/node_process_oracle.rs"]
mod node_process_oracle;

// compare the actual native command with the compiled Node oracle
#[test]
fn native_verify_scorecard_process_matches_original() {
    node_process_oracle::compare(
        "rust/crates/weather-runtime/tests/verify-scorecard-node-oracle.mjs",
        env!("CARGO_BIN_EXE_weather-verify-scorecard"),
    );
}
