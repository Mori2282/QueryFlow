param(
    [string]$Sidecar = (Join-Path $PSScriptRoot 'queryflow-backend.exe'),
    [string]$EvidencePath = (Join-Path $PSScriptRoot 'qa-acceptance.json')
)

$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId
if ($identity.Name -ne "$env:COMPUTERNAME\QueryFlowQaReader" -or
    $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -or
    !$session -or ![Environment]::UserInteractive) {
    throw 'Open PowerShell in the interactive QueryFlowQaReader desktop.'
}
Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
public static class QueryFlowQaSession {
    [DllImport("wtsapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool WTSQuerySessionInformation(IntPtr handle, int session, int field,
        out IntPtr buffer, out int bytes);
    [DllImport("wtsapi32.dll")]
    private static extern void WTSFreeMemory(IntPtr buffer);
    public static string User(int session) {
        IntPtr buffer;
        int bytes;
        if (!WTSQuerySessionInformation(IntPtr.Zero, session, 5, out buffer, out bytes))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        try { return Marshal.PtrToStringUni(buffer); }
        finally { WTSFreeMemory(buffer); }
    }
}
'@
if ([QueryFlowQaSession]::User($session) -ne 'QueryFlowQaReader') {
    throw 'The Windows desktop session belongs to a different account.'
}
$binary = Get-Item -LiteralPath $Sidecar
if ($binary.Name -ne 'queryflow-backend.exe' -or $binary.PSIsContainer) {
    throw 'Expected the packaged queryflow-backend.exe.'
}

function Test-QaReader {
    Add-Type -AssemblyName System.Data
    $dsn = 'Driver={ODBC Driver 18 for SQL Server};Server=tcp:127.0.0.1,14330;Database=QueryFlowTest;Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=no;ConnectRetryCount=0;LoginTimeout=8'
    $connection = [System.Data.Odbc.OdbcConnection]::new($dsn)
    try {
        $connection.Open()
        $command = $connection.CreateCommand()
        try {
            $command.CommandTimeout = 8
            $command.CommandText = @'
SELECT CASE WHEN DB_NAME() = N'QueryFlowTest'
 AND CONVERT(sysname, SERVERPROPERTY('InstanceName')) = N'QUERYFLOW_QA'
 AND CONVERT(int, CONNECTIONPROPERTY('local_tcp_port')) = 14330
 AND CURRENT_USER = N'qf_reader'
 AND IS_SRVROLEMEMBER('sysadmin') = 0 AND IS_MEMBER('db_owner') = 0
 AND IS_MEMBER('db_datawriter') = 0 AND IS_MEMBER('db_ddladmin') = 0
 AND HAS_PERMS_BY_NAME(N'qf_fixture.sample', N'OBJECT', N'SELECT') = 1
 AND HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CONTROL') = 0
 AND HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CREATE TABLE') = 0
 AND NOT EXISTS (
   SELECT 1 FROM sys.fn_my_permissions(N'qf_fixture.sample', N'OBJECT')
   WHERE permission_name NOT IN (N'SELECT', N'VIEW DEFINITION')
 )
 THEN 1 ELSE 0 END
'@
            if ([int]$command.ExecuteScalar() -ne 1) { throw 'Unexpected SQL principal or permissions.' }
            $command.CommandText = @'
SELECT CASE WHEN COUNT_BIG(*) = 2 AND SUM([amount]) = 30 THEN 1 ELSE 0 END
FROM [qf_fixture].[sample]
'@
            if ([int]$command.ExecuteScalar() -ne 1) { throw 'Unexpected synthetic dataset.' }
        } finally { $command.Dispose() }
    } catch {
        $cause = $_.Exception.GetBaseException()
        if ($cause -is [System.Data.Odbc.OdbcException]) {
            $states = $cause.Errors | ForEach-Object { "$($_.SQLState)/$($_.NativeError)" }
            throw "Reader ODBC rejected the connection. SQLSTATE/native $($states -join ', ')."
        }
        throw
    } finally { $connection.Dispose() }
}

function Invoke-QaSidecar([string]$DataDirectory) {
    $process = [Diagnostics.Process]::new()
    $process.StartInfo.FileName = $binary.FullName
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.RedirectStandardInput = $true
    $process.StartInfo.RedirectStandardOutput = $true
    $process.StartInfo.RedirectStandardError = $true
    $process.StartInfo.CreateNoWindow = $true
    $process.StartInfo.EnvironmentVariables['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    if (!$process.Start()) { throw 'Packaged sidecar did not start.' }
    $stderr = $process.StandardError.ReadToEndAsync()
    try {
        $bytes = New-Object byte[] 32
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        $token = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
        $startup = @{ version = 2; token = $token; app_version = '0.2.3'; data_dir = $DataDirectory }
        $process.StandardInput.WriteLine(($startup | ConvertTo-Json -Compress))
        $process.StandardInput.Flush()
        $reply = $process.StandardOutput.ReadLineAsync()
        if (!$reply.Wait(20000) -or !$reply.Result) { throw 'Missing packaged startup frame.' }
        $port = [int](ConvertFrom-Json -InputObject $reply.Result).port
        if ($port -lt 1 -or $port -gt 65535) { throw 'Invalid packaged loopback port.' }

        function Invoke-QaRequest([string]$Method, [string]$Path, $Body = $null) {
            $request = @{
                Method = $Method
                Uri = "http://127.0.0.1:$port$Path"
                Headers = @{ Authorization = "Bearer $token" }
                TimeoutSec = 4
                UseBasicParsing = $true
                MaximumRedirection = 0
            }
            if ($null -ne $Body) {
                $request.ContentType = 'application/json'
                $request.Body = $Body | ConvertTo-Json -Depth 8 -Compress
            }
            try { Invoke-RestMethod @request } catch { throw "Sidecar request failed for $Method $Path." }
        }

        $until = [DateTime]::UtcNow.AddSeconds(10)
        do {
            try { $health = Invoke-QaRequest GET '/health' } catch { Start-Sleep -Milliseconds 100 }
        } until ($health.status -eq 'ok' -or [DateTime]::UtcNow -ge $until)
        if ($health.status -ne 'ok') { throw 'Packaged health check timed out.' }

        $profile = Invoke-QaRequest POST '/api/v1/connection-profiles' @{
            settings = @{
                kind = 'sql_server'; name = 'SQL Server QA fixture'; timeout_seconds = 8
                auth = 'integrated'; tls = 'full'; host = '127.0.0.1'; port = 14330
                database = 'QueryFlowTest'
            }
        }
        $id = [guid]$profile.id
        if ($id -eq [guid]::Empty) { throw 'Missing synthetic profile identifier.' }
        $route = "/api/v1/connection-profiles/$id"
        $null = Invoke-QaRequest POST "$route/probe" @{ revision = 1 }
        $until = [DateTime]::UtcNow.AddSeconds(15)
        do {
            $probe = Invoke-QaRequest GET "$route/probe"
            if ($probe.status -eq 'finished') { break }
            Start-Sleep -Milliseconds 100
        } until ([DateTime]::UtcNow -ge $until)
        if ($probe.result.code -ne 'ok') {
            throw "Packaged ODBC probe failed. State $($probe.status), code $($probe.result.code)."
        }

        $null = Invoke-QaRequest POST "$route/catalog" @{ revision = 1; schema_name = 'qf_fixture'; consent = $true }
        $until = [DateTime]::UtcNow.AddSeconds(15)
        do {
            $catalog = Invoke-QaRequest GET "$route/catalog"
            if ($catalog.status -in @('ready', 'failed')) { break }
            Start-Sleep -Milliseconds 100
        } until ([DateTime]::UtcNow -ge $until)
        if ($catalog.status -ne 'ready') {
            throw "Packaged schema refresh failed. State $($catalog.status), code $($catalog.code)."
        }
        $metadata = $catalog.snapshot.metadata
        $tables = @($metadata.relations)
        if ($metadata.partial -or $metadata.database -ne 'QueryFlowTest' -or
            $metadata.schema_name -ne 'qf_fixture' -or $tables.Count -ne 1 -or
            $tables[0].name -ne 'sample' -or $tables[0].dependency -ne 'standalone') {
            throw 'Unexpected synthetic catalog.'
        }
        $columns = $tables[0].columns
        if ($columns.Count -ne 3 -or
            @($columns | Where-Object { $_.name -in @('id', 'amount') -and $_.origin -eq 'stored' }).Count -ne 2 -or
            @($columns | Where-Object { $_.name -eq 'derived' -and $_.origin -eq 'computed' }).Count -ne 1) {
            throw 'Unexpected synthetic column provenance.'
        }
        $scope = Invoke-QaRequest PUT "$route/catalog/scope" @{
            version = $catalog.snapshot.version
            scope_revision = $catalog.snapshot.scope_revision
            selection = @(@{ relation = 'sample'; columns = @('id', 'amount', 'derived') })
        }
        if ($scope.snapshot.source_id -ne $profile.id -or $scope.snapshot.selection.Count -ne 1) {
            throw 'Packaged scope was not saved.'
        }
        $snapshot = $scope.snapshot
    } finally {
        $process.StandardInput.Close()
        try {
            if (!$process.WaitForExit(10000)) {
                $process.Kill()
                $process.WaitForExit()
                throw 'Packaged sidecar failed to shut down normally.'
            }
            if ($process.ExitCode -ne 0) { throw "Packaged sidecar exit code $($process.ExitCode)." }
        } finally { $process.Dispose() }
    }
    return $snapshot
}

$destination = [IO.Path]::GetFullPath($EvidencePath)
if (Test-Path -LiteralPath $destination) { throw 'Choose an unused path for the acceptance evidence.' }
$tempRoot = Get-Item -LiteralPath ([IO.Path]::GetTempPath())
$workspace = New-Item -ItemType Directory -Path (Join-Path $tempRoot.FullName ("QueryFlowSqlServerQA-" + [guid]::NewGuid().ToString('N')))
try {
    Test-QaReader
    Write-Output 'PASS: TLS and limited reader on QueryFlowTest, two rows, sum 30.'
    $snapshots = @(
        for ($run = 1; $run -le 2; $run++) {
            Invoke-QaSidecar (Join-Path $workspace.FullName "sidecar-$run")
        }
    )
    if ($snapshots.Count -ne 2 -or $snapshots[0].source_id -eq $snapshots[1].source_id) {
        throw 'Expected two independently created sidecar profiles.'
    }
    $json = @{
        completed_at_utc = [DateTime]::UtcNow.ToString('o')
        sidecar_sha256 = (Get-FileHash -LiteralPath $binary.FullName).Hash.ToLowerInvariant()
        tls_reader_ok = $true
        snapshots = $snapshots
    } | ConvertTo-Json -Depth 20
    $output = [IO.File]::Open($destination, [IO.FileMode]::CreateNew)
    try {
        $payload = [Text.Encoding]::UTF8.GetBytes($json)
        $output.Write($payload, 0, $payload.Length)
    } finally { $output.Dispose() }
    Write-Output 'PASS: Two packaged sidecar boots, ODBC probes, catalogs, scopes and clean shutdowns.'
    Write-Output "Evidence saved to $destination"
} finally {
    $resolved = Get-Item -LiteralPath $workspace.FullName
    if ($resolved -and $resolved.Parent.FullName -eq $tempRoot.FullName -and
        $resolved.Name -match '^QueryFlowSqlServerQA-[0-9a-f]{32}$' -and
        !($resolved.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        Remove-Item -LiteralPath $resolved.FullName -Recurse -Force
    }
}
