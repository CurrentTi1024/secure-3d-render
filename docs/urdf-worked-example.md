# 從一個 URDF 看懂 Mesh、關節與算圖

**URDF 記錄零件關係、座標和外觀的來源，不把 STL／DAE／GLB 網格塞在 XML 裡。** 算連桿姿態只需關節樹；畫原廠輪廓則要讀 `visual` 指定的幾何。ROS 可定義更多物理屬性；本平台只實作[技術鏈路所列的子集](technical-pipeline.md)。

## 1. 小例子：一個底座、一支前臂、一個關節

將下列 XML 放在 `robot.urdf`。檔名為教學示意，ZIP 中須放入自己有權使用的網格，不是產品下載入口。

```xml
<?xml version="1.0"?>
<robot name="workshop_demo">
  <link name="base">
    <visual>
      <origin xyz="0 0 0.04" rpy="0 0 0"/>
      <geometry><box size="0.24 0.18 0.08"/></geometry>
      <material name="base_gray"><color rgba="0.45 0.48 0.56 1"/></material>
    </visual>
  </link>

  <link name="forearm">
    <visual>
      <origin xyz="0.14 0 0" rpy="0 0 0"/>
      <geometry><mesh filename="meshes/visual/forearm.glb" scale="1 1 1"/></geometry>
    </visual>
    <collision>
      <origin xyz="0.14 0 0" rpy="0 0 0"/>
      <geometry><mesh filename="meshes/collision/forearm.stl"/></geometry>
    </collision>
  </link>

  <joint name="elbow" type="revolute">
    <parent link="base"/>
    <child link="forearm"/>
    <origin xyz="0 0 0.08" rpy="0 0 0"/>
    <axis xyz="0 0 1"/>
    <limit lower="-1.5708" upper="1.5708" effort="8" velocity="2"/>
  </joint>
</robot>
```

```text
demo-arm.zip
├── robot.urdf
└── meshes/
    ├── visual/forearm.glb
    └── collision/forearm.stl
```

| 每段語法 | 作用及本例結果 |
|---|---|
| `link name="forearm"` | 一個剛體與它自己的座標系。可以有多個 visual；檔案不是一個 link 的必要條件。 |
| `joint` 的 parent、child、`origin` | 把前臂接到底座，肘軸裝在底座上方 0.08 m。該 origin 相對 **父 link**，不是網格前移的 `0.14 m`。 |
| `axis xyz="0 0 1"`、`limit` | 在關節自己的座標系沿 Z 軸旋轉。90° 約為 1.5708 rad；轉角用 rad，線性位移用 m。平台檢查角度／位移上下限，不模擬 effort、velocity 或 dynamics。 |
| `visual` 與自己的 `origin` | 要顯示的外觀。把 GLB 的模型原點相對前臂框架沿 X 放 0.14 m；底座不用網格，直接畫 box。 |
| `collision` 與自己的 `origin` | 供支援的物理／碰撞程式使用的替代形狀，可以比外觀簡單。這個工作站 **不做碰撞求解或干涉判定**，也不以它代替 visual；該 STL 在原始包保留，但這條算圖路徑不將它當作可見網格。 |
| `inertial`（本例省略） | 質量、質心和慣性。屬於 URDF 可定義的模擬用途；本平台不做動力學。 |

在這個案例把 elbow 設為 30°，關節位置仍在 (0, 0, 0.08) m。從上方看，前臂 visual 的中心偏移由 (0.14, 0, 0) 轉成約 (0.121, 0.070, 0) m，再加上關節位置；下游工具依同一座標鏈一起轉。伺服器在把 URDF 的 Z-up 轉為算圖 Y-up 前，可以用下式理解：

```text
T_world_forearm = T_world_base × T_elbow_origin × R_axis(elbow)
T_world_visual  = T_world_forearm × T_visual_origin × S_mesh × T_GLB_node
```

只算第一行不需要載入任何網格；要把第二行畫成像素，才需要 visual 的幾何。GLB 內部若有受支援的子節點變換，會再接上，並不是把 vertex 當成已經在世界座標。

## 2. GLB、DAE、STL：用途看標籤，不看副檔名

- `visual filename="...stl"` 會讀 STL 的三角形來畫，並可由 URDF 顏色補色；STL 通常不帶可依賴的貼圖或單位宣告。`collision filename="...stl"` 才是該連桿宣告的碰撞形狀。相同副檔名不意味同用途。
- 靜態 **DAE**、**OBJ**、**PLY** 也可作 visual。若來源依賴 DAE／OBJ 外部貼圖，驗收應看 PNG，不能想當然地認為顏色、UV、外部材質完全等同來源軟體。**自包含 GLB** 可帶可支援的底色貼圖；不保證完整 PBR。網格尺度必須是正值，鏡射應先在來源工具輸出成實際幾何。
- 若希望一個 URDF 檔可以獨立匯入，把前臂的 `<mesh .../>` 改為 `<box size="0.28 0.055 0.055"/>`、`<cylinder radius="0.03" length="0.28"/>` 或 `<sphere radius="0.055"/>`，並刪除示例中外部 collision 引用；關節語法不用改。box 表示尺寸，並不憑空重建原廠曲面。
- 相對路徑以 URDF 所在目錄為起點。若用 `package://workshop_demo/meshes/visual/forearm.glb`，封裝內保留套件名稱或能匹配到唯一套件相對路徑。找不到或重名不唯一會拒絕，不能用任一同名 STL 取代。Xacro 先展開，封裝不要夾帶第二個 URDF。

## 3. 可動與不可動的範圍

`fixed` 只套原點，不提供滑桿；`revolute` 限位旋轉；`prismatic` 沿軸直移；`continuous` 在 URDF 本來是不限圈，本平台的獨立控制採 −π 到 +π 的姿態窗，不是多圈控制器。對稱夾爪可用 `<mimic joint="driver" multiplier="-1" offset="0"/>` 表示跟隨關節，以 driver 範圍和跟隨端限位交集檢查，不產生第二支獨立滑桿。一個 link 樹只能有一個根；floating／planar、閉鏈、多根、IK、物理接觸都不在這條工作站路徑。

## 4. 接到真實程式

```mermaid
flowchart LR
    A["robot.urdf"] --> B["defusedxml 解析，一個根與關節限位"]
    B --> C["NumPy 與 Trimesh 計算 link 正向姿態"]
    D["visual: box 或檔案 URI"] --> E["相依解析及網格解碼"]
    E --> F["套上 link、visual、GLB 節點變換"]
    C --> F
    F --> G["VTK OpenGL 離屏渲染 → RGBA → PNG"]
    G --> H["React 圖片層與 CSS 過渡"]
    I["離線示範內建幾何"] --> J["獨立 Canvas 2D 正交投影及 z-buffer"]
```

程式入口依序是 `urdf.bundle / poses / _articulate`、`geometry.assembly.assemble`、`scene.compute` 和 `renderer.render`；限制與可回傳欄位見[關鍵技術鏈路](technical-pipeline.md)，封裝邊界見[URDF 依賴封裝](urdf-archives.md)。規格背景可對照 [ROS urdfdom 專案及版本說明](https://github.com/ros/urdfdom) 和 [ROS 2 碰撞／慣性教學](https://github.com/ros2/ros2_documentation/blob/rolling/source/Capabilities/Simulation/URDF/Adding-Physical-and-Collision-Properties-to-a-URDF-Model.rst)；上表的支援或拒絕情況以本倉庫實作為準。`tests/test_documented_urdf.py` 直接取出這裡的 XML，在真實 VTK 內驗證 GLB visual 調角出圖、僅替換 collision STL 不改 PNG、缺 visual mesh 拒絕、以及改成 primitives 的單檔可轉動。