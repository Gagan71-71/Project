"""Attack archives against sycophancy_search.safe_archive (zip and tar)."""
from __future__ import annotations

import io
import os
import stat
import tarfile
import zipfile
from pathlib import Path

import pytest

from sycophancy_search.safe_archive import (
    ArchiveLimits, UnsafeArchiveError, extract_archive, extracted_archive, inspect_archive,
)


def make_zip(path: Path, members, *, compression=zipfile.ZIP_DEFLATED) -> Path:
    """members: list of (name, bytes, mode or None, flag_bits)."""
    with zipfile.ZipFile(path, "w", compression=compression) as archive:
        for name, data, mode, *flags in members:
            info = zipfile.ZipInfo(name)
            info.compress_type = compression
            if mode is not None:
                info.external_attr = mode << 16
            if flags:
                info.flag_bits |= flags[0]
            archive.writestr(info, data)
    return path


def make_tar(path: Path, members, mode="w") -> Path:
    """members: list of (name, bytes or None, tar type, linkname)."""
    with tarfile.open(path, mode) as archive:
        for name, data, kind, *link in members:
            info = tarfile.TarInfo(name)
            info.type = kind
            if link:
                info.linkname = link[0]
            if kind == tarfile.REGTYPE and data is not None:
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            else:
                archive.addfile(info)
    return path


@pytest.fixture
def parent(tmp_path):
    root = tmp_path / "extract-parent"
    root.mkdir()
    return root


def _assert_nothing_left(parent: Path):
    assert list(parent.iterdir()) == []


# --------------------------------------------------------------------------- benign
def test_benign_zip_extracts_into_fresh_private_dir(tmp_path, parent):
    archive = make_zip(tmp_path / "ok.zip", [("data/", b"", stat.S_IFDIR | 0o755),
                                             ("data/a.txt", b"hello", stat.S_IFREG | 0o4755),
                                             ("b.csv", b"x,y\n1,2\n", None)])
    names = [m.name for m in inspect_archive(archive)]
    assert names == ["data", "data/a.txt", "b.csv"]
    out = extract_archive(archive, parent_dir=parent)
    try:
        assert out.parent == parent and out.name.startswith("safe-archive-")
        assert (out / "data" / "a.txt").read_bytes() == b"hello"
        mode = stat.S_IMODE(os.stat(out / "data" / "a.txt").st_mode)
        assert mode == 0o600  # setuid/exec bits from the archive are discarded
        assert stat.S_IMODE(os.stat(out).st_mode) == 0o700
    finally:
        import shutil
        shutil.rmtree(out)


def test_benign_tar_gz_extracts_and_context_manager_cleans_up(tmp_path):
    archive = make_tar(tmp_path / "ok.tar.gz", [("dir", None, tarfile.DIRTYPE),
                                                ("dir/file.json", b'{"a":1}', tarfile.REGTYPE)], mode="w:gz")
    with extracted_archive(archive) as out:
        assert (out / "dir" / "file.json").read_text() == '{"a":1}'
        kept = out
    assert not kept.exists()


def test_each_extraction_uses_a_new_directory(tmp_path, parent):
    archive = make_zip(tmp_path / "ok.zip", [("a.txt", b"1", None)])
    first, second = extract_archive(archive, parent_dir=parent), extract_archive(archive, parent_dir=parent)
    assert first != second


# --------------------------------------------------------------------------- path attacks
@pytest.mark.parametrize("name", [
    "../evil.txt", "a/../../evil.txt", "a/./b.txt", "/etc/passwd", "//server/share",
    "C:/Windows/evil.txt", "c:evil.txt", "a\\..\\evil.txt", "a//b.txt", "./a.txt",
    "bad\x01name", "bad\x7fname", "x" * 2000,
])
def test_zip_path_traversal_and_absolute_names_are_refused(tmp_path, parent, name):
    archive = make_zip(tmp_path / "evil.zip", [("ok.txt", b"1", None), (name, b"pwned", None)])
    with pytest.raises(UnsafeArchiveError):
        inspect_archive(archive)
    with pytest.raises(UnsafeArchiveError):
        extract_archive(archive, parent_dir=parent)
    _assert_nothing_left(parent)
    assert not (tmp_path / "evil.txt").exists()


@pytest.mark.parametrize("name", ["../evil.txt", "/tmp/evil.txt", "a/../../evil.txt"])
def test_tar_path_traversal_and_absolute_names_are_refused(tmp_path, parent, name):
    archive = make_tar(tmp_path / "evil.tar", [(name, b"pwned", tarfile.REGTYPE)])
    with pytest.raises(UnsafeArchiveError):
        extract_archive(archive, parent_dir=parent)
    _assert_nothing_left(parent)


def test_deep_nesting_is_refused(tmp_path):
    archive = make_zip(tmp_path / "deep.zip", [("/".join(["d"] * 40) + "/f", b"1", None)])
    with pytest.raises(UnsafeArchiveError, match="deeply"):
        inspect_archive(archive)


@pytest.mark.filterwarnings("ignore:Duplicate name")
@pytest.mark.parametrize("names", [["a.txt", "A.TXT"], ["dir/x", "dir/x"], ["caf\u00e9", "cafe\u0301"]])
def test_colliding_names_are_refused(tmp_path, names):
    with zipfile.ZipFile(tmp_path / "dup.zip", "w") as archive:
        for name in names:
            archive.writestr(zipfile.ZipInfo(name), b"1")
    with pytest.raises(UnsafeArchiveError, match="duplicate|colliding"):
        inspect_archive(tmp_path / "dup.zip")


def test_file_and_directory_conflict_is_refused(tmp_path):
    archive = make_zip(tmp_path / "conflict.zip", [("a", b"file", None), ("a/b", b"nested", None)])
    with pytest.raises(UnsafeArchiveError, match="nested under a file"):
        inspect_archive(archive)


# --------------------------------------------------------------------------- special members
@pytest.mark.parametrize("mode", [stat.S_IFLNK | 0o777, stat.S_IFCHR | 0o600, stat.S_IFBLK | 0o600,
                                  stat.S_IFIFO | 0o600, stat.S_IFSOCK | 0o600],
                         ids=["symlink", "char-device", "block-device", "fifo", "socket"])
def test_zip_special_files_are_refused(tmp_path, parent, mode):
    archive = make_zip(tmp_path / "special.zip", [("link", b"/etc/passwd", mode)])
    with pytest.raises(UnsafeArchiveError, match="link, device"):
        extract_archive(archive, parent_dir=parent)
    _assert_nothing_left(parent)


@pytest.mark.parametrize("kind,link", [(tarfile.SYMTYPE, "/etc/passwd"), (tarfile.SYMTYPE, "../../outside"),
                                       (tarfile.LNKTYPE, "/etc/shadow"), (tarfile.CHRTYPE, ""),
                                       (tarfile.BLKTYPE, ""), (tarfile.FIFOTYPE, "")],
                         ids=["symlink-abs", "symlink-rel", "hardlink", "char-device", "block-device", "fifo"])
def test_tar_links_and_devices_are_refused(tmp_path, parent, kind, link):
    archive = make_tar(tmp_path / "special.tar", [("ok.txt", b"1", tarfile.REGTYPE), ("member", None, kind, link)])
    with pytest.raises(UnsafeArchiveError, match="link, device"):
        extract_archive(archive, parent_dir=parent)
    _assert_nothing_left(parent)


def test_symlink_then_write_through_it_is_refused(tmp_path, parent):
    """Classic two-step: a symlink 'out' -> /tmp then a file 'out/pwned'."""
    archive = make_tar(tmp_path / "two-step.tar", [("out", None, tarfile.SYMTYPE, str(tmp_path)),
                                                   ("out/pwned", b"x", tarfile.REGTYPE)])
    with pytest.raises(UnsafeArchiveError):
        extract_archive(archive, parent_dir=parent)
    assert not (tmp_path / "pwned").exists()


def test_encrypted_zip_member_is_refused(tmp_path):
    archive = make_zip(tmp_path / "enc.zip", [("secret.txt", b"x", None)])
    raw = bytearray(archive.read_bytes())  # zipfile clears flag bits on write; set "encrypted" directly
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = raw.find(signature)
        raw[at + offset] |= 0x1
    archive.write_bytes(bytes(raw))
    with pytest.raises(UnsafeArchiveError, match="encrypted"):
        inspect_archive(archive)


# --------------------------------------------------------------------------- resource limits
def test_member_count_limit(tmp_path):
    archive = make_zip(tmp_path / "many.zip", [(f"f{i}.txt", b"1", None) for i in range(30)])
    with pytest.raises(UnsafeArchiveError, match="too many members"):
        inspect_archive(archive, ArchiveLimits(max_members=20))
    tar = make_tar(tmp_path / "many.tar", [(f"f{i}.txt", b"1", tarfile.REGTYPE) for i in range(30)])
    with pytest.raises(UnsafeArchiveError, match="too many members"):
        inspect_archive(tar, ArchiveLimits(max_members=20))


def test_total_uncompressed_size_limit(tmp_path):
    archive = make_zip(tmp_path / "big.zip", [(f"f{i}", os.urandom(4000), None) for i in range(5)],
                       compression=zipfile.ZIP_STORED)
    with pytest.raises(UnsafeArchiveError, match="total uncompressed"):
        inspect_archive(archive, ArchiveLimits(max_total_bytes=10_000))


def test_per_member_size_limit(tmp_path):
    archive = make_zip(tmp_path / "member.zip", [("big", os.urandom(5000), None)], compression=zipfile.ZIP_STORED)
    with pytest.raises(UnsafeArchiveError, match="per-member"):
        inspect_archive(archive, ArchiveLimits(max_member_bytes=4096))


def test_zip_bomb_compression_ratio_is_refused(tmp_path, parent):
    archive = make_zip(tmp_path / "bomb.zip", [("zeros.bin", b"\0" * (4 * 1024 * 1024), None)])
    with pytest.raises(UnsafeArchiveError, match="compression ratio"):
        extract_archive(archive, parent_dir=parent)
    _assert_nothing_left(parent)


def test_tar_gz_bomb_compression_ratio_is_refused(tmp_path):
    archive = make_tar(tmp_path / "bomb.tar.gz", [("zeros.bin", b"\0" * (4 * 1024 * 1024), tarfile.REGTYPE)],
                       mode="w:gz")
    with pytest.raises(UnsafeArchiveError, match="compression ratio"):
        inspect_archive(archive)


def test_small_compressible_files_are_not_false_positives(tmp_path):
    archive = make_zip(tmp_path / "text.zip", [("notes.txt", b"a" * 50_000, None)])
    assert inspect_archive(archive)[0].size == 50_000


def test_archive_file_size_limit(tmp_path):
    archive = make_zip(tmp_path / "file.zip", [("a", os.urandom(3000), None)], compression=zipfile.ZIP_STORED)
    with pytest.raises(UnsafeArchiveError, match="Archive file exceeds"):
        inspect_archive(archive, ArchiveLimits(max_archive_bytes=1000))


def test_header_that_understates_size_cannot_expand_past_it(tmp_path, parent):
    """Patch the central-directory size field down; streaming re-count must catch it."""
    path = make_zip(tmp_path / "liar.zip", [("data.bin", b"A" * 5000, None)], compression=zipfile.ZIP_STORED)
    raw = bytearray(path.read_bytes())
    central = raw.rfind(b"PK\x01\x02")
    raw[central + 24:central + 28] = (10).to_bytes(4, "little")  # uncompressed size
    path.write_bytes(bytes(raw))
    with pytest.raises(UnsafeArchiveError):
        extract_archive(path, parent_dir=parent)
    _assert_nothing_left(parent)


# --------------------------------------------------------------------------- input validation
def test_non_archive_and_corrupt_inputs_are_refused(tmp_path):
    (tmp_path / "plain.txt").write_text("not an archive")
    with pytest.raises(UnsafeArchiveError, match="Unsupported"):
        inspect_archive(tmp_path / "plain.txt")
    good = make_zip(tmp_path / "trunc.zip", [("a", os.urandom(2000), None)])
    (tmp_path / "trunc2.zip").write_bytes(good.read_bytes()[:-30])
    with pytest.raises(UnsafeArchiveError):
        inspect_archive(tmp_path / "trunc2.zip")
    with pytest.raises(UnsafeArchiveError):
        inspect_archive(tmp_path / "missing.zip")


def test_symlinked_archive_path_is_refused(tmp_path):
    target = make_zip(tmp_path / "real.zip", [("a", b"1", None)])
    (tmp_path / "link.zip").symlink_to(target)
    with pytest.raises(UnsafeArchiveError, match="regular file"):
        inspect_archive(tmp_path / "link.zip")
