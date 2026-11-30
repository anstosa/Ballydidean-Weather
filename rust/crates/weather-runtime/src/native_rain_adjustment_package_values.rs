//! actual native values for strict rain adjustment package verification.

use std::io::{self, Read};

use regex::Regex;
use weather_contracts::JsonValue;
use weather_database::Sha256Digest;
use weather_edge::{ArchiveWirePrimitives, RevisionArchiveCanonicalCodec};

use crate::native_performance_timestamps::supported_date_parse_milliseconds;
use crate::{
    AdjustmentEvaluationBodyInspection, AdjustmentEvaluationEdgeMember,
    AdjustmentEvaluationEdgeVerificationValues, AdjustmentEvaluationPackageManifestValues,
    AdjustmentEvaluationPackageRowValues, AdjustmentEvaluationPackageVerificationValues,
    AdjustmentEvaluationStreamError, AdjustmentEvaluationStreamingValues,
    MaintenanceAnchorStatusJson, MaintenanceCanonicalJson, NativeAdjustmentEvaluationOpenedMember,
    NativeAdjustmentEvaluationPackageFiles, NativeEvaluationStreamingCodec, NativeWirePrimitives,
    native_node_gzip_candidate, read_verified_adjustment_evaluation_member,
};

const PRIVATE_MATERIAL_PATTERN: &str =
    "(?i)(api[_-]?key|authorization|password|secret|token|https?://)";
const PRIVATE_MATERIAL_TAIL_UNITS: usize = 16;

/// complete file-only owner used to verify and materialize rain adjustment packages.
pub struct NativeRainAdjustmentVerificationValues {
    files: NativeAdjustmentEvaluationPackageFiles,
    streaming: NativeEvaluationStreamingCodec,
    wire: NativeWirePrimitives,
    private_material: Regex,
}

impl NativeRainAdjustmentVerificationValues {
    /// construct the native owner and its shared private-material matcher.
    pub fn new() -> io::Result<Self> {
        Ok(Self {
            files: NativeAdjustmentEvaluationPackageFiles,
            streaming: NativeEvaluationStreamingCodec,
            wire: NativeWirePrimitives::new(),
            private_material: Regex::new(PRIVATE_MATERIAL_PATTERN).map_err(io::Error::other)?,
        })
    }
}

impl MaintenanceCanonicalJson for NativeRainAdjustmentVerificationValues {
    /// parse one exact canonical object through the approved native JSON owner.
    fn parse_canonical_object(&mut self, bytes: &[u8]) -> Option<JsonValue> {
        MaintenanceCanonicalJson::parse_canonical_object(&mut self.wire, bytes)
    }

    /// encode recursively sorted JSON with the predecessor record delimiter.
    fn encode_canonical_json(&mut self, value: &JsonValue) -> Option<Vec<u8>> {
        MaintenanceCanonicalJson::encode_canonical_json(&mut self.wire, value)
    }

    /// hash exact bytes through the approved native digest owner.
    fn sha256(&mut self, bytes: &[u8]) -> Option<Sha256Digest> {
        MaintenanceCanonicalJson::sha256(&mut self.wire, bytes)
    }
}

impl AdjustmentEvaluationPackageManifestValues for NativeRainAdjustmentVerificationValues {
    type Error = io::Error;

    /// read one stable no-follow package control within its declared bound.
    fn read_bounded_regular_file(
        &mut self,
        root: &str,
        relative_path: &str,
        maximum_bytes: u64,
        description: &str,
    ) -> Result<Vec<u8>, Self::Error> {
        self.files
            .read_bounded_control(root, relative_path, maximum_bytes, description)
    }

    /// decode one complete manifest JSON document without canonicalizing it first.
    fn decode_json(&mut self, bytes: &[u8]) -> Result<JsonValue, Self::Error> {
        ArchiveWirePrimitives::decode_json(&self.wire, bytes)
            .ok_or_else(|| io::Error::other("manifest JSON differs"))
    }

    /// hash one manifest byte population through the shared canonical digest owner.
    fn sha256(&mut self, bytes: &[u8]) -> Option<Sha256Digest> {
        MaintenanceCanonicalJson::sha256(self, bytes)
    }

    /// apply the package's JavaScript string coercion before parsing its timestamp.
    fn utc_epoch_milliseconds(&mut self, instant: &JsonValue) -> Option<i64> {
        timestamp_milliseconds(&mut self.wire, instant)
    }

    /// project one real canonical UTC date to its timezone-independent day ordinal.
    fn local_date_ordinal(&mut self, date: &str) -> Option<i64> {
        local_date_ordinal(&self.wire, date)
    }

    /// enumerate the complete stable regular-file population below the package root.
    fn collect_regular_files(&mut self, root: &str) -> Result<Vec<String>, Self::Error> {
        self.files.list_regular_files(root)
    }
}

impl AdjustmentEvaluationPackageRowValues for NativeRainAdjustmentVerificationValues {
    /// decode one packaged JSONL row through the production native JSON owner.
    fn decode_json(&mut self, bytes: &[u8]) -> Option<JsonValue> {
        ArchiveWirePrimitives::decode_json(&self.wire, bytes)
    }

    /// reproduce Date.parse coercion for the explicit package timestamp domain.
    fn js_timestamp_milliseconds(&mut self, value: &JsonValue) -> Option<i64> {
        timestamp_milliseconds(&mut self.wire, value)
    }

    /// apply the predecessor's canonical local-date expression after String coercion.
    fn matches_canonical_local_date(&mut self, value: &JsonValue) -> bool {
        self.wire
            .js_string(value)
            .is_some_and(|units| matches_canonical_local_date(&units))
    }

    /// inspect the ordered JSON payload for credentials, authorization, or URLs.
    fn payload_contains_forbidden_private_material(&mut self, payload: &JsonValue) -> bool {
        ArchiveWirePrimitives::encode_ordered_json(&self.wire, payload).is_none_or(|bytes| {
            self.private_material
                .is_match(&String::from_utf8_lossy(&bytes))
        })
    }
}

impl AdjustmentEvaluationStreamingValues for NativeRainAdjustmentVerificationValues {
    type Digest = <NativeEvaluationStreamingCodec as AdjustmentEvaluationStreamingValues>::Digest;
    type Inflated<R: Read> =
        <NativeEvaluationStreamingCodec as AdjustmentEvaluationStreamingValues>::Inflated<R>;

    /// start one independent streaming SHA-256 state.
    fn begin_sha256(&mut self) -> Self::Digest {
        self.streaming.begin_sha256()
    }

    /// inflate concatenated gzip members while retaining the caller's pull boundary.
    fn gunzip_stream<R: Read>(&mut self, compressed: R) -> io::Result<Self::Inflated<R>> {
        self.streaming.gunzip_stream(compressed)
    }
}

impl AdjustmentEvaluationEdgeVerificationValues for NativeRainAdjustmentVerificationValues {
    type Error = AdjustmentEvaluationStreamError;

    /// read and rebind one small edge member through the strict opened-member boundary.
    fn read_bound_edge_member(
        &mut self,
        root: &str,
        member: &AdjustmentEvaluationEdgeMember,
        maximum_bytes: usize,
    ) -> Result<Vec<u8>, Self::Error> {
        read_verified_adjustment_evaluation_member(
            root,
            &member.path,
            member.size_bytes,
            &member.sha256,
            maximum_bytes,
            self,
        )
    }

    /// inflate one frozen edge object under the caller's exact output ceiling.
    fn gunzip_bounded(
        &mut self,
        compressed: &[u8],
        maximum_output_bytes: usize,
    ) -> Option<Vec<u8>> {
        self.streaming
            .gunzip_bounded(compressed, maximum_output_bytes)
    }

    /// reproduce the retained Node level-nine gzip bytes with the admitted native compressor.
    fn gzip_deterministic(&mut self, plaintext: &[u8]) -> Option<Vec<u8>> {
        native_node_gzip_candidate(plaintext)
    }
}

impl AdjustmentEvaluationPackageVerificationValues for NativeRainAdjustmentVerificationValues {
    type OpenedMember = NativeAdjustmentEvaluationOpenedMember;
    type BodyInspection = NativeRainPrivateBodyInspection;

    /// open one admitted package member and retain its initial descriptor metadata.
    fn open_declared_member(
        &mut self,
        root: &str,
        member_path: &str,
    ) -> io::Result<Self::OpenedMember> {
        self.files.open_member(root, member_path)
    }

    /// start one bounded streaming UTF-8 private-material inspection.
    fn begin_body_inspection(&mut self) -> Self::BodyInspection {
        NativeRainPrivateBodyInspection::new(self.private_material.clone())
    }

    /// preserve JavaScript relational comparison for coerced non-string receipts.
    fn receipt_is_later(&mut self, next: &JsonValue, prior: &JsonValue) -> bool {
        javascript_is_later(&mut self.wire, next, prior)
    }
}

/// streaming UTF-8 inspector retaining only decoder state and the overlap tail.
pub struct NativeRainPrivateBodyInspection {
    private_material: Regex,
    inspection_tail: Vec<u16>,
    incomplete_utf8: Vec<u8>,
}

impl NativeRainPrivateBodyInspection {
    /// start an empty decoder using the already compiled shared expression.
    fn new(private_material: Regex) -> Self {
        Self {
            private_material,
            inspection_tail: Vec::new(),
            incomplete_utf8: Vec::new(),
        }
    }

    /// decode one streaming chunk without replacing an incomplete trailing scalar early.
    fn decode_chunk(&mut self, bytes: &[u8]) -> String {
        let mut input = std::mem::take(&mut self.incomplete_utf8);
        input.extend_from_slice(bytes);
        let mut decoded = String::new();
        let mut remaining = input.as_slice();

        // reproduce StringDecoder replacement while retaining a final incomplete scalar
        loop {
            // consume the complete suffix without another replacement pass
            match std::str::from_utf8(remaining) {
                Ok(valid) => {
                    decoded.push_str(valid);
                    break;
                }
                Err(error) => {
                    let valid_bytes = &remaining[..error.valid_up_to()];
                    // append the decoder-confirmed UTF-8 prefix
                    if !valid_bytes.is_empty() {
                        decoded.push_str(
                            std::str::from_utf8(valid_bytes)
                                .expect("the UTF-8 error exposes a valid prefix"),
                        );
                    }
                    let invalid = &remaining[error.valid_up_to()..];
                    // replace a complete invalid sequence or retain the incomplete tail
                    if let Some(length) = error.error_len() {
                        decoded.push('\u{fffd}');
                        remaining = &invalid[length..];
                    } else {
                        self.incomplete_utf8.extend_from_slice(invalid);
                        break;
                    }
                }
            }
        }
        decoded
    }

    /// inspect decoded text and retain the final sixteen JavaScript string units.
    fn inspect_decoded(&mut self, decoded: &str) -> bool {
        let mut inspection = std::mem::take(&mut self.inspection_tail);
        inspection.extend(decoded.encode_utf16());
        let contains = self
            .private_material
            .is_match(&String::from_utf16_lossy(&inspection));
        let keep_from = inspection.len().saturating_sub(PRIVATE_MATERIAL_TAIL_UNITS);
        self.inspection_tail = inspection.split_off(keep_from);
        contains
    }
}

impl AdjustmentEvaluationBodyInspection for NativeRainPrivateBodyInspection {
    /// inspect one pulled body chunk using the predecessor's shared decoder tail.
    fn contains_private_material(&mut self, bytes: &[u8]) -> bool {
        let decoded = self.decode_chunk(bytes);
        self.inspect_decoded(&decoded)
    }

    /// flush the final incomplete UTF-8 scalar and inspect it with the retained tail.
    fn finish_contains_private_material(self) -> bool {
        let mut inspection = self.inspection_tail;
        inspection.extend(String::from_utf8_lossy(&self.incomplete_utf8).encode_utf16());
        self.private_material
            .is_match(&String::from_utf16_lossy(&inspection))
    }
}

/// Coerce one package timestamp and admit the supported JavaScript ISO date domain.
fn timestamp_milliseconds(wire: &mut NativeWirePrimitives, value: &JsonValue) -> Option<i64> {
    let units = wire.js_string(value)?;
    let text = String::from_utf16(&units).ok()?;
    supported_date_parse_milliseconds(wire, &text)
}

/// convert one canonical calendar label to its Unix-relative civil-day index.
fn local_date_ordinal(wire: &NativeWirePrimitives, date: &str) -> Option<i64> {
    RevisionArchiveCanonicalCodec::canonical_utc_milliseconds(
        wire,
        &format!("{date}T00:00:00.000Z"),
    )
    .map(|milliseconds| milliseconds.div_euclid(86_400_000))
}

/// recognize the exact ten-unit ASCII date grammar used by the source expression.
fn matches_canonical_local_date(units: &[u16]) -> bool {
    units.len() == 10
        && units.get(4) == Some(&u16::from(b'-'))
        && units.get(7) == Some(&u16::from(b'-'))
        && units.iter().enumerate().all(|(index, unit)| {
            matches!(index, 4 | 7) || u8::try_from(*unit).is_ok_and(|byte| byte.is_ascii_digit())
        })
}

/// preserve UTF-16 relational ordering for the owner-admitted timestamp domain.
fn javascript_is_later(
    wire: &mut NativeWirePrimitives,
    next: &JsonValue,
    prior: &JsonValue,
) -> bool {
    wire.js_string(next)
        .zip(wire.js_string(prior))
        .is_some_and(|(next, prior)| next > prior)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// detect private material split across both UTF-8 and inspection chunk boundaries.
    #[test]
    fn private_body_inspection_retains_decoder_and_pattern_tails() {
        let owner = NativeRainAdjustmentVerificationValues::new().expect("native owner");
        let mut inspection = NativeRainPrivateBodyInspection::new(owner.private_material);

        assert!(!inspection.contains_private_material(b"public \xf0\x9f"));
        assert!(!inspection.contains_private_material(b"\x8c\xa7 api_"));
        assert!(inspection.contains_private_material(b"key value"));
    }

    /// preserve String coercion for the date regex and relational fallback.
    #[test]
    fn native_adjustment_calendar_helpers_keep_javascript_coercion() {
        let mut owner = NativeRainAdjustmentVerificationValues::new().expect("native owner");
        let date = JsonValue::Array(vec![JsonValue::String(
            "2026-10-01".encode_utf16().collect(),
        )]);

        assert!(owner.matches_canonical_local_date(&date));
        assert_eq!(
            owner.js_timestamp_milliseconds(&date),
            owner
                .wire
                .canonical_utc_milliseconds("2026-10-01T00:00:00.000Z")
        );
        assert_eq!(
            owner.js_timestamp_milliseconds(&JsonValue::String(
                "2026-11-01T01:30:00.123456-07:00".encode_utf16().collect(),
            )),
            Some(1_793_521_800_123)
        );
        assert!(owner.receipt_is_later(
            &JsonValue::Array(vec![JsonValue::String(
                "2026-10-02T00:00:00.000Z".encode_utf16().collect(),
            )]),
            &JsonValue::String("2026-10-01T00:00:00.000Z".encode_utf16().collect()),
        ));
    }
}
