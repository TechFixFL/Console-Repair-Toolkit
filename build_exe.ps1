# Build standalone 64-bit Windows executable for Console Repair Toolkit (PS5 & Xbox)
$ErrorActionPreference = "Stop"

$root = $PSScriptRoot
$pyinstaller = Join-Path $root ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $pyinstaller)) {
    $pyinstaller = "pyinstaller"
}

$argsList = @(
    "--onefile",
    "--windowed",
    "--name", "Console_Repair_Toolkit",
    "--paths", $root,
    "--hidden-import", "serial.tools.list_ports",
    "--distpath", (Join-Path $root "dist"),
    "--workpath", (Join-Path $root "build"),
    "--specpath", $root
)

$dllPath = Join-Path $root "CH341DLLA64.DLL"
if (Test-Path $dllPath) {
    Write-Host "Bundling 64-bit CH341DLLA64.DLL..."
    $argsList += @("--add-binary", "$dllPath;.")
} else {
    Write-Warning "CH341DLLA64.DLL not found in $root — building without bundled CH341A DLL."
}

$boardsDir = Join-Path $root "assets\boards"
if (Test-Path $boardsDir) {
    Write-Host "Bundling CC0 board reference photos from assets\boards..."
    $argsList += @("--add-data", "$boardsDir;assets\boards")
}

$argsList += (Join-Path $root "ps5_repair_toolkit_gui.py")

& $pyinstaller @argsList
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

$exe = Join-Path $root "dist\Console_Repair_Toolkit.exe"
$hash = (Get-FileHash $exe -Algorithm SHA256).Hash
Write-Host ""
Write-Host "Build complete: $exe"
Write-Host "SHA256: $hash"
