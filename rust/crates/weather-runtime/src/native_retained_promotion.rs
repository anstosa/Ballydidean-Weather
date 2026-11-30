//! Complete one retained fit through verified redundant evidence and a durable promotion record.

use std::io;
use std::path::Path;

use weather_contracts::{
    ForecastAdjustmentCandidateV2, ForecastAdjustmentQualificationReceiptV2ContractVersionLiteral,
    JsonValue,
};
use weather_worker::wind_maintenance_development::RetainedHoldoutPair;

use crate::api_shadow_legacy_values::{canonical_clock, hash_field};
use crate::maintenance_canonical_json::field;
use crate::native_retained_replica::{
    replicate_retained_snapshot, require_distinct_device, store_evidence_bytes,
};
use crate::native_snapshot_files::invalid;
use crate::wind_maintenance_candidate::{metric_bands, seal_object, training_provenance};
use crate::wind_maintenance_material::{metric_band, object, text};
use crate::{
    ApiMaintenanceShadowEvidenceValues, NativeModelEvidenceValues, NativeRetainedDevelopmentFit,
    NativeRetainedEvidenceSelection, RetainedSnapshotInput, admit_retained_snapshot_input,
    evaluate_native_retained_holdout, fit_native_retained_development,
    prepare_native_retained_development, promote_native_retained_evidence,
    retained_holdout_qualification_gates,
};

const INDEPENDENT_COPY: &str = "independent_content_addressed_copy";

/// Run the original retained evaluator on an exact snapshot under the two admitted roots.
pub fn evaluate_and_promote_native_retained_snapshot(
    evidence_root: &Path,
    redundancy_root: &Path,
    snapshot_sha256: &str,
    mut canonical_now: impl FnMut() -> Option<String>,
) -> io::Result<(u8, Vec<u8>)> {
    crate::maintenance_canonical_json::valid_hash(snapshot_sha256)
        .then_some(())
        .ok_or_else(invalid)?;
    let snapshot_root = evidence_root.join("snapshots").join(snapshot_sha256);
    let snapshot = match admit_retained_snapshot_input(evidence_root, &snapshot_root)? {
        RetainedSnapshotInput::ManifestInsufficient { canonical_report } => {
            return Ok((2, canonical_report));
        }
        RetainedSnapshotInput::Development(snapshot) => snapshot,
    };
    let development = prepare_native_retained_development(snapshot)?;
    let fit = match fit_native_retained_development(&development)? {
        NativeRetainedDevelopmentFit::Insufficient { canonical_report } => {
            return Ok((2, canonical_report));
        }
        NativeRetainedDevelopmentFit::Fitted(fit) => fit,
    };
    let mut trace = development.receipt().access_trace.clone();
    // drop the training population before opening the held-out partition
    drop(development);
    let RetainedSnapshotInput::Development(snapshot) =
        admit_retained_snapshot_input(evidence_root, &snapshot_root)?
    else {
        return Err(invalid());
    };
    let accessed_at = canonical_now().ok_or_else(invalid)?;
    let holdout = evaluate_native_retained_holdout(
        snapshot,
        &fit,
        evidence_root,
        redundancy_root,
        &accessed_at,
    )?;
    // retain the initial control reads just once in the compatible result trace
    trace.extend(
        holdout
            .access_trace
            .into_iter()
            .skip_while(|entry| entry != "candidate_and_preregistration_verified"),
    );

    let values = NativeModelEvidenceValues::new();
    let fit_doc = values
        .decode_shadow_json(&fit.canonical_fit)
        .ok_or_else(invalid)?;
    let candidate = &fit.candidate;
    let report_sha =
        hash_field(&holdout.evaluation_report, "evaluationReportSha256").ok_or_else(invalid)?;
    let marker_sha = hash_field(&holdout.marker, "markerSha256").ok_or_else(invalid)?;
    let prereg_sha =
        hash_field(&fit.preregistration, "preregistrationSha256").ok_or_else(invalid)?;

    let snapshot_manifest = replicate_retained_snapshot(
        evidence_root,
        redundancy_root,
        &candidate.exportManifestSha256,
    )?;
    let evidence = StableEvidence {
        values,
        primary: evidence_root,
        secondary: redundancy_root,
    };
    // cover every immutable object before asserting physical evidence redundancy
    for (kind, hash, value) in [
        (
            "snapshot-manifest",
            candidate.exportManifestSha256.as_str(),
            &snapshot_manifest,
        ),
        (
            "development-report",
            candidate.developmentReportSha256.as_str(),
            field(&fit_doc, "developmentReport").ok_or_else(invalid)?,
        ),
        ("preregistration", &prereg_sha, &fit.preregistration),
        ("holdout-access-marker", &marker_sha, &holdout.marker),
        (
            "candidate",
            &candidate.candidateArtifactSha256,
            field(&fit_doc, "candidate").ok_or_else(invalid)?,
        ),
        ("evaluation-report", &report_sha, &holdout.evaluation_report),
    ] {
        evidence.stage(kind, hash, value)?;
    }
    let at = canonical_now().ok_or_else(invalid)?;
    let (attestation, attestation_sha) =
        build_redundancy_attestation(&values, candidate, &report_sha, &at)?;
    store_evidence_bytes(
        evidence_root,
        Path::new("attestations"),
        &attestation_sha,
        &values
            .encode_shadow_sorted_json(&attestation)
            .ok_or_else(invalid)?,
    )?;
    let (receipt, receipt_sha) = build_qualification_receipt(
        &values,
        candidate,
        &holdout.evaluation_report,
        &holdout.scored,
        &attestation_sha,
    )?;
    evidence.stage("qualification-receipt", &receipt_sha, &receipt)?;
    // use the same verified transition as the operator's standalone promotion
    promote_native_retained_evidence(
        evidence_root,
        redundancy_root,
        &NativeRetainedEvidenceSelection {
            candidate_sha: &candidate.candidateArtifactSha256,
            report_sha: &report_sha,
            receipt_sha: &receipt_sha,
        },
    )?;
    trace.push("evidence_promoted".to_owned());
    let result = object([
        (
            "accessTrace",
            JsonValue::Array(trace.iter().map(|entry| text(entry)).collect()),
        ),
        (
            "candidateArtifactSha256",
            text(&candidate.candidateArtifactSha256),
        ),
        (
            "contractVersion",
            text("forecast-adjustment-evidence-result/v1"),
        ),
        ("evaluationReportSha256", text(&report_sha)),
        ("qualificationReceiptSha256", text(&receipt_sha)),
        ("state", text("promoted")),
    ]);
    Ok((
        0,
        values
            .encode_shadow_sorted_json(&result)
            .ok_or_else(invalid)?,
    ))
}

struct StableEvidence<'a> {
    values: NativeModelEvidenceValues,
    primary: &'a Path,
    secondary: &'a Path,
}

impl StableEvidence<'_> {
    /// Stage, re-read and prove each artifact on independent media.
    fn stage(&self, kind: &'static str, hash: &str, value: &JsonValue) -> io::Result<()> {
        let bytes = self
            .values
            .encode_shadow_sorted_json(value)
            .ok_or_else(invalid)?;
        let primary =
            store_evidence_bytes(self.primary, &Path::new("staging").join(kind), hash, &bytes)?;
        let secondary = store_evidence_bytes(
            self.secondary,
            &Path::new("independent-copy").join(kind),
            hash,
            &bytes,
        )?;
        require_distinct_device(&primary, &secondary)?;
        Ok(())
    }
}

/// Bind a verified copy to the same immutable candidate and report.
pub(super) fn build_redundancy_attestation(
    values: &NativeModelEvidenceValues,
    candidate: &ForecastAdjustmentCandidateV2,
    report_sha: &str,
    verified_at: &str,
) -> io::Result<(JsonValue, String)> {
    let mut doc = object([
        (
            "candidateArtifactSha256",
            text(&candidate.candidateArtifactSha256),
        ),
        (
            "contractVersion",
            text("forecast-adjustment-evidence-redundancy/v1"),
        ),
        ("evaluationReportSha256", text(report_sha)),
        ("status", text(INDEPENDENT_COPY)),
        ("verifiedAtUtc", text(verified_at)),
    ]);
    canonical_clock(values, &doc, "verifiedAtUtc").ok_or_else(invalid)?;
    let hash = seal_object(values, &mut doc, "attestationSha256").map_err(|_| invalid())?;
    Ok((doc, hash))
}

/// Build the original ordered qualification receipt after independently checking the fit and copy.
pub(super) fn build_qualification_receipt(
    values: &NativeModelEvidenceValues,
    candidate: &ForecastAdjustmentCandidateV2,
    report: &JsonValue,
    scored: &[RetainedHoldoutPair],
    attestation_sha: &str,
) -> io::Result<(JsonValue, String)> {
    let mut passed = true;
    let mut gates = Vec::with_capacity(scored.len() * 7);
    // pair-major qualification uses the original frozen gate order and reason codes
    for pair in scored {
        for (name, outcome) in retained_holdout_qualification_gates(candidate, pair, true, true) {
            passed &= outcome;
            gates.push(object([
                ("metricBand", metric_band(&pair.pair)),
                ("name", text(name)),
                ("passed", JsonValue::Boolean(outcome)),
                (
                    "reasonCode",
                    if outcome {
                        JsonValue::Null
                    } else {
                        text("qualification_failed")
                    },
                ),
            ]));
        }
    }
    let report_sha = hash_field(report, "evaluationReportSha256").ok_or_else(invalid)?;
    let marker_sha = hash_field(report, "holdoutAccessMarkerSha256").ok_or_else(invalid)?;
    let prereg_sha = hash_field(report, "preregistrationSha256").ok_or_else(invalid)?;
    let mut receipt = object([
        (
            "candidateArtifactSha256",
            text(&candidate.candidateArtifactSha256),
        ),
        (
            "contractVersion",
            text(ForecastAdjustmentQualificationReceiptV2ContractVersionLiteral::WIRE_VALUE),
        ),
        (
            "enabledMetricBands",
            metric_bands(&candidate.enabledMetricBands),
        ),
        ("evaluationEpochId", text(&candidate.evaluationEpochId)),
        ("evaluationReportSha256", text(&report_sha)),
        (
            "evidenceRedundancy",
            object([
                ("attestationSha256", text(attestation_sha)),
                ("status", text(INDEPENDENT_COPY)),
                ("verified", JsonValue::Boolean(true)),
            ]),
        ),
        ("gates", JsonValue::Array(gates)),
        ("holdoutAccessMarkerSha256", text(&marker_sha)),
        (
            "lifecycleState",
            text(if passed { "qualified" } else { "rejected" }),
        ),
        ("passed", JsonValue::Boolean(passed)),
        ("preregistrationSha256", text(&prereg_sha)),
        (
            "trainingProvenance",
            training_provenance(&candidate.trainingProvenance),
        ),
    ]);
    let hash =
        seal_object(values, &mut receipt, "qualificationReceiptSha256").map_err(|_| invalid())?;
    Ok((receipt, hash))
}
