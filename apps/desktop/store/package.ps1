# Packs the built Winnowbox.exe as an MSIX for the Microsoft Store: package.ps1 <output folder>. Run `npm run build` first.
# The package is left unsigned, because the Store signs it. The identity comes from Partner Center ("View app identity
# details") through WINDOWS_STORE_NAME, WINDOWS_STORE_PUBLISHER and WINDOWS_STORE_PUBLISHER_DISPLAY_NAME; without all
# three it is a test identity, which installs on a test machine but which the Store refuses.
param([Parameter(Mandatory)][string]$Out)
$ErrorActionPreference = "Stop"
$tauri = Join-Path $PSScriptRoot "../src-tauri"

$name, $publisher, $display = $env:WINDOWS_STORE_NAME, $env:WINDOWS_STORE_PUBLISHER, $env:WINDOWS_STORE_PUBLISHER_DISPLAY_NAME
$set = @($name, $publisher, $display | Where-Object { $_ }).Count
if ($set -in 1, 2) { throw "Only $set of the 3 Store identity values are set" }
if (-not $set) {
  Write-Host "No Store identity set: packing with the test identity."
  $name, $publisher, $display = "Winnowbox.Test", "CN=Winnowbox Test", "Winnowbox Test"
}

# The Store wants a first part above 0 and a last part of 0, so app version 0.1.0 is package version 1.1.0.0.
$v = [version](Get-Content "$tauri/tauri.conf.json" -Raw | ConvertFrom-Json).version
$version = "$($v.Major + 1).$($v.Minor).$($v.Build).0"

New-Item -ItemType Directory -Force $Out | Out-Null
$work = Join-Path ([IO.Path]::GetTempPath()) "winnowbox-msix"
Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
$layout = "$work/layout"
New-Item -ItemType Directory -Force "$layout/Assets" | Out-Null
Copy-Item "$tauri/target/release/Winnowbox.exe" $layout

$xml = Get-Content "$PSScriptRoot/AppxManifest.xml" -Raw
$values = @{ NAME = $name; PUBLISHER = $publisher; PUBLISHER_DISPLAY_NAME = $display; VERSION = $version }
foreach ($key in $values.Keys) { $xml = $xml.Replace("{{$key}}", [Security.SecurityElement]::Escape($values[$key])) }
[IO.File]::WriteAllText("$layout/AppxManifest.xml", $xml)

Add-Type -AssemblyName System.Drawing
$icon = [Drawing.Image]::FromFile((Resolve-Path "$tauri/icons/128x128@2x.png"))
function Save-Icon([string]$file, [int]$size) {
  $bitmap = New-Object Drawing.Bitmap $size, $size
  $canvas = [Drawing.Graphics]::FromImage($bitmap)
  $canvas.InterpolationMode = "HighQualityBicubic"
  $canvas.DrawImage($icon, 0, 0, $size, $size)
  $canvas.Dispose()
  $bitmap.Save("$layout/Assets/$file.png", [Drawing.Imaging.ImageFormat]::Png)
  $bitmap.Dispose()
}
Save-Icon "StoreLogo" 50
Save-Icon "Square150x150Logo" 150
Save-Icon "Square44x44Logo" 44
# Without these the taskbar draws the icon on a coloured square.
foreach ($size in 16, 24, 32, 48, 256) { Save-Icon "Square44x44Logo.targetsize-${size}_altform-unplated" $size }
$icon.Dispose()

$sdk = Get-ChildItem "${env:ProgramFiles(x86)}/Windows Kits/10/bin/10.*/x64/makeappx.exe" |
  Sort-Object { [version]$_.Directory.Parent.Name } | Select-Object -Last 1 -ExpandProperty DirectoryName
if (-not $sdk) { throw "The Windows SDK (makeappx.exe) isn't installed" }
function Invoke-Tool([string]$tool, [string[]]$arguments) {
  # Quiet, because makepri prints the Store name in a form that GitHub's log masking misses.
  & "$sdk/$tool.exe" @arguments | Out-Null
  if ($LASTEXITCODE) { throw "$tool failed ($LASTEXITCODE)" }
}
Invoke-Tool makepri @("createconfig", "/cf", "$work/priconfig.xml", "/dq", "en-US", "/o")
# One resource file for every size, instead of one per scale.
$config = [xml](Get-Content "$work/priconfig.xml" -Raw)
$config.SelectNodes("//packaging") | ForEach-Object { $_.ParentNode.RemoveChild($_) | Out-Null }
$config.Save("$work/priconfig.xml")
Invoke-Tool makepri @("new", "/pr", $layout, "/cf", "$work/priconfig.xml", "/mn", "$layout/AppxManifest.xml", "/of", "$layout/resources.pri", "/o")
Invoke-Tool makeappx @("pack", "/d", $layout, "/p", "$Out/Winnowbox_${version}_x64.msix", "/o")
