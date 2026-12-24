param(
    [Parameter(Mandatory = $true)][string]$TargetsFile,
    [string]$Python = (Join-Path $PSScriptRoot '.venv/Scripts/python.exe'),
    [string]$TempRoot,
    [string[]]$Paths = @('framework/starter_database')
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tools\test-resources\resource-common.ps1')

$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$pytestIni = Join-Path $PSScriptRoot 'pytest.ini'
$resolvedPython = Resolve-PythonExecutable -PythonPath $Python
$testPaths = Resolve-TestTargetPaths -TestRoot $PSScriptRoot -Items $Paths -ParameterName 'Paths'

if ([string]::IsNullOrWhiteSpace($TargetsFile) -or -not (Test-Path -LiteralPath $TargetsFile -PathType Leaf)) {
    throw "Database targets file not found: $TargetsFile"
}
$targets = [System.IO.File]::ReadAllText((Resolve-Path -LiteralPath $TargetsFile -ErrorAction Stop).Path, $utf8NoBom)
$frameworkTargets = Get-FrameworkTargets -DatabaseJson $targets
$targetNames = @($frameworkTargets.Databases.name)

$runRoot = Resolve-ControlledTempRoot `
    -InputTempRoot $TempRoot `
    -WasBound ($PSBoundParameters.ContainsKey('TempRoot')) `
    -RepoRoot $repoRoot `
    -DefaultLeaf 'database-tests'

$junitPath = Join-Path $runRoot 'results.xml'
$envOverrides = @{
    TEMP                           = $runRoot
    TMP                            = $runRoot
    TMPDIR                         = $runRoot
    PYTHONDONTWRITEBYTECODE        = '1'
    PYTHONUTF8                     = '1'
    PYTHONIOENCODING               = 'utf-8'
    PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
    DUSHAN_DATABASE_TEST_URLS      = $targets
}
Write-Output ("Validated external database targets ({0}): {1}" -f $targetNames.Count, ($targetNames -join ', '))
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
    -ReportLabel 'Database test report'
Write-Output $runResult.Summary
exit $runResult.ExitCode
