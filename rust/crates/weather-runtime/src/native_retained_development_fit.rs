//! Canonical retained development output before any guarded holdout ownership.

use std::io;

use weather_contracts::{
    ForecastAdjustmentCandidateV2, ForecastAdjustmentCandidateV2AlgorithmContractVersionLiteral,
    ForecastAdjustmentDevelopmentReportV1, JsonValue,
};
use weather_worker::wind_maintenance_development::{
    AdmittedWindDevelopmentDate, RetainedDevelopmentQualification, qualify_retained_development,
};

use crate::native_retained_snapshot_input::RetainedHoldoutDesignationMetadata;
use crate::native_snapshot_files::invalid;
use crate::snapshot_evaluation::encode_snapshot_evaluation_report;
use crate::wind_maintenance_candidate::{
    DevelopmentArtifactIdentity, DevelopmentArtifactMaterial, digest, metric_bands,
    prepare_development_artifact_material, seal_object, training_provenance,
    wind_maintenance_auxiliary_model_sha256,
};
use crate::wind_maintenance_input::WindFitInputCalendar;
use crate::wind_maintenance_material::{object, text};
use crate::{
    ApiMaintenanceShadowEvidenceValues, NativeModelEvidenceValues, NativeRetainedDevelopment,
    NativeWindMaintenanceFitCalendar, WindMaintenanceLocalCalendar,
};

const FINAL_TRAINING_DAYS: usize = 365;

/// Original pre-holdout result without any permission to access confirmation.
pub enum NativeRetainedDevelopmentFit {
    Insufficient { canonical_report: Vec<u8> },
    Fitted(Box<NativeRetainedFittedDevelopment>),
}

/// Candidate and preregistration preimages ready for independent verification, not publication.
pub struct NativeRetainedFittedDevelopment {
    pub candidate: ForecastAdjustmentCandidateV2,
    pub development_report: ForecastAdjustmentDevelopmentReportV1,
    pub preregistration: JsonValue,
    pub lineage: JsonValue,
    pub canonical_fit: Vec<u8>,
}

/// Run the original retained fit on verified final-training rows only.
pub fn fit_native_retained_development(
    development: &NativeRetainedDevelopment,
) -> io::Result<NativeRetainedDevelopmentFit> {
    let analysis = development.analyze()?;
    // preserve early support refusal without running any fit
    if let Some(canonical_report) = analysis.insufficient_report {
        return Ok(NativeRetainedDevelopmentFit::Insufficient { canonical_report });
    }
    let calendar = NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?;
    let values = NativeModelEvidenceValues::new();
    let receipt = development.receipt();
    let dates = development
        .training_dates()
        .iter()
        .map(|(label, _)| {
            Some(AdmittedWindDevelopmentDate {
                label,
                ordinal: calendar.wind_fit_date_ordinal(label)?,
            })
        })
        .collect::<Option<Vec<_>>>()
        .ok_or_else(invalid)?;
    let dates: [AdmittedWindDevelopmentDate<'_>; FINAL_TRAINING_DAYS] =
        dates.try_into().map_err(|_| invalid())?;
    let result = qualify_retained_development(
        &analysis.training,
        development.stations(),
        &dates,
        |model| {
            wind_maintenance_auxiliary_model_sha256(&values, model)
                .map(|hash| hash.as_str().to_owned())
        },
    )
    .map_err(|error| {
        io::Error::new(
            io::ErrorKind::InvalidData,
            format!("retained numerical fit failed: {error:?}"),
        )
    })?;
    // retain deterministic development refusal without designating confirmation
    let RetainedDevelopmentQualification::Qualified(pairs) = result else {
        let canonical_report = encode_snapshot_evaluation_report(
            &values,
            &receipt.snapshot_manifest_sha256,
            vec!["development_loso_qualification".to_owned()],
            receipt.access_trace.clone(),
        )
        .ok_or_else(invalid)?;
        return Ok(NativeRetainedDevelopmentFit::Insufficient { canonical_report });
    };

    let cutoff_ms = calendar
        .wind_local_midnight_milliseconds(&receipt.training_end, true)
        .and_then(|midnight| midnight.checked_sub(1))
        .ok_or_else(invalid)?;
    let training_cutoff = calendar.wind_fit_utc_at(cutoff_ms).ok_or_else(invalid)?;
    let material = prepare_development_artifact_material(
        &values,
        &DevelopmentArtifactIdentity {
            d0: &receipt.training_start,
            d401: &receipt.holdout.end_local_date,
            snapshot_manifest_sha256: &receipt.snapshot_manifest_sha256,
            final_training_cutoff: &training_cutoff,
            forecast_identity: development.first_forecast_identity().ok_or_else(invalid)?,
            runtime_fingerprint: &calendar.wind_fit_runtime_fingerprint(),
            training_provenance: &receipt.training_provenance,
        },
        development.stations(),
        pairs,
        false,
    )
    .map_err(|error| {
        io::Error::new(
            io::ErrorKind::InvalidData,
            format!("retained artifact assembly failed: {error:?}"),
        )
    })?
    .ok_or_else(invalid)?;
    build_retained_fit(&values, &calendar, material, &receipt.holdout)
}

/// Assemble value-free immutable preregistration and lineage without opening any member.
fn build_retained_fit(
    values: &NativeModelEvidenceValues,
    calendar: &NativeWindMaintenanceFitCalendar,
    material: DevelopmentArtifactMaterial,
    holdout: &RetainedHoldoutDesignationMetadata,
) -> io::Result<NativeRetainedDevelopmentFit> {
    let algorithm = digest(
        values,
        &object([
            (
                "algorithm",
                text(ForecastAdjustmentCandidateV2AlgorithmContractVersionLiteral::WIRE_VALUE),
            ),
            ("bootstrap", text("moving-block-bootstrap/v1")),
            (
                "implementation",
                text("forecast-adjustment-retained-engine/v1"),
            ),
        ]),
    )
    .map_err(|_| invalid())?;
    let bands = metric_bands(&material.candidate.enabledMetricBands);
    let bands_sha = digest(values, &bands).map_err(|_| invalid())?;
    let end = calendar
        .wind_local_midnight_milliseconds(&holdout.end_local_date, true)
        .and_then(|ms| calendar.wind_fit_utc_at(ms))
        .ok_or_else(invalid)?;
    let start = holdout
        .first_declared_instant
        .as_deref()
        .ok_or_else(invalid)?;
    let candidate = material.candidate;
    let mut preregistration = object([
        ("algorithmImplementationSha256", text(algorithm.as_str())),
        (
            "bootstrapContractVersion",
            text("moving-block-bootstrap/v1"),
        ),
        (
            "candidateArtifactSha256",
            text(&candidate.candidateArtifactSha256),
        ),
        (
            "coefficientPayloadSha256",
            text(&candidate.coefficientPayloadSha256),
        ),
        (
            "contractVersion",
            text("forecast-adjustment-preregistration/v1"),
        ),
        (
            "criticalSliceContractVersion",
            text("forecast-critical-slices/v1"),
        ),
        (
            "developmentReportSha256",
            text(&candidate.developmentReportSha256),
        ),
        ("enabledMetricBands", bands),
        ("enabledMetricBandsSha256", text(bands_sha.as_str())),
        ("evaluationEpochId", text(&candidate.evaluationEpochId)),
        ("holdoutEndExclusive", text(&end)),
        ("holdoutEndLocalDate", text(&holdout.end_local_date)),
        ("holdoutStartInclusive", text(start)),
        ("holdoutStartLocalDate", text(&holdout.start_local_date)),
        (
            "snapshotManifestSha256",
            text(&candidate.exportManifestSha256),
        ),
        (
            "trainingProvenance",
            training_provenance(&candidate.trainingProvenance),
        ),
    ]);
    seal_object(values, &mut preregistration, "preregistrationSha256").map_err(|_| invalid())?;
    let lineage = lineage(&candidate);
    let candidate_document = values
        .decode_shadow_json(&material.candidate_bytes)
        .ok_or_else(invalid)?;
    let report_document = values
        .decode_shadow_json(&material.development_report_bytes)
        .ok_or_else(invalid)?;
    let canonical_fit = values
        .encode_shadow_sorted_json(&object([
            ("candidate", candidate_document),
            ("developmentReport", report_document),
            ("lineage", lineage.clone()),
            ("preregistration", preregistration.clone()),
            ("state", text("sufficient")),
        ]))
        .ok_or_else(invalid)?;
    Ok(NativeRetainedDevelopmentFit::Fitted(Box::new(
        NativeRetainedFittedDevelopment {
            candidate,
            development_report: material.development_report,
            preregistration,
            lineage,
            canonical_fit,
        },
    )))
}

/// Bind only the original candidate fields relevant to chronological lineage.
pub(super) fn lineage(candidate: &ForecastAdjustmentCandidateV2) -> JsonValue {
    use weather_contracts::{
        ForecastAdjustmentCandidateV2SiteKeyLiteral,
        ForecastAdjustmentForecastIdentityCohortLiteral,
        ForecastAdjustmentForecastIdentityReferenceKindLiteral,
    };
    let identity = &candidate.forecastIdentity;
    let provenance = &candidate.trainingProvenance;
    object([
        (
            "aggregationContractVersion",
            text("physical-station-network/v1"),
        ),
        (
            "cohort",
            text(ForecastAdjustmentForecastIdentityCohortLiteral::WIRE_VALUE),
        ),
        ("contractEpoch", text(&identity.contractEpoch)),
        ("dataset", text(&identity.dataset)),
        (
            "forecastSourceConfigFingerprint",
            text(&identity.sourceConfigFingerprint),
        ),
        ("forecastSourceKey", text(&identity.sourceKey)),
        (
            "metricEligibilitySha256",
            text(&provenance.metricEligibilitySha256),
        ),
        (
            "observationSourceLineageSha256",
            text(&provenance.observationSourceLineageSha256),
        ),
        (
            "observationStationManifestSha256",
            text(&provenance.observationStationManifestSha256),
        ),
        (
            "referenceKind",
            text(ForecastAdjustmentForecastIdentityReferenceKindLiteral::WIRE_VALUE),
        ),
        (
            "siteKey",
            text(ForecastAdjustmentCandidateV2SiteKeyLiteral::WIRE_VALUE),
        ),
        ("spatialWeightSha256", text(&provenance.spatialWeightSha256)),
        ("upstreamModel", text(&identity.upstreamModel)),
    ])
}
