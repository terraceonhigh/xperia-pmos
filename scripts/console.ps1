# Windows USB CDC ACM terminal. Connect only one Xperia development device.
[CmdletBinding()]
param([int]$WaitSeconds = 120)

$ErrorActionPreference = 'Stop'
$deadline = (Get-Date).AddSeconds($WaitSeconds)
Write-Host 'Waiting for the USB serial console...'
do {
    $ports = @(Get-CimInstance -ClassName Win32_SerialPort | Where-Object {
        if ($_.PNPDeviceID -match '^USB\\VID_1D6B&PID_010[35]&MI_') {
            $parent = Get-PnpDeviceProperty -InstanceId $_.PNPDeviceID -KeyName DEVPKEY_Device_Parent
            $parent.Data -match '^USB\\VID_1D6B&PID_010[35]\\pdx213-dev$'
        }
    })
    if ($ports.Count -gt 1) { throw 'More than one Linux USB serial gadget is connected.' }
    if ($ports.Count -eq 1) { break }
    if ((Get-Date) -ge $deadline) { throw 'No USB serial console detected.' }
    Start-Sleep -Milliseconds 750
} while ($true)

$port = [System.IO.Ports.SerialPort]::new($ports[0].DeviceID, 115200)
$port.DtrEnable = $true
$port.RtsEnable = $true
$port.Encoding = [System.Text.Encoding]::UTF8
$port.WriteTimeout = 3000
$oldControlC = [Console]::TreatControlCAsInput
try {
    $port.Open()
    [Console]::TreatControlCAsInput = $true
    Write-Host "Connected on $($port.PortName). Press Enter for login, Ctrl+] to exit."
    while ($port.IsOpen) {
        [Console]::Write($port.ReadExisting())
        while ([Console]::KeyAvailable) {
            $key = [Console]::ReadKey($true)
            if ([int]$key.KeyChar -eq 29) { return }
            $data = switch ($key.Key) {
                UpArrow    { "$([char]27)[A" }
                DownArrow  { "$([char]27)[B" }
                RightArrow { "$([char]27)[C" }
                LeftArrow  { "$([char]27)[D" }
                default    { [string]$key.KeyChar }
            }
            $port.Write($data)
        }
        Start-Sleep -Milliseconds 15
    }
} finally {
    [Console]::TreatControlCAsInput = $oldControlC
    $port.Dispose()
}
