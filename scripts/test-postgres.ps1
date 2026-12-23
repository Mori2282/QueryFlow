param(
    [string]$PostgresBin = 'C:/Program Files/PostgreSQL/17/bin',
    [string]$OpenSsl = 'C:/Program Files/Git/usr/bin/openssl.exe',
    [switch]$Packaged
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'backend/.venv/Scripts/python.exe'
$initdb = Join-Path $PostgresBin 'initdb.exe'
$pgctl = Join-Path $PostgresBin 'pg_ctl.exe'
$psql = Join-Path $PostgresBin 'psql.exe'
foreach ($program in $python, $initdb, $pgctl, $psql, $OpenSsl) {
    if (!(Test-Path -LiteralPath $program -PathType Leaf)) { throw "Required test tool unavailable: $program" }
}

function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$(Split-Path -Leaf $Program) exited with $LASTEXITCODE" }
}

$fixture = New-Item -ItemType Directory -Force -Path (Join-Path $root ('dist/test-postgres-' + [guid]::NewGuid().ToString('N')))
$data = Join-Path $fixture.FullName 'data'
$passwordFile = Join-Path $fixture.FullName 'fixture-password.txt'
$listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
$listener.Start()
try { $port = $listener.LocalEndpoint.Port }
finally { $listener.Stop() }
[IO.File]::WriteAllText($passwordFile, 'fixture-owner' + [Environment]::NewLine)
Invoke-Checked $initdb @('-D', $data, '-U', 'qf_owner', '--auth=scram-sha-256', '--encoding=UTF8', '--no-locale', "--pwfile=$passwordFile")

$config = Join-Path $fixture.FullName 'fixture-tls.cnf'
@'
[req]
distinguished_name = fixture
x509_extensions = tls
prompt = no
[fixture]
CN = localhost
[tls]
subjectAltName = DNS:localhost
basicConstraints = critical,CA:TRUE
keyUsage = critical,digitalSignature,keyEncipherment,keyCertSign
extendedKeyUsage = serverAuth
'@ | Set-Content -LiteralPath $config -Encoding ascii
$certificate = Join-Path $data 'server.crt'
Invoke-Checked $OpenSsl @('req', '-config', $config, '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
    '-keyout', (Join-Path $data 'server.key'), '-out', $certificate)
Add-Content -LiteralPath (Join-Path $data 'postgresql.conf') -Value @"
listen_addresses = '127.0.0.1'
port = $port
ssl = on
"@
'hostssl all all 127.0.0.1/32 scram-sha-256' | Set-Content -LiteralPath (Join-Path $data 'pg_hba.conf') -Encoding ascii

$envNames = @('PGPASSWORD','PGSSLMODE','PGSSLROOTCERT','QUERYFLOW_TEST_POSTGRES_PORT')
$previous = @{}
foreach ($name in $envNames) { $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }

$started = $false
try {
    Invoke-Checked $pgctl @('-D', $data, '-l', (Join-Path $fixture.FullName 'postgres.log'), '-w', 'start')
    $started = $true
    $env:PGPASSWORD = 'fixture-owner'
    $env:PGSSLMODE = 'verify-full'
    $env:PGSSLROOTCERT = $certificate
    $params = @('-X', '-v', 'ON_ERROR_STOP=1', '-h', 'localhost', '-p', "$port", '-U', 'qf_owner', '-d', 'postgres')
    Invoke-Checked $psql ($params + @(
        '-c', "CREATE ROLE qf_reader LOGIN PASSWORD 'fixture-reader'",
        '-c', 'CREATE DATABASE qf_fixture',
        '-c', 'CREATE DATABASE qf_denied',
        '-c', 'REVOKE CONNECT ON DATABASE qf_denied FROM PUBLIC'
    ))
    Invoke-Checked $psql ($params + @('-d', 'qf_fixture', '-c', @'
CREATE SCHEMA inventory;
CREATE SCHEMA restricted;
CREATE SCHEMA audit_shapes;
CREATE SCHEMA r3_shapes;
CREATE TABLE audit_shapes.plain (id INTEGER, derived INTEGER GENERATED ALWAYS AS (id + 1) STORED);
CREATE TABLE r3_shapes.orders (id INTEGER, amount INTEGER);
INSERT INTO r3_shapes.orders VALUES (1, 10), (2, 10), (3, 20);
GRANT USAGE ON SCHEMA r3_shapes TO qf_reader;
GRANT SELECT ON r3_shapes.orders TO qf_reader;
CREATE TABLE audit_shapes.grouped (id INTEGER) PARTITION BY RANGE (id);
CREATE TABLE audit_shapes.segment PARTITION OF audit_shapes.grouped DEFAULT;
CREATE TABLE audit_shapes.root (id INTEGER);
CREATE TABLE restricted.branch () INHERITS (audit_shapes.root);
INSERT INTO audit_shapes.plain (id) VALUES (7);
INSERT INTO audit_shapes.grouped (id) VALUES (19);
GRANT USAGE ON SCHEMA audit_shapes TO qf_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA audit_shapes TO qf_reader;
CREATE TABLE inventory.parent (id INTEGER PRIMARY KEY, label TEXT NOT NULL UNIQUE);
CREATE TABLE inventory.child (id INTEGER, parent_id INTEGER REFERENCES inventory.parent(id), private TEXT);
CREATE INDEX child_parent ON inventory.child (parent_id);
CREATE VIEW inventory.child_view AS SELECT id FROM inventory.child;
CREATE TABLE inventory.invisible (id INTEGER);
CREATE TABLE restricted.secret (id INTEGER);
COMMENT ON COLUMN inventory.parent.label IS 'Synthetic label';
GRANT USAGE ON SCHEMA inventory TO qf_reader;
GRANT SELECT ON inventory.parent, inventory.child_view TO qf_reader;
GRANT SELECT (id, parent_id) ON inventory.child TO qf_reader;
'@))
    $env:QUERYFLOW_TEST_POSTGRES_PORT = "$port"
    Push-Location (Join-Path $root 'backend')
    try { Invoke-Checked $python @('-m', 'pytest', '-q', 'tests/test_connector_postgres.py',
        'tests/test_sql_guard.py::test_canonical_query_on_postgres_tls_fixture',
        'tests/test_guard_targeted_r3.py::test_postgres_original_and_canonical_return_expected_rows') }
    finally { Pop-Location }
    if ($Packaged) {
        Invoke-Checked $python @((Join-Path $root 'scripts/test-connection-sidecar.py'), '--postgres-port', "$port")
    }
} finally {
    foreach ($name in $envNames) { [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process') }
    if ($started) { Invoke-Checked $pgctl @('-D', $data, '-w', '-m', 'fast', 'stop') }
}
