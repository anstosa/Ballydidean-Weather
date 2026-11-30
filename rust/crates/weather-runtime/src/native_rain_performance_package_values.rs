//! Native filesystem, wire, compression, and calendar owners for rain package evaluation.

use std::io;

use jiff::{Span, Timestamp, civil::Date, tz::TimeZone};
use weather_contracts::JsonValue;
use weather_database::Sha256Digest;
use weather_edge::{ArchiveWirePrimitives, RevisionArchiveCanonicalCodec};

use crate::native_performance_timestamps::supported_date_parse_milliseconds;
use crate::{
    ForecastTrainingPackageManifestValues, ForecastTrainingPackageRowTime,
    ForecastTrainingPackageVerificationValues, MaintenanceCanonicalJson,
    NativeEvaluationStreamingCodec, NativeForecastTrainingPackageFiles, NativeWirePrimitives,
    RainPerformanceEdgeRowsValues, RainPerformancePackageLoaderValues,
    RainPerformanceTimestampValues,
};

const SITE_TIMEZONE: &str = "America/Los_Angeles";
const NODE_MAXIMUM_MEMBER_STRING_BYTES: usize = 536_870_888;

/// Native process-bound values used to load a verifier-admitted rain package pair.
pub struct NativeRainPerformancePackageValues {
    files: NativeForecastTrainingPackageFiles,
    primitives: NativeWirePrimitives,
    streaming: NativeEvaluationStreamingCodec,
}

impl NativeRainPerformancePackageValues {
    /// Capture the actual process directory once for the complete command invocation.
    pub fn new() -> io::Result<Self> {
        Ok(Self {
            files: NativeForecastTrainingPackageFiles::new(std::env::current_dir()?)?,
            primitives: NativeWirePrimitives::new(),
            streaming: NativeEvaluationStreamingCodec,
        })
    }

    /// Bind a known absolute process directory for isolated native tests.
    #[cfg(test)]
    fn at(working_directory: std::path::PathBuf) -> io::Result<Self> {
        Ok(Self {
            files: NativeForecastTrainingPackageFiles::new(working_directory)?,
            primitives: NativeWirePrimitives::new(),
            streaming: NativeEvaluationStreamingCodec,
        })
    }
}

impl MaintenanceCanonicalJson for NativeRainPerformancePackageValues {
    /// Decode only recursively canonical control documents.
    fn parse_canonical_object(&mut self, bytes: &[u8]) -> Option<JsonValue> {
        self.primitives.parse_canonical_object(bytes)
    }

    /// Encode recursively sorted JSON with one line feed.
    fn encode_canonical_json(&mut self, value: &JsonValue) -> Option<Vec<u8>> {
        self.primitives.encode_canonical_json(value)
    }

    /// Hash exact package bytes with SHA-256.
    fn sha256(&mut self, bytes: &[u8]) -> Option<Sha256Digest> {
        MaintenanceCanonicalJson::sha256(&mut self.primitives, bytes)
    }
}

impl RainPerformanceEdgeRowsValues for NativeRainPerformancePackageValues {
    /// Decode one complete verifier-bound JSON document.
    fn decode_json(&mut self, bytes: &[u8]) -> Option<JsonValue> {
        self.primitives.decode_json(bytes)
    }

    /// Inflate edge evidence under the caller's original fixed output ceiling.
    fn gunzip_bounded(
        &mut self,
        compressed: &[u8],
        maximum_output_bytes: usize,
    ) -> Option<Vec<u8>> {
        self.streaming
            .gunzip_bounded(compressed, maximum_output_bytes)
    }
}

impl RainPerformanceTimestampValues for NativeRainPerformancePackageValues {
    /// Parse the supported ISO subset of the predecessor's JavaScript date domain.
    fn parse_js_timestamp_ms(&mut self, value: &[u16]) -> Option<i64> {
        let value = String::from_utf16(value).ok()?;
        supported_date_parse_milliseconds(&self.primitives, &value)
    }

    /// Format one admitted epoch with the exact `Date.toISOString` millisecond spelling.
    fn format_utc_milliseconds(&mut self, epoch_ms: i64) -> Option<Vec<u16>> {
        self.primitives
            .format_utc_milliseconds(epoch_ms)
            .map(|value| value.encode_utf16().collect())
    }
}

impl RainPerformancePackageLoaderValues for NativeRainPerformancePackageValues {
    type Error = io::Error;

    /// Resolve one caller path from the directory captured at process startup.
    fn resolve_package_root(&mut self, raw: &str) -> Result<String, Self::Error> {
        self.files.absolute_path(raw)
    }

    /// Read one nonsymbolic regular member beneath the already resolved package root.
    fn read_package_file(&mut self, root: &str, member_path: &str) -> Result<Vec<u8>, Self::Error> {
        self.files
            .read_regular_file(root, member_path)?
            .ok_or_else(|| unavailable_member(member_path))
    }

    /// Inflate one verifier-bound forecast member within Node's string materialization ceiling.
    fn gunzip_forecast_member(&mut self, compressed: &[u8]) -> Result<Vec<u8>, Self::Error> {
        gunzip_forecast_member(&self.streaming, compressed)
    }
}

/// Native process-bound values used by the forecast-training package verifier.
pub struct NativeRainForecastVerificationValues {
    files: NativeForecastTrainingPackageFiles,
    primitives: NativeWirePrimitives,
    streaming: NativeEvaluationStreamingCodec,
    timezone: TimeZone,
}

impl NativeRainForecastVerificationValues {
    /// Capture the actual process directory and load the reviewed site timezone once.
    pub fn new() -> io::Result<Self> {
        Self::at(std::env::current_dir()?)
    }

    /// Bind a known absolute process directory for isolated native tests.
    fn at(working_directory: std::path::PathBuf) -> io::Result<Self> {
        Ok(Self {
            files: NativeForecastTrainingPackageFiles::new(working_directory)?,
            primitives: NativeWirePrimitives::new(),
            streaming: NativeEvaluationStreamingCodec,
            timezone: crate::native_open_meteo_values::load_named_timezone(SITE_TIMEZONE)
                .ok_or_else(|| invalid("site timezone unavailable"))?,
        })
    }
}

impl MaintenanceCanonicalJson for NativeRainForecastVerificationValues {
    /// Decode only recursively canonical control documents.
    fn parse_canonical_object(&mut self, bytes: &[u8]) -> Option<JsonValue> {
        self.primitives.parse_canonical_object(bytes)
    }

    /// Encode recursively sorted JSON with one line feed.
    fn encode_canonical_json(&mut self, value: &JsonValue) -> Option<Vec<u8>> {
        self.primitives.encode_canonical_json(value)
    }

    /// Hash exact package bytes with SHA-256.
    fn sha256(&mut self, bytes: &[u8]) -> Option<Sha256Digest> {
        MaintenanceCanonicalJson::sha256(&mut self.primitives, bytes)
    }
}

impl ForecastTrainingPackageManifestValues for NativeRainForecastVerificationValues {
    /// Project one canonical UTC date label to its Unix-relative ordinal.
    fn local_date_ordinal(&mut self, date: &str) -> Option<i64> {
        date_ordinal(date, &self.primitives)
    }

    /// Parse one source instant only when it carries an explicit UTC offset.
    fn utc_epoch_milliseconds(&mut self, instant: &str) -> Option<i64> {
        self.primitives.parse_explicit_utc_milliseconds(instant)
    }
}

impl ForecastTrainingPackageRowTime for NativeRainForecastVerificationValues {
    /// Parse one verifier-bound source instant without timezone inference.
    fn utc_epoch_milliseconds(&self, value: &str) -> Option<i64> {
        self.primitives.parse_explicit_utc_milliseconds(value)
    }

    /// Format one exact millisecond instant in canonical UTC.
    fn canonical_utc(&self, epoch_ms: i64) -> Option<String> {
        self.primitives.format_utc_milliseconds(epoch_ms)
    }

    /// Resolve the original Ballydidean calendar label.
    fn los_angeles_local_date(&self, epoch_ms: i64) -> Option<String> {
        let timestamp = Timestamp::from_millisecond(epoch_ms).ok()?;
        Some(self.timezone.to_datetime(timestamp).date().to_string())
    }
}

impl ForecastTrainingPackageVerificationValues for NativeRainForecastVerificationValues {
    type Error = io::Error;

    /// Resolve one package path from the captured process directory.
    fn absolute_path(&mut self, raw: &str) -> Result<String, Self::Error> {
        self.files.absolute_path(raw)
    }

    /// Resolve one nonsymbolic package root to its real identity.
    fn canonical_package_path(&mut self, absolute: &str) -> Result<Option<String>, Self::Error> {
        self.files.canonical_package_path(absolute)
    }

    /// Read one declared regular package member without following its leaf.
    fn read_regular_file(
        &mut self,
        root: &str,
        relative_path: &str,
    ) -> Result<Option<Vec<u8>>, Self::Error> {
        self.files.read_regular_file(root, relative_path)
    }

    /// Enumerate the exact real directory and regular-file package tree.
    fn collect_regular_tree_entries(
        &mut self,
        root: &str,
    ) -> Result<Option<Vec<String>>, Self::Error> {
        self.files.collect_regular_tree_entries(root)
    }

    /// Decode one complete ordinary JSON row.
    fn decode_json(&mut self, bytes: &[u8]) -> Option<JsonValue> {
        self.primitives.decode_json(bytes)
    }

    /// Inflate one complete forecast member with the original verifier semantics.
    fn gunzip(&mut self, compressed: &[u8]) -> Result<Vec<u8>, Self::Error> {
        gunzip_forecast_member(&self.streaming, compressed)
    }

    /// Enumerate exact inclusive local-date labels.
    fn inclusive_local_dates(&mut self, from: &str, to: &str) -> Option<Vec<String>> {
        let mut current = from.parse::<Date>().ok()?;
        let end = to.parse::<Date>().ok()?;
        let one_day = Span::new().try_days(1).ok()?;
        let mut dates = Vec::new();
        // retain each label through the inclusive endpoint
        while current <= end {
            dates.push(current.to_string());
            current = current.checked_add(one_day).ok()?;
        }
        Some(dates)
    }

    /// Enumerate the actual twenty-three to twenty-five UTC hours in one site date.
    fn local_date_utc_hours(&mut self, local_date: &str) -> Option<Vec<i64>> {
        let center = date_ordinal(local_date, &self.primitives)?.checked_mul(86_400_000)?;
        let start = center.checked_sub(43_200_000)?;
        let end = center.checked_add(129_600_000)?;
        let mut hours = Vec::new();
        let mut current = start;
        // reproduce the predecessor's bounded timezone scan
        while current <= end {
            let timestamp = Timestamp::from_millisecond(current).ok()?;
            // retain only the requested local calendar label
            if self.timezone.to_datetime(timestamp).date().to_string() == local_date {
                hours.push(current);
            }
            current = current.checked_add(3_600_000)?;
        }
        (23..=25).contains(&hours.len()).then_some(hours)
    }
}

/// Inflate concatenated gzip members within the pinned Node string materialization ceiling.
fn gunzip_forecast_member(
    streaming: &NativeEvaluationStreamingCodec,
    compressed: &[u8],
) -> io::Result<Vec<u8>> {
    streaming
        .gunzip_bounded(compressed, NODE_MAXIMUM_MEMBER_STRING_BYTES)
        .ok_or_else(|| invalid("forecast package member decompression failed"))
}

/// Project a canonical date through the same UTC-label ordinal as the predecessor.
fn date_ordinal(date: &str, primitives: &NativeWirePrimitives) -> Option<i64> {
    // retain only the canonical date width
    if date.len() != 10 {
        return None;
    }
    primitives
        .canonical_utc_milliseconds(&format!("{date}T00:00:00.000Z"))
        .map(|milliseconds| milliseconds.div_euclid(86_400_000))
}

/// Build one stable invalid-data failure at the native owner boundary.
fn invalid(detail: &'static str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, detail)
}

/// Build one stable missing-member failure after the no-follow filesystem check.
fn unavailable_member(member_path: &str) -> io::Error {
    io::Error::new(
        io::ErrorKind::NotFound,
        format!("package member is unavailable: {member_path}"),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use flate2::{Compression, GzBuilder};
    use std::io::Write;

    /// Compress one bounded in-memory document for native decoder coverage.
    fn gzip(bytes: &[u8]) -> Vec<u8> {
        let mut encoder = GzBuilder::new()
            .mtime(0)
            .operating_system(3)
            .write(Vec::new(), Compression::best());
        encoder.write_all(bytes).unwrap();
        encoder.finish().unwrap()
    }

    /// Bind path, timestamp, JSON, digest, and bounded gzip behavior to the real owners.
    #[test]
    fn performance_values_delegate_to_native_owners() {
        let working_directory = std::env::current_dir().unwrap();
        let mut values = NativeRainPerformancePackageValues::at(working_directory.clone()).unwrap();
        assert_eq!(
            values.resolve_package_root("fixtures/../package").unwrap(),
            working_directory.join("package").to_str().unwrap()
        );
        assert_eq!(
            values.parse_js_timestamp_ms(
                &"2026-11-01T01:30:00.123456-07:00"
                    .encode_utf16()
                    .collect::<Vec<_>>()
            ),
            Some(1_793_521_800_123)
        );
        assert_eq!(
            values.parse_js_timestamp_ms(&"2026-10-01".encode_utf16().collect::<Vec<_>>()),
            values
                .primitives
                .canonical_utc_milliseconds("2026-10-01T00:00:00.000Z")
        );
        assert_eq!(
            String::from_utf16(&values.format_utc_milliseconds(1_793_521_800_123).unwrap())
                .unwrap(),
            "2026-11-01T08:30:00.123Z"
        );
        let compressed = gzip(b"edge");
        assert_eq!(
            values.gunzip_bounded(&compressed, 4),
            Some(b"edge".to_vec())
        );
        assert_eq!(values.gunzip_bounded(&compressed, 3), None);
    }

    /// Match the inclusive civil calendar and both Los Angeles DST day lengths.
    #[test]
    fn forecast_values_use_the_site_calendar() {
        let working_directory = std::env::current_dir().unwrap();
        let mut values = NativeRainForecastVerificationValues::at(working_directory).unwrap();
        assert_eq!(
            values.inclusive_local_dates("2026-10-31", "2026-11-02"),
            Some(vec![
                "2026-10-31".to_owned(),
                "2026-11-01".to_owned(),
                "2026-11-02".to_owned(),
            ])
        );
        assert_eq!(values.local_date_utc_hours("2026-03-08").unwrap().len(), 23);
        assert_eq!(values.local_date_utc_hours("2026-11-01").unwrap().len(), 25);
        assert_eq!(
            ForecastTrainingPackageRowTime::los_angeles_local_date(&values, 1_793_521_800_123,)
                .as_deref(),
            Some("2026-11-01")
        );
        assert_eq!(values.gunzip(&gzip(b"forecast")).unwrap(), b"forecast");
    }
}
