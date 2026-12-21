import io
import sqlite3
import sys
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from app.discovery.domain import (
    DiscoveryMethod,
    DiscoveryStatus,
    ProviderUnavailable,
    SourceType,
)
from app.discovery.file_sources import (
    FilePickKind,
    FileProvider,
    FileSelection,
    recognized,
)
from app.discovery.selection import (
    DiscoveryMode,
    DiscoverySelection,
    InvalidSelection,
    selected_methods,
)

WINDOWS = pytest.mark.skipif(
    sys.platform != "win32", reason="Native local file facilities"
)

if sys.platform == "win32":
    from _winapi import CreateJunction


def test_file_method_requires_separate_path_selection() -> None:
    with pytest.raises(InvalidSelection):
        selected_methods(
            DiscoverySelection(
                consent=True,
                mode=DiscoveryMode.SELECTIVE,
                methods=(DiscoveryMethod.FILES,),
            )
        )
    assert DiscoveryMethod.FILES not in selected_methods(
        DiscoverySelection(consent=True, mode=DiscoveryMode.COMBINED, methods=())
    )


def test_validates_content_without_extracting_spreadsheets() -> None:
    assert recognized(io.BytesIO(b"name,amount\nA,2\n"), SourceType.CSV, ".csv")
    assert not recognized(io.BytesIO(b"MZ\0\1"), SourceType.CSV, ".csv")
    assert not recognized(io.BytesIO(b"not sqlite"), SourceType.SQLITE, ".db")
    assert not recognized(
        io.BytesIO(bytes.fromhex("D0CF11E0A1B11AE1") + bytes(612)),
        SourceType.EXCEL,
        ".xls",
    )
    workbook = io.BytesIO()
    with zipfile.ZipFile(workbook, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>',
        )
        archive.writestr("xl/workbook.xml", "<workbook/>")
        archive.writestr("xl/externalLinks/externalLink1.xml", "IGNORED")
    workbook.seek(0)
    assert recognized(workbook, SourceType.EXCEL, ".xlsx")


def provider(path: Path, kind: FilePickKind) -> FileProvider:
    return FileProvider(FileSelection(kind=kind, path=str(path)))


@WINDOWS
def test_scan_bounds_and_database_signature(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    with closing(sqlite3.connect(root / "test.sqlite3")) as conn:
        conn.execute("CREATE TABLE sample (name TEXT)")
        conn.commit()
    (root / "invalid.db").write_bytes(b"corrupt")
    (root / "first" / "second" / "third").mkdir(parents=True)
    (root / "first" / "second" / "third" / "too-deep.csv").write_text("a,b\n1,2\n")
    (root / "first" / "second" / "valid.csv").write_text("a,b\n1,2\n")
    original = (root / "test.sqlite3").read_bytes()
    scanned = list(provider(root, FilePickKind.DIRECTORY).discover(lambda: None))
    found = {item.metadata.file_name: item for item in scanned}
    assert set(found) == {"test.sqlite3", "invalid.db", "valid.csv"}
    assert found["test.sqlite3"].status == DiscoveryStatus.DETECTED
    assert found["invalid.db"].metadata.format_verified is False
    assert found["valid.csv"].status == DiscoveryStatus.UNSUPPORTED
    assert found["valid.csv"].metadata.format_verified is True
    assert (root / "test.sqlite3").read_bytes() == original
    assert str(root) not in str([item.model_dump() for item in scanned])


@WINDOWS
def test_paths_cannot_escape_and_unavailable_is_a_controlled_failure(
    tmp_path: Path,
) -> None:
    root = tmp_path / "included"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    data = outside / "outside.csv"
    data.write_text("a,b\n1,2\n")
    with pytest.raises(ProviderUnavailable):
        list(
            provider(
                root / ".." / "outside" / "outside.csv", FilePickKind.FILE
            ).discover(lambda: None)
        )
    with pytest.raises(ProviderUnavailable):
        list(provider(root / "missing", FilePickKind.DIRECTORY).discover(lambda: None))
    CreateJunction(str(outside), str(root / "escape"))
    assert list(provider(root, FilePickKind.DIRECTORY).discover(lambda: None)) == []


@WINDOWS
def test_selected_file_with_unknown_format_and_cooperative_stop(tmp_path: Path) -> None:
    unknown = tmp_path / "unrecognized.txt"
    unknown.write_text("a,b\n1,2\n")
    (candidate,) = provider(unknown, FilePickKind.FILE).discover(lambda: None)
    assert candidate.metadata.format_verified is False
    assert candidate.status == DiscoveryStatus.UNSUPPORTED

    class StopScan(Exception):
        pass

    checks = 0

    def stop_after_start() -> None:
        nonlocal checks
        checks += 1
        if checks == 2:
            raise StopScan

    with pytest.raises(StopScan):
        list(provider(tmp_path, FilePickKind.DIRECTORY).discover(stop_after_start))
