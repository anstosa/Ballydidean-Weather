//! Durable retained holdout admission shared with the original on-disk ledger.

use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::unix::fs::{MetadataExt as _, OpenOptionsExt as _};
use std::path::Path;

use weather_contracts::{ForecastAdjustmentCandidateV2, JsonValue};

use crate::api_shadow_legacy_values::{
    canonical_clock, canonical_fields_equal, canonical_object_hash_matches, hash_field, text_equals,
};
use crate::maintenance_canonical_json::{exact_keys, field, text as field_text};
use crate::native_retained_development_fit::lineage;
use crate::native_snapshot_files::{invalid, require_canonical_directory};
use crate::wind_maintenance_candidate::{digest, metric_bands, seal_object, training_provenance};
use crate::wind_maintenance_input::WindFitInputCalendar;
use crate::wind_maintenance_material::{object, text};
use crate::{
    ApiMaintenanceShadowEvidenceValues, NativeModelEvidenceValues,
    NativeWindMaintenanceFitCalendar, WindMaintenanceLocalCalendar,
};

const GENESIS: &str = "0000000000000000000000000000000000000000000000000000000000000000";
const ACCESS: &str = "holdout_accessed/v1";
const PROMOTED: &str = "forecast-adjustment-evidence-promoted/v1";
const LEDGER: &str = "ledger.jsonl";
const LOCK: &str = "ledger.lock";
const MAX_LEDGER_BYTES: u64 = 64 * 1024 * 1024;

const MARKER_LINKS: [(&str, &str); 9] = [
    ("candidateArtifactSha256", "candidateArtifactSha256"),
    ("enabledMetricBandsSha256", "enabledMetricBandsSha256"),
    ("endExclusive", "holdoutEndExclusive"),
    ("endLocalDate", "holdoutEndLocalDate"),
    ("evaluationEpochId", "evaluationEpochId"),
    ("preregistrationSha256", "preregistrationSha256"),
    ("snapshotManifestSha256", "snapshotManifestSha256"),
    ("startInclusive", "holdoutStartInclusive"),
    ("startLocalDate", "holdoutStartLocalDate"),
];

const PREREG_KEYS: &[&str] = &[
    "algorithmImplementationSha256",
    "bootstrapContractVersion",
    "candidateArtifactSha256",
    "coefficientPayloadSha256",
    "contractVersion",
    "criticalSliceContractVersion",
    "developmentReportSha256",
    "enabledMetricBands",
    "enabledMetricBandsSha256",
    "evaluationEpochId",
    "holdoutEndExclusive",
    "holdoutEndLocalDate",
    "holdoutStartInclusive",
    "holdoutStartLocalDate",
    "preregistrationSha256",
    "snapshotManifestSha256",
    "trainingProvenance",
];
const MARKER_KEYS: &[&str] = &[
    "accessedAtUtc",
    "candidateArtifactSha256",
    "contractVersion",
    "enabledMetricBandsSha256",
    "endExclusive",
    "endLocalDate",
    "evaluationEpochId",
    "lineage",
    "lineageId",
    "markerSha256",
    "predecessorSha256",
    "preregistrationSha256",
    "siteKey",
    "snapshotManifestSha256",
    "startInclusive",
    "startLocalDate",
];
const PROMOTION_KEYS: &[&str] = &[
    "candidateArtifactSha256",
    "contractVersion",
    "developmentReportSha256",
    "evaluationReportSha256",
    "holdoutAccessMarkerSha256",
    "predecessorSha256",
    "preregistrationSha256",
    "qualificationReceiptSha256",
    "recordSha256",
    "snapshotManifestSha256",
];

/// Own the proof of a synced, read-back marker issued by the exclusive ledger owner.
pub(super) struct DurableRetainedHoldout(JsonValue);

impl DurableRetainedHoldout {
    /// Borrow the durable marker for provenance, not a replacement authorization.
    pub(super) const fn marker(&self) -> &JsonValue {
        &self.0
    }
}

/// Accept only a sealed preregistration for the exact unchanged candidate.
pub(super) fn validate_preregistration(
    values: &NativeModelEvidenceValues,
    calendar: &NativeWindMaintenanceFitCalendar,
    candidate: &ForecastAdjustmentCandidateV2,
    doc: &JsonValue,
) -> Option<()> {
    exact_keys(doc, PREREG_KEYS).then_some(())?;
    for (key, expected) in [
        ("bootstrapContractVersion", "moving-block-bootstrap/v1"),
        (
            "candidateArtifactSha256",
            &candidate.candidateArtifactSha256,
        ),
        (
            "coefficientPayloadSha256",
            &candidate.coefficientPayloadSha256,
        ),
        ("contractVersion", "forecast-adjustment-preregistration/v1"),
        (
            "criticalSliceContractVersion",
            "forecast-critical-slices/v1",
        ),
        (
            "developmentReportSha256",
            &candidate.developmentReportSha256,
        ),
        ("evaluationEpochId", &candidate.evaluationEpochId),
        ("snapshotManifestSha256", &candidate.exportManifestSha256),
    ] {
        text_equals(doc, key, expected).then_some(())?;
    }
    hash_field(doc, "algorithmImplementationSha256")?;
    let hash = hash_field(doc, "preregistrationSha256")?;
    canonical_object_hash_matches(values, doc, "preregistrationSha256", &hash)?;
    let bands = metric_bands(&candidate.enabledMetricBands);
    canonical_fields_equal(values, field(doc, "enabledMetricBands")?, &bands)?;
    let bands_hash = digest(values, &bands).ok()?;
    text_equals(doc, "enabledMetricBandsSha256", bands_hash.as_str()).then_some(())?;
    canonical_fields_equal(
        values,
        field(doc, "trainingProvenance")?,
        &training_provenance(&candidate.trainingProvenance),
    )?;
    validate_interval(
        calendar,
        &field_text(doc, "holdoutStartLocalDate")?,
        &field_text(doc, "holdoutEndLocalDate")?,
        &field_text(doc, "holdoutStartInclusive")?,
        &field_text(doc, "holdoutEndExclusive")?,
    )
}

/// Append before authorizing any member read; an existing lock always refuses new work.
pub(super) fn burn_retained_holdout(
    root: &Path,
    candidate: &ForecastAdjustmentCandidateV2,
    preregistration: &JsonValue,
    accessed_at: &str,
) -> io::Result<DurableRetainedHoldout> {
    require_canonical_directory(root)?;
    let calendar = NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?;
    let values = NativeModelEvidenceValues::new();
    validate_preregistration(&values, &calendar, candidate, preregistration).ok_or_else(invalid)?;
    let binding = LedgerBinding {
        values,
        calendar,
        lineage: lineage(candidate),
    };
    let mut marker = object([
        ("accessedAtUtc", text(accessed_at)),
        ("contractVersion", text(ACCESS)),
        ("lineage", binding.lineage.clone()),
        (
            "lineageId",
            text(
                digest(&values, &binding.lineage)
                    .map_err(|_| invalid())?
                    .as_str(),
            ),
        ),
        ("siteKey", text("ballydidean")),
    ]);
    let JsonValue::Object(fields) = &mut marker else {
        return Err(invalid());
    };
    // copy only original preregistration fields into the marker
    for (marker_key, prereg_key) in MARKER_LINKS {
        fields.push((
            marker_key.encode_utf16().collect(),
            field(preregistration, prereg_key)
                .ok_or_else(invalid)?
                .clone(),
        ));
    }
    canonical_clock(&values, &marker, "accessedAtUtc").ok_or_else(invalid)?;
    let start = field_text(&marker, "startLocalDate").ok_or_else(invalid)?;
    let marker = append_ledger_record(root, &binding, true, None, |tail| {
        // a valid existing marker for the frozen lineage burns every earlier date too
        if tail.last_end.is_some_and(|end| start <= end) {
            return Err(io::Error::new(
                io::ErrorKind::AlreadyExists,
                "retained holdout interval was already burned",
            ));
        }
        let hash = chain_record(&values, &mut marker, &tail.hash, "markerSha256")?;
        binding.verify_marker(&marker).ok_or_else(invalid)?;
        Ok((marker, hash))
    })?;
    Ok(DurableRetainedHoldout(marker))
}

/// Commit the complete lifecycle only after its required holdout is found in the audited ledger.
pub(super) fn record_retained_promotion(
    root: &Path,
    candidate: &ForecastAdjustmentCandidateV2,
    hashes: [(&str, &str); 7],
) -> io::Result<()> {
    let binding = LedgerBinding {
        values: NativeModelEvidenceValues::new(),
        calendar: NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?,
        lineage: lineage(candidate),
    };
    let required_marker = hashes
        .iter()
        .find_map(|&(key, value)| (key == "holdoutAccessMarkerSha256").then_some(value))
        .ok_or_else(invalid)?;
    let fields = hashes
        .into_iter()
        .chain([("contractVersion", PROMOTED)])
        .map(|(key, value)| (key.encode_utf16().collect(), text(value)))
        .collect();
    let mut record = JsonValue::Object(fields);
    append_ledger_record(root, &binding, false, Some(required_marker), |tail| {
        let hash = chain_record(&binding.values, &mut record, &tail.hash, "recordSha256")?;
        binding.verify_promotion(&record).ok_or_else(invalid)?;
        Ok((record, hash))
    })?;
    Ok(())
}

/// Read the marker or completed lifecycle without acquiring a mutation lock.
pub(super) fn verify_retained_ledger_record(
    root: &Path,
    candidate: &ForecastAdjustmentCandidateV2,
    hashes: &[(&str, &str); 7],
    require_promotion: bool,
) -> io::Result<()> {
    require_canonical_directory(root)?;
    let binding = LedgerBinding {
        values: NativeModelEvidenceValues::new(),
        calendar: NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?,
        lineage: lineage(candidate),
    };
    let required_marker = hashes
        .iter()
        .find_map(|&(key, value)| (key == "holdoutAccessMarkerSha256").then_some(value))
        .ok_or_else(invalid)?;
    let tail = binding.read_tail(
        &root.join(LEDGER),
        false,
        Some(required_marker),
        require_promotion.then_some(hashes),
    )?;
    (tail.marker_found && (!require_promotion || tail.promotion_found))
        .then_some(())
        .ok_or_else(invalid)
}

/// Bind a standalone marker back to the seal and values of its preregistration.
pub(super) fn verify_retained_marker_link(
    candidate: &ForecastAdjustmentCandidateV2,
    marker: &JsonValue,
    preregistration: &JsonValue,
) -> io::Result<()> {
    let binding = LedgerBinding {
        values: NativeModelEvidenceValues::new(),
        calendar: NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?,
        lineage: lineage(candidate),
    };
    validate_preregistration(
        &binding.values,
        &binding.calendar,
        candidate,
        preregistration,
    )
    .ok_or_else(invalid)?;
    binding.verify_marker(marker).ok_or_else(invalid)?;
    // ensure each immutable edge and interval field came from exactly this preregistration
    MARKER_LINKS
        .into_iter()
        .all(|(left, right)| field(marker, left) == field(preregistration, right))
        .then_some(())
        .ok_or_else(invalid)
}

/// Bind a record to its predecessor before adding its own immutable digest.
fn chain_record(
    values: &NativeModelEvidenceValues,
    record: &mut JsonValue,
    predecessor: &str,
    hash_field: &str,
) -> io::Result<String> {
    let JsonValue::Object(fields) = record else {
        return Err(invalid());
    };
    fields.push((
        "predecessorSha256".encode_utf16().collect(),
        text(predecessor),
    ));
    seal_object(values, record, hash_field).map_err(|_| invalid())
}

/// Share the original exclusive, synced append and read-back between both ledger record types.
fn append_ledger_record(
    root: &Path,
    binding: &LedgerBinding,
    allow_absent: bool,
    required_marker: Option<&str>,
    prepare: impl FnOnce(LedgerTail) -> io::Result<(JsonValue, String)>,
) -> io::Result<JsonValue> {
    require_canonical_directory(root)?;
    let directory = File::open(root)?;
    let values = &binding.values;
    let lock_path = root.join(LOCK);
    let mut nonce = [0_u8; 16];
    getrandom::fill(&mut nonce).map_err(io::Error::other)?;
    let owner = object([
        (
            "nonce",
            text(&format!("{:032x}", u128::from_be_bytes(nonce))),
        ),
        ("pid", JsonValue::Number(f64::from(std::process::id()))),
    ]);
    let owner = values
        .encode_shadow_sorted_json(&owner)
        .ok_or_else(invalid)?;
    let mut lock = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&lock_path)?;
    let result = (|| {
        lock.write_all(&owner)?;
        lock.sync_all()?;
        directory.sync_all()?;
        let path = root.join(LEDGER);
        let tail = binding.read_tail(&path, allow_absent, required_marker, None)?;
        // a promotion cannot invent a predecessor holdout marker
        if required_marker.is_some() && !tail.marker_found {
            return Err(invalid());
        }
        let expected = (tail.bytes, tail.identity);
        let (record, hash) = prepare(tail)?;
        let bytes = values
            .encode_shadow_sorted_json(&record)
            .ok_or_else(invalid)?;
        let mut ledger = OpenOptions::new()
            .append(true)
            .create_new(expected.1.is_none())
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(&path)?;
        // avoid appending if the locked predecessor file changed
        let opened = ledger.metadata()?;
        if !opened.is_file()
            || opened.len() != expected.0
            || expected
                .1
                .is_some_and(|(dev, ino)| dev != opened.dev() || ino != opened.ino())
        {
            return Err(invalid());
        }
        ledger.write_all(&bytes)?;
        ledger.sync_all()?;
        directory.sync_all()?;
        // bind the reread chain to this exact synced append before authorizing a member
        if binding.read_tail(&path, false, None, None)?.hash != hash {
            return Err(invalid());
        }
        Ok(record)
    })();
    let owned = lock.metadata()?;
    let current = fs::symlink_metadata(&lock_path)?;
    // remove only this invocation's unchanged exclusive owner record
    if !current.is_file() || current.dev() != owned.dev() || current.ino() != owned.ino() {
        return Err(invalid());
    }
    drop(lock);
    fs::remove_file(&lock_path)?;
    directory.sync_all()?;
    // match the original check that the lock is released before confirmation opens
    match fs::symlink_metadata(lock_path) {
        Err(error) if error.kind() == io::ErrorKind::NotFound => result,
        _ => Err(invalid()),
    }
}

struct LedgerBinding {
    values: NativeModelEvidenceValues,
    calendar: NativeWindMaintenanceFitCalendar,
    lineage: JsonValue,
}

struct LedgerTail {
    hash: String,
    last_end: Option<String>,
    bytes: u64,
    identity: Option<(u64, u64)>,
    marker_found: bool,
    promotion_found: bool,
}

impl LedgerBinding {
    /// Read and verify all historical transaction boundaries before accepting the tail.
    fn read_tail(
        &self,
        path: &Path,
        allow_absent: bool,
        required_marker: Option<&str>,
        promotion: Option<&[(&str, &str); 7]>,
    ) -> io::Result<LedgerTail> {
        let mut tail = LedgerTail {
            hash: GENESIS.to_owned(),
            last_end: None,
            bytes: 0,
            identity: None,
            marker_found: false,
            promotion_found: false,
        };
        let file = match OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(path)
        {
            Ok(file) => file,
            Err(error) if allow_absent && error.kind() == io::ErrorKind::NotFound => {
                return Ok(tail);
            }
            Err(error) => return Err(error),
        };
        let metadata = file.metadata()?;
        // enforce a complete bounded regular ledger and keep its append identity
        if !metadata.is_file() || metadata.len() > MAX_LEDGER_BYTES {
            return Err(invalid());
        }
        tail.bytes = metadata.len();
        tail.identity = Some((metadata.dev(), metadata.ino()));
        let mut bytes = Vec::new();
        file.take(tail.bytes + 1).read_to_end(&mut bytes)?;
        // reject a short read, growth, or a partial final append
        if bytes.len() as u64 != tail.bytes || (!bytes.is_empty() && !bytes.ends_with(b"\n")) {
            return Err(invalid());
        }
        for line in bytes
            .split(|byte| *byte == b'\n')
            .filter(|line| !line.is_empty())
        {
            let record = self.values.decode_shadow_json(line).ok_or_else(invalid)?;
            // detect any removed or reordered predecessor
            if !text_equals(&record, "predecessorSha256", &tail.hash) {
                return Err(invalid());
            }
            tail.hash = match field_text(&record, "contractVersion").as_deref() {
                Some(ACCESS) => {
                    let hash = self.verify_marker(&record).ok_or_else(invalid)?;
                    tail.marker_found |= required_marker == Some(hash.as_str());
                    let end = field_text(&record, "endLocalDate").ok_or_else(invalid)?;
                    // track the greatest past end for the one valid frozen observation scope
                    if tail
                        .last_end
                        .as_ref()
                        .is_none_or(|previous| end > *previous)
                    {
                        tail.last_end = Some(end);
                    }
                    hash
                }
                Some(PROMOTED) => {
                    let hash = self.verify_promotion(&record).ok_or_else(invalid)?;
                    tail.promotion_found |= promotion.is_some_and(|expected| {
                        expected
                            .iter()
                            .all(|(key, value)| text_equals(&record, key, value))
                    });
                    hash
                }
                _ => return Err(invalid()),
            };
        }
        Ok(tail)
    }

    /// Check an original access marker against the frozen candidate lineage.
    fn verify_marker(&self, doc: &JsonValue) -> Option<String> {
        exact_keys(doc, MARKER_KEYS).then_some(())?;
        text_equals(doc, "contractVersion", ACCESS).then_some(())?;
        text_equals(doc, "siteKey", "ballydidean").then_some(())?;
        canonical_clock(&self.values, doc, "accessedAtUtc")?;
        for key in [
            "candidateArtifactSha256",
            "enabledMetricBandsSha256",
            "predecessorSha256",
            "preregistrationSha256",
            "snapshotManifestSha256",
        ] {
            hash_field(doc, key)?;
        }
        let lineage = field(doc, "lineage")?;
        canonical_fields_equal(&self.values, lineage, &self.lineage)?;
        let lineage_id = digest(&self.values, lineage).ok()?;
        text_equals(doc, "lineageId", lineage_id.as_str()).then_some(())?;
        validate_interval(
            &self.calendar,
            &field_text(doc, "startLocalDate")?,
            &field_text(doc, "endLocalDate")?,
            &field_text(doc, "startInclusive")?,
            &field_text(doc, "endExclusive")?,
        )?;
        let hash = hash_field(doc, "markerSha256")?;
        canonical_object_hash_matches(&self.values, doc, "markerSha256", &hash)?;
        Some(hash)
    }

    /// Keep predecessor compatibility with an already promoted Node ledger record.
    fn verify_promotion(&self, doc: &JsonValue) -> Option<String> {
        exact_keys(doc, PROMOTION_KEYS).then_some(())?;
        for key in PROMOTION_KEYS
            .iter()
            .filter(|key| **key != "contractVersion")
        {
            hash_field(doc, key)?;
        }
        let hash = hash_field(doc, "recordSha256")?;
        canonical_object_hash_matches(&self.values, doc, "recordSha256", &hash)?;
        Some(hash)
    }
}

/// Require the same 30 date labels and exact Los Angeles boundary instants.
fn validate_interval(
    calendar: &NativeWindMaintenanceFitCalendar,
    start: &str,
    end: &str,
    start_utc: &str,
    end_utc: &str,
) -> Option<()> {
    (calendar.wind_fit_add_local_days(start, 29)?.as_str() == end).then_some(())?;
    let lower =
        calendar.wind_fit_utc_at(calendar.wind_local_midnight_milliseconds(start, false)?)?;
    let upper = calendar.wind_fit_utc_at(calendar.wind_local_midnight_milliseconds(end, true)?)?;
    (lower == start_utc && upper == end_utc).then_some(())
}
