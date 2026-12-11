"""Tests for registry.py. Run with `python3 -m unittest discover -s script`."""

from __future__ import annotations

import io
import tarfile
import tempfile
import tomllib
import unittest
from pathlib import Path

import registry

MANIFEST = b"""id = "my-extension"
name = "My Extension"
version = "0.1.0"
schema_version = 1

[language_servers.mine]
languages = ["Rust"]
"""
WASM = bytes(range(256)) * 4
LATHE_FIELDS = {
    "requires": ["lathe"],
    "lathe_capabilities": ["diagnostics:read", "ui:views"],
}


def build_archive(path: Path, files: dict[str, tuple[bytes, int]]) -> None:
    """Writes a gzipped tar like extension_cli's: a `.` directory, then
    `./<name>` for each file, with the given mode."""
    with tarfile.open(path, "w:gz") as archive:
        directory = tarfile.TarInfo(".")
        directory.type = tarfile.DIRTYPE
        directory.mode = 0o755
        archive.addfile(directory)
        for name, (data, mode) in files.items():
            member = tarfile.TarInfo(f"./{name}")
            member.size = len(data)
            member.mode = mode
            archive.addfile(member, io.BytesIO(data))


def read_archive(path: Path) -> dict[str, tuple[bytes | None, int]]:
    with tarfile.open(path, "r:gz") as archive:
        return {
            member.name: (
                archive.extractfile(member).read() if member.isfile() else None,
                member.mode,
            )
            for member in archive.getmembers()
        }


class RestoreLatheFieldsTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.source = self.directory / "source.tar.gz"
        self.destination = self.directory / "destination.tar.gz"

    def build(self, files: dict[str, tuple[bytes, int]] | None = None) -> None:
        build_archive(
            self.source,
            files
            if files is not None
            else {"extension.toml": (MANIFEST, 0o644), "extension.wasm": (WASM, 0o755)},
        )

    def test_adds_the_fields_and_keeps_everything_else(self) -> None:
        self.build()
        registry.restore_lathe_fields(self.source, self.destination, LATHE_FIELDS)

        before = read_archive(self.source)
        after = read_archive(self.destination)
        self.assertEqual(list(after), list(before))
        self.assertEqual(after["./extension.wasm"], before["./extension.wasm"])
        self.assertEqual(after["."][1], before["."][1])
        self.assertEqual(after["./extension.toml"][1], 0o644)

        manifest = tomllib.loads(after["./extension.toml"][0].decode())
        self.assertEqual(manifest["requires"], LATHE_FIELDS["requires"])
        self.assertEqual(manifest["lathe_capabilities"], LATHE_FIELDS["lathe_capabilities"])
        original = tomllib.loads(MANIFEST.decode())
        self.assertEqual(
            {key: value for key, value in manifest.items() if key not in LATHE_FIELDS},
            original,
        )

    def test_empty_fields_leave_the_manifest_byte_identical(self) -> None:
        self.build()
        registry.restore_lathe_fields(
            self.source, self.destination, {"requires": [], "lathe_capabilities": []}
        )
        self.assertEqual(read_archive(self.destination), read_archive(self.source))

    def test_refuses_fields_the_manifest_already_has(self) -> None:
        self.build()
        registry.restore_lathe_fields(self.source, self.destination, LATHE_FIELDS)
        with self.assertRaises(SystemExit) as raised:
            registry.restore_lathe_fields(
                self.destination, self.directory / "again.tar.gz", LATHE_FIELDS
            )
        self.assertIn("already has", str(raised.exception))

    def test_refuses_an_archive_without_a_manifest(self) -> None:
        self.build({"extension.wasm": (WASM, 0o755)})
        with self.assertRaises(SystemExit) as raised:
            registry.restore_lathe_fields(self.source, self.destination, LATHE_FIELDS)
        self.assertIn("no extension.toml", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
