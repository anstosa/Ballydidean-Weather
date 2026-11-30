//! Numerical retained holdout stage for already admitted rows.

use std::io;
use std::path::Path;

use weather_contracts::{
    ForecastAdjustmentCandidateV2, ForecastAdjustmentCoefficientLevelEnum,
    ForecastAdjustmentEvaluationReportV2ContractVersionLiteral, ForecastAdjustmentPairedScore,
    ForecastObservationStationKey, JsonValue, retained_forecast_observation::station_catalog,
};
use weather_worker::wind_maintenance_development::{
    AdmittedWindDevelopmentDate, RetainedHoldoutPair, build_retained_training_events,
    score_retained_holdout,
};

use crate::api_forecast_model_projection::project_candidate_v2;
use crate::api_shadow_legacy_runtime_candidate::verify_legacy_runtime_candidate;
use crate::api_shadow_legacy_values::{canonical_clock, canonical_fields_equal};
use crate::maintenance_canonical_json::{field, text as field_text};
use crate::native_retained_evidence_verify::verify_retained_development_evidence;
use crate::native_retained_holdout_ledger::{DurableRetainedHoldout, burn_retained_holdout};
use crate::native_retained_replica::require_independent_roots;
use crate::native_snapshot_files::invalid;
use crate::wind_maintenance_candidate::{metric_bands, seal_object, training_provenance};
use crate::wind_maintenance_input::WindFitInputCalendar;
use crate::wind_maintenance_input_rows::{WindFitTrainingRow, project_retained_training_row};
use crate::wind_maintenance_material::{metric_band, object, text, wire_text};
use crate::{
    ApiMaintenanceShadowEvidenceValues, NativeModelEvidenceValues, NativeRetainedFittedDevelopment,
    NativeWindMaintenanceFitCalendar, RetainedDevelopmentSnapshot,
};

const HOLDOUT_DAYS: u16 = 30;

/// The sealed score and actual durable marker; no storage or promotion claim is implied.
pub struct NativeRetainedHoldoutEvidence {
    pub marker: JsonValue,
    pub evaluation_report: JsonValue,
    pub access_trace: Vec<String>,
    pub(super) scored: Vec<RetainedHoldoutPair>,
}

/// Evaluate a fitted, admitted retained snapshot against one newly burned holdout.
pub fn evaluate_native_retained_holdout(
    snapshot: RetainedDevelopmentSnapshot,
    fit: &NativeRetainedFittedDevelopment,
    evidence_root: &Path,
    redundancy_root: &Path,
    accessed_at: &str,
) -> io::Result<NativeRetainedHoldoutEvidence> {
    // refuse without touching holdout when there is no independent storage device
    require_independent_roots(evidence_root, redundancy_root)?;
    let values = NativeModelEvidenceValues::new();
    let fit_value = values
        .decode_shadow_json(&fit.canonical_fit)
        .ok_or_else(invalid)?;
    let candidate_doc = field(&fit_value, "candidate").ok_or_else(invalid)?;
    let report = field(&fit_value, "developmentReport").ok_or_else(invalid)?;
    verify_legacy_runtime_candidate(&values, candidate_doc).ok_or_else(invalid)?;
    verify_retained_development_evidence(&values, &fit.candidate, report).ok_or_else(invalid)?;
    canonical_fields_equal(
        &values,
        field(&fit_value, "preregistration").ok_or_else(invalid)?,
        &fit.preregistration,
    )
    .ok_or_else(invalid)?;
    // preserve all fitted coefficients and exact final-development identity
    if project_candidate_v2(candidate_doc).as_ref() != Some(&fit.candidate)
        || fit.development_report.developmentReportSha256 != fit.candidate.developmentReportSha256
    {
        return Err(invalid());
    }
    let training_cutoff =
        canonical_clock(&values, candidate_doc, "finalTrainingCutoff").ok_or_else(invalid)?;
    let holdout_start = canonical_clock(&values, &fit.preregistration, "holdoutStartInclusive")
        .ok_or_else(invalid)?;
    // never burn a confirmation interval that crosses the fitted cutoff
    if training_cutoff >= holdout_start {
        return Err(invalid());
    }
    snapshot.verify_holdout_binding(evidence_root, &fit.candidate, &fit.preregistration)?;
    let calendar = NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?;
    let marker = burn_retained_holdout(
        evidence_root,
        &fit.candidate,
        &fit.preregistration,
        accessed_at,
    )?;
    let mut rows = Vec::new();
    let trace = snapshot.read_burned_holdout(&marker, |row| {
        rows.push(project_retained_training_row(&values, &calendar, &row).ok_or_else(invalid)?);
        Ok(())
    })?;
    let start = field_text(marker.marker(), "startLocalDate").ok_or_else(invalid)?;
    let end = field_text(marker.marker(), "endLocalDate").ok_or_else(invalid)?;
    let scored = score_projected_rows(&fit.candidate, &rows, &calendar, &start, &end)?;
    let evaluation_report =
        build_retained_holdout_report(&values, &fit.candidate, &marker, &scored)?;
    Ok(NativeRetainedHoldoutEvidence {
        marker: marker.marker().clone(),
        evaluation_report,
        access_trace: trace,
        scored,
    })
}

/// Score already admitted rows without opening files, refitting, or claiming durable custody.
pub fn score_native_retained_holdout_rows(
    candidate: &ForecastAdjustmentCandidateV2,
    rows: &[JsonValue],
    start_date: &str,
    end_date: &str,
) -> io::Result<Vec<RetainedHoldoutPair>> {
    let calendar = NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?;
    let values = NativeModelEvidenceValues::new();
    let rows = rows
        .iter()
        .map(|row| project_retained_training_row(&values, &calendar, row))
        .collect::<Option<Vec<_>>>()
        .ok_or_else(invalid)?;
    score_projected_rows(candidate, &rows, &calendar, start_date, end_date)
}

/// Use the pinned date labels and lean admitted rows for both numerical entry points.
fn score_projected_rows(
    candidate: &ForecastAdjustmentCandidateV2,
    rows: &[WindFitTrainingRow],
    calendar: &NativeWindMaintenanceFitCalendar,
    start_date: &str,
    end_date: &str,
) -> io::Result<Vec<RetainedHoldoutPair>> {
    let local_dates = (0..HOLDOUT_DAYS)
        .map(|day| calendar.wind_fit_add_local_days(start_date, day))
        .collect::<Option<Vec<_>>>()
        .ok_or_else(invalid)?;
    // refuse a window outside the fixed preregistration geometry
    if local_dates.last().map(String::as_str) != Some(end_date) {
        return Err(invalid());
    }
    let dates = local_dates
        .iter()
        .map(|label| {
            Some(AdmittedWindDevelopmentDate {
                label,
                ordinal: calendar.wind_fit_date_ordinal(label)?,
            })
        })
        .collect::<Option<Vec<_>>>()
        .ok_or_else(invalid)?;
    let admitted = rows
        .iter()
        .map(WindFitTrainingRow::admitted)
        .collect::<Vec<_>>();
    let stations = station_catalog();
    let events = build_retained_training_events(&admitted, stations).map_err(|error| {
        io::Error::new(
            io::ErrorKind::InvalidData,
            format!("invalid retained holdout event: {error:?}"),
        )
    })?;
    score_retained_holdout(candidate, &events, stations, &dates).map_err(|error| {
        io::Error::new(
            io::ErrorKind::InvalidData,
            format!("retained holdout scoring failed: {error:?}"),
        )
    })
}

/// Seal the original evaluation object against a durably opened holdout.
pub(super) fn build_retained_holdout_report(
    values: &NativeModelEvidenceValues,
    candidate: &ForecastAdjustmentCandidateV2,
    proof: &DurableRetainedHoldout,
    scored: &[RetainedHoldoutPair],
) -> io::Result<JsonValue> {
    let marker = proof.marker();
    // require the unchanged candidate and exactly one evaluation of every enabled pair
    if field_text(marker, "candidateArtifactSha256").as_deref()
        != Some(&candidate.candidateArtifactSha256)
        || field_text(marker, "evaluationEpochId").as_deref() != Some(&candidate.evaluationEpochId)
        || !candidate
            .enabledMetricBands
            .iter()
            .eq(scored.iter().map(|score| &score.pair))
    {
        return Err(invalid());
    }
    let mut report = object([
        (
            "candidateArtifactSha256",
            text(&candidate.candidateArtifactSha256),
        ),
        (
            "contractVersion",
            text(ForecastAdjustmentEvaluationReportV2ContractVersionLiteral::WIRE_VALUE),
        ),
        (
            "enabledMetricBands",
            metric_bands(&candidate.enabledMetricBands),
        ),
        ("evaluationEpochId", text(&candidate.evaluationEpochId)),
        (
            "metricBandEvaluations",
            JsonValue::Array(scored.iter().map(retained_holdout_pair_value).collect()),
        ),
        (
            "trainingProvenance",
            training_provenance(&candidate.trainingProvenance),
        ),
    ]);
    let JsonValue::Object(fields) = &mut report else {
        return Err(invalid());
    };
    // preserve the durable marker's exact time bounds and immutable links
    for (report_key, marker_key) in [
        ("holdoutAccessMarkerSha256", "markerSha256"),
        ("holdoutEndExclusive", "endExclusive"),
        ("holdoutEndLocalDate", "endLocalDate"),
        ("holdoutStartInclusive", "startInclusive"),
        ("holdoutStartLocalDate", "startLocalDate"),
        ("preregistrationSha256", "preregistrationSha256"),
    ] {
        fields.push((
            report_key.encode_utf16().collect(),
            field(marker, marker_key).ok_or_else(invalid)?.clone(),
        ));
    }
    seal_object(values, &mut report, "evaluationReportSha256").map_err(|_| invalid())?;
    Ok(report)
}

/// Project the original canonical metric-band evidence without inventing a receipt.
pub fn retained_holdout_pair_value(pair: &RetainedHoldoutPair) -> JsonValue {
    object([
        ("metricBand", metric_band(&pair.pair)),
        ("network", score_value(&pair.network)),
        ("providerBalanced", score_value(&pair.provider_balanced)),
        (
            "scoreableStationKeys",
            JsonValue::Array(
                pair.scoreable_stations
                    .iter()
                    .map(|key| wire_text(*key, ForecastObservationStationKey::WIRE_VALUES))
                    .collect(),
            ),
        ),
        (
            "evaluatedSeasonDaypartKeys",
            JsonValue::Array(pair.season_dayparts.iter().map(|key| text(key)).collect()),
        ),
        (
            "criticalSlices",
            JsonValue::Array(
                pair.critical_slices
                    .iter()
                    .map(|slice| {
                        let mut fields = score_fields(&slice.score).to_vec();
                        fields.extend([("key", text(&slice.key)), ("kind", text(slice.kind))]);
                        JsonValue::Object(
                            fields
                                .into_iter()
                                .map(|(key, value)| (key.encode_utf16().collect(), value))
                                .collect(),
                        )
                    })
                    .collect(),
            ),
        ),
    ])
}

/// Compute the frozen qualification outcomes independently of evidence replication.
pub fn retained_holdout_qualification_gates(
    candidate: &ForecastAdjustmentCandidateV2,
    pair: &RetainedHoldoutPair,
    development_verified: bool,
    identity_verified: bool,
) -> [(&'static str, bool); 7] {
    let has_root = candidate.coefficients.iter().any(|cell| {
        cell.level == ForecastAdjustmentCoefficientLevelEnum::Value1
            && cell.metric == pair.pair.metric
            && cell.leadBand == pair.pair.leadBand
    });
    [
        ("pooled_network_improvement", pair.network.skill >= 0.02),
        (
            "bootstrap_lower_bound",
            pair.network.bootstrapLowerBound > 0.0,
        ),
        ("development_fold_skill", development_verified),
        (
            "critical_slice_no_harm",
            !pair
                .critical_slices
                .iter()
                .any(|slice| material_harm(&slice.score)),
        ),
        ("coefficient_coverage_and_caps", has_root),
        ("locked_holdout", !material_harm(&pair.provider_balanced)),
        ("production_identity", identity_verified),
    ]
}

/// Preserve the original joint skill and uncertainty boundary for material harm.
fn material_harm(score: &ForecastAdjustmentPairedScore) -> bool {
    score.skill <= -0.02 && score.bootstrapUpperBound < 0.0
}

/// Encode one aggregate score without retaining bootstrap replicates.
fn score_value(score: &ForecastAdjustmentPairedScore) -> JsonValue {
    object(score_fields(score))
}

/// Keep the common wire fields identical across the network and all critical slices.
fn score_fields(score: &ForecastAdjustmentPairedScore) -> [(&'static str, JsonValue); 6] {
    [
        ("adjustedLoss", JsonValue::Number(score.adjustedLoss)),
        (
            "bootstrapLowerBound",
            JsonValue::Number(score.bootstrapLowerBound),
        ),
        (
            "bootstrapUpperBound",
            JsonValue::Number(score.bootstrapUpperBound),
        ),
        ("eventCount", JsonValue::Number(score.eventCount as f64)),
        ("rawLoss", JsonValue::Number(score.rawLoss)),
        ("skill", JsonValue::Number(score.skill)),
    ]
}
