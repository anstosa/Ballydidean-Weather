//! File-only differential through the actual native snapshot evaluator.

#![cfg(target_os = "linux")]

#[path = "support/node_process_oracle.rs"]
mod node_process_oracle;

/// Compare native process output with the original compiled evaluator.
#[test]
fn native_snapshot_evaluation_process_matches_original() {
    node_process_oracle::compare(
        "packages/forecast-adjustment/test/snapshot-evaluate-native-oracle.mjs",
        env!("CARGO_BIN_EXE_weather-snapshot-evaluate"),
    );
}
