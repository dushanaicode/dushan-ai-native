param(
    [string]$Python = (Join-Path $PSScriptRoot '.venv/Scripts/python.exe'),
    [string[]]$Paths,
    [string]$TempRoot,
    [switch]$IncludeSmoke
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tools\test-resources\resource-common.ps1')

$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$pytestIni = Join-Path $PSScriptRoot 'pytest.ini'
$resolvedPython = Resolve-PythonExecutable -PythonPath $Python

$selectedRelative = if ($PSBoundParameters.ContainsKey('Paths')) {
    $Paths
} else {
    Get-PytestIniTestPaths -IniPath $pytestIni
}
$testPaths = Resolve-TestTargetPaths -TestRoot $PSScriptRoot -Items $selectedRelative -ParameterName 'Paths'
$frameworkTargets = Get-FrameworkTargets
$runRoot = Resolve-ControlledTempRoot `
    -InputTempRoot $TempRoot `
    -WasBound ($PSBoundParameters.ContainsKey('TempRoot')) `
    -RepoRoot $repoRoot `
    -DefaultLeaf 'dushan-tests'

$junitPath = Join-Path $runRoot 'results.xml'
$envOverrides = @{
    TEMP                           = $runRoot
    TMP                            = $runRoot
    TMPDIR                         = $runRoot
    PYTHONDONTWRITEBYTECODE        = '1'
    PYTHONUTF8                     = '1'
    PYTHONIOENCODING               = 'utf-8'
    PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
}
$arguments = @('-B', '-m', 'pytest', '-p', 'pytest_asyncio.plugin', '-c', $pytestIni) +
             $testPaths + @(
                 '--basetemp', (Join-Path $runRoot 'fixtures'),
                 '-o', ('cache_dir=' + (Join-Path $runRoot 'cache')),
                 '--junitxml', $junitPath
             )
if (-not $IncludeSmoke) {
    $arguments += @('-m', 'not smoke')
}
$runResult = Invoke-PytestRun `
    -PythonExe $resolvedPython `
    -Arguments $arguments `
    -EnvOverrides $envOverrides `
    -FrameworkTargets $frameworkTargets -RepoRoot $repoRoot `
    -JunitPath $junitPath `
    -ReportLabel 'JUnit report'
Write-Output $runResult.Summary
exit $runResult.ExitCode
