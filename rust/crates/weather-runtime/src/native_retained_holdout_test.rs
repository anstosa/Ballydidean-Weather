//! Exact scoring differential against the original retained holdout evaluator.

use std::fs;
use std::io;
use std::os::unix::fs::MetadataExt as _;
use std::path::Path;

use weather_contracts::JsonValue;

use crate::api_forecast_model_projection::project_candidate_v2;
use crate::native_retained_holdout::build_retained_holdout_report;
use crate::native_retained_holdout_ledger::burn_retained_holdout;
use crate::native_retained_snapshot_input_test::{
    retained_oracle, retained_oracle_with_arguments, retained_scratch,
};
use crate::{
    ApiMaintenanceShadowEvidenceValues, NativeModelEvidenceValues, NativeRetainedEvidenceSelection,
    build_native_retained_bundle, evaluate_and_promote_native_retained_snapshot,
    promote_native_retained_evidence, retained_holdout_pair_value,
    retained_holdout_qualification_gates, score_native_retained_holdout_rows,
    stage_native_retained_bundle, verify_native_retained_evidence,
};

/// Preserve source decimal values without serde's optional floating-point decoder.
fn original_json(value: &serde_json::Value) -> JsonValue {
    NativeModelEvidenceValues::new()
        .decode_shadow_json(&serde_json::to_vec(value).unwrap())
        .expect("original retained evidence JSON")
}

/// Compare every aggregate, slice, bound, and gate on a sparse original calendar.
#[test]
fn retained_holdout_scores_match_original_node() {
    let (_scratch, oracle) = retained_oracle("retained-holdout-native-oracle.mjs");
    let candidate =
        project_candidate_v2(&original_json(&oracle["candidate"])).expect("original candidate");
    let rows = oracle["rows"]
        .as_array()
        .unwrap()
        .iter()
        .map(original_json)
        .collect::<Vec<_>>();
    let scored = score_native_retained_holdout_rows(
        &candidate,
        &rows,
        oracle["marker"]["startLocalDate"].as_str().unwrap(),
        oracle["marker"]["endLocalDate"].as_str().unwrap(),
    )
    .expect("score the admitted frozen candidate");
    let [pair] = scored.as_slice() else {
        panic!("exactly one original pair");
    };
    let actual = NativeModelEvidenceValues::new()
        .encode_shadow_sorted_json(&retained_holdout_pair_value(pair))
        .unwrap();
    let expected = oracle["pair"].as_str().unwrap();
    assert_eq!(std::str::from_utf8(&actual).unwrap(), expected);
    let expected = oracle["gates"].as_array().unwrap();
    assert_eq!(expected.len(), 7);
    // check the original contract order as well as individual outcomes
    for ((name, passed), gate) in retained_holdout_qualification_gates(&candidate, pair, true, true)
        .into_iter()
        .zip(expected)
    {
        assert_eq!(name, gate["name"].as_str().unwrap());
        assert_eq!(passed, gate["passed"].as_bool().unwrap());
    }

    let values = NativeModelEvidenceValues::new();
    let preregistration = original_json(&oracle["preregistration"]);
    let clock = oracle["marker"]["accessedAtUtc"].as_str().unwrap();
    let native_root = Path::new(oracle["nativeLedgerRoot"].as_str().unwrap());
    let node_root = Path::new(oracle["nodeLedgerRoot"].as_str().unwrap());
    let marker = burn_retained_holdout(native_root, &candidate, &preregistration, clock)
        .expect("append, sync and read back the native holdout marker");
    let ledger = std::fs::read(native_root.join("ledger.jsonl")).unwrap();
    assert_eq!(ledger, oracle["markerBytes"].as_str().unwrap().as_bytes());
    assert!(!native_root.join("ledger.lock").exists());

    let report = build_retained_holdout_report(&values, &candidate, &marker, &scored).unwrap();
    assert_eq!(
        values.encode_shadow_sorted_json(&report).unwrap(),
        oracle["evaluation"].as_str().unwrap().as_bytes(),
    );
    // prove the native writer can read and refuse the duplicate from either ledger
    for root in [native_root, node_root] {
        assert!(
            matches!(burn_retained_holdout(root, &candidate, &preregistration, clock),
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists)
        );
        assert_eq!(std::fs::read(root.join("ledger.jsonl")).unwrap(), ledger);
        assert!(!root.join("ledger.lock").exists());
    }
}

/// Exercise both real retained evaluators through replica staging and lifecycle publication.
#[test]
fn retained_snapshot_promotion_matches_original_node() {
    let primary_device = fs::metadata(std::env::temp_dir()).unwrap().dev();
    let other_parent = [Path::new("/dev/shm"), Path::new("/tmp")]
        .into_iter()
        .find(|path| fs::metadata(path).is_ok_and(|meta| meta.dev() != primary_device))
        .expect("native Linux parity runner has a separate bounded fixture filesystem");
    let alternate = retained_scratch(other_parent);
    let (_scratch, oracle) =
        retained_oracle_with_arguments("retained-promotion-native-oracle.mjs", &[alternate.path()]);
    let primary = Path::new(oracle["nativePrimary"].as_str().unwrap());
    let secondary = Path::new(oracle["nativeSecondary"].as_str().unwrap());
    let node_primary = Path::new(oracle["nodePrimary"].as_str().unwrap());
    let now = oracle["fixedInstant"].as_str().unwrap();
    let sha = oracle["snapshotSha"].as_str().unwrap();
    let (code, result) =
        evaluate_and_promote_native_retained_snapshot(primary, secondary, sha, || {
            Some(now.to_owned())
        })
        .expect("promote the exact retained snapshot using native readers and independent devices");
    assert_eq!(code, 0);
    let expected = oracle["result"].as_str().unwrap().as_bytes();
    // avoid logging the entire phase trace for one mismatching bounded result
    if result != expected {
        let actual: serde_json::Value = serde_json::from_slice(&result).unwrap();
        let original: serde_json::Value = serde_json::from_slice(expected).unwrap();
        let positions = actual["accessTrace"].as_array().unwrap();
        let original_positions = original["accessTrace"].as_array().unwrap();
        assert_eq!(positions.len(), original_positions.len());
        // pinpoint the first phase trace difference before comparing sealed identities
        for (actual, expected) in positions.iter().zip(original_positions) {
            assert_eq!(actual, expected);
        }
        for key in [
            "candidateArtifactSha256",
            "evaluationReportSha256",
            "qualificationReceiptSha256",
            "contractVersion",
            "state",
        ] {
            assert_eq!(actual[key], original[key], "{key}");
        }
        panic!("retained result canonical encoding differs");
    }
    assert_eq!(
        fs::read(primary.join("ledger.jsonl")).unwrap(),
        fs::read(node_primary.join("ledger.jsonl")).unwrap(),
    );
    // compare the full independent evidence graph through the immutable named objects
    for kind in [
        "candidate",
        "development-report",
        "evaluation-report",
        "holdout-access-marker",
        "preregistration",
        "qualification-receipt",
        "snapshot-manifest",
    ] {
        let directory = node_primary.join("objects").join(kind);
        let mut files = fs::read_dir(&directory).unwrap();
        let entry = files.next().unwrap().unwrap();
        assert!(files.next().is_none());
        let expected = fs::read(entry.path()).unwrap();
        assert_eq!(
            fs::read(primary.join("objects").join(kind).join(entry.file_name())).unwrap(),
            expected
        );
        assert_eq!(
            fs::read(
                secondary
                    .join("independent-copy")
                    .join(kind)
                    .join(entry.file_name())
            )
            .unwrap(),
            expected
        );
    }
    let receipt = oracle["qualificationSha"].as_str().unwrap();
    let node_secondary = Path::new(oracle["nodeSecondary"].as_str().unwrap());
    // admit both generations' durable evidence and produce the same serving bundle
    for (source, copy) in [(primary, secondary), (node_primary, node_secondary)] {
        assert_eq!(
            verify_native_retained_evidence(source, copy, receipt).unwrap(),
            oracle["verified"].as_str().unwrap().as_bytes(),
        );
        assert_eq!(
            build_native_retained_bundle(source, copy, receipt).unwrap(),
            oracle["bundle"].as_str().unwrap().as_bytes(),
        );
    }
    let ids = &oracle["ids"];
    let selection = NativeRetainedEvidenceSelection {
        candidate_sha: ids["candidateArtifactSha256"].as_str().unwrap(),
        report_sha: ids["evaluationReportSha256"].as_str().unwrap(),
        receipt_sha: receipt,
    };
    let manual = Path::new(oracle["manualPrimary"].as_str().unwrap());
    assert!(!manual.join("objects").exists());
    let promoted = promote_native_retained_evidence(manual, node_secondary, &selection).unwrap();
    let mut expected: serde_json::Value =
        serde_json::from_str(oracle["verified"].as_str().unwrap()).unwrap();
    expected["state"] = "promoted".into();
    assert_eq!(
        expected,
        serde_json::from_slice::<serde_json::Value>(&promoted).unwrap()
    );
    assert_eq!(
        fs::read(manual.join("ledger.jsonl")).unwrap(),
        fs::read(node_primary.join("ledger.jsonl")).unwrap()
    );
    assert!(!manual.join("ledger.lock").exists());

    let expected_staged = &oracle["staged"];
    let bundle_sha = expected_staged["bundleSha256"].as_str().unwrap();
    let bundle_path = manual
        .join(".weather-models/bundle-staging")
        .join(format!("sha256-{bundle_sha}.json"));
    assert!(!bundle_path.exists());
    // staging is idempotent and never activates a registry
    for _ in 0..2 {
        let staged =
            stage_native_retained_bundle(manual, node_secondary, manual, &selection).unwrap();
        let mut expected = expected_staged.clone();
        expected["outputPath"] = bundle_path.to_str().unwrap().into();
        assert_eq!(
            expected,
            serde_json::from_slice::<serde_json::Value>(&staged).unwrap()
        );
        assert_eq!(
            fs::read(&bundle_path).unwrap(),
            oracle["bundle"].as_str().unwrap().as_bytes()
        );
    }
    assert!(
        !manual
            .join(".weather-models/bundle-staging/registry.json")
            .exists()
    );
    // verification is read-only even when an expected replica control is missing
    let manifest = secondary
        .join("independent-copy/snapshots")
        .join(format!("sha256-{sha}"))
        .join("manifest.sha256");
    fs::remove_file(&manifest).unwrap();
    assert!(verify_native_retained_evidence(primary, secondary, receipt).is_err());
    assert!(!manifest.exists());
    assert!(!primary.join("ledger.lock").exists());
}
