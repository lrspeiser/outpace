# Run under the signing account. Never import or trust a certificate here.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$File,
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{40}$')][string]$Thumbprint,
    [switch]$TestOnly,
    [string]$TimestampServer='http://timestamp.digicert.com'
)
$ErrorActionPreference='Stop'
$path=(Resolve-Path -LiteralPath $File).ProviderPath
if ([IO.Path]::GetFileName($path) -notin @('Outpace.exe','Outpace-Setup-x64.exe','Uninstall.exe')) {throw 'Unexpected signing target'}
$cert=Get-ChildItem Cert:\CurrentUser\My,Cert:\LocalMachine\My -CodeSigningCert |
    Where-Object {$_.Thumbprint -eq $Thumbprint -and $_.HasPrivateKey -and $_.NotBefore -lt (Get-Date) -and $_.NotAfter -gt (Get-Date)} |
    Select-Object -First 1
if (!$cert) {throw 'A valid Windows code signing certificate with a private key is required'}
if ($TestOnly) {
    if ($cert.Subject -ne 'CN=Outpace QA signing test' -or $cert.Subject -ne $cert.Issuer) {throw 'Use a disposable QA identity'}
    Set-AuthenticodeSignature -FilePath $path -Certificate $cert -HashAlgorithm SHA256 | Out-Null
} else {
    $tool=(Get-Command signtool.exe -ErrorAction Stop).Source
    $store=@()
    if ($cert.PSPath -like '*LocalMachine*') {$store=@('/sm')}
    & $tool sign @store /sha1 $Thumbprint /fd SHA256 /tr $TimestampServer /td SHA256 $path
    if ($LASTEXITCODE) {throw 'Code signing failed'}
    & $tool verify /pa /all /tw $path
    if ($LASTEXITCODE) {throw 'Signature verification failed'}
}
$sig=Get-AuthenticodeSignature -LiteralPath $path
if (!$sig.SignerCertificate -or $sig.SignerCertificate.Thumbprint -ne $Thumbprint) {throw 'Signer mismatch'}
if (!$TestOnly -and ($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate)) {throw 'A trusted timestamped signature is required'}
[PSCustomObject]@{File=[IO.Path]::GetFileName($path); Status=$sig.Status.ToString(); TestOnly=[bool]$TestOnly; Signer=$sig.SignerCertificate.Subject}
