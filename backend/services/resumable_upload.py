"""Durable bounded upload parts over existing local/S3 storage.

MD5 identifies a reselected file and detects accidental corruption, not an
authentication credential. Parts additionally have SHA256 checksums. Only
owner-authenticated API routes may manage the upload session.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

PART_BYTES = 8 * 1024 * 1024


def part_count(size):
    return (size + PART_BYTES - 1) // PART_BYTES


def part_size(size, index):
    if not 0 <= index < part_count(size):
        raise ValueError("Invalid upload part index")
    return min(PART_BYTES, size-index*PART_BYTES)


def part_prefix(asset):
    return f"users/{asset['user_id']}/upload-parts/{asset['id']}/"


def part_key(asset, index, digest):
    return part_prefix(asset) + f"{index}-{digest}.part"


def assemble(storage, asset, parts, destination: Path):
    total = 0
    digest = hashlib.md5(usedforsecurity=False)
    with TemporaryDirectory(prefix="shortcut-parts-") as tmp, destination.open("wb") as output:
        path = Path(tmp)/"part"
        for index in range(part_count(asset["size_bytes"])):
            record = parts.get("p"+str(index))
            if not record:
                raise ValueError("Some upload parts have not arrived.")
            storage.download_to(record["key"],path)
            expected = part_size(asset["size_bytes"],index)
            actual = 0
            checksum = hashlib.sha256()
            with path.open("rb") as source:
                while data := source.read(1024*1024):
                    actual += len(data)
                    if actual > expected:
                        raise ValueError("Uploaded part has the wrong size.")
                    checksum.update(data)
                    digest.update(data)
                    output.write(data)
            if actual != expected or checksum.hexdigest() != record["sha256"]:
                raise ValueError("Uploaded part failed its integrity check.")
            total += actual
    if total != asset["size_bytes"] or digest.hexdigest() != asset["resume_md5"]:
        raise ValueError("The assembled file differs from the selected original. Remove the pending upload and select the file again.")
