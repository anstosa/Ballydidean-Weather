//! Paired holdout scoring without fitting or access to retained files.

use std::collections::BTreeMap;

use weather_contracts::{
    ForecastAdjustmentCandidateV2, ForecastAdjustmentCoefficientDaypartEnum,
    ForecastAdjustmentCoefficientSeasonEnum, ForecastAdjustmentMetric,
    ForecastAdjustmentMetricBand, ForecastAdjustmentPairedScore, ForecastObservationProviderFamily,
    ForecastObservationStation, ForecastObservationStationKey, Nullable,
};

use crate::wind_moving_block_bootstrap::wind_bootstrap_event_loss;
use crate::wind_row_evaluation::select_hierarchy_coefficient;
use crate::wind_training_events::{retained_network_actual, retained_station_metric, station_key};
use crate::{
    AdmittedWindDevelopmentDate, WindBootstrapDateSlot, WindBootstrapPairedEvent,
    WindBootstrapScoredWindow, WindMovingBlockBootstrapError, WindMovingBlockStartPlan,
    WindTrainingEventError, WindTrainingSet, apply_capped_correction,
    create_wind_moving_block_start_plan, score_wind_moving_block_bootstrap_plan,
};

/// One required slice of the unchanged holdout population.
#[derive(Debug, PartialEq)]
pub struct RetainedHoldoutSlice {
    pub key: String,
    pub kind: &'static str,
    pub score: ForecastAdjustmentPairedScore,
}

/// Exact numeric evidence for one preregistered pair.
#[derive(Debug, PartialEq)]
pub struct RetainedHoldoutPair {
    pub pair: ForecastAdjustmentMetricBand,
    pub network: ForecastAdjustmentPairedScore,
    pub provider_balanced: ForecastAdjustmentPairedScore,
    pub critical_slices: Vec<RetainedHoldoutSlice>,
    pub scoreable_stations: Vec<ForecastObservationStationKey>,
    pub season_dayparts: Vec<String>,
}

/// An inadmissible calendar, candidate correction, or bootstrap population.
#[derive(Debug, PartialEq, Eq)]
pub enum RetainedHoldoutError {
    Dates,
    Correction,
    Network(WindTrainingEventError),
    Bootstrap(WindMovingBlockBootstrapError),
    MissingStationEvidence,
}

#[derive(Clone, Copy)]
struct Occurrence {
    day: usize,
    value: WindBootstrapPairedEvent,
}

struct Window<'a> {
    dates: &'a [AdmittedWindDevelopmentDate<'a>],
    plan: WindMovingBlockStartPlan,
    direction: bool,
}

impl Window<'_> {
    /// Preserve empty dates and the input order of occurrences within each day.
    fn score(
        &self,
        key: &str,
        rows: &[Occurrence],
    ) -> Result<ForecastAdjustmentPairedScore, RetainedHoldoutError> {
        let mut days = vec![Vec::new(); self.dates.len()];
        // retain every occurrence exactly once in its declared date slot
        for row in rows {
            days[row.day].push(row.value);
        }
        let slots = self
            .dates
            .iter()
            .zip(&days)
            .map(|(date, events)| WindBootstrapDateSlot {
                events,
                local_day_ordinal: date.ordinal,
            })
            .collect::<Vec<_>>();
        let score = score_wind_moving_block_bootstrap_plan(
            &[WindBootstrapScoredWindow {
                date_slots: &slots,
                key,
            }],
            &self.plan,
            self.direction,
        )
        .map_err(RetainedHoldoutError::Bootstrap)?;
        Ok(ForecastAdjustmentPairedScore {
            adjustedLoss: score.adjusted_loss,
            bootstrapLowerBound: score.bootstrap_lower_bound,
            bootstrapUpperBound: score.bootstrap_upper_bound,
            eventCount: score.event_count as u64,
            rawLoss: score.raw_loss,
            skill: score.skill,
        })
    }
}

/// Score admitted rows against the unchanged candidate without fitting or publishing anything.
pub fn score_retained_holdout(
    candidate: &ForecastAdjustmentCandidateV2,
    training: &WindTrainingSet<'_>,
    stations: &[ForecastObservationStation],
    dates: &[AdmittedWindDevelopmentDate<'_>],
) -> Result<Vec<RetainedHoldoutPair>, RetainedHoldoutError> {
    // require the original consecutive declared slots before scoring
    if dates.windows(2).any(|pair| {
        pair[0].label >= pair[1].label || pair[0].ordinal.checked_add(1) != Some(pair[1].ordinal)
    }) {
        return Err(RetainedHoldoutError::Dates);
    }
    let mut window = Window {
        dates,
        plan: create_wind_moving_block_start_plan(&[dates.len()])
            .map_err(RetainedHoldoutError::Bootstrap)?,
        direction: false,
    };
    candidate
        .enabledMetricBands
        .iter()
        .map(|pair| {
            window.direction = pair.metric == ForecastAdjustmentMetric::WindDirectionDegrees;
            score_pair(candidate, training, stations, &window, pair)
        })
        .collect()
}

/// Score one pair and every original critical slice.
fn score_pair(
    candidate: &ForecastAdjustmentCandidateV2,
    training: &WindTrainingSet<'_>,
    stations: &[ForecastObservationStation],
    window: &Window<'_>,
    pair: &ForecastAdjustmentMetricBand,
) -> Result<RetainedHoldoutPair, RetainedHoldoutError> {
    let mut occurrences = Vec::new();
    let mut nearest = Vec::new();
    let mut seasons = BTreeMap::<String, Vec<Occurrence>>::new();
    let mut per_station = vec![Vec::new(); stations.len()];
    // score only retained events covered by an unchanged candidate coefficient
    for event in training
        .events
        .iter()
        .filter(|event| event.metric == pair.metric && event.lead_band == pair.leadBand)
    {
        let Nullable::Value(coefficient) = select_hierarchy_coefficient(
            &candidate.coefficients,
            pair.metric,
            pair.leadBand,
            event.calendar,
        )
        .coefficient
        else {
            continue;
        };
        let day = window
            .dates
            .binary_search_by_key(&event.local_date, |date| date.label)
            .map_err(|_| RetainedHoldoutError::Dates)?;
        let value = WindBootstrapPairedEvent {
            actual: event.actual,
            raw_prediction: event.raw_forecast,
            adjusted_prediction: apply_capped_correction(
                pair.metric,
                event.raw_forecast,
                coefficient,
            )
            .map_err(|_| RetainedHoldoutError::Correction)?,
        };
        let occurrence = Occurrence { day, value };
        occurrences.push(occurrence);
        let data = training.station_rows_at(event.valid_at_ms);
        let close = data
            .iter()
            .copied()
            .filter(|row| {
                stations.iter().any(|station| {
                    station.key == row.physical_station_key && station.nearestRank <= 3
                })
            })
            .collect::<Vec<_>>();
        // retain a nearest-three target only when the same network coverage rule passes
        if let Some(actual) = retained_network_actual(&close, stations, pair.metric, None)
            .map_err(RetainedHoldoutError::Network)?
        {
            nearest.push(with_actual(occurrence, actual));
        }
        // use the original first matching physical row, not whichever row has a value
        for (station, scored) in stations.iter().zip(&mut per_station) {
            if let Some(actual) = data
                .iter()
                .find(|row| row.physical_station_key == station.key)
                .and_then(|row| retained_station_metric(row.metrics, pair.metric))
            {
                scored.push(with_actual(occurrence, actual));
            }
        }
        let season = wire(
            event.calendar.season,
            ForecastAdjustmentCoefficientSeasonEnum::WIRE_VALUES,
        );
        let daypart = wire(
            event.calendar.daypart,
            ForecastAdjustmentCoefficientDaypartEnum::WIRE_VALUES,
        );
        seasons
            .entry(format!("{season}-{daypart}"))
            .or_default()
            .push(occurrence);
    }
    let metric = wire(pair.metric, ForecastAdjustmentMetric::WIRE_VALUES);
    let band = wire(
        pair.leadBand,
        weather_contracts::ForecastLeadBandKey::WIRE_VALUES,
    );
    let network = window.score(&format!("network:{metric}:{band}"), &occurrences)?;
    let admitted = stations
        .iter()
        .zip(&per_station)
        .filter(|(_, events)| events.len() >= 100)
        .collect::<Vec<_>>();
    // require at least one literally scoreable station
    if admitted.is_empty() {
        return Err(RetainedHoldoutError::MissingStationEvidence);
    }
    let mut by_family = BTreeMap::<&str, Vec<&Vec<Occurrence>>>::new();
    let mut station_slices = Vec::new();
    let mut scoreable_stations = Vec::new();
    // keep catalog ordering for station slices and family event concatenation
    for (station, rows) in admitted {
        let key = station_key(station.key);
        station_slices.push(slice("station", key, window.score(key, rows)?));
        scoreable_stations.push(station.key);
        by_family
            .entry(wire(
                station.providerFamily,
                ForecastObservationProviderFamily::WIRE_VALUES,
            ))
            .or_default()
            .push(rows);
    }
    scoreable_stations.sort_unstable_by_key(|key| station_key(*key));
    let mut balanced = Vec::new();
    // give equal weight to each represented station within a family on each day
    for day in 0..window.dates.len() {
        for family in by_family.values() {
            let mut family_loss = Losses::default();
            // form each station/day mean with the original circular or scalar loss
            for station in family {
                let mut loss = Losses::default();
                for event in station.iter().filter(|event| event.day == day) {
                    loss.add(event.value, window.direction)?;
                }
                // add already-formed means directly, without an extra angular wrap
                if let Some(mean) = loss.mean() {
                    family_loss.add(mean, false)?;
                }
            }
            // preserve the original synthetic family/day population
            if let Some(value) = family_loss.mean() {
                balanced.push(Occurrence { day, value });
            }
        }
    }
    let provider_balanced = window.score("provider-balanced", &balanced)?;
    let mut critical_slices = vec![slice(
        "nearest_three",
        "nearest-three",
        window.score("nearest-three", &nearest)?,
    )];
    // preserve source slice order: nearest, sorted families, sorted seasons, station catalog
    for (family, entries) in by_family {
        let rows = entries.into_iter().flatten().copied().collect::<Vec<_>>();
        critical_slices.push(slice(
            "provider_family",
            family,
            window.score(&format!("provider:{family}"), &rows)?,
        ));
    }
    let mut season_dayparts = Vec::new();
    // omit a season/daypart only at the original hundred-occurrence threshold
    for (key, rows) in seasons.into_iter().filter(|(_, rows)| rows.len() >= 100) {
        critical_slices.push(slice(
            "season_daypart",
            &key,
            window.score(&format!("season:{key}"), &rows)?,
        ));
        season_dayparts.push(key);
    }
    critical_slices.extend(station_slices);
    Ok(RetainedHoldoutPair {
        pair: pair.clone(),
        network,
        provider_balanced,
        critical_slices,
        scoreable_stations,
        season_dayparts,
    })
}

#[derive(Default)]
struct Losses {
    raw: f64,
    adjusted: f64,
    count: usize,
}

impl Losses {
    /// Add paired losses in original occurrence order.
    fn add(
        &mut self,
        event: WindBootstrapPairedEvent,
        direction: bool,
    ) -> Result<(), RetainedHoldoutError> {
        self.raw += wind_bootstrap_event_loss(event.actual, event.raw_prediction, direction)
            .map_err(RetainedHoldoutError::Bootstrap)?;
        self.adjusted +=
            wind_bootstrap_event_loss(event.actual, event.adjusted_prediction, direction)
                .map_err(RetainedHoldoutError::Bootstrap)?;
        self.count += 1;
        Ok(())
    }

    /// Materialize an equal-mass source loss without inventing an empty sample.
    fn mean(&self) -> Option<WindBootstrapPairedEvent> {
        (self.count != 0).then(|| WindBootstrapPairedEvent {
            actual: 0.0,
            raw_prediction: self.raw / self.count as f64,
            adjusted_prediction: self.adjusted / self.count as f64,
        })
    }
}

/// Replace only the observed target for a station or nearest-network slice.
fn with_actual(row: Occurrence, actual: f64) -> Occurrence {
    Occurrence {
        value: WindBootstrapPairedEvent {
            actual,
            ..row.value
        },
        ..row
    }
}

/// Keep the exact original slice identity.
fn slice(
    kind: &'static str,
    key: &str,
    score: ForecastAdjustmentPairedScore,
) -> RetainedHoldoutSlice {
    RetainedHoldoutSlice {
        key: key.to_owned(),
        kind,
        score,
    }
}

/// Use original generated enum spellings rather than deriving labels.
fn wire<T: PartialEq>(value: T, choices: &[(&'static str, T)]) -> &'static str {
    choices
        .iter()
        .find_map(|(name, choice)| (*choice == value).then_some(*name))
        .expect("generated wire enum")
}
