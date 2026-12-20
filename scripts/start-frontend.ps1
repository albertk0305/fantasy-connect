# 프론트 개발 서버 실행 (Vite). /api 요청은 server로 넘어간다.
Set-Location "$PSScriptRoot\..\frontend"
if (-not (Test-Path "node_modules")) { npm install }
npm run dev
