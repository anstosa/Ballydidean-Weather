//! Concrete checkout owners for native wind requalification.

use std::cmp::Ordering;
use std::fmt::{self, Display};
use std::io;
use std::path::PathBuf;

use weather_api::AdmittedWindRowSourceIdentity;
use weather_contracts::{
    CanonicalWeatherMetrics, ForecastAdjustmentCandidateV2, ForecastAdjustmentForecastIdentity,
    ForecastAdjustmentMetricBand, ForecastAdjustmentRawForecastProvenance,
    ForecastAdjustmentWindCanaryRuntimeBundle, JsonValue,
    LoadedForecastAdjustmentWindCanaryRuntime,
    LoadedForecastAdjustmentWindCanaryRuntimeMaintenanceDisabledReasonCodeLiteral,
    LoadedForecastAdjustmentWindCanaryRuntimeV1,
    LoadedForecastAdjustmentWindCanaryRuntimeV1DisabledReasonCodeEnum,
};
use weather_database::Sha256Digest;
use weather_worker::wind_maintenance_development::AdmittedWindRowCalendar;
use weather_worker::wind_performance_numerics::AdmittedWindBundleRow;
use weather_worker::{
    ForecastAdjustmentRainDiagnosticCalendar, ForecastAdjustmentScorecardCalendar,
    RainPerformanceCalendarLabels, RainPerformanceReportCalendar,
};

use crate::{
    ForecastTrainingPackageRowTime, InstalledQualifiedCanaryLoaders, MaintenanceCanonicalJson,
    NativeApiMaintenanceCandidateFiles, NativeForecastRuntimeFiles,
    NativeInstalledQualifiedCanaryLoaders, NativeModelEvidenceValues,
    NativePredecessorModelCalendar, NativeRainReportEnvironment, NativeRainReportEnvironmentError,
    NativeTemperaturePerformanceValues, NativeWirePrimitives, RainPerformanceCliEnvironment,
    RainPerformancePackageCompositionValues, TemperaturePerformanceTargetValues,
    WindPerformanceActiveRuntime, WindPerformanceCliValues, WindPerformanceCounterfactualValues,
    WindPerformanceError, WindPerformanceReplayDecision, load_installed_wind_runtime,
    replay_admitted_wind_performance_model,
};

/// Closed construction and process-effect failures for wind requalification.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NativeWindPerformanceValuesError {
    Calendar,
    CandidateFiles,
    Report(NativeRainReportEnvironmentError),
    RuntimeFiles,
}

impl Display for NativeWindPerformanceValuesError {
    /// Preserve bounded diagnostics without exposing file or subprocess material.
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        // retain the owning setup or process failure category
        match self {
            Self::Calendar => {
                formatter.write_str("native wind performance calendar is unavailable")
            }
            Self::CandidateFiles => {
                formatter.write_str("native wind candidate files are unavailable")
            }
            Self::Report(error) => Display::fmt(error, formatter),
            Self::RuntimeFiles => formatter.write_str("native wind runtime files are unavailable"),
        }
    }
}

impl std::error::Error for NativeWindPerformanceValuesError {}

/// One verified active model retained for every replay in the report.
enum NativeWindPerformanceModel {
    Legacy(Box<ForecastAdjustmentWindCanaryRuntimeBundle>),
    Maintenance(Box<ForecastAdjustmentCandidateV2>),
}

/// Actual clock, checkout, runtime, calendar, codec and replay owners.
pub struct NativeWindPerformanceValues {
    active_generated_at: Option<String>,
    active_model: Option<NativeWindPerformanceModel>,
    calendar: NativePredecessorModelCalendar,
    candidate_files: NativeApiMaintenanceCandidateFiles,
    model_values: NativeModelEvidenceValues,
    package_values: NativeTemperaturePerformanceValues,
    report_values: NativeRainReportEnvironment,
    runtime_files: NativeForecastRuntimeFiles,
}

impl NativeWindPerformanceValues {
    /// Bind all checkout paths without reading a runtime, package, catalog or model member.
    pub fn new(repository_root: PathBuf) -> Result<Self, NativeWindPerformanceValuesError> {
        let calendar = NativePredecessorModelCalendar::new()
            .ok_or(NativeWindPerformanceValuesError::Calendar)?;
        let package_values = NativeTemperaturePerformanceValues::new()
            .ok_or(NativeWindPerformanceValuesError::Calendar)?;
        let report_values = NativeRainReportEnvironment::new(repository_root.clone())
            .map_err(NativeWindPerformanceValuesError::Report)?;
        let runtime_files =
            NativeForecastRuntimeFiles::new(repository_root.join("config/forecast-adjustments"))
                .map_err(|_: io::Error| NativeWindPerformanceValuesError::RuntimeFiles)?;
        let candidate_files = NativeApiMaintenanceCandidateFiles::new(repository_root)
            .map_err(|_| NativeWindPerformanceValuesError::CandidateFiles)?;
        Ok(Self {
            active_generated_at: None,
            active_model: None,
            calendar,
            candidate_files,
            model_values: NativeModelEvidenceValues::new(),
            package_values,
            report_values,
            runtime_files,
        })
    }
}

impl MaintenanceCanonicalJson for NativeWindPerformanceValues {
    /// Delegate canonical control-object admission to the existing native package owner.
    fn parse_canonical_object(&mut self, bytes: &[u8]) -> Option<JsonValue> {
        self.package_values.parse_canonical_object(bytes)
    }

    /// Delegate recursively sorted LF-terminated JSON to the existing native package owner.
    fn encode_canonical_json(&mut self, value: &JsonValue) -> Option<Vec<u8>> {
        self.package_values.encode_canonical_json(value)
    }

    /// Hash exact report and target identity bytes through the existing native package owner.
    fn sha256(&mut self, bytes: &[u8]) -> Option<Sha256Digest> {
        self.package_values.sha256(bytes)
    }
}

impl ForecastTrainingPackageRowTime for NativeWindPerformanceValues {
    /// Parse only the timestamp domain already admitted for package projection.
    fn utc_epoch_milliseconds(&self, value: &str) -> Option<i64> {
        self.package_values.utc_epoch_milliseconds(value)
    }

    /// Format one exact canonical UTC millisecond instant.
    fn canonical_utc(&self, epoch_ms: i64) -> Option<String> {
        self.package_values.canonical_utc(epoch_ms)
    }

    /// Project one epoch through the pinned predecessor Los Angeles calendar.
    fn los_angeles_local_date(&self, epoch_ms: i64) -> Option<String> {
        self.package_values.los_angeles_local_date(epoch_ms)
    }
}

impl RainPerformancePackageCompositionValues for NativeWindPerformanceValues {
    /// Preserve the original local-date composition of verified package pairs.
    fn rain_package_local_date(&mut self, record_valid_at: &str) -> Option<String> {
        self.package_values.rain_package_local_date(record_valid_at)
    }
}

impl TemperaturePerformanceTargetValues for NativeWindPerformanceValues {
    /// Admit only the same finite predecessor collation profile as temperature projection.
    fn admits_js_locale(&self, value: &str) -> bool {
        self.package_values.admits_js_locale(value)
    }

    /// Compare only strings admitted by the shared finite predecessor profile.
    fn compare_js_locale(&self, left: &str, right: &str) -> Ordering {
        self.package_values.compare_js_locale(left, right)
    }
}

impl ForecastAdjustmentScorecardCalendar for NativeWindPerformanceValues {
    /// Admit only the strict canonical UTC spelling used by performance scorecards.
    fn canonical_utc_epoch_milliseconds(&mut self, value: &str) -> Option<i64> {
        ForecastAdjustmentScorecardCalendar::canonical_utc_epoch_milliseconds(
            &mut self.report_values,
            value,
        )
    }

    /// Resolve one already-admitted epoch through the pinned Los Angeles calendar.
    fn los_angeles_local_date(&mut self, value: &str, epoch_milliseconds: i64) -> Option<String> {
        ForecastAdjustmentScorecardCalendar::los_angeles_local_date(
            &mut self.report_values,
            value,
            epoch_milliseconds,
        )
    }
}

impl ForecastAdjustmentRainDiagnosticCalendar for NativeWindPerformanceValues {
    /// Reuse the exact predecessor northern-season projection.
    fn los_angeles_is_winter(&mut self, valid_at: &str) -> Option<bool> {
        self.report_values.los_angeles_is_winter(valid_at)
    }
}

impl RainPerformanceReportCalendar for NativeWindPerformanceValues {
    /// Reuse the exact report month, season and daypart labels.
    fn los_angeles_report_labels(
        &mut self,
        valid_at: &str,
    ) -> Option<RainPerformanceCalendarLabels> {
        self.report_values.los_angeles_report_labels(valid_at)
    }
}

impl WindPerformanceCounterfactualValues for NativeWindPerformanceValues {
    /// Replay a source row through the one runtime loaded for this report.
    fn replay_admitted_wind_forecast(
        &mut self,
        generated_at: &str,
        metrics: &CanonicalWeatherMetrics,
        provenance: &ForecastAdjustmentRawForecastProvenance,
    ) -> Result<Option<WindPerformanceReplayDecision>, WindPerformanceError> {
        // bind every replay to the same clock sample used for runtime authority admission
        if self.active_generated_at.as_deref() != Some(generated_at) {
            return Err(WindPerformanceError::new(
                "wind performance runtime clock differs",
            ));
        }
        let features = self
            .calendar
            .features(&provenance.validAt)
            .map_err(|_| WindPerformanceError::new("wind performance calendar is unavailable"))?;
        let model = self
            .active_model
            .as_ref()
            .ok_or_else(|| WindPerformanceError::new("active wind runtime is unavailable"))?;
        let (model, expected, icu_version, tzdata_version) = match model {
            NativeWindPerformanceModel::Legacy(bundle) => {
                let (candidate, authorization_sha256, transfer_report_sha256) =
                    legacy_model(bundle);
                (
                    crate::AdmittedWindPerformanceModel::Legacy(AdmittedWindBundleRow {
                        authorization_sha256,
                        candidate,
                        transfer_report_sha256,
                    }),
                    &candidate.servedForecastIdentity,
                    candidate.runtimeFingerprint.icuVersion.as_str(),
                    candidate.runtimeFingerprint.tzdataVersion.as_str(),
                )
            }
            NativeWindPerformanceModel::Maintenance(candidate) => (
                crate::AdmittedWindPerformanceModel::Maintenance(candidate),
                &candidate.forecastIdentity,
                candidate.runtimeFingerprint.icuVersion.as_str(),
                candidate.runtimeFingerprint.tzdataVersion.as_str(),
            ),
        };
        // classify only the exact admitted served forecast identity
        let source_identity = if source_identity_matches(expected, provenance) {
            AdmittedWindRowSourceIdentity::Match
        } else {
            AdmittedWindRowSourceIdentity::IdentityMismatch
        };
        Ok(replay_admitted_wind_performance_model(
            model,
            crate::AdmittedWindRowFeatures {
                calendar: AdmittedWindRowCalendar {
                    daypart: features.daypart,
                    month: u64::from(features.month),
                    season: features.season,
                },
                calendar_fingerprint_matches: self
                    .calendar
                    .fingerprint_matches(icu_version, tzdata_version),
                metrics,
                raw_forecast_provenance: provenance,
                source_identity,
            },
        ))
    }
}

impl WindPerformanceCliValues for NativeWindPerformanceValues {
    type Error = NativeWindPerformanceValuesError;

    /// Capture one real clock sample through the established report owner.
    fn capture_wind_performance_clock(&mut self) -> Result<String, Self::Error> {
        self.report_values
            .capture_generated_at()
            .map_err(NativeWindPerformanceValuesError::Report)
    }

    /// Resolve checkout HEAD through the existing bounded, concurrently drained Git owner.
    fn wind_performance_repository_head(&mut self) -> Result<String, Self::Error> {
        self.report_values
            .repository_head()
            .map_err(NativeWindPerformanceValuesError::Report)
    }

    /// Load and retain the genuine selected legacy or qualified maintenance runtime.
    fn load_active_wind_performance_runtime(
        &mut self,
        generated_at: &str,
    ) -> Result<WindPerformanceActiveRuntime, WindPerformanceError> {
        let model_values = self.model_values;
        let mut qualified = NativeInstalledQualifiedCanaryLoaders::new(
            self.candidate_files.clone(),
            NativeWirePrimitives::new(),
            model_values,
        );
        let mut now = || Some(generated_at.to_owned());
        let runtime = load_installed_wind_runtime(
            &self.runtime_files,
            &model_values,
            None,
            &mut now,
            &mut || qualified.load_qualified_wind_canary(),
        );
        let (bundle_sha256, enabled, model) = active_runtime(runtime)?;
        self.active_generated_at = Some(generated_at.to_owned());
        self.active_model = Some(model);
        Ok(WindPerformanceActiveRuntime {
            bundle_sha256,
            enabled,
        })
    }
}

/// Move one fully verified selected runtime into the retained replay representation.
fn active_runtime(
    runtime: LoadedForecastAdjustmentWindCanaryRuntime,
) -> Result<
    (
        String,
        Vec<crate::WindPerformanceBand>,
        NativeWindPerformanceModel,
    ),
    WindPerformanceError,
> {
    // preserve the exact disabled reason from either runtime grammar
    match runtime {
        LoadedForecastAdjustmentWindCanaryRuntime::Legacy {
            value: LoadedForecastAdjustmentWindCanaryRuntimeV1::Active(active),
            ..
        } => {
            let bundle_sha256 = legacy_bundle_sha256(&active.bundle).to_owned();
            let enabled = metric_bands(legacy_enabled_bands(&active.bundle));
            Ok((
                bundle_sha256,
                enabled,
                NativeWindPerformanceModel::Legacy(Box::new(active.bundle)),
            ))
        }
        LoadedForecastAdjustmentWindCanaryRuntime::Legacy {
            value: LoadedForecastAdjustmentWindCanaryRuntimeV1::Disabled(disabled),
            ..
        } => Err(unavailable(legacy_disabled_reason(disabled.reasonCode))),
        LoadedForecastAdjustmentWindCanaryRuntime::MaintenanceActive(active) => {
            let bundle_sha256 = active.bundle.bundleSha256;
            let candidate = active.bundle.candidate;
            let enabled = metric_bands(&candidate.enabledMetricBands);
            Ok((
                bundle_sha256,
                enabled,
                NativeWindPerformanceModel::Maintenance(Box::new(candidate)),
            ))
        }
        LoadedForecastAdjustmentWindCanaryRuntime::MaintenanceDisabled(_) => Err(unavailable(
            LoadedForecastAdjustmentWindCanaryRuntimeMaintenanceDisabledReasonCodeLiteral::WIRE_VALUE,
        )),
    }
}

/// Convert generated metric-band rows without changing their verified order.
fn metric_bands(rows: &[ForecastAdjustmentMetricBand]) -> Vec<crate::WindPerformanceBand> {
    rows.iter()
        .map(|row| crate::WindPerformanceBand {
            metric: row.metric,
            lead_band: row.leadBand,
        })
        .collect()
}

/// Borrow legacy replay material independently of its permanent or time-limited grammar.
fn legacy_model(
    bundle: &ForecastAdjustmentWindCanaryRuntimeBundle,
) -> (
    &weather_contracts::ForecastAdjustmentWindCanaryCandidateV1,
    &str,
    &str,
) {
    // both verified bundle versions carry the same candidate and authority identities
    match bundle {
        ForecastAdjustmentWindCanaryRuntimeBundle::TimeLimited(bundle) => (
            &bundle.candidate,
            &bundle.authorization.authorizationSha256,
            &bundle.transferReport.transferReportSha256,
        ),
        ForecastAdjustmentWindCanaryRuntimeBundle::Permanent(bundle) => (
            &bundle.candidate,
            &bundle.authorization.authorizationSha256,
            &bundle.transferReport.transferReportSha256,
        ),
    }
}

/// Borrow the selected legacy bundle identity.
fn legacy_bundle_sha256(bundle: &ForecastAdjustmentWindCanaryRuntimeBundle) -> &str {
    // preserve the address already cross-bound by the startup loader
    match bundle {
        ForecastAdjustmentWindCanaryRuntimeBundle::TimeLimited(bundle) => &bundle.bundleSha256,
        ForecastAdjustmentWindCanaryRuntimeBundle::Permanent(bundle) => &bundle.bundleSha256,
    }
}

/// Borrow the exact enabled mask from the verified legacy authorization.
fn legacy_enabled_bands(
    bundle: &ForecastAdjustmentWindCanaryRuntimeBundle,
) -> &[ForecastAdjustmentMetricBand] {
    // authorization, candidate and transfer masks were cross-verified by the loader
    match bundle {
        ForecastAdjustmentWindCanaryRuntimeBundle::TimeLimited(bundle) => {
            &bundle.authorization.enabledMetricBands
        }
        ForecastAdjustmentWindCanaryRuntimeBundle::Permanent(bundle) => {
            &bundle.authorization.enabledMetricBands
        }
    }
}

/// Recover the generated wire spelling for one verified legacy disabled reason.
fn legacy_disabled_reason(
    reason: LoadedForecastAdjustmentWindCanaryRuntimeV1DisabledReasonCodeEnum,
) -> &'static str {
    LoadedForecastAdjustmentWindCanaryRuntimeV1DisabledReasonCodeEnum::WIRE_VALUES
        .iter()
        .find_map(|(wire, value)| (*value == reason).then_some(*wire))
        .expect("every generated wind disabled reason has a wire spelling")
}

/// Preserve the original active-runtime diagnostic prefix.
fn unavailable(reason: &str) -> WindPerformanceError {
    WindPerformanceError::new(format!("active wind runtime is unavailable: {reason}"))
}

/// Match the exact served source identity without normalizing package text.
fn source_identity_matches(
    expected: &ForecastAdjustmentForecastIdentity,
    provenance: &ForecastAdjustmentRawForecastProvenance,
) -> bool {
    expected.adapterVersion == provenance.adapterVersion
        && expected.contractEpoch == provenance.contractEpoch
        && expected.dataset == provenance.dataset
        && expected.sourceConfigFingerprint == provenance.sourceConfigFingerprint
        && expected.sourceKey == provenance.sourceKey
        && expected.upstreamModel == provenance.upstreamModel
}
