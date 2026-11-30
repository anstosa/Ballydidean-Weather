//! actual-process differential through the shared native five-verb dispatcher.

#![cfg(all(
    feature = "node-zlib-candidate",
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]

#[path = "support/node_process_oracle.rs"]
mod node_process_oracle;

// compare the actual native command with the compiled Node oracle
#[test]
fn shared_native_performance_process_matches_every_original_command() {
    node_process_oracle::compare(
        "rust/crates/weather-runtime/tests/shared-performance-node-oracle.mjs",
        env!("CARGO_BIN_EXE_weather-performance"),
    );
}
