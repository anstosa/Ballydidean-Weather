//! Real file, codec, clock, timestamp, and ordering owners for scorecard creation.

use std::cmp::Ordering;
use std::io;
use std::path::PathBuf;

use weather_contracts::JsonValue;
use weather_database::Sha256Digest;
use weather_edge::{ArchiveWirePrimitives, ForecastAdjustmentScorecardClock};

use crate::native_performance_timestamps::supported_date_parse_milliseconds;
use crate::native_scorecard_verification_values::node_json_syntax_diagnostic;
use crate::{
    MaintenanceCanonicalJson, NativeProcessClock, NativeScorecardFiles,
    NativeScorecardVerificationError, NativeWirePrimitives, RainPerformanceTimestampValues,
    ScorecardClock, ScorecardCommandValues, ScorecardContractError, ScorecardContractValues,
    ScorecardVerificationValues,
};

/// Actual process values needed by the original scorecard creation command.
pub struct NativeScorecardCreationValues {
    files: NativeScorecardFiles,
    wire: NativeWirePrimitives,
    clock: NativeProcessClock,
}

impl NativeScorecardCreationValues {
    /// Bind the caller's working directory once before reading selected inputs.
    pub fn new(working_directory: PathBuf) -> io::Result<Self> {
        Ok(Self {
            files: NativeScorecardFiles::new(working_directory)?,
            wire: NativeWirePrimitives::new(),
            clock: NativeProcessClock,
        })
    }
}

impl ScorecardClock for NativeScorecardCreationValues {
    /// Reuse the strict original scorecard instant admission.
    fn utc_epoch_milliseconds(&self, value: &str) -> Option<i64> {
        ScorecardClock::utc_epoch_milliseconds(&self.wire, value)
    }

    /// Reuse the canonical UTC format owner.
    fn canonical_utc(&self, milliseconds: i64) -> Option<String> {
        ScorecardClock::canonical_utc(&self.wire, milliseconds)
    }
}

impl ScorecardContractValues for NativeScorecardCreationValues {
    /// Reuse the actual edge and publication scorecard decoder.
    fn decode_scorecard_json(&mut self, bytes: &[u8]) -> Result<JsonValue, ScorecardContractError> {
        // preserve the original empty-json diagnostic without echoing malformed private data
        if bytes
            .iter()
            .all(|byte| matches!(byte, b' ' | b'\t' | b'\r' | b'\n'))
        {
            return Err(ScorecardContractError::new("Unexpected end of JSON input"));
        }
        // keep valid and semantic admission on the shared scorecard codec
        match self.wire.decode_scorecard_json(bytes) {
            Ok(document) => Ok(document),
            Err(error) => node_json_syntax_diagnostic(bytes)
                .map(ScorecardContractError::new)
                .map_or(Err(error), Err),
        }
    }

    /// Preserve the existing closed private-member rule.
    fn scorecard_private_member_key(&self, key: &[u16]) -> bool {
        self.wire.scorecard_private_member_key(key)
    }
}

impl MaintenanceCanonicalJson for NativeScorecardCreationValues {
    /// Reuse the actual canonical object codec.
    fn parse_canonical_object(&mut self, bytes: &[u8]) -> Option<JsonValue> {
        self.wire.parse_canonical_object(bytes)
    }

    /// Reuse the actual canonical JSON encoding.
    fn encode_canonical_json(&mut self, value: &JsonValue) -> Option<Vec<u8>> {
        self.wire.encode_canonical_json(value)
    }

    /// Hash selected exact input bytes through the genuine digest owner.
    fn sha256(&mut self, bytes: &[u8]) -> Option<Sha256Digest> {
        MaintenanceCanonicalJson::sha256(&mut self.wire, bytes)
    }
}

impl ScorecardVerificationValues for NativeScorecardCreationValues {
    type Error = NativeScorecardVerificationError;

    /// Capture the real scorecard epoch once before any input admission.
    fn capture_scorecard_clock(&mut self) -> Result<i64, Self::Error> {
        ForecastAdjustmentScorecardClock::now(&self.clock)
            .map(|now| now.epoch_ms)
            .map_err(NativeScorecardVerificationError::Clock)
    }

    /// Read the complete original creation input without the verifier-only ceiling.
    fn read_scorecard_file(&mut self, raw: &str) -> Result<Vec<u8>, Self::Error> {
        self.files
            .read(raw)
            .map_err(NativeScorecardVerificationError::File)
    }
}

impl RainPerformanceTimestampValues for NativeScorecardCreationValues {
    /// Parse the supported ISO subset of the predecessor's JavaScript date domain.
    fn parse_js_timestamp_ms(&mut self, value: &[u16]) -> Option<i64> {
        let value = String::from_utf16(value).ok()?;
        supported_date_parse_milliseconds(&self.wire, &value)
    }

    /// Format one admitted epoch with the exact `Date.toISOString` millisecond spelling.
    fn format_utc_milliseconds(&mut self, epoch_ms: i64) -> Option<Vec<u16>> {
        ArchiveWirePrimitives::format_utc_milliseconds(&self.wire, epoch_ms)
            .map(|value| value.encode_utf16().collect())
    }
}

impl ScorecardCommandValues for NativeScorecardCreationValues {
    /// Order valid fixed-width ISO date labels exactly without panicking on rejected Unicode.
    fn compare_scorecard_labels(&self, left: &str, right: &str) -> Ordering {
        // UTF-16 lexical order is exact for admitted ASCII dates; final validation rejects others
        left.encode_utf16().cmp(right.encode_utf16())
    }
}
