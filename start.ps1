$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$uvicorn = Join-Path $root ".venv\Scripts\uvicorn.exe"

if (-not (Test-Path $uvicorn)) {
    Write-Error "Virtual environment not found at $uvicorn. Run python -m venv .venv and pip install -r requirements.txt first."
    exit 1
}

Write-Host "Starting Tabify backend on http://127.0.0.1:8000 ..."
$backendProc = Start-Process -FilePath $uvicorn -ArgumentList "backend.app:app", "--reload", "--host", "127.0.0.1", "--port", "8000" -WorkingDirectory $root -PassThru

try {
    Write-Host "Starting Tabify frontend on http://127.0.0.1:5188 ..."
    Push-Location (Join-Path $root "frontend")
    npm run dev
}
finally {
    Pop-Location
    if ($backendProc -and -not $backendProc.HasExited) {
        Write-Host "Stopping backend process $($backendProc.Id)..."
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
