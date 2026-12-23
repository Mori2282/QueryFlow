-- Run against an empty, dedicated QueryFlowTest database on the local QA instance.
SET NOCOUNT ON;
SET XACT_ABORT ON;

IF DB_NAME() <> N'QueryFlowTest'
   OR ISNULL(CONVERT(sysname, SERVERPROPERTY('InstanceName')), N'') <> N'QUERYFLOW_QA'
   OR ISNULL(CONVERT(int, CONNECTIONPROPERTY('local_tcp_port')), 0) <> 14330
   OR NOT EXISTS (
       SELECT 1 FROM sys.dm_exec_connections
       WHERE session_id = @@SPID AND encrypt_option = 'TRUE'
   )
    THROW 51000, 'Expected the encrypted local QA endpoint and its fixture database.', 1;

IF EXISTS (SELECT 1 FROM sys.tables WHERE is_ms_shipped = 0)
   OR SCHEMA_ID(N'qf_fixture') IS NOT NULL
   OR SCHEMA_ID(N'qf_fixture_moved') IS NOT NULL
   OR USER_ID(N'qf_reader') IS NOT NULL
    THROW 51000, 'Fixture database already contains objects.', 1;

DECLARE @reader sysname =
    CONVERT(sysname, SERVERPROPERTY('MachineName')) + N'\QueryFlowQaReader';
IF NOT EXISTS (
    SELECT 1 FROM sys.server_principals WHERE name = @reader AND type = 'U'
)
    THROW 51000, 'Expected the dedicated QA Windows login.', 1;

BEGIN TRANSACTION;
EXEC (N'CREATE SCHEMA [qf_fixture] AUTHORIZATION [dbo]');
EXEC (N'CREATE SCHEMA [qf_fixture_moved] AUTHORIZATION [dbo]');
CREATE TABLE [qf_fixture].[sample] (
    [id] int NOT NULL PRIMARY KEY,
    [amount] int NOT NULL,
    [derived] AS ([amount] + 1)
);
INSERT [qf_fixture].[sample] ([id], [amount]) VALUES (1, 10), (2, 20);
DECLARE @create nvarchar(300) = N'CREATE USER [qf_reader] FOR LOGIN ' + QUOTENAME(@reader);
EXEC (@create);
GRANT SELECT ON OBJECT::[qf_fixture].[sample] TO [qf_reader];
COMMIT TRANSACTION;
