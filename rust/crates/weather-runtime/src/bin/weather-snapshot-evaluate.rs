//! Dedicated native process for the original ignored-local snapshot evaluation.

/// Run the native evaluator under the resolved application directory.
#[cfg(target_os = "linux")]
fn main() -> std::process::ExitCode {
    weather_runtime::native_snapshot_evaluation_process_main()
}

/// Refuse targets without the admitted native file owner.
#[cfg(not(target_os = "linux"))]
fn main() -> std::process::ExitCode {
    std::process::ExitCode::FAILURE
}
