#requires -Version 5.1
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $RootDir) { $RootDir = (Get-Location).Path }

function Find-Python312 {
    $candidates = @()
    foreach ($name in @('python3.13', 'python3.12', 'python3', 'python')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) { $candidates += $cmd.Source }
    }
    $pyLauncher = Get-Command 'py' -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        foreach ($ver in @('-3.13', '-3.12')) {
            try {
                $p = & $pyLauncher.Source $ver -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $p) { $candidates += $p.Trim() }
            } catch {}
        }
    }
    if ($env:LOCALAPPDATA) {
        $found = Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA 'Programs\Python') -Filter 'python.exe' -Recurse -Depth 2 -ErrorAction SilentlyContinue
        foreach ($f in $found) { $candidates += $f.FullName }
    }

    foreach ($cand in ($candidates | Select-Object -Unique)) {
        try {
            $ok = & $cand -I -c "import sys; print('OK' if sys.version_info >= (3, 12) else 'OLD')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ok -eq 'OK') {
                return $cand
            }
        } catch {}
    }
    return $null
}

Write-Host '=== Voice Hub: установка Windows-клиента ===' -ForegroundColor Cyan

$pythonExe = Find-Python312
if (-not $pythonExe) {
    Write-Host 'Ошибка: не найден Python 3.12 или новее.' -ForegroundColor Red
    Write-Host 'Установите одной командой: winget install Python.Python.3.12' -ForegroundColor Yellow
    exit 1
}
Write-Host "[1/4] Python найден: $pythonExe"

$venvDir = Join-Path $RootDir '.venv'
$venvPython = Join-Path $venvDir 'Scripts\python.exe'
if (-not (Test-Path $venvPython)) {
    Write-Host '[2/4] Создаю виртуальное окружение .venv...'
    & $pythonExe -m venv $venvDir
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host '[2/4] Виртуальное окружение .venv уже существует.'
}

Write-Host '[3/4] Устанавливаю зависимости desktop/requirements.txt...'
& $venvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $venvPython -m pip install -r (Join-Path $RootDir 'desktop\requirements.txt')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host '[4/4] Проверяю и скачиваю локальную модель GigaAM-Dev-Q8_0.gguf (~243 МБ)...'
$prevPyPath = $env:PYTHONPATH
$env:PYTHONPATH = Join-Path $RootDir 'desktop'
try {
    & $venvPython -m app.local_stt --download
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    $env:PYTHONPATH = $prevPyPath
}

Write-Host ''
Write-Host 'Готово! Запускайте Voice Hub командой:' -ForegroundColor Green
Write-Host '  .\desktop\start.bat' -ForegroundColor White
Write-Host 'Хоткей по умолчанию: Ctrl+Shift+Space (смена режима и настроек — в трее).'
