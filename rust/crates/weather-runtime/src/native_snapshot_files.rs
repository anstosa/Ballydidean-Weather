//! Stable retained-snapshot descriptor shared by both file evaluators.

use std::fs::{self, File, Metadata};
use std::io;
use std::os::unix::fs::MetadataExt as _;
use std::path::{Component, Path};

use crate::api_maintenance_candidate_files::open_read_no_follow;

/// Read one path without changing the node admitted before open.
pub(crate) fn with_snapshot_file<Value>(
    root: &Path,
    relative: &Path,
    size: Option<u64>,
    read: impl FnOnce(&mut File) -> io::Result<Value>,
) -> io::Result<Value> {
    require_canonical_directory(root)?;
    let mut cursor = root.to_path_buf();
    let mut parts = relative.components().peekable();
    // verify each directory and the final nonsymbolic regular file
    while let Some(Component::Normal(part)) = parts.next() {
        cursor.push(part);
        // admit the final node before giving the caller a descriptor
        if parts.peek().is_none() {
            let before = fs::symlink_metadata(&cursor)?;
            // bind canonical path and any declared size before opening
            if !before.is_file()
                || size.is_some_and(|expected| before.len() != expected)
                || fs::canonicalize(&cursor)? != cursor
            {
                return Err(invalid());
            }
            let mut file = open_read_no_follow(&cursor)?;
            let opened = file.metadata()?;
            // reject an inode substitution between admission and descriptor open
            if !same_file(&before, &opened) {
                return Err(invalid());
            }
            let value = read(&mut file)?;
            // reject changed size or backing node after the last read
            if !same_file(&opened, &file.metadata()?)
                || !same_file(&opened, &fs::symlink_metadata(&cursor)?)
                || fs::canonicalize(&cursor)? != cursor
            {
                return Err(invalid());
            }
            return Ok(value);
        }
        require_canonical_directory(&cursor)?;
    }
    Err(invalid())
}

/// Compare the original stable file identity fields.
fn same_file(left: &Metadata, right: &Metadata) -> bool {
    right.is_file()
        && left.dev() == right.dev()
        && left.ino() == right.ino()
        && left.len() == right.len()
}

/// Admit one existing directory without following aliases.
pub(crate) fn require_canonical_directory(path: &Path) -> io::Result<()> {
    // compare the exact requested spelling against the resolved directory
    if !fs::symlink_metadata(path)?.is_dir() || fs::canonicalize(path)? != path {
        return Err(invalid());
    }
    Ok(())
}

/// Use one bounded internal error without exposing snapshot paths.
pub(crate) fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "invalid snapshot evaluation")
}
