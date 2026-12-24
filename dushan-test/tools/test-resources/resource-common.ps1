# Shared path checks, atomic writes, lifecycle locks and process execution.

$utf8NoBom = [System.Text.UTF8Encoding]::new($false)

function Test-ReparsePoint([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    return (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0)
}

function Assert-NoReparseInPathOrAncestors([string]$Path, [string]$Label) {
    $current = [System.IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
    $chain = New-Object System.Collections.Generic.List[string]
    while (-not [string]::IsNullOrEmpty($current)) {
        $parent = [System.IO.Path]::GetDirectoryName($current)
        if ([string]::IsNullOrEmpty($parent) -or $parent.Equals($current, [System.StringComparison]::OrdinalIgnoreCase)) {
            break
        }
        $chain.Add($current)
        $current = $parent
    }
    for ($i = $chain.Count - 1; $i -ge 0; $i--) {
        if (Test-ReparsePoint $chain[$i]) {
            throw "$Label REPARSE_PATH"
        }
    }
}

function Resolve-OwnedResourceRoot(
    [string]$InputRoot,
    [bool]$WasBound,
    [string]$RepoRoot,
    [string]$TempAnchor,
    [string]$DefaultLeaf
) {
    Assert-NoReparseInPathOrAncestors -Path $TempAnchor -Label 'repo temp'
    if ($WasBound) {
        if ([string]::IsNullOrWhiteSpace($InputRoot)) {
            throw 'Empty -ResourceRoot'
        }
        $candidate = if ([System.IO.Path]::IsPathRooted($InputRoot)) {
            [System.IO.Path]::GetFullPath($InputRoot)
        } else {
            [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $InputRoot))
        }
    } else {
        $candidate = [System.IO.Path]::GetFullPath((Join-Path $TempAnchor $DefaultLeaf))
    }
    $normalizedAnchor = $TempAnchor.TrimEnd('\', '/')
    $normalizedCandidate = $candidate.TrimEnd('\', '/')
    $prefix = $normalizedAnchor + '\'
    if ($normalizedCandidate.Equals($normalizedAnchor, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'ResourceRoot cannot equal Temp'
    }
    if (-not $normalizedCandidate.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'ResourceRoot outside Temp'
    }
    $relative = $normalizedCandidate.Substring($prefix.Length)
    $current = $normalizedAnchor
    foreach ($segment in ($relative -split '[\\/]')) {
        if ([string]::IsNullOrEmpty($segment)) { continue }
        $current = Join-Path $current $segment
        if (Test-ReparsePoint $current) {
            throw 'ResourceRoot REPARSE_PATH'
        }
    }
    return $normalizedCandidate
}

function Format-ProcessArgument([string]$Value) {
    if ($Value -eq '') { return '""' }
    if ($Value -notmatch '[\s"]') { return $Value }
    $escaped = $Value -replace '(\\*)"', '$1$1\"'
    $escaped = $escaped -replace '(\\+)$', '$1$1'
    return '"' + $escaped + '"'
}

function Join-ProcessArguments([string[]]$Arguments) {
    return (($Arguments | ForEach-Object { Format-ProcessArgument $_ }) -join ' ')
}

function Write-Utf8File([string]$Path, [string]$Text) {
    $normalized = ($Text -replace "`r`n", "`n")
    [System.IO.File]::WriteAllText($Path, $normalized, $utf8NoBom)
}

function Write-Utf8FileAtomic([string]$Path, [string]$Text) {
    $tempFile = "$Path.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        Write-Utf8File -Path $tempFile -Text $Text
        if (Test-Path -LiteralPath $Path -PathType Leaf) {
            [System.IO.File]::Replace($tempFile, $Path, [NullString]::Value)
        } else {
            [System.IO.File]::Move($tempFile, $Path)
        }
    } finally {
        [IO.File]::Delete($tempFile)
    }
}

function Enter-LifecycleLock([string]$LockPath) {
    if (Test-ReparsePoint $LockPath) {
        throw 'lock REPARSE_PATH'
    }
    try {
        $stream = [System.IO.File]::Open(
            $LockPath,
            [System.IO.FileMode]::OpenOrCreate,
            [System.IO.FileAccess]::ReadWrite,
            [System.IO.FileShare]::Read
        )
    } catch [System.IO.IOException] {
        throw 'lifecycle LOCK_BUSY'
    }
    # Taking the lock must not truncate a foreign owner's lock file.
    return $stream
}

function Stop-ResourceOperation([string]$Code) {
    $failure = [System.InvalidOperationException]::new($Code)
    $failure.Data['resource_code'] = $Code
    throw $failure
}

function ConvertFrom-ResourceJson([string]$Text, [string]$SourceLabel) {
    try {
        return ,(ConvertFrom-Json -InputObject $Text -ErrorAction Stop)
    } catch {
        # Windows PowerShell also caches the unredacted parser error in this session.
        if ([object]::ReferenceEquals($Error[0].Exception, $_.Exception)) {
            $Error.RemoveAt(0)
        }
        throw "$SourceLabel INVALID_JSON"
    }
}

function Read-ResourceJson([string]$Path, [switch]$Array) {
    Assert-NoReparseInPathOrAncestors -Path $Path -Label 'resource record'
    $text = [IO.File]::ReadAllText($Path, $utf8NoBom).Trim()
    $prefix = if ($Array) { '[' } else { '{' }
    if (-not $text.StartsWith($prefix)) { throw 'record INVALID_SHAPE' }
    $value = ConvertFrom-ResourceJson -Text $text -SourceLabel 'record'
    if ($Array) {
        if ($null -eq $value -or $value.Count -eq 0) { throw 'record EMPTY_TARGETS' }
    } elseif ($value -isnot [pscustomobject]) {
        throw 'record INVALID_OBJECT'
    }
    return $value
}

function Assert-ResourceOwner($Record, [string]$Tool, [string]$Root) {
    if ($Record.tool -isnot [string] -or $Record.tool -cne $Tool -or
        ($Record.schema_version -isnot [int] -and $Record.schema_version -isnot [long]) -or
        $Record.schema_version -ne 2) {
        throw 'record UNKNOWN_OWNER'
    }
    if ($Record.resource_root -isnot [string] -or -not [IO.Path]::IsPathRooted($Record.resource_root) -or
        [IO.Path]::GetFullPath($Record.resource_root).TrimEnd('\', '/') -ine $Root) {
        throw 'record ROOT_MISMATCH'
    }
    if ($Record.run_id -isnot [string] -or $Record.run_id -cnotmatch '^[0-9a-f]{32}$') {
        throw 'record INVALID_RUN'
    }
}

function Assert-NoActiveUsageLocks(
    [string]$LocksDir,
    [string]$ActionName,
    [string]$BusyPrefix
) {
    if (-not (Test-Path -LiteralPath $LocksDir -PathType Container)) {
        return
    }
    if (Test-ReparsePoint $LocksDir) {
        throw 'locks REPARSE_PATH'
    }
    foreach ($lockEntry in (Get-ChildItem -LiteralPath $LocksDir -Filter '*.lock' -Force -ErrorAction Stop)) {
        if (Test-ReparsePoint $lockEntry.FullName) {
            throw 'locks REPARSE_ENTRY'
        }
        if ($lockEntry.PSIsContainer) {
            throw 'locks INVALID_DIRECTORY'
        }
        try {
            $probe = [System.IO.File]::Open(
                $lockEntry.FullName,
                [System.IO.FileMode]::Open,
                [System.IO.FileAccess]::ReadWrite,
                [System.IO.FileShare]::Read
            )
            $probe.Dispose()
        } catch [System.IO.IOException] {
            throw "$BusyPrefix $ActionName USAGE_LOCKED"
        }
    }
}

function Get-RemainingTimeoutSeconds(
    [DateTime]$Deadline,
    [int]$MaxSeconds,
    [string]$Stage
) {
    $remaining = ($Deadline - [DateTime]::UtcNow).TotalSeconds
    if ($remaining -le 0) {
        throw [System.TimeoutException]::new("$Stage DEADLINE_EXCEEDED")
    }
    $ceil = [int][Math]::Ceiling($remaining)
    if ($MaxSeconds -gt 0) {
        return [Math]::Min($MaxSeconds, $ceil)
    }
    return $ceil
}

function Invoke-ManagedCommand(
    [string]$FilePath,
    [string[]]$Arguments,
    [string]$WorkingDirectory,
    [string]$TempDirectory = '',
    [switch]$CaptureOutput,
    [string]$InputText,
    [string]$MysqlPassword,
    [hashtable]$InputProof,
    [int]$TimeoutSeconds = 60
) {
    if ($TimeoutSeconds -le 0) {
        throw 'command INVALID_TIMEOUT'
    }
    $startInfo = [System.Diagnostics.ProcessStartInfo]::new()
    $startInfo.FileName = $FilePath
    $startInfo.Arguments = Join-ProcessArguments $Arguments
    $startInfo.WorkingDirectory = $WorkingDirectory
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardInput = -not [string]::IsNullOrEmpty($InputText)
    if (-not [string]::IsNullOrEmpty($MysqlPassword)) {
        $startInfo.EnvironmentVariables['MYSQL_PWD'] = $MysqlPassword
    }
    $startInfo.RedirectStandardOutput = [bool]$CaptureOutput
    $startInfo.RedirectStandardError = [bool]$CaptureOutput
    if ($CaptureOutput) {
        $startInfo.StandardOutputEncoding = $utf8NoBom
        $startInfo.StandardErrorEncoding = $utf8NoBom
    }
    if (-not [string]::IsNullOrWhiteSpace($TempDirectory)) {
        $startInfo.EnvironmentVariables['TEMP'] = $TempDirectory
        $startInfo.EnvironmentVariables['TMP'] = $TempDirectory
        $startInfo.EnvironmentVariables['TMPDIR'] = $TempDirectory
    }

    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $startInfo
    if (-not $process.Start()) {
        $process.Dispose()
        throw 'command START_FAILED'
    }
    $stdout = ''
    $stderr = ''
    try {
        $stdoutTask = $null
        $stderrTask = $null
        $waitMs = $TimeoutSeconds * 1000
        if ($CaptureOutput) {
            $stderrTask = $process.StandardError.ReadToEndAsync()
            if ($null -ne $InputProof) {
                # Keep the write batch private until this same client proves its peer.
                $clock = [Diagnostics.Stopwatch]::StartNew()
                $process.StandardInput.WriteLine($InputProof.Query)
                $reply = $process.StandardOutput.ReadLineAsync()
                if (-not $reply.Wait($waitMs)) {
                    throw [System.TimeoutException]::new('command TIMEOUT')
                }
                if ($InputProof.ContainsKey('Validate')) {
                    $exitWaitMs = [Math]::Max(1, [Math]::Min(1000, [int]($waitMs - $clock.ElapsedMilliseconds)))
                    & $InputProof.Validate $reply.Result $process $exitWaitMs
                } elseif ($reply.Result -cne $InputProof.Expected) {
                    Stop-ResourceOperation 'tidb init INVALID_INSTANCE'
                }
                $waitMs = [int]($waitMs - $clock.ElapsedMilliseconds)
                if ($waitMs -le 0) {
                    throw [System.TimeoutException]::new('command TIMEOUT')
                }
            }
            $stdoutTask = $process.StandardOutput.ReadToEndAsync()
        }
        if ($startInfo.RedirectStandardInput) {
            if ($null -ne $InputProof) { $InputProof.InputAttempted = $true }
            $process.StandardInput.WriteLine($InputText)
            $process.StandardInput.Close()
        }
        if (-not $process.WaitForExit($waitMs)) {
            throw [System.TimeoutException]::new('command TIMEOUT')
        }
        if ($CaptureOutput) {
            if (-not $stdoutTask.Wait(5000) -or -not $stderrTask.Wait(5000)) {
                throw [System.TimeoutException]::new('command OUTPUT_TIMEOUT')
            }
            $stdout = $stdoutTask.Result
            $stderr = $stderrTask.Result
        }
        return [pscustomobject]@{
            ExitCode = $process.ExitCode
            StdOut   = $stdout
            StdErr   = $stderr
        }
    } finally {
        try {
            if (-not $process.HasExited) {
                try {
                    $process.Kill()
                } catch [System.InvalidOperationException] {
                    if (-not $process.HasExited) { throw }
                }
                [void]$process.WaitForExit(3000)
            }
        } finally {
            $process.Dispose()
        }
    }
}

function Test-PathWithinAnchor(
    [string]$CandidatePath,
    [string]$AnchorPath,
    [bool]$AllowEqual,
    [string]$Label
) {
    $normAnchor = [System.IO.Path]::GetFullPath($AnchorPath).TrimEnd('\', '/')
    $normCandidate = [System.IO.Path]::GetFullPath($CandidatePath).TrimEnd('\', '/')
    Assert-NoReparseInPathOrAncestors -Path $normAnchor -Label "$Label anchor"
    $prefix = $normAnchor + '\'
    $isEqual = $normCandidate.Equals($normAnchor, [System.StringComparison]::OrdinalIgnoreCase)
    if ($isEqual) {
        if (-not $AllowEqual) {
            throw "$Label EQUAL_TO_ANCHOR"
        }
        return $normCandidate
    }
    if (-not $normCandidate.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        return $null
    }
    Assert-NoReparseInPathOrAncestors -Path $normCandidate -Label $Label
    return $normCandidate
}

function Resolve-ControlledTempRoot(
    [string]$InputTempRoot,
    [bool]$WasBound,
    [string]$RepoRoot,
    [string]$DefaultLeaf
) {
    $resolvedRepo = [System.IO.Path]::GetFullPath($RepoRoot).TrimEnd('\', '/')
    Assert-NoReparseInPathOrAncestors -Path $resolvedRepo -Label 'repo'
    $repoTemp = [System.IO.Path]::GetFullPath((Join-Path $resolvedRepo 'Temp')).TrimEnd('\', '/')
    $anchors = New-Object System.Collections.Generic.List[object]
    $anchors.Add([pscustomobject]@{ Path = $repoTemp; AllowEqual = $false })

    $leaf = Split-Path -Leaf $resolvedRepo
    $parent = Split-Path -Parent $resolvedRepo
    if ($leaf.Equals('work', [System.StringComparison]::OrdinalIgnoreCase) -and -not [string]::IsNullOrWhiteSpace($parent)) {
        $segments = @($parent -split '[\\/]')
        $hasTempAncestor = $false
        foreach ($seg in $segments) {
            if ($seg.Equals('Temp', [System.StringComparison]::OrdinalIgnoreCase)) {
                $hasTempAncestor = $true
                break
            }
        }
        if ($hasTempAncestor) {
            $laneTmp = [System.IO.Path]::GetFullPath((Join-Path $parent 'tmp')).TrimEnd('\', '/')
            $anchors.Add([pscustomobject]@{ Path = $laneTmp; AllowEqual = $false })
        }
    }

    if ($WasBound) {
        if ([string]::IsNullOrWhiteSpace($InputTempRoot)) {
            throw 'Empty -TempRoot'
        }
        $candidate = if ([System.IO.Path]::IsPathRooted($InputTempRoot)) {
            [System.IO.Path]::GetFullPath($InputTempRoot)
        } else {
            [System.IO.Path]::GetFullPath((Join-Path (Get-Location).Path $InputTempRoot))
        }
    } else {
        $candidate = [System.IO.Path]::GetFullPath((Join-Path $repoTemp $DefaultLeaf))
    }

    $validated = $null
    foreach ($anchor in $anchors) {
        $matched = Test-PathWithinAnchor `
            -CandidatePath $candidate `
            -AnchorPath $anchor.Path `
            -AllowEqual $anchor.AllowEqual `
            -Label 'test temp'
        if ($null -ne $matched) {
            $validated = $matched
            break
        }
    }
    if ($null -eq $validated) {
        $allowedDesc = ($anchors | ForEach-Object { $_.Path }) -join ' or '
        throw "TempRoot outside $allowedDesc"
    }

    $runTag = '{0}-{1}-{2}' -f (Get-Date -Format 'yyyyMMdd-HHmmssfff'), $PID, ([guid]::NewGuid().ToString('N').Substring(0, 8))
    $runRoot = Join-Path $validated $runTag
    if (Test-Path -LiteralPath $runRoot) {
        throw 'temp RUN_EXISTS'
    }
    New-Item -ItemType Directory -Path $runRoot -Force -ErrorAction Stop | Out-Null
    if (Test-ReparsePoint $runRoot) {
        throw 'temp REPARSE_PATH'
    }
    return $runRoot
}

function Resolve-PythonExecutable([string]$PythonPath) {
    if ([string]::IsNullOrWhiteSpace($PythonPath)) {
        throw 'Empty -Python'
    }
    $trimmed = $PythonPath.Trim()
    if ($trimmed.IndexOfAny(@('\', '/', ':')) -ge 0 -or (Test-Path -LiteralPath $trimmed)) {
        if (-not (Test-Path -LiteralPath $trimmed -PathType Leaf)) {
            throw 'Python file missing'
        }
        return (Resolve-Path -LiteralPath $trimmed -ErrorAction Stop).Path
    }
    $cmd = Get-Command -Name $trimmed -CommandType Application -ErrorAction Stop | Select-Object -First 1
    if ($null -eq $cmd -or [string]::IsNullOrWhiteSpace($cmd.Source)) {
        throw 'Cannot resolve Python executable'
    }
    return $cmd.Source
}

function Get-PytestIniTestPaths([string]$IniPath) {
    if (-not (Test-Path -LiteralPath $IniPath -PathType Leaf)) {
        throw 'Missing pytest.ini'
    }
    $lines = [System.IO.File]::ReadAllLines($IniPath, $utf8NoBom)
    $inPytest = $false
    $inTestpaths = $false
    $paths = New-Object System.Collections.Generic.List[string]
    foreach ($rawLine in $lines) {
        $trimmed = $rawLine.Trim()
        if ($trimmed -match '^\[(.+)\]$') {
            $inPytest = $Matches[1].Trim().Equals('pytest', [System.StringComparison]::OrdinalIgnoreCase)
            $inTestpaths = $false
            continue
        }
        if (-not $inPytest) { continue }
        if ($inTestpaths) {
            if ($rawLine -match '^\s+(\S.*)$') {
                foreach ($token in ($Matches[1].Trim() -split '\s+')) {
                    if (-not [string]::IsNullOrWhiteSpace($token)) {
                        $paths.Add($token)
                    }
                }
                continue
            }
            if ([string]::IsNullOrWhiteSpace($trimmed)) { continue }
            $inTestpaths = $false
        }
        if ($rawLine -match '^\s*testpaths\s*=\s*(.*)$') {
            $inTestpaths = $true
            $rest = $Matches[1].Trim()
            if (-not [string]::IsNullOrWhiteSpace($rest)) {
                foreach ($token in ($rest -split '\s+')) {
                    if (-not [string]::IsNullOrWhiteSpace($token)) {
                        $paths.Add($token)
                    }
                }
            }
        }
    }
    if ($paths.Count -eq 0) {
        throw 'Missing pytest.ini testpaths'
    }
    return $paths.ToArray()
}

function Resolve-TestTargetPaths([string]$TestRoot, [string[]]$Items, [string]$ParameterName) {
    if ($null -eq $Items -or $Items.Count -eq 0) {
        throw "Empty -$ParameterName"
    }
    $normTestRoot = [System.IO.Path]::GetFullPath($TestRoot).TrimEnd('\', '/')
    $prefix = $normTestRoot + '\'
    $resolved = New-Object System.Collections.Generic.List[string]
    foreach ($item in $Items) {
        if ([string]::IsNullOrWhiteSpace($item)) {
            throw "Empty -$ParameterName item"
        }
        $trimmed = $item.Trim()
        $nodeParts = $trimmed -split '::', 2
        $relFile = $nodeParts[0]
        if ([System.IO.Path]::IsPathRooted($relFile)) {
            throw "Absolute -$ParameterName path"
        }
        $fullFile = [System.IO.Path]::GetFullPath((Join-Path $normTestRoot $relFile)).TrimEnd('\', '/')
        if (-not $fullFile.Equals($normTestRoot, [System.StringComparison]::OrdinalIgnoreCase) -and
            -not $fullFile.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "-$ParameterName outside test root"
        }
        if (-not (Test-Path -LiteralPath $fullFile)) {
            throw "-$ParameterName missing target"
        }
        if ($nodeParts.Count -eq 2) {
            $resolved.Add($fullFile + '::' + $nodeParts[1])
        } else {
            $resolved.Add($fullFile)
        }
    }
    return $resolved.ToArray()
}

function Test-ExternalDatabaseTargetsJson([string]$RawJson, [string]$SourceLabel) {
    if ([string]::IsNullOrWhiteSpace($RawJson)) {
        throw "$SourceLabel empty input"
    }
    $trimmed = $RawJson.Trim()
    if (-not $trimmed.StartsWith('[')) {
        throw "$SourceLabel expected JSON array"
    }
    $parsed = ConvertFrom-ResourceJson -Text $trimmed -SourceLabel $SourceLabel
    $rows = @($parsed)
    if ($rows.Count -eq 0) {
        throw "$SourceLabel empty target array"
    }
    $allowedUrlBackends = @{
        mysql      = @('mysql')
        tidb       = @('mysql', 'tidb')
        oceanbase  = @('oceanbase')
        postgresql = @('postgresql')
        opengauss  = @('opengauss')
        kingbase   = @('kingbase')
        dm         = @('dm')
    }
    $seen = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::Ordinal)
    for ($index = 0; $index -lt $rows.Count; $index++) {
        $row = $rows[$index]
        if ($null -eq $row -or -not ($row -is [System.Management.Automation.PSCustomObject])) {
            throw "$SourceLabel item $index expected JSON object"
        }
        $nameProp = $row.PSObject.Properties['name']
        if ($null -eq $nameProp -or -not ($nameProp.Value -is [string]) -or [string]::IsNullOrWhiteSpace($nameProp.Value)) {
            throw "$SourceLabel item $index invalid name"
        }
        $name = $nameProp.Value.Trim()
        if ($name -eq 'sqlite' -or -not $allowedUrlBackends.ContainsKey($name)) {
            throw "$SourceLabel item $index unsupported dialect"
        }
        if (-not $seen.Add($name)) {
            throw "$SourceLabel item $index duplicate target"
        }
        $urlProp = $row.PSObject.Properties['url']
        if ($null -eq $urlProp -or -not ($urlProp.Value -is [string]) -or [string]::IsNullOrWhiteSpace($urlProp.Value)) {
            throw "$SourceLabel item $index missing url"
        }
        $rawUrl = $urlProp.Value.Trim()
        if ($rawUrl -notmatch '^([A-Za-z][A-Za-z0-9_]*)(?:\+[A-Za-z0-9_]+)?://') {
            throw "$SourceLabel item $index invalid url"
        }
        $urlBackend = $Matches[1].ToLowerInvariant()
        if ($urlBackend -eq 'sqlite' -or $urlBackend -notin $allowedUrlBackends[$name]) {
            throw "$SourceLabel item $index URL dialect mismatch"
        }
        if ($row.run_id -isnot [string] -or $row.run_id -cnotmatch '^[A-Za-z0-9_-]{8,128}$' -or
            $row.instance_id -isnot [string] -or [string]::IsNullOrWhiteSpace($row.instance_id)) {
            throw 'Each external database requires a valid run_id and instance_id.'
        }
    }
    return $rows
}

function Test-RedisTargetJson([string]$RawJson, [string]$SourceLabel) {
    if ([string]::IsNullOrWhiteSpace($RawJson)) {
        throw "$SourceLabel empty input"
    }
    $trimmed = $RawJson.Trim()
    if (-not $trimmed.StartsWith('{')) {
        throw "$SourceLabel expected JSON object"
    }
    $parsed = ConvertFrom-ResourceJson -Text $trimmed -SourceLabel $SourceLabel
    if ($null -eq $parsed -or -not ($parsed -is [System.Management.Automation.PSCustomObject])) {
        throw "$SourceLabel invalid JSON object"
    }
    $hostProp = $parsed.PSObject.Properties['host']
    if ($null -eq $hostProp -or -not ($hostProp.Value -is [string]) -or [string]::IsNullOrWhiteSpace($hostProp.Value)) {
        throw "$SourceLabel invalid host"
    }
    $portProp = $parsed.PSObject.Properties['port']
    if ($null -eq $portProp -or -not ($portProp.Value -is [int] -or $portProp.Value -is [long]) -or $portProp.Value -lt 1 -or $portProp.Value -gt 65535) {
        throw "$SourceLabel invalid port (1..65535)"
    }
    $clientsProp = $parsed.PSObject.Properties['clients']
    if ($null -eq $clientsProp -or -not ($clientsProp.Value -is [System.Array])) {
        throw "$SourceLabel expected clients array"
    }
    $clients = @($clientsProp.Value)
    if ($clients.Count -eq 0) {
        throw "$SourceLabel empty clients"
    }
    for ($index = 0; $index -lt $clients.Count; $index++) {
        $client = $clients[$index]
        if ($null -eq $client -or -not ($client -is [System.Management.Automation.PSCustomObject])) {
            throw "$SourceLabel.clients[$index] expected object"
        }
        $cName = $client.PSObject.Properties['name']
        if ($null -eq $cName -or -not ($cName.Value -is [string]) -or [string]::IsNullOrWhiteSpace($cName.Value)) {
            throw "$SourceLabel.clients[$index] invalid name"
        }
        $cDb = $client.PSObject.Properties['db']
        if ($null -eq $cDb -or -not ($cDb.Value -is [int] -or $cDb.Value -is [long]) -or $cDb.Value -lt 0 -or $cDb.Value -gt 15) {
            throw "$SourceLabel.clients[$index] invalid db (0..15)"
        }
    }
    return $parsed
}

function Get-FrameworkTargets($DatabaseJson = $env:DUSHAN_DATABASE_TEST_URLS, $RedisJson = $env:DUSHAN_CACHE_TEST_REDIS) {
    $databases = @(
        if ($null -ne $DatabaseJson) {
            Test-ExternalDatabaseTargetsJson -RawJson $DatabaseJson -SourceLabel 'database targets'
        }
    )
    $redis = if ($null -ne $RedisJson) {
        Test-RedisTargetJson -RawJson $RedisJson -SourceLabel 'redis target'
    }
    $security = $null
    if ($null -ne $env:DUSHAN_SECURITY_MYSQL) {
        $raw = $env:DUSHAN_SECURITY_MYSQL
        if (-not $raw.TrimStart().StartsWith('{')) { throw 'usage SECURITY_TARGET_MISMATCH' }
        $requested = ConvertFrom-ResourceJson -Text $raw -SourceLabel 'security mysql'
        $mysql = @($databases | Where-Object { $_.name -ceq 'mysql' })
        if ($mysql.Count -ne 1) { throw 'usage SECURITY_TARGET_MISMATCH' }
        foreach ($key in @('name', 'resource_root', 'run_id', 'instance_id', 'url')) {
            if ($requested.$key -isnot [string] -or -not $requested.$key.Equals($mysql[0].$key)) {
                throw 'usage SECURITY_TARGET_MISMATCH'
            }
        }
        $security = $mysql[0]
    }
    return [pscustomobject]@{ Databases = $databases; Redis = $redis; SecurityMysql = $security }
}

function Enter-FrameworkUsage($Target, [string]$RepoRoot, $Leases, [switch]$Redis) {
    $fields = $Target.PSObject.Properties.Name
    if ('resource_root' -notin $fields) {
        if ('tool' -in $fields -or 'container_id' -in $fields -or 'scope_id' -in $fields -or
            ($Redis -and 'run_id' -in $fields) -or (-not $Redis -and $Target.name.Trim() -eq 'mysql')) {
            throw 'usage MISSING_ROOT'
        }
        # An independently supplied external endpoint has no local lifecycle.
        return
    }
    if ($Redis -and ($Target.run_id -isnot [string] -or [string]::IsNullOrWhiteSpace($Target.run_id))) {
        throw 'usage STALE_RUN'
    }
    if ($Target.resource_root -isnot [string] -or -not [IO.Path]::IsPathRooted($Target.resource_root)) {
        throw 'usage INVALID_ROOT'
    }
    $root = Resolve-OwnedResourceRoot -InputRoot $Target.resource_root -WasBound $true `
        -RepoRoot $RepoRoot -TempAnchor (Join-Path $RepoRoot 'Temp')
    $lifecycle = Enter-LifecycleLock -LockPath (Join-Path $root 'lifecycle.lock')
    try {
        $manifest = Join-Path $root 'resources.json'
        if (-not (Test-Path -LiteralPath $manifest -PathType Leaf)) { throw 'usage STALE_RUN' }
        if ($Redis -or $Target.name -ceq 'mysql') {
            $record = Read-ResourceJson -Path $manifest
            Assert-ResourceOwner $record 'single' $root
            if ($record.run_id -cne $Target.run_id) { throw 'usage STALE_RUN' }
            if ($Redis) {
                if ($Target.host -ne '127.0.0.1' -or $Target.port -ne $record.redis_port) {
                    throw 'usage TARGET_MISMATCH'
                }
                $locks = foreach ($db in ($Target.clients.db | Sort-Object -Unique)) {
                    if ($db -notin $record.allowed_redis_dbs) { throw 'usage INVALID_DB' }
                    "redis-db-$db.lock"
                }
            } else {
                $rows = @($record.database_test_urls)
                if ($rows.Count -ne 1 -or $rows[0].name -cne 'mysql' -or
                    $rows[0].resource_root -cne $Target.resource_root -or
                    $rows[0].run_id -cne $Target.run_id -or $rows[0].url -cne $Target.url -or
                    $rows[0].instance_id -cne $Target.instance_id -or $record.instance_id -cne $Target.instance_id) {
                    throw 'usage TARGET_MISMATCH'
                }
                # Schema export takes mysql-instance.lock for a separate temporary database.
                $locks = 'framework-mysql.lock'
            }
        } else {
            $rows = @(Read-ResourceJson -Path $manifest -Array | Where-Object { $_.name -ceq $Target.name })
            if ($rows.Count -ne 1) { throw 'usage STALE_RUN' }
            $record = $rows[0]
            Assert-ResourceOwner $record 'multidb' $root
            if ($record.run_id -cne $Target.run_id) { throw 'usage STALE_RUN' }
            foreach ($key in @('url', 'instance_id', 'scope_id', 'container_id')) {
                if ($Target.$key -isnot [string] -or [string]::IsNullOrWhiteSpace($Target.$key) -or
                    $record.$key -cne $Target.$key) {
                    throw 'usage TARGET_MISMATCH'
                }
            }
            $locks = "framework-$($Target.name).lock"
        }
        $dir = Join-Path $root 'locks'
        Assert-NoReparseInPathOrAncestors -Path $dir -Label 'locks'
        [void][IO.Directory]::CreateDirectory($dir)
        foreach ($file in $locks) {
            $Leases.Add((Enter-LifecycleLock -LockPath (Join-Path $dir $file)))
        }
    } finally {
        $lifecycle.Dispose()
    }
}

function Invoke-PytestRun(
    [string]$PythonExe,
    [string[]]$Arguments,
    [hashtable]$EnvOverrides,
    [string]$JunitPath,
    [string]$ReportLabel,
    $FrameworkTargets,
    [string]$RepoRoot
) {
    if (Test-Path -LiteralPath $JunitPath) {
        throw 'JUnit report already exists'
    }
    $startInfo = [System.Diagnostics.ProcessStartInfo]::new()
    $startInfo.FileName = $PythonExe
    $startInfo.Arguments = Join-ProcessArguments $Arguments
    $startInfo.WorkingDirectory = (Get-Location).Path
    $startInfo.UseShellExecute = $false
    foreach ($key in $EnvOverrides.Keys) {
        $startInfo.EnvironmentVariables[$key] = [string]$EnvOverrides[$key]
    }
    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $startInfo
    $leases = [System.Collections.Generic.List[IO.FileStream]]::new()
    try {
        foreach ($db in $FrameworkTargets.Databases) {
            Enter-FrameworkUsage -Target $db -RepoRoot $RepoRoot -Leases $leases
        }
        if ($null -ne $FrameworkTargets.SecurityMysql) {
            $startInfo.EnvironmentVariables['DUSHAN_SECURITY_MYSQL'] = ConvertTo-Json -InputObject $FrameworkTargets.SecurityMysql -Depth 100 -Compress
        }
        if ($null -ne $FrameworkTargets.Redis) {
            Enter-FrameworkUsage -Target $FrameworkTargets.Redis -RepoRoot $RepoRoot -Leases $leases -Redis
            # Keep lease metadata in the parent. Leave other fields for strict cache validation.
            $cache = [ordered]@{}
            foreach ($property in $FrameworkTargets.Redis.PSObject.Properties) {
                if ($property.Name -cnotin @('resource_root', 'run_id')) {
                    $cache[$property.Name] = $property.Value
                }
            }
            $startInfo.EnvironmentVariables['DUSHAN_CACHE_TEST_REDIS'] = ConvertTo-Json -InputObject $cache -Depth 100 -Compress
        }
        try {
            $started = $process.Start()
        } catch {
            throw 'pytest START_FAILED'
        }
        if (-not $started) {
            throw 'pytest START_FAILED'
        }
        $process.WaitForExit()
        $exitCode = [int]$process.ExitCode
    } finally {
        $process.Dispose()
        foreach ($lease in $leases) { $lease.Dispose() }
    }

    if ($exitCode -eq 0) {
        if (-not (Test-Path -LiteralPath $JunitPath -PathType Leaf)) {
            throw 'pytest MISSING_REPORT exit=0'
        }
        $xmlText = [System.IO.File]::ReadAllText($JunitPath, $utf8NoBom)
        if ([string]::IsNullOrWhiteSpace($xmlText)) {
            throw 'pytest EMPTY_REPORT exit=0'
        }
        try {
            [xml]$doc = $xmlText
        } catch {
            throw 'pytest INVALID_XML exit=0'
        }
        $suites = @($doc.SelectNodes('//testsuite'))
        if ($suites.Count -eq 0) {
            throw 'pytest MISSING_SUITE exit=0'
        }
        $totalTests = 0
        $totalFailures = 0
        $totalErrors = 0
        $totalSkipped = 0
        foreach ($suite in $suites) {
            if ($suite.HasAttribute('tests')) { $totalTests += [int]$suite.GetAttribute('tests') }
            if ($suite.HasAttribute('failures')) { $totalFailures += [int]$suite.GetAttribute('failures') }
            if ($suite.HasAttribute('errors')) { $totalErrors += [int]$suite.GetAttribute('errors') }
            if ($suite.HasAttribute('skipped')) { $totalSkipped += [int]$suite.GetAttribute('skipped') }
        }
        if ($totalTests -le 0) {
            throw 'pytest NO_TESTS exit=0'
        }
        if ($totalFailures -gt 0 -or $totalErrors -gt 0) {
            throw 'pytest INVALID_RESULT exit=0'
        }
        $passed = $totalTests - $totalSkipped - $totalFailures - $totalErrors
        $summary = "{0}: {1} (tests={2}, passed={3}, skipped={4}, failures={5}, errors={6})" -f $ReportLabel, $JunitPath, $totalTests, $passed, $totalSkipped, $totalFailures, $totalErrors
    } else {
        if (Test-Path -LiteralPath $JunitPath -PathType Leaf) {
            $summary = "{0}: {1} (exit={2})" -f $ReportLabel, $JunitPath, $exitCode
        } else {
            $summary = "{0}: absent (exit={1})" -f $ReportLabel, $exitCode
        }
    }
    return [pscustomobject]@{
        ExitCode = [int]$exitCode
        Summary  = $summary
    }
}
