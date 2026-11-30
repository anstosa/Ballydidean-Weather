//! Concrete clockless values for verified temperature fit data.

use std::cmp::Ordering;

use weather_contracts::JsonValue;
use weather_database::Sha256Digest;
use weather_edge::ArchiveWirePrimitives;

use crate::native_fit_ascii_collation::{native_fit_collation_admits, native_fit_collation_cmp};
use crate::native_performance_timestamps::supported_date_parse_milliseconds;
use crate::{
    ForecastTrainingPackageRowTime, MaintenanceAnchorStatusJson, MaintenanceCanonicalJson,
    NativePredecessorModelCalendar, NativeWirePrimitives, RainPerformancePackageCompositionValues,
    TemperaturePerformanceDataProjectionValues, TemperaturePerformanceTargetValues,
};

/// Bind only wire and verified calendar owners for temperature projection.
pub struct NativeTemperaturePerformanceValues {
    wire: NativeWirePrimitives,
    calendar: NativePredecessorModelCalendar,
}

impl NativeTemperaturePerformanceValues {
    /// Admit the pinned predecessor calendar without reading a process clock or output root.
    pub fn new() -> Option<Self> {
        Some(Self {
            wire: NativeWirePrimitives::new(),
            calendar: NativePredecessorModelCalendar::new()?,
        })
    }
}

impl MaintenanceCanonicalJson for NativeTemperaturePerformanceValues {
    /// Reuse the shared native canonical object decoder.
    fn parse_canonical_object(&mut self, bytes: &[u8]) -> Option<JsonValue> {
        self.wire.parse_canonical_object(bytes)
    }

    /// Reuse the shared sorted LF-terminated encoder.
    fn encode_canonical_json(&mut self, value: &JsonValue) -> Option<Vec<u8>> {
        self.wire.encode_canonical_json(value)
    }

    /// Hash the exact target and source identity bytes.
    fn sha256(&mut self, bytes: &[u8]) -> Option<Sha256Digest> {
        MaintenanceCanonicalJson::sha256(&mut self.wire, bytes)
    }
}

impl ForecastTrainingPackageRowTime for NativeTemperaturePerformanceValues {
    /// Parse the admitted predecessor ISO timestamp subset.
    fn utc_epoch_milliseconds(&self, value: &str) -> Option<i64> {
        supported_date_parse_milliseconds(&self.wire, value)
    }

    /// Format the original UTC millisecond spelling.
    fn canonical_utc(&self, epoch_ms: i64) -> Option<String> {
        self.wire.format_utc_milliseconds(epoch_ms)
    }

    /// Project a real epoch through the pinned Los Angeles calendar.
    fn los_angeles_local_date(&self, epoch_ms: i64) -> Option<String> {
        let canonical = self.canonical_utc(epoch_ms)?;
        Some(self.calendar.features(&canonical).ok()?.local_date)
    }
}

impl RainPerformancePackageCompositionValues for NativeTemperaturePerformanceValues {
    /// Project one verified record timestamp to its local date partition.
    fn rain_package_local_date(&mut self, record_valid_at: &str) -> Option<String> {
        self.los_angeles_local_date(self.utc_epoch_milliseconds(record_valid_at)?)
    }
}

/// Remove the common canonical document framing before the printable ASCII comparison.
fn collation_body(value: &str) -> &str {
    value.strip_suffix('\n').unwrap_or(value)
}

impl TemperaturePerformanceTargetValues for NativeTemperaturePerformanceValues {
    /// Admit only the finite pinned ASCII profile and the common canonical LF.
    fn admits_js_locale(&self, value: &str) -> bool {
        native_fit_collation_admits(collation_body(value))
    }

    /// Compare only admitted station keys or complete canonical JSON bodies.
    fn compare_js_locale(&self, left: &str, right: &str) -> Ordering {
        native_fit_collation_cmp(collation_body(left), collation_body(right))
    }
}

impl TemperaturePerformanceDataProjectionValues for NativeTemperaturePerformanceValues {
    /// Reuse native JavaScript String coercion with raw UTF-16 preservation.
    fn js_string(&mut self, value: &JsonValue) -> Option<Vec<u16>> {
        MaintenanceAnchorStatusJson::js_string(&mut self.wire, value)
    }
}
