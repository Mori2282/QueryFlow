from pathlib import Path

root = Path(SPECPATH)
migrations = root / "app" / "migrations"
data = [(str(migrations / "env.py"), "app/migrations")]
data += [
    (str(file), "app/migrations/versions")
    for file in sorted((migrations / "versions").glob("*.py"))
]

analysis = Analysis(
    [str(root / "app" / "sidecar.py")],
    pathex=[str(root)],
    datas=data,
    hiddenimports=[
        "sqlalchemy.dialects.sqlite.pysqlite",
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
