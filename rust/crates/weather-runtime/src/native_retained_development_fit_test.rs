//! Positive pre-holdout candidate, folds and preregistration through native retained input.

use std::path::Path;

use serde_json::Value;

use crate::native_retained_snapshot_input_test::retained_oracle;
use crate::{
    NativeRetainedDevelopmentFit, RetainedSnapshotInput, admit_retained_snapshot_input,
    fit_native_retained_development, prepare_native_retained_development,
};

/// Compare the actual positive fit with the original compiled evaluator's complete output.
#[test]
fn retained_development_fit_matches_original_node() {
    let (_scratch, oracle) = retained_oracle("retained-development-fit-native-oracle.mjs");
    let root = Path::new(oracle["root"].as_str().unwrap());
    let path = Path::new(oracle["path"].as_str().unwrap());
    let RetainedSnapshotInput::Development(snapshot) =
        admit_retained_snapshot_input(root, path).expect("admit positive retained snapshot")
    else {
        panic!("positive snapshot did not enter development");
    };
    let development = prepare_native_retained_development(snapshot).expect("read training only");
    let NativeRetainedDevelopmentFit::Fitted(fit) =
        fit_native_retained_development(&development).expect("fit admitted retained development")
    else {
        panic!("positive fixture did not qualify a pair");
    };
    assert_eq!(
        fit.candidate.exportManifestSha256,
        path.file_name().unwrap().to_str().unwrap()
    );
    assert!(!fit.candidate.coefficients.is_empty());
    assert_eq!(
        fit.development_report.folds.len(),
        5 * fit.candidate.enabledMetricBands.len()
    );
    let expected = oracle["fit"].as_str().unwrap().as_bytes();
    // identify the first numerical or binding difference rather than dumping the candidate
    if fit.canonical_fit != expected {
        let actual = serde_json::from_slice(&fit.canonical_fit).expect("native fit JSON");
        let original = serde_json::from_slice(expected).expect("original fit JSON");
        panic!(
            "retained fit byte mismatch: {}",
            first_difference(&actual, &original, "$")
                .unwrap_or_else(|| "canonical encoding".to_owned())
        );
    }
    println!(
        "{} fitted metric pairs; {} development folds; exact candidate/report/preregistration/lineage; no holdout access",
        fit.candidate.enabledMetricBands.len(),
        fit.development_report.folds.len()
    );
}

/// Locate the earliest differing original field for a precise regression diagnostic.
fn first_difference(actual: &Value, expected: &Value, path: &str) -> Option<String> {
    // skip equal subtrees before descending into ordered objects and arrays
    if actual == expected {
        return None;
    }
    match (actual, expected) {
        (Value::Object(a), Value::Object(b)) => {
            // report the first field mismatch or missing field in canonical lexical order
            for (key, value) in b {
                let next = format!("{path}.{key}");
                let Some(found) = a.get(key) else {
                    return Some(format!("{next} missing"));
                };
                // retain the most useful leaf value, not a whole model document
                if let Some(difference) = first_difference(found, value, &next) {
                    return Some(difference);
                }
            }
        }
        (Value::Array(a), Value::Array(b)) => {
            // preserve the original order of any differing coefficients or fold entries
            for (index, (actual, expected)) in a.iter().zip(b).enumerate() {
                let next = format!("{path}[{index}]");
                // retain the paired leaf when both sides exist
                if let Some(difference) = first_difference(actual, expected, &next) {
                    return Some(difference);
                }
            }
            return Some(format!("{path}: {} entries, original {}", a.len(), b.len()));
        }
        _ => return Some(format!("{path}: {actual}, original {expected}")),
    }
    Some(format!("{path}: unexpected object keys"))
}
