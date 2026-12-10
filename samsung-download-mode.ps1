<#
.SYNOPSIS
    Force a Samsung Galaxy into Download (Odin) mode via AT+FUS? on its CDC/ACM COM port.

.DESCRIPTION
    Since One UI 8.5, Samsung gates Download mode behind the "Reboot Device - D2" screen unless the
    device has no screen lock or Maintenance mode is enabled. Neither is reachable on a phone that
    will not finish booting. This path does not care about either.

    Requirements:
      * Samsung USB driver installed (https://developer.samsung.com/android-usb-driver).
        Unlike macOS, Windows will not expose the ACM port without it.
      * The phone must be BOOTED INTO ANDROID so its modem exposes the ACM port. A phone stuck on
        "Phone is starting" still works. The D2 screen exposes NO USB at all - force back to
        Android first (hold Volume Down + Power ~10 s).
      * If no AT port is found, the USB config may not include it; on many models *#0808# selects
        a configuration that does (DM+ACM+ADB).

    Not specific to any model or serial.

.EXAMPLE
    .\samsung-download-mode.ps1 -List
.EXAMPLE
    .\samsung-download-mode.ps1
.EXAMPLE
    .\samsung-download-mode.ps1 -Port COM7 -Yes
.EXAMPLE
    .\samsung-download-mode.ps1 -SelfTest
#>
[CmdletBinding()]
param(
    [string]$Port,
    [switch]$List,
    [switch]$Yes,
    [switch]$SelfTest,
    [int]$TimeoutSeconds = 30
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$SamsungVid   = '04E8'
$DownloadPid  = '685D'   # Samsung Mobile USB CDC Composite = Download mode
$Trigger      = 'AT+FUS?'

function Get-SamsungUsbDevice {
    # Every PnP node whose hardware ID carries Samsung's VID.
    Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue |
        Where-Object { $_.PNPDeviceID -match "VID_$SamsungVid" }
}

function Test-DownloadMode {
    [bool](Get-SamsungUsbDevice | Where-Object { $_.PNPDeviceID -match "PID_$DownloadPid" })
}

function Get-CandidatePort {
    # Samsung COM ports first, then any other COM port as a fallback.
    $samsung = Get-SamsungUsbDevice |
        Where-Object { $_.Name -match '\(COM(\d+)\)' } |
        ForEach-Object { [regex]::Match($_.Name, '\(COM(\d+)\)').Groups[1].Value } |
        ForEach-Object { "COM$_" }

    $all = @()
    try { $all = [System.IO.Ports.SerialPort]::GetPortNames() } catch { $all = @() }

    @($samsung) + @($all | Where-Object { $samsung -notcontains $_ }) |
        Where-Object { $_ } | Select-Object -Unique
}

function Invoke-At {
    param(
        [Parameter(Mandatory)][string]$ComPort,
        [Parameter(Mandatory)][string]$Command,
        [int]$ReadMs = 2500
    )
    $sp = New-Object System.IO.Ports.SerialPort $ComPort, 115200, 'None', 8, 'One'
    $sp.ReadTimeout  = 500
    $sp.WriteTimeout = 1000
    $sp.NewLine      = "`r`n"
    try {
        $sp.Open()
        $sp.DiscardInBuffer(); $sp.DiscardOutBuffer()
        $sp.Write("$Command`r`n")

        $sb       = New-Object System.Text.StringBuilder
        $deadline = (Get-Date).AddMilliseconds($ReadMs)
        while ((Get-Date) -lt $deadline) {
            try {
                $chunk = $sp.ReadExisting()
                if ($chunk) {
                    [void]$sb.Append($chunk)
                    $deadline = (Get-Date).AddMilliseconds(600)   # extend while data flows
                }
            } catch [TimeoutException] { }
            Start-Sleep -Milliseconds 100
        }
        return $sb.ToString().Trim()
    } finally {
        if ($sp.IsOpen) { $sp.Close() }
        $sp.Dispose()
    }
}

function Find-AtPort {
    param([string[]]$Ports)
    foreach ($p in $Ports) {
        try {
            if ((Invoke-At -ComPort $p -Command 'AT' -ReadMs 1500) -match 'OK') { return $p }
        } catch { continue }
    }
    return $null
}

# ----------------------------------------------------------------- self-test
if ($SelfTest) {
    $ok = $true
    Write-Host 'self-test'
    Write-Host ("  samsung usb nodes : {0}" -f ((Get-SamsungUsbDevice).Count))
    Write-Host ("  candidate ports   : {0}" -f (((Get-CandidatePort) -join ', ')))
    Write-Host ("  download-mode pid : {0} detected now: {1}" -f $DownloadPid, (Test-DownloadMode))

    $sample = 'SAMSUNG Mobile USB Modem (COM7)'
    $parsed = [regex]::Match($sample, '\(COM(\d+)\)').Groups[1].Value
    if ($parsed -ne '7') { $ok = $false; Write-Host "  FAIL COM parse: got '$parsed', want '7'" }
    if (-not ([System.IO.Ports.SerialPort]::GetPortNames() -is [array])) {
        $ok = $false; Write-Host '  FAIL SerialPort enumeration unavailable'
    }
    Write-Host $(if ($ok) { 'PASS' } else { 'FAIL' })
    exit $(if ($ok) { 0 } else { 1 })
}

# ---------------------------------------------------------------------- main
$devices = Get-SamsungUsbDevice
$ports   = Get-CandidatePort

if ($List) {
    Write-Host ("Samsung USB nodes present : {0}" -f $devices.Count)
    $devices | ForEach-Object { Write-Host ("  {0}" -f $_.Name) }
    Write-Host ("Candidate COM ports       : {0}" -f (($ports -join ', ')))
    Write-Host ("Already in Download mode  : {0}" -f (Test-DownloadMode))
    exit 0
}

if (Test-DownloadMode) {
    Write-Host "Already in Download mode (04E8:685D). Nothing to do."
    exit 0
}

if (-not $devices) {
    Write-Error ("No Samsung device on USB. Connect the phone, make sure it is booted into " +
                 "Android (stuck on 'Phone is starting' is fine), and install the Samsung USB " +
                 "driver. The D2 screen exposes no USB at all.")
    exit 1
}

if ($Port) {
    if ((Invoke-At -ComPort $Port -Command 'AT' -ReadMs 1500) -notmatch 'OK') {
        Write-Error "$Port did not answer AT with OK."
        exit 1
    }
} else {
    if (-not $ports) {
        Write-Error ("No COM ports found. The USB config may not expose the ACM port; on many " +
                     "models *#0808# selects a configuration that includes it.")
        exit 1
    }
    Write-Host ("Probing {0} port(s) for an AT responder..." -f $ports.Count)
    $Port = Find-AtPort -Ports $ports
    if (-not $Port) {
        Write-Error "No port answered AT. The ACM/modem interface is probably not exposed."
        exit 1
    }
}

Write-Host "AT responder: $Port"

if (-not $Yes) {
    Write-Host ''
    Write-Host 'This will REBOOT the phone into Download mode. It does not erase anything, but'
    Write-Host 'any unsaved state is lost and the phone stays unusable until you reboot it out'
    Write-Host 'again (hold Volume Down + Power).'
    if ((Read-Host 'Continue? [y/N]').Trim().ToLower() -notin @('y', 'yes')) {
        Write-Host 'Aborted.'
        exit 1
    }
}

Write-Host "Sending $Trigger ..."
$reply = ''
try {
    $reply = Invoke-At -ComPort $Port -Command $Trigger
} catch {
    # The port vanishing mid-write means the device accepted it and went down.
    Write-Host ("Port closed while sending ({0}) - usually a success signal." -f $_.Exception.Message)
}
Write-Host ("  reply: {0}" -f $(if ($reply) { $reply } else { '(no response)' }))
Write-Host '  note: an info payload AND no response both mean success. The USB ID is what matters.'

Write-Host ("Waiting up to {0}s for Download mode..." -f $TimeoutSeconds)
$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
while ((Get-Date) -lt $deadline) {
    if (Test-DownloadMode) {
        Write-Host ''
        Write-Host 'SUCCESS - device is in Download mode (04E8:685D). Odin can flash it now.'
        Write-Host 'Download mode survives unplugging, so the phone can be moved to another machine.'
        exit 0
    }
    Start-Sleep -Seconds 1
}

Write-Error 'Did not reach Download mode.'
Get-SamsungUsbDevice | ForEach-Object { Write-Host ("  still present: {0}" -f $_.Name) }
Write-Error 'If the phone rebooted to the D2 screen instead, this path is blocked on that firmware.'
exit 1
