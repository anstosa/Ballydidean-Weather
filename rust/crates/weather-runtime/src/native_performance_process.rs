//! Shared checkout process dispatch for the original five offline commands.

use std::{env, io, io::Write, process::ExitCode};

use crate::rain_performance_cli::parse_options;
use crate::{
    NativePerformanceProcessContext, NativeScorecardCreationValues,
    NativeScorecardVerificationValues, RainPerformanceCliError,
    run_forecast_scorecard_creation_cli, run_forecast_scorecard_verification_cli,
};

#[cfg(feature = "node-zlib-candidate")]
use crate::{
    NativeRainAdjustmentFeatureAdmission, NativeRainAdjustmentTime,
    NativeRainAdjustmentVerificationValues, NativeRainForecastVerificationValues,
    NativeRainPerformancePackageValues, NativeRainReportEnvironment,
    NativeTemperaturePerformanceValues, NativeWindPerformanceValues,
    RainPerformanceNativePackageValues,
    run_forecast_adjustment_performance_cli_with_native_package_loader,
    run_temperature_performance_data_cli_with_native_packages,
    run_wind_performance_cli_with_native_packages,
};

/// Original closed command selection for shared and dedicated process entrypoints.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NativePerformanceCommand {
    RainEvaluate,
    WindRequalify,
    TemperatureData,
    Scorecard,
    VerifyScorecard,
}

impl NativePerformanceCommand {
    /// Resolve the original command spelling after common argument admission.
    fn from_argv(argv: &[String], dedicated: Option<Self>) -> Result<Self, String> {
        let parsed = parse_options(argv).map_err(|error| error.to_string())?;
        // recognize only the five original wire verbs
        let command = match parsed.command.as_str() {
            "rain-evaluate" => Self::RainEvaluate,
            "wind-requalify" => Self::WindRequalify,
            "temperature-data" => Self::TemperatureData,
            "scorecard" => Self::Scorecard,
            "verify-scorecard" => Self::VerifyScorecard,
            _ => {
                return Err(RainPerformanceCliError::UnsupportedCommand(parsed.command).to_string());
            }
        };
        // preserve each dedicated binary's original closed-verb behavior
        if dedicated.is_some_and(|expected| expected != command) {
            return Err(RainPerformanceCliError::UnsupportedCommand(parsed.command).to_string());
        }
        Ok(command)
    }
}

/// Bind real package and verifier owners only for commands using extracted packages.
#[cfg(feature = "node-zlib-candidate")]
struct NativePerformancePackageOwners {
    package: NativeRainPerformancePackageValues,
    forecast: NativeRainForecastVerificationValues,
    adjustment: NativeRainAdjustmentVerificationValues,
}

#[cfg(feature = "node-zlib-candidate")]
impl NativePerformancePackageOwners {
    /// Construct the original three filesystem and wire owners in effect order.
    fn new() -> io::Result<Self> {
        Ok(Self {
            package: NativeRainPerformancePackageValues::new()?,
            forecast: NativeRainForecastVerificationValues::new()?,
            adjustment: NativeRainAdjustmentVerificationValues::new()?,
        })
    }

    /// Borrow the verified native package composition boundary.
    fn values(
        &mut self,
    ) -> RainPerformanceNativePackageValues<
        '_,
        NativeRainPerformancePackageValues,
        NativeRainForecastVerificationValues,
        NativeRainAdjustmentVerificationValues,
    > {
        RainPerformanceNativePackageValues::new(
            &mut self.package,
            &mut self.forecast,
            &mut self.adjustment,
        )
    }
}

/// Dispatch one admitted verb without constructing any sibling command's owners.
fn run_native_performance_process(
    argv: &[String],
    dedicated: Option<NativePerformanceCommand>,
    stdout: &mut impl Write,
) -> Result<u8, String> {
    let command = NativePerformanceCommand::from_argv(argv, dedicated)?;
    // instantiate only the real process owners needed by the selected verb
    match command {
        #[cfg(feature = "node-zlib-candidate")]
        NativePerformanceCommand::RainEvaluate => run_rain_evaluate(argv),
        #[cfg(feature = "node-zlib-candidate")]
        NativePerformanceCommand::WindRequalify => run_wind_requalify(argv),
        #[cfg(feature = "node-zlib-candidate")]
        NativePerformanceCommand::TemperatureData => run_temperature_data(argv, stdout),
        NativePerformanceCommand::Scorecard => run_scorecard(argv),
        NativePerformanceCommand::VerifyScorecard => {
            let mut values =
                NativeScorecardVerificationValues::new().map_err(|error| error.to_string())?;
            run_forecast_scorecard_verification_cli(argv, &mut values, stdout)
                .map_err(|error| error.to_string())
        }
        #[cfg(not(feature = "node-zlib-candidate"))]
        _ => Err("forecast adjustment performance package codec is unavailable".to_owned()),
    }
}

/// Bind the actual clock, package verifiers, replay environment and private writer.
#[cfg(feature = "node-zlib-candidate")]
fn run_rain_evaluate(argv: &[String]) -> Result<u8, String> {
    let context = NativePerformanceProcessContext::new()?;
    let mut writer = context.result_writer().map_err(|error| error.to_string())?;
    let mut environment = NativeRainReportEnvironment::new(context.repository_root().to_path_buf())
        .map_err(|error| error.to_string())?;
    let mut packages = NativePerformancePackageOwners::new().map_err(|error| error.to_string())?;
    run_forecast_adjustment_performance_cli_with_native_package_loader(
        argv,
        &mut environment,
        &mut packages.values(),
        &mut NativeRainAdjustmentFeatureAdmission,
        &mut NativeRainAdjustmentTime,
        &mut writer,
    )
    .map_err(|error| error.to_string())
}

/// Bind the actual active model, package verifiers and private writer.
#[cfg(feature = "node-zlib-candidate")]
fn run_wind_requalify(argv: &[String]) -> Result<u8, String> {
    let context = NativePerformanceProcessContext::new()?;
    let mut writer = context.result_writer().map_err(|error| error.to_string())?;
    let mut values = NativeWindPerformanceValues::new(context.repository_root().to_path_buf())
        .map_err(|error| error.to_string())?;
    let mut packages = NativePerformancePackageOwners::new().map_err(|error| error.to_string())?;
    run_wind_performance_cli_with_native_packages(
        argv,
        &mut packages.values(),
        &mut values,
        &mut writer,
    )
    .map_err(|error| error.to_string())
}

/// Bind only the actual clockless package projection and stdout owner.
#[cfg(feature = "node-zlib-candidate")]
fn run_temperature_data(argv: &[String], stdout: &mut impl Write) -> Result<u8, String> {
    let mut packages = NativePerformancePackageOwners::new().map_err(|error| error.to_string())?;
    let mut values = NativeTemperaturePerformanceValues::new()
        .ok_or_else(|| "temperature performance calendar is unavailable".to_owned())?;
    run_temperature_performance_data_cli_with_native_packages(
        argv,
        &mut packages.values(),
        &mut values,
        stdout,
    )
    .map_err(|error| error.to_string())
}

/// Bind actual private scorecard creation without opening a package verifier.
fn run_scorecard(argv: &[String]) -> Result<u8, String> {
    let context = NativePerformanceProcessContext::new()?;
    let mut values = NativeScorecardCreationValues::new(context.working_directory().to_path_buf())
        .map_err(|error| error.to_string())?;
    let mut writer = context.result_writer().map_err(|error| error.to_string())?;
    run_forecast_scorecard_creation_cli(argv, &mut values, &mut writer)
        .map_err(|error| error.to_string())
}

/// Run any original offline verb through the shared installed operator.
pub fn run_native_offline_performance_command(
    args: &[&str],
    stdout: &mut impl Write,
) -> Result<u8, String> {
    let argv = args
        .iter()
        .map(|value| (*value).to_owned())
        .collect::<Vec<_>>();
    run_native_performance_process(&argv, None, stdout)
        .map_err(|error| format!("forecast adjustment performance failed: {error}"))
}

/// Convert actual process arguments and keep one diagnostic/exit owner for every verb.
pub fn native_performance_process_main(dedicated: Option<NativePerformanceCommand>) -> ExitCode {
    let argv = env::args_os()
        .skip(1)
        .map(|argument| {
            argument
                .into_string()
                .map_err(|_| "forecast adjustment performance options are invalid".to_owned())
        })
        .collect::<Result<Vec<_>, _>>();
    let result = argv.and_then(|argv| {
        run_native_performance_process(&argv, dedicated, &mut io::stdout().lock())
    });
    // ordinary errors never emit report or digest bytes
    match result {
        Ok(code) => ExitCode::from(code),
        Err(error) => {
            eprintln!("forecast adjustment performance failed: {error}");
            ExitCode::FAILURE
        }
    }
}
