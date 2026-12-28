"""Synthetic statements and synchronization shared by the external QA tools."""

import ctypes
from pathlib import Path
from time import monotonic, sleep

READ = "SELECT id, amount FROM sample ORDER BY id"
WIDE = "SELECT id, '" + ("x" * 180) + "' AS label FROM sample ORDER BY id"
LONG = (
    "WITH series AS (SELECT a.id AS id FROM sample AS a "
    "JOIN sample AS b ON a.id >= 1 JOIN sample AS c ON b.id >= 1 "
    "JOIN sample AS d ON c.id >= 1 JOIN sample AS e ON d.id >= 1) "
    "SELECT MAX(a.id+b.id+c.id+d.id+e.id+f.id) AS total FROM series AS a "
    "JOIN series AS b ON a.id >= 1 JOIN series AS c ON b.id >= 1 "
    "JOIN series AS d ON c.id >= 1 JOIN series AS e ON d.id >= 1 "
    "JOIN series AS f ON e.id >= 1"
)


class CheckFailed(Exception):
    pass


def check(ok: object, label: str) -> None:
    if not ok:
        raise CheckFailed(label)


def reader_desktop() -> bool:
    name = ctypes.create_unicode_buffer(256)
    n = ctypes.c_ulong(256)
    user = ctypes.c_wchar_p()
    size = ctypes.c_ulong()
    api = ctypes.windll.wtsapi32
    if (
        not ctypes.windll.advapi32.GetUserNameW(name, ctypes.byref(n))
        or ctypes.windll.shell32.IsUserAnAdmin()
    ):
        return False
    if not api.WTSQuerySessionInformationW(
        None, -1, 5, ctypes.byref(user), ctypes.byref(size)
    ):
        return False
    try:
        return name.value == user.value == "QueryFlowQaReader"
    finally:
        api.WTSFreeMemory(user)


def wait_signal(directory: Path, label: str, seconds: int = 30) -> None:
    end = monotonic() + seconds
    while monotonic() < end:
        if (directory / label).is_file():
            return
        sleep(0.03)
    raise CheckFailed("missing DBA signal " + label)


def signal(directory: Path, label: str) -> None:
    (directory / label).touch(exist_ok=False)


SERIES = LONG[: LONG.index("SELECT MAX")]
PAIRS = " FROM series AS a JOIN series AS b ON a.id >= 1"
THOUSAND = SERIES + "SELECT a.id" + PAIRS
LARGE = SERIES + "SELECT a.id, '" + "x" * 600 + "' AS label" + PAIRS
