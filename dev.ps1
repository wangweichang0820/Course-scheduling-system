<#
.SYNOPSIS
    本地开发服务启动脚本（backend + frontend）。

.DESCRIPTION
    一键启动本地开发环境：
      - backend : uvicorn app.main:app --host 0.0.0.0 --port 8001（单进程稳定运行）
                  本机 Windows 环境下 --reload 的 spawn 子进程会静默死亡 / 旧 worker 残留，
                  导致间歇性旧代码或停服，故不用热重载；改后端代码后 -Action restart 生效
      - frontend: npm.cmd run dev（Vite 自带热更新）

    以「端口是否真的在监听」判断是否已启动，避免端口冲突导致静默失败。
    启动后轮询等待 /health 与前端 HTTP 就绪，超时则打印日志尾部并返回非 0。

.PARAMETER Action
    start（默认） | restart | stop | status

.PARAMETER Force
    start 时先停掉已占用端口的进程再启动。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\dev.ps1              # 启动
    powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Action restart
    powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Action stop
    powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Action status
#>
[CmdletBinding()]
param(
    [ValidateSet('start', 'restart', 'stop', 'status')]
    [string]$Action = 'start',
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $root 'logs'

$BackendPort = 8001
$FrontendPort = 5174
$BackendHealth = "http://127.0.0.1:$BackendPort/health"

function Write-Step { param($m) Write-Host "==> $m" -ForegroundColor Cyan }
function Write-Ok   { param($m) Write-Host "  [OK]   $m" -ForegroundColor Green }
function Write-Warn { param($m) Write-Host "  [WARN] $m" -ForegroundColor Yellow }
function Write-Err  { param($m) Write-Host "  [FAIL] $m" -ForegroundColor Red }

function Get-PortOwner {
    param([int]$Port)
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($conn) { return [int]$conn.OwningProcess }
    return $null
}

function Test-TcpPort { param([int]$Port) return $null -ne (Get-PortOwner -Port $Port) }

function Test-HttpOk {
    param([string]$Url, [int]$TimeoutSec = 3)
    try {
        $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSec
        return ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500)
    } catch { return $false }
}

function Stop-PortOwner {
    param([int]$Port)
    $procId = Get-PortOwner -Port $Port
    if ($null -eq $procId) { return $false }
    Write-Host "  停止端口 $Port 上的进程 PID=$procId"
    & taskkill /PID $procId /T /F 2>&1 | Out-Null
    Start-Sleep -Milliseconds 800
    if (Test-TcpPort -Port $Port) {
        try { Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue } catch {}
        Start-Sleep -Milliseconds 400
    }
    return (-not (Test-TcpPort -Port $Port))
}

function Rotate-Log {
    param([string]$Path)
    if (Test-Path $Path) {
        try { Move-Item -Force $Path ($Path + '.1') -ErrorAction Stop } catch {}
    }
}

function Show-LogTail {
    param([string]$Name, [int]$Lines = 25)
    foreach ($kind in @('out', 'err')) {
        $f = Join-Path $logDir "$Name.$kind.log"
        if ((Test-Path $f) -and (Get-Item $f).Length -gt 0) {
            Write-Host "  --- $Name.$kind.log (最后 $Lines 行) ---" -ForegroundColor DarkGray
            Get-Content $f -Tail $Lines | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray }
        }
    }
}

# --------------------------------------------------------------------------
# 启动后端：单进程稳定运行（不用 --reload：本机 Windows 下 reload 的 spawn 子进程
# 会静默死亡、旧 worker 残留抢端口，间歇性服务旧代码甚至停服）。
# 改后端代码后请 .\dev.ps1 -Action restart。
# 注意：不能用 Start-Process -RedirectStandardOutput 重定向长期运行进程
#       —— 交互式终端下 PowerShell 会持有子进程输出句柄，导致脚本卡死不返回。
#       改为在 cmd /c 内部做日志重定向，PowerShell 不持有句柄。
# --------------------------------------------------------------------------
function Start-Backend {
    Write-Step '启动后端 uvicorn（单进程）: http://127.0.0.1:8001'
    $python = Join-Path $root 'backend\.venv\Scripts\python.exe'
    if (-not (Test-Path $python)) {
        $python = 'python'
        Write-Warn '未找到 backend/.venv/Scripts/python.exe，改用系统 python'
    }
    if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Force -Path $logDir | Out-Null }
    $out = Join-Path $logDir 'backend.out.log'
    $err = Join-Path $logDir 'backend.err.log'
    Rotate-Log $out; Rotate-Log $err

    # 用 call 前缀，避免 $inner 以引号开头被 Start-Process 二次包裹后 cmd 解析失败
    $inner = "call `"$python`" -m uvicorn app.main:app --host 0.0.0.0 --port $BackendPort > `"$out`" 2>&1"
    Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', $inner `
        -WorkingDirectory (Join-Path $root 'backend') -WindowStyle Hidden | Out-Null
}

# --------------------------------------------------------------------------
# 启动前端：Vite 开发服务器（自带热更新）
# 同样用 cmd /c 内部重定向，避免 PowerShell 持有句柄卡死
# --------------------------------------------------------------------------
function Start-Frontend {
    Write-Step '启动前端 Vite dev server: http://127.0.0.1:5174'
    if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Force -Path $logDir | Out-Null }
    $out = Join-Path $logDir 'frontend.out.log'
    $err = Join-Path $logDir 'frontend.err.log'
    Rotate-Log $out; Rotate-Log $err
    $inner = "npm.cmd run dev -- --strictPort > `"$out`" 2>&1"
    Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', $inner `
        -WorkingDirectory (Join-Path $root 'frontend') -WindowStyle Hidden | Out-Null
}

function Wait-Backend {
    param([int]$TimeoutSec = 90)
    for ($i = 0; $i -lt $TimeoutSec; $i++) {
        if (Test-HttpOk -Url $BackendHealth -TimeoutSec 2) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Wait-Frontend {
    param([int]$TimeoutSec = 90)
    for ($i = 0; $i -lt $TimeoutSec; $i++) {
        if (Test-HttpOk -Url "http://127.0.0.1:$FrontendPort/" -TimeoutSec 2) { return $true }
        # vite 端口被占时会自动换端口，端口能连通也算就绪
        if (Test-TcpPort -Port $FrontendPort) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Resolve-FrontendPort {
    $out = Join-Path $logDir 'frontend.out.log'
    if (Test-Path $out) {
        $m = Select-String -Path $out -Pattern 'localhost:(\d+)' | Select-Object -Last 1
        if ($m) { return [int]$m.Matches[0].Groups[1].Value }
    }
    return $FrontendPort
}

function Get-Status {
    Write-Step '服务状态'
    $b = Get-PortOwner -Port $BackendPort
    if ($b) {
        $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$b" -ErrorAction SilentlyContinue).CommandLine
        $hasReload = ($cmd -like '*--reload*')
        $mark = if (Test-HttpOk -Url $BackendHealth -TimeoutSec 3) { 'healthy' } else { '端口在监听但 /health 无响应' }
        $reload = if ($hasReload) { 'reload=on(!)' } else { '单进程' }
        Write-Host "  backend  : 端口 $BackendPort  PID=$b  [$mark] [$reload]" -ForegroundColor $(if ($mark -eq 'healthy') { 'Green' } else { 'Yellow' })
    } else {
        Write-Host "  backend  : 未运行" -ForegroundColor Red
    }
    $f = Get-PortOwner -Port $FrontendPort
    if ($f) {
        Write-Host "  frontend : 端口 $FrontendPort  PID=$f" -ForegroundColor Green
    } else {
        Write-Host "  frontend : 未运行" -ForegroundColor Red
    }
}

function Invoke-Stop {
    Write-Step '停止服务'
    $r1 = Stop-PortOwner -Port $FrontendPort
    $r2 = Stop-PortOwner -Port $BackendPort
    if ($r1) { Write-Ok 'frontend 已停止' } else { Write-Warn 'frontend 本来就没运行' }
    if ($r2) { Write-Ok 'backend 已停止' } else { Write-Warn 'backend 本来就没运行' }
}

function Invoke-Start {
    # 先停掉可能残留的服务，释放端口。
    # 1) 避免端口被占用时 Vite 弹 “use another port? (Y/n)” 等待输入而卡死
    # 2) 确保每次启动都是干净的最新代码（开发脚本的常规预期）
    Write-Step '释放端口（停掉可能残留的服务）'
    Invoke-Stop
    Start-Sleep -Seconds 1

    Start-Frontend
    Start-Backend

    Write-Step '等待服务就绪'
    $bOk = Wait-Backend
    $fOk = Wait-Frontend

    if ($bOk) { Write-Ok "backend 就绪  http://127.0.0.1:$BackendPort  (接口文档 /docs)" }
    else { Write-Err 'backend 启动失败：'; Show-LogTail 'backend' }
    if ($fOk) { Write-Ok "frontend 就绪  http://127.0.0.1:$(Resolve-FrontendPort)" }
    else { Write-Err 'frontend 启动失败：'; Show-LogTail 'frontend' }

    Get-Status
    if ($bOk -and $fOk) {
        Write-Host ''
        Write-Host '账号数据来自软著申请快照；管理员默认账号 admin，初始口令 admin123。' -ForegroundColor Cyan
        Write-Host '后端为单进程稳定运行：改完 app/ 下的代码后请 .\dev.ps1 -Action restart 生效' -ForegroundColor Gray
        Write-Host '日志: Get-Content logs\backend.err.log -Tail 20' -ForegroundColor Gray
    }
    if (-not ($bOk -and $fOk)) { exit 1 }
}

switch ($Action) {
    'status'  { Get-Status; exit 0 }
    'stop'    { Invoke-Stop; exit 0 }
    'restart' { Invoke-Stop; Start-Sleep -Seconds 1; Invoke-Start }
    default   { Invoke-Start }
}