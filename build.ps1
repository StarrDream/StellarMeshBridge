# Build StellarMeshBridge.exe using local isolated venv + PyInstaller
$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir
if (-not $env:USERPROFILE -and $env:HOME) {
    $env:USERPROFILE = $env:HOME
}
if (-not $env:SystemDrive) {
    $env:SystemDrive = "C:"
}


$VenvDir = Join-Path $ScriptDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[1/4] Creating isolated Python venv..."
    python -m venv $VenvDir
}

Write-Host "[2/4] Syntax check..."
& $VenvPython -m py_compile blender_env.py blender_worker.py converter.py threejs_prompt.py unity_helper.py unity_shaders.py win_dnd.py mcp_server.py app.py
if ($LASTEXITCODE -ne 0) { throw "Python syntax check failed (exit $LASTEXITCODE)" }

Write-Host "[3/4] Ensuring PyInstaller is installed in venv..."
& $VenvPython -m pip install --upgrade pip --quiet
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed (exit $LASTEXITCODE)" }
& $VenvPython -m pip install pyinstaller --quiet
if ($LASTEXITCODE -ne 0) { throw "PyInstaller install failed (exit $LASTEXITCODE)" }

Write-Host "[4/4] Building StellarMeshBridge.exe..."
& $VenvPython -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "StellarMeshBridge" `
    --version-file "version_info.txt" `
    --add-data "blender_worker.py;." `
    --add-data "prompts;prompts" `
    app.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed (exit $LASTEXITCODE)" }
$BuiltExe = Join-Path $ScriptDir "dist\StellarMeshBridge.exe"
$WorkspaceExe = Join-Path (Split-Path -Parent $ScriptDir) "StellarMeshBridge.exe"
Copy-Item -Path $BuiltExe -Destination $WorkspaceExe -Force
$PromptSrcDir = Join-Path $ScriptDir "prompts"
if (Test-Path $PromptSrcDir) {
    $DistPrompts = Join-Path $ScriptDir "dist\prompts"
    Copy-Item -Path $PromptSrcDir -Destination $DistPrompts -Recurse -Force
}

Write-Host ""
Write-Host "Build succeeded:"
Write-Host "  - $BuiltExe"
Write-Host "  - $WorkspaceExe"
