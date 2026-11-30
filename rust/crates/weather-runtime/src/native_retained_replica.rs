//! Native immutable snapshot and evidence copies on separate storage devices.

use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::unix::fs::{DirBuilderExt as _, MetadataExt as _, OpenOptionsExt as _};
use std::path::{Component, Path, PathBuf};

use sha2::{Digest as _, Sha256};
use weather_contracts::JsonValue;

use crate::maintenance_canonical_json::valid_hash;
use crate::native_snapshot_files::{invalid, require_canonical_directory, with_snapshot_file};
use crate::native_wire_primitives::lower_hex;
use crate::snapshot_evaluation::snapshot_evaluation_manifest;
use crate::{MaintenanceCanonicalJson, NativeWindMaintenanceFitCalendar, NativeWirePrimitives};

const BUFFER_BYTES: usize = 16 * 1024;
const MAXIMUM_MANIFEST_BYTES: u64 = 32 * 1024 * 1024;

/// Stage and verify only the compressed files explicitly declared by the retained manifest.
pub(super) fn replicate_retained_snapshot(
    primary_root: &Path,
    redundancy_root: &Path,
    snapshot_sha: &str,
) -> io::Result<JsonValue> {
    retained_snapshot_replica(
        primary_root,
        redundancy_root,
        snapshot_sha,
        "independent-copy",
        true,
    )
}

/// Reverify an existing snapshot copy without creating or repairing any files.
pub(super) fn verify_retained_snapshot_replica(
    primary_root: &Path,
    redundancy_root: &Path,
    snapshot_sha: &str,
    store: &str,
) -> io::Result<JsonValue> {
    retained_snapshot_replica(primary_root, redundancy_root, snapshot_sha, store, false)
}

/// Share exact membership, stable-file, and content verification across staging and readback.
fn retained_snapshot_replica(
    primary_root: &Path,
    redundancy_root: &Path,
    snapshot_sha: &str,
    store: &str,
    publish: bool,
) -> io::Result<JsonValue> {
    valid_hash(snapshot_sha).then_some(()).ok_or_else(invalid)?;
    require_independent_roots(primary_root, redundancy_root)?;
    let primary = primary_root.join("snapshots").join(snapshot_sha);
    let manifest_path = Path::new("manifest.json");
    let checksum_path = Path::new("manifest.sha256");
    let bytes = read_bounded(&primary, manifest_path, MAXIMUM_MANIFEST_BYTES)?;
    let mut wire = NativeWirePrimitives::new();
    // decode only the exact content-addressed manifest from the verified retained snapshot
    if wire.sha256(&bytes).ok_or_else(invalid)?.as_str() != snapshot_sha {
        return Err(invalid());
    }
    let document = wire.parse_canonical_object(&bytes).ok_or_else(invalid)?;
    let calendar = NativeWindMaintenanceFitCalendar::new().ok_or_else(invalid)?;
    let manifest = snapshot_evaluation_manifest(&calendar, &document).ok_or_else(invalid)?;
    let checksum = format!("{snapshot_sha}  manifest.json\n");
    verify_bytes(&primary, checksum_path, checksum.as_bytes())?;
    let relative = Path::new(store)
        .join("snapshots")
        .join(format!("sha256-{snapshot_sha}"));
    let secondary = if publish {
        private_directories(redundancy_root, &relative)?
    } else {
        let secondary = redundancy_root.join(&relative);
        require_canonical_directory(&secondary)?;
        secondary
    };
    // replicate every declared compressed member without decompression or unbounded buffering
    for member in manifest.members {
        let relative = Path::new(&member.path);
        let size = member.compressed_bytes;
        let expected_hash = member.sha256.as_str();
        // leave an existing snapshot replica untouched during verification
        if publish {
            let directory =
                private_directories(&secondary, relative.parent().ok_or_else(invalid)?)?;
            let target = directory.join(relative.file_name().ok_or_else(invalid)?);
            publish_immutable(&target, |output| {
                with_snapshot_file(&primary, relative, Some(size), |input| {
                    let mut digest = Sha256::new();
                    let mut buffer = [0; BUFFER_BYTES];
                    let mut remaining = size;
                    // stream only the declared compressed bytes into the private temporary file
                    while remaining != 0 {
                        let count = remaining.min(BUFFER_BYTES as u64) as usize;
                        input.read_exact(&mut buffer[..count])?;
                        digest.update(&buffer[..count]);
                        output.write_all(&buffer[..count])?;
                        remaining -= count as u64;
                    }
                    (lower_hex(digest.finalize().into()) == expected_hash)
                        .then_some(())
                        .ok_or_else(invalid)
                })
            })?;
        }
        compare_independent_member(&primary, &secondary, relative, size, expected_hash)?;
    }
    // make both controls durable only after all named members were verified
    for (relative, contents) in [
        (checksum_path, checksum.as_bytes()),
        (manifest_path, bytes.as_slice()),
    ] {
        // read-only verification must not create or repair missing controls
        if publish {
            publish_immutable(&secondary.join(relative), |output| {
                output.write_all(contents)
            })?;
        }
        verify_bytes(&secondary, relative, contents)?;
        require_distinct_device(&primary.join(relative), &secondary.join(relative))?;
    }
    Ok(document)
}

/// Write and re-read one exact immutable artifact in its closed store path.
pub(super) fn store_evidence_bytes(
    root: &Path,
    directory: &Path,
    hash: &str,
    contents: &[u8],
) -> io::Result<PathBuf> {
    valid_hash(hash).then_some(()).ok_or_else(invalid)?;
    let parent = private_directories(root, directory)?;
    let leaf = format!("sha256-{hash}.json");
    let target = parent.join(&leaf);
    publish_immutable(&target, |output| output.write_all(contents))?;
    verify_bytes(&parent, Path::new(&leaf), contents)?;
    Ok(target)
}

/// Read a fixed standalone object with the same bounded stable-file semantics.
pub(super) fn read_retained_evidence_bytes(
    root: &Path,
    directory: &Path,
    hash: &str,
) -> io::Result<Vec<u8>> {
    valid_hash(hash).then_some(()).ok_or_else(invalid)?;
    let path = directory.join(format!("sha256-{hash}.json"));
    read_bounded(root, &path, MAXIMUM_MANIFEST_BYTES)
}

/// Bind the exact primary object and bytes to its actual independent immutable copy.
pub(super) fn verify_retained_evidence_replica(
    primary_object: &Path,
    secondary: &Path,
    replica_directory: &Path,
    hash: &str,
    bytes: &[u8],
) -> io::Result<()> {
    valid_hash(hash).then_some(()).ok_or_else(invalid)?;
    let secondary_path = replica_directory.join(format!("sha256-{hash}.json"));
    verify_bytes(secondary, &secondary_path, bytes)?;
    require_distinct_device(primary_object, &secondary.join(secondary_path))
}

/// Refuse evidence roots that share storage or resolve through aliases.
pub(super) fn require_independent_roots(primary: &Path, secondary: &Path) -> io::Result<()> {
    require_canonical_directory(primary)?;
    require_canonical_directory(secondary)?;
    require_distinct_device(primary, secondary)
}

/// Require distinct actually opened storage for each piece of replica evidence.
pub(super) fn require_distinct_device(primary: &Path, secondary: &Path) -> io::Result<()> {
    (fs::symlink_metadata(primary)?.dev() != fs::symlink_metadata(secondary)?.dev())
        .then_some(())
        .ok_or_else(invalid)
}

/// Compare exact bytes and the source checksum using fixed-size buffers on both devices.
fn compare_independent_member(
    primary: &Path,
    secondary: &Path,
    relative: &Path,
    bytes: u64,
    expected_hash: &str,
) -> io::Result<()> {
    with_snapshot_file(primary, relative, Some(bytes), |left| {
        with_snapshot_file(secondary, relative, Some(bytes), |right| {
            // compare the descriptor devices rather than only the enclosing mount roots
            if left.metadata()?.dev() == right.metadata()?.dev() {
                return Err(invalid());
            }
            let mut digest = Sha256::new();
            let mut remaining = bytes;
            let mut a = [0; BUFFER_BYTES];
            let mut b = [0; BUFFER_BYTES];
            // prove byte equality and the declared compressed checksum in one streaming pass
            while remaining != 0 {
                let count = remaining.min(BUFFER_BYTES as u64) as usize;
                left.read_exact(&mut a[..count])?;
                right.read_exact(&mut b[..count])?;
                // stop on the first difference and never resume at a later block
                if a[..count] != b[..count] {
                    return Err(invalid());
                }
                digest.update(&a[..count]);
                remaining -= count as u64;
            }
            (lower_hex(digest.finalize().into()) == expected_hash)
                .then_some(())
                .ok_or_else(invalid)
        })
    })
}

/// Read one stable bounded control, never a whole compressed member.
fn read_bounded(root: &Path, relative: &Path, maximum: u64) -> io::Result<Vec<u8>> {
    with_snapshot_file(root, relative, None, |file| {
        let size = file.metadata()?.len();
        // reject a manifest larger than the maximum admitted envelope
        if size > maximum {
            return Err(invalid());
        }
        let mut bytes = Vec::new();
        file.take(size + 1).read_to_end(&mut bytes)?;
        (bytes.len() as u64 == size)
            .then_some(bytes)
            .ok_or_else(invalid)
    })
}

/// Check the entire artifact after a durable write or exact idempotent replay.
fn verify_bytes(root: &Path, relative: &Path, expected: &[u8]) -> io::Result<()> {
    with_snapshot_file(root, relative, Some(expected.len() as u64), |file| {
        let mut buffer = [0; BUFFER_BYTES];
        // compare in order without allocating a second full object
        for chunk in expected.chunks(BUFFER_BYTES) {
            file.read_exact(&mut buffer[..chunk.len()])?;
            // an existing immutable destination is acceptable only when every byte agrees
            if buffer[..chunk.len()] != *chunk {
                return Err(invalid());
            }
        }
        Ok(())
    })
}

/// Create and sync each fixed child without using an alias as a directory.
fn private_directories(root: &Path, relative: &Path) -> io::Result<PathBuf> {
    require_canonical_directory(root)?;
    let mut parent = root.to_owned();
    // admit every intermediate path as a real directory before descending
    for part in relative.components() {
        let Component::Normal(part) = part else {
            return Err(invalid());
        };
        let directory = parent.join(part);
        match DirBuilder::new().mode(0o700).create(&directory) {
            Ok(()) => File::open(&parent)?.sync_all()?,
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
            Err(error) => return Err(error),
        }
        require_canonical_directory(&directory)?;
        parent = directory;
    }
    Ok(parent)
}

/// Publish with a no-replace link and sync before any consumer can use this artifact.
fn publish_immutable(
    target: &Path,
    write: impl FnOnce(&mut File) -> io::Result<()>,
) -> io::Result<()> {
    let parent = target.parent().ok_or_else(invalid)?;
    let filename = Path::new(target.file_name().ok_or_else(invalid)?);
    // replay existing immutable content only after resyncing its file and directory
    match fs::symlink_metadata(target) {
        Ok(metadata) if metadata.is_file() => {
            with_snapshot_file(parent, filename, Some(metadata.len()), |file| {
                file.sync_all()
            })?;
            return File::open(parent)?.sync_all();
        }
        Ok(_) => return Err(invalid()),
        Err(error) if error.kind() == io::ErrorKind::NotFound => {}
        Err(error) => return Err(error),
    }
    let mut nonce = [0_u8; 16];
    getrandom::fill(&mut nonce).map_err(io::Error::other)?;
    let tmp = parent.join(format!(
        ".weather-retained-{:032x}.partial",
        u128::from_be_bytes(nonce)
    ));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(&tmp)?;
    let result =
        write(&mut file)
            .and_then(|()| file.sync_all())
            .and_then(|()| match fs::hard_link(&tmp, target) {
                Ok(()) => File::open(parent)?.sync_all(),
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
                    with_snapshot_file(parent, filename, None, |existing| existing.sync_all())?;
                    File::open(parent)?.sync_all()
                }
                Err(error) => Err(error),
            });
    drop(file);
    fs::remove_file(tmp)?;
    File::open(parent)?.sync_all()?;
    result
}
