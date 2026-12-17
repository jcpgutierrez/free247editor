# Dropcut + free 24/7 AI Editor: one-paste installer for Windows 10/11.
# Paste into PowerShell:
#   irm https://raw.githubusercontent.com/jcpgutierrez/free247editor/main/install/install-windows.ps1 | iex
# Installs Python, ffmpeg, yt-dlp, Node, Git (with winget), Pillow and HyperFrames, puts Dropcut and the
# free editor in Documents already connected, picks the graphics engine by RAM, and opens Dropcut.
# Safe to run again.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$KitRepo = if ($env:FREE247_REPO) { $env:FREE247_REPO } else { 'https://github.com/jcpgutierrez/free247editor.git' }
$Docs = if ($env:INSTALL_DIR) { $env:INSTALL_DIR } else { [Environment]::GetFolderPath('MyDocuments') }
$Port = if ($env:DROPCUT_PORT) { $env:DROPCUT_PORT } else { '4220' }

function Say($m) { Write-Host "`n== $m" -ForegroundColor Yellow }
function Ok($m) { Write-Host "   $m" }
function Stop-Install($m) { Write-Host "`nINSTALL STOPPED: $m" -ForegroundColor Red; throw 'install stopped' }
function Reload-Path { $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User') }
function Has($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
# A Python that really runs (3.9+), as a full path. The py launcher can point at an old Python whose folder is
# gone (a removed D: drive, a deleted folder): that must count as "no Python", never stop the install.
function Test-Py($exe, $pre) {
  $ErrorActionPreference = 'Continue'
  try {
    $out = & $exe @pre -c "import sys; assert sys.version_info >= (3, 9); print(sys.executable)" 2>$null
    if ($LASTEXITCODE -eq 0 -and $out) {
      $p = "$(@($out)[-1])".Trim()
      if ($p -and (Test-Path $p)) { return $p }
    }
  } catch {}
  return $null
}
function Find-Python {
  $tries = @(@('py', @('-3.12')), @('py', @('-3.13')), @('py', @('-3.11')), @('py', @('-3.10')), @('py', @('-3')), @('python', @()))
  foreach ($t in $tries) { if (Has $t[0]) { $p = Test-Py $t[0] $t[1]; if ($p) { return $p } } }
  foreach ($d in @("$env:LOCALAPPDATA\Programs\Python", $env:ProgramFiles)) {
    if (-not $d -or -not (Test-Path $d)) { continue }
    foreach ($f in (Get-ChildItem $d -Filter 'Python3*' -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending)) {
      $exe = Join-Path $f.FullName 'python.exe'
      if (Test-Path $exe) { $p = Test-Py $exe @(); if ($p) { return $p } }
    }
  }
  return $null
}

try {
New-Item -ItemType Directory -Force -Path $Docs | Out-Null

Say '1/6 Python, ffmpeg, Node, Git (winget)'
if (-not (Has 'winget')) { Stop-Install 'winget is missing. Open Microsoft Store, update "App Installer", then run this line again.' }
$pkgs = @()
# 'python' may be the Microsoft Store shortcut and 'py' may point at a removed Python: Find-Python checks that it runs.
$PyExe = Find-Python
if (-not $PyExe) { $pkgs += 'Python.Python.3.12' }
if (-not (Has 'ffmpeg')) { $pkgs += 'Gyan.FFmpeg' }
if (-not (Has 'yt-dlp')) { $pkgs += 'yt-dlp.yt-dlp' }
if (-not (Has 'git')) { $pkgs += 'Git.Git' }
$nodeOk = $false
if (Has 'node') { $nodeOk = [int]((node -p "process.versions.node.split('.')[0]")) -ge 22 }
if (-not $nodeOk) { $pkgs += 'OpenJS.NodeJS.LTS' }
foreach ($p in $pkgs) {
  Ok "Installing $p (a few minutes; click Yes if Windows asks)"
  winget install -e --id $p --silent --accept-package-agreements --accept-source-agreements | Out-Host
  if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne -1978335189) { Stop-Install "winget could not install $p. Read the message above." }
}
Reload-Path
if (-not $PyExe) { $PyExe = Find-Python }
if (-not $PyExe) { Stop-Install "Python is still missing. Close PowerShell, open a new one, and run this line again." }
$env:DROPCUT_PYTHON = $PyExe   # setup.mjs uses this same Python
foreach ($c in 'ffmpeg', 'git', 'node') { if (-not (Has $c)) { Stop-Install "$c is still missing. Close PowerShell, open a new one, and run this line again." } }
Ok "Python: $PyExe"
Ok "Python, ffmpeg, Node $(node -v), Git: OK"

Say "2/6 Free 24/7 AI Editor -> $Docs\free247editor"
$Kit = Join-Path $Docs 'free247editor'
if (Test-Path (Join-Path $Kit '.git')) {
  Ok 'Already there. Updating it (your videos, style and rules are kept).'
  git -C $Kit pull --ff-only --quiet 2>$null; if ($LASTEXITCODE -ne 0) { Ok 'Could not update (you have local changes). Keeping your copy.' }
} elseif (Test-Path $Kit) {
  Stop-Install "$Kit exists but is not the editor. Rename or move it, then run this line again."
} else {
  $branch = @(); if ($env:FREE247_BRANCH) { $branch = @('--branch', $env:FREE247_BRANCH) }
  git clone --quiet @branch $KitRepo $Kit; if ($LASTEXITCODE -ne 0) { Stop-Install 'could not download the editor. Check your internet and run again.' }
}

Say "3/6 Dropcut -> $Docs\Dropcut"
$Dc = Join-Path $Docs 'Dropcut'
$Tmp = Join-Path ([IO.Path]::GetTempPath()) ('dropcut-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $Tmp | Out-Null
$Zip = Join-Path $Tmp 'dropcut.zip'
# Dropcut is paid, so it is never downloaded from here: the buyer downloads the zip from
# their purchase link first, and this finds the newest one in Downloads.
$Src = $env:DROPCUT_ZIP
if (-not $Src) {
  $dl = Join-Path $env:USERPROFILE 'Downloads'
  $Src = Get-ChildItem -Path $dl -Filter 'Dropcut*.zip' -ErrorAction SilentlyContinue | Where-Object { $_.Name -notmatch 'qa' } | Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $Src -or -not (Test-Path $Src)) { Stop-Install 'no Dropcut zip in your Downloads folder. Download Dropcut from your purchase link first, then run this line again.' }
Ok "Using $(Split-Path $Src -Leaf)"
Copy-Item $Src $Zip
Expand-Archive -Path $Zip -DestinationPath (Join-Path $Tmp 'x')
$server = Get-ChildItem -Path (Join-Path $Tmp 'x') -Filter server.py -Recurse -Depth 2 | Select-Object -First 1
if (-not $server) { Stop-Install 'the Dropcut download has no server.py.' }
if (Test-Path $Dc) {
  $Old = Join-Path $Docs ('Dropcut-old-' + (Get-Date -Format 'yyyyMMdd-HHmmss')); Move-Item $Dc $Old; Ok "Your old Dropcut folder is kept as $Old"
}
Move-Item $server.DirectoryName $Dc
# "Start Dropcut.bat" tries this computer's working Python first (a stale py/python entry can't break it)
$Bat = Join-Path $Dc 'Start Dropcut.bat'
if ((Test-Path $Bat) -and ($PyExe -match '^[\x20-\x7E]+$')) { (Get-Content $Bat -Raw).Replace('python server.py || py server.py', "`"$PyExe`" server.py || python server.py || py server.py") | Set-Content $Bat -Encoding ASCII }
Get-ChildItem $Dc -Recurse | Unblock-File
Remove-Item $Tmp -Recurse -Force
Ok 'Dropcut installed.'

Say '4/6 Connecting the editor to Dropcut'
Copy-Item (Join-Path $Dc 'for-your-claude\DROPCUT.md') (Join-Path $Kit 'DROPCUT.md') -Force
$Line = "After every render, also save project.dropcut.json as described in DROPCUT.md. For every edit request, use live mode from DROPCUT.md. Dropcut is in $Dc."
# CLAUDE.md imports AGENTS.md, so one line in AGENTS.md reaches Claude and every other agent.
$Rules = Join-Path $Kit 'AGENTS.md'; if (-not (Test-Path $Rules)) { $Rules = Join-Path $Kit 'CLAUDE.md' }
$already = @('AGENTS.md', 'CLAUDE.md') | Where-Object { (Test-Path (Join-Path $Kit $_)) -and (Select-String -Path (Join-Path $Kit $_) -Pattern 'DROPCUT.md' -Quiet) }
if (-not $already) { Add-Content -Path $Rules -Value "`r`n$Line" }
Ok 'Connected: the editor saves every edit as a Dropcut project and shows you the live editing screen.'

Say '5/6 Graphics engine, Pillow, HyperFrames and a test video'
$RamGb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
$Gfx = $env:DROPCUT_GRAPHICS
# On a re-run keep the engine already chosen (the buyer may have switched it on purpose).
$SettingsFile = Join-Path $Kit 'editor-settings.json'
if (-not $Gfx -and (Test-Path $SettingsFile)) { try { $Gfx = (Get-Content $SettingsFile -Raw | ConvertFrom-Json).graphics } catch {} }
if (-not $Gfx) { $Gfx = if ($RamGb -ge 15) { 'hyperframes' } else { 'pillow' } }
Push-Location $Kit
node setup.mjs --graphics $Gfx
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { Stop-Install 'editor setup stopped. Read the message above, then run this line again.' }

Say '6/6 Opening Dropcut'
if (-not $env:DROPCUT_NO_OPEN) {
  $up = $false
  try { Invoke-WebRequest -UseBasicParsing "http://localhost:$Port/api/status" -TimeoutSec 2 | Out-Null; $up = $true } catch {}
  if (-not $up) {
    Start-Process -FilePath $PyExe -ArgumentList 'server.py', $Port -WorkingDirectory $Dc -WindowStyle Minimized
    Start-Sleep -Seconds 2
  }
  Start-Process "http://localhost:$Port"
}

$Label = if ($Gfx -eq 'pillow') { 'light graphics (Pillow)' } else { 'full motion graphics (HyperFrames)' }
Write-Host @"

========================================================
 DONE. Here's what's set up:
   $RamGb GB RAM: $Label
   Editor:  $Kit
   Dropcut: $Dc   (open it any time: double-click "Start Dropcut.bat")
   Inbox:   $Kit\inbox   (put raw videos here)
 Next:
   1. Open the Claude app > Code > Local > pick the free247editor folder.
   2. Type: start   (it sets up free transcription and your style)
   3. Then drop a video in the inbox and type: edit this
========================================================
"@ -ForegroundColor Green
} catch {
  if ($_.Exception.Message -ne 'install stopped') { Write-Host "`nINSTALL STOPPED: $($_.Exception.Message)" -ForegroundColor Red }
}
