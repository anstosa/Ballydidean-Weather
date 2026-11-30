//! Normalize the retained evaluator's export rows without package-only restrictions.

use std::collections::HashSet;

use super::{
    ForecastTrainingRecordKind, ROW_KEYS, STATION_EXCLUSION_REASONS, is_null, iso_utc_instant,
    metrics, number, source_identity, station_provider, station_source, text_array,
};
use crate::maintenance_canonical_json::{exact_keys, field, text, valid_hash};
use crate::native_performance_timestamps::supported_date_parse_milliseconds;
use crate::{NativeWirePrimitives, format_predecessor_source_utc};
use weather_contracts::JsonValue;

/// Typed partition identity and exact original normalized model input.
pub(crate) struct RetainedTrainingRow {
    pub(crate) kind: ForecastTrainingRecordKind,
    pub(crate) station_key: Option<String>,
    pub(crate) valid_at: String,
    pub(crate) valid_at_ms: i64,
    pub(crate) normalized: JsonValue,
}

/// Parse the original model input rather than imposing the exporter's stronger package rules.
pub(crate) fn parse_retained_training_row(raw: &JsonValue) -> Option<RetainedTrainingRow> {
    // require the exact row contract and reject source collisions
    if !exact_keys(raw, ROW_KEYS)
        || text(raw, "site_key").as_deref() != Some("ballydidean")
        || number(raw, "collision_count") != Some(0.0)
    {
        return None;
    }
    let keys = ordered_text(raw, "source_keys", TextOrder::Lexical, false)?;
    let fingerprints = ordered_text(raw, "source_config_fingerprints", TextOrder::Aligned, true)?;
    let adapters = ordered_text(raw, "adapter_contracts", TextOrder::Aligned, false)?;
    let exclusions = ordered_text(raw, "exclusion_reason_codes", TextOrder::Lexical, false)?;
    let hashes = ordered_text(raw, "content_hashes", TextOrder::Lexical, true)?;
    let runs = ordered_text(raw, "ingestion_run_ids", TextOrder::Numeric, false)?;
    // preserve the aligned source identity arrays
    if keys.len() != fingerprints.len() || keys.len() != adapters.len() {
        return None;
    }
    let (valid_at, valid_at_ms) = instant(&text(raw, "valid_at")?)?;
    let received = nullable_instant(raw, "received_at")?;
    let reference = nullable_instant(raw, "reference_at")?;
    let values = metrics(raw).ok()?;
    let any_metric = values.any_present();
    let epoch = text(raw, "contract_epoch")?;
    let kind = text(raw, "record_kind")?;
    let (record_kind, physical, adapter_version) = match kind.as_str() {
        "station_hour" => {
            let station = text(raw, "physical_station_key")?;
            let provider = station_provider(&station)?;
            // retain the retained parser's station conditions and diagnostic vocabulary
            if text(raw, "provider_family").as_deref() != Some(provider)
                || epoch != "physical-station-hourly/v1"
                || ![
                    "reference_at",
                    "reference_kind",
                    "target_lead_hours",
                    "dataset",
                    "upstream_model",
                ]
                .iter()
                .all(|name| is_null(raw, name))
                || exclusions
                    .iter()
                    .any(|reason| !STATION_EXCLUSION_REASONS.contains(&reason.as_str()))
                || (exclusions
                    .iter()
                    .any(|reason| reason == "station_coverage_insufficient")
                    == any_metric)
                || any_metric && keys.is_empty()
            {
                return None;
            }
            // reuse the original fixed source and station authority with inclusive end instants
            for ((key, fingerprint), adapter) in keys.iter().zip(&fingerprints).zip(&adapters) {
                let interval = station_source(key)?;
                let identity = source_identity(key)?;
                // the retained contract does not require nonempty station receipt arrays
                if interval.station_key != station
                    || identity.source_config_fingerprint != fingerprint
                    || identity.adapter_contract != adapter
                    || interval
                        .from_valid_at
                        .is_some_and(|from| valid_at.as_str() < from)
                    || interval
                        .to_valid_at
                        .is_some_and(|to| valid_at.as_str() > to)
                {
                    return None;
                }
            }
            (ForecastTrainingRecordKind::StationHour, Some(station), None)
        }
        "fixed_lead_anchor" | "legacy_v4_retrieval_snapshot" => {
            let lead = number(raw, "target_lead_hours")?;
            // require the original forecast evidence without package-only run count limits
            if !is_null(raw, "physical_station_key")
                || !is_null(raw, "provider_family")
                || received.is_none()
                || runs.is_empty()
                || hashes.len() != 1
                || keys.len() != 1
                || !any_metric
                || !(1.0..=168.0).contains(&lead)
                || lead.fract() != 0.0
                || text(raw, "upstream_model").as_deref() != Some("best_match")
            {
                return None;
            }
            let (kind, key, label, dataset, reference_kind, adapter) = match kind.as_str() {
                "fixed_lead_anchor" => {
                    // fixed anchors have no retrieval reference and use exact daily lead steps
                    if reference.is_some() || lead % 24.0 != 0.0 {
                        return None;
                    }
                    (
                        ForecastTrainingRecordKind::FixedLeadAnchor,
                        "open-meteo-previous-runs-v1",
                        "open-meteo-previous-runs-best-match/2026-09",
                        "previous_runs",
                        "fixed_lead_anchor",
                        "open-meteo-previous-runs/v1",
                    )
                }
                _ => {
                    let elapsed = valid_at_ms.checked_sub(reference.as_ref()?.1)?;
                    // project a nonnegative elapsed retrieval lead by ceiling without clamping
                    if elapsed < 0 || (elapsed as f64 / 3_600_000.0).ceil() != lead {
                        return None;
                    }
                    (
                        ForecastTrainingRecordKind::LegacyV4RetrievalSnapshot,
                        "open-meteo-forecast-v4",
                        "legacy-v4/9d26d9c46dcaacc422c28e854327b11cd710625e092110786010f0687a100d83",
                        "forecast",
                        "retrieval_snapshot",
                        "open-meteo-forecast-daily/v4",
                    )
                }
            };
            let identity = source_identity(key)?;
            // bind this cohort to its exact source tuple before normalization
            if keys[0] != key
                || adapters[0] != identity.adapter_contract
                || fingerprints[0] != identity.source_config_fingerprint
                || epoch != label
                || text(raw, "dataset").as_deref() != Some(dataset)
                || text(raw, "reference_kind").as_deref() != Some(reference_kind)
            {
                return None;
            }
            (kind, None, Some(adapter))
        }
        _ => return None,
    };

    let mut normalized = vec![
        pair("validAt", json_text(&valid_at)),
        pair(
            "receivedAt",
            optional_text(received.as_ref().map(|value| value.0.as_str())),
        ),
        pair(
            "referenceAt",
            optional_text(reference.as_ref().map(|value| value.0.as_str())),
        ),
    ];
    // copy the admitted source fields into their original normalized names
    for (key, source) in [
        ("adapterContracts", "adapter_contracts"),
        ("collisionCount", "collision_count"),
        ("contentHashes", "content_hashes"),
        ("contractEpoch", "contract_epoch"),
        ("dataset", "dataset"),
        ("exclusionReasonCodes", "exclusion_reason_codes"),
        ("ingestionRunIds", "ingestion_run_ids"),
        ("physicalStationKey", "physical_station_key"),
        ("providerFamily", "provider_family"),
        ("recordKind", "record_kind"),
        ("referenceKind", "reference_kind"),
        ("siteKey", "site_key"),
        ("sourceConfigFingerprints", "source_config_fingerprints"),
        ("sourceKeys", "source_keys"),
        ("targetLeadHours", "target_lead_hours"),
        ("upstreamModel", "upstream_model"),
    ] {
        normalized.push(pair(key, field(raw, source)?.clone()));
    }
    normalized.push(pair(
        "metrics",
        JsonValue::Object(
            [
                ("relativeHumidityPercent", values.relative_humidity_percent),
                ("temperatureC", values.temperature_c),
                ("windDirectionDegrees", values.wind_direction_degrees),
                ("windGustMps", values.wind_gust_mps),
                ("windSpeedMps", values.wind_speed_mps),
            ]
            .into_iter()
            .map(|(name, value)| pair(name, value.map_or(JsonValue::Null, JsonValue::Number)))
            .collect(),
        ),
    ));
    // the station normalized shape has no adapterVersion member
    if let Some(adapter) = adapter_version {
        normalized.push(pair("adapterVersion", json_text(adapter)));
    }
    Some(RetainedTrainingRow {
        kind: record_kind,
        station_key: physical,
        valid_at,
        valid_at_ms,
        normalized: JsonValue::Object(normalized),
    })
}

/// Accept the original UTC grammar and use the existing Node-compatible epoch parser.
fn instant(value: &str) -> Option<(String, i64)> {
    iso_utc_instant(value).then_some(())?;
    let ms = supported_date_parse_milliseconds(&NativeWirePrimitives::new(), value)?;
    Some((format_predecessor_source_utc(ms)?, ms))
}

/// Preserve the source nullable instant shape.
fn nullable_instant(value: &JsonValue, field_name: &str) -> Option<Option<(String, i64)>> {
    // distinguish explicit null from invalid or missing text
    if is_null(value, field_name) {
        Some(None)
    } else {
        instant(&text(value, field_name)?).map(Some)
    }
}

enum TextOrder {
    Aligned,
    Lexical,
    Numeric,
}

/// Keep exact strings and the original distinctness and stable ordering rules.
fn ordered_text(
    value: &JsonValue,
    field: &str,
    order: TextOrder,
    hash: bool,
) -> Option<Vec<String>> {
    let strings = text_array(value, field)?;
    let mut seen = HashSet::with_capacity(strings.len());
    // preserve set identity even when two numeric spellings compare equal
    if strings
        .iter()
        .any(|value| value.is_empty() || hash && !valid_hash(value) || !seen.insert(value.as_str()))
    {
        return None;
    }
    match order {
        TextOrder::Aligned => {}
        TextOrder::Lexical => {
            // JavaScript sorts by UTF-16 code units rather than scalar values
            if strings
                .windows(2)
                .any(|pair| pair[0].encode_utf16().cmp(pair[1].encode_utf16()).is_gt())
            {
                return None;
            }
        }
        TextOrder::Numeric if strings.len() > 1 => {
            let keys = strings
                .iter()
                .map(|value| bigint_key(value))
                .collect::<Option<Vec<_>>>()?;
            // stable sorting retains order for two distinct numerically equal spellings
            if keys
                .windows(2)
                .any(|pair| pair[0].compare(&pair[1]).is_gt())
            {
                return None;
            }
        }
        TextOrder::Numeric => {}
    }
    Some(strings)
}

/// Compare decimal or prefixed run labels with arbitrary precision as the source sorts them.
struct BigIntKey {
    negative: bool,
    magnitude: Vec<u32>,
}

impl BigIntKey {
    /// Order signed limb magnitudes without changing the original string representation.
    fn compare(&self, other: &Self) -> std::cmp::Ordering {
        let magnitude = self
            .magnitude
            .len()
            .cmp(&other.magnitude.len())
            .then_with(|| {
                self.magnitude
                    .iter()
                    .rev()
                    .cmp(other.magnitude.iter().rev())
            });
        match (self.negative, other.negative) {
            (true, false) => std::cmp::Ordering::Less,
            (false, true) => std::cmp::Ordering::Greater,
            (true, true) => magnitude.reverse(),
            (false, false) => magnitude,
        }
    }
}

/// Read the integer text forms accepted by the source comparator.
fn bigint_key(raw: &str) -> Option<BigIntKey> {
    let trimmed = raw.trim_matches(js_space);
    let (negative, digits) = match trimmed.as_bytes().first() {
        Some(b'-') => (true, &trimmed[1..]),
        Some(b'+') => (false, &trimmed[1..]),
        _ => (false, trimmed),
    };
    let signed = digits.len() != trimmed.len();
    let (base, digits) = match digits.as_bytes() {
        [b'0', b'x' | b'X', ..] if !signed => (16, &digits[2..]),
        [b'0', b'o' | b'O', ..] if !signed => (8, &digits[2..]),
        [b'0', b'b' | b'B', ..] if !signed => (2, &digits[2..]),
        _ => (10, digits),
    };
    // only wholly blank unsuffixed input converts to zero without any digits
    if digits.is_empty() && !trimmed.is_empty() {
        return None;
    }
    let mut magnitude = Vec::new();
    // accumulate exact little-endian limbs for the source's numeric ordering
    for ascii in digits.bytes() {
        let mut carry = u64::from(char::from(ascii).to_digit(base)?);
        // retain the carry between all populated limbs
        for limb in &mut magnitude {
            carry += u64::from(*limb) * u64::from(base);
            *limb = carry as u32;
            carry >>= 32;
        }
        // avoid a leading zero limb
        if carry != 0 {
            magnitude.push(carry as u32);
        }
    }
    Some(BigIntKey {
        negative: negative && !magnitude.is_empty(),
        magnitude,
    })
}

/// Preserve whitespace admitted by JavaScript's integer text conversion.
fn js_space(value: char) -> bool {
    matches!(value, '\u{0009}'..='\u{000d}' | ' ' | '\u{00a0}' | '\u{1680}' |
        '\u{2000}'..='\u{200a}' | '\u{2028}' | '\u{2029}' | '\u{202f}' | '\u{205f}' | '\u{3000}' | '\u{feff}')
}

/// Construct one exact JSON field name.
fn pair(name: &str, value: JsonValue) -> (Vec<u16>, JsonValue) {
    (name.encode_utf16().collect(), value)
}

/// Encode one admitted string in the canonical source representation.
fn json_text(value: &str) -> JsonValue {
    JsonValue::String(value.encode_utf16().collect())
}

/// Retain an optional normalized timestamp.
fn optional_text(value: Option<&str>) -> JsonValue {
    value.map_or(JsonValue::Null, json_text)
}
