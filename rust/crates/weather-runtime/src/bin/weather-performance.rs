//! Shared checkout-native process for all original offline performance commands.

/// Dispatch the original closed five-verb command without a sibling restriction.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
fn main() -> std::process::ExitCode {
    weather_runtime::native_performance_process_main(None)
}

/// Refuse an unsupported native target without constructing process owners.
#[cfg(not(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
)))]
fn main() -> std::process::ExitCode {
    std::process::ExitCode::FAILURE
}
