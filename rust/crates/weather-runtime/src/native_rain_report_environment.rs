//! Concrete native owners for the offline rain performance report.

use std::{
    fmt,
    io::{self, Read},
    path::PathBuf,
    process::{Child, Command, ExitStatus, Stdio},
    sync::mpsc::{self, RecvTimeoutError, Sender},
    thread,
    time::{Duration, Instant},
};

use weather_contracts::{
    ForecastAdjustmentCoefficientDaypartEnum, ForecastAdjustmentCoefficientSeasonEnum, JsonValue,
    Nullable,
};
use weather_database::Sha256Digest;
use weather_edge::{
    ArchiveWirePrimitives, RevisionArchiveCanonicalClock, RevisionArchiveCanonicalCodec,
};
use weather_worker::{
    AdmittedRainEdgeEvidence, ForecastAdjustmentRainDiagnosticCalendar,
    ForecastAdjustmentScorecardCalendar, RainPerformanceCalendarLabels, RainPerformanceDaypart,
    RainPerformanceReportCalendar, RainPerformanceSeason, TaskFailure, TempestObservationEnvelope,
};

use crate::native_performance_timestamps::supported_date_parse_milliseconds;
use crate::{
    MaintenanceCanonicalJson, NativeEvaluationStreamingCodec, NativePredecessorModelCalendar,
    NativeProcessClock, NativeRainCaptureValues, NativeWirePrimitives,
    RainArchiveEvidenceIdentityValues, RainArchivePerformanceOwners,
    RainArchiveTargetIdentityValues, RainArchiveTargetPreimage, RainPerformanceCliEnvironment,
    RainPerformancePackageCompositionValues, WorkerRainAdjustmentCaptureValues,
    WorkerRainForecastPayload, WorkerRainGaugeReplayValues,
};

const MAXIMUM_GIT_OUTPUT_BYTES: usize = 1_024;
const GIT_COMMAND_TIMEOUT: Duration = Duration::from_secs(5);
const COMMAND_POLL_INTERVAL: Duration = Duration::from_millis(10);

/// Native construction and repository-revision failures for the offline rain report.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NativeRainReportEnvironmentError {
    Calendar,
    Clock,
    RepositoryHead,
}

impl fmt::Display for NativeRainReportEnvironmentError {
    /// Preserve bounded diagnostics without exposing command output.
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        // select one closed failure
        formatter.write_str(match self {
            Self::Calendar => "native rain report calendar is unavailable",
            Self::Clock => "native rain report clock is unavailable",
            Self::RepositoryHead => "repository HEAD lookup failed",
        })
    }
}

impl std::error::Error for NativeRainReportEnvironmentError {}

/// Real native calendar, codec, replay, clock, and repository owners for `rain-evaluate`.
#[derive(Debug)]
pub struct NativeRainReportEnvironment {
    calendar: NativePredecessorModelCalendar,
    capture: NativeRainCaptureValues,
    clock: NativeProcessClock,
    repository_root: PathBuf,
    wire: NativeWirePrimitives,
}

impl NativeRainReportEnvironment {
    /// Verify the embedded predecessor calendar and adopt the resolved source checkout.
    pub fn new(repository_root: PathBuf) -> Result<Self, NativeRainReportEnvironmentError> {
        let calendar = NativePredecessorModelCalendar::new()
            .ok_or(NativeRainReportEnvironmentError::Calendar)?;
        Ok(Self {
            calendar,
            capture: NativeRainCaptureValues,
            clock: NativeProcessClock,
            repository_root,
            wire: NativeWirePrimitives,
        })
    }

    /// Encode and hash one exact canonical identity preimage.
    fn canonical_identity(&mut self, value: &JsonValue) -> Option<String> {
        let bytes = MaintenanceCanonicalJson::encode_canonical_json(&mut self.wire, value)?;
        MaintenanceCanonicalJson::sha256(&mut self.wire, &bytes)
            .map(|digest| digest.as_str().to_owned())
    }

    /// Normalize one supported JavaScript date spelling before calendar projection.
    fn calendar_features(&self, value: &str) -> Option<crate::NativePredecessorCalendarFeatures> {
        let epoch_milliseconds = supported_date_parse_milliseconds(&self.wire, value)?;
        let canonical = self.wire.format_utc_milliseconds(epoch_milliseconds)?;
        self.calendar.features(&canonical).ok()
    }

    /// Hash one edge identity context with the optional retained-model binding.
    fn edge_identity(
        &mut self,
        edge: &AdmittedRainEdgeEvidence,
        model_sha256: Option<&str>,
    ) -> Option<String> {
        // require the projected identity object
        let JsonValue::Object(fields) = &edge.identity_context else {
            return None;
        };
        let mut fields = fields.clone();
        // add only the model binding used by native replay evidence
        if let Some(model_sha256) = model_sha256 {
            fields.push((
                "modelSha256".encode_utf16().collect(),
                json_string(model_sha256),
            ));
        }
        self.canonical_identity(&JsonValue::Object(fields))
    }
}

impl MaintenanceCanonicalJson for NativeRainReportEnvironment {
    /// Delegate exact canonical-object admission to the shared native wire owner.
    fn parse_canonical_object(&mut self, bytes: &[u8]) -> Option<JsonValue> {
        MaintenanceCanonicalJson::parse_canonical_object(&mut self.wire, bytes)
    }

    /// Delegate recursively sorted LF-terminated JSON to the shared native wire owner.
    fn encode_canonical_json(&mut self, value: &JsonValue) -> Option<Vec<u8>> {
        MaintenanceCanonicalJson::encode_canonical_json(&mut self.wire, value)
    }

    /// Delegate exact SHA-256 bytes to the shared native wire owner.
    fn sha256(&mut self, bytes: &[u8]) -> Option<Sha256Digest> {
        MaintenanceCanonicalJson::sha256(&mut self.wire, bytes)
    }
}

impl RainPerformancePackageCompositionValues for NativeRainReportEnvironment {
    /// Resolve package rows through the pinned Los Angeles calendar authority.
    fn rain_package_local_date(&mut self, record_valid_at: &str) -> Option<String> {
        self.calendar_features(record_valid_at)
            .map(|features| features.local_date)
    }
}

impl WorkerRainGaugeReplayValues for NativeRainReportEnvironment {
    /// Decode retained Tempest bodies through the genuine native capture owner.
    fn decode_tempest(&mut self, bytes: &[u8]) -> Result<TempestObservationEnvelope, TaskFailure> {
        self.capture.decode_tempest(bytes)
    }

    /// Parse replay instants through the genuine native capture owner.
    fn parse_utc_milliseconds(&mut self, value: &str) -> Result<i64, TaskFailure> {
        self.capture.parse_utc_milliseconds(value)
    }

    /// Format replay instants through the genuine native capture owner.
    fn format_utc_milliseconds(&mut self, epoch_ms: i64) -> Result<String, TaskFailure> {
        self.capture.format_utc_milliseconds(epoch_ms)
    }
}

impl WorkerRainAdjustmentCaptureValues for NativeRainReportEnvironment {
    /// Decode retained Open-Meteo bodies through the genuine native capture owner.
    fn decode_forecast(&mut self, body: &[u8]) -> Result<WorkerRainForecastPayload, TaskFailure> {
        self.capture.decode_forecast(body)
    }

    /// Format the exact provider hour through the genuine native capture owner.
    fn format_open_meteo_hour(&mut self, epoch_ms: i64) -> Result<String, TaskFailure> {
        self.capture.format_open_meteo_hour(epoch_ms)
    }
}

impl RainArchiveTargetIdentityValues for NativeRainReportEnvironment {
    /// Encode and hash the original sorted fixed-gauge target preimage.
    fn rain_target_identity_sha256(
        &mut self,
        preimage: &RainArchiveTargetPreimage,
    ) -> Option<String> {
        let rows = preimage
            .rows
            .iter()
            .map(|row| {
                JsonValue::Object(vec![
                    (
                        "precipitationMm".encode_utf16().collect(),
                        nullable_number(&row.precipitation_mm),
                    ),
                    (
                        "receivedAt".encode_utf16().collect(),
                        json_string(&row.received_at),
                    ),
                    (
                        "stationId".encode_utf16().collect(),
                        JsonValue::Number(row.station_id as f64),
                    ),
                ])
            })
            .collect();
        self.canonical_identity(&JsonValue::Object(vec![
            ("rows".encode_utf16().collect(), JsonValue::Array(rows)),
            (
                "validAt".encode_utf16().collect(),
                json_string(&preimage.valid_at),
            ),
        ]))
    }
}

impl RainArchiveEvidenceIdentityValues for NativeRainReportEnvironment {
    /// Resolve the source instant through the pinned Los Angeles calendar authority.
    fn archive_local_date(&mut self, valid_at: &str) -> Option<String> {
        self.calendar_features(valid_at)
            .map(|features| features.local_date)
    }

    /// Validate one supported receipt instant while preserving its original spelling.
    fn archive_receipt_clock(&mut self, value: &str) -> Option<String> {
        supported_date_parse_milliseconds(&self.wire, value).map(|_| value.to_owned())
    }

    /// Hash the exact edge context plus the deterministic retained-model identity.
    fn archive_edge_row_identity(
        &mut self,
        edge: &AdmittedRainEdgeEvidence,
        model_sha256: &str,
    ) -> Option<String> {
        self.edge_identity(edge, Some(model_sha256))
    }

    /// Hash the original model-free Best Match edge context.
    fn archive_best_match_edge_row_identity(
        &mut self,
        edge: &AdmittedRainEdgeEvidence,
    ) -> Option<String> {
        self.edge_identity(edge, None)
    }
}

impl ForecastAdjustmentScorecardCalendar for NativeRainReportEnvironment {
    /// Admit only the canonical UTC spelling required by scorecard chronology.
    fn canonical_utc_epoch_milliseconds(&mut self, value: &str) -> Option<i64> {
        self.wire.canonical_utc_milliseconds(value)
    }

    /// Resolve the matching epoch through the pinned Los Angeles calendar authority.
    fn los_angeles_local_date(&mut self, value: &str, epoch_milliseconds: i64) -> Option<String> {
        let features = self.calendar_features(value)?;
        (features.epoch_milliseconds == epoch_milliseconds).then_some(features.local_date)
    }
}

impl ForecastAdjustmentRainDiagnosticCalendar for NativeRainReportEnvironment {
    /// Resolve the original northern meteorological season for one source instant.
    fn los_angeles_is_winter(&mut self, valid_at: &str) -> Option<bool> {
        self.calendar_features(valid_at)
            .map(|features| features.season == ForecastAdjustmentCoefficientSeasonEnum::Winter)
    }
}

impl RainPerformanceReportCalendar for NativeRainReportEnvironment {
    /// Map generated predecessor calendar fields into the closed report labels.
    fn los_angeles_report_labels(
        &mut self,
        valid_at: &str,
    ) -> Option<RainPerformanceCalendarLabels> {
        let features = self.calendar_features(valid_at)?;
        Some(RainPerformanceCalendarLabels {
            daypart: report_daypart(features.daypart),
            month: features.month,
            season: report_season(features.season),
        })
    }
}

impl RainArchivePerformanceOwners for NativeRainReportEnvironment {
    /// Inflate exact verified gzip bytes under the original output ceiling.
    fn gunzip_bounded(
        &mut self,
        compressed: &[u8],
        maximum_output_bytes: usize,
    ) -> Result<Vec<u8>, TaskFailure> {
        NativeEvaluationStreamingCodec
            .gunzip_bounded(compressed, maximum_output_bytes)
            .ok_or_else(|| task_failure("rain archive body decompression differs"))
    }

    /// Hash the exact decompressed provider body with the shared native digest owner.
    fn body_sha256(&mut self, body: &[u8]) -> Result<String, TaskFailure> {
        MaintenanceCanonicalJson::sha256(&mut self.wire, body)
            .map(|digest| digest.as_str().to_owned())
            .ok_or_else(|| task_failure("rain archive body hash differs"))
    }
}

impl RainPerformanceCliEnvironment for NativeRainReportEnvironment {
    type Error = NativeRainReportEnvironmentError;

    /// Sample and format one real process instant or return a closed clock failure.
    fn capture_generated_at(&mut self) -> Result<String, Self::Error> {
        self.clock
            .canonical_now()
            .ok_or(NativeRainReportEnvironmentError::Clock)
    }

    /// Resolve checkout HEAD through a deadline-bound, concurrently drained Git command.
    fn repository_head(&mut self) -> Result<String, Self::Error> {
        let mut command = Command::new("git");
        command
            .args(["rev-parse", "HEAD"])
            .current_dir(&self.repository_root);
        let output =
            run_bounded_command(&mut command, MAXIMUM_GIT_OUTPUT_BYTES, GIT_COMMAND_TIMEOUT)
                .map_err(|_| NativeRainReportEnvironmentError::RepositoryHead)?;
        // reject failures or output beyond the predecessor's one-kibibyte command bound
        if !output.status.success()
            || output.stdout.len() > MAXIMUM_GIT_OUTPUT_BYTES
            || output.stderr.len() > MAXIMUM_GIT_OUTPUT_BYTES
        {
            return Err(NativeRainReportEnvironmentError::RepositoryHead);
        }
        let revision = String::from_utf8(output.stdout)
            .map_err(|_| NativeRainReportEnvironmentError::RepositoryHead)?;
        Ok(revision.trim().to_owned())
    }
}

/// Complete bounded output retained from one local subprocess.
#[derive(Debug)]
struct BoundedCommandOutput {
    status: ExitStatus,
    stdout: Vec<u8>,
    stderr: Vec<u8>,
}

/// Closed failures from the bounded subprocess boundary.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum BoundedCommandError {
    Deadline,
    OutputLimit,
    Process,
    Read,
}

/// Identify one captured subprocess stream without retaining its text in diagnostics.
#[derive(Clone, Copy, Debug)]
enum BoundedStream {
    Stdout,
    Stderr,
}

/// One terminal result from a detached bounded stream reader.
#[derive(Debug)]
enum BoundedRead {
    Complete(Vec<u8>),
    Failed,
    Overflow,
}

/// Run one subprocess with concurrent bounded reads and a hard completion deadline.
fn run_bounded_command(
    command: &mut Command,
    maximum_output_bytes: usize,
    timeout: Duration,
) -> Result<BoundedCommandOutput, BoundedCommandError> {
    let deadline = Instant::now()
        .checked_add(timeout)
        .ok_or(BoundedCommandError::Deadline)?;
    command.stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut child = command.spawn().map_err(|_| BoundedCommandError::Process)?;
    // take both configured pipes before starting independent readers
    let Some(stdout) = child.stdout.take() else {
        terminate_and_reap(&mut child);
        return Err(BoundedCommandError::Process);
    };
    let Some(stderr) = child.stderr.take() else {
        terminate_and_reap(&mut child);
        return Err(BoundedCommandError::Process);
    };
    let (sender, receiver) = mpsc::channel();
    // start stdout collection before the child can fill its pipe
    if spawn_bounded_reader(
        "rain-report-stdout",
        stdout,
        maximum_output_bytes,
        BoundedStream::Stdout,
        sender.clone(),
    )
    .is_err()
    {
        terminate_and_reap(&mut child);
        return Err(BoundedCommandError::Process);
    }
    // drain stderr independently so neither stream can deadlock the other
    if spawn_bounded_reader(
        "rain-report-stderr",
        stderr,
        maximum_output_bytes,
        BoundedStream::Stderr,
        sender.clone(),
    )
    .is_err()
    {
        terminate_and_reap(&mut child);
        return Err(BoundedCommandError::Process);
    }
    drop(sender);

    let mut status = None;
    let mut stdout = None;
    let mut stderr = None;
    // poll process and stream completion without ever joining descendant-held readers
    loop {
        let now = Instant::now();
        // enforce the wall-clock bound before another receive wait
        if now >= deadline {
            terminate_and_reap(&mut child);
            return Err(BoundedCommandError::Deadline);
        }
        let wait = deadline
            .saturating_duration_since(now)
            .min(COMMAND_POLL_INTERVAL);
        match receiver.recv_timeout(wait) {
            Ok((stream, BoundedRead::Complete(bytes))) => {
                // retain each stream under its independent bound
                match stream {
                    BoundedStream::Stdout => stdout = Some(bytes),
                    BoundedStream::Stderr => stderr = Some(bytes),
                }
            }
            Ok((_, BoundedRead::Overflow)) => {
                terminate_and_reap(&mut child);
                return Err(BoundedCommandError::OutputLimit);
            }
            Ok((_, BoundedRead::Failed)) => {
                terminate_and_reap(&mut child);
                return Err(BoundedCommandError::Read);
            }
            Err(RecvTimeoutError::Timeout) => {}
            Err(RecvTimeoutError::Disconnected) => {
                // disconnected readers without both results cannot prove bounded output
                if stdout.is_none() || stderr.is_none() {
                    terminate_and_reap(&mut child);
                    return Err(BoundedCommandError::Read);
                }
                thread::sleep(wait);
            }
        }
        // reap the direct child as soon as it reaches a terminal state
        if status.is_none() {
            status = match child.try_wait() {
                Ok(status) => status,
                Err(_) => {
                    terminate_and_reap(&mut child);
                    return Err(BoundedCommandError::Process);
                }
            };
        }
        // return only after process and both stream outcomes are known
        if let (Some(status), Some(stdout), Some(stderr)) =
            (status.as_ref(), stdout.as_mut(), stderr.as_mut())
        {
            return Ok(BoundedCommandOutput {
                status: *status,
                stdout: std::mem::take(stdout),
                stderr: std::mem::take(stderr),
            });
        }
    }
}

/// Spawn one detached reader whose retained allocation never exceeds the caller bound.
fn spawn_bounded_reader(
    name: &'static str,
    reader: impl Read + Send + 'static,
    maximum_output_bytes: usize,
    stream: BoundedStream,
    sender: Sender<(BoundedStream, BoundedRead)>,
) -> io::Result<()> {
    thread::Builder::new()
        .name(name.to_owned())
        .spawn(move || {
            let result = read_bounded(reader, maximum_output_bytes);
            let _ = sender.send((stream, result));
        })
        .map(|_| ())
}

/// Read one stream to EOF while refusing to retain bytes beyond its exact bound.
fn read_bounded(mut reader: impl Read, maximum_output_bytes: usize) -> BoundedRead {
    let mut output = Vec::with_capacity(maximum_output_bytes.min(8_192));
    let mut buffer = [0_u8; 8_192];
    // drain until EOF or the first bounded read failure
    loop {
        match reader.read(&mut buffer) {
            Ok(0) => return BoundedRead::Complete(output),
            Ok(read) => {
                // stop before retaining bytes beyond the caller's limit
                if read > maximum_output_bytes.saturating_sub(output.len()) {
                    return BoundedRead::Overflow;
                }
                output.extend_from_slice(&buffer[..read]);
            }
            Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
            Err(_) => return BoundedRead::Failed,
        }
    }
}

/// Kill and reap the direct subprocess without waiting on detached pipe readers.
fn terminate_and_reap(child: &mut Child) {
    let _ = child.kill();
    let _ = child.wait();
}

/// Build one UTF-16 JSON string without normalizing source text.
fn json_string(value: &str) -> JsonValue {
    JsonValue::String(value.encode_utf16().collect())
}

/// Preserve one nullable finite rain amount in the canonical target preimage.
fn nullable_number(value: &Nullable<f64>) -> JsonValue {
    // preserve semantic null
    match value {
        Nullable::Null => JsonValue::Null,
        Nullable::Value(value) => JsonValue::Number(*value),
    }
}

/// Map the generated predecessor daypart into the report's closed label set.
fn report_daypart(value: ForecastAdjustmentCoefficientDaypartEnum) -> RainPerformanceDaypart {
    // preserve the closed label mapping
    match value {
        ForecastAdjustmentCoefficientDaypartEnum::Afternoon => RainPerformanceDaypart::Afternoon,
        ForecastAdjustmentCoefficientDaypartEnum::Evening => RainPerformanceDaypart::Evening,
        ForecastAdjustmentCoefficientDaypartEnum::Morning => RainPerformanceDaypart::Morning,
        ForecastAdjustmentCoefficientDaypartEnum::Night => RainPerformanceDaypart::Night,
    }
}

/// Map the generated predecessor season into the report's closed label set.
fn report_season(value: ForecastAdjustmentCoefficientSeasonEnum) -> RainPerformanceSeason {
    // preserve the closed label mapping
    match value {
        ForecastAdjustmentCoefficientSeasonEnum::Autumn => RainPerformanceSeason::Autumn,
        ForecastAdjustmentCoefficientSeasonEnum::Spring => RainPerformanceSeason::Spring,
        ForecastAdjustmentCoefficientSeasonEnum::Summer => RainPerformanceSeason::Summer,
        ForecastAdjustmentCoefficientSeasonEnum::Winter => RainPerformanceSeason::Winter,
    }
}

/// Preserve one bounded report-replay failure without provider attempts.
fn task_failure(code: &str) -> TaskFailure {
    TaskFailure {
        attempts: 0,
        code: code.to_owned(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::RainArchiveTargetRow;
    use std::io::Write as _;

    const BOUNDED_COMMAND_CHILD: &str = "WEATHER_BOUNDED_COMMAND_CHILD";

    /// Emit controlled stream and timing behavior when invoked as a subprocess.
    #[test]
    fn bounded_command_child() {
        let Ok(mode) = std::env::var(BOUNDED_COMMAND_CHILD) else {
            return;
        };
        // emit only the behavior selected by the parent regression
        match mode.as_str() {
            "concurrent" => {
                std::io::stdout()
                    .write_all(&vec![b'o'; 128 * 1_024])
                    .unwrap();
                std::io::stderr()
                    .write_all(&vec![b'e'; 128 * 1_024])
                    .unwrap();
            }
            "overflow" => std::io::stdout()
                .write_all(&vec![b'x'; MAXIMUM_GIT_OUTPUT_BYTES + 1])
                .unwrap(),
            "timeout" => thread::sleep(Duration::from_secs(1)),
            _ => panic!("unknown bounded-command child mode"),
        }
    }

    /// Construct one isolated invocation of this test binary's controlled child.
    fn bounded_child_command(mode: &str) -> Command {
        let mut command = Command::new(std::env::current_exe().unwrap());
        command
            .args(["bounded_command_child", "--nocapture"])
            .env(BOUNDED_COMMAND_CHILD, mode);
        command
    }

    /// Bound both streams concurrently and stop overflow or stalled children.
    #[test]
    fn bounded_command_enforces_stream_and_deadline_limits() {
        let output = run_bounded_command(
            &mut bounded_child_command("concurrent"),
            200 * 1_024,
            Duration::from_secs(2),
        )
        .unwrap();
        assert!(output.status.success());
        assert!(output.stdout.len() >= 128 * 1_024);
        assert!(output.stderr.len() >= 128 * 1_024);
        assert!(matches!(
            run_bounded_command(
                &mut bounded_child_command("overflow"),
                MAXIMUM_GIT_OUTPUT_BYTES,
                Duration::from_secs(2),
            ),
            Err(BoundedCommandError::OutputLimit)
        ));
        assert!(matches!(
            run_bounded_command(
                &mut bounded_child_command("timeout"),
                MAXIMUM_GIT_OUTPUT_BYTES,
                Duration::from_millis(25),
            ),
            Err(BoundedCommandError::Deadline)
        ));
    }

    /// Match one reviewed Node canonical target identity and generated calendar projection.
    #[test]
    fn native_rain_report_environment_owns_real_identity_and_calendar_primitives() {
        let mut environment = NativeRainReportEnvironment::new(PathBuf::from("/unused")).unwrap();
        let identity = environment
            .rain_target_identity_sha256(&RainArchiveTargetPreimage {
                rows: vec![
                    RainArchiveTargetRow {
                        precipitation_mm: Nullable::Value(1.25),
                        received_at: "2026-09-15T12:34:56.789Z".to_owned(),
                        station_id: 42,
                    },
                    RainArchiveTargetRow {
                        precipitation_mm: Nullable::Null,
                        received_at: "2026-09-15T12:35:56.789Z".to_owned(),
                        station_id: 43,
                    },
                ],
                valid_at: "2026-09-15T12:00:00.000Z".to_owned(),
            })
            .unwrap();

        assert_eq!(
            identity,
            "57ed6f7cb3596b34fb94e259972fb958958b2fed17f4fb2ecf30d6c8af04fda5"
        );
        assert_eq!(
            environment.rain_package_local_date("2026-03-08T10:00:00.000Z"),
            Some("2026-03-08".to_owned())
        );
        assert_eq!(
            environment
                .los_angeles_report_labels("2026-09-15T12:00:00.000Z")
                .unwrap(),
            RainPerformanceCalendarLabels {
                daypart: RainPerformanceDaypart::Night,
                month: 9,
                season: RainPerformanceSeason::Autumn,
            }
        );
    }

    /// Preserve edge receipt text while projecting offset and fractional instants correctly.
    #[test]
    fn native_rain_report_environment_projects_supported_edge_timestamp_spellings() {
        let mut environment = NativeRainReportEnvironment::new(PathBuf::from("/unused")).unwrap();
        let edge_clock = "2026-09-15T00:30:00.123456+14:00";
        let expected_epoch = environment
            .wire
            .canonical_utc_milliseconds("2026-09-14T10:30:00.123Z")
            .unwrap();

        assert_eq!(
            environment.archive_receipt_clock(edge_clock),
            Some(edge_clock.to_owned())
        );
        assert_eq!(
            environment.archive_local_date(edge_clock),
            Some("2026-09-14".to_owned())
        );
        assert_eq!(
            environment.canonical_utc_epoch_milliseconds(edge_clock),
            None
        );
        assert_eq!(
            environment.los_angeles_local_date(edge_clock, expected_epoch),
            Some("2026-09-14".to_owned())
        );
        assert_eq!(
            environment.canonical_utc_epoch_milliseconds("2026-09-15T00:00:00.000Z"),
            environment
                .wire
                .canonical_utc_milliseconds("2026-09-15T00:00:00.000Z")
        );
    }
}
