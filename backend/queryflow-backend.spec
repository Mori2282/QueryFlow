from pathlib import Path
from PyInstaller.utils.hooks import collect_delvewheel_libs_directory

root = Path(SPECPATH)
migrations = root / "app" / "migrations"
data = [(str(migrations / "env.py"), "app/migrations")]
data += [
    (str(file), "app/migrations/versions")
    for file in sorted((migrations / "versions").glob("*.py"))
]
pg_data, pg_binaries = collect_delvewheel_libs_directory("psycopg_binary")

analysis = Analysis(
    [str(root / "app" / "sidecar.py")],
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
    name="queryflow-backend",
    console=True,
    upx=False,
)
