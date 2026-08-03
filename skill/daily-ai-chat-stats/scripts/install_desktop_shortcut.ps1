[CmdletBinding()]
param(
    [string]$ShortcutName = 'AI 对话实时统计.lnk',
    [switch]$Launch
)

$ErrorActionPreference = 'Stop'

$skillRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$liveScript = Join-Path $PSScriptRoot 'live_chat_stats.py'
$desktopPath = [Environment]::GetFolderPath('Desktop')
$shortcutPath = Join-Path $desktopPath $ShortcutName
$pythonExe = (& python -c 'import sys; print(sys.executable)').Trim()
$pythonwExe = Join-Path (Split-Path -Parent $pythonExe) 'pythonw.exe'

foreach ($requiredPath in @($skillRoot, $liveScript, $desktopPath, $pythonwExe)) {
    if (-not (Test-Path -LiteralPath $requiredPath)) {
        throw "所需路径不存在：$requiredPath"
    }
}

$shell = New-Object -ComObject WScript.Shell
try {
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = $pythonwExe
    $shortcut.Arguments = '"' + $liveScript + '"'
    $shortcut.WorkingDirectory = $skillRoot
    $shortcut.WindowStyle = 1
    $shortcut.Description = '置顶显示 AI 对话日、周、月、年累计与实时增长量'
    $shortcut.Save()

    $verified = $shell.CreateShortcut($shortcutPath)
    if (-not (Test-Path -LiteralPath $shortcutPath) -or
        $verified.TargetPath -ne $pythonwExe -or
        $verified.WorkingDirectory -ne $skillRoot) {
        throw '桌面快捷方式回读校验失败'
    }
}
finally {
    if ($null -ne $shell) {
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell)
    }
}

$processId = $null
if ($Launch) {
    $process = Start-Process `
        -FilePath $pythonwExe `
        -ArgumentList ('"' + $liveScript + '"') `
        -WorkingDirectory $skillRoot `
        -WindowStyle Normal `
        -PassThru
    $processId = $process.Id
}

[PSCustomObject]@{
    Shortcut = $shortcutPath
    Target = $pythonwExe
    Arguments = '"' + $liveScript + '"'
    WorkingDirectory = $skillRoot
    LaunchedProcessId = $processId
}
