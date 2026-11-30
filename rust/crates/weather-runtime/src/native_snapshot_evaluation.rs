//! Native file-only snapshot evaluation with the original immutable output boundary.

use std::ffi::OsStr;
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::unix::fs::{DirBuilderExt as _, OpenOptionsExt as _};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use sha2::{Digest as _, Sha256};

use crate::maintenance_canonical_json::valid_hash;
use crate::native_performance_process_context::repository_root;
use crate::native_snapshot_files::{invalid, require_canonical_directory, with_snapshot_file};
use crate::native_wire_primitives::lower_hex;
use crate::snapshot_evaluation::{encode_snapshot_evaluation_report, snapshot_evaluation_manifest};
use crate::{
    MaintenanceCanonicalJson, NativeForecastTrainingPackageFiles, NativeModelEvidenceValues,
    NativeWindMaintenanceFitCalendar, NativeWirePrimitives,
};

const REPORT_FILE: &str = "insufficient-data.json";
const SNAPSHOT_ROOT: &str = ".weather-data";
const OUTPUT_ROOT: &str = ".weather-models";

/// Run the local evaluator without constructing any database or external evidence owner.
pub fn native_snapshot_evaluation_process_main() -> ExitCode {
    let bytes = (|| {
        let root = application_root()?;
        let raw = std::env::args_os()
            .skip(1)
            .map(|item| item.into_string().ok())
            .collect::<Option<Vec<_>>>()?;
        let args = raw.iter().map(String::as_str).collect::<Vec<_>>();
        evaluate_native_local_snapshot_command(&root, &args).ok()
    })();
    // keep the original bounded diagnostic and no structured result on refusal
    if let Some(bytes) = bytes
        && io::stdout().lock().write_all(&bytes).is_ok()
    {
        return ExitCode::from(2);
    }
    let _ = writeln!(io::stderr().lock(), "forecast-adjustment evaluation failed");
    ExitCode::FAILURE
}

/// Run the exact local-only snapshot command under the selected working directory.
pub fn evaluate_native_local_snapshot_command(root: &Path, args: &[&str]) -> io::Result<Vec<u8>> {
    let (snapshot, output) = evaluation_arguments(root, args)?;
    evaluate_local_snapshot(&snapshot, &output)
}

/// Locate a native installation or its build checkout independently of caller cwd.
fn application_root() -> Option<PathBuf> {
    let executable = std::env::current_exe().ok()?;
    let bin = executable.parent()?;
    let installed_root = bin.parent()?;
    // recognize the native image layout without requiring Node package material
    if bin.file_name() == Some(OsStr::new("bin"))
        && installed_root
            .join("config/sites/ballydidean.json")
            .is_file()
    {
        return Some(installed_root.to_path_buf());
    }
    repository_root().ok()
}

/// Resolve the original named option pair under the invocation's application root.
fn evaluation_arguments(root: &Path, args: &[&str]) -> io::Result<(PathBuf, PathBuf)> {
    let options = args.chunks_exact(2);
    // require exactly one value for each of the two supported options
    if args.len() != 4 {
        return Err(invalid());
    }
    let files = NativeForecastTrainingPackageFiles::new(root.to_path_buf())?;
    let mut snapshot = None;
    let mut output = None;
    // retain either order and reject repeated options or empty values
    for pair in options {
        let value = pair[1];
        // never interpret a following flag as a path value
        if value.is_empty() || value.starts_with("--") {
            return Err(invalid());
        }
        let absolute = PathBuf::from(files.absolute_path(value)?);
        // admit only one exact child of each fixed scratch namespace
        match pair[0] {
            "--snapshot" if snapshot.is_none() => {
                let leaf = direct_child(root, SNAPSHOT_ROOT, &absolute)?;
                valid_hash(leaf).then_some(()).ok_or_else(invalid)?;
                snapshot = Some(absolute);
            }
            "--output" if output.is_none() => {
                let leaf = direct_child(root, OUTPUT_ROOT, &absolute)?;
                valid_output_id(leaf).then_some(()).ok_or_else(invalid)?;
                output = Some(absolute);
            }
            _ => return Err(invalid()),
        }
    }
    Ok((snapshot.ok_or_else(invalid)?, output.ok_or_else(invalid)?))
}

/// Extract a direct leaf without accepting a different parent.
fn direct_child<'a>(root: &Path, parent: &str, target: &'a Path) -> io::Result<&'a str> {
    // require the exact fixed parent after lexical normalization
    if target.parent() != Some(root.join(parent).as_path()) {
        return Err(invalid());
    }
    target
        .file_name()
        .and_then(OsStr::to_str)
        .ok_or_else(invalid)
}

/// Preserve the local output grammar and the reserved bundle staging name.
fn valid_output_id(value: &str) -> bool {
    let mut bytes = value.bytes();
    value != "bundle-staging"
        && value.len() <= 128
        && bytes.next().is_some_and(lower_alphanumeric)
        && bytes.all(|byte| lower_alphanumeric(byte) || matches!(byte, b'.' | b'_' | b'-'))
}

/// Match one byte of the original ASCII alphanumeric grammar.
fn lower_alphanumeric(byte: u8) -> bool {
    byte.is_ascii_lowercase() || byte.is_ascii_digit()
}

/// Read the sanitized manifest and verify every compressed member before any result.
fn evaluate_local_snapshot(snapshot: &Path, output: &Path) -> io::Result<Vec<u8>> {
    require_canonical_directory(snapshot)?;
    let output_parent = output.parent().ok_or_else(invalid)?;
    ensure_private_directory(output_parent)?;
    ensure_private_directory(output)?;

    let mut codec = NativeWirePrimitives::new();
    let calendar = NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?;
    let bytes = fs::read(snapshot.join("manifest.json"))?;
    let snapshot_sha = codec.sha256(&bytes).ok_or_else(invalid)?;
    let checksum = format!("{}  manifest.json\n", snapshot_sha.as_str());
    // bind the exact manifest bytes to both the directory and its checksum
    if snapshot.file_name() != Some(OsStr::new(snapshot_sha.as_str()))
        || fs::read(snapshot.join("manifest.sha256"))? != checksum.as_bytes()
    {
        return Err(invalid());
    }
    let document = codec.parse_canonical_object(&bytes).ok_or_else(invalid)?;
    let manifest = snapshot_evaluation_manifest(&calendar, &document).ok_or_else(invalid)?;
    drop(document);
    drop(bytes);

    let mut trace = vec![
        "manifest_control_opened".to_owned(),
        "manifest_schema_verified".to_owned(),
        "member_metadata_verified".to_owned(),
    ];
    // verify compressed hashes in canonical order without decompressing or parsing rows
    for member in manifest.members {
        verify_member(
            snapshot,
            Path::new(&member.path),
            member.compressed_bytes,
            member.sha256.as_str(),
        )?;
        trace.push(format!("member_hash_verified:{}", member.path));
    }
    // the ignored-local command must never fit a potentially sufficient snapshot
    if manifest.failed_gates.is_empty() {
        return Err(invalid());
    }
    let report = encode_snapshot_evaluation_report(
        &NativeModelEvidenceValues::new(),
        &snapshot_sha,
        manifest.failed_gates,
        trace,
    )
    .ok_or_else(invalid)?;
    write_new_report(output, &report)?;
    Ok(report)
}

/// Check each relative member node and hash an identity-stable descriptor under the root.
fn verify_member(root: &Path, relative: &Path, size: u64, hash: &str) -> io::Result<()> {
    with_snapshot_file(root, relative, Some(size), |file| {
        let mut digest = Sha256::new();
        let mut remaining = size;
        let mut chunk = [0; 16_384];
        // retain one fixed buffer regardless of the compressed member size
        while remaining != 0 {
            let amount = remaining.min(chunk.len() as u64) as usize;
            file.read_exact(&mut chunk[..amount])?;
            digest.update(&chunk[..amount]);
            remaining -= amount as u64;
        }
        let mut extra = [0];
        // reject unread bytes and digest substitution
        if file.read(&mut extra)? != 0 || lower_hex(digest.finalize().into()) != hash {
            return Err(invalid());
        }
        Ok(())
    })
}

/// Create or validate one root-local directory with the source's private mode.
fn ensure_private_directory(path: &Path) -> io::Result<()> {
    match DirBuilder::new().mode(0o700).create(path) {
        Ok(()) => {}
        // accept an existing path only after the same canonical check
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
        Err(error) => return Err(error),
    }
    require_canonical_directory(path)
}

/// Commit one synced result without replacing an existing result or temporary file.
fn write_new_report(root: &Path, bytes: &[u8]) -> io::Result<()> {
    let temporary = root.join(format!("{REPORT_FILE}.partial-{}", std::process::id()));
    let path = root.join(REPORT_FILE);
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&temporary)?;
    let prepared = file.write_all(bytes).and_then(|()| file.sync_all());
    drop(file);
    let committed = prepared.and_then(|()| {
        fs::hard_link(&temporary, &path)?;
        File::open(root)?.sync_all()
    });
    let cleanup = fs::remove_file(temporary);
    committed.and(cleanup)
}
