import pytest

from backend.services.shadow_runtime import (
    archive_bytes,
    restore_archive,
)


def test_archive_roundtrip():

    raw = b'{"observations":[1,2,3]}'

    archived = archive_bytes(raw)

    assert restore_archive(archived) == raw


def test_archive_fingerprint():

    archived = archive_bytes(b"financial evidence")

    archived["sha256"] = "0" * 64

    with pytest.raises(RuntimeError):
        restore_archive(archived)


def test_archive_length():

    archived = archive_bytes(b"financial evidence")

    archived["original_bytes"] += 1

    with pytest.raises(RuntimeError):
        restore_archive(archived)
