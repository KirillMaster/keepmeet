param(
    [string]$RemoteHost = 'pc',
    [int]$Port = 16070
)

function Test-Port {
    $c = New-Object System.Net.Sockets.TcpClient
    try {
        $c.Connect('127.0.0.1', $Port)
        return $true
    } catch {
        return $false
    } finally {
        $c.Close()
    }
}

if (-not (Test-Port)) {
    $sshArgs = @('-N', '-o', 'ExitOnForwardFailure=yes', '-o', 'BatchMode=yes', '-L', "127.0.0.1:${Port}:127.0.0.1:6070", $RemoteHost)
    Start-Process -FilePath ssh -ArgumentList $sshArgs -WindowStyle Hidden
    $deadline = (Get-Date).AddSeconds(10)
    while (-not (Test-Port) -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 250
    }
    if (-not (Test-Port)) {
        Write-Error "Tunnel to '$RemoteHost' did not come up within 10 s: PC unreachable or keepmeet not running."
        exit 1
    }
}

Start-Process "http://localhost:$Port"
