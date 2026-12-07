# MacroLab shortcuts (build spec decision 69(6); decision 194(1.6)). Run once by Anvith; re-running replaces them.
# Creates "MacroLab.lnk" (the full version, port 8000) and "MacroLab Demo.lnk" (the demo version, `serve --demo`, port
# 8001, a frozen snapshot) on the Desktop and in the Start Menu (Programs). Each runs the launcher with pythonw.exe (no
# console window) in the repository folder, with the MacroLab icon. Pin to the taskbar afterwards: right-click the
# Start Menu entry (or the open MacroLab window) and choose "Pin to taskbar".
#
#   powershell -ExecutionPolicy Bypass -File tools\install_shortcuts.ps1

$ErrorActionPreference = "Stop"
$Repo     = Split-Path -Parent $PSScriptRoot
$Pythonw  = Join-Path $Repo ".venv\Scripts\pythonw.exe"
$Launcher = Join-Path $Repo "tools\launch_macrolab.pyw"
$Icon     = Join-Path $Repo "static\favicon.ico"

foreach ($p in @($Pythonw, $Launcher, $Icon)) {
    if (-not (Test-Path $p)) { throw "Not found: $p" }
}

$Kinds = @(
    @{ Name = "MacroLab.lnk"; Extra = "";
       Description = "MacroLab: start the local server if needed and open it in Brave's app mode" },
    @{ Name = "MacroLab Demo.lnk"; Extra = " --demo";
       Description = "MacroLab Demo: the frozen snapshot, read-only, port 8001, in Brave's app mode" }
)

$Shell = New-Object -ComObject WScript.Shell
foreach ($Kind in $Kinds) {
    $Targets = @(
        (Join-Path ([Environment]::GetFolderPath("Desktop")) $Kind.Name),
        (Join-Path ([Environment]::GetFolderPath("Programs")) $Kind.Name)
    )
    foreach ($Path in $Targets) {
        if (Test-Path $Path) { Remove-Item $Path -Force }
        $Link = $Shell.CreateShortcut($Path)
        $Link.TargetPath       = $Pythonw
        $Link.Arguments        = "`"$Launcher`"" + $Kind.Extra
        $Link.WorkingDirectory = $Repo
        $Link.IconLocation     = "$Icon,0"
        $Link.Description      = $Kind.Description
        $Link.Save()
        Write-Output "Created $Path"
        Write-Output "  target: $Pythonw `"$Launcher`"$($Kind.Extra)"
        Write-Output "  start in: $Repo"
    }
}
Write-Output "Done. Pin them: right-click the Start Menu entries 'MacroLab' and 'MacroLab Demo' and choose 'Pin to taskbar'."
