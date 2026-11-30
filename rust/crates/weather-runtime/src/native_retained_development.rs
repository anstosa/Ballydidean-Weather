//! Native served-cohort event population and support before development fitting.

use std::io;

use weather_contracts::{
    ForecastAdjustmentCoefficientSeasonEnum, ForecastAdjustmentForecastIdentity,
    ForecastObservationStation, retained_forecast_observation::station_catalog,
};
use weather_worker::wind_maintenance_development::{
    WindTrainingSet, build_retained_training_events, retained_wind_sufficiency_failures,
};

use crate::maintenance_canonical_json::text;
use crate::native_snapshot_files::invalid;
use crate::snapshot_evaluation::encode_snapshot_evaluation_report;
use crate::wind_maintenance_input::WindFitInputCalendar;
use crate::wind_maintenance_input_rows::{
    WindFitTrainingRow, first_forecast_identity, project_retained_training_row,
};
use crate::{
    ApiMaintenanceReceiptCanonicalValues, NativeModelEvidenceValues,
    NativeWindMaintenanceFitCalendar, RetainedDevelopmentInputReceipt, RetainedDevelopmentSnapshot,
};

const FINAL_TRAINING_DAYS: u16 = 365;

/// Admitted typed final-training rows and their original input receipt.
pub struct NativeRetainedDevelopment {
    rows: Vec<WindFitTrainingRow>,
    expected_dates: Vec<(String, ForecastAdjustmentCoefficientSeasonEnum)>,
    stations: &'static [ForecastObservationStation],
    first_forecast_identity: Option<ForecastAdjustmentForecastIdentity>,
    receipt: RetainedDevelopmentInputReceipt,
}

/// Exact served-cohort event inputs and an ordinary early report when support fails.
pub struct NativeRetainedTrainingAnalysis<'a> {
    pub training: WindTrainingSet<'a>,
    pub insufficient_report: Option<Vec<u8>>,
}

/// Read the actual retained training phase and project only fields used by development.
pub fn prepare_native_retained_development(
    snapshot: RetainedDevelopmentSnapshot,
) -> io::Result<NativeRetainedDevelopment> {
    let values = NativeModelEvidenceValues::new();
    let calendar = NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?;
    let mut rows = Vec::new();
    let mut first_identity = None;
    let receipt = snapshot.read_final_training(|row| {
        // preserve the first served identity even when all its events are discarded
        if first_identity.is_none()
            && text(&row, "recordKind").as_deref() == Some("legacy_v4_retrieval_snapshot")
        {
            first_identity = Some(first_forecast_identity(&row).ok_or_else(invalid)?);
        }
        rows.push(project_retained_training_row(&values, &calendar, &row).ok_or_else(invalid)?);
        Ok(())
    })?;
    let mut expected_dates = Vec::with_capacity(usize::from(FINAL_TRAINING_DAYS));
    // derive season from each original canonical noon date exactly as the support gate does
    for offset in 0..FINAL_TRAINING_DAYS {
        let date = calendar
            .wind_fit_add_local_days(&receipt.training_start, offset)
            .ok_or_else(invalid)?;
        let noon = format!("{date}T12:00:00.000Z");
        let time = values
            .canonical_utc_epoch_milliseconds(&noon)
            .ok_or_else(invalid)?;
        let season = calendar
            .wind_fit_local_features(&noon, time)
            .ok_or_else(invalid)?
            .calendar
            .season;
        expected_dates.push((date, season));
    }
    // bind the original exact inclusive epoch before authorizing model computation
    if expected_dates.last().map(|(date, _)| date) != Some(&receipt.training_end) {
        return Err(invalid());
    }
    Ok(NativeRetainedDevelopment {
        rows,
        expected_dates,
        stations: station_catalog(),
        first_forecast_identity: first_identity,
        receipt,
    })
}

impl NativeRetainedDevelopment {
    /// Keep the immutable snapshot identity and phase trace for the next fitting step.
    pub const fn receipt(&self) -> &RetainedDevelopmentInputReceipt {
        &self.receipt
    }

    /// Borrow the same first served lineage used by the original candidate constructor.
    pub const fn first_forecast_identity(&self) -> Option<&ForecastAdjustmentForecastIdentity> {
        self.first_forecast_identity.as_ref()
    }

    /// Borrow the frozen station configuration for leave-one-station-out fitting.
    pub fn stations(&self) -> &[ForecastObservationStation] {
        self.stations
    }

    /// Borrow the same calendar sequence for the numerical rolling folds.
    pub(crate) fn training_dates(&self) -> &[(String, ForecastAdjustmentCoefficientSeasonEnum)] {
        &self.expected_dates
    }

    /// Construct original all-metric events and return the exact early insufficiency when needed.
    pub fn analyze(&self) -> io::Result<NativeRetainedTrainingAnalysis<'_>> {
        let rows = self
            .rows
            .iter()
            .map(WindFitTrainingRow::admitted)
            .collect::<Vec<_>>();
        let training =
            build_retained_training_events(&rows, self.stations).map_err(|_| invalid())?;
        let expected = self
            .expected_dates
            .iter()
            .map(|(date, season)| (date.as_str(), *season))
            .collect::<Vec<_>>();
        let failed_gates = retained_wind_sufficiency_failures(&training, self.stations, &expected);
        // a later fit receives no implicit authorization from a merely sufficient manifest
        let insufficient_report = if failed_gates.is_empty() {
            None
        } else {
            Some(
                encode_snapshot_evaluation_report(
                    &NativeModelEvidenceValues::new(),
                    &self.receipt.snapshot_manifest_sha256,
                    failed_gates,
                    self.receipt.access_trace.clone(),
                )
                .ok_or_else(invalid)?,
            )
        };
        Ok(NativeRetainedTrainingAnalysis {
            training,
            insufficient_report,
        })
    }
}
