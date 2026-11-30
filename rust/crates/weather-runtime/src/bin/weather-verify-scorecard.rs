//! Dedicated native process for original scorecard verification.

/// Dispatch only this command with the shared native process owner.
fn main() -> std::process::ExitCode {
    weather_runtime::native_performance_process_main(Some(
        weather_runtime::NativePerformanceCommand::VerifyScorecard,
    ))
}
