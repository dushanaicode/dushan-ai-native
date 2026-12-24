param(
    [Parameter(Mandatory = $true)][ValidateSet('start', 'stop', 'status')][string]$Action,
    [string[]]$Databases = @('postgresql', 'opengauss', 'kingbase', 'tidb', 'oceanbase', 'dm'),
    [string]$ResourceRoot,
    [string]$MysqlBin,
    [string]$SystemResources,
    [string]$WslDistro,
    [ValidateRange(1, 3600)][int]$StartupTimeoutSeconds = 420
)

# Ephemeral containers use tmpfs. Only tracking, local credentials and locks survive a run.

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'resource-common.ps1')

$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
$tempAnchor = [System.IO.Path]::GetFullPath((Join-Path $repo 'Temp'))

function Get-ScopeId([string]$RootPath) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = $utf8NoBom.GetBytes($RootPath.ToLowerInvariant())
        $hash = $sha.ComputeHash($bytes)
        return (-join ($hash[0..5] | ForEach-Object { $_.ToString('x2') }))
    } finally {
        $sha.Dispose()
    }
}

$run = Resolve-OwnedResourceRoot `
    -InputRoot $ResourceRoot `
    -WasBound ($PSBoundParameters.ContainsKey('ResourceRoot')) `
    -RepoRoot $repo `
    -TempAnchor $tempAnchor `
    -DefaultLeaf 'multidb'
$scopeId = Get-ScopeId -RootPath $run
$linuxRepo = '/mnt/' + $repo.Substring(0, 1).ToLowerInvariant() + ($repo.Substring(2) -replace '\\', '/')
$linuxRun = '/mnt/' + $run.Substring(0, 1).ToLowerInvariant() + ($run.Substring(2) -replace '\\', '/')
$linuxTools = $linuxRepo + '/dushan-test/tools/test-resources/multidb'
$manifest = Join-Path $run 'resources.json'
$trackingPath = Join-Path $run 'containers.json'
$locksDir = Join-Path $run 'locks'
$lifecycleLockPath = Join-Path $run 'lifecycle.lock'
$dockerCliDir = Join-Path $run 'docker-cli'
$resolvedWslDistro = if ($PSBoundParameters.ContainsKey('WslDistro')) {
    if ([string]::IsNullOrWhiteSpace($WslDistro)) {
        throw 'Empty -WslDistro'
    }
    $WslDistro.Trim()
} elseif ($null -ne [Environment]::GetEnvironmentVariable('DUSHAN_WSL_DISTRO')) {
    $envDistro = [Environment]::GetEnvironmentVariable('DUSHAN_WSL_DISTRO')
    if ([string]::IsNullOrWhiteSpace($envDistro)) {
        throw 'Empty DUSHAN_WSL_DISTRO'
    }
    $envDistro.Trim()
} else {
    'Ubuntu-24.04'
}

function New-DatabasePassword([string]$Special) {
    $bytes = [byte[]]::new(14)
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
        return 'Aa3' + $Special + [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    } finally {
        $rng.Dispose()
    }
}

$password = New-DatabasePassword '@'
$urlPassword = [Uri]::EscapeDataString($password)
$dmPassword = New-DatabasePassword '_'
$obPassword = New-DatabasePassword ''
$tidbPassword = New-DatabasePassword ''
$docker = @('-d', $resolvedWslDistro, '-u', 'root', '--exec', 'env', "TMPDIR=$linuxRun", "TEMP=$linuxRun", "TMP=$linuxRun", 'docker', '--config', "$linuxRun/docker-cli")
$common = @('--read-only', '--log-driver', 'none', '--tmpfs', '/tmp:rw,exec')

$specs = [ordered]@{
    postgresql = @{
        Port = 35432
        Args = @('--tmpfs', '/var/lib/postgresql/data:rw,size=2g,uid=999,gid=999', '--tmpfs', '/var/run/postgresql:rw,uid=999,gid=999',
                 '-e', "POSTGRES_PASSWORD=$password", '-e', 'POSTGRES_DB=native', '-p', '127.0.0.1:35432:5432', 'local/dushan-pgvector:0.8.6-pg17.11')
        Ready = @('pg_isready', '-U', 'postgres', '-d', 'native')
        VerifyReady = @('psql', '-U', 'postgres', '-d', 'native', '-c', 'SELECT 1')
        Url = "postgresql+asyncpg://postgres:$urlPassword@127.0.0.1:35432/native"
    }
    opengauss = @{
        Port = 35433
        Args = @('--cap-add', 'SYS_NICE', '--shm-size', '1g', '--tmpfs', '/var/lib/opengauss:rw,size=3g', '--tmpfs', '/var/run/opengauss:rw',
                 '-e', "GS_PASSWORD=$password", '-p', '127.0.0.1:35433:5432', 'opengauss:6.0.5')
        Ready = @('su', '-', 'omm', '-c', 'gsql -d postgres -p 5432 -c "SELECT 1"')
        Init = @('su', '-', 'omm', '-c', "gsql -d postgres -p 5432 -c `"CREATE DATABASE native OWNER gaussdb DBCOMPATIBILITY 'PG'`"")
        VerifyReady = @('su', '-', 'omm', '-c', 'gsql -d native -p 5432 -c "SELECT 1"')
        Url = "opengauss+asyncpg://gaussdb:$urlPassword@127.0.0.1:35433/native"
    }
    kingbase = @{
        Port = 35434
        Args = @('--shm-size', '1g', '--tmpfs', '/kb:rw,exec,size=4g,uid=1000,gid=1000',
                 '--mount', "type=bind,src=$linuxTools/kingbase-start.sh,dst=/kb-start.sh,readonly", '--entrypoint', '/bin/bash',
                 '-e', "DB_PASSWORD=$password", '-e', 'DB_MODE=pg', '-e', 'DB_USER=kingbase', '-p', '127.0.0.1:35434:54321',
                 'kingbase_v009r001c010b0004_single_x86:v1', '/kb-start.sh')
        Ready = @('bash', '-c', 'echo > /dev/tcp/127.0.0.1/54321')
        Init = @('bash', '-c', 'LD_LIBRARY_PATH=/kb/kingbase/lib /kb/kingbase/bin/ksql -U kingbase -d test -p 54321 -c "CREATE DATABASE native"')
        VerifyReady = @('bash', '-c', 'LD_LIBRARY_PATH=/kb/kingbase/lib /kb/kingbase/bin/ksql -U kingbase -d native -p 54321 -c "SELECT 1"')
        Url = "kingbase+asyncpg://kingbase:$urlPassword@127.0.0.1:35434/native"
    }
    tidb = @{
        Port = 34000
        IdentityQuery = "SELECT CONCAT(@@hostname, '|', @@server_uuid);"
        Args = @('--tmpfs', '/data:rw,size=3g', '-e', 'GOMEMLIMIT=1GiB', '-p', '127.0.0.1:34000:4000', 'pingcap/tidb:v8.5.3',
                 '--store=unistore', '--path=/data', '--host=0.0.0.0', '-P', '4000', '--status=10080', '--log-slow-query=/tmp/tidb-slow.log')
        Url = "mysql+aiomysql://root:$tidbPassword@127.0.0.1:34000/native?charset=utf8mb4"
    }
    oceanbase = @{
        Port = 32881
        Args = @('--ulimit', 'nofile=65536:65536', '--ulimit', 'stack=-1:-1', '--tmpfs', '/root/ob:rw,exec,size=12g', '--tmpfs', '/obhome:rw,exec,size=3g',
                 '--tmpfs', '/run:rw', '--tmpfs', '/var/run:rw',
                 '--mount', "type=bind,src=$linuxTools/oceanbase-init.sql,dst=/etc/native-init/010-native.sql,readonly",
                 '--mount', "type=bind,src=$linuxTools/oceanbase-start.sh,dst=/ob-start.sh,readonly", '--entrypoint', '/bin/bash',
                 '-e', 'MODE=mini', '-e', 'OB_MEMORY_LIMIT=6G', '-e', 'OB_SYSTEM_MEMORY=1G', '-e', 'OB_DATAFILE_SIZE=3G', '-e', 'OB_LOG_DISK_SIZE=4G',
                 '-e', 'OB_TENANT_MEMORY_SIZE=2G', '-e', 'OB_TENANT_LOG_DISK_SIZE=2G', '-e', 'OB_TENANT_MIN_CPU=1', '-e', 'OB_TENANT_INIT_SQL_DIR=/etc/native-init',
                 '-e', "OB_TENANT_PASSWORD=$obPassword", '-e', "OB_SYS_PASSWORD=$obPassword", '-p', '127.0.0.1:32881:2881',
                 'oceanbase/oceanbase-ce:4.3.5.4-104000042025090916', '/ob-start.sh')
        # Increase the mini image's resource unit before loading the full schema.
        Ready = @('bash', '-c', 'obclient -h127.1 -P2881 -uroot@test -p"$OB_TENANT_PASSWORD" -e "SELECT 1"')
        Init = @('bash', '-c', 'obclient -h127.1 -P2881 -uroot@sys -p"$OB_SYS_PASSWORD" -e "ALTER RESOURCE UNIT test_unit MEMORY_SIZE = 3221225472"')
        VerifyReady = @('bash', '-c', 'obclient -h127.1 -P2881 -uroot@test -p"$OB_TENANT_PASSWORD" -D native -e "SELECT 1"')
        Url = "oceanbase+aiomysql://root%40test:$obPassword@127.0.0.1:32881/native?charset=utf8mb4"
    }
    # The local DM8 image installs disql under DM_HOME.
    dm = @{
        Port = 35236
        Args = @('--tmpfs', '/dmdata:rw,size=2g,uid=1000,gid=1000', '--tmpfs', '/opt/dmdbms/log:rw,uid=1000,gid=1000',
                 '-e', "DM_PASSWORD=$dmPassword", '-p', '127.0.0.1:35236:5236', 'local/dushan-dm8:20260710')
        Ready = @('bash', '-c', 'echo > /dev/tcp/127.0.0.1/5236')
        VerifyReady = @('bash', '-c', 'set -o pipefail; printf "SELECT 1 AS READY FROM DUAL;\nEXIT;\n" | "$DM_HOME/bin/disql" -S "SYSDBA/$DM_PASSWORD@127.0.0.1:5236" | grep -E "^[[:space:]]*(1[[:space:]]+)?1[[:space:]]*$"')
        Url = "dm+dushan_async://SYSDBA:$dmPassword@127.0.0.1:35236?connection_timeout=10"
    }
}

function Resolve-MysqlClientForTidb(
    [string]$MysqlBinValue,
    [bool]$MysqlBinWasBound,
    [string]$SystemResourcesValue,
    [bool]$SystemResourcesWasBound
) {
    $candidateBin = $null
    if ($MysqlBinWasBound) {
        if ([string]::IsNullOrWhiteSpace($MysqlBinValue)) {
            throw 'Empty -MysqlBin'
        }
        $candidateBin = $MysqlBinValue.Trim()
    } elseif ($null -ne [Environment]::GetEnvironmentVariable('DUSHAN_TEST_MYSQL_BIN')) {
        $envMysqlBin = [Environment]::GetEnvironmentVariable('DUSHAN_TEST_MYSQL_BIN')
        if ([string]::IsNullOrWhiteSpace($envMysqlBin)) {
            throw 'Empty DUSHAN_TEST_MYSQL_BIN'
        }
        $candidateBin = $envMysqlBin.Trim()
    } else {
        $manifestCandidate = $null
        if ($SystemResourcesWasBound) {
            if ([string]::IsNullOrWhiteSpace($SystemResourcesValue)) {
                throw 'Empty -SystemResources'
            }
            $manifestCandidate = $SystemResourcesValue.Trim()
        } elseif ($null -ne [Environment]::GetEnvironmentVariable('DUSHAN_SYSTEM_RESOURCES')) {
            $envSysRes = [Environment]::GetEnvironmentVariable('DUSHAN_SYSTEM_RESOURCES')
            if ([string]::IsNullOrWhiteSpace($envSysRes)) {
                throw 'Empty DUSHAN_SYSTEM_RESOURCES'
            }
            $manifestCandidate = $envSysRes.Trim()
        } else {
            $defaultManifest = Join-Path $tempAnchor 'test-resources\resources.json'
            if (Test-Path -LiteralPath $defaultManifest -PathType Leaf) {
                $manifestCandidate = $defaultManifest
            }
        }
        if ($null -ne $manifestCandidate) {
            if (-not (Test-Path -LiteralPath $manifestCandidate -PathType Leaf)) {
                throw 'Missing system manifest'
            }
            $sysManifest = Read-ResourceJson -Path $manifestCandidate
            if ($null -eq $sysManifest -or [string]::IsNullOrWhiteSpace([string]$sysManifest.mysql_bin)) {
                throw 'System manifest missing mysql_bin'
            }
            $candidateBin = [string]$sysManifest.mysql_bin
        }
    }
    if ([string]::IsNullOrWhiteSpace($candidateBin)) {
        throw 'tidb requires mysql.exe via -MysqlBin or -SystemResources'
    }
    if (-not (Test-Path -LiteralPath $candidateBin)) {
        throw 'Invalid MySQL client path'
    }
    $mysqlExe = if (Test-Path -LiteralPath $candidateBin -PathType Container) {
        Join-Path (Resolve-Path -LiteralPath $candidateBin).Path 'mysql.exe'
    } else {
        (Resolve-Path -LiteralPath $candidateBin).Path
    }
    if (-not (Test-Path -LiteralPath $mysqlExe -PathType Leaf)) {
        throw 'tidb missing mysql.exe'
    }
    return $mysqlExe
}

function Invoke-ExternalCommand(
    [string]$FileName,
    [string[]]$Arguments,
    [int]$TimeoutSeconds = 60,
    [string]$InputText,
    [string]$MysqlPassword,
    [hashtable]$InputProof
) {
    try {
        $resolvedCommand = Get-Command -Name $FileName -CommandType Application -ErrorAction Stop | Select-Object -First 1
        $tempForCmd = if (Test-Path -LiteralPath $run -PathType Container) { $run } else { '' }
        return Invoke-ManagedCommand `
            -FilePath $resolvedCommand.Source `
            -Arguments $Arguments `
            -WorkingDirectory $repo `
            -TempDirectory $tempForCmd `
            -InputText $InputText -MysqlPassword $MysqlPassword -InputProof $InputProof `
            -CaptureOutput `
            -TimeoutSeconds $TimeoutSeconds
    } catch [System.TimeoutException] {
        throw [System.TimeoutException]::new('command TIMEOUT')
    } catch {
        if ($_.Exception.Data.Contains('resource_code')) { throw }
        Stop-ResourceOperation 'command EXEC_FAILED'
    }
}

function Invoke-Docker([string[]]$DockerArgs, [int]$TimeoutSeconds = 60, [string]$InputText) {
    return Invoke-ExternalCommand -FileName 'wsl' -Arguments (@($docker) + @($DockerArgs)) `
        -TimeoutSeconds $TimeoutSeconds -InputText $InputText
}

function Get-ContainerName([string]$DbName) {
    return "dushan-multidb-$scopeId-$DbName"
}

function Read-TrackingMap {
    $map = [ordered]@{}
    if ((Test-Path -LiteralPath (Join-Path $run 'pids')) -or
        (Test-Path -LiteralPath (Join-Path $run 'mysql')) -or
        (Test-Path -LiteralPath (Join-Path $run 'redis'))) {
        throw 'multidb FOREIGN_ROOT'
    }
    if (-not (Test-Path -LiteralPath $trackingPath)) { return $map }
    $parsed = Read-ResourceJson -Path $trackingPath
    if ($parsed.tool -isnot [string] -or $parsed.tool -cne 'multidb' -or
        ($parsed.schema_version -isnot [int] -and $parsed.schema_version -isnot [long]) -or $parsed.schema_version -ne 2 -or
        $parsed.resource_root -isnot [string] -or -not [IO.Path]::IsPathRooted($parsed.resource_root) -or
        [IO.Path]::GetFullPath($parsed.resource_root).TrimEnd('\', '/') -ine $run -or
        $parsed.scope_id -isnot [string] -or $parsed.scope_id -cne $scopeId -or $parsed.containers -isnot [pscustomobject]) {
        throw 'multidb tracking INVALID_OWNER'
    }
    foreach ($prop in $parsed.containers.PSObject.Properties) {
        $db = $prop.Name
        $row = $prop.Value
        if ($db -cnotin $specs.Keys -or $row.database -isnot [string] -or $row.database -cne $db -or
            $row.name -isnot [string] -or $row.resource_root -isnot [string] -or $row.scope_id -isnot [string] -or
            $row.name -cne (Get-ContainerName $db) -or $row.resource_root -ine $run -or
            $row.scope_id -cne $scopeId -or $row.port -ne $specs[$db].Port -or
            $row.run_id -isnot [string] -or $row.run_id -cnotmatch '^[0-9a-f]{32}$' -or
            $row.container_id -isnot [string] -or $row.container_id -cnotmatch '^[0-9a-f]{64}$' -or
            $row.initialized -isnot [bool] -or $row.url -isnot [string] -or
            ($row.initialized -and ($row.instance_id -isnot [string] -or [string]::IsNullOrWhiteSpace($row.instance_id))) -or
            [string]::IsNullOrWhiteSpace($row.url)) {
            throw 'multidb tracking INVALID_RECORD'
        }
        $map[$db] = $row
    }
    return $map
}

function Save-TrackingMap($TrackingMap) {
    $doc = [ordered]@{
        tool           = 'multidb'
        schema_version = 2
        resource_root  = $run
        scope_id       = $scopeId
        containers     = $TrackingMap
    }
    Write-Utf8FileAtomic -Path $trackingPath -Text ((ConvertTo-Json -InputObject $doc -Depth 5) + "`n")
}

function Inspect-Container([string]$Reference, [int]$TimeoutSeconds = 20) {
    $fmt = '{{.Id}}|{{.Name}}|{{.State.Status}}|{{index .Config.Labels "dushan.managed"}}|{{index .Config.Labels "dushan.scope_id"}}|{{index .Config.Labels "dushan.resource_root"}}|{{index .Config.Labels "dushan.run_id"}}|{{index .Config.Labels "dushan.database"}}'
    $res = Invoke-Docker -DockerArgs @('inspect', '--type', 'container', '--format', $fmt, $Reference) -TimeoutSeconds $TimeoutSeconds
    if ($res.ExitCode -ne 0) {
        if ($res.StdErr -match 'No such (container|object)') {
            return $null
        }
        Stop-ResourceOperation "docker inspect FAILED exit=$($res.ExitCode)"
    }
    $line = $res.StdOut.Trim()
    $parts = $line -split '\|', 8
    if ($parts.Count -ne 8 -or
        $parts[2] -cnotin @('created', 'restarting', 'running', 'removing', 'paused', 'exited', 'dead')) {
        Stop-ResourceOperation 'docker inspect INVALID_RESPONSE'
    }
    return [pscustomobject]@{
        Id           = $parts[0].Trim()
        Name         = $parts[1].Trim().TrimStart('/')
        Status       = $parts[2].Trim()
        Managed      = $parts[3].Trim()
        ScopeId      = $parts[4].Trim()
        ResourceRoot = $parts[5].Trim()
        RunId        = $parts[6].Trim()
        Database     = $parts[7].Trim()
    }
}

function Test-ContainerOwned($Inspected, $Tracked, [string]$DbName) {
    if ($null -eq $Inspected -or $null -eq $Tracked) { return $false }
    if ($Inspected.Id -cne [string]$Tracked.container_id -or
        $Inspected.Name -cne (Get-ContainerName $DbName)) { return $false }
    if ($Inspected.Managed -cne 'true') { return $false }
    if ($Inspected.ScopeId -cne $scopeId) { return $false }
    if (-not $Inspected.ResourceRoot.Equals($run, [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
    if ($Inspected.RunId -cne [string]$Tracked.run_id) { return $false }
    if ($Inspected.Database -cne $DbName) { return $false }
    return $true
}

function Get-OwnedState(
    [string]$DbName,
    $TrackingMap,
    [object]$Deadline = $null
) {
    if ($null -ne $Deadline -and $Deadline -isnot [DateTime]) {
        throw 'Invalid -Deadline'
    }
    $expectedName = Get-ContainerName $DbName
    $tracked = if ($TrackingMap.Contains($DbName)) { $TrackingMap[$DbName] } else { $null }
    $byNameTimeout = if ($null -ne $Deadline) {
        Get-RemainingTimeoutSeconds -Deadline ([DateTime]$Deadline) -MaxSeconds 20 -Stage "$DbName inspect-name"
    } else {
        20
    }
    $byName = Inspect-Container -Reference $expectedName -TimeoutSeconds $byNameTimeout
    if ($null -eq $tracked) {
        if ($null -ne $byName) {
            return [pscustomobject]@{
                State     = 'foreign'
                Inspected = $byName
                Tracked   = $null
                Reason    = 'UNTRACKED_CONTAINER'
            }
        }
        return [pscustomobject]@{ State = 'absent'; Inspected = $null; Tracked = $null; Reason = $null }
    }
    $byIdTimeout = if ($null -ne $Deadline) {
        Get-RemainingTimeoutSeconds -Deadline ([DateTime]$Deadline) -MaxSeconds 20 -Stage "$DbName inspect-id"
    } else {
        20
    }
    $byId = Inspect-Container -Reference ([string]$tracked.container_id) -TimeoutSeconds $byIdTimeout
    if ($null -eq $byId) {
        if ($null -ne $byName) {
            return [pscustomobject]@{
                State     = 'foreign'
                Inspected = $byName
                Tracked   = $tracked
                Reason    = 'ID_MISMATCH'
            }
        }
        return [pscustomobject]@{ State = 'absent'; Inspected = $null; Tracked = $tracked; Reason = 'ABSENT' }
    }
    if ($null -eq $byName -or $byName.Id -cne $byId.Id -or
        -not (Test-ContainerOwned -Inspected $byId -Tracked $tracked -DbName $DbName)) {
        return [pscustomobject]@{
            State     = 'foreign'
            Inspected = $byId
            Tracked   = $tracked
            Reason    = 'LABEL_MISMATCH'
        }
    }
    return [pscustomobject]@{ State = $byId.Status; Inspected = $byId; Tracked = $tracked; Reason = $null }
}

function Test-Port([int]$Port, [int]$TimeoutMs = 1000) {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $async = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if ($async.AsyncWaitHandle.WaitOne([Math]::Max(50, $TimeoutMs)) -and $client.Connected) {
            $client.EndConnect($async)
            return $true
        }
        return $false
    } catch [System.Net.Sockets.SocketException] {
        return $false
    } finally {
        $client.Dispose()
    }
}

function Test-ContainerInitialized($Tracked) {
    return $Tracked.initialized
}

function Wait-Ready([string]$DbName, $Spec, $Tracked, [DateTime]$Deadline, [string]$MysqlExe = '') {
    $containerId = [string]$Tracked.container_id
    while ([DateTime]::UtcNow -lt $Deadline) {
        $inspectTimeout = Get-RemainingTimeoutSeconds -Deadline $Deadline -MaxSeconds 20 -Stage "$DbName inspect"
        $inspected = Inspect-Container -Reference $containerId -TimeoutSeconds $inspectTimeout
        if ($null -eq $inspected) {
            Stop-ResourceOperation "$DbName ready DISAPPEARED"
        }
        if (-not (Test-ContainerOwned -Inspected $inspected -Tracked $Tracked -DbName $DbName)) {
            Stop-ResourceOperation "$DbName ready OWNERSHIP_FAILED"
        }
        if ($inspected.Status -notin @('running', 'created')) {
            Stop-ResourceOperation "$DbName ready NOT_RUNNING"
        }
        if ($inspected.Status -eq 'running') {
            $remainingMs = [int]($Deadline - [DateTime]::UtcNow).TotalMilliseconds
            if ($remainingMs -le 0) { break }
            if ($Spec.Ready) {
                $execTimeout = Get-RemainingTimeoutSeconds -Deadline $Deadline -MaxSeconds 20 -Stage "$DbName ready"
                $execResult = $null
                try {
                    $execResult = Invoke-Docker -DockerArgs (@('exec', $containerId) + @($Spec.Ready)) -TimeoutSeconds $execTimeout
                } catch [System.TimeoutException] {
                    if ([DateTime]::UtcNow -ge $Deadline) {
                        Stop-ResourceOperation "$DbName ready DEADLINE_EXCEEDED"
                    }
                }
                if ($null -ne $execResult) {
                    $portMs = [Math]::Min(1000, [Math]::Max(50, [int]($Deadline - [DateTime]::UtcNow).TotalMilliseconds))
                    if ($execResult.ExitCode -eq 0 -and (Test-Port -Port $Spec.Port -TimeoutMs $portMs)) {
                        return
                    }
                    if ($execResult.StdErr -match 'No such container|is not running|Cannot connect to the Docker daemon') {
                        Stop-ResourceOperation "$DbName ready DOCKER_FAILED exit=$($execResult.ExitCode)"
                    }
                }
            } else {
                $portMs = [Math]::Min(1000, [Math]::Max(50, $remainingMs))
                if (Test-Port -Port $Spec.Port -TimeoutMs $portMs) {
                    if ($DbName -eq 'tidb') {
                        $probeTimeout = Get-RemainingTimeoutSeconds -Deadline $Deadline -MaxSeconds 15 -Stage 'tidb ping'
                        $probe = $null
                        try {
                            $probe = Invoke-ExternalCommand -FileName $MysqlExe `
                                -Arguments @('--no-defaults', '--skip-password', '--skip-reconnect', '-B', '-N', '--raw',
                                             '-h', '127.0.0.1', '-P', "$($Spec.Port)", '-u', 'root', '-e', $Spec.IdentityQuery) `
                                -TimeoutSeconds $probeTimeout
                        } catch [System.TimeoutException] {
                            if ([DateTime]::UtcNow -ge $Deadline) {
                                Stop-ResourceOperation 'tidb ping DEADLINE_EXCEEDED'
                            }
                        }
                        if ($null -ne $probe -and $probe.ExitCode -eq 0) {
                            $timeout = Get-RemainingTimeoutSeconds -Deadline $Deadline -MaxSeconds 15 -Stage 'tidb identity'
                            $hostInfo = Invoke-Docker -DockerArgs @('inspect', '--type', 'container', '--format',
                                '{{.Config.Hostname}}', $containerId) -TimeoutSeconds $timeout
                            $expected = "tidb-$($Tracked.run_id)"
                            if ($hostInfo.ExitCode -ne 0 -or $hostInfo.StdOut.TrimEnd("`r", "`n") -cne $expected -or
                                $probe.StdOut.TrimEnd("`r", "`n") -cnotmatch "^$expected\|([a-zA-Z0-9_-]{1,128})$" -or
                                $Matches[1] -eq 'NULL') {
                                Stop-ResourceOperation 'tidb ping INVALID_INSTANCE'
                            }
                            $Tracked.instance_id = $Matches[1]
                            return
                        }
                    } else {
                        return
                    }
                }
            }
        }
        $sleepMs = [int]($Deadline - [DateTime]::UtcNow).TotalMilliseconds
        if ($sleepMs -le 0) { break }
        Start-Sleep -Milliseconds ([Math]::Min(1000, $sleepMs))
    }
    Stop-ResourceOperation "$DbName ready DEADLINE_EXCEEDED"
}

function Invoke-RunQuery($Tracked, [string]$Database, [string]$Sql, [DateTime]$Deadline, [string]$MysqlExe) {
    $db = $Tracked.database
    $timeout = Get-RemainingTimeoutSeconds -Deadline $Deadline -MaxSeconds 20 -Stage "$db marker"
    if ($db -eq 'tidb') {
        $result = Invoke-ExternalCommand -FileName $MysqlExe -TimeoutSeconds $timeout `
            -MysqlPassword (([Uri]$Tracked.url).UserInfo.Split(':')[1]) -InputText $Sql `
            -Arguments @('--no-defaults', '--skip-reconnect', '-h', '127.0.0.1', '-P', "$($Tracked.port)",
                         '-u', 'root', '-D', $Database, '-B', '-N', '--raw')
    } else {
        $client = switch ($db) {
            'postgresql' {
                @('psql', '-X', '-qAt', '-v', 'ON_ERROR_STOP=1', '-U', 'postgres', '-d', $Database)
            }
            'opengauss' {
                @('su', '-', 'omm', '-c', "gsql -qAt -v ON_ERROR_STOP=1 -d $Database -p 5432")
            }
            'kingbase' {
                @('bash', '-c', "LD_LIBRARY_PATH=/kb/kingbase/lib /kb/kingbase/bin/ksql -qAt -v ON_ERROR_STOP=1 -U kingbase -d $Database -p 54321")
            }
            'oceanbase' {
                @('bash', '-c', 'exec obclient --skip-reconnect -h127.1 -P2881 -uroot@test -p"$OB_TENANT_PASSWORD" -B -N -D "$1"', 'obclient', $Database)
            }
            'dm' {
                $Sql = "WHENEVER SQLERROR EXIT FAILURE ROLLBACK`nSET HEADING OFF`nSET LINESIZE 1024`n$Sql`nEXIT;`n"
                @('bash', '-c', 'exec "$DM_HOME/bin/disql" -S "SYSDBA/$DM_PASSWORD@127.0.0.1:5236"')
            }
        }
        $result = Invoke-Docker -DockerArgs (@('exec', '-i', $Tracked.container_id) + $client) `
            -InputText $Sql -TimeoutSeconds $timeout
    }
    if ($result.ExitCode -ne 0) {
        Stop-ResourceOperation "$db marker QUERY_FAILED exit=$($result.ExitCode)"
    }
    # disql may include a row number and timing lines even in silent mode.
    $rows = [regex]::Matches($result.StdOut, '(?m)^[ \t]*(?:[0-9]+[ \t]+)?DUSHAN:([^\r\n]+)\r?$')
    if ($rows.Count -ne 1) {
        Stop-ResourceOperation "$db marker INVALID_RESULT"
    }
    return $rows[0].Groups[1].Value.TrimEnd()
}

function Confirm-DatabaseRun($Tracked, [DateTime]$Deadline, [string]$MysqlExe) {
    $db = $Tracked.database
    $mysql = $db -in @('tidb', 'oceanbase')
    $from = ''
    if ($mysql) {
        $databases = @('mysql', 'native')
        $identity = '@@server_uuid'
    } elseif ($db -eq 'dm') {
        $databases = @('SYSDBA')
        $identity = '(SELECT CAST(PERMANENT_MAGIC AS VARCHAR(128)) FROM V$RLOG)'
        $from = ' FROM DUAL'
    } else {
        $admin = if ($db -eq 'kingbase') { 'test' } else { 'postgres' }
        $databases = @($admin, 'native')
        $identity = '(SELECT CAST(system_identifier AS VARCHAR(128)) FROM pg_control_system())'
    }
    $probe = if ($mysql) { "SELECT CONCAT('DUSHAN:', $identity);" } else { "SELECT 'DUSHAN:' || $identity$from;" }
    $instance = Invoke-RunQuery $Tracked $databases[0] $probe $Deadline $MysqlExe
    if ($instance -cnotmatch '^[a-zA-Z0-9_-]{1,128}$' -or $instance -eq 'NULL' -or
        (-not $mysql -and $instance -cnotmatch '^-?[0-9]+$') -or
        (($Tracked.initialized -or $db -eq 'tidb') -and $instance -cne $Tracked.instance_id)) {
        Stop-ResourceOperation "$db marker INVALID_INSTANCE"
    }

    $runId = $Tracked.run_id
    $containerId = $Tracked.container_id
    $scope = $Tracked.scope_id
    $sql = ''
    if (-not $Tracked.initialized) {
        $ddl = 'CREATE TABLE dushan_test_run (run_id VARCHAR(32) NOT NULL, instance_id VARCHAR(128) NOT NULL, container_id VARCHAR(64) NOT NULL, scope_id VARCHAR(12) NOT NULL)'
        # TiDB uses the host port. Bind DDL to the inspected instance in the same client session.
        if ($mysql) {
            $ddl = "SET @ddl = IF(@@server_uuid = '$instance', '$ddl', NULL); PREPARE marker FROM @ddl; EXECUTE marker"
        }
        $sql = @"
$ddl;
INSERT INTO dushan_test_run (run_id, instance_id, container_id, scope_id)
    SELECT '$runId', $identity, '$containerId', '$scope'$from;
"@
        if ($db -eq 'opengauss') { $sql += "`nGRANT SELECT ON dushan_test_run TO gaussdb;" }
        if ($db -eq 'dm') { $sql += "`nCOMMIT;" }
    }
    $row = if ($mysql) {
        "CONCAT('DUSHAN:', run_id, '|', instance_id, '|', container_id, '|', scope_id, '|', $identity)"
    } else {
        "'DUSHAN:' || run_id || '|' || instance_id || '|' || container_id || '|' || scope_id || '|' || $identity"
    }
    if ($db -eq 'opengauss') { $sql = "SET search_path TO public;`n$sql" }
    $sql += "`nSELECT $row FROM dushan_test_run WHERE (SELECT COUNT(*) FROM dushan_test_run) = 1;"
    foreach ($database in $databases) {
        $actual = Invoke-RunQuery $Tracked $database $sql $Deadline $MysqlExe
        if ($actual -cne "$runId|$instance|$containerId|$scope|$instance") {
            Stop-ResourceOperation "$db marker MISMATCH"
        }
    }
    $Tracked.instance_id = $instance
}

function Assert-TargetReady([string]$DbName, $Spec, $Tracked, [DateTime]$Deadline, [string]$MysqlExe = '') {
    if ($DbName -ne 'tidb' -and -not $Spec.VerifyReady) {
        Stop-ResourceOperation "$DbName verify MISSING_QUERY"
    }
    $containerId = [string]$Tracked.container_id
    $inspectTimeout = Get-RemainingTimeoutSeconds -Deadline $Deadline -MaxSeconds 20 -Stage "$DbName verify"
    $inspected = Inspect-Container -Reference $containerId -TimeoutSeconds $inspectTimeout
    if ($null -eq $inspected -or -not (Test-ContainerOwned -Inspected $inspected -Tracked $Tracked -DbName $DbName)) {
        Stop-ResourceOperation "$DbName verify OWNERSHIP_FAILED"
    }
    if ($inspected.Status -ne 'running') {
        Stop-ResourceOperation "$DbName verify NOT_RUNNING"
    }
    $portMs = [Math]::Min(1000, [Math]::Max(50, [int]($Deadline - [DateTime]::UtcNow).TotalMilliseconds))
    if (-not (Test-Port -Port $Spec.Port -TimeoutMs $portMs)) {
        Stop-ResourceOperation "$DbName verify UNREACHABLE"
    }
    if ($DbName -eq 'tidb') {
        $verifyTimeout = Get-RemainingTimeoutSeconds -Deadline $Deadline -MaxSeconds 20 -Stage 'tidb verify'
        $userInfo = ([Uri]$Tracked.url).UserInfo
        if ($userInfo -cnotmatch '^root:([A-Za-z0-9]+)$') {
            Stop-ResourceOperation 'tidb verify INVALID_CREDENTIAL'
        }
        $verify = Invoke-ExternalCommand -FileName $MysqlExe `
            -MysqlPassword $Matches[1] `
            -Arguments @('--no-defaults', '-h', '127.0.0.1', '-P', "$($Spec.Port)", '-u', 'root', '-D', 'native', '-e', 'SELECT 1') `
            -TimeoutSeconds $verifyTimeout
        if ($verify.ExitCode -ne 0) {
            Stop-ResourceOperation "tidb verify QUERY_FAILED exit=$($verify.ExitCode)"
        }
    } else {
        $verifyTimeout = Get-RemainingTimeoutSeconds -Deadline $Deadline -MaxSeconds 20 -Stage "$DbName verify"
        $verify = Invoke-Docker -DockerArgs (@('exec', $containerId) + @($Spec.VerifyReady)) -TimeoutSeconds $verifyTimeout
        if ($verify.ExitCode -ne 0) {
            Stop-ResourceOperation "$DbName verify QUERY_FAILED exit=$($verify.ExitCode)"
        }
    }
    Confirm-DatabaseRun -Tracked $Tracked -Deadline $Deadline -MysqlExe $MysqlExe
}

function Remove-OwnedContainerStrict([string]$DbName, $Tracked) {
    $containerId = [string]$Tracked.container_id
    $rechecked = Inspect-Container -Reference $containerId
    if ($null -eq $rechecked) {
        return
    }
    if (-not (Test-ContainerOwned -Inspected $rechecked -Tracked $Tracked -DbName $DbName)) {
        Stop-ResourceOperation "$DbName remove OWNERSHIP_FAILED"
    }
    $rmResult = Invoke-Docker -DockerArgs @('rm', '-f', $containerId) -TimeoutSeconds 30
    if ($rmResult.ExitCode -ne 0) {
        Stop-ResourceOperation "$DbName remove REMOVE_FAILED exit=$($rmResult.ExitCode)"
    }
    $after = Inspect-Container -Reference $containerId
    if ($null -ne $after) {
        Stop-ResourceOperation "$DbName remove STILL_PRESENT"
    }
}

function Write-Manifest(
    $TrackingMap,
    [string[]]$SelectedDatabases,
    [object]$Deadline = $null
) {
    $targets = New-Object System.Collections.Generic.List[object]
    foreach ($name in $SelectedDatabases) {
        $owned = Get-OwnedState -DbName $name -TrackingMap $TrackingMap -Deadline $Deadline
        if ($owned.State -ne 'running' -or -not (Test-ContainerInitialized -Tracked $owned.Tracked)) {
            Stop-ResourceOperation "$name publish NOT_READY"
        }
        $targets.Add([ordered]@{
            tool          = 'multidb'
            schema_version = 2
            name          = $name
            url           = $owned.Tracked.url
            container_id  = $owned.Tracked.container_id
            run_id        = $owned.Tracked.run_id
            instance_id   = $owned.Tracked.instance_id
            scope_id      = $scopeId
            resource_root = $run
        })
    }
    if ($targets.Count -ne $SelectedDatabases.Count -or $targets.Count -eq 0) {
        Stop-ResourceOperation 'multidb publish TARGET_COUNT_MISMATCH'
    }
    $json = ConvertTo-Json -InputObject @($targets.ToArray()) -Depth 4
    Write-Utf8FileAtomic -Path $manifest -Text ($json + "`n")
}

function Read-MultidbManifest($TrackingMap) {
    if (-not (Test-Path -LiteralPath $manifest)) { return }
    $entries = Read-ResourceJson -Path $manifest -Array
    $seen = [System.Collections.Generic.HashSet[string]]::new()
    foreach ($entry in $entries) {
        Assert-ResourceOwner -Record $entry -Tool 'multidb' -Root $run
        $db = $entry.name
        if ($db -isnot [string] -or $db -cnotin $TrackingMap.Keys -or -not $seen.Add($db)) {
            throw 'multidb manifest INVALID_TARGET'
        }
        $row = $TrackingMap[$db]
        if ($entry.scope_id -isnot [string] -or $entry.container_id -isnot [string] -or
            $entry.url -isnot [string] -or $entry.scope_id -cne $scopeId -or $entry.run_id -cne $row.run_id -or
            $entry.container_id -cne $row.container_id -or $entry.url -cne $row.url -or
            $entry.instance_id -isnot [string] -or $entry.instance_id -cne $row.instance_id -or
            -not $row.initialized) {
            throw 'multidb manifest TRACKING_MISMATCH'
        }
    }
    return $entries
}

function Update-ManifestAfterStop($Entries, [string]$StoppedDatabase) {
    $remaining = @($Entries | Where-Object { $_.name -cne $StoppedDatabase })
    if ($remaining.Count -eq $Entries.Count) { return $Entries }
    if ($remaining.Count -eq 0) {
        Remove-Item -LiteralPath $manifest -Force -ErrorAction Stop
    } else {
        Write-Utf8FileAtomic -Path $manifest -Text ((ConvertTo-Json -InputObject $remaining -Depth 4) + "`n")
    }
    return $remaining
}

if ($null -eq $Databases -or $Databases.Count -eq 0) {
    throw 'Empty -Databases'
}
$seenDatabases = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::Ordinal)
$validatedDatabases = New-Object System.Collections.Generic.List[string]
foreach ($rawName in $Databases) {
    if ([string]::IsNullOrWhiteSpace($rawName)) {
        throw 'Empty database name'
    }
    $name = $rawName.Trim()
    if ($name -cnotin $specs.Keys) {
        throw 'Unsupported database'
    }
    if (-not $seenDatabases.Add($name)) {
        throw 'Duplicate database'
    }
    $validatedDatabases.Add($name)
}
$Databases = $validatedDatabases.ToArray()

switch ($Action) {
    'start' {
        $overallDeadline = [DateTime]::UtcNow.AddSeconds($StartupTimeoutSeconds)
        $tidbMysqlExe = ''
        if ('tidb' -in $Databases) {
            $tidbMysqlExe = Resolve-MysqlClientForTidb `
                -MysqlBinValue $MysqlBin `
                -MysqlBinWasBound ($PSBoundParameters.ContainsKey('MysqlBin')) `
                -SystemResourcesValue $SystemResources `
                -SystemResourcesWasBound ($PSBoundParameters.ContainsKey('SystemResources'))
        }
        New-Item -ItemType Directory -Path $run -Force | Out-Null
        $lifecycleLock = Enter-LifecycleLock -LockPath $lifecycleLockPath
        try {
            Assert-NoActiveUsageLocks -LocksDir $locksDir -ActionName $Action -BusyPrefix 'multidb'
            $tracking = Read-TrackingMap
            $published = @(Read-MultidbManifest -TrackingMap $tracking)
            foreach ($dir in @($dockerCliDir, $locksDir)) {
                Assert-NoReparseInPathOrAncestors -Path $dir -Label 'multidb'
                New-Item -ItemType Directory -Path $dir -Force | Out-Null
            }
            $dockerCheckTimeout = Get-RemainingTimeoutSeconds -Deadline $overallDeadline -MaxSeconds 15 -Stage 'docker check'
            $dockerActive = Invoke-ExternalCommand -FileName 'wsl' -Arguments @('-d', $resolvedWslDistro, '-u', 'root', '--exec', 'systemctl', 'is-active', 'docker') -TimeoutSeconds $dockerCheckTimeout
            if ($dockerActive.ExitCode -ne 0) {
                throw "docker check UNAVAILABLE exit=$($dockerActive.ExitCode)"
            }
            foreach ($entry in $published) {
                if ($entry.name -notin $Databases) {
                    $other = Get-OwnedState -DbName $entry.name -TrackingMap $tracking -Deadline $overallDeadline
                    if ($other.State -eq 'foreign') { throw 'multidb publish OWNERSHIP_FAILED' }
                }
            }
            foreach ($name in $Databases) {
                $existing = Get-OwnedState -DbName $name -TrackingMap $tracking -Deadline $overallDeadline
                if ($existing.State -eq 'foreign') {
                    throw "$name start OWNERSHIP_FAILED"
                }
                if ($existing.State -eq 'running' -and -not (Test-ContainerInitialized -Tracked $existing.Tracked)) {
                    throw "$name start running-uninitialized"
                }
                if ($existing.State -ne 'running' -and (Test-Port -Port $specs[$name].Port -TimeoutMs 500)) {
                    throw "$name start PORT_IN_USE"
                }
            }
            if ($published.Count -gt 0) {
                Remove-Item -LiteralPath $manifest -Force -ErrorAction Stop
            }
            $runId = [guid]::NewGuid().ToString('N')
            $createdThisRun = New-Object System.Collections.Generic.List[string]
            try {
                foreach ($name in $Databases) {
                    $spec = $specs[$name]
                    $owned = Get-OwnedState -DbName $name -TrackingMap $tracking -Deadline $overallDeadline
                    if ($owned.State -eq 'foreign') { Stop-ResourceOperation "$name start OWNERSHIP_FAILED" }
                    if ($owned.State -ne 'running') {
                        if ($owned.State -ne 'absent' -and $null -ne $owned.Tracked) {
                            Remove-OwnedContainerStrict -DbName $name -Tracked $owned.Tracked
                            $tracking.Remove($name)
                            Save-TrackingMap $tracking
                        }
                        $containerName = Get-ContainerName $name
                        $runArgs = @(
                            'run', '-d', '--rm',
                            '--name', $containerName,
                            '--label', 'dushan.managed=true',
                            '--label', "dushan.scope_id=$scopeId",
                            '--label', "dushan.resource_root=$run",
                            '--label', "dushan.run_id=$runId",
                            '--label', "dushan.database=$name"
                        ) + @($common)
                        if ($name -eq 'tidb') { $runArgs += @('--hostname', "tidb-$runId") }
                        $runArgs += @($spec.Args)
                        $runTimeout = Get-RemainingTimeoutSeconds -Deadline $overallDeadline -MaxSeconds 60 -Stage "$name run"
                        $runError = $null
                        try {
                            $started = Invoke-Docker -DockerArgs $runArgs -TimeoutSeconds $runTimeout
                            if ($started.ExitCode -ne 0) {
                                $runError = "$name run FAILED exit=$($started.ExitCode)"
                            } elseif ($started.StdOut -isnot [string] -or $started.StdOut.Trim() -cnotmatch '^[a-f0-9]{64}$') {
                                $runError = "$name run INVALID_ID"
                            } else {
                                $containerId = $started.StdOut.Trim()
                            }
                        } catch [System.TimeoutException] {
                            $runError = "$name run TIMEOUT"
                        }
                        if ($null -ne $runError) {
                            # The daemon can have committed even if the client saw no ID.
                            $actual = Inspect-Container -Reference $containerName
                            if ($null -eq $actual -or $actual.Id -cnotmatch '^[a-f0-9]{64}$') {
                                Stop-ResourceOperation "$runError UNCONFIRMED"
                            }
                            $containerId = $actual.Id
                        }
                        $record = [ordered]@{
                            name           = $containerName
                            container_id   = $containerId
                            run_id         = $runId
                            resource_root  = $run
                            scope_id       = $scopeId
                            database       = $name
                            port           = [int]$spec.Port
                            url            = $spec.Url
                            initialized    = $false
                            instance_id    = $null
                            created_at_utc = [DateTime]::UtcNow.ToString('o')
                        }
                        $tracked = [pscustomobject]$record
                        if ($null -ne $runError -and
                            -not (Test-ContainerOwned -Inspected $actual -Tracked $tracked -DbName $name)) {
                            Stop-ResourceOperation "$runError OWNERSHIP_FAILED"
                        }
                        $tracking[$name] = $tracked
                        $createdThisRun.Add($name)
                        if ($null -eq $runError) {
                            $checkTimeout = Get-RemainingTimeoutSeconds -Deadline $overallDeadline -MaxSeconds 20 -Stage "$name inspect"
                            $actual = Inspect-Container -Reference $containerId -TimeoutSeconds $checkTimeout
                            if (-not (Test-ContainerOwned -Inspected $actual -Tracked $tracked -DbName $name)) {
                                Stop-ResourceOperation "$name run OWNERSHIP_FAILED"
                            }
                        }
                        Save-TrackingMap $tracking
                        if ($null -ne $runError) { Stop-ResourceOperation $runError }

                        Wait-Ready -DbName $name -Spec $spec -Tracked $tracking[$name] -Deadline $overallDeadline -MysqlExe $tidbMysqlExe
                        if ($name -eq 'tidb') {
                            $tidbInitTimeout = Get-RemainingTimeoutSeconds -Deadline $overallDeadline -MaxSeconds 30 -Stage 'tidb init'
                            $tidbInit = Invoke-ExternalCommand -FileName $tidbMysqlExe `
                                -Arguments @('--no-defaults', '--skip-password', '--skip-reconnect', '--unbuffered',
                                             '-B', '-N', '--raw', '-h', '127.0.0.1', '-P', "$($spec.Port)", '-u', 'root') `
                                -InputProof @{ Query = $spec.IdentityQuery; Expected = "tidb-$runId|$($tracked.instance_id)" } `
                                -InputText "ALTER USER 'root'@'%' IDENTIFIED BY '$tidbPassword'; CREATE DATABASE IF NOT EXISTS native CHARACTER SET utf8mb4;" `
                                -TimeoutSeconds $tidbInitTimeout
                            if ($tidbInit.ExitCode -ne 0) {
                                Stop-ResourceOperation "tidb init FAILED exit=$($tidbInit.ExitCode)"
                            }
                        }
                        if ($spec.Init) {
                            $initTimeout = Get-RemainingTimeoutSeconds -Deadline $overallDeadline -MaxSeconds 60 -Stage "$name init"
                            $initRes = Invoke-Docker -DockerArgs (@('exec', $containerId) + @($spec.Init)) -TimeoutSeconds $initTimeout
                            if ($initRes.ExitCode -ne 0) {
                                Stop-ResourceOperation "$name init FAILED exit=$($initRes.ExitCode)"
                            }
                        }
                        Assert-TargetReady -DbName $name -Spec $spec -Tracked $tracking[$name] -Deadline $overallDeadline -MysqlExe $tidbMysqlExe
                        $tracking[$name].initialized = $true
                        Save-TrackingMap $tracking
                    } else {
                        Assert-TargetReady -DbName $name -Spec $spec -Tracked $owned.Tracked -Deadline $overallDeadline -MysqlExe $tidbMysqlExe
                    }
                    Write-Output "$name ready: 127.0.0.1:$($spec.Port)"
                }
                Write-Manifest -TrackingMap $tracking -SelectedDatabases $Databases -Deadline $overallDeadline
            } catch {
                $failure = $_.Exception.Data['resource_code']
                for ($idx = $createdThisRun.Count - 1; $idx -ge 0; $idx--) {
                    $dbName = $createdThisRun[$idx]
                    if ($tracking.Contains($dbName)) {
                        try {
                            Remove-OwnedContainerStrict -DbName $dbName -Tracked $tracking[$dbName]
                            $tracking.Remove($dbName)
                            Save-TrackingMap $tracking
                        } catch {
                            Write-Warning "$dbName rollback ROLLBACK_FAILED"
                        }
                    }
                }
                if ($null -ne $failure) { throw $failure }
                throw 'multidb start FAILED'
            }
            Write-Output "manifest: $manifest"
        } finally {
            $lifecycleLock.Dispose()
        }
    }
    'stop' {
        if (-not (Test-Path -LiteralPath $run -PathType Container)) {
            foreach ($name in $Databases) { Write-Output "$name stopped" }
            return
        }
        $lifecycleLock = Enter-LifecycleLock -LockPath $lifecycleLockPath
        try {
            Assert-NoActiveUsageLocks -LocksDir $locksDir -ActionName $Action -BusyPrefix 'multidb'
            $tracking = Read-TrackingMap
            $published = @(Read-MultidbManifest -TrackingMap $tracking)
            foreach ($name in $Databases) {
                $owned = Get-OwnedState -DbName $name -TrackingMap $tracking
                if ($owned.State -eq 'foreign') {
                    throw "$name stop OWNERSHIP_FAILED"
                }
            }
            foreach ($name in $Databases) {
                $owned = Get-OwnedState -DbName $name -TrackingMap $tracking
                if ($owned.State -eq 'foreign') { throw "$name stop OWNERSHIP_FAILED" }
                if ($null -ne $owned.Tracked) {
                    Remove-OwnedContainerStrict -DbName $name -Tracked $owned.Tracked
                    $published = @(Update-ManifestAfterStop -Entries $published -StoppedDatabase $name)
                    $tracking.Remove($name)
                    Save-TrackingMap $tracking
                }
                Write-Output "$name stopped"
            }
        } finally {
            $lifecycleLock.Dispose()
        }
    }
    'status' {
        $tracking = Read-TrackingMap
        Read-MultidbManifest -TrackingMap $tracking | Out-Null
        $statusErrors = New-Object System.Collections.Generic.List[string]
        foreach ($name in $Databases) {
            $owned = Get-OwnedState -DbName $name -TrackingMap $tracking
            if ($owned.State -eq 'foreign') {
                $statusErrors.Add("${name}: foreign ($($owned.Reason))")
            } elseif ($owned.State -eq 'running' -and -not (Test-ContainerInitialized -Tracked $owned.Tracked)) {
                $statusErrors.Add("${name}: running-uninitialized")
            } else {
                Write-Output ("{0}: {1}" -f $name, $owned.State)
            }
        }
        if ($statusErrors.Count -gt 0) {
            throw ($statusErrors -join '; ')
        }
    }
}
