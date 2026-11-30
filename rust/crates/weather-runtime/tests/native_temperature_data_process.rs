//! File-only differential through the native and original temperature-data commands.

#![cfg(all(
    feature = "node-zlib-candidate",
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]

#[path = "support/node_process_oracle.rs"]
mod node_process_oracle;

// compare the actual native command with the compiled Node oracle
#[test]
fn native_temperature_data_process_matches_original() {
    node_process_oracle::compare(
        "rust/crates/weather-runtime/tests/temperature-data-node-oracle.mjs",
        env!("CARGO_BIN_EXE_weather-temperature-data"),
    );
}
