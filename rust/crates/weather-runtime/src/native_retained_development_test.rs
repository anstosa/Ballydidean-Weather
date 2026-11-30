//! Real retained snapshot through the native served-cohort event and support stage.

use std::path::Path;

use serde_json::{Value, json};
use weather_contracts::{Nullable, SanitizedTrainingMetrics};

use crate::native_retained_snapshot_input_test::retained_oracle;
use crate::{
    ApiMaintenanceShadowEvidenceValues, MaintenanceCanonicalJson, NativeModelEvidenceValues,
    NativeWirePrimitives, RetainedSnapshotInput, admit_retained_snapshot_input,
    prepare_native_retained_development,
};

/// Compare real retained events and the early report with the exact original fitter inputs.
#[test]
fn retained_development_events_and_support_match_node() {
    let (_scratch, oracle) = retained_oracle("retained-events-native-oracle.mjs");
    let root = Path::new(oracle["root"].as_str().unwrap());
    let snapshot = Path::new(oracle["path"].as_str().unwrap());
    let RetainedSnapshotInput::Development(snapshot) =
        admit_retained_snapshot_input(root, snapshot).expect("admit actual retained snapshot")
    else {
        panic!("manifest population must enter the event stage");
    };
    let prepared =
        prepare_native_retained_development(snapshot).expect("read actual training phase");
    let original_identity = prepared
        .first_forecast_identity()
        .expect("first served identity");
    assert_eq!(original_identity.sourceKey, "open-meteo-forecast-v4");
    let analysis = prepared
        .analyze()
        .expect("build all retained metric channels");
    let report = analysis
        .insufficient_report
        .expect("fixture must be sparse");
    assert_eq!(report, oracle["report"].as_str().unwrap().as_bytes());
    let mut events = Vec::new();
    // compare every purpose-relevant event field in the original immutable order
    for (index, event) in analysis.training.events.iter().enumerate() {
        let metrics = analysis
            .training
            .forecast_metrics_at_event(index)
            .expect("winner metrics");
        let station_rows = analysis
            .training
            .station_rows_at(event.valid_at_ms)
            .iter()
            .map(|row| {
                json!({
                    "physicalStationKey": wire_name(row.physical_station_key, weather_contracts::ForecastObservationStationKey::WIRE_VALUES),
                    "metrics": event_metrics(row.metrics),
                })
            })
            .collect::<Vec<_>>();
        events.push(json!({
            "actual": event.actual,
            "leadBand": wire_name(event.lead_band, weather_contracts::ForecastLeadBandKey::WIRE_VALUES),
            "localDate": event.local_date,
            "metric": wire_name(event.metric, weather_contracts::ForecastAdjustmentMetric::WIRE_VALUES),
            "rawForecast": event.raw_forecast,
            "rawForecastMetrics": event_metrics(metrics),
            "rawWindSpeedMps": nullable_metric(&metrics.windSpeedMps),
            "referenceAt": event.reference_at,
            "stableId": event.stable_id,
            "stationRows": station_rows,
            "targetLeadHours": event.target_lead_hours,
            "validAt": event.valid_at,
        }));
    }

    let event_value = NativeModelEvidenceValues::new()
        .decode_shadow_json(&serde_json::to_vec(&events).unwrap())
        .expect("decode actual events for original canonical codec");
    let raw = NativeWirePrimitives::new()
        .encode_canonical_json(&event_value)
        .expect("encode actual events for exact comparison");
    let expected_raw = oracle["events"].as_str().unwrap().as_bytes();
    // report the first differing event instead of flooding failure logs
    if raw != expected_raw {
        let expected: Vec<Value> = serde_json::from_slice(expected_raw).unwrap();
        assert_eq!(events.len(), expected.len());
        for (index, (actual, expected)) in events.iter().zip(expected).enumerate() {
            assert_eq!(*actual, expected, "first differing event {index}");
        }
        panic!("canonical event bytes differ");
    }
    assert!(
        !events.is_empty(),
        "fixture must include positive matched events"
    );
    println!(
        "{} retained events; exact all-metric projection and original support report",
        events.len()
    );
}

/// Render the original winner-owned forecast metrics without losing nulls.
fn event_metrics(metrics: &SanitizedTrainingMetrics) -> Value {
    json!({
        "relativeHumidityPercent": nullable_metric(&metrics.relativeHumidityPercent),
        "temperatureC": nullable_metric(&metrics.temperatureC),
        "windDirectionDegrees": nullable_metric(&metrics.windDirectionDegrees),
        "windGustMps": nullable_metric(&metrics.windGustMps),
        "windSpeedMps": nullable_metric(&metrics.windSpeedMps),
    })
}

/// Select the nullable potential value without changing signed-number semantics.
const fn nullable_metric(metric: &Nullable<f64>) -> Option<f64> {
    match metric {
        Nullable::Null => None,
        Nullable::Value(value) => Some(*value),
    }
}

/// Use the shared generated wire-name tables for the original event shape.
fn wire_name<T: Copy + PartialEq>(value: T, variants: &[(&'static str, T)]) -> &'static str {
    variants
        .iter()
        .find_map(|(name, wire)| (value == *wire).then_some(*name))
        .expect("generated wire name")
}
