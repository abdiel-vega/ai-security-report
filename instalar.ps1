# Atajo para Windows: busca Python 3.10+ y corre scripts/instalar.py con los mismos argumentos.
# Uso: powershell -ExecutionPolicy Bypass -File .\instalar.ps1 [argumentos]
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = "1"
foreach ($c in @(".\.venv\Scripts\python.exe", "py -3", "python", "python3")) {
    $partes = $c.Split(" ")
    $exe = $partes[0]
    $extra = @($partes | Select-Object -Skip 1)
    if (Get-Command $exe -ErrorAction SilentlyContinue) {
        & $exe @extra -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>$null
        if ($LASTEXITCODE -eq 0) {
            & $exe @extra scripts/instalar.py @args
            exit $LASTEXITCODE
        }
    }
}
Write-Host "ERROR: se necesita Python 3.10 o mas reciente (ver README, paso 1)."
exit 1
