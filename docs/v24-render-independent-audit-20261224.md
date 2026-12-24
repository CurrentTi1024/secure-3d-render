# Render V2.4 獨立程式碼審查與強化

基準：遠端 main `1255c56a2345984a050f7ba7539eedf015aa86db`。與四份 V2.4 規格中 Render Service 章節逐項核對。GLB 裁切功能不在此分支。未改動公開或私有 API 路由、回應欄位、六／七視角、相機語意或資產格式。

## 發現與處理

| 優先級 | 原始缺口與實測 | 修正 |
|---|---|---|
| P1 | `geometry/glb.py` 原 37/52/105–159：唯一 accessor 與可見面數不足以代表 decoder 配置。3,748 bytes 合法測例共享 100 vertices/3 indices，20 可見 primitive + 30 未引用 primitive；原 preflight 20 faces，但 Trimesh 5.2.6 實際建立 50 mesh、5,000 vertices、50 獨立 vertex buffers。擴大合法 accessor 及重複 primitive 可在 native allocation 前超過資源預算。 | 預檢所有 decoded primitive（包括未引用）、重複 node、展開 accessor counts、vertex/visual/attribute bytes，以及每個 material 的重複 base-color texture。Exact scene 在一次性載入靜態來源前做 aggregate 預檢；display 在保留多份 exact asset 前做同類檢查；proxy 独立計數。 |
| P1 | `geometry/urdf.py` 原 391–410/481–504：PLY `process=False` 只查面數、finite vertices，未查索引範圍。4 頂點／2 三角面的 URDF ZIP 第二面索引 99、-99、-1 全部通過 articulate，會交由 VTK native connectivity（故未實際 render 錯誤 mesh）。 | 集中驗證三角面、整數 index、0 ≤ index < vertex count、有限頂點、vertex/face caps；所有 mesh decoder、URDF 視覺、GLB 解析及 VTK actor 最終邊界檢查。PLY header 先限制宣告列數與 ASCII 行數，避免 generic parser 逐行分配；不嘗試載入外部 texture。 |
| P1 | `geometry/assembly.py` 原 34–61：第二個不同姿態／縮放會先配置 mesh，再查整個 scene 預算。 | 同一 source 首次取得 topology invariant counts 後，後續 pose/scale 達上限先拒絕，再配置；不改變合法 FK 與幾何。不同未見 native source 仍各別有界，逐一解析後檢查。 |
| P2 | `strict_json.py` / `main.py`：CPython 4301-digit integer 造成 plain ValueError，合法 HTTP 路由實測 malformed options 得 HTTP503 + Retry-After，誤報 native service 故障。 | JSON integer token 先限制 256 digits；過長語法明確 HTTP400，非重試型錯誤。正常 schema 之範圍仍獨立驗證。 |

### 防線預算

- 原 GLB 32 MiB、exact source 1M 三角面、display source 1.5M、scene 原面數限制保留。
- 每來源既有 7M accessor 預算擴張到實際 decoder 逐 primitive 累計，另設 4.5M 頂點、1000 primitive/visual 上限；以 8 bytes × 最大 4 components × 7M 為保守 attribute-byte 計數上限（224 MB 十進制），非實際程序 RSS 保證。
- URDF 內嵌 GLB 額外以每來源 1.5M 頂點、1M exact 面數預檢；整個 URDF 仍保留既有 512 visual / 1.5M 頂點等限制。
- Exact/display scene 當前額外檢查 4.5M vertices、2048 visuals、256 MiB 保守展開 attribute-byte 計數；重複 instance、未引用 primitive、不同 pose/scale 均非免費。32M texture pixels 計入重複引用；不將任何 cap 當真實 memory 峰值保證。
- 這是有界輸入防線，不是可接受所有 GLB/URDF 的承諾；超出拒絕 422，不做偷偷降面或修改使用者原始資料。

## 已實測

- Windows Python 3.12 / pinned Trimesh 5.2.6、VTK：全套 **186/186 PASS**，8.54 秒；Ruff PASS（原本 174 測例全部保留，新增 12）。
- 八個既有 vendor fixture ZIP 於基準與強化版本分別實際 articulate，各自面數、links、controls 完全相同：Go2 398632/42/12、Kuka 8942/8/7、model 14758/8/7、OMX-F 113976/10/6、OMY-3M 367708/9/6、Open Manipulator X 81656/9/5、Panda 102759/13/8、xArm6+gripper 100890/15/7。
- Windows 實際 native Go2 398632 triangles 與 Panda 102759 triangles，exact frame 1000×700 RGBA、七視角 512×360 RGBA 各通過；觀察 Go2 exact 1.382s / preview 0.55s、Panda exact 0.535s / preview 0.192s，單次測試不作容量承諾。
- 無 OOM 攻擊實測：以縮小預算和小型 fixture 驗證拒絕發生在 native allocation 前；故意不將錯誤 PLY connectivity 送入 VTK。
- 此分支沒有重跑 Docker／實際 Linux 2GiB 壓測（另一個隔離工作同時使用 Docker）。部署門檻仍需整合 Linux CI、實際資產壓測、operator resource/deadline 和 GPU 等環境確認。

## 其他契約核對

9 個 canonical 私有 POST actions 與 /health 一致；auth 在讀 body/native admission 前、multipart UTF-8/完整長度與 asserted SHA256、frame points 禁止 proxy、V2.4 gallery seven-view 真等角保留、編輯器 legacy iso 不改、兩點距離 canonical mm、Native thread permit 在 compute 實際完成才釋放；cache scoped/HMAC、LRU 封頂、unready on native stall 等原機制保留。無新 P0。Shared MinIO proxy cache 仍 default off，bucket lifecycle/TTL 依部署驗證；`RENDER_REQUIRE_ASSET_INTEGRITY=1`、1 inflight/Pod、私網/TLS、liveness/supervisor restart 及正式 GPU 屬部署條件，未宣稱已驗證。精確 native 不同未見 source 本身逐一有界解析，尚未有完整跨 source 原始 URDF 預估而不解析；本次修正先移除已確認的重複 pose 過量配置。
