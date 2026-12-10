import hashlib

from openmethane.util import checksum
from openmethane.util.checksum import file_sha256


def test_file_sha256_of_a_known_file(tmp_path):
    path = tmp_path / "abc.txt"
    path.write_bytes(b"abc")

    digest = file_sha256(path)

    assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_file_sha256_of_a_file_longer_than_a_chunk(tmp_path, monkeypatch):
    monkeypatch.setattr(checksum, "CHUNK_BYTES", 7)
    content = bytes(range(256)) * 3
    path = tmp_path / "long.bin"
    path.write_bytes(content)

    digest = file_sha256(path)

    assert digest == hashlib.sha256(content).hexdigest()
