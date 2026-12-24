param(
    [Parameter(Mandatory = $true)][string]$RedisFile,
    [string[]]$Path = @('framework/starter_cache'),
    [string]$DatabaseTargets,
    [string]$Python = (Join-Path $PSScriptRoot '.venv/Scripts/python.exe'),
    [string]$TempRoot
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tools\test-resources\resource-common.ps1')

$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$pytestIni = Join-Path $PSScriptRoot 'pytest.ini'
$resolvedPython = Resolve-PythonExecutable -PythonPath $Python
$testPaths = Resolve-TestTargetPaths -TestRoot $PSScriptRoot -Items $Path -ParameterName 'Path'

if ([string]::IsNullOrWhiteSpace($RedisFile) -or -not (Test-Path -LiteralPath $RedisFile -PathType Leaf)) {
    throw "Redis targets file not found: $RedisFile"
}
$redis = [System.IO.File]::ReadAllText((Resolve-Path -LiteralPath $RedisFile -ErrorAction Stop).Path, $utf8NoBom)
$targets = $env:DUSHAN_DATABASE_TEST_URLS

$envOverrides = @{
    PYTHONDONTWRITEBYTECODE        = '1'
    PYTHONUTF8                     = '1'
    PYTHONIOENCODING               = 'utf-8'
    PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
}
if ($PSBoundParameters.ContainsKey('DatabaseTargets')) {
    if ([string]::IsNullOrWhiteSpace($DatabaseTargets)) {
        throw '-DatabaseTargets must not be empty'
    }
    if (-not (Test-Path -LiteralPath $DatabaseTargets -PathType Leaf)) {
        throw "Database targets file not found: $DatabaseTargets"
    }
    $targets = [System.IO.File]::ReadAllText((Resolve-Path -LiteralPath $DatabaseTargets -ErrorAction Stop).Path, $utf8NoBom)
    $envOverrides['DUSHAN_DATABASE_TEST_URLS'] = $targets
}

$frameworkTargets = Get-FrameworkTargets -RedisJson $redis -DatabaseJson $targets
$runRoot = Resolve-ControlledTempRoot `
    -InputTempRoot $TempRoot `
    -WasBound ($PSBoundParameters.ContainsKey('TempRoot')) `
    -RepoRoot $repoRoot `
    -DefaultLeaf 'cache-tests'
$envOverrides['TEMP'] = $runRoot
$envOverrides['TMP'] = $runRoot
$envOverrides['TMPDIR'] = $runRoot

$junitPath = Join-Path $runRoot 'results.xml'
$arguments = @('-B', '-m', 'pytest', '-p', 'pytest_asyncio.plugin', '-c', $pytestIni) +
             $testPaths + @(
                 '--basetemp', (Join-Path $runRoot 'fixtures'),
                 '-o', ('cache_dir=' + (Join-Path $runRoot 'cache')),
                 '--junitxml', $junitPath
             )
$runResult = Invoke-PytestRun `
    -PythonExe $resolvedPython `
    -Arguments $arguments `
    -EnvOverrides $envOverrides `
    -FrameworkTargets $frameworkTargets -RepoRoot $repoRoot `
    -JunitPath $junitPath `
    -ReportLabel 'Cache test report'
Write-Output $runResult.Summary
exit $runResult.ExitCode
