# QwenDive one-click launcher (ASCII only: cmd/ps1 encoding safety)
$c = Get-NetTCPConnection -LocalPort 8151 -State Listen -ErrorAction SilentlyContinue
if (-not $c) {
    Start-Process -FilePath 'S:\llm-builds\_src\QwenDive\venv\Scripts\python.exe' `
        -ArgumentList '-m','uvicorn','server.gateway:app','--host','127.0.0.1','--port','8151','--ssl-keyfile','certs/server.key','--ssl-certfile','certs/server.crt','--ws-max-size','16777216' `
        -WorkingDirectory 'S:\llm-builds\_src\QwenDive' -WindowStyle Hidden
    Write-Host 'Gateway starting...'
} else {
    Write-Host 'Gateway already running'
}

$m = Get-NetTCPConnection -LocalPort 1234 -State Listen -ErrorAction SilentlyContinue
if (-not $m) {
    Write-Host 'WARNING: local model :1234 is OFF - QwenDive will stay silent! Start it in the panel :8790' -ForegroundColor Yellow
}

Start-Sleep -Seconds 3
Start-Process -FilePath 'S:\llm-builds\_src\QwenDive\venv\Scripts\python.exe' `
    -ArgumentList '-u','client\qwendive_app.py','--admin','--wake' `
    -WorkingDirectory 'S:\llm-builds\_src\QwenDive'
Write-Host 'QwenDive client launching. Approve the UAC prompt if it appears.'
Start-Sleep -Seconds 4
