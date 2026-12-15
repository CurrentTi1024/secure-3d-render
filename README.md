# Secure 3D Render

[架构与容量预算](docs/design.md) · [验证结果和限制](docs/verification.md)

内部 Python 3.14 服务，端口 8921。前端和 API 独立部署。本机安装三个仓库后可从同一个 PowerShell 启动。不要将密钥写入源码。下例假设三个仓库同级，使用一个开发虚拟环境，三个进程在前台分终端执行时需继承同一个 WORKER_TOKEN。

```powershell
python -m venv .venv
$py = (Resolve-Path .venv\Scripts\python.exe).Path
& $py -m pip install -r requirements.txt -r ..\secure-3d-render-api\requirements.txt pytest
$env:WORKER_TOKEN = & $py -c "import secrets; print(secrets.token_hex(32))"
$env:LOCAL_DEMO = '1'
$api = (Resolve-Path ..\secure-3d-render-api).Path
$renderProcess = Start-Process $py -ArgumentList '-m uvicorn worker:app --host 127.0.0.1 --port 8921' -WindowStyle Hidden -PassThru
$apiProcess = Start-Process $py -WorkingDirectory $api -ArgumentList '-m uvicorn api:app --host 127.0.0.1 --port 8920' -WindowStyle Hidden -PassThru
Push-Location ..\secure-3d-render-frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5178
Pop-Location
# 停止前端后关闭本次启动的两个进程
Stop-Process -InputObject $apiProcess,$renderProcess
```

本机运行 python -m pytest -q test_render.py、python bench.py。单个进程串行处理 VTK 请求，生产需隔离资源并配置并发上限。GET /health 只表示进程存活，不能代替 GPU 验收。

内部 POST /internal/{inspect,resize,frame,export} 仅向业务 API 开放，Bearer 服务身份，multipart 中 options 为 JSON，其余字段是以资产 ID 命名的 GLB。导出及缩放返回二进制，仅留在服务端。支持非压缩、无扩展、无动画、无外链的静态三角网格 GLB；不接收整套 CAD 工程。
