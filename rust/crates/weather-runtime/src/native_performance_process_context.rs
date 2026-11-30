//! Shared checkout process identity for private native performance outputs.

use std::{
    env, fs, io,
    path::{Path, PathBuf},
};

use crate::NativeRainPerformanceResultWriter;

/// Capture the actual paths and uid used in private output admission.
pub struct NativePerformanceProcessContext {
    root: PathBuf,
    cwd: PathBuf,
    home: PathBuf,
    uid: u32,
}

impl NativePerformanceProcessContext {
    /// Resolve the same process identity as the original rain entrypoint.
    pub fn new() -> Result<Self, String> {
        let root = repository_root()?;
        let uid = real_uid()?;
        let home = home_directory(uid)?;
        let cwd = env::current_dir().map_err(|error| error.to_string())?;
        Ok(Self {
            root,
            cwd,
            home,
            uid,
        })
    }

    /// Return the independently discovered source root.
    pub fn repository_root(&self) -> &Path {
        &self.root
    }

    /// Return the captured command working directory.
    pub fn working_directory(&self) -> &Path {
        &self.cwd
    }

    /// Bind the actual exclusive private output writer.
    pub fn result_writer(&self) -> io::Result<NativeRainPerformanceResultWriter> {
        NativeRainPerformanceResultWriter::new(
            self.root.clone(),
            self.home.clone(),
            self.cwd.clone(),
            self.uid,
        )
    }
}

/// Locate the exact source checkout independently of the command working directory.
pub(crate) fn repository_root() -> Result<PathBuf, String> {
    let executable = env::current_exe().map_err(|error| error.to_string())?;
    let build_root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");

    // accept a relocated checkout containing the same fixed source layout
    for candidate in executable.ancestors().skip(1).chain([build_root.as_path()]) {
        if candidate.join("rust/Cargo.toml").is_file()
            && candidate.join("apps/worker/package.json").is_file()
            && candidate.join("package.json").is_file()
        {
            return fs::canonicalize(candidate).map_err(|error| error.to_string());
        }
    }
    Err("rain performance repository root is unavailable".to_owned())
}

/// Read Node-equivalent real uid from the process's kernel identity.
fn real_uid() -> Result<u32, String> {
    let status = fs::read_to_string("/proc/self/status").map_err(|error| error.to_string())?;
    status
        .lines()
        .find_map(|line| {
            line.strip_prefix("Uid:")?
                .split_ascii_whitespace()
                .next()?
                .parse()
                .ok()
        })
        .ok_or_else(|| "rain performance process user is unavailable".to_owned())
}

/// Resolve the process home without treating the current directory as home.
fn home_directory(uid: u32) -> Result<PathBuf, String> {
    // preserve Node's explicit HOME override
    if let Some(home) = env::var_os("HOME").filter(|value| !value.is_empty()) {
        return Ok(PathBuf::from(home));
    }
    let passwd = fs::read_to_string("/etc/passwd").map_err(|error| error.to_string())?;
    passwd
        .lines()
        .find_map(|line| {
            let fields = line.split(':').collect::<Vec<_>>();
            (fields.len() == 7 && fields[2].parse::<u32>().ok() == Some(uid))
                .then(|| PathBuf::from(fields[5]))
        })
        .ok_or_else(|| "rain performance home directory is unavailable".to_owned())
}
