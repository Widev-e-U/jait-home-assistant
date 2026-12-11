<#
.SYNOPSIS
Captures the serial console of a development box so its boot log can be read.

.DESCRIPTION
The debug board that ships with the voice box is a USB-to-UART bridge. Its
console tells you what the device is (Linux with U-Boot, or an ESP32 style
firmware), whether it has a network, and whether a login shell is reachable -
all of which decide how the Jait satellite gets installed.

Run this on Windows, then power the box on (or press reset) while it runs, so
the capture starts before the first line of the boot log.

.EXAMPLE
.\serial-capture.ps1
Lists the available serial ports.

.EXAMPLE
.\serial-capture.ps1 -Port COM5 -Seconds 40
Captures 40 seconds of COM5 at 115200 baud into a log file on the desktop.

.EXAMPLE
.\serial-capture.ps1 -Port COM5 -Baud 1500000
Amlogic boards occasionally run their console at 1.5 Mbaud; try this if the
output is garbage.
#>
param(
    [string]$Port,
    [int]$Baud = 115200,
    [int]$Seconds = 30,
    [string]$OutFile
)

$ErrorActionPreference = 'Stop'

if (-not $Port) {
    $ports = [System.IO.Ports.SerialPort]::GetPortNames()
    if (-not $ports) {
        Write-Host 'No serial port found. Check Device Manager > Ports (COM & LPT).'
        Write-Host 'A yellow warning triangle means the USB-UART driver is missing (CH340, CP210x or FTDI).'
        exit 1
    }
    Write-Host "Available ports: $($ports -join ', ')"
    Write-Host "Pick one:  .\serial-capture.ps1 -Port $($ports[0])"
    exit 0
}

if (-not $OutFile) {
    $OutFile = Join-Path ([Environment]::GetFolderPath('Desktop')) "box-boot-$Port.log"
}

Write-Host "Opening $Port at $Baud 8N1, capturing $Seconds seconds."
Write-Host 'Power the box on or press its reset button now ...'
Write-Host ''

$serial = New-Object System.IO.Ports.SerialPort $Port, $Baud, 'None', 8, 'One'
$serial.ReadTimeout = 500
$serial.NewLine = "`n"
$serial.Open()

$deadline = (Get-Date).AddSeconds($Seconds)
$text = New-Object System.Text.StringBuilder

while ((Get-Date) -lt $deadline) {
    try {
        $chunk = $serial.ReadExisting()
        if ($chunk) {
            [void]$text.Append($chunk)
            Write-Host -NoNewline $chunk
        }
    }
    catch [System.TimeoutException] {
        # nothing arrived in this window, keep waiting
    }
    Start-Sleep -Milliseconds 100
}

$serial.Close()
$captured = $text.ToString()
$captured | Out-File -FilePath $OutFile -Encoding utf8

Write-Host ''
Write-Host ''
if ($captured.Trim().Length -eq 0) {
    Write-Host 'Nothing arrived on the console.'
    Write-Host 'Check that the box has its own power supply, that TX and RX are crossed over,'
    Write-Host 'and try -Baud 1500000.'
    exit 1
}

Write-Host "Saved $($captured.Length) characters to $OutFile"
Write-Host 'Send that file, or the first 40 lines of it, so the next step can be chosen.'
