# GC-Rescue27-DataRender

面向 2027 年广东省大学生工创大赛“智能+工程创新”赛道的 Blender 合成数据工具。它根据场地模型随机生成相机视角、救援目标位置和灯光，输出可用于 YOLOv5 的目标检测数据集，也可导出勘智云平台所需的 Pascal VOC ZIP。

## 环境要求

- Blender 4.2 或更新版本。EEVEE 可使用核显，Cycles 使用 CPU 渲染。
- Python 3.10 或更新版本，用于启动本地 GUI 和平台导出工具。
- 不需要额外 Python 包。

## 启动

```bash
python3 gui.py
```

GUI 会在浏览器打开 `http://127.0.0.1:8765`。在界面中填写项目名称和合成参数，点击“测试渲染”查看单张图像及 YOLO 标签框，再点击“开始生成”创建正式数据集。详细步骤见 [docs/USER_GUIDE.md](docs/USER_GUIDE.md)。

## 项目输出

每个项目写入 `projects/项目名称/`。目录已存在时工具会停止并提示换一个名称，防止覆盖已有数据。正式项目包括参数快照、Blender 场景、YOLO 数据集和可选的勘智 ZIP。

```text
projects/
  demo-run/
    generation_config.json
    rescue_arena.blend
    data.yaml
    classes.txt
    images/{train,val,test}/
    labels/{train,val,test}/
    kendryte_dataset.zip        # 选择勘智导出时生成
```

测试渲染文件暂存于 `projects/.previews/项目名称/`，不会进入正式数据集目录。所有 `projects/` 内容均被 Git 忽略，提交私有仓库时不会把本地合成结果传上去。

## 类别与标注

默认类别顺序为 `ordinary_supply`、`core_supply`、`casualty`、`hazard`。开启安全区识别后，红色安全区和蓝色安全区分别追加为 `red_safety_zone`、`blue_safety_zone`。位于安全区内的救援目标仍保留各自类别标注。

安全区类别标注的是地面区域的俯视投影范围。区域被画面边缘裁切且可见面积低于 55% 时会跳过该区域标签，避免给大块画外区域生成误导框。安全区是区域目标，YOLO 矩形框会包含区域内部未着色的地面，也可能与区域内物资框重叠。

类别 ID 顺序写入 `data.yaml` 与 `classes.txt`。YOLO 标签采用归一化的 `class_id x_center y_center width height` 格式。目标物体使用变换后的三维包围盒投影，安全区使用地面区域四角投影并裁切到画面。

## 分辨率

GUI 提供 GC2093 常用 `640×480`、`1280×720`、`1280×960`、`1920×1080` 预设，也可选“自定义”输入宽高。GC2093 镜头视场角因模组而异，建议用实拍画面校准水平视场角。

## 命令行

可以不启动 GUI，直接生成 YOLOv5 数据集：

```bash
blender -b --python rescue_synth.py -- --samples 10 --seed 27 --output projects/cli-demo
```

命令行路径由 `--output` 指定，省略参数时写入 `projects/cli-run/`。GUI 会自动使用 `projects/项目名称`，并将配置传给 Blender。

可将项目转换为勘智 Pascal VOC ZIP：

```bash
python3 kendryte_export.py --source projects/cli-demo --output projects/kendryte_dataset.zip
```

平台压缩包根目录包含 `images/`、`xml/` 和 `labels.txt`。格式细节见 [docs/PROJECT_FORMAT.md](docs/PROJECT_FORMAT.md)。

