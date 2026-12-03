# Démarre AfriScope, et l'installe au premier lancement.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$backend = Join-Path $root 'backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
$address = 'http://127.0.0.1:8000'

function Test-Url($url) {
    try { $null = Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3; return $true } catch { return $false }
}
function Wait-Until($what, $seconds, $test) {
    Write-Host "Attente : $what..."
    for ($i = 0; $i -lt $seconds; $i += 2) { if (& $test) { return }; Start-Sleep 2 }
    throw "$what ne répond pas."
}
function Invoke-Step($what, $command) {
    Write-Host $what
    & $command
    if ($LASTEXITCODE -ne 0) { throw "Échec : $what" }
}
function Test-Docker {
    $ErrorActionPreference = 'Continue'
    docker info *> $null
    return $LASTEXITCODE -eq 0
}

try {
    Set-Location $root
    if (-not (Test-Path '.env')) {
        $secret = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
        $content = [IO.File]::ReadAllText("$root\.env.example").Replace('POSTGRES_PASSWORD=change-me', "POSTGRES_PASSWORD=$secret")
        [IO.File]::WriteAllText("$root\.env", $content)
    }

    if (-not (Test-Docker)) {
        Start-Process "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
        Wait-Until 'Docker' 180 { Test-Docker }
    }
    Invoke-Step 'Base de données' { cmd /c 'docker compose up -d --wait db 2>&1' }

    if (-not (Test-Url 'http://127.0.0.1:11434/api/tags')) {
        if (Get-Command ollama -ErrorAction SilentlyContinue) {
            Start-Process ollama -ArgumentList 'serve' -WindowStyle Minimized
        } else {
            Write-Warning "Ollama n'est pas installé : l'assistant ne répondra pas (voir README.md)."
        }
    }

    if (-not (Test-Path $python)) {
        Invoke-Step 'Installation de Python (plusieurs minutes)' { py -3.13 -m venv "$backend\.venv" }
        Invoke-Step 'Installation du serveur' { & $python -m pip install -r "$backend\requirements.txt" }
    }
    if (-not (Test-Path 'frontend\out\index.html')) {
        Set-Location "$root\frontend"
        Invoke-Step "Installation de l'interface" { cmd /c 'npm ci 2>&1' }
        Invoke-Step "Compilation de l'interface" { cmd /c 'npm run build 2>&1' }
    }

    if (-not (Test-Url "$address/health")) {
        Set-Location $backend
        Invoke-Step 'Mise à jour de la base' { cmd /c '.venv\Scripts\python -m alembic upgrade head 2>&1' }
        Start-Process $python -ArgumentList '-X', 'utf8', '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000' -WorkingDirectory $backend -WindowStyle Minimized
        Wait-Until 'AfriScope' 120 { Test-Url "$address/health" }
    }
    Write-Host "AfriScope est prêt : $address" -ForegroundColor Green
    if (-not $env:AFRISCOPE_SANS_NAVIGATEUR) { Start-Process $address }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
