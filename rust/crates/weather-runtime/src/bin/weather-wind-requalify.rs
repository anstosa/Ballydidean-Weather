//! Dedicated native process for original wind requalification.

/// Dispatch only this command with the shared native process owner.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
fn main() -> std::process::ExitCode {
    weather_runtime::native_performance_process_main(Some(
        weather_runtime::NativePerformanceCommand::WindRequalify,
    ))
}

/// Refuse an unsupported native target without constructing process owners.
#[cfg(not(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
)))]
fn main() -> std::process::ExitCode {
    std::process::ExitCode::FAILURE
}
