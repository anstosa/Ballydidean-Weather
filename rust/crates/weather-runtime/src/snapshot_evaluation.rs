//! Evaluate the original training-export control plane before fitting or row access.

use std::collections::BTreeSet;

use jiff::Timestamp;
use jiff::civil::{Date, DateTime};
use weather_contracts::{ForecastAdjustmentTrainingProvenance, JsonValue};
use weather_database::Sha256Digest;

use crate::forecast_training_package_row::ForecastTrainingRecordKind;
use crate::maintenance_canonical_json::{exact_keys, field, text};
use crate::wind_maintenance_candidate::prepare_wind_insufficiency;
use crate::wind_maintenance_input::WindFitInputCalendar;
use crate::wind_maintenance_snapshot_manifest::validate_snapshot_wind_fit_manifest;
use crate::{ApiMaintenanceShadowEvidenceValues, PreparedWindMaintenanceCandidate};

const MEMBER_KEYS: &[&str] = &[
    "localDate",
    "maxValidAt",
    "minValidAt",
    "path",
    "plaintextBytes",
    "recordKind",
    "rowCount",
    "sha256",
    "sizeBytes",
    "stationKey",
];
const MAX_SAFE_INTEGER: f64 = 9_007_199_254_740_991.0;

/// Exact member information needed for compressed-file verification.
pub(crate) struct SnapshotMember {
    pub(crate) path: String,
    pub(crate) local_date: String,
    pub(crate) min_valid_at: String,
    pub(crate) kind: ForecastTrainingRecordKind,
    pub(crate) station_key: Option<JsonValue>,
    pub(crate) compressed_bytes: u64,
    pub(crate) plaintext_bytes: u64,
    pub(crate) row_count: u64,
    pub(crate) sha256: Sha256Digest,
}

/// Parsed metadata shared by local and eventually retained evaluators.
pub(crate) struct SnapshotEvaluationManifest {
    pub(crate) members: Vec<SnapshotMember>,
    pub(crate) failed_gates: Vec<String>,
    pub(crate) last_date: String,
    pub(crate) training_provenance: ForecastAdjustmentTrainingProvenance,
}

/// Validate the frozen export and full member metadata without opening a row file.
pub(crate) fn snapshot_evaluation_manifest(
    calendar: &impl WindFitInputCalendar,
    document: &JsonValue,
) -> Option<SnapshotEvaluationManifest> {
    let control = validate_snapshot_wind_fit_manifest(calendar, document)?;
    let last_day = calendar.wind_fit_date_ordinal(&control.to_local_date)?;
    let first_day = calendar.wind_fit_date_ordinal(&control.from_local_date)?;
    let epoch_dates = last_day.checked_sub(first_day)?.checked_add(1)?;
    let JsonValue::Array(entries) = field(document, "members")? else {
        return None;
    };
    let mut live_v4_days = BTreeSet::new();
    let mut members = Vec::with_capacity(entries.len());
    // preserve canonical order and bind each projected digest to its original metadata
    for (node, member) in entries.iter().zip(control.members) {
        exact_keys(node, MEMBER_KEYS).then_some(())?;
        let path = text(node, "path")?;
        let min_valid = text(node, "minValidAt")?;
        let max_valid = text(node, "maxValidAt")?;
        let compressed_bytes = positive_safe_integer(node, "sizeBytes")?;
        let row_count = positive_safe_integer(node, "rowCount")?;
        let plaintext_bytes = positive_safe_integer(node, "plaintextBytes")?;
        // require the deployed member layout and the original textual bound order
        if !valid_member_path(&path, &member.local_date)
            || !valid_export_instant(&min_valid)
            || !valid_export_instant(&max_valid)
            || min_valid > max_valid
        {
            return None;
        }
        // count distinct dates from the served cohort rather than station coverage
        let kind = match text(node, "recordKind").as_deref() {
            Some("station-hour") => ForecastTrainingRecordKind::StationHour,
            Some("fixed-lead-anchor") => ForecastTrainingRecordKind::FixedLeadAnchor,
            Some("legacy-v4-retrieval") => {
                live_v4_days.insert(member.local_date.clone());
                ForecastTrainingRecordKind::LegacyV4RetrievalSnapshot
            }
            // the original row reader maps its remaining metadata spellings to legacy
            _ => ForecastTrainingRecordKind::LegacyV4RetrievalSnapshot,
        };
        members.push(SnapshotMember {
            path,
            local_date: member.local_date,
            min_valid_at: min_valid,
            kind,
            station_key: field(node, "stationKey")
                .filter(|value| !matches!(value, JsonValue::Null))
                .cloned(),
            compressed_bytes,
            plaintext_bytes,
            row_count,
            sha256: member.sha256,
        });
    }

    let mut failed_gates = Vec::new();
    // require the full frozen qualification epoch
    if epoch_dates < 402 {
        failed_gates.push("epoch_402_local_dates".to_owned());
    }
    // require enough possible dates for the original served cohort
    if live_v4_days.len() < 330 {
        failed_gates.push("network_330_local_dates".to_owned());
    }
    Some(SnapshotEvaluationManifest {
        members,
        failed_gates,
        last_date: control.to_local_date,
        training_provenance: control.training_provenance,
    })
}

/// Check the exact descendant grammar retained by the training exporter.
fn valid_member_path(path: &str, local_date: &str) -> bool {
    let mut segments = path.split('/');
    segments.next() == Some("members")
        && segments.next() == Some(local_date)
        && matches!(
            segments.next(),
            Some("station-hour" | "fixed-lead-anchor" | "legacy-v4-retrieval")
        )
        && segments
            .next()
            .and_then(|part| part.strip_suffix(".jsonl.gz"))
            .is_some_and(|name| {
                !name.is_empty()
                    && name.bytes().all(|byte| {
                        byte.is_ascii_lowercase()
                            || byte.is_ascii_digit()
                            || matches!(byte, b'.' | b'_' | b'-')
                    })
            })
        && segments.next().is_none()
        && !path.contains("..")
}

/// Admit valid ISO dates and timestamps without converting the source text order.
fn valid_export_instant(value: &str) -> bool {
    value.parse::<Timestamp>().is_ok()
        || value.parse::<DateTime>().is_ok()
        || value.parse::<Date>().is_ok()
}

/// Read a positive number that the original JavaScript manifest represents exactly.
fn positive_safe_integer(document: &JsonValue, key: &str) -> Option<u64> {
    let JsonValue::Number(value) = field(document, key)? else {
        return None;
    };
    ((1.0..=MAX_SAFE_INTEGER).contains(value) && value.fract() == 0.0).then_some(*value as u64)
}

/// Extend the existing canonical insufficiency report with the exact evaluator framing.
pub(crate) fn encode_snapshot_evaluation_report(
    values: &impl ApiMaintenanceShadowEvidenceValues,
    snapshot: &Sha256Digest,
    failed_gates: Vec<String>,
    mut trace: Vec<String>,
) -> Option<Vec<u8>> {
    let PreparedWindMaintenanceCandidate::Insufficient { bytes, .. } =
        prepare_wind_insufficiency(values, snapshot, failed_gates).ok()?
    else {
        return None;
    };
    let JsonValue::Object(mut fields) = values.decode_shadow_json(&bytes)? else {
        return None;
    };
    trace.push("insufficient_data_emitted".to_owned());
    fields.extend([
        (
            "accessTrace".encode_utf16().collect(),
            JsonValue::Array(trace.iter().map(|value| string(value)).collect()),
        ),
        ("exitCode".encode_utf16().collect(), JsonValue::Number(2.0)),
        (
            "outputFile".encode_utf16().collect(),
            string("insufficient-data.json"),
        ),
    ]);
    values.encode_shadow_sorted_json(&JsonValue::Object(fields))
}

/// Convert exact report text into the existing TypeScript JSON representation.
fn string(value: &str) -> JsonValue {
    JsonValue::String(value.encode_utf16().collect())
}
