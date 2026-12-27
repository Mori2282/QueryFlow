from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_delvewheel_libs_directory

root = Path(SPECPATH)
migrations = root / "app" / "migrations"
data = [(str(migrations / "env.py"), "app/migrations")]
data += [
    (str(file), "app/migrations/versions")
    for file in sorted((migrations / "versions").glob("*.py"))
]
pg_data, pg_binaries = collect_delvewheel_libs_directory("psycopg_binary")
qa = sys.argv[1:] == ["--sqlserver-qa"]
if qa:
    data.append((str(root.parent / "dist" / "sqlserver-qa-353.pin"), "."))

analysis = Analysis(
    [str(root / ("tests/sqlserver_reader_qa.py" if qa else "app/sidecar.py"))],
    pathex=[str(root)],
    datas=data + pg_data,
    binaries=pg_binaries,
    hiddenimports=[
        "sqlalchemy.dialects.sqlite.pysqlite",
        "psycopg_binary",
        "pyodbc",
        "sqlglot.dialects.postgres",
        "sqlglot.dialects.sqlite",
        "sqlglot.dialects.tsql",
        "uvicorn.lifespan.on",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.h11_impl",
    ],
    excludes=[
        "pytest",
        "mypy",
        "tkinter",
        "IPython",
        "setuptools",
        "pkg_resources",
        "pip",
        "wheel",
    ],
)

archive = PYZ(analysis.pure)
exe = EXE(
    archive,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="queryflow-reader-check" if qa else "queryflow-backend",
    console=True,
    upx=False,
)
