Param(
    [switch]$SkipInstaller,
    [string]$ISCCPath,
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'

Write-Host "== QuickTube build script ==" -ForegroundColor Cyan

# Ubicación del proyecto (carpeta superior a /tools)
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

function Assert-FreeSpace {
    param([string]$Path, [int]$MinGB)
    $root = (Get-Item $Path).PSDrive.Root
    $name = (Get-Item $Path).PSDrive.Name
    $free = (Get-PSDrive -Name $name).Free
    $freeGB = [math]::Round($free / 1GB, 2)
    if ($freeGB -lt $MinGB) {
        throw "Espacio insuficiente en $root ($freeGB GB libres). Libera al menos $MinGB GB y reintenta."
    }
}

# Python de la venv (fallback a python global si no existe)
$VenvPython = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
function Ensure-Venv {
    param([string]$ProjectRoot)
    $VenvPythonLocal = Join-Path $ProjectRoot '.venv\Scripts\python.exe'

    $needCreate = $false
    if (-not (Test-Path $VenvPythonLocal)) { $needCreate = $true }

    if (-not $needCreate) {
        & $VenvPythonLocal -c "import encodings" | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Warning ".venv existe pero está roto (probable venv de otra máquina). Se recreará."
            $needCreate = $true
        }
    }

    if ($needCreate) {
        $VenvDir = Join-Path $ProjectRoot '.venv'
        if (Test-Path $VenvDir) {
            Remove-Item -Recurse -Force $VenvDir
        }
        Write-Host "Creando .venv e instalando dependencias..." -ForegroundColor Yellow
        & python -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) { throw "Falló la creación del entorno virtual (.venv)." }
        $VenvPythonLocal = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
        & $VenvPythonLocal -m pip install --upgrade pip
        if ($LASTEXITCODE -ne 0) { throw "Falló la actualización de pip en .venv." }
        $Req = Join-Path $ProjectRoot 'requirements.txt'
        if (Test-Path $Req) {
            & $VenvPythonLocal -m pip install -r $Req
            if ($LASTEXITCODE -ne 0) { throw "Falló la instalación de requirements.txt en .venv." }
        } else {
            throw "requirements.txt no encontrado. No puedo garantizar build reproducible."
        }
    }

    return $VenvPythonLocal
}

$VenvPython = Ensure-Venv -ProjectRoot $ProjectRoot

if ($Clean) {
    if (Test-Path (Join-Path $ProjectRoot 'dist')) { Remove-Item -Recurse -Force (Join-Path $ProjectRoot 'dist') }
    if (Test-Path (Join-Path $ProjectRoot 'build')) { Remove-Item -Recurse -Force (Join-Path $ProjectRoot 'build') }
}

Assert-FreeSpace -Path $ProjectRoot -MinGB 3

# 1) Compilar EXE con PyInstaller (usando el spec)
Write-Host "[1/2] Compilando EXE con PyInstaller..." -ForegroundColor Yellow
& $VenvPython -m PyInstaller --noconfirm 'QuickTube.spec'
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falló con exit code $LASTEXITCODE" }
Write-Host "PyInstaller finalizado. Artefactos en: $ProjectRoot\dist" -ForegroundColor Green

if ($SkipInstaller) {
    Write-Host "Se omitió el instalador por parámetro -SkipInstaller." -ForegroundColor Yellow
    exit 0
}

# 2) Buscar Inno Setup (ISCC.exe)
Write-Host "[2/2] Buscando Inno Setup (ISCC.exe) para generar instalador..." -ForegroundColor Yellow

function Get-ISCCPath {
    $regPaths = @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\ISCC.exe',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\ISCC.exe'
    )
    foreach ($rp in $regPaths) {
        try {
            $item = Get-ItemProperty -Path $rp -ErrorAction Stop
            if ($item -and $item.Path) { return $item.Path }
        } catch {}
    }
    $candidatePaths = @(
        'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
        'C:\Program Files\Inno Setup 6\ISCC.exe',
        'D:\APPS INSTALLED\Inno Setup 6\ISCC.exe'
    )
    foreach ($cp in $candidatePaths) {
        if (Test-Path $cp) { return $cp }
    }
    return $null
}

${ISCC} = $null
if ($ISCCPath) {
    if (Test-Path $ISCCPath) {
        ${ISCC} = $ISCCPath
    } else {
        Write-Warning "Ruta de ISCC proporcionada no válida: $ISCCPath"
    }
}
if (-not ${ISCC}) {
    ${ISCC} = Get-ISCCPath
}
if (-not ${ISCC}) {
    Write-Warning "Inno Setup no encontrado. Instálalo desde https://jrsoftware.org/isinfo.php y vuelve a ejecutar este script."
    Write-Host "Puedes compilar solo el EXE con: powershell -ExecutionPolicy Bypass -File .\\tools\\build.ps1 -SkipInstaller" -ForegroundColor DarkGray
    exit 0
}

Write-Host "Usando ISCC: ${ISCC}" -ForegroundColor DarkCyan
& ${ISCC} 'QuickTube.iss'
$setupPath = Join-Path $ProjectRoot 'dist\QuickTube-Setup.exe'
Write-Host "Instalador generado. Revisa: $setupPath" -ForegroundColor Green
