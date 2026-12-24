param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('start', 'stop', 'status')]
    [string]$Action,
    [string]$MysqlBin = $env:DUSHAN_TEST_MYSQL_BIN,
    [string]$RedisServer = $env:DUSHAN_TEST_REDIS_SERVER,
    [ValidateRange(1, 65535)]
    [int]$MysqlPort = 33181,
    [ValidateRange(1, 65535)]
    [int]$RedisPort = 6381,
    [string]$ResourceRoot,
    [int[]]$AllowedRedisDbs = @(0, 13),
    [ValidateRange(1, 3600)]
    [int]$StartupTimeoutSeconds = 180,
    [ValidateRange(1, 300)]
    [int]$StopTimeoutSeconds = 30
)

# Private loopback MySQL and Redis. All state lives below the locked resource root.

$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'resource-common.ps1')

$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
$tempAnchor = [System.IO.Path]::GetFullPath((Join-Path $repoRoot 'Temp'))

function Normalize-ServerPath([string]$RawPath) {
    if ([string]::IsNullOrWhiteSpace($RawPath)) {
        throw 'server INVALID_PATH'
    }
    $trimmed = $RawPath.Trim()
    if ($trimmed -match '^/(?:cygdrive/)?([A-Za-z])(/.*)?$') {
        $drive = $Matches[1].ToUpperInvariant()
        $rest = if ([string]::IsNullOrEmpty($Matches[2])) { '/' } else { $Matches[2] }
        $trimmed = "${drive}:${rest}"
    }
    return [System.IO.Path]::GetFullPath($trimmed).TrimEnd('\', '/')
}

function Resolve-AllowedRedisDbs([int[]]$Values) {
    if ($null -eq $Values -or $Values.Count -eq 0) {
        throw 'Empty -AllowedRedisDbs'
    }
    $seen = [System.Collections.Generic.HashSet[int]]::new()
    $result = New-Object System.Collections.Generic.List[int]
    foreach ($db in $Values) {
        if ($db -lt 0 -or $db -gt 15) {
            throw 'Redis database outside 0..15'
        }
        if (-not $seen.Add($db)) {
            throw 'Duplicate Redis database'
        }
        $result.Add($db)
    }
    return $result.ToArray()
}

$baseDir = Resolve-OwnedResourceRoot `
    -InputRoot $ResourceRoot `
    -WasBound ($PSBoundParameters.ContainsKey('ResourceRoot')) `
    -RepoRoot $repoRoot `
    -TempAnchor $tempAnchor `
    -DefaultLeaf 'test-resources'
$validatedRedisDbs = Resolve-AllowedRedisDbs -Values $AllowedRedisDbs
$mysqlRoot = Join-Path $baseDir 'mysql'
$mysqlDataDir = Join-Path $mysqlRoot 'data'
$mysqlInitMarker = Join-Path $mysqlDataDir 'mysql.ibd'
$mysqlOwner = Join-Path $mysqlDataDir '.dushan-owner.json'
$mysqlInternalPidFile = Join-Path $mysqlRoot 'mysqld.pid'
$redisDir = Join-Path $baseDir 'redis'
$logsDir = Join-Path $baseDir 'logs'
$mysqlInitLog = Join-Path $logsDir 'mysql-init.log'
$mysqlErrorLog = Join-Path $logsDir 'mysql-error.log'
$redisLog = Join-Path $logsDir 'redis.log'
$redisLogRelPath = '../logs/redis.log'
$pidsDir = Join-Path $baseDir 'pids'
$mysqlPidFile = Join-Path $pidsDir 'mysql.pid'
$redisPidFile = Join-Path $pidsDir 'redis.pid'
$locksDir = Join-Path $baseDir 'locks'
$lifecycleLockPath = Join-Path $baseDir 'lifecycle.lock'
$tmpDir = Join-Path $baseDir 'tmp'
$manifestPath = Join-Path $baseDir 'resources.json'

function Start-DetachedDaemon(
    [string]$FilePath,
    [string[]]$Arguments,
    [string]$WorkingDirectory
) {
    if (-not ('DushanDetachedLauncher' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;

public static class DushanDetachedLauncher {
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct STARTUPINFO {
        public int cb;
        public string lpReserved;
        public string lpDesktop;
        public string lpTitle;
        public int dwX;
        public int dwY;
        public int dwXSize;
        public int dwYSize;
        public int dwXCountChars;
        public int dwYCountChars;
        public int dwFillAttribute;
        public int dwFlags;
        public short wShowWindow;
        public short cbReserved2;
        public IntPtr lpReserved2;
        public IntPtr hStdInput;
        public IntPtr hStdOutput;
        public IntPtr hStdError;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct PROCESS_INFORMATION {
        public IntPtr hProcess;
        public IntPtr hThread;
        public int dwProcessId;
        public int dwThreadId;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool CreateProcessW(
        string lpApplicationName,
        string lpCommandLine,
        IntPtr lpProcessAttributes,
        IntPtr lpThreadAttributes,
        bool bInheritHandles,
        uint dwCreationFlags,
        IntPtr lpEnvironment,
        string lpCurrentDirectory,
        ref STARTUPINFO lpStartupInfo,
        out PROCESS_INFORMATION lpProcessInformation
    );

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(IntPtr hObject);

    public static Process Launch(string filePath, string commandLine, string workingDirectory) {
        STARTUPINFO si = new STARTUPINFO();
        si.cb = Marshal.SizeOf(typeof(STARTUPINFO));
        PROCESS_INFORMATION pi;
        const uint CREATE_NEW_PROCESS_GROUP = 0x00000200;
        const uint CREATE_NO_WINDOW = 0x08000000;
        bool ok = CreateProcessW(
            filePath,
            commandLine,
            IntPtr.Zero,
            IntPtr.Zero,
            false,
            CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
            IntPtr.Zero,
            workingDirectory,
            ref si,
            out pi
        );
        if (!ok) {
            int err = Marshal.GetLastWin32Error();
            throw new System.ComponentModel.Win32Exception(err, "CreateProcessW failed for " + filePath);
        }
        CloseHandle(pi.hThread);
        try {
            Process child = Process.GetProcessById(pi.dwProcessId);
            // Pin the managed handle before releasing the launch handle.
            GC.KeepAlive(child.Handle);
            return child;
        } finally {
            CloseHandle(pi.hProcess);
        }
    }
}
'@
    }
    $argString = Join-ProcessArguments $Arguments
    $cmdLine = (Format-ProcessArgument $FilePath) + $(if ($argString -ne '') { ' ' + $argString } else { '' })
    return [DushanDetachedLauncher]::Launch($FilePath, $cmdLine, $WorkingDirectory)
}

function Start-ManagedProcess(
    [string]$FilePath,
    [string[]]$Arguments,
    [string]$WorkingDirectory,
    [string]$TempDirectory,
    [switch]$Wait,
    [switch]$CaptureOutput,
    [int]$TimeoutSeconds = 60
) {
    if ([string]::IsNullOrWhiteSpace($TempDirectory) -or -not (Test-Path -LiteralPath $TempDirectory -PathType Container)) {
        throw 'process INVALID_TEMP_DIRECTORY'
    }
    if (-not $Wait) {
        return Start-DetachedDaemon -FilePath $FilePath -Arguments $Arguments -WorkingDirectory $WorkingDirectory
    }
    return Invoke-ManagedCommand `
        -FilePath $FilePath `
        -Arguments $Arguments `
        -WorkingDirectory $WorkingDirectory `
        -TempDirectory $TempDirectory `
        -CaptureOutput:$CaptureOutput `
        -TimeoutSeconds $TimeoutSeconds
}

function Test-PortInUse([int]$Port) {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $async = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if ($async.AsyncWaitHandle.WaitOne(300) -and $client.Connected) {
            $client.EndConnect($async)
            return $true
        }
    } catch [System.Net.Sockets.SocketException] {
    } finally {
        $client.Dispose()
    }
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
    $started = $false
    try {
        $listener.ExclusiveAddressUse = $true
        $listener.Start()
        $started = $true
        return $false
    } catch [System.Net.Sockets.SocketException] {
        return $true
    } finally {
        if ($started) { $listener.Stop() }
    }
}

function Resolve-MysqlBinaries([string]$InputPath) {
    if ([string]::IsNullOrWhiteSpace($InputPath)) {
        throw 'Missing -MysqlBin or DUSHAN_TEST_MYSQL_BIN'
    }
    if (-not (Test-Path -LiteralPath $InputPath)) {
        throw 'Invalid MySQL path'
    }
    if (Test-Path -LiteralPath $InputPath -PathType Container) {
        $mysqldPath = Join-Path (Resolve-Path -LiteralPath $InputPath).Path 'mysqld.exe'
    } else {
        $mysqldPath = (Resolve-Path -LiteralPath $InputPath).Path
    }
    if (-not (Test-Path -LiteralPath $mysqldPath -PathType Leaf)) {
        throw 'Missing mysqld.exe'
    }
    $mysqld = (Resolve-Path -LiteralPath $mysqldPath).Path
    $binDir = Split-Path -Parent $mysqld
    $mysqlAdmin = Join-Path $binDir 'mysqladmin.exe'
    if (-not (Test-Path -LiteralPath $mysqlAdmin -PathType Leaf)) {
        throw 'Missing mysqladmin.exe'
    }
    $mysqlClient = Join-Path $binDir 'mysql.exe'
    if (-not (Test-Path -LiteralPath $mysqlClient -PathType Leaf)) {
        throw 'Missing mysql.exe'
    }
    $mysqlBaseDir = Split-Path -Parent $binDir
    return [pscustomobject]@{
        BinDir     = $binDir
        BaseDir    = $mysqlBaseDir
        Mysqld     = $mysqld
        MysqlAdmin = $mysqlAdmin
        MysqlClient = $mysqlClient
    }
}

function Resolve-RedisBinaries([string]$InputPath) {
    if ([string]::IsNullOrWhiteSpace($InputPath)) {
        throw 'Missing -RedisServer or DUSHAN_TEST_REDIS_SERVER'
    }
    if (-not (Test-Path -LiteralPath $InputPath)) {
        throw 'Invalid Redis path'
    }
    if (Test-Path -LiteralPath $InputPath -PathType Container) {
        $redisServerPath = Join-Path (Resolve-Path -LiteralPath $InputPath).Path 'redis-server.exe'
    } else {
        $redisServerPath = (Resolve-Path -LiteralPath $InputPath).Path
    }
    if (-not (Test-Path -LiteralPath $redisServerPath -PathType Leaf)) {
        throw 'Missing redis-server.exe'
    }
    $redisServer = (Resolve-Path -LiteralPath $redisServerPath).Path
    $binDir = Split-Path -Parent $redisServer
    $redisCli = Join-Path $binDir 'redis-cli.exe'
    if (-not (Test-Path -LiteralPath $redisCli -PathType Leaf)) {
        throw 'Missing redis-cli.exe'
    }
    return [pscustomobject]@{
        BinDir      = $binDir
        RedisServer = $redisServer
        RedisCli    = $redisCli
    }
}

function Get-ProcessCimIdentity([int]$ProcessId) {
    $cim = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction Stop
    return $cim
}

function New-ProcessTrackingRecord(
    [System.Diagnostics.Process]$Process,
    [string]$Service,
    [string]$RunId,
    [int]$Port,
    [string]$ExecutablePath,
    [string[]]$RequiredArgs
) {
    $startTimeFileTimeUtc = $Process.StartTime.ToFileTimeUtc()
    $startTimeUtc = $Process.StartTime.ToUniversalTime().ToString('o')
    $cim = Get-ProcessCimIdentity -ProcessId $Process.Id
    if ($null -eq $cim) {
        Stop-ResourceOperation "$Service launch MISSING_PROCESS"
    }
    if ([string]::IsNullOrWhiteSpace($cim.CommandLine)) {
        Stop-ResourceOperation "$Service launch MISSING_COMMAND"
    }
    if ([string]::IsNullOrWhiteSpace($cim.ExecutablePath)) {
        Stop-ResourceOperation "$Service launch MISSING_EXECUTABLE"
    }
    $actualExe = [System.IO.Path]::GetFullPath($cim.ExecutablePath)
    $expectedExe = [System.IO.Path]::GetFullPath($ExecutablePath)
    if (-not $actualExe.Equals($expectedExe, [System.StringComparison]::OrdinalIgnoreCase)) {
        Stop-ResourceOperation "$Service launch EXECUTABLE_MISMATCH"
    }
    return [ordered]@{
        schema_version          = 2
        service                 = $Service
        pid                     = [int]$Process.Id
        run_id                  = $RunId
        resource_root           = $baseDir
        port                    = [int]$Port
        executable_path         = $actualExe
        start_time_filetime_utc = [long]$startTimeFileTimeUtc
        start_time_utc          = $startTimeUtc
        command_line            = [string]$cim.CommandLine
        required_args           = @($RequiredArgs)
        created_by_run          = $true
    }
}

function Test-CommandLineMatches([string]$ActualCmdLine, [string]$ExpectedCmdLine, [string[]]$RequiredArgs) {
    $normActual = ($ActualCmdLine.Trim() -replace '/', '\')
    $normExpected = ($ExpectedCmdLine.Trim() -replace '/', '\')
    if (-not $normActual.Equals($normExpected, [System.StringComparison]::OrdinalIgnoreCase)) {
        return $false
    }
    foreach ($arg in $RequiredArgs) {
        $normArg = ($arg -replace '/', '\')
        if ($normArg -notmatch '[\\:]') {
            if ($normActual -inotmatch ('(?:^|\s)"?' + [regex]::Escape($normArg) + '"?(?:\s|$)')) {
                return $false
            }
        } else {
            if ($normActual.IndexOf($normArg, [System.StringComparison]::OrdinalIgnoreCase) -lt 0) {
                return $false
            }
        }
    }
    return $true
}

function New-TrackedResult(
    [string]$State,
    $ProcessId = $null,
    $Process = $null,
    $Record = $null,
    $CommandLine = $null,
    $ExecutablePath = $null,
    $Reason = $null
) {
    return [pscustomobject]@{
        State          = $State
        Pid            = $ProcessId
        Process        = $Process
        Record         = $Record
        CommandLine    = $CommandLine
        ExecutablePath = $ExecutablePath
        Reason         = $Reason
    }
}

function Resolve-ExitedOrUnknown(
    [System.Diagnostics.Process]$Process,
    [int]$ParsedPid,
    $Record,
    [string]$UnknownReason
) {
    $exitedNow = $false
    try {
        $exitedNow = $Process.HasExited
    } catch [System.ComponentModel.Win32Exception], [System.InvalidOperationException] {
        $exitedNow = $false
    }
    $Process.Dispose()
    if ($exitedNow) {
        return New-TrackedResult -State 'exited' -ProcessId $ParsedPid -Record $Record -Reason 'exited'
    }
    return New-TrackedResult -State 'unknown' -ProcessId $ParsedPid -Record $Record -Reason $UnknownReason
}

function Get-TrackedProcess([string]$PidFile, [string]$ExpectedService) {
    Assert-NoReparseInPathOrAncestors -Path $PidFile -Label 'pid'
    if (-not (Test-Path -LiteralPath $PidFile)) {
        return New-TrackedResult -State 'stopped'
    }
    if (-not (Test-Path -LiteralPath $PidFile -PathType Leaf)) {
        throw 'pid INVALID_FILE'
    }
    $raw = ([System.IO.File]::ReadAllText($PidFile, $utf8NoBom)).Trim()
    if ([string]::IsNullOrWhiteSpace($raw)) {
        return New-TrackedResult -State 'unknown' -Reason 'pid EMPTY_RECORD'
    }
    try {
        $record = ConvertFrom-Json -InputObject $raw -ErrorAction Stop
    } catch {
        return New-TrackedResult -State 'unknown' -Reason 'pid INVALID_JSON'
    }
    if (
        $record -isnot [pscustomobject] -or
        ($record.schema_version -isnot [int] -and $record.schema_version -isnot [long]) -or
        $record.schema_version -ne 2 -or $record.service -isnot [string] -or $record.service -cne $ExpectedService -or
        ($record.pid -isnot [int] -and $record.pid -isnot [long]) -or $record.pid -le 0 -or $record.pid -gt [int]::MaxValue -or
        $record.run_id -isnot [string] -or $record.run_id -cnotmatch '^[a-f0-9]{32}$' -or
        ($record.port -isnot [int] -and $record.port -isnot [long]) -or $record.port -lt 1 -or $record.port -gt 65535 -or
        $record.resource_root -isnot [string] -or -not [IO.Path]::IsPathRooted($record.resource_root) -or
        [string]::IsNullOrWhiteSpace([string]$record.executable_path) -or
        $null -eq $record.start_time_filetime_utc -or [long]$record.start_time_filetime_utc -le 0 -or
        [string]::IsNullOrWhiteSpace([string]$record.command_line) -or
        $null -eq $record.required_args -or @($record.required_args).Count -eq 0 -or
        $record.created_by_run -isnot [bool] -or -not $record.created_by_run
    ) {
        return New-TrackedResult -State 'unknown' -Record $record `
            -Reason 'pid INVALID_RECORD'
    }
    $recordedRoot = [System.IO.Path]::GetFullPath([string]$record.resource_root).TrimEnd('\', '/')
    if (-not $recordedRoot.Equals($baseDir, [System.StringComparison]::OrdinalIgnoreCase)) {
        return New-TrackedResult -State 'mismatch' -ProcessId ([int]$record.pid) -Record $record `
            -Reason 'pid ROOT_MISMATCH'
    }

    $parsedPid = [int]$record.pid
    try {
        $proc = [System.Diagnostics.Process]::GetProcessById($parsedPid)
    } catch [System.ArgumentException] {
        return New-TrackedResult -State 'exited' -ProcessId $parsedPid -Record $record -Reason 'exited'
    } catch {
        return New-TrackedResult -State 'unknown' -ProcessId $parsedPid -Record $record `
            -Reason 'pid LOOKUP_FAILED'
    }

    try {
        if ($proc.HasExited) {
            $proc.Dispose()
            return New-TrackedResult -State 'exited' -ProcessId $parsedPid -Record $record -Reason 'exited'
        }
        $actualStartFileTimeUtc = $proc.StartTime.ToFileTimeUtc()
    } catch {
        return Resolve-ExitedOrUnknown -Process $proc -ParsedPid $parsedPid -Record $record `
            -UnknownReason 'pid START_TIME_UNAVAILABLE'
    }

    try {
        $cim = Get-ProcessCimIdentity -ProcessId $parsedPid
    } catch {
        return Resolve-ExitedOrUnknown -Process $proc -ParsedPid $parsedPid -Record $record `
            -UnknownReason 'pid CIM_FAILED'
    }

    if ($null -eq $cim) {
        return Resolve-ExitedOrUnknown -Process $proc -ParsedPid $parsedPid -Record $record `
            -UnknownReason 'pid CIM_MISSING'
    }

    if ([string]::IsNullOrWhiteSpace([string]$cim.CommandLine)) {
        $proc.Dispose()
        return New-TrackedResult -State 'unknown' -ProcessId $parsedPid -Record $record `
            -ExecutablePath ([string]$cim.ExecutablePath) `
            -Reason 'pid COMMAND_UNAVAILABLE'
    }
    if ([string]::IsNullOrWhiteSpace([string]$cim.ExecutablePath)) {
        $proc.Dispose()
        return New-TrackedResult -State 'unknown' -ProcessId $parsedPid -Record $record `
            -CommandLine ([string]$cim.CommandLine) `
            -Reason 'pid EXECUTABLE_UNAVAILABLE'
    }

    if ($actualStartFileTimeUtc -ne [long]$record.start_time_filetime_utc) {
        $proc.Dispose()
        return New-TrackedResult -State 'mismatch' -ProcessId $parsedPid -Record $record `
            -CommandLine ([string]$cim.CommandLine) -ExecutablePath ([string]$cim.ExecutablePath) `
            -Reason 'pid START_TIME_MISMATCH'
    }
    $actualExePath = [System.IO.Path]::GetFullPath([string]$cim.ExecutablePath)
    $expectedExePath = [System.IO.Path]::GetFullPath([string]$record.executable_path)
    if (-not $actualExePath.Equals($expectedExePath, [System.StringComparison]::OrdinalIgnoreCase)) {
        $proc.Dispose()
        return New-TrackedResult -State 'mismatch' -ProcessId $parsedPid -Record $record `
            -CommandLine ([string]$cim.CommandLine) -ExecutablePath $actualExePath `
            -Reason 'pid EXECUTABLE_MISMATCH'
    }
    if (-not (Test-CommandLineMatches -ActualCmdLine ([string]$cim.CommandLine) -ExpectedCmdLine ([string]$record.command_line) -RequiredArgs @($record.required_args))) {
        $proc.Dispose()
        return New-TrackedResult -State 'mismatch' -ProcessId $parsedPid -Record $record `
            -CommandLine ([string]$cim.CommandLine) -ExecutablePath $actualExePath `
            -Reason 'pid COMMAND_MISMATCH'
    }

    return New-TrackedResult -State 'running' -ProcessId $parsedPid -Process $proc -Record $record `
        -CommandLine ([string]$cim.CommandLine) -ExecutablePath $actualExePath
}

function Parse-MysqlAdminVariables([string]$Output) {
    $result = @{}
    foreach ($line in ($Output -split "`r?`n")) {
        if ($line -match '^\|\s*([A-Za-z0-9_]+)\s*\|\s*(.*?)\s*\|$') {
            $result[$Matches[1]] = $Matches[2]
        }
    }
    return $result
}

function Get-LiveMysqlIdentity([string]$MysqlAdminPath, [int]$Port, [string]$TempDirectory, [int]$TimeoutSeconds) {
    try {
        $vars = Start-ManagedProcess -FilePath $MysqlAdminPath `
            -Arguments @('--no-defaults', '--protocol=TCP', '-h', '127.0.0.1', '-P', "$Port", '-u', 'root', 'variables') `
            -WorkingDirectory $mysqlRoot `
            -TempDirectory $TempDirectory `
            -Wait -CaptureOutput -TimeoutSeconds $TimeoutSeconds
    } catch {
        throw [System.IO.IOException]::new('mysql variables EXEC_FAILED')
    }
    if ($vars.ExitCode -ne 0) {
        $code = "mysql variables QUERY_FAILED exit=$($vars.ExitCode)"
        $errorRecord = [System.IO.IOException]::new($code)
        $errorRecord.Data['resource_code'] = $code
        throw $errorRecord
    }
    $map = Parse-MysqlAdminVariables -Output $vars.StdOut
    foreach ($key in @('datadir', 'port', 'server_uuid', 'pid_file')) {
        if (-not $map.ContainsKey($key) -or [string]::IsNullOrWhiteSpace($map[$key])) {
            throw [System.InvalidOperationException]::new('mysql variables MISSING_FIELD')
        }
    }
    return [pscustomobject]@{
        DataDir    = Normalize-ServerPath $map['datadir']
        Port       = [int]$map['port']
        ServerUuid = $map['server_uuid'].Trim()
        PidFile    = Normalize-ServerPath $map['pid_file']
    }
}

function Initialize-MysqlRun([string]$Client, $Identity, [string]$RunId, [DateTime]$Deadline) {
    $uuid = $Identity.ServerUuid
    if ($uuid -cnotmatch '^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$') {
        Stop-ResourceOperation 'mysql identity INVALID_UUID'
    }
    $database = "dushan_test_$RunId"
    $dataHex = [BitConverter]::ToString($utf8NoBom.GetBytes($Identity.DataDir.Replace('\', '/'))).Replace('-', '')
    $pidHex = [BitConverter]::ToString($utf8NoBom.GetBytes($Identity.PidFile.Replace('\', '/'))).Replace('-', '')
    # PREPARE fails on NULL before any DDL. Never reconnect between the check and the write.
    $sql = @"
SET @ddl = IF(@@server_uuid = '$uuid' AND @@port = $($Identity.Port)
    AND HEX(TRIM(TRAILING '/' FROM REPLACE(@@datadir, CHAR(92), '/'))) = '$dataHex'
    AND HEX(REPLACE(@@pid_file, CHAR(92), '/')) = '$pidHex',
    'CREATE TABLE IF NOT EXISTS mysql.dushan_test_run (
        run_id CHAR(32) NOT NULL, instance_id CHAR(36) PRIMARY KEY CHECK (instance_id = ''$uuid'')
    )', NULL);
PREPARE marker FROM @ddl;
EXECUTE marker;
CREATE DATABASE $database CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE VIEW $database.dushan_test_run AS SELECT run_id, instance_id FROM mysql.dushan_test_run WHERE run_id = '$RunId';
INSERT INTO mysql.dushan_test_run (run_id, instance_id) VALUES ('$RunId', @@server_uuid)
    ON DUPLICATE KEY UPDATE run_id = '$RunId';
SELECT run_id, instance_id, @@server_uuid FROM $database.dushan_test_run WHERE (SELECT COUNT(*) FROM mysql.dushan_test_run) = 1;
"@
    $timeout = Get-RemainingTimeoutSeconds -Deadline $Deadline -MaxSeconds 20 -Stage 'mysql marker'
    $result = Invoke-ManagedCommand -FilePath $Client -WorkingDirectory $mysqlRoot `
        -Arguments @('--no-defaults', '--protocol=TCP', '--skip-password', '--skip-reconnect',
                     '-h', '127.0.0.1', '-P', "$($Identity.Port)", '-u', 'root', '-B', '-N', '--raw') `
        -InputText $sql -CaptureOutput -TempDirectory $tmpDir -TimeoutSeconds $timeout
    if ($result.ExitCode -ne 0) {
        Stop-ResourceOperation "mysql marker QUERY_FAILED exit=$($result.ExitCode)"
    }
    if ($result.StdOut.TrimEnd("`r", "`n") -cne "$RunId`t$uuid`t$uuid") {
        Stop-ResourceOperation 'mysql marker MISMATCH'
    }
    return [ordered]@{
        name        = 'mysql'
        resource_root = $baseDir
        url         = "mysql+aiomysql://root@127.0.0.1:$($Identity.Port)/${database}?charset=utf8mb4"
        run_id      = $RunId
        instance_id = $uuid
    }
}

function Parse-RedisInfoServer([string]$Output) {
    $result = @{}
    foreach ($line in ($Output -split "`r?`n")) {
        if ($line -match '^([A-Za-z0-9_]+):(.*)$') {
            $result[$Matches[1]] = $Matches[2].Trim()
        }
    }
    return $result
}

function Invoke-MysqlShutdown(
    [string]$MysqlClientPath,
    [int]$Port,
    [System.Diagnostics.Process]$Process,
    [string]$TempDirectory,
    [string]$ExpectedServerUuid,
    [DateTime]$StopDeadline
) {
    if (-not (Test-Path -LiteralPath $TempDirectory -PathType Container)) {
        throw 'mysql stop INVALID_TEMP_DIRECTORY'
    }
    if ($ExpectedServerUuid -cnotmatch '^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$') {
        throw 'mysql identity UUID_MISMATCH'
    }
    $ownerProcess = $Process
    $expectedDataDir = Normalize-ServerPath $mysqlDataDir
    $expectedPidFile = Normalize-ServerPath $mysqlInternalPidFile
    $proof = @{
        Query = 'SELECT @@datadir, @@port, @@server_uuid, @@pid_file;'
        InputAttempted = $false
        Validate = {
            param($Row, $Client, [int]$ExitWaitMs)
            if ($null -eq $Row) {
                if ($Client.WaitForExit($ExitWaitMs) -and $Client.ExitCode -ne 0) {
                    throw [System.IO.IOException]::new('mysql identity UNREACHABLE')
                }
                Stop-ResourceOperation 'mysql identity INVALID_FIELDS'
            }
            $fields = $Row.Split("`t")
            if ($fields.Count -ne 4) { Stop-ResourceOperation 'mysql identity INVALID_FIELDS' }
            if ($fields[2] -cne $ExpectedServerUuid) { Stop-ResourceOperation 'mysql identity UUID_MISMATCH' }
            if ($fields[1] -cne "$Port") { Stop-ResourceOperation 'mysql identity PORT_MISMATCH' }
            # Do not resolve a relative server path against the caller's working directory.
            $absolute = '^(?:[A-Za-z]:[\\/]|/(?:cygdrive/)?[A-Za-z]/|[\\/]{2})'
            if ($fields[0] -notmatch $absolute -or
                -not (Normalize-ServerPath $fields[0]).Equals($expectedDataDir, [System.StringComparison]::OrdinalIgnoreCase)) {
                Stop-ResourceOperation 'mysql identity DATADIR_MISMATCH'
            }
            if ($fields[3] -notmatch $absolute -or
                -not (Normalize-ServerPath $fields[3]).Equals($expectedPidFile, [System.StringComparison]::OrdinalIgnoreCase)) {
                Stop-ResourceOperation 'mysql identity PID_FILE_MISMATCH'
            }
            if ($ownerProcess.HasExited) { Stop-ResourceOperation 'mysql identity PROCESS_EXITED' }
        }
    }
    try {
        $timeout = Get-RemainingTimeoutSeconds -Deadline $StopDeadline -MaxSeconds 15 -Stage 'mysql shutdown'
        $shutdown = Invoke-ManagedCommand -FilePath $MysqlClientPath -WorkingDirectory $mysqlRoot `
            -Arguments @('--no-defaults', '--protocol=TCP', '--skip-password', '--skip-reconnect', '--unbuffered',
                         '--default-character-set=utf8mb4',
                         '-h', '127.0.0.1', '-P', "$Port", '-u', 'root', '-B', '-N', '--raw') `
            -InputProof $proof -InputText 'SHUTDOWN;' -CaptureOutput -TempDirectory $TempDirectory -TimeoutSeconds $timeout
        if ($shutdown.ExitCode -ne 0) {
            Write-Warning "mysql shutdown RESULT_UNKNOWN exit=$($shutdown.ExitCode)"
        }
    } catch [System.IO.IOException], [System.TimeoutException], [System.ComponentModel.Win32Exception] {
        if (-not $proof.InputAttempted) {
            Write-Warning 'mysql identity UNREACHABLE'
            return
        }
        Write-Warning 'mysql shutdown RESULT_UNKNOWN'
    }
    # Never reconnect or repeat SHUTDOWN, even if the acknowledgement was lost.
    $waitMs = [Math]::Max(0, [Math]::Min(15000, [int]($StopDeadline - [DateTime]::UtcNow).TotalMilliseconds))
    [void]$Process.WaitForExit($waitMs)
}

function Remove-TrackedFileStrict([string]$FilePath, [string]$Label) {
    try {
        Remove-Item -LiteralPath $FilePath -Force -ErrorAction Stop
    } catch {
        throw "$Label tracking DELETE_FAILED"
    }
}

function Remove-RunPid([string]$Path, [string]$Service, [int]$ProcessId, [string]$RunId) {
    $record = Read-ResourceJson -Path $Path
    if ($record.service -cne $Service -or $record.pid -ne $ProcessId -or
        $record.resource_root -ine $baseDir -or $record.run_id -cne $RunId) {
        throw "$Service rollback PID_MISMATCH"
    }
    Remove-TrackedFileStrict -FilePath $Path -Label $Service
}

function Stop-TrackedService(
    [string]$Label,
    [string]$PidFile,
    [string]$ExpectedService,
    [string]$ExpectedRunId,
    [switch]$GracefulMysql,
    [string]$ExpectedMysqlUuid,
    [DateTime]$StopDeadline
) {
    $tracked = Get-TrackedProcess -PidFile $PidFile -ExpectedService $ExpectedService
    try {
        if ([string]$tracked.Record.run_id -cne $ExpectedRunId) {
            throw "$Label stop RUN_MISMATCH"
        }
        if ($tracked.State -eq 'stopped') {
            Write-Output "${Label}: already stopped"
            return
        }
        if ($tracked.State -eq 'unknown' -or $tracked.State -eq 'mismatch') {
            throw "$Label stop OWNERSHIP_FAILED"
        }
        if ($tracked.State -eq 'exited') {
            Write-Output "${Label}: already stopped"
            return
        }

        $proc = $tracked.Process
        if ($GracefulMysql) {
            if (-not (Test-Path -LiteralPath $tmpDir -PathType Container)) {
                throw 'mysql stop INVALID_TEMP_DIRECTORY'
            }
            # Hold this process across the ownership recheck and any forced stop.
            [void]$proc.Handle
            $clientExe = Join-Path (Split-Path -Parent $tracked.ExecutablePath) 'mysql.exe'
            if (Test-Path -LiteralPath $clientExe -PathType Leaf) {
                $recheckBeforeGraceful = Get-TrackedProcess -PidFile $PidFile -ExpectedService $ExpectedService
                try {
                    if ($recheckBeforeGraceful.State -ne 'running' -or $recheckBeforeGraceful.Pid -ne $tracked.Pid) {
                        throw "$Label shutdown OWNERSHIP_FAILED"
                    }
                    Invoke-MysqlShutdown `
                        -MysqlClientPath $clientExe `
                        -Port ([int]$tracked.Record.port) `
                        -Process $proc `
                        -TempDirectory $tmpDir `
                        -ExpectedServerUuid $ExpectedMysqlUuid `
                        -StopDeadline $StopDeadline
                } finally {
                    if ($null -ne $recheckBeforeGraceful.Process) { $recheckBeforeGraceful.Process.Dispose() }
                }
            }
        }

        if (-not $proc.HasExited) {
            $recheckBeforeKill = Get-TrackedProcess -PidFile $PidFile -ExpectedService $ExpectedService
            try {
                if ($recheckBeforeKill.State -eq 'exited') {
                    # Exited before force-stop.
                } elseif ($recheckBeforeKill.State -ne 'running' -or $recheckBeforeKill.Pid -ne $tracked.Pid) {
                    throw "$Label kill OWNERSHIP_FAILED"
                } else {
                    try {
                        if ($GracefulMysql) {
                            $proc.Kill()
                        } else {
                            Stop-Process -Id $recheckBeforeKill.Pid -Force -ErrorAction Stop
                        }
                    } catch {
                        if (-not $proc.HasExited) {
                            throw "$Label kill FAILED"
                        }
                    }
                    $killWaitMs = [Math]::Max(1000, [Math]::Min(10000, [int]($StopDeadline - [DateTime]::UtcNow).TotalMilliseconds))
                    [void]$proc.WaitForExit($killWaitMs)
                }
            } finally {
                if ($null -ne $recheckBeforeKill.Process) { $recheckBeforeKill.Process.Dispose() }
            }
        }
        if (-not $proc.HasExited) {
            throw "$Label stop STILL_RUNNING"
        }
        Write-Output "${Label}: stopped (pid=$($tracked.Pid))"
    } finally {
        if ($null -ne $tracked.Process) { $tracked.Process.Dispose() }
    }
}

function Wait-MysqlReady($Process, $MysqlBinaries, [int]$Port, [DateTime]$OverallDeadline) {
    $stageDeadline = [DateTime]::UtcNow.AddSeconds(60)
    $deadline = if ($OverallDeadline -lt $stageDeadline) { $OverallDeadline } else { $stageDeadline }
    $expectedDataDir = Normalize-ServerPath $mysqlDataDir
    $expectedPidFile = Normalize-ServerPath $mysqlInternalPidFile
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($Process.HasExited) {
            Stop-ResourceOperation "mysql launch EXITED exit=$($Process.ExitCode)"
        }
        $pingTimeout = Get-RemainingTimeoutSeconds -Deadline $deadline -MaxSeconds 10 -Stage 'mysql ping'
        $ping = $null
        try {
            $ping = Start-ManagedProcess -FilePath $MysqlBinaries.MysqlAdmin `
                -Arguments @('--no-defaults', '--protocol=TCP', '-h', '127.0.0.1', '-P', "$Port", '-u', 'root', 'ping') `
                -WorkingDirectory $mysqlRoot `
                -TempDirectory $tmpDir `
                -Wait -CaptureOutput -TimeoutSeconds $pingTimeout
        } catch [System.TimeoutException] {
            if ([DateTime]::UtcNow -ge $deadline) {
                Stop-ResourceOperation 'mysql ping DEADLINE_EXCEEDED'
            }
            if ($Process.HasExited) {
                Stop-ResourceOperation "mysql launch EXITED exit=$($Process.ExitCode)"
            }
        }
        if ($null -ne $ping -and $ping.ExitCode -eq 0) {
            $varsTimeout = Get-RemainingTimeoutSeconds -Deadline $deadline -MaxSeconds 10 -Stage 'mysql identity'
            $live = Get-LiveMysqlIdentity -MysqlAdminPath $MysqlBinaries.MysqlAdmin -Port $Port -TempDirectory $tmpDir -TimeoutSeconds $varsTimeout
            if (-not $live.DataDir.Equals($expectedDataDir, [System.StringComparison]::OrdinalIgnoreCase)) {
                Stop-ResourceOperation 'mysql identity DATADIR_MISMATCH'
            }
            if ($live.Port -ne $Port) {
                Stop-ResourceOperation 'mysql identity PORT_MISMATCH'
            }
            if (-not $live.PidFile.Equals($expectedPidFile, [System.StringComparison]::OrdinalIgnoreCase)) {
                Stop-ResourceOperation 'mysql identity PID_FILE_MISMATCH'
            }
            return $live
        }
        $remainingMs = [int]($deadline - [DateTime]::UtcNow).TotalMilliseconds
        if ($remainingMs -le 0) { break }
        Start-Sleep -Milliseconds ([Math]::Min(500, $remainingMs))
    }
    Stop-ResourceOperation 'mysql ready DEADLINE_EXCEEDED'
}

function Wait-RedisReady($Process, $RedisBinaries, [int]$Port, [DateTime]$OverallDeadline) {
    $stageDeadline = [DateTime]::UtcNow.AddSeconds(30)
    $deadline = if ($OverallDeadline -lt $stageDeadline) { $OverallDeadline } else { $stageDeadline }
    $expectedRedisDir = Normalize-ServerPath $redisDir
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($Process.HasExited) {
            Stop-ResourceOperation "redis launch EXITED exit=$($Process.ExitCode)"
        }
        $pingTimeout = Get-RemainingTimeoutSeconds -Deadline $deadline -MaxSeconds 5 -Stage 'redis ping'
        $ping = $null
        try {
            $ping = Start-ManagedProcess -FilePath $RedisBinaries.RedisCli `
                -Arguments @('--raw', '-h', '127.0.0.1', '-p', "$Port", 'PING') `
                -WorkingDirectory $redisDir `
                -TempDirectory $tmpDir `
                -Wait -CaptureOutput -TimeoutSeconds $pingTimeout
        } catch [System.TimeoutException] {
            if ([DateTime]::UtcNow -ge $deadline) {
                Stop-ResourceOperation 'redis ping DEADLINE_EXCEEDED'
            }
            if ($Process.HasExited) {
                Stop-ResourceOperation "redis launch EXITED exit=$($Process.ExitCode)"
            }
        }
        if ($null -ne $ping -and $ping.ExitCode -eq 0 -and $ping.StdOut.Trim() -eq 'PONG') {
            $dirTimeout = Get-RemainingTimeoutSeconds -Deadline $deadline -MaxSeconds 5 -Stage 'redis config'
            $dirReply = Start-ManagedProcess -FilePath $RedisBinaries.RedisCli `
                -Arguments @('--raw', '-h', '127.0.0.1', '-p', "$Port", 'CONFIG', 'GET', 'dir') `
                -WorkingDirectory $redisDir `
                -TempDirectory $tmpDir `
                -Wait -CaptureOutput -TimeoutSeconds $dirTimeout
            if ($dirReply.ExitCode -ne 0) {
                Stop-ResourceOperation "redis config COMMAND_FAILED exit=$($dirReply.ExitCode)"
            }
            $lines = @($dirReply.StdOut.TrimEnd("`r", "`n") -split "`r?`n")
            if ($lines.Count -ne 2 -or $lines[0] -ne 'dir' -or [string]::IsNullOrWhiteSpace($lines[1])) {
                Stop-ResourceOperation 'redis config INVALID_REPLY'
            }
            $rawDir = $lines[1]
            $normalizedDir = Normalize-ServerPath $rawDir
            if (-not $normalizedDir.Equals($expectedRedisDir, [System.StringComparison]::OrdinalIgnoreCase)) {
                Stop-ResourceOperation 'redis identity DIR_MISMATCH'
            }
            $infoTimeout = Get-RemainingTimeoutSeconds -Deadline $deadline -MaxSeconds 5 -Stage 'redis info'
            $infoReply = Start-ManagedProcess -FilePath $RedisBinaries.RedisCli `
                -Arguments @('--raw', '-h', '127.0.0.1', '-p', "$Port", 'INFO', 'server') `
                -WorkingDirectory $redisDir `
                -TempDirectory $tmpDir `
                -Wait -CaptureOutput -TimeoutSeconds $infoTimeout
            if ($infoReply.ExitCode -ne 0) {
                Stop-ResourceOperation "redis info COMMAND_FAILED exit=$($infoReply.ExitCode)"
            }
            $info = Parse-RedisInfoServer -Output $infoReply.StdOut
            foreach ($field in @('run_id', 'process_id', 'tcp_port')) {
                if (-not $info.ContainsKey($field) -or [string]::IsNullOrWhiteSpace($info[$field])) {
                    Stop-ResourceOperation 'redis info MISSING_FIELD'
                }
            }
            $serverPid = 0
            if (-not [int]::TryParse($info['process_id'], [ref]$serverPid) -or $serverPid -le 0) {
                Stop-ResourceOperation 'redis info INVALID_PID'
            }
            if ([int]$info['tcp_port'] -ne $Port) {
                Stop-ResourceOperation 'redis identity PORT_MISMATCH'
            }
            return [pscustomobject]@{
                RawDir      = $rawDir
                ResolvedDir = $normalizedDir
                RunId       = $info['run_id']
                ServerPid   = $serverPid
                TcpPort     = [int]$info['tcp_port']
            }
        }
        $remainingMs = [int]($deadline - [DateTime]::UtcNow).TotalMilliseconds
        if ($remainingMs -le 0) { break }
        Start-Sleep -Milliseconds ([Math]::Min(250, $remainingMs))
    }
    Stop-ResourceOperation 'redis ready DEADLINE_EXCEEDED'
}

function Read-ManifestStrict($Mysql, $Redis) {
    if ((Test-Path -LiteralPath (Join-Path $baseDir 'containers.json')) -or
        (Test-Path -LiteralPath (Join-Path $baseDir 'docker-cli'))) {
        throw 'single FOREIGN_ROOT'
    }
    if (-not (Test-Path -LiteralPath $manifestPath)) {
        if ($null -ne $Mysql.Record -and $null -ne $Redis.Record -and
            $Mysql.Record.run_id -cne $Redis.Record.run_id) {
            throw 'single RUN_MISMATCH'
        }
        return $null
    }
    $doc = Read-ResourceJson -Path $manifestPath
    Assert-ResourceOwner -Record $doc -Tool 'single' -Root $baseDir
    if ($doc.run_id -cne $Mysql.Record.run_id -or $doc.run_id -cne $Redis.Record.run_id -or
        -not [object]::Equals($doc.mysql_pid, $Mysql.Record.pid) -or -not [object]::Equals($doc.redis_pid, $Redis.Record.pid) -or
        -not [object]::Equals($doc.mysql_port, $Mysql.Record.port) -or -not [object]::Equals($doc.redis_port, $Redis.Record.port) -or
        $doc.mysql_datadir -isnot [string] -or $doc.redis_dir_resolved -isnot [string] -or
        $doc.mysql_pid_file -isnot [string] -or $doc.mysql_server_uuid -isnot [string] -or
        $doc.mysql_datadir -ine $mysqlDataDir -or $doc.redis_dir_resolved -ine $redisDir -or
        $doc.mysql_pid_file -ine $mysqlInternalPidFile -or
        [string]::IsNullOrWhiteSpace($doc.mysql_server_uuid)) {
        throw 'single manifest TRACKING_MISMATCH'
    }
    $config = "redis-$($doc.run_id).conf"
    if ($doc.redis_config -isnot [string] -or $doc.redis_config -cne $config -or
        $config -cnotin $Redis.Record.required_args) {
        throw 'redis config TRACKING_MISMATCH'
    }
    Assert-NoReparseInPathOrAncestors -Path (Join-Path $redisDir $config) -Label 'redis config'
    return $doc
}

function Remove-PreviousRun($Manifest, $Mysql, $Redis) {
    if ($null -ne $Manifest) {
        $config = Join-Path $redisDir $Manifest.redis_config
        if (Test-Path -LiteralPath $config -PathType Leaf) {
            Remove-TrackedFileStrict -FilePath $config -Label 'redis config'
        }
        Remove-TrackedFileStrict -FilePath $manifestPath -Label 'manifest'
    }
    if ($null -ne $Mysql.Record) { Remove-TrackedFileStrict -FilePath $mysqlPidFile -Label 'mysql' }
    if ($null -ne $Redis.Record) { Remove-TrackedFileStrict -FilePath $redisPidFile -Label 'redis' }
}

function Assert-MysqlDataPaths {
    foreach ($path in @($mysqlDataDir, $mysqlInitMarker, $mysqlOwner)) {
        Assert-NoReparseInPathOrAncestors -Path $path -Label 'mysql data'
    }
}

function Assert-MysqlDataOwner {
    Assert-MysqlDataPaths
    if (-not (Test-Path -LiteralPath $mysqlInitMarker -PathType Leaf) -or
        -not (Test-Path -LiteralPath $mysqlOwner -PathType Leaf)) {
        throw 'mysql data MISSING_OWNER'
    }
    $owner = Read-ResourceJson -Path $mysqlOwner
    Assert-ResourceOwner -Record $owner -Tool 'single' -Root $baseDir
}

switch ($Action) {
    'status' {
        $mysqlTracked = Get-TrackedProcess -PidFile $mysqlPidFile -ExpectedService 'mysql'
        $redisTracked = Get-TrackedProcess -PidFile $redisPidFile -ExpectedService 'redis'
        try {
            $statusErrors = New-Object System.Collections.Generic.List[string]
            $manifestObj = $null
            try {
                $manifestObj = Read-ManifestStrict -Mysql $mysqlTracked -Redis $redisTracked
            } catch {
                $statusErrors.Add('manifest INVALID_RECORD')
            }

            if ($mysqlTracked.State -eq 'running') {
                if ($null -eq $manifestObj) {
                    $statusErrors.Add('mysql status MISSING_MANIFEST')
                } else {
                    Write-Output "mysql: running (pid=$($mysqlTracked.Pid), port=$($manifestObj.mysql_port))"
                }
            } elseif ($mysqlTracked.State -eq 'exited') {
                Write-Output "mysql: stopped (exited pid=$($mysqlTracked.Pid))"
            } elseif ($mysqlTracked.State -eq 'stopped') {
                Write-Output 'mysql: stopped'
            } else {
                $statusErrors.Add("mysql: $($mysqlTracked.State) ($($mysqlTracked.Reason))")
            }

            if ($redisTracked.State -eq 'running') {
                if ($null -eq $manifestObj) {
                    $statusErrors.Add('redis status MISSING_MANIFEST')
                } else {
                    Write-Output "redis: running (pid=$($redisTracked.Pid), port=$($manifestObj.redis_port))"
                }
            } elseif ($redisTracked.State -eq 'exited') {
                Write-Output "redis: stopped (exited pid=$($redisTracked.Pid))"
            } elseif ($redisTracked.State -eq 'stopped') {
                Write-Output 'redis: stopped'
            } else {
                $statusErrors.Add("redis: $($redisTracked.State) ($($redisTracked.Reason))")
            }

            if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
                Write-Output "manifest: $manifestPath"
            } else {
                Write-Output "manifest: absent ($manifestPath)"
            }
            if ($statusErrors.Count -gt 0) {
                throw ($statusErrors -join '; ')
            }
        } finally {
            if ($null -ne $mysqlTracked.Process) { $mysqlTracked.Process.Dispose() }
            if ($null -ne $redisTracked.Process) { $redisTracked.Process.Dispose() }
        }
    }
    'stop' {
        if (-not (Test-Path -LiteralPath $baseDir -PathType Container)) {
            Write-Output 'redis: already stopped'
            Write-Output 'mysql: already stopped'
            return
        }
        $lifecycleLock = Enter-LifecycleLock -LockPath $lifecycleLockPath
        try {
            Assert-NoActiveUsageLocks -LocksDir $locksDir -ActionName $Action -BusyPrefix 'single'
            $redisPrecheck = Get-TrackedProcess -PidFile $redisPidFile -ExpectedService 'redis'
            $mysqlPrecheck = Get-TrackedProcess -PidFile $mysqlPidFile -ExpectedService 'mysql'
            try {
                $manifestForStop = Read-ManifestStrict -Mysql $mysqlPrecheck -Redis $redisPrecheck
                if ($redisPrecheck.State -in @('unknown', 'mismatch')) {
                    throw 'redis stop OWNERSHIP_FAILED'
                }
                if ($mysqlPrecheck.State -in @('unknown', 'mismatch')) {
                    throw 'mysql stop OWNERSHIP_FAILED'
                }
            } finally {
                if ($null -ne $redisPrecheck.Process) { $redisPrecheck.Process.Dispose() }
                if ($null -ne $mysqlPrecheck.Process) { $mysqlPrecheck.Process.Dispose() }
            }

            if ($mysqlPrecheck.State -eq 'running' -and -not (Test-Path -LiteralPath $tmpDir -PathType Container)) {
                throw 'mysql stop INVALID_TEMP_DIRECTORY'
            }
            $stopDeadline = [DateTime]::UtcNow.AddSeconds($StopTimeoutSeconds)
            Stop-TrackedService -Label 'mysql' -PidFile $mysqlPidFile -ExpectedService 'mysql' `
                -ExpectedRunId $mysqlPrecheck.Record.run_id -GracefulMysql `
                -ExpectedMysqlUuid $manifestForStop.mysql_server_uuid -StopDeadline $stopDeadline
            Stop-TrackedService -Label 'redis' -PidFile $redisPidFile -ExpectedService 'redis' `
                -ExpectedRunId $redisPrecheck.Record.run_id -StopDeadline $stopDeadline
            Remove-PreviousRun -Manifest $manifestForStop -Mysql $mysqlPrecheck -Redis $redisPrecheck
        } finally {
            $lifecycleLock.Dispose()
        }
    }
    'start' {
        if ($MysqlPort -eq $RedisPort) {
            throw 'single DUPLICATE_PORT'
        }
        $mysqlBins = Resolve-MysqlBinaries $MysqlBin
        $redisBins = Resolve-RedisBinaries $RedisServer

        New-Item -ItemType Directory -Path $baseDir -Force | Out-Null
        $lifecycleLock = Enter-LifecycleLock -LockPath $lifecycleLockPath
        try {
            Assert-NoActiveUsageLocks -LocksDir $locksDir -ActionName $Action -BusyPrefix 'single'
            $mysqlTracked = Get-TrackedProcess -PidFile $mysqlPidFile -ExpectedService 'mysql'
            $redisTracked = Get-TrackedProcess -PidFile $redisPidFile -ExpectedService 'redis'
            try {
                $previousManifest = Read-ManifestStrict -Mysql $mysqlTracked -Redis $redisTracked
                if ($mysqlTracked.State -eq 'running') {
                    throw 'mysql start ALREADY_RUNNING'
                }
                if ($mysqlTracked.State -in @('unknown', 'mismatch')) {
                    throw 'mysql start OWNERSHIP_FAILED'
                }
                if ($redisTracked.State -eq 'running') {
                    throw 'redis start ALREADY_RUNNING'
                }
                if ($redisTracked.State -in @('unknown', 'mismatch')) {
                    throw 'redis start OWNERSHIP_FAILED'
                }
            } finally {
                if ($null -ne $mysqlTracked.Process) { $mysqlTracked.Process.Dispose() }
                if ($null -ne $redisTracked.Process) { $redisTracked.Process.Dispose() }
            }

            if (Test-PortInUse $MysqlPort) {
                throw 'mysql start PORT_IN_USE'
            }
            if (Test-PortInUse $RedisPort) {
                throw 'redis start PORT_IN_USE'
            }

            Assert-MysqlDataPaths
            $initialize = -not (Test-Path -LiteralPath $mysqlInitMarker -PathType Leaf)
            if ($initialize) {
                if ((Test-Path -LiteralPath $mysqlDataDir) -and
                    @(Get-ChildItem -LiteralPath $mysqlDataDir -Force).Count -gt 0) {
                    throw 'mysql data UNOWNED_DIRECTORY'
                }
            } else {
                Assert-MysqlDataOwner
            }
            foreach ($dir in @($mysqlRoot, $redisDir, $logsDir, $pidsDir, $locksDir, $tmpDir)) {
                Assert-NoReparseInPathOrAncestors -Path $dir -Label 'single'
                New-Item -ItemType Directory -Path $dir -Force | Out-Null
            }
            Remove-PreviousRun -Manifest $previousManifest -Mysql $mysqlTracked -Redis $redisTracked

            $overallDeadline = [DateTime]::UtcNow.AddSeconds($StartupTimeoutSeconds)
            $runId = [guid]::NewGuid().ToString('N')
            $previousTemp = @{
                TEMP   = [Environment]::GetEnvironmentVariable('TEMP', 'Process')
                TMP    = [Environment]::GetEnvironmentVariable('TMP', 'Process')
                TMPDIR = [Environment]::GetEnvironmentVariable('TMPDIR', 'Process')
            }
            $mysqlProc = $null
            $mysqlIdentity = $null
            $redisProc = $null
            $redisConfigCreated = $false
            $stage = 'mysql init'
            try {
                [Environment]::SetEnvironmentVariable('TEMP', $tmpDir, 'Process')
                [Environment]::SetEnvironmentVariable('TMP', $tmpDir, 'Process')
                [Environment]::SetEnvironmentVariable('TMPDIR', $tmpDir, 'Process')

                if ($initialize) {
                    Assert-MysqlDataPaths
                    New-Item -ItemType Directory -Path $mysqlDataDir -Force | Out-Null
                    $initArgs = @(
                        '--no-defaults',
                        '--initialize-insecure',
                        "--basedir=$($mysqlBins.BaseDir.TrimEnd('\', '/'))",
                        "--datadir=$($mysqlDataDir.TrimEnd('\', '/'))",
                        "--tmpdir=$($tmpDir.TrimEnd('\', '/'))",
                        "--log-error=$mysqlInitLog"
                    )
                    $initTimeout = Get-RemainingTimeoutSeconds -Deadline $overallDeadline -MaxSeconds 120 -Stage 'mysql init'
                    Assert-MysqlDataPaths
                    $initResult = Start-ManagedProcess -FilePath $mysqlBins.Mysqld `
                        -Arguments $initArgs `
                        -WorkingDirectory $mysqlRoot `
                        -TempDirectory $tmpDir `
                        -Wait -CaptureOutput -TimeoutSeconds $initTimeout
                    if ($initResult.ExitCode -ne 0) {
                        Stop-ResourceOperation "mysql init COMMAND_FAILED exit=$($initResult.ExitCode)"
                    }
                    Assert-MysqlDataPaths
                    if (-not (Test-Path -LiteralPath $mysqlInitMarker -PathType Leaf)) {
                        Stop-ResourceOperation 'mysql init MISSING_DATA'
                    }
                    $owner = @{ tool = 'single'; schema_version = 2; resource_root = $baseDir; run_id = $runId }
                    Write-Utf8FileAtomic -Path $mysqlOwner -Text (ConvertTo-Json -InputObject $owner)
                }

                $mysqldArgs = @(
                    '--no-defaults',
                    "--basedir=$($mysqlBins.BaseDir.TrimEnd('\', '/'))",
                    "--datadir=$($mysqlDataDir.TrimEnd('\', '/'))",
                    "--tmpdir=$($tmpDir.TrimEnd('\', '/'))",
                    '--bind-address=127.0.0.1',
                    "--port=$MysqlPort",
                    '--mysqlx=OFF',
                    "--pid-file=$mysqlInternalPidFile",
                    "--log-error=$mysqlErrorLog"
                )
                $stage = 'mysql launch'
                Assert-MysqlDataOwner
                $mysqlProc = Start-ManagedProcess -FilePath $mysqlBins.Mysqld `
                    -Arguments $mysqldArgs `
                    -WorkingDirectory $mysqlRoot `
                    -TempDirectory $tmpDir
                if ($mysqlProc.HasExited) {
                    Stop-ResourceOperation "mysql launch EXITED exit=$($mysqlProc.ExitCode)"
                }
                $mysqlRecord = New-ProcessTrackingRecord `
                    -Process $mysqlProc `
                    -Service 'mysql' `
                    -RunId $runId `
                    -Port $MysqlPort `
                    -ExecutablePath $mysqlBins.Mysqld `
                    -RequiredArgs @(
                        "--datadir=$($mysqlDataDir.TrimEnd('\', '/'))",
                        "--port=$MysqlPort",
                        "--pid-file=$mysqlInternalPidFile"
                    )
                Write-Utf8FileAtomic -Path $mysqlPidFile -Text ((ConvertTo-Json -InputObject $mysqlRecord -Depth 4) + "`n")
                $mysqlIdentity = Wait-MysqlReady -Process $mysqlProc -MysqlBinaries $mysqlBins -Port $MysqlPort -OverallDeadline $overallDeadline

                $stage = 'redis launch'
                $redisConfName = "redis-$runId.conf"
                $redisConfPath = Join-Path $redisDir $redisConfName
                $redisDirConf = ($redisDir -replace '\\', '/')
                $redisConfContent = @(
                    'bind 127.0.0.1'
                    'protected-mode yes'
                    "port $RedisPort"
                    "dir `"$redisDirConf`""
                    'save ""'
                    'appendonly no'
                    "logfile `"$redisLogRelPath`""
                ) -join "`n"
                Write-Utf8FileAtomic -Path $redisConfPath -Text ($redisConfContent + "`n")

                $redisConfigCreated = $true
                $redisProc = Start-ManagedProcess -FilePath $redisBins.RedisServer `
                    -Arguments @($redisConfName) `
                    -WorkingDirectory $redisDir `
                    -TempDirectory $tmpDir
                if ($redisProc.HasExited) {
                    Stop-ResourceOperation "redis launch EXITED exit=$($redisProc.ExitCode)"
                }
                $redisRecord = New-ProcessTrackingRecord `
                    -Process $redisProc `
                    -Service 'redis' `
                    -RunId $runId `
                    -Port $RedisPort `
                    -ExecutablePath $redisBins.RedisServer `
                    -RequiredArgs @($redisConfName)
                Write-Utf8FileAtomic -Path $redisPidFile -Text ((ConvertTo-Json -InputObject $redisRecord -Depth 4) + "`n")
                $redisIdentity = Wait-RedisReady -Process $redisProc -RedisBinaries $redisBins -Port $RedisPort -OverallDeadline $overallDeadline

                $stage = 'mysql marker'
                Assert-MysqlDataOwner
                if ($mysqlProc.HasExited) { Stop-ResourceOperation 'mysql marker EXITED' }
                $target = Initialize-MysqlRun -Client $mysqlBins.MysqlClient -Identity $mysqlIdentity `
                    -RunId $runId -Deadline $overallDeadline

                $stage = 'single publish'
                $manifest = [ordered]@{
                    tool                          = 'single'
                    redis_config                  = $redisConfName
                    schema_version                = 2
                    run_id                        = $runId
                    instance_id                   = $target.instance_id
                    database_test_urls            = @($target)
                    repo_root                     = $repoRoot
                    resource_root                 = $baseDir
                    lock_dir                      = $locksDir
                    mysql_runtime_type            = 'process'
                    mysql_bin                     = $mysqlBins.BinDir
                    mysql_datadir                 = $mysqlIdentity.DataDir
                    mysql_port                    = [int]$MysqlPort
                    mysql_pid                     = [int]$mysqlProc.Id
                    mysql_pid_file                = $mysqlIdentity.PidFile
                    mysql_server_uuid             = $mysqlIdentity.ServerUuid
                    mysql_process_start_time_utc  = $mysqlRecord.start_time_utc
                    redis_runtime_type            = 'process'
                    redis_dir                     = $redisIdentity.RawDir
                    redis_dir_resolved            = $redisIdentity.ResolvedDir
                    redis_port                    = [int]$RedisPort
                    redis_pid                     = [int]$redisProc.Id
                    redis_server_pid              = [int]$redisIdentity.ServerPid
                    redis_run_id                  = $redisIdentity.RunId
                    redis_process_start_time_utc  = $redisRecord.start_time_utc
                    allowed_redis_dbs             = @($validatedRedisDbs)
                    created_at_utc                = [DateTime]::UtcNow.ToString('o')
                }
                $json = ConvertTo-Json -InputObject $manifest -Depth 4
                Write-Utf8FileAtomic -Path $manifestPath -Text ($json + "`n")
            } catch {
                $failure = $_.Exception.Data['resource_code']
                if ($null -ne $redisProc) {
                    try {
                        if (-not $redisProc.HasExited) {
                            try {
                                Stop-Process -Id $redisProc.Id -Force -ErrorAction Stop
                                [void]$redisProc.WaitForExit(5000)
                            } catch {
                                if (-not $redisProc.HasExited) {
                                    Write-Warning 'redis rollback KILL_FAILED'
                                }
                            }
                        }
                        if ($redisProc.HasExited) {
                            if (Test-Path -LiteralPath $redisPidFile -PathType Leaf) {
                                Remove-RunPid -Path $redisPidFile -Service 'redis' -ProcessId $redisProc.Id -RunId $runId
                            }
                        } else {
                            Write-Warning 'redis rollback STILL_RUNNING'
                        }
                    } catch {
                        Write-Warning 'redis rollback CLEANUP_FAILED'
                    }
                }
                if ($null -ne $mysqlProc) {
                    try {
                        if ($null -ne $mysqlIdentity -and -not $mysqlProc.HasExited) {
                            try {
                                Invoke-MysqlShutdown -MysqlClientPath $mysqlBins.MysqlClient -Port $MysqlPort `
                                    -Process $mysqlProc -TempDirectory $tmpDir -ExpectedServerUuid $mysqlIdentity.ServerUuid `
                                    -StopDeadline ([DateTime]::UtcNow.AddSeconds(15))
                            } catch {
                                Write-Warning 'mysql rollback SHUTDOWN_FAILED'
                            }
                        }
                        if (-not $mysqlProc.HasExited) {
                            try {
                                $mysqlProc.Kill()
                                [void]$mysqlProc.WaitForExit(10000)
                            } catch {
                                if (-not $mysqlProc.HasExited) {
                                    Write-Warning 'mysql rollback KILL_FAILED'
                                }
                            }
                        }
                        if ($mysqlProc.HasExited) {
                            if (Test-Path -LiteralPath $mysqlPidFile -PathType Leaf) {
                                Remove-RunPid -Path $mysqlPidFile -Service 'mysql' -ProcessId $mysqlProc.Id -RunId $runId
                            }
                        } else {
                            Write-Warning 'mysql rollback STILL_RUNNING'
                        }
                    } catch {
                        Write-Warning 'mysql rollback CLEANUP_FAILED'
                    }
                }
                if ($redisConfigCreated -and ($null -eq $redisProc -or $redisProc.HasExited) -and
                    (Test-Path -LiteralPath $redisConfPath -PathType Leaf)) {
                    try {
                        Remove-TrackedFileStrict -FilePath $redisConfPath -Label 'redis config'
                    } catch {
                        Write-Warning 'redis rollback CONFIG_DELETE_FAILED'
                    }
                }
                if ($null -ne $failure) { throw $failure }
                throw "$stage FAILED"
            } finally {
                if ($null -ne $redisProc) { $redisProc.Dispose() }
                if ($null -ne $mysqlProc) { $mysqlProc.Dispose() }
                foreach ($key in $previousTemp.Keys) {
                    [Environment]::SetEnvironmentVariable($key, $previousTemp[$key], 'Process')
                }
            }
            Write-Output "MySQL ready: 127.0.0.1:$MysqlPort"
            Write-Output "Redis ready: 127.0.0.1:$RedisPort"
            Write-Output "manifest: $manifestPath"
            Write-Output "`$env:DUSHAN_SYSTEM_RESOURCES = '$manifestPath'"
        } finally {
            $lifecycleLock.Dispose()
        }
    }
}
