# Robot Library：型號選擇與原廠資料

工作台的模型庫只列出已上架、目前專案可使用的資產。原廠產品目錄是選型參考；其所列產品不一定已入庫，也不代表經過 Fab 資格認證或具再散布授權。

## 工作台怎麼用

1. 分類與廠商初始皆為「全部」。選分類時，只顯示該類別且符合搜尋文字的廠商。廠商可複選，結果為「分類符合、廠商任一符合、文字也符合」。廠商選項取自全部符合條件的型號，不是當前頁的九筆。
2. 點型號的「檢視」打開實際可用視角；新資產七張，舊資產六張。點任一張放大，保留其他視角的縮圖。游標在大圖上滾動可往前或往後換視角，視窗外仍可正常捲動。
3. 在「選型參考」開啟原廠產品總覽。比完系列，再從個別型號的「型號參考連結」核對版本。連結在新分頁開啟，不取代庫內搜尋或 PNG 預覽。
4. 管理員在頁首使用「上傳標準模型」，可填選填的型號參考網址。修改既有型號網址只更新目錄資料，不重傳或重算模型。普通預覽身份沒有管理員上架權限。詳見[管理上傳](library-admin.md)。

## 原廠入口

| 廠商 | 原廠選型入口 | 先看什麼 |
|---|---|---|
| FANUC 發那科 | [Robot Finder](https://www.fanuc.eu/eu-en/robot-finder) · [台灣產品總覽](https://www.fanuctaiwan.com.tw/product-fa.php?t=2) | 先依負載、臂展等條件篩系列，再核對所需機型。 |
| KUKA | [工業機器人系列](https://www.kuka.com/en-de/products/robot-systems/industrial-robots) | 比對系列的負載與最大臂展。 |
| ABB | [機器人產品總覽](https://www.abb.com/global/en/areas/robotics/products) | 先決定六軸、SCARA、Delta 或協作型，再下鑽。 |
| Yaskawa Motoman | [工業機器人 Spec Finder](https://www.motoman.com/en-us/products/robots/industrial) | 針對搬運、裝配、上下料等用途篩負載與臂展。 |
| Kawasaki | [台灣產品搜尋](https://kawasakirobotics.com/tw/products/) · [Clean Robots 系列搜尋](https://robotics.kawasaki.com/en1/R-search/) | 可先查有無晶圓搬運或潔淨系列。 |
| Stäubli | [潔淨室系列](https://www.staubli.com/global/en/robotics/products/industrial-robots/cleanroom.html) · [晶圓與光罩應用](https://www.staubli.com/global/en/robotics/industries/semiconductor/photomask-wafer-processing.html) | 核對潔淨規格、安裝形式、裝載物與工作範圍。 |
| Techman 達明 | [TM AI Cobot S 系列](https://www.tm-robot.com/zh-hant/product/tm-ai-cobot-s-series) · [TM12S 型號頁](https://www.tm-robot.com/zh-hant/product/tm-ai-cobot-s-series/TM12S) | 先看系列，再確認型號是否為 S／X 等特定版本。 |
| Universal Robots | [產品系列](https://www.universal-robots.com/products/) | 從協作手臂系列比負載、臂展與工具整合。 |
| DENSO | [工業機器人總覽](https://www.denso-wave.com/en/robot/) | 分開看小型多軸、水平機器人與協作型。 |
| Mitsubishi Electric | [MELFA 產品總覽](https://www.mitsubishielectric.com/fa/products/rbt/robot/) | 區分 RV 垂直多關節、RH 水平多關節及協作型。 |
| Kassow Robots | [KR 七軸系列](https://www.kassowrobots.com/products/7-axis-collaborative-robot-arm-kr-series) | 比對 KR 各型號的負載、臂展及安裝。 |
| OnRobot | [末端工具總覽](https://onrobot.com/en/products) · [3FG15](https://onrobot.com/en/products/3fg15-finger-gripper) · [3FG25](https://onrobot.com/en/products/3fg25) | 比夾持方式、開口行程、工具重量及控制方式。 |
| Robotiq | [自適應夾爪系列](https://robotiq.com/products/adaptive-grippers) | 核對 Hand-E 與其他系列的規格；不拿系列頁當特定子版本的證明。 |
| Wonik Robotics | [Allegro Hand 產品](https://wonikrobotics.com/en/sub/product/hand.php) | 核對版本、左右手與感測器配置。 |
| qbrobotics | [qb SoftHand Research](https://qbrobotics.com/product/qb-softhand-research/) | 分開看 Research 與其他 SoftHand 系列，不假定互換。 |

Fab 初篩先看潔淨要求與工件搬運方式，再扣除夾爪／轉接座重量核對有效載荷，最後確認臂展、安裝限制、控制器與介面。同系列也可能有不同潔淨等級及版本，應以該型號原廠規格和廠內驗證為準，不能從 URDF 外觀推定。
