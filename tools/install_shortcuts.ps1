# MacroLab shortcuts (build spec decision 69(6); decisions 194(1.6), 195(1)). Re-running replaces them.
# Creates "MacroLab.lnk" (the full version, this repository, port 8000) and "MacroLab Demo.lnk" (the demo version,
# `serve --demo`, port 8001) on the Desktop and in the Start Menu (Programs). The demo runs from the separate checkout
# ..\macrolab-demo at the tag v1.0-demo-freeze (decision 195(1)), so later work on main never reaches it; it uses this
# repository's .venv, reached from the checkout through a directory junction ..\macrolab-demo\.venv (the tag's launcher
# starts the server with <its own folder>\.venv\Scripts\pythonw.exe). Each runs its launcher with pythonw.exe (no
# console window), with the MacroLab icon. Pin to the taskbar afterwards: right-click the Start Menu entry (or the
# open MacroLab window) and choose "Pin to taskbar".
#
#   powershell -ExecutionPolicy Bypass -File tools\install_shortcuts.ps1

$ErrorActionPreference = "Stop"
$Repo     = Split-Path -Parent $PSScriptRoot
$Pythonw  = Join-Path $Repo ".venv\Scripts\pythonw.exe"
$Launcher = Join-Path $Repo "tools\launch_macrolab.pyw"
$Icon     = Join-Path $Repo "static\favicon.ico"
$DemoRepo = Join-Path (Split-Path -Parent $Repo) "macrolab-demo"
$DemoLauncher = Join-Path $DemoRepo "tools\launch_macrolab.pyw"

foreach ($p in @($Pythonw, $Launcher, $Icon)) {
    if (-not (Test-Path $p)) { throw "Not found: $p" }
}
if (-not (Test-Path $DemoLauncher)) {
    throw ("The demo checkout is missing: $DemoRepo. Create it with " +
           "'git worktree add ..\macrolab-demo v1.0-demo-freeze' and copy demo\CURRENT and the snapshot it names " +
           "into ..\macrolab-demo\demo\, then run this script again.")
}
$DemoVenv = Join-Path $DemoRepo ".venv"
if (-not (Test-Path $DemoVenv)) {
    New-Item -ItemType Junction -Path $DemoVenv -Target (Join-Path $Repo ".venv") | Out-Null
    Write-Output "Created the junction $DemoVenv -> $(Join-Path $Repo '.venv')"
}

$Kinds = @(
    @{ Name = "MacroLab.lnk"; Launcher = $Launcher; Extra = ""; Start = $Repo;
       Description = "MacroLab: start the local server if needed and open it in Brave's app mode" },
    @{ Name = "MacroLab Demo.lnk"; Launcher = $DemoLauncher; Extra = " --demo"; Start = $DemoRepo;
       Description = "MacroLab Demo: the frozen snapshot at v1.0-demo-freeze, read-only, port 8001, in Brave's app mode" }
)

$Shell = New-Object -ComObject WScript.Shell
foreach ($Kind in $Kinds) {
    $Launcher = $Kind.Launcher            # this kind's launcher (the $Kinds table holds both values already)
    $Targets = @(
        (Join-Path ([Environment]::GetFolderPath("Desktop")) $Kind.Name),
        (Join-Path ([Environment]::GetFolderPath("Programs")) $Kind.Name)
    )
    foreach ($Path in $Targets) {
        if (Test-Path $Path) { Remove-Item $Path -Force }
        $Link = $Shell.CreateShortcut($Path)
        $Link.TargetPath       = $Pythonw
        $Link.Arguments        = "`"$Launcher`"" + $Kind.Extra
        $Link.WorkingDirectory = $Kind.Start
        $Link.IconLocation     = "$Icon,0"
        $Link.Description      = $Kind.Description
        $Link.Save()
        Write-Output "Created $Path"
        Write-Output "  target: $Pythonw `"$($Kind.Launcher)`"$($Kind.Extra)"
        Write-Output "  start in: $($Kind.Start)"
    }
}
Write-Output "Done. Pin them: right-click the Start Menu entries 'MacroLab' and 'MacroLab Demo' and choose 'Pin to taskbar'."
