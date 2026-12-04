# 停止本地开发服务（backend / frontend），实际逻辑见 dev.ps1
#   powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Action stop
$script = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'dev.ps1'
& $script -Action stop
exit $LASTEXITCODE
