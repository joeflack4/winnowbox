# Installs a copy of the MSIX the way Windows would, opens it and removes it: test.ps1 <package.msix>.
# CI runner only: it trusts a throwaway certificate on the machine to sign the copy, as the Store would sign the real one.
param([Parameter(Mandatory)][string]$Package)
$ErrorActionPreference = "Stop"
Get-Process Winnowbox -ErrorAction SilentlyContinue | Stop-Process -Force

$copy = Join-Path ([IO.Path]::GetTempPath()) "winnowbox-test.msix"
Copy-Item $Package $copy -Force
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead($copy)
$reader = New-Object IO.StreamReader $zip.GetEntry("AppxManifest.xml").Open()
$identity = ([xml]$reader.ReadToEnd()).Package.Identity
$reader.Dispose(); $zip.Dispose()

$cert = New-SelfSignedCertificate -Type Custom -Subject $identity.Publisher -KeyUsage DigitalSignature `
  -CertStoreLocation Cert:\CurrentUser\My -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
$public = Join-Path ([IO.Path]::GetTempPath()) "winnowbox-test.cer"
Export-Certificate -Cert $cert -FilePath $public | Out-Null
$trusted = Import-Certificate -FilePath $public -CertStoreLocation Cert:\LocalMachine\TrustedPeople
try {
  $signtool = Get-ChildItem "${env:ProgramFiles(x86)}/Windows Kits/10/bin/10.*/x64/signtool.exe" |
    Sort-Object { [version]$_.Directory.Parent.Name } | Select-Object -Last 1 -ExpandProperty FullName
  & $signtool sign /fd SHA256 /sha1 $cert.Thumbprint $copy
  if ($LASTEXITCODE) { throw "signtool failed ($LASTEXITCODE)" }

  Add-AppxPackage $copy
  $app = Get-AppxPackage $identity.Name
  if (-not $app) { throw "The package didn't install" }
  Start-Process "shell:AppsFolder\$($app.PackageFamilyName)!Winnowbox"
  $window = $null
  foreach ($i in 1..60) {
    $window = Get-Process Winnowbox -ErrorAction SilentlyContinue | Where-Object MainWindowHandle -ne 0 | Select-Object -First 1
    if ($window) { break }
    Start-Sleep 1
  }
  if (-not $window) { throw "The installed app didn't open a window" }
  if (-not $window.Path.StartsWith($app.InstallLocation)) { throw "The window belongs to another copy: $($window.Path)" }
  Start-Sleep 5
  if ($window.HasExited) { throw "The installed app closed by itself" }
  Write-Host "Installed $($app.PackageFullName) and it opened: '$($window.MainWindowTitle)'"
  Stop-Process -Id $window.Id -Force
  Remove-AppxPackage $app.PackageFullName
  if (Get-AppxPackage $identity.Name) { throw "The package is still installed" }
} finally {
  Remove-Item "Cert:\LocalMachine\TrustedPeople\$($trusted.Thumbprint)", "Cert:\CurrentUser\My\$($cert.Thumbprint)" -Force
}
