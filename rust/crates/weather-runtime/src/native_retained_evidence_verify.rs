//! Read-only validation of an existing retained forecast evidence graph and its replica.

use std::io;
use std::path::Path;

use weather_contracts::{
    DevelopmentLosoFoldResultV1, DevelopmentLosoFoldResultV1ContractVersionLiteral,
    DevelopmentLosoFoldResultV1FoldEnum, ForecastAdjustmentCandidateV2,
    ForecastAdjustmentDevelopmentReportV1ContractVersionLiteral,
    ForecastAdjustmentRuntimeBundleV2ContractVersionLiteral, ForecastObservationProviderFamily,
    ForecastObservationStationKey, JsonValue, retained_forecast_observation::station_catalog,
};
use weather_worker::wind_maintenance_development::{
    validate_wind_development_fold, wind_development_pair_passes,
};

use crate::api_forecast_model_projection::{
    array, project_candidate_v2, project_metric_band, unsigned_enum,
};
use crate::api_shadow_legacy_runtime::verify_legacy_wind_runtime_bundle;
use crate::api_shadow_legacy_values::{
    boolean_field, canonical_clock, canonical_fields_equal, canonical_object_hash_matches,
    hash_field, number_field, text_equals,
};
use crate::maintenance_canonical_json::{exact_keys, field, text as field_text, valid_hash};
use crate::native_retained_holdout_ledger::{
    record_retained_promotion, verify_retained_ledger_record, verify_retained_marker_link,
};
use crate::native_retained_replica::{
    read_retained_evidence_bytes, require_independent_roots, store_evidence_bytes,
    verify_retained_evidence_replica, verify_retained_snapshot_replica,
};
use crate::native_snapshot_files::invalid;
use crate::wind_maintenance_candidate::{digest, seal_object};
use crate::wind_maintenance_material::{object, text};
use crate::{ApiMaintenanceShadowEvidenceValues, NativeModelEvidenceValues};

/// Verify the full durable graph by receipt without opening new holdout rows or writing files.
pub fn verify_native_retained_evidence(
    primary: &Path,
    secondary: &Path,
    receipt_sha: &str,
) -> io::Result<Vec<u8>> {
    let verified =
        read_native_retained_evidence(primary, secondary, receipt_sha, PrimaryStore::Published)?;
    verified.result("verified")
}

/// Build the original serving bundle from durable evidence without writing any registry.
pub fn build_native_retained_bundle(
    primary: &Path,
    secondary: &Path,
    receipt_sha: &str,
) -> io::Result<Vec<u8>> {
    let verified =
        read_native_retained_evidence(primary, secondary, receipt_sha, PrimaryStore::Published)?;
    NativeModelEvidenceValues::new()
        .encode_shadow_sorted_json(&verified.bundle)
        .ok_or_else(invalid)
}

/// The exact three content addresses required by the original operator commands.
pub struct NativeRetainedEvidenceSelection<'a> {
    pub candidate_sha: &'a str,
    pub report_sha: &'a str,
    pub receipt_sha: &'a str,
}

/// Promote a prepared graph without refitting or reburning an existing holdout.
pub fn promote_native_retained_evidence(
    primary: &Path,
    secondary: &Path,
    selection: &NativeRetainedEvidenceSelection<'_>,
) -> io::Result<Vec<u8>> {
    let staged = read_native_retained_evidence(
        primary,
        secondary,
        selection.receipt_sha,
        PrimaryStore::Staging,
    )?;
    staged.require_selection(selection)?;
    let values = NativeModelEvidenceValues::new();
    // publish only the exact verified staged documents and preserve immutable collisions
    for (kind, hash, doc) in staged.documents()? {
        let bytes = values.encode_shadow_sorted_json(doc).ok_or_else(invalid)?;
        store_evidence_bytes(primary, &Path::new("objects").join(kind), hash, &bytes)?;
    }
    record_retained_promotion(primary, &staged.candidate, staged.lifecycle())?;
    verify_native_retained_evidence(primary, secondary, selection.receipt_sha)?;
    staged.result("promoted")
}

/// Stage the serving artifact and its original receipt without activating a registry.
pub fn stage_native_retained_bundle(
    primary: &Path,
    secondary: &Path,
    working_directory: &Path,
    selection: &NativeRetainedEvidenceSelection<'_>,
) -> io::Result<Vec<u8>> {
    let graph = read_native_retained_evidence(
        primary,
        secondary,
        selection.receipt_sha,
        PrimaryStore::Published,
    )?;
    graph.require_selection(selection)?;
    let values = NativeModelEvidenceValues::new();
    let hash = required_hash(&graph.bundle, "bundleSha256")?;
    let bytes = values
        .encode_shadow_sorted_json(&graph.bundle)
        .ok_or_else(invalid)?;
    let output = store_evidence_bytes(
        working_directory,
        Path::new(".weather-models/bundle-staging"),
        &hash,
        &bytes,
    )?;
    values
        .encode_shadow_sorted_json(&object([
            ("bundleSha256", text(&hash)),
            ("candidateArtifactSha256", text(selection.candidate_sha)),
            (
                "contractVersion",
                text("forecast-adjustment-runtime-bundle-staging-result/v1"),
            ),
            ("evaluationReportSha256", text(selection.report_sha)),
            ("outputPath", text(output.to_str().ok_or_else(invalid)?)),
            ("qualificationReceiptSha256", text(selection.receipt_sha)),
        ]))
        .ok_or_else(invalid)
}

#[derive(Clone, Copy)]
enum PrimaryStore {
    Staging,
    Published,
}

impl PrimaryStore {
    /// Resolve a fixed store namespace rather than accepting a caller path fragment.
    const fn directory(self) -> &'static str {
        match self {
            Self::Staging => "staging",
            Self::Published => "objects",
        }
    }
}

type EvidenceDocument<'a> = (&'static str, &'a str, &'a JsonValue);

struct VerifiedEvidence {
    bundle: JsonValue,
    candidate: ForecastAdjustmentCandidateV2,
    report_hash: String,
    receipt_hash: String,
    prereg_hash: String,
    marker_hash: String,
    prereg: JsonValue,
    marker: JsonValue,
    development: JsonValue,
    snapshot: JsonValue,
}

impl VerifiedEvidence {
    /// Reuse the same immutable identities for explicit selection and commit.
    fn require_selection(&self, selection: &NativeRetainedEvidenceSelection<'_>) -> io::Result<()> {
        (self.candidate.candidateArtifactSha256 == selection.candidate_sha
            && self.report_hash == selection.report_sha
            && self.receipt_hash == selection.receipt_sha)
            .then_some(())
            .ok_or_else(invalid)
    }

    /// Bind all seven source objects to the original lifecycle payload.
    fn lifecycle(&self) -> [(&'static str, &str); 7] {
        [
            (
                "candidateArtifactSha256",
                &self.candidate.candidateArtifactSha256,
            ),
            (
                "developmentReportSha256",
                &self.candidate.developmentReportSha256,
            ),
            ("evaluationReportSha256", &self.report_hash),
            ("holdoutAccessMarkerSha256", &self.marker_hash),
            ("preregistrationSha256", &self.prereg_hash),
            ("qualificationReceiptSha256", &self.receipt_hash),
            (
                "snapshotManifestSha256",
                &self.candidate.exportManifestSha256,
            ),
        ]
    }

    /// Expose only the graph's independently verified canonical documents.
    fn documents(&self) -> io::Result<[EvidenceDocument<'_>; 7]> {
        Ok([
            (
                "snapshot-manifest",
                &self.candidate.exportManifestSha256,
                &self.snapshot,
            ),
            (
                "development-report",
                &self.candidate.developmentReportSha256,
                &self.development,
            ),
            ("preregistration", &self.prereg_hash, &self.prereg),
            ("holdout-access-marker", &self.marker_hash, &self.marker),
            (
                "candidate",
                &self.candidate.candidateArtifactSha256,
                field(&self.bundle, "candidate").ok_or_else(invalid)?,
            ),
            (
                "evaluation-report",
                &self.report_hash,
                field(&self.bundle, "evaluationReport").ok_or_else(invalid)?,
            ),
            (
                "qualification-receipt",
                &self.receipt_hash,
                field(&self.bundle, "qualificationReceipt").ok_or_else(invalid)?,
            ),
        ])
    }

    /// Emit the same immutable operator receipt for verified and promoted graphs.
    fn result(&self, state: &str) -> io::Result<Vec<u8>> {
        NativeModelEvidenceValues::new()
            .encode_shadow_sorted_json(&object([
                (
                    "candidateArtifactSha256",
                    text(&self.candidate.candidateArtifactSha256),
                ),
                (
                    "contractVersion",
                    text("forecast-adjustment-evidence-result/v1"),
                ),
                ("evaluationReportSha256", text(&self.report_hash)),
                ("qualificationReceiptSha256", text(&self.receipt_hash)),
                ("state", text(state)),
            ]))
            .ok_or_else(invalid)
    }
}

/// Restore and validate every immutable edge before returning any serving material.
fn read_native_retained_evidence(
    primary: &Path,
    secondary: &Path,
    receipt_sha: &str,
    primary_store: PrimaryStore,
) -> io::Result<VerifiedEvidence> {
    require_independent_roots(primary, secondary)?;
    valid_hash(receipt_sha).then_some(()).ok_or_else(invalid)?;
    let values = NativeModelEvidenceValues::new();
    let receipt = read_object(
        &values,
        primary,
        &Path::new(primary_store.directory()).join("qualification-receipt"),
        receipt_sha,
    )?;
    text_equals(&receipt.doc, "qualificationReceiptSha256", receipt_sha)
        .then_some(())
        .ok_or_else(invalid)?;
    let candidate_hash = required_hash(&receipt.doc, "candidateArtifactSha256")?;
    let report_hash = required_hash(&receipt.doc, "evaluationReportSha256")?;
    let prereg_hash = required_hash(&receipt.doc, "preregistrationSha256")?;
    let marker_hash = required_hash(&receipt.doc, "holdoutAccessMarkerSha256")?;
    let copy = field(&receipt.doc, "evidenceRedundancy").ok_or_else(invalid)?;
    let status = field_text(copy, "status").ok_or_else(invalid)?;
    let store = match status.as_str() {
        "independent_content_addressed_copy" => "independent-copy",
        "restorable_encrypted_backup" => "restored-backup",
        _ => return Err(invalid()),
    };
    let attestation_hash = required_hash(copy, "attestationSha256")?;
    let attestation = read_object(
        &values,
        primary,
        Path::new("attestations"),
        &attestation_hash,
    )?;
    verify_attestation(
        &values,
        &attestation.doc,
        &candidate_hash,
        &report_hash,
        &attestation_hash,
        &status,
    )?;
    let graph = ReadGraph {
        values: &values,
        primary,
        secondary,
        store,
        primary_store,
    };
    let (candidate_doc, report_doc) = (
        graph.read("candidate", &candidate_hash)?,
        graph.read("evaluation-report", &report_hash)?,
    );
    let candidate = project_candidate_v2(&candidate_doc).ok_or_else(invalid)?;
    let development_hash = candidate.developmentReportSha256.as_str();
    let snapshot_hash = candidate.exportManifestSha256.as_str();
    let bundle = build_bundle(&values, candidate_doc, report_doc.clone(), receipt.doc)?;
    // bind the explicitly requested object addresses, not just the embedded bundle graph
    if candidate.candidateArtifactSha256 != candidate_hash
        || !text_equals(&report_doc, "evaluationReportSha256", &report_hash)
    {
        return Err(invalid());
    }
    graph.verify_replica("qualification-receipt", receipt_sha, &receipt.bytes)?;
    let prereg = graph.read("preregistration", &prereg_hash)?;
    let marker = graph.read("holdout-access-marker", &marker_hash)?;
    verify_retained_marker_link(&candidate, &marker, &prereg)?;
    for (document, key, hash) in [
        (&prereg, "preregistrationSha256", prereg_hash.as_str()),
        (&marker, "markerSha256", marker_hash.as_str()),
    ] {
        text_equals(document, key, hash)
            .then_some(())
            .ok_or_else(invalid)?;
    }
    // require every reported time bound to be the one burned by this marker
    for (report_key, marker_key) in [
        ("holdoutEndExclusive", "endExclusive"),
        ("holdoutEndLocalDate", "endLocalDate"),
        ("holdoutStartInclusive", "startInclusive"),
        ("holdoutStartLocalDate", "startLocalDate"),
    ] {
        (field(&report_doc, report_key) == field(&marker, marker_key))
            .then_some(())
            .ok_or_else(invalid)?;
    }
    let development = graph.read("development-report", development_hash)?;
    verify_retained_development_evidence(&values, &candidate, &development).ok_or_else(invalid)?;
    let snapshot = graph.read("snapshot-manifest", snapshot_hash)?;
    let actual = verify_retained_snapshot_replica(primary, secondary, snapshot_hash, store)?;
    canonical_fields_equal(&values, &snapshot, &actual).ok_or_else(invalid)?;
    (digest(&values, &snapshot).map_err(|_| invalid())?.as_str() == snapshot_hash)
        .then_some(())
        .ok_or_else(invalid)?;
    let evidence = VerifiedEvidence {
        bundle,
        candidate,
        report_hash,
        receipt_hash: receipt_sha.to_owned(),
        prereg_hash,
        marker_hash,
        prereg,
        marker,
        development,
        snapshot,
    };
    verify_retained_ledger_record(
        primary,
        &evidence.candidate,
        &evidence.lifecycle(),
        matches!(primary_store, PrimaryStore::Published),
    )?;
    Ok(evidence)
}

/// Re-derive the original five-fold qualification from the immutable development evidence.
pub(super) fn verify_retained_development_evidence(
    values: &NativeModelEvidenceValues,
    candidate: &ForecastAdjustmentCandidateV2,
    doc: &JsonValue,
) -> Option<()> {
    exact_keys(
        doc,
        &[
            "contractVersion",
            "developmentReportSha256",
            "enabledMetricBands",
            "folds",
            "generatedBeforeHoldout",
        ],
    )
    .then_some(())?;
    text_equals(
        doc,
        "contractVersion",
        ForecastAdjustmentDevelopmentReportV1ContractVersionLiteral::WIRE_VALUE,
    )
    .then_some(())?;
    boolean_field(doc, "generatedBeforeHoldout")?.then_some(())?;
    let hash = &candidate.developmentReportSha256;
    text_equals(doc, "developmentReportSha256", hash).then_some(())?;
    canonical_object_hash_matches(values, doc, "developmentReportSha256", hash)?;
    let bands = array(doc, "enabledMetricBands", project_metric_band)?;
    (bands == candidate.enabledMetricBands).then_some(())?;
    let mut folds = array(doc, "folds", project_development_fold)?;
    (folds.len() == bands.len().checked_mul(5)?).then_some(())?;
    // normalize the same pair and fold order as the predecessor's report constructor
    folds.sort_by_key(|fold| {
        (
            bands.iter().position(|pair| pair == &fold.metricBand),
            DevelopmentLosoFoldResultV1FoldEnum::WIRE_VALUES
                .iter()
                .position(|(_, number)| number == &fold.fold),
        )
    });
    for (band, results) in bands.iter().zip(folds.chunks_exact(5)) {
        let five = results.try_into().ok()?;
        wind_development_pair_passes(band, five)
            .ok()?
            .then_some(())?;
        // reuse all original provider, station, and aggregate verdict rules
        for fold in results {
            validate_wind_development_fold(fold, station_catalog()).ok()?;
        }
    }
    Some(())
}

/// Project the generated development fold material without interpreting its verdict.
fn project_development_fold(doc: &JsonValue) -> Option<DevelopmentLosoFoldResultV1> {
    text_equals(
        doc,
        "contractVersion",
        DevelopmentLosoFoldResultV1ContractVersionLiteral::WIRE_VALUE,
    )
    .then_some(())?;
    Some(DevelopmentLosoFoldResultV1 {
        auxiliaryModelSha256s: array(doc, "auxiliaryModelSha256s", project_string)?,
        bootstrapLowerBound: number_field(doc, "bootstrapLowerBound")?,
        contractVersion: DevelopmentLosoFoldResultV1ContractVersionLiteral,
        fold: unsigned_enum(
            doc,
            "fold",
            DevelopmentLosoFoldResultV1FoldEnum::WIRE_VALUES,
        )?,
        materialHarmSliceKeys: array(doc, "materialHarmSliceKeys", project_string)?,
        metricBand: project_metric_band(field(doc, "metricBand")?)?,
        nonnegativeStationFraction: number_field(doc, "nonnegativeStationFraction")?,
        passed: boolean_field(doc, "passed")?,
        providerBalancedAdjustedLoss: number_field(doc, "providerBalancedAdjustedLoss")?,
        providerBalancedRawLoss: number_field(doc, "providerBalancedRawLoss")?,
        providerBalancedSkill: number_field(doc, "providerBalancedSkill")?,
        providerFamilies: array(doc, "providerFamilies", |value| {
            project_string_enum(value, ForecastObservationProviderFamily::WIRE_VALUES)
        })?,
        scoreableStationKeys: array(doc, "scoreableStationKeys", |value| {
            project_string_enum(value, ForecastObservationStationKey::WIRE_VALUES)
        })?,
    })
}

/// Read an exact generated evidence string.
fn project_string(doc: &JsonValue) -> Option<String> {
    let JsonValue::String(value) = doc else {
        return None;
    };
    String::from_utf16(value).ok()
}

/// Interpret one exact generated enum arm in an evidence array.
fn project_string_enum<T: Copy>(doc: &JsonValue, table: &[(&str, T)]) -> Option<T> {
    let JsonValue::String(value) = doc else {
        return None;
    };
    table.iter().find_map(|(wire, item)| {
        value
            .iter()
            .copied()
            .eq(wire.encode_utf16())
            .then_some(*item)
    })
}

struct ReadGraph<'a> {
    values: &'a NativeModelEvidenceValues,
    primary: &'a Path,
    secondary: &'a Path,
    store: &'a str,
    primary_store: PrimaryStore,
}

impl ReadGraph<'_> {
    /// Read a canonical object and compare it to its independently stored bytes.
    fn read(&self, kind: &str, hash: &str) -> io::Result<JsonValue> {
        let directory = Path::new(self.primary_store.directory()).join(kind);
        let object = read_object(self.values, self.primary, &directory, hash)?;
        self.verify_replica(kind, hash, &object.bytes)?;
        Ok(object.doc)
    }

    /// Match the precise staged or published source with its replica.
    fn verify_replica(&self, kind: &str, hash: &str, bytes: &[u8]) -> io::Result<()> {
        let primary = self
            .primary
            .join(self.primary_store.directory())
            .join(kind)
            .join(format!("sha256-{hash}.json"));
        verify_retained_evidence_replica(
            &primary,
            self.secondary,
            &Path::new(self.store).join(kind),
            hash,
            bytes,
        )
    }
}

struct CanonicalObject {
    doc: JsonValue,
    bytes: Vec<u8>,
}

/// Verify canonical bytes before exposing a parsed immutable object.
fn read_object(
    values: &NativeModelEvidenceValues,
    root: &Path,
    dir: &Path,
    hash: &str,
) -> io::Result<CanonicalObject> {
    let bytes = read_retained_evidence_bytes(root, dir, hash)?;
    let doc = values.decode_shadow_json(&bytes).ok_or_else(invalid)?;
    // retain exact canonical LF-framed spelling
    if values.encode_shadow_sorted_json(&doc).ok_or_else(invalid)? != bytes {
        return Err(invalid());
    }
    Ok(CanonicalObject { doc, bytes })
}

/// Bind the independently stored copy attestation to the same original receipt.
fn verify_attestation(
    values: &NativeModelEvidenceValues,
    doc: &JsonValue,
    candidate_sha: &str,
    report_sha: &str,
    attestation_sha: &str,
    status: &str,
) -> io::Result<()> {
    exact_keys(
        doc,
        &[
            "attestationSha256",
            "candidateArtifactSha256",
            "contractVersion",
            "evaluationReportSha256",
            "status",
            "verifiedAtUtc",
        ],
    )
    .then_some(())
    .ok_or_else(invalid)?;
    for (key, expected) in [
        ("attestationSha256", attestation_sha),
        ("candidateArtifactSha256", candidate_sha),
        (
            "contractVersion",
            "forecast-adjustment-evidence-redundancy/v1",
        ),
        ("evaluationReportSha256", report_sha),
        ("status", status),
    ] {
        text_equals(doc, key, expected)
            .then_some(())
            .ok_or_else(invalid)?;
    }
    canonical_clock(values, doc, "verifiedAtUtc").ok_or_else(invalid)?;
    canonical_object_hash_matches(values, doc, "attestationSha256", attestation_sha)
        .ok_or_else(invalid)
}

/// Build and admit exactly the bundle that native serving already expects.
fn build_bundle(
    values: &NativeModelEvidenceValues,
    candidate: JsonValue,
    report: JsonValue,
    receipt: JsonValue,
) -> io::Result<JsonValue> {
    let mut bundle = object([
        ("candidate", candidate),
        (
            "contractVersion",
            text(ForecastAdjustmentRuntimeBundleV2ContractVersionLiteral::WIRE_VALUE),
        ),
        ("evaluationReport", report),
        ("qualificationReceipt", receipt),
        ("siteKey", text("ballydidean")),
        ("timezone", text("America/Los_Angeles")),
    ]);
    let hash = seal_object(values, &mut bundle, "bundleSha256").map_err(|_| invalid())?;
    verify_legacy_wind_runtime_bundle(values, &bundle, &hash).ok_or_else(invalid)?;
    Ok(bundle)
}

/// Extract a required lowercase SHA-256 evidence edge.
fn required_hash(doc: &JsonValue, key: &str) -> io::Result<String> {
    hash_field(doc, key).ok_or_else(invalid)
}
