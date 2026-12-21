[CmdletBinding()]
param(
    [switch]$Smoke,
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$SmokeVersion = '0.1.0'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$target = 'x86_64-pc-windows-msvc'
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$native = Join-Path $frontend 'src-tauri'

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    Write-Host "$Program $($Arguments -join ' ')"
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program exited with code $LASTEXITCODE"
    }
}

if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString() -ne 'X64' -or
    [Environment]::OSVersion.Platform -ne 'Win32NT') {
    throw 'Build on Windows x64.'
}
foreach ($program in 'cl.exe', 'link.exe', 'rc.exe', 'rustc', 'rustup', 'cargo', 'node', 'npm.cmd', 'uv') {
    if (!(Get-Command $program -ErrorAction SilentlyContinue)) {
        throw "Missing $program. Start from an x64 Visual Studio developer shell."
    }
}
if ($env:VSCMD_ARG_TGT_ARCH -ne 'x64' -or !$env:WindowsSDKVersion) {
    throw 'The x64 MSVC and Windows SDK environment is required.'
}
if ((node --version) -notmatch '^v24\.' -or (npm.cmd --version) -notmatch '^11\.') {
    throw 'Node.js 24 and npm 11 are required.'
}

Push-Location $native
try {
    if ((rustc -vV) -notcontains "host: $target" -or
        (rustup target list --installed) -notcontains $target) {
        throw "The project requires the $target Rust toolchain."
    }
} finally {
    Pop-Location
}

Push-Location $backend
try {
    Invoke-Checked uv @('sync', '--locked', '--group', 'packaging')
    Invoke-Checked uv @('run', '--locked', '--no-sync', 'python', '-c',
        'import sys; assert sys.version_info[:2] == (3, 13) and sys.maxsize > 2**32')
    Invoke-Checked uv @('run', '--locked', '--no-sync', 'pytest')
    Invoke-Checked uv @('run', '--locked', '--no-sync', 'ruff', 'check', '.')
    Invoke-Checked uv @('run', '--locked', '--no-sync', 'ruff', 'format', '--check', '.')
    Invoke-Checked uv @('run', '--locked', '--no-sync', 'mypy', 'app', 'tests')
    Invoke-Checked uv @('run', '--locked', '--no-sync', 'python', '-m', 'app.export_contracts', '--check')
    Invoke-Checked uv @('run', '--locked', '--no-sync', 'python', '-m', 'PyInstaller',
        '--noconfirm', '--distpath', 'dist/sidecar', '--workpath', 'dist/pyinstaller', 'queryflow-backend.spec')
} finally {
    Pop-Location
}

$binaryFolder = Join-Path $native 'binaries'
New-Item -ItemType Directory -Force -Path $binaryFolder | Out-Null
$stagedSidecar = Join-Path $binaryFolder "queryflow-backend-$target.exe"
Copy-Item -LiteralPath (Join-Path $backend 'dist/sidecar/queryflow-backend.exe') -Destination $stagedSidecar -Force

Push-Location $native
try {
    Invoke-Checked cargo @('fmt', '--check')
    Invoke-Checked cargo @('test', '--locked')
    $previousTestExe = $env:QUERYFLOW_PACKAGED_TEST_EXE
    try {
        $env:QUERYFLOW_PACKAGED_TEST_EXE = $stagedSidecar
        Invoke-Checked cargo @('test', '--locked', 'packaged_sidecar_preserves_protocol_and_owns_the_process_tree',
            '--', '--ignored', '--nocapture')
    } finally {
        $env:QUERYFLOW_PACKAGED_TEST_EXE = $previousTestExe
    }
} finally {
    Pop-Location
}

$buildArguments = @('run', 'tauri', '--', 'build', '--target', $target,
    '--config', 'src-tauri/tauri.production.conf.json')
$configuration = Get-Content -Raw -LiteralPath (Join-Path $native 'tauri.conf.json') | ConvertFrom-Json
$name = $configuration.productName
$version = $configuration.version
$outputName = 'release'
if ($Smoke) {
    $name = 'QueryFlow Phase 1B3 Smoke'
    $version = $SmokeVersion
    $outputName = "smoke-$version"
    $overrides = @{
        identifier = 'io.github.mori2282.queryflow.phase1b3'
        productName = $name
        version = $version
        bundle = @{ windows = @{ nsis = @{ startMenuFolder = $name } } }
    } | ConvertTo-Json -Depth 6
    $overridePath = Join-Path $root "dist/windows/$outputName/smoke.conf.json"
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $overridePath) | Out-Null
    [IO.File]::WriteAllText($overridePath, $overrides)
    $buildArguments += @('--config', $overridePath)
}

Push-Location $frontend
try {
    Invoke-Checked npm.cmd @('ci')
    Invoke-Checked node @('../scripts/export-windows-icon.mjs', '--check')
    Invoke-Checked npm.cmd @('run', 'check')
    # Tauri runs the locked frontend type-check and Vite build via beforeBuildCommand.
    Invoke-Checked npm.cmd ($buildArguments + @('--', '--locked'))
} finally {
    Pop-Location
}

$cargoTarget = if (!$env:CARGO_TARGET_DIR) {
    Join-Path $native 'target'
} elseif ([IO.Path]::IsPathRooted($env:CARGO_TARGET_DIR)) {
    $env:CARGO_TARGET_DIR
} else {
    Join-Path $native $env:CARGO_TARGET_DIR
}
$release = Join-Path $cargoTarget "$target/release"
$output = Join-Path $root "dist/windows/$outputName"
New-Item -ItemType Directory -Force -Path $output | Out-Null
$installName = '{0}_{1}_x64-setup.exe' -f $name, $version
foreach ($artifact in @(
    @{ Path = (Join-Path $release 'queryflow.exe'); Name = 'queryflow.exe' },
    @{ Path = $stagedSidecar; Name = 'queryflow-backend.exe' },
    @{ Path = (Join-Path $release "bundle/nsis/$installName"); Name = $installName }
)) {
    $destination = Join-Path $output $artifact.Name
    Copy-Item -LiteralPath $artifact.Path -Destination $destination -Force
    $file = Get-Item -LiteralPath $destination
    Write-Host "$($file.FullName) ($($file.Length) bytes)"
}
$installer = Join-Path $output $installName
Write-Host "Installer SHA-256: $((Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash)"
