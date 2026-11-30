//! Shared launcher for file-only Node differential oracles.

/// Run the oracle from the repository root and preserve native process diagnostics.
pub fn compare(script: &str, binary: &str) {
    let repository = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let output = std::process::Command::new("node")
        .arg(repository.join(script))
        .arg(binary)
        .current_dir(repository)
        .output()
        .unwrap_or_else(|error| panic!("could not launch {script}: {error}"));
    assert!(
        output.status.success(),
        "{script} failed: {}\n{}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    println!("{}", String::from_utf8_lossy(&output.stdout));
}
