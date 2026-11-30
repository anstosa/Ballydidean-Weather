//! Real file, codec and clock owners for standalone scorecard verification.

use std::fmt;
use std::io;

use weather_contracts::JsonValue;
use weather_database::Sha256Digest;
use weather_edge::ForecastAdjustmentScorecardClock;

use crate::{
    MaintenanceCanonicalJson, NativeProcessClock, NativeProcessClockError, NativeScorecardFiles,
    NativeWirePrimitives, ScorecardClock, ScorecardContractError, ScorecardContractValues,
    ScorecardVerificationValues,
};

/// Bounded ordinary failures from the actual verification owner.
#[derive(Debug)]
pub enum NativeScorecardVerificationError {
    Clock(NativeProcessClockError),
    File(io::Error),
}

impl fmt::Display for NativeScorecardVerificationError {
    /// Preserve the owning clock or file diagnostic.
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        // retain the exact underlying ordinary error without a new wrapper prefix
        match self {
            Self::Clock(error) => fmt::Display::fmt(error, formatter),
            Self::File(error) => fmt::Display::fmt(error, formatter),
        }
    }
}

impl std::error::Error for NativeScorecardVerificationError {}

/// Actual read-only process values without creation-only owners.
pub struct NativeScorecardVerificationValues {
    files: NativeScorecardFiles,
    wire: NativeWirePrimitives,
    clock: NativeProcessClock,
}

impl NativeScorecardVerificationValues {
    /// Bind caller cwd once without reading any selected input.
    pub fn new() -> io::Result<Self> {
        Ok(Self {
            files: NativeScorecardFiles::new(std::env::current_dir()?)?,
            wire: NativeWirePrimitives,
            clock: NativeProcessClock,
        })
    }
}

impl ScorecardClock for NativeScorecardVerificationValues {
    /// Reuse the strict original scorecard instant admission.
    fn utc_epoch_milliseconds(&self, value: &str) -> Option<i64> {
        ScorecardClock::utc_epoch_milliseconds(&self.wire, value)
    }

    /// Reuse the canonical UTC format owner.
    fn canonical_utc(&self, milliseconds: i64) -> Option<String> {
        ScorecardClock::canonical_utc(&self.wire, milliseconds)
    }
}

impl ScorecardContractValues for NativeScorecardVerificationValues {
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

/// translate bounded serde failures to original diagnostics
pub(crate) fn node_json_syntax_diagnostic(bytes: &[u8]) -> Option<String> {
    let decoded = String::from_utf8_lossy(bytes);
    let error = serde_json::from_slice::<serde_json::Value>(decoded.as_bytes()).err()?;
    let reason = error.to_string();
    // translate only syntax shapes with stable source positions
    match reason.as_str() {
        reason if reason.starts_with("EOF while parsing a string") => {
            // preserve dangling escape end-of-input behavior
            if trailing_backslash_count(decoded.as_bytes()) % 2 == 1 {
                return Some("Unexpected end of JSON input".to_owned());
            }
            let location = node_json_location(decoded.as_bytes(), decoded.len())?;
            Some(format!("Unterminated string in JSON {location}"))
        }
        reason if reason.starts_with("EOF while parsing an object") => {
            let byte_offset = decoded.len();
            let location = node_json_location(decoded.as_bytes(), byte_offset)?;
            // distinguish the two completion states exercised by the source command
            match preceding_nonwhitespace(decoded.as_bytes(), byte_offset) {
                Some(b'{') => Some(format!("Expected property name or '}}' in JSON {location}")),
                _ if serde_json_accepts_suffix(decoded.as_bytes(), b'}') => Some(format!(
                    "Expected ',' or '}}' after property value in JSON {location}"
                )),
                _ => None,
            }
        }
        reason if reason.starts_with("EOF while parsing a list") => {
            let byte_offset = decoded.len();
            let location = node_json_location(decoded.as_bytes(), byte_offset)?;
            // admit only a completed array element awaiting its delimiter
            match preceding_nonwhitespace(decoded.as_bytes(), byte_offset) {
                Some(b'[') => Some("Unexpected end of JSON input".to_owned()),
                _ if serde_json_accepts_suffix(decoded.as_bytes(), b']') => Some(format!(
                    "Expected ',' or ']' after array element in JSON {location}"
                )),
                _ => None,
            }
        }
        reason if reason.starts_with("expected `,` or `}`") => {
            let location = serde_json_location(decoded.as_bytes(), &error)?;
            Some(format!(
                "Expected ',' or '}}' after property value in JSON {location}"
            ))
        }
        reason if reason.starts_with("expected `,` or `]`") => {
            let location = serde_json_location(decoded.as_bytes(), &error)?;
            Some(format!(
                "Expected ',' or ']' after array element in JSON {location}"
            ))
        }
        reason if reason.starts_with("key must be a string") => {
            let byte_offset = serde_json_byte_offset(decoded.as_bytes(), &error)?;
            let location = node_json_location(decoded.as_bytes(), byte_offset)?;
            let expectation = match preceding_nonwhitespace(decoded.as_bytes(), byte_offset) {
                Some(b',') => "Expected double-quoted property name",
                _ => "Expected property name or '}'",
            };
            Some(format!("{expectation} in JSON {location}"))
        }
        reason if reason.starts_with("trailing comma") => {
            let location = serde_json_location(decoded.as_bytes(), &error)?;
            Some(format!(
                "Expected double-quoted property name in JSON {location}"
            ))
        }
        reason if reason.starts_with("trailing characters") => {
            let location = serde_json_location(decoded.as_bytes(), &error)?;
            Some(format!(
                "Unexpected non-whitespace character after JSON {location}"
            ))
        }
        reason if reason.starts_with("invalid escape") => {
            let byte_offset = serde_json_byte_offset(decoded.as_bytes(), &error)?;
            // translate only the ordinary escape byte that serde locates directly
            if decoded.as_bytes().get(byte_offset.checked_sub(1)?).copied() != Some(b'\\') {
                return None;
            }
            let location = node_json_location(decoded.as_bytes(), byte_offset)?;
            Some(format!("Bad escaped character in JSON {location}"))
        }
        reason if reason.starts_with("EOF while parsing a value") => {
            Some("Unexpected end of JSON input".to_owned())
        }
        // retain truncated literals and other private-source shapes behind the generic diagnostic
        _ => None,
    }
}

/// convert one serde byte location to utf-16
fn serde_json_location(bytes: &[u8], error: &serde_json::Error) -> Option<String> {
    node_json_location(bytes, serde_json_byte_offset(bytes, error)?)
}

/// resolve serde's byte column to an offset
fn serde_json_byte_offset(bytes: &[u8], error: &serde_json::Error) -> Option<usize> {
    let line_start = match error.line() {
        0 => return None,
        1 => 0,
        line => bytes
            .iter()
            .enumerate()
            .filter(|(_, byte)| **byte == b'\n')
            .nth(line.checked_sub(2)?)
            .map(|(index, _)| index + 1)?,
    };
    let byte_offset = line_start.checked_add(error.column().checked_sub(1)?)?;
    (byte_offset <= bytes.len()).then_some(byte_offset)
}

/// render the original utf-16 source location
fn node_json_location(bytes: &[u8], byte_offset: usize) -> Option<String> {
    let prefix = std::str::from_utf8(bytes.get(..byte_offset)?).ok()?;
    let position = prefix.encode_utf16().count();
    let mut line = 1;
    let mut column = 1;
    let mut previous_carriage_return = false;
    // count original line breaks while collapsing crlf
    for character in prefix.chars() {
        match character {
            '\r' => {
                line += 1;
                column = 1;
                previous_carriage_return = true;
            }
            '\n' if previous_carriage_return => {
                previous_carriage_return = false;
            }
            '\n' | '\u{2028}' | '\u{2029}' => {
                line += 1;
                column = 1;
                previous_carriage_return = false;
            }
            _ => {
                column += character.len_utf16();
                previous_carriage_return = false;
            }
        }
    }
    Some(format!(
        "at position {position} (line {line} column {column})"
    ))
}

/// find the prior non-whitespace token byte
fn preceding_nonwhitespace(bytes: &[u8], byte_offset: usize) -> Option<u8> {
    bytes
        .get(..byte_offset)?
        .iter()
        .rev()
        .copied()
        .find(|byte| !matches!(byte, b' ' | b'\t' | b'\r' | b'\n'))
}

/// count terminal backslashes in one incomplete string
fn trailing_backslash_count(bytes: &[u8]) -> usize {
    bytes
        .iter()
        .rev()
        .take_while(|byte| **byte == b'\\')
        .count()
}

/// test one serde completion without owning a parser
fn serde_json_accepts_suffix(bytes: &[u8], suffix: u8) -> bool {
    let mut completed = Vec::with_capacity(bytes.len() + 1);
    completed.extend_from_slice(bytes);
    completed.push(suffix);
    serde_json::from_slice::<serde_json::Value>(&completed).is_ok()
}

impl MaintenanceCanonicalJson for NativeScorecardVerificationValues {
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

impl ScorecardVerificationValues for NativeScorecardVerificationValues {
    type Error = NativeScorecardVerificationError;

    /// Capture the real scorecard epoch once before any input admission.
    fn capture_scorecard_clock(&mut self) -> Result<i64, Self::Error> {
        ForecastAdjustmentScorecardClock::now(&self.clock)
            .map(|now| now.epoch_ms)
            .map_err(NativeScorecardVerificationError::Clock)
    }

    /// Read the exact ordinary input or the bounded oversized sentinel.
    fn read_scorecard_file(&mut self, raw: &str) -> Result<Vec<u8>, Self::Error> {
        self.files
            .read_verified_input(raw)
            .map_err(NativeScorecardVerificationError::File)
    }
}
