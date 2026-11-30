//! Differential of real phase-scoped retained files and normalized model input.

use std::fs::{self, DirBuilder};
use std::io::{self, Read};
use std::os::unix::fs::DirBuilderExt as _;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

use weather_contracts::JsonValue;

use crate::{
    MaintenanceCanonicalJson, NativeWirePrimitives, RetainedSnapshotInput,
    admit_retained_snapshot_input,
};

pub(super) struct OwnedScratch(PathBuf);

impl OwnedScratch {
    /// Borrow this test's exclusively owned scratch root.
    pub(super) fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for OwnedScratch {
    /// Remove only the directory this test created exclusively.
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).expect("remove exact retained snapshot oracle fixture");
    }
}

/// Create one exclusive temporary fixture under a chosen backing filesystem.
pub(super) fn retained_scratch(parent: &Path) -> OwnedScratch {
    let parent = fs::canonicalize(parent).expect("canonical local scratch parent");
    let mut nonce = [0; 16];
    getrandom::fill(&mut nonce).expect("fixture nonce");
    let root = parent.join(format!(
        "weather-retained-native-input-{:032x}",
        u128::from_ne_bytes(nonce)
    ));
    DirBuilder::new()
        .mode(0o700)
        .create(&root)
        .expect("exclusive retained snapshot oracle fixture");
    OwnedScratch(root)
}

/// Generate retained files and original Node results in a private scratch directory.
pub(super) fn retained_oracle(script: &str) -> (OwnedScratch, serde_json::Value) {
    retained_oracle_with_arguments(script, &[])
}

/// Supply only test-owned additional paths to the original retained evaluator.
pub(super) fn retained_oracle_with_arguments(
    script: &str,
    arguments: &[&Path],
) -> (OwnedScratch, serde_json::Value) {
    let scratch = retained_scratch(&std::env::temp_dir());
    let repository = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let mut child = Command::new("node")
        .args(["--max-old-space-size=768", "--max-semi-space-size=8"])
        .arg(
            repository
                .join("packages/forecast-adjustment/test")
                .join(script),
        )
        .arg(scratch.path())
        .args(arguments)
        .current_dir(repository)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("execute original retained snapshot evaluator");
    let stdout = child.stdout.take().unwrap();
    let stderr = child.stderr.take().unwrap();
    let stdout = thread::spawn(move || read_oracle_output(stdout));
    let stderr = thread::spawn(move || read_oracle_output(stderr));
    let deadline = Instant::now() + Duration::from_secs(120);
    let status_path = format!("/proc/{}/status", child.id());
    let mut refusal = None;
    // monitor the actual Node child rather than relying on its JavaScript heap limit alone
    let status = loop {
        // reap only the owned child when it terminates
        if let Some(status) = child.try_wait().expect("observe retained oracle") {
            break status;
        }
        let rss_kib = fs::read_to_string(&status_path).ok().and_then(|status| {
            status
                .lines()
                .find_map(|line| line.strip_prefix("VmRSS:"))?
                .split_whitespace()
                .next()?
                .parse::<u64>()
                .ok()
        });
        refusal = match rss_kib {
            Some(rss) if rss >= 2_621_440 => {
                Some(format!("resident memory limit reached: {rss} KiB"))
            }
            _ if Instant::now() >= deadline => Some("runtime limit reached".to_owned()),
            _ => None,
        };
        // stop only this child and drain its diagnostics on any fixture resource refusal
        if refusal.is_some() {
            let _ = child.kill();
            break child.wait().expect("reap retained oracle");
        }
        thread::sleep(Duration::from_millis(100));
    };
    let stdout = stdout.join().unwrap().unwrap();
    let stderr = stderr.join().unwrap().unwrap();
    assert!(
        status.success() && refusal.is_none(),
        "original retained snapshot evaluator exited with {status}: {}; {}",
        refusal.as_deref().unwrap_or("child error"),
        String::from_utf8_lossy(&stderr)
    );
    // retain bounded process phase witnesses in the focused test receipt
    if !stderr.is_empty() {
        eprint!("{}", String::from_utf8_lossy(&stderr));
    }
    let expected: serde_json::Value =
        serde_json::from_slice(&stdout).expect("canonical retained input oracle");

    (scratch, expected)
}

/// Drain an oracle pipe without unbounded test output allocation.
fn read_oracle_output(output: impl Read) -> io::Result<Vec<u8>> {
    let mut bytes = Vec::new();
    output.take(8 * 1024 * 1024).read_to_end(&mut bytes)?;
    Ok(bytes)
}

/// Compare the real predecessor's report, trace and admitted training rows.
#[test]
fn retained_snapshot_input_matches_original_node() {
    let (_scratch, expected) = retained_oracle("retained-input-native-oracle.mjs");
    let RetainedSnapshotInput::ManifestInsufficient { canonical_report } =
        admit_retained_snapshot_input(
            PathBuf::from(expected["short"]["root"].as_str().unwrap()).as_path(),
            PathBuf::from(expected["short"]["path"].as_str().unwrap()).as_path(),
        )
        .expect("admit short snapshot")
    else {
        panic!("short control metadata must refuse without opening an absent member");
    };
    assert_eq!(
        canonical_report,
        expected["short"]["stdout"].as_str().unwrap().as_bytes()
    );

    let development = &expected["development"];
    let root = PathBuf::from(development["root"].as_str().unwrap());
    let path = PathBuf::from(development["path"].as_str().unwrap());
    let RetainedSnapshotInput::Development(snapshot) =
        admit_retained_snapshot_input(&root, &path).expect("admit potentially sufficient manifest")
    else {
        panic!("enough manifest dates must enter final training");
    };
    let mut rows = Vec::new();
    let receipt = snapshot
        .read_final_training(|row| {
            rows.push(row);
            Ok(())
        })
        .expect("verify exactly the retained development members");
    assert_eq!(receipt.training_start, "2025-09-01");
    assert_eq!(receipt.training_end, "2026-08-31");
    assert_eq!(receipt.row_count, 663);
    assert_eq!(
        receipt.snapshot_manifest_sha256.as_str(),
        path.file_name().unwrap().to_str().unwrap()
    );
    assert_eq!(
        receipt.access_trace,
        development["trace"]
            .as_array()
            .unwrap()
            .iter()
            .map(|value| value.as_str().unwrap())
            .collect::<Vec<_>>()
    );
    let encoded = NativeWirePrimitives::new()
        .encode_canonical_json(&JsonValue::Array(rows))
        .expect("encode exact normalized retained rows");
    assert_eq!(encoded.len(), development["rows"].as_str().unwrap().len());
    // compare complete normalized bytes without printing hundreds of model rows on a failure
    assert!(
        encoded == development["rows"].as_str().unwrap().as_bytes(),
        "normalized retained rows differ from Node"
    );
    println!(
        "short control matched exactly; {} rows, {} trace entries; no reads outside final training",
        receipt.row_count,
        receipt.access_trace.len()
    );
}
