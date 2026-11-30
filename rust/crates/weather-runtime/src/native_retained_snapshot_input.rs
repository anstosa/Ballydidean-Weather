//! Admit immutable retained model input without assigning a holdout or publishing a result.

use std::ffi::OsStr;
use std::io::{self, BufRead, BufReader, Read};
use std::path::{Path, PathBuf};

use weather_contracts::{
    ForecastAdjustmentCandidateV2, ForecastAdjustmentTrainingProvenance, JsonValue,
};
use weather_database::Sha256Digest;

use crate::forecast_training_package_row::parse_retained_training_row;
use crate::maintenance_canonical_json::text;
use crate::native_retained_holdout_ledger::DurableRetainedHoldout;
use crate::native_snapshot_files::{invalid, require_canonical_directory, with_snapshot_file};
use crate::snapshot_evaluation::{
    SnapshotEvaluationManifest, SnapshotMember, encode_snapshot_evaluation_report,
    snapshot_evaluation_manifest,
};
use crate::wind_maintenance_input::WindFitInputCalendar;
use crate::{
    AdjustmentEvaluationStreamingValues, ApiMaintenanceShadowEvidenceValues,
    MaintenanceCanonicalJson, NativeEvaluationStreamingCodec, NativeModelEvidenceValues,
    NativeWindMaintenanceFitCalendar, NativeWirePrimitives,
};

const DAY_MILLISECONDS: i64 = 86_400_000;
const EPOCH_LAST_DAY: i64 = 401;
const FINAL_TRAINING_LAST_DAY: u16 = 364;
const HOLDOUT_FIRST_DAY: u16 = 372;

/// The retained manifest can prove insufficiency without any row access.
pub enum RetainedSnapshotInput {
    ManifestInsufficient { canonical_report: Vec<u8> },
    Development(RetainedDevelopmentSnapshot),
}

/// An ingested immutable snapshot that can read only final-training members.
pub struct RetainedDevelopmentSnapshot {
    root: PathBuf,
    digest: Sha256Digest,
    calendar: NativeWindMaintenanceFitCalendar,
    manifest: Box<SnapshotEvaluationManifest>,
    trace: Vec<String>,
}

/// Receipt of the admitted training phase before fitting or holdout authorization.
pub struct RetainedDevelopmentInputReceipt {
    pub snapshot_manifest_sha256: Sha256Digest,
    pub training_start: String,
    pub training_end: String,
    pub row_count: u64,
    pub access_trace: Vec<String>,
    pub training_provenance: ForecastAdjustmentTrainingProvenance,
    pub(crate) holdout: RetainedHoldoutDesignationMetadata,
}

/// Value-free preregistration metadata without any ability to open holdout members.
pub(crate) struct RetainedHoldoutDesignationMetadata {
    pub(crate) start_local_date: String,
    pub(crate) end_local_date: String,
    pub(crate) first_declared_instant: Option<String>,
}

/// Admit control metadata under an exact durable evidence root without touching row files.
pub fn admit_retained_snapshot_input(
    evidence_root: &Path,
    snapshot: &Path,
) -> io::Result<RetainedSnapshotInput> {
    require_canonical_directory(evidence_root)?;
    require_canonical_directory(snapshot)?;
    // require a real descendant rather than the evidence root itself
    if snapshot == evidence_root || !snapshot.starts_with(evidence_root) {
        return Err(invalid());
    }
    let mut trace = Vec::new();
    let mut wire = NativeWirePrimitives::new();
    let bytes = read_traced_file(snapshot, "manifest.json", None, "control", &mut trace)?;
    let digest = wire.sha256(&bytes).ok_or_else(invalid)?;
    let expected = format!("{}  manifest.json\n", digest.as_str());
    let checksum = read_traced_file(snapshot, "manifest.sha256", None, "control", &mut trace)?;
    // bind exact canonical bytes to the content address before inspecting members
    if snapshot.file_name() != Some(OsStr::new(digest.as_str())) || checksum != expected.as_bytes()
    {
        return Err(invalid());
    }
    let calendar = NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?;
    let document = wire.parse_canonical_object(&bytes).ok_or_else(invalid)?;
    let manifest = snapshot_evaluation_manifest(&calendar, &document).ok_or_else(invalid)?;
    trace.extend([
        "manifest_schema_verified".to_owned(),
        "member_metadata_verified".to_owned(),
    ]);

    // emit the original report without probing any compressed member
    if !manifest.failed_gates.is_empty() {
        let canonical_report = encode_snapshot_evaluation_report(
            &NativeModelEvidenceValues::new(),
            &digest,
            manifest.failed_gates,
            trace,
        )
        .ok_or_else(invalid)?;
        return Ok(RetainedSnapshotInput::ManifestInsufficient { canonical_report });
    }
    Ok(RetainedSnapshotInput::Development(
        RetainedDevelopmentSnapshot {
            root: snapshot.to_owned(),
            digest,
            calendar,
            manifest: Box::new(manifest),
            trace,
        },
    ))
}

impl RetainedDevelopmentSnapshot {
    /// Consume this admission and stage normalized final-training rows in canonical member order.
    ///
    /// A visitor stages only provisional fit inputs: it must discard them on any read failure.
    /// Neither this operation nor its receipt authorizes a holdout read or publish.
    pub fn read_final_training(
        self,
        mut stage: impl FnMut(JsonValue) -> io::Result<()>,
    ) -> io::Result<RetainedDevelopmentInputReceipt> {
        let Self {
            root,
            digest,
            calendar,
            manifest,
            mut trace,
        } = self;
        let manifest = *manifest;
        let last_ordinal = calendar
            .wind_fit_date_ordinal(&manifest.last_date)
            .ok_or_else(invalid)?;
        let first_ordinal = last_ordinal
            .checked_sub(EPOCH_LAST_DAY)
            .ok_or_else(invalid)?;
        let first_midnight = first_ordinal
            .checked_mul(DAY_MILLISECONDS)
            .ok_or_else(invalid)?;
        let first_utc = calendar
            .wind_fit_utc_at(first_midnight)
            .ok_or_else(invalid)?;
        let training_start = first_utc.get(..10).ok_or_else(invalid)?.to_owned();
        let training_end = calendar
            .wind_fit_add_local_days(&training_start, FINAL_TRAINING_LAST_DAY)
            .ok_or_else(invalid)?;
        let holdout_start = calendar
            .wind_fit_add_local_days(&training_start, HOLDOUT_FIRST_DAY)
            .ok_or_else(invalid)?;
        // inspect dates and instant labels only; never map these members to a readable path
        let first_declared_instant = manifest
            .members
            .iter()
            .filter(|member| {
                (holdout_start.as_str()..=manifest.last_date.as_str())
                    .contains(&member.local_date.as_str())
            })
            .map(|member| &member.min_valid_at)
            .min()
            .cloned();
        let mut row_count = 0_u64;
        // authorize only the original D0 through D364 window before touching any path
        for member in manifest.members.into_iter().filter(|member| {
            (training_start.as_str()..=training_end.as_str()).contains(&member.local_date.as_str())
        }) {
            read_member(
                &root,
                &member,
                &calendar,
                "preholdout",
                &mut trace,
                &mut stage,
            )?;
            row_count = row_count
                .checked_add(member.row_count)
                .ok_or_else(invalid)?;
        }
        Ok(RetainedDevelopmentInputReceipt {
            snapshot_manifest_sha256: digest,
            training_start,
            training_end,
            row_count,
            access_trace: trace,
            training_provenance: manifest.training_provenance,
            holdout: RetainedHoldoutDesignationMetadata {
                start_local_date: holdout_start,
                end_local_date: manifest.last_date,
                first_declared_instant,
            },
        })
    }
    /// Bind the unopened confirmation partition to the same fitted manifest and fixed dates.
    pub(super) fn verify_holdout_binding(
        &self,
        evidence_root: &Path,
        candidate: &ForecastAdjustmentCandidateV2,
        preregistration: &JsonValue,
    ) -> io::Result<()> {
        let end = &self.manifest.last_date;
        let start_ordinal = self
            .calendar
            .wind_fit_date_ordinal(end)
            .and_then(|ordinal| ordinal.checked_sub(29))
            .and_then(|ordinal| ordinal.checked_mul(DAY_MILLISECONDS))
            .ok_or_else(invalid)?;
        let utc = self
            .calendar
            .wind_fit_utc_at(start_ordinal)
            .ok_or_else(invalid)?;
        let start = utc.get(..10).ok_or_else(invalid)?;
        let minimum = self
            .manifest
            .members
            .iter()
            .filter(|member| (start..=end.as_str()).contains(&member.local_date.as_str()))
            .map(|member| member.min_valid_at.as_str())
            .min()
            .ok_or_else(invalid)?;
        // accept no other data root, fit, date window, or holdout starting bound
        if !self.root.starts_with(evidence_root)
            || self.root == evidence_root
            || self.digest.as_str() != candidate.exportManifestSha256
            || self.manifest.training_provenance != candidate.trainingProvenance
            || text(preregistration, "holdoutStartLocalDate").as_deref() != Some(start)
            || text(preregistration, "holdoutEndLocalDate").as_deref() != Some(end)
            || text(preregistration, "holdoutStartInclusive").as_deref() != Some(minimum)
        {
            return Err(invalid());
        }
        Ok(())
    }

    /// Read only designated confirmation members after the exclusive ledger has synced.
    pub(super) fn read_burned_holdout(
        self,
        proof: &DurableRetainedHoldout,
        mut stage: impl FnMut(JsonValue) -> io::Result<()>,
    ) -> io::Result<Vec<String>> {
        let marker = proof.marker();
        let start = text(marker, "startLocalDate").ok_or_else(invalid)?;
        let end = text(marker, "endLocalDate").ok_or_else(invalid)?;
        // the token cannot authorize a second snapshot
        if text(marker, "snapshotManifestSha256").as_deref() != Some(self.digest.as_str()) {
            return Err(invalid());
        }
        let mut trace = self.trace;
        let hash = text(marker, "markerSha256").ok_or_else(invalid)?;
        trace.push("candidate_and_preregistration_verified".to_owned());
        trace.push(format!("holdout_marker_durable:{hash}"));
        // perform no open outside the exact audited local dates
        for member in
            self.manifest.members.iter().filter(|member| {
                (start.as_str()..=end.as_str()).contains(&member.local_date.as_str())
            })
        {
            read_member(
                &self.root,
                member,
                &self.calendar,
                "holdout",
                &mut trace,
                &mut stage,
            )?;
        }
        Ok(trace)
    }
}

/// Open and read one admitted regular file while recording the original custody trace.
fn read_traced_file(
    root: &Path,
    relative: &str,
    size: Option<u64>,
    phase: &str,
    trace: &mut Vec<String>,
) -> io::Result<Vec<u8>> {
    with_snapshot_file(root, Path::new(relative), size, |file| {
        trace.push(format!("fs_opened:{phase}:{relative}"));
        let before = file.metadata()?.len();
        let limit = before.checked_add(1).ok_or_else(invalid)?;
        let mut bytes = Vec::new();
        bytes
            .try_reserve_exact(usize::try_from(before).map_err(|_| invalid())?)
            .map_err(io::Error::other)?;
        file.take(limit).read_to_end(&mut bytes)?;
        // do not forward a partial or growing member
        if bytes.len() as u64 != before {
            return Err(invalid());
        }
        trace.push(format!("fs_read:{phase}:{relative}"));
        Ok(bytes)
    })
}

/// Bind the compressed member before exposing only its normalized phase rows.
fn read_member(
    root: &Path,
    member: &SnapshotMember,
    calendar: &NativeWindMaintenanceFitCalendar,
    phase: &str,
    trace: &mut Vec<String>,
    stage: &mut impl FnMut(JsonValue) -> io::Result<()>,
) -> io::Result<()> {
    let compressed = read_traced_file(
        root,
        &member.path,
        Some(member.compressed_bytes),
        phase,
        trace,
    )?;
    let mut wire = NativeWirePrimitives::new();
    // do not decompress a member whose compressed digest disagrees
    if wire.sha256(&compressed).as_ref() != Some(&member.sha256) {
        return Err(invalid());
    }
    trace.push(format!("{phase}_member_hash_verified:{}", member.path));
    let maximum = member.plaintext_bytes.checked_add(1).ok_or_else(invalid)?;
    let decoder = NativeEvaluationStreamingCodec.gunzip_stream(compressed.as_slice())?;
    let mut plaintext = BufReader::new(decoder.take(maximum));
    let mut line = Vec::new();
    let mut seen_bytes = 0_u64;
    let mut seen_rows = 0_u64;
    let values = NativeModelEvidenceValues::new();
    // normalize JSONL one row at a time rather than materializing the entire plaintext member
    loop {
        let amount = plaintext.read_until(b'\n', &mut line)?;
        // allow EOF only after an exact complete preceding line
        if amount == 0 {
            break;
        }
        seen_bytes = seen_bytes.checked_add(amount as u64).ok_or_else(invalid)?;
        // require the declared plaintext size and a complete final line
        if seen_bytes > member.plaintext_bytes || line.pop() != Some(b'\n') {
            return Err(invalid());
        }
        // the original parser skips empty lines but rejects malformed nonempty JSON
        if !line.is_empty() {
            seen_rows = seen_rows.checked_add(1).ok_or_else(invalid)?;
            let raw = values.decode_shadow_json(&line).ok_or_else(invalid)?;
            let row = parse_retained_training_row(&raw).ok_or_else(invalid)?;
            let local = calendar
                .wind_fit_local_features(&row.valid_at, row.valid_at_ms)
                .ok_or_else(invalid)?;
            // bind each admitted row back to its exact date, kind and station partition
            if seen_rows > member.row_count
                || local.local_date != member.local_date
                || row.kind != member.kind
                || !station_matches(&member.station_key, row.station_key.as_deref())
            {
                return Err(invalid());
            }
            stage(row.normalized)?;
        }
        line.clear();
    }
    // verify exact shard totals before marking the phase as parsed
    if seen_rows != member.row_count || seen_bytes != member.plaintext_bytes {
        return Err(invalid());
    }
    trace.push(format!("{phase}_member_parsed:{}", member.path));
    Ok(())
}

/// Compare a declared station partition to the row's closed station identity.
fn station_matches(partition: &Option<JsonValue>, station: Option<&str>) -> bool {
    match (partition, station) {
        (None, None) => true,
        (Some(JsonValue::String(partition)), Some(station)) => {
            partition.iter().copied().eq(station.encode_utf16())
        }
        _ => false,
    }
}
