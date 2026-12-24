# Linux 單核高面數 Render 測試

**歷史測量／研究證據，非現行規格與放行狀態。** 請參閱 [V2.4 現行設計](design.md)、[最終驗收索引](verification.md)。
2026-12-22，Render POST 候選版 `39dd247`。雲端 AMD EPYC 9V74、Linux 6.18.64、Python 3.12、VTK 9.7.3，程序實際回報 `vtkEGLRenderWindow`、Mesa llvmpipe（LLVM 19.1.7，256 bit）；無 GPU。執行環境可見 9 個邏輯 CPU／約 9.73 GiB RAM；每場景另啟一個 Uvicorn 程序，`taskset -c 0` 綁同一邏輯 CPU，VTK／Mesa 單執行緒設定，`WORKER_MAX_INFLIGHT=1`，無重疊發送。這不是 Kubernetes CPU quota 或專屬實體核心。

合成單材質格網，獨立資產各有不同幾何比例；非企業、廠商實檔。走真實 loopback HTTP multipart POST、場景載入及 1000×700 PNG；含固定視角、相同 payload 一次首請求與四次同內容重送。因此重送不代表逼近最壞冷載入，四筆樣本不報 p95。核秒為 Worker 的 Linux 計帳，峰值為該程序的 OS VmHWM，包含啟動與整輪請求，不包含客戶端、共用節點或容器 page cache。

| 場景 | 總三角面／不同 GLB 合計 | 首請求 | 重送中位 | 重送平均核秒 | 程序峰值 RSS |
|---|---:|---:|---:|---:|---:|
| 近百萬面單檔 | 999,698／17.18 MiB | 1054 ms | 761 ms | 0.768 | 658 MiB |
| 近百萬＋50 萬面、兩個獨立檔案 | 1,499,698／25.77 MiB | 1306 ms | 1035 ms | 1.050 | 722 MiB |
| 3×50 萬面、共用一個檔案 | 1,500,000／8.60 MiB | 690 ms | 550 ms | 0.553 | 543 MiB |
| 3×50 萬面、三個獨立檔案 | 1,500,000／25.79 MiB | 1285 ms | 1033 ms | 1.025 | 744 MiB |
| 兩個近百萬面的獨立檔案 | 1,999,396／34.36 MiB | 304 ms | 278 ms | 0.240 | 473 MiB |

前四列 20/20 回有效 PNG；最後一列 5/5 拒絕：HTTP 200、業務 code 422，超過 150 萬面場景預算。最後一列是**拒絕耗時，不是渲染耗時**；34.36 MiB 是兩個各約 17.18 MiB 檔案的總合，不是單一檔可突破 32 MiB。

## 對 75 組的意義

- 75 組不是 75 個持續的出圖流量。例：12 個活躍作者 × 每分鐘 3 次真正出圖 ÷ 60 = 0.60 RPS。長線拖曳的本地 2D 過渡、讀已存在的六視角均不計入 Render RPS。
- 按 40% 保留餘量，`RPS ≈ 0.60 × 可用核心 ÷ 平均核秒/次`。四 Pod 各 limit 1 CPU，實際可用四核時，近百萬單檔的**模型估算**約 3.13 RPS；百萬＋50 萬約 2.29 RPS。若在競爭時實測只取得合計 0.4 核，同一模型變成約 0.31、0.23 RPS；100m request 是調度與權重，不是 100m 硬上限或保證性能。
- 同 150 萬面時，獨立檔比共享檔 CPU 工時約 1.86 倍，峰值高約 201 MiB，不能僅用面數推算容量。保留 150 萬硬上限。先以約 10 萬面測互動代理的主觀畫質，保存原檔；不擅自降低正式輸出、拾取與量測精度。
- [已記錄的 Windows i5／RTX 4070 CPU/GPU 對照](capacity.md) 和[四 Worker 真實 URDF 混合測試](competition-capacity.md) 是另兩組獨立資料；後者 2 RPS 進件僅排空 1.50 次/s、同步 RSS 約 4.54 GiB（4,649 MiB），不能拿本次合成單進程 RSS 代替。K8s 上以真實貼圖與 URDF，補測 0.5／1／2 RPS、節流、冷快取、節點 CPU 競爭、尾延遲、記憶體與錯誤率，再決定 100m／250m／500m request。

重跑（Linux，需 `taskset`、Mesa EGL 和專案測試依賴，核心編號依執行環境）：

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m benchmarks.bench_linux_dense_http \
  --core 0 --samples 4 --output /tmp/workshop-render-dense-report.json
```
