$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$py = Join-Path $root 'venv\Scripts\python.exe'
if (-not (Test-Path $py)) {
    throw 'Virtual environment not found. Create venv and install requirements.txt first.'
}

foreach ($port in 8501, 8000) {
    $owners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique)
    if ($owners.Count -gt 0) {
        throw "Port $port is already in use. Stop the existing process before starting Carbon Cascade."
    }
}

function Test-Port([int]$port) {
    return [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

# Keep one source of truth for the local model name.
$workerSource = Get-Content -Raw (Join-Path $root 'local_worker.py')
$modelMatch = [regex]::Match($workerSource, '(?m)^\s*DEFAULT_LOCAL_MODEL\s*=\s*["'']([^"'']+)["'']')
if (-not $modelMatch.Success) {
    throw 'DEFAULT_LOCAL_MODEL was not found in local_worker.py.'
}
$model = $modelMatch.Groups[1].Value

$ollamaCmd = Get-Command ollama -ErrorAction SilentlyContinue
if (-not (Test-Port 11434)) {
    if (-not $ollamaCmd) {
        throw 'Ollama is not running and the ollama command was not found. Install Ollama first.'
    }
    Write-Host 'Starting Ollama...'
    Start-Process -FilePath $ollamaCmd.Source -ArgumentList 'serve' -WorkingDirectory $root -WindowStyle Minimized
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        if (Test-Port 11434) { break }
    }
    if (-not (Test-Port 11434)) {
        throw 'Ollama did not start on port 11434.'
    }
}

if ($ollamaCmd) {
    $installed = @(& ollama list 2>$null | Select-String -SimpleMatch $model)
    if ($installed.Count -eq 0) {
        Write-Host "Pulling local model $model (first run only)..."
        & ollama pull $model
        if ($LASTEXITCODE -ne 0) {
            throw "Could not pull $model."
        }
    }
} else {
    Write-Host 'Ollama CLI not found; assuming the existing Ollama service already has the model.'
}

$workerArgs = '-m uvicorn local_worker:app --host 127.0.0.1 --port 8000'
Start-Process -FilePath $py -ArgumentList $workerArgs -WorkingDirectory $root -WindowStyle Minimized

Start-Sleep -Seconds 2

# Bind to loopback by default. Set CARBON_CASCADE_BIND_ADDRESS=0.0.0.0 only when
# the dashboard intentionally needs to be reachable from other machines.
$bind = if ($env:CARBON_CASCADE_BIND_ADDRESS) { $env:CARBON_CASCADE_BIND_ADDRESS } else { '127.0.0.1' }
$siteArgs = "-m streamlit run dashboard.py --server.port 8501 --server.address $bind"
Start-Process -FilePath $py -ArgumentList $siteArgs -WorkingDirectory $root

Write-Host 'Carbon Cascade is starting.'
Write-Host "Local model:   $model"
Write-Host 'Site:          http://localhost:8501'
Write-Host 'Worker health: http://127.0.0.1:8000/health'
Write-Host 'Close the new windows (or stop their processes) to shut it down.'
