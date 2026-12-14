"""Checksums of files."""

import hashlib
import pathlib

CHUNK_BYTES = 1024 * 1024


def file_sha256(path: pathlib.Path) -> str:
    """SHA-256 of a file's contents, as hex, read in chunks so large files fit in memory."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()
