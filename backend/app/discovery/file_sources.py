import csv
import io
import re
import struct
import sys
import zipfile
from collections.abc import Generator, Iterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import BinaryIO

from pydantic import BaseModel, ConfigDict, Field

from app.discovery.domain import (
    DiscoveryMetadata,
    DiscoveryMethod,
    DiscoveryStatus,
    Evidence,
    ObjectKind,
    ProviderLimit,
    ProviderUnavailable,
    SourceType,
)
from app.discovery.windows import Checkpoint

if sys.platform == "win32":
    from app.discovery.local_files import (
        LocalFiles,
        UnsafeLocalPath,
        normalized_local_path,
    )

FILE_LIMIT = 1024
MAX_DEPTH = 2
FORMATS = {
    ".sqlite": SourceType.SQLITE,
    ".sqlite3": SourceType.SQLITE,
    ".db": SourceType.SQLITE,
    ".xlsx": SourceType.EXCEL,
    ".xls": SourceType.EXCEL,
    ".csv": SourceType.CSV,
}


class FilePickKind(StrEnum):
    FILE = "file"
    DIRECTORY = "directory"


class FileSelection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: FilePickKind
    path: str = Field(min_length=3, max_length=2048, repr=False)


def recognized(file: BinaryIO, source: SourceType, suffix: str) -> bool:
    data = file.read(16 * 1024)
    if source == SourceType.SQLITE:
        if len(data) < 100 or not data.startswith(b"SQLite format 3\0"):
            return False
        page = int.from_bytes(data[16:18], "big")
        return (
            (page == 1 or 512 <= page <= 32768 and page & (page - 1) == 0)
            and data[18] in (1, 2)
            and data[19] in (1, 2)
        )
    if source == SourceType.CSV:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeError:
            return False
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
            return False
        if len(data) == 16 * 1024:
            text = text.rsplit("\n", 1)[0] if "\n" in text else ""
        for delimiter in (",", ";", "\t"):
            try:
                rows = [
                    row
                    for row in csv.reader(
                        io.StringIO(text), delimiter=delimiter, strict=True
                    )
                    if row
                ]
            except csv.Error:
                continue
            if (
                len(rows) >= 2
                and len(rows[0]) > 1
                and all(len(row) == len(rows[0]) for row in rows)
            ):
                return True
        return False
    if suffix == ".xls":
        return xls_workbook(file, data)
    if suffix == ".xlsx" and data.startswith(b"PK\x03\x04"):
        return xlsx_workbook(file)
    return False


def xls_workbook(file: BinaryIO, header: bytes) -> bool:
    if len(header) < 512 or not header.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):
        return False
    shift, sector = (
        struct.unpack_from("<H", header, 30)[0],
        struct.unpack_from("<I", header, 48)[0],
    )
    if shift not in (9, 12) or sector >= 65536:
        return False
    file.seek((sector + 1) << shift)
    block = file.read(1 << shift)
    for offset in range(0, len(block) - 127, 128):
        record = block[offset : offset + 128]
        if record[66] == 2 and record[:32].decode("utf-16-le", errors="ignore").split(
            "\0", 1
        )[0] in ("Workbook", "Book"):
            return True
    return False


def xlsx_workbook(file: BinaryIO) -> bool:
    # Bound central directory parsing before constructing ZipFile. No member is extracted.
    size = file.seek(0, io.SEEK_END)
    tail_size = min(size, 65_557)
    file.seek(-tail_size, io.SEEK_END)
    tail = file.read(tail_size)
    offset = tail.rfind(b"PK\x05\x06")
    if offset < 0 or len(tail) - offset < 22:
        return False
    disk, cd_disk, count_disk, count, length, central, comment = struct.unpack_from(
        "<4H2IH", tail, offset + 4
    )
    end = size - tail_size + offset
    if (
        disk
        or cd_disk
        or not 1 <= count <= 4096
        or count_disk != count
        or length > 1024 * 1024
    ):
        return False
    if central + length != end or offset + 22 + comment != len(tail):
        return False
    try:
        with zipfile.ZipFile(file) as archive:
            members = set(archive.namelist())
            if not {"[Content_Types].xml", "xl/workbook.xml"}.issubset(members):
                return False
            package = archive.getinfo("[Content_Types].xml")
            if not 0 < package.file_size <= 64 * 1024:
                return False
            with archive.open(package) as manifest:
                content = manifest.read(64 * 1024 + 1)
            main_type = b"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
            return (
                len(content) <= 64 * 1024
                and main_type in content
                and b"/xl/workbook.xml" in content
            )
    except (RuntimeError, ValueError, zipfile.BadZipFile):
        return False


@dataclass(frozen=True)
class FileProvider:
    selected: FileSelection
    method = DiscoveryMethod.FILES

    def discover(self, checkpoint: Checkpoint) -> Iterator[Evidence]:
        if sys.platform != "win32":
            raise ProviderUnavailable
        checkpoint()
        try:
            location = normalized_local_path(Path(self.selected.path))
        except OSError:
            raise ProviderUnavailable from None
        files = LocalFiles()
        visited = 0
        skipped = False

        def walk(directory: Path, depth: int) -> Generator[Path]:
            nonlocal visited, skipped
            with_entries = files.entries(directory)
            try:
                for name, folder in with_entries:
                    checkpoint()
                    visited += 1
                    if visited > FILE_LIMIT:
                        raise ProviderLimit
                    candidate = directory / name
                    if folder and depth < MAX_DEPTH:
                        try:
                            yield from walk(candidate, depth + 1)
                        except OSError:
                            skipped = True
                    elif not folder and candidate.suffix.casefold() in FORMATS:
                        yield candidate
            finally:
                with_entries.close()

        direct = self.selected.kind == FilePickKind.FILE
        scan = None if direct else walk(location, 0)
        paths = scan if scan is not None else iter((location,))
        try:
            for index, path in enumerate(paths, 1):
                checkpoint()
                source = FORMATS.get(path.suffix.casefold(), SourceType.UNKNOWN)
                verified = False
                try:
                    with files.open(path) as stream:
                        if source != SourceType.UNKNOWN:
                            verified = recognized(
                                stream, source, path.suffix.casefold()
                            )
                except UnsafeLocalPath:
                    if direct:
                        raise
                    skipped = True
                    continue
                except OSError:
                    if direct:
                        raise
                    skipped = True
                    continue
                yield Evidence(
                    method=self.method,
                    source_type=source,
                    object_kind=ObjectKind.FILE,
                    status=DiscoveryStatus.DETECTED
                    if verified and source == SourceType.SQLITE
                    else DiscoveryStatus.UNSUPPORTED,
                    discriminator=index,
                    metadata=DiscoveryMetadata(
                        file_name=path.name[:255]
                        .encode("utf-8", errors="replace")
                        .decode(),
                        format_verified=verified,
                    ),
                )
        except OSError:
            raise ProviderUnavailable from None
        finally:
            if scan is not None:
                scan.close()
        if skipped:
            raise ProviderUnavailable
