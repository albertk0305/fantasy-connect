# 대화 모델 llama-server 실행 (GPU, 슬롯 1개, 127.0.0.1 전용)
# 사용 예:
#   .\scripts\start-llama.ps1 -Model D:\Models\model-Q4_K_M.gguf
#   .\scripts\start-llama.ps1 -Model D:\Models\model.gguf -Ctx 12288 -CacheType q8_0
# 죽으면 5초 뒤 자동으로 다시 띄운다. 멈추려면 Ctrl+C.
param(
    [Parameter(Mandatory = $true)][string]$Model,
    [int]$Ctx = 8192,
    [int]$Port = 8080,
    [string]$CacheType = "f16",
    [string]$LlamaDir = "$PSScriptRoot\..\bin\llama"
)

$exe = Join-Path $LlamaDir "llama-server.exe"
if (-not (Test-Path $exe)) { Write-Error "llama-server.exe 없음: $exe (docs/setup-windows.md 2단계 참고)"; exit 1 }
if (-not (Test-Path $Model)) { Write-Error "모델 파일 없음: $Model"; exit 1 }

$llamaArgs = @(
    "-m", $Model,
    "--host", "127.0.0.1",
    "--port", $Port,
    "-c", $Ctx,
    "-ngl", "99",
    "--parallel", "1",
    "--cache-type-k", $CacheType,
    "--cache-type-v", $CacheType,
    "--jinja",
    "--reasoning-budget", "0"   # 추론(thinking) 모드 끄기 (D13: 대화에는 쓰지 않음)
)
if ($CacheType -ne "f16") { $llamaArgs += @("-fa", "on") }   # V 캐시 양자화에는 flash attention 필요

while ($true) {
    Write-Host "[llama] 시작: ctx=$Ctx cache=$CacheType port=$Port"
    & $exe @llamaArgs
    Write-Host "[llama] 종료됨 (코드 $LASTEXITCODE). 5초 뒤 다시 시작. 멈추려면 Ctrl+C."
    Start-Sleep -Seconds 5
}
