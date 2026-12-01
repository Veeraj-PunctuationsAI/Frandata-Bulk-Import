# Run the backend test suite and build the reports.
# Usage (from anywhere):  powershell -ExecutionPolicy Bypass -File D:\Frandata_repo\backend\scripts\run_tests.ps1 [extra pytest args]
#   e.g.  ...\run_tests.ps1 tests/matching
$backend = Split-Path -Parent $PSScriptRoot
Set-Location $backend
$py = Join-Path $backend ".venv\Scripts\python.exe"
New-Item -ItemType Directory -Force -Path (Join-Path $backend "reports") | Out-Null

& $py -m pytest -q -rx -p no:cacheprovider --junitxml=reports/junit.xml --html=reports/pytest_report.html --self-contained-html @args
$code = $LASTEXITCODE
& $py scripts/test_report.py reports/junit.xml reports/test_summary.html

Write-Host ""
Write-Host "Summary report : $backend\reports\test_summary.html"
Write-Host "Detailed report: $backend\reports\pytest_report.html"
exit $code
