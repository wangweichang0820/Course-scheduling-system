# 本地开发服务统一入口，具体逻辑见 dev.ps1
#   powershell -ExecutionPolicy Bypass -File .\dev.ps1                 启动（已在运行则复用）
#   powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Action restart 重启
#   powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Action status  查看状态
#   powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Action stop    停止
param([switch]$Window)
$script = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'dev.ps1'
& $script -Action start
exit $LASTEXITCODE
