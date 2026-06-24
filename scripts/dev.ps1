# ArcGIS AI — tek komutla gelistirme ortami
# Kullanim: .\scripts\dev.ps1
# make yoksa: powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

function Ensure-Venv {
    if (-not (Test-Path ".venv\Scripts\python.exe")) {
        Write-Host "Sanal ortam olusturuluyor..."
        python -m venv .venv
    }
}

function Ensure-Deps {
    Ensure-Venv
    $pip = ".\.venv\Scripts\pip.exe"
    & $pip install -q -r requirements.txt
    if (-not (Test-Path "desktop\node_modules")) {
        Push-Location desktop
        npm install
        Pop-Location
    }
}

function Start-PostgisIfAvailable {
    Write-Host "PostGIS baslatiliyor (Docker yoksa atlanir)..."
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Warning "Docker bulunamadi; PostGIS atlandi."
        return
    }

    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = docker compose up -d 2>&1
        if ($LASTEXITCODE -eq 0) {
            Write-Host "PostGIS container baslatildi."
        } else {
            Write-Warning "PostGIS baslatilamadi (Docker Desktop kapali veya hazir degil). Uygulama PostGIS olmadan devam ediyor."
            if ($output) {
                Write-Warning ($output | Out-String).Trim()
            }
        }
    } finally {
        $ErrorActionPreference = $prev
    }
}

Write-Host "Bagimliliklar kontrol ediliyor..."
Ensure-Deps

Start-PostgisIfAvailable

Write-Host "Masaustu uygulama baslatiliyor (API Electron ile birlikte acilir)..."
Push-Location desktop
npm run dev
Pop-Location
