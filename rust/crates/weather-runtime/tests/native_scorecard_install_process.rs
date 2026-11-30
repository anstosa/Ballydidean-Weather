//! Read-only process differential for native scorecard installation admission.

#![cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]

#[path = "support/node_process_oracle.rs"]
mod node_process_oracle;

#[test]
// run the actual native process against the original parser and raw digest projection
fn native_scorecard_install_process_matches_original_admission() {
    node_process_oracle::compare(
        "rust/crates/weather-runtime/tests/scorecard-install-node-oracle.mjs",
        env!("CARGO_BIN_EXE_weather-evidence"),
    );
}
