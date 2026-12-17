<#
.SYNOPSIS
    Build fully self-contained, relocatable Windows x64 Portable ZIP packages for Feynman Agent.
    Produces zero-Python-required Lite and/or Full (with bundled offline multilingual model) editions.

.EXAMPLE
    .\scripts\build_portable_win64.ps1 -Version "0.2.0" -BuildBoth
#>
param(
    [string]$Version = "0.2.0",
    [string]$PythonTag = "20250317",
    [string]$PythonVersion = "3.12.9",
    [switch]$IncludeModel,
    [switch]$BuildBoth,
    [string]$OutputDir = "dist\portable",
    [switch]$SkipVerify
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$OutPath = if ([System.IO.Path]::IsPathRooted($OutputDir)) { $OutputDir } else { Join-Path $RepoRoot $OutputDir }
$WorkDir = Join-Path $OutPath "_work"
$StageDir = Join-Path $WorkDir "FeynmanAgent"
$RuntimeDir = Join-Path $StageDir "runtime"

New-Item -ItemType Directory -Force -Path $OutPath | Out-Null
if (Test-Path $WorkDir) {
    Remove-Item -Recurse -Force $WorkDir
}
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null

# 1. Download Astral python-build-standalone (relocatable embedded CPython 3.12 for Windows x64)
$PyArchiveName = "cpython-$PythonVersion+$PythonTag-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
$PyUrl = "https://github.com/astral-sh/python-build-standalone/releases/download/$PythonTag/$PyArchiveName"
$CacheDir = Join-Path $OutPath "_cache"
New-Item -ItemType Directory -Force -Path $CacheDir | Out-Null
$PyArchivePath = Join-Path $CacheDir $PyArchiveName

if (-not (Test-Path $PyArchivePath)) {
    Write-Host "[1/6] Downloading relocatable Python $PythonVersion ($PythonTag)..."
    Invoke-WebRequest -Uri $PyUrl -OutFile $PyArchivePath -UseBasicParsing
} else {
    Write-Host "[1/6] Reusing cached Python archive: $PyArchiveName"
}

Write-Host "[2/6] Extracting standalone Python runtime..."
$ExtractTmp = Join-Path $WorkDir "py_extract"
New-Item -ItemType Directory -Force -Path $ExtractTmp | Out-Null
tar -xzf $PyArchivePath -C $ExtractTmp
if ($LASTEXITCODE -ne 0) { throw "Failed to extract $PyArchivePath" }
Move-Item (Join-Path $ExtractTmp "python") $RuntimeDir
Remove-Item -Recurse -Force $ExtractTmp

$PyExe = Join-Path $RuntimeDir "python.exe"
if (-not (Test-Path $PyExe)) { throw "Standalone python.exe missing at $PyExe" }

# 2. Install feynman-agent (non-editable wheel) directly into runtime\Lib\site-packages
Write-Host "[3/6] Installing feynman-agent and dependencies into portable runtime..."
& $PyExe -m pip install --upgrade pip --no-cache-dir --no-warn-script-location
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }
& $PyExe -m pip install --no-cache-dir --no-warn-script-location $RepoRoot
if ($LASTEXITCODE -ne 0) { throw "feynman-agent install failed" }

# Trim unnecessary caches to keep zip lean
Get-ChildItem -Path $RuntimeDir -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

# 3. Write 100% relocatable launchers and bundle README
Write-Host "[4/6] Writing portable launchers (Start-Feynman.bat, feynman-mcp.bat, feynman-cli.bat)..."
Copy-Item (Join-Path $RepoRoot "Start-Feynman.bat") (Join-Path $StageDir "Start-Feynman.bat")
Copy-Item (Join-Path $RepoRoot "LICENSE") (Join-Path $StageDir "LICENSE")
Copy-Item (Join-Path $RepoRoot "README.md") (Join-Path $StageDir "README.md")
Copy-Item (Join-Path $RepoRoot "README.zh-CN.md") (Join-Path $StageDir "README.zh-CN.md")

@'
@echo off
setlocal
set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
set "FEYNMAN_HOME=%ROOT_DIR%"
set "ANONYMIZED_TELEMETRY=False"
set "CHROMA_TELEMETRY=False"
set "HF_HUB_DISABLE_PROGRESS_BARS=1"
"%ROOT_DIR%\runtime\python.exe" -m feynman_agent.adapters.mcp_server %*
endlocal
'@ | Set-Content -Path (Join-Path $StageDir "feynman-mcp.bat") -Encoding Ascii

@'
@echo off
setlocal
chcp 65001 >nul 2>&1
set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
set "FEYNMAN_HOME=%ROOT_DIR%"
set "ANONYMIZED_TELEMETRY=False"
set "CHROMA_TELEMETRY=False"
"%ROOT_DIR%\runtime\python.exe" -m feynman_agent.adapters.cli %*
endlocal
'@ | Set-Content -Path (Join-Path $StageDir "feynman-cli.bat") -Encoding Ascii

@'
Feynman Agent - Windows Portable Edition
========================================

1. Double-click Start-Feynman.bat to open the Web UI in your browser.
   No Python or Git installation is required.
2. In the left sidebar -> "Model & Key Settings", enter your OpenAI-compatible
   Base URL, Model, and API Key (encrypted locally via Windows DPAPI).
3. Drop any PDF paper or tutorial and start reading!

MCP Harness Setup (DeepSeek Harness / Cursor / Claude Desktop):
- Command: <unzipped-folder>\feynman-mcp.bat
- Args:    []
- Env:     DATA_DIR=<unzipped-folder>\data

CLI Usage:
- Run .\feynman-cli.bat --help in PowerShell or Command Prompt.
'@ | Set-Content -Path (Join-Path $StageDir "QUICKSTART.txt") -Encoding UTF8

New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "data") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "models") | Out-Null

$CreatedZips = @()

function Compress-Bundle([string]$ZipPath) {
    if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }
    Write-Host "    Packing $ZipPath ..."
    Compress-Archive -Path $StageDir -DestinationPath $ZipPath -CompressionLevel Optimal
    return $ZipPath
}

# 4. Build Lite ZIP (if requested or BuildBoth)
if ($BuildBoth -or (-not $IncludeModel)) {
    Write-Host "[5/6] Building Lite Portable ZIP..."
    $LiteZip = Join-Path $OutPath "FeynmanAgent-v$Version-win64-lite.zip"
    $CreatedZips += (Compress-Bundle $LiteZip)
}

# 5. Build Full ZIP with offline multilingual ONNX model bundled
if ($BuildBoth -or $IncludeModel) {
    Write-Host "[5/6] Bundling offline multilingual ONNX model for Full Portable ZIP..."
    $ModelDirName = "paraphrase-multilingual-MiniLM-L12-v2-onnx-Q"
    $TargetModelDir = Join-Path $StageDir "models\$ModelDirName"
    $LocalModelDir = Join-Path $RepoRoot "models\$ModelDirName"

    if (Test-Path (Join-Path $LocalModelDir "model_optimized.onnx")) {
        Write-Host "    Copying local offline model from $LocalModelDir..."
        New-Item -ItemType Directory -Force -Path $TargetModelDir | Out-Null
        foreach ($f in @("model_optimized.onnx", "tokenizer.json", "tokenizer_config.json", "config.json", "special_tokens_map.json")) {
            $src = Join-Path $LocalModelDir $f
            if (Test-Path $src) { Copy-Item $src (Join-Path $TargetModelDir $f) }
        }
    } else {
        Write-Host "    Downloading Qdrant/$ModelDirName via huggingface_hub..."
        & $PyExe -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='Qdrant/$ModelDirName', local_dir=r'$TargetModelDir', allow_patterns=['model_optimized.onnx','tokenizer.json','tokenizer_config.json','config.json','special_tokens_map.json'])"
        if ($LASTEXITCODE -ne 0) { throw "Failed to download offline ONNX model" }
    }

    $FullZip = Join-Path $OutPath "FeynmanAgent-v$Version-win64-full.zip"
    $CreatedZips += (Compress-Bundle $FullZip)
}

# 6. Automated relocation smoke test on the created archive(s)
if (-not $SkipVerify) {
    Write-Host "[6/6] Running relocation smoke verification..."
    $VerifyDir = Join-Path $WorkDir "verify_relocated"
    $TestZip = $CreatedZips[-1]
    Expand-Archive -Path $TestZip -DestinationPath $VerifyDir -Force
    $RelocatedRoot = Join-Path $VerifyDir "FeynmanAgent"

    & (Join-Path $RelocatedRoot "feynman-cli.bat") profiles
    if ($LASTEXITCODE -ne 0) { throw "Portable CLI profiles verification failed" }

    & (Join-Path $RelocatedRoot "feynman-cli.bat") config show
    if ($LASTEXITCODE -ne 0) { throw "Portable CLI config verification failed" }

    $RelocPy = Join-Path $RelocatedRoot "runtime\python.exe"
    $env:FEYNMAN_HOME = $RelocatedRoot
    & $RelocPy -c "from pathlib import Path; from feynman_agent.config import get_settings; from feynman_agent.adapters import mcp_server; s = get_settings(); assert s.data_dir == (Path(r'$RelocatedRoot') / 'data').resolve(), f'Bad data_dir: {s.data_dir}'; print('PORTABLE RELOCATION CHECK PASSED:', s.data_dir)"
    if ($LASTEXITCODE -ne 0) { throw "Portable relocation Python assertion failed" }
    Remove-Item Env:\FEYNMAN_HOME -ErrorAction SilentlyContinue
}

# Generate SHA256SUMS.txt
$ChecksumsPath = Join-Path $OutPath "SHA256SUMS.txt"
$Lines = foreach ($zip in $CreatedZips) {
    $hash = (Get-FileHash -Path $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $(Split-Path $zip -Leaf)"
}
$Lines | Set-Content -Path $ChecksumsPath -Encoding Ascii

Write-Host ""
Write-Host "Build complete! Artifacts:"
foreach ($zip in $CreatedZips) {
    $mb = [math]::Round((Get-Item $zip).Length / 1MB, 1)
    Write-Host "  - $zip ($mb MB)"
}
Write-Host "  - $ChecksumsPath"
