# V2.4 上游點數調整：25 萬／50 萬 indexed vertex 合成容量實測（2026-12-24）

上游「點數」可能是 point cloud 取樣點、生成中間表示、輸出 mesh vertex，並非 triangle face。**請 Image2CAD 生產者提供實際最終 GLB 的 POSITION accessor 數、三角形索引數 / 3、資產大小、貼圖及重複 primitive/instance 數**；未取得真實產物前不把 250k/500k 點視作三角面、也不變更上限。此回合測的是合成規則 indexed mesh（近 2 faces / vertex），不是 Image2CAD 最終模型的準確性或品質驗收。

## 實測條件

- Linux Docker Desktop，Python3.12、VTK9.7.3 + OSMesa/llvmpipe 真實 native HTTP，Render 相同 V2.4 runtime source `48898f5092faa36d2042dd163b62dbe32ec3a8dc`，當前 Dockerfile 只增加 OpenBLAS 單執行緒與關閉 proxy headers。Image ID、實際 Windows 工作目錄的 Dockerfile／benchmark script byte SHA（不同 checkout 換行可造成差異）見 [原始 JSON](../performance/vertex-budget-sweep-20261224.json)。
- 每場景全新獨立 CPU quota 1、memory/swap 2GiB、native admission 1、no network、無公開 port；本地 container-internal loopback Uvicorn，認證 token 與 X-Render-Asset-Bytes/SHA256 全開。HTTP response 解碼 PNG 並驗證 1000×700。五個 case 均成功，原始 GLB SHA 不變，超 exact 容量正確回 422。cgroup 的 oom_kill 為 0。
- 每場景一次 cold display、五次 sequential warm display，最後一次 exact frame。warm p95 採 nearest-rank（5 次時等於 max），**不是長期多使用者 P95 或 SLA**。計時涵蓋本地 multipart upload、解析、處理及 PNG 回應；另列 native process RSS 最大值與 cgroup peak，後者也包含 benchmark client 並按 cgroup accounting 計算，不能與含共享映射頁的 RSS 直接相減。未計 API、PG、MinIO、公司網路、實際模型與正式生產負載。

## 實測資料

| 場景 / indexed vertices | 原始 triangles（依 instance 計）→ 顯示 triangles | GLB upload（實際 bytes，來源不重複傳） | Cold display | Warm p50 / p95 | Exact frame（結果 / 單次耗時） | Render RSS peak / cgroup peak |
|---|---:|---:|---:|---:|---|---:|
| 1×25 萬（無貼圖） | 498,002 → 498,002 | 8,976,648 | 0.596s | 0.386s / 0.397s | 通過 / 0.347s | 559.3 / 605.0 MiB |
| 3 個獨立約 25 萬（無貼圖） | 1,488,028 → 983,040 | 26,822,268（三來源） | 5.199s | 0.854s / 0.894s | 通過 / 1.003s | 686.7 / 611.1 MiB |
| 1×50 萬（兩 primitive 共用 1024² PNG） | 996,004 → 996,004 | 27,959,216 | 1.211s | 0.792s / 0.806s | 通過 / 0.761s | 740.9 / 670.7 MiB |
| 2 個獨立約 50 萬（無貼圖） | 1,990,922 → 983,040 | 35,871,740（兩來源） | 7.939s | 0.995s / 1.125s | 422 / 0.138s | 721.4 / 716.7 MiB |
| 3 次重複同一約 50 萬（無貼圖） | 2,990,616 → 999,996 | 17,961,280（僅一來源） | 4.760s | 0.468s / 0.486s | 422 / 0.103s | 612.3 / 550.1 MiB |

判定：以 exact 1M/source、1.5M/scene 和 display 3M original/1M rendered 固定現行上限，3 個約 25 萬頂點的合成來源已逼近 exact 150 萬面；50 萬頂點單件接近 exact 100 萬面，但兩組已超 exact，三個共享來源接近 display ceiling。30 萬頂點不代表一定 60 萬面，更不能只靠 GLB 檔大小判定；材質、拓撲、紋理、UV/normal 重複、URDF native visual、LOD 質量檢查都可能顯著影響結果。

建議上游在保留零件尺度、形狀與表面材質品質前提下，優先嘗試輸出約 **25 萬 indexed vertices** 的實際模型；50 萬方案只在真實單件品質與組裝負載驗證後採用。Display proxy 只為一時渲染交互降面，實際 pick/measure/export 使用原始幾何，超 exact 限制要要求縮小場景。3 獨立／2 獨立的首次 LOD 分別約 5.2s／7.9s，重複/同 scope cache 熱後縮短，**不能據熱值直接承諾首次操作**或將同來源重用性能外推至分開的來源。維持 1 CPU/2GiB 與現行面數 cap；待真實生成輸出、公司實際 concurrent mixed scene 壓測再調整。先量測實際 source+instances triangles，而非上游抽樣點數。

## 重跑

使用 Render repo root，同名 Compose 候選分支建立 image（Windows PowerShell）後，每個 case 一個隔離容器。只使用合成資料、私有容器 loopback 測量，不對本機 LAN 公開 Render。

```powershell
docker build -t workshop-render:v24-compose-vertex-bench .
$cases=@('250k-one','250k-three-distinct','500k-one-textured','500k-two-distinct','500k-three-shared')
foreach ($c in $cases) {
  docker run --rm --no-healthcheck --network none --read-only `
    --tmpfs /tmp:size=512m,nosuid,nodev,mode=1777 --cap-drop ALL `
    --security-opt no-new-privileges --cpus 1 --memory 2g --memory-swap 2g `
    --mount "type=bind,source=$PWD/benchmarks,target=/benchmarks,readonly" `
    workshop-render:v24-compose-vertex-bench python /benchmarks/vertex_budget_sweep.py `
    --case $c --samples 5
}
```

完整 [實測 JSON](../performance/vertex-budget-sweep-20261224.json)、[benchmark 程式](../../benchmarks/vertex_budget_sweep.py)、[既有 4 replica 壓測與資源建議](render-2g-capacity-20261224.md)。
