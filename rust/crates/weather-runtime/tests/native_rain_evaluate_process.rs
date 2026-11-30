//! File-only differential through the installed native command and original Node verifiers.

#![cfg(all(
    feature = "node-zlib-candidate",
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]

#[path = "support/node_process_oracle.rs"]
mod node_process_oracle;

// compare the actual native command with the compiled Node oracle
#[test]
fn native_rain_evaluate_process_matches_original() {
    node_process_oracle::compare(
        "rust/crates/weather-runtime/tests/rain-evaluate-node-oracle.mjs",
        env!("CARGO_BIN_EXE_weather-rain-evaluate"),
    );
}
