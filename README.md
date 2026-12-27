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

默认从本地端口 `8765` 启动。如果端口被占用，程序会顺延查找后续 99 个端口并打印实际地址。也可以指定起始端口：

```bash
python3 gui.py --port 8770
```

环境变量 `GC_RESCUE_PORT` 也可设置默认起始端口，命令行 `--port` 优先。GUI 会打开实际监听地址。在界面中填写项目名称和合成参数，点击“测试渲染”查看单张图像及 YOLO 标签框，再点击“开始生成”创建正式数据集。详细步骤见 [docs/USER_GUIDE.md](docs/USER_GUIDE.md)。

## 项目输出

每个项目写入 `projects/项目名称/`。目录已存在时工具会停止并提示换一个名称，防止覆盖已有数据。正式项目包括参数快照、Blender 场景、YOLO 数据集、`sampling_report.json` 和 `run_metadata.json`。元数据记录 UTC 时间、Blender 版本、请求和实际采用的渲染器、完整有效参数、生成器 SHA-256、Git revision，以及各 split 图片/标注数量和各类别实例数。开始时先写入 `running` 状态，完整结束后改为 `completed`，因此中断项目可直接识别。选择勘智导出时，另在 `projects/` 下创建带项目名前缀的 ZIP。

```text
projects/
  demo-run/
    generation_config.json
    run_metadata.json
    rescue_arena.blend
    data.yaml
    classes.txt
    images/{train,val,test}/
    labels/{train,val,test}/
    sampling_report.json
  demo-run__dataset.zip
```

测试渲染文件暂存于 `projects/.previews/项目名称/`，不会进入正式数据集目录。所有 `projects/` 内容均被 Git 忽略，提交私有仓库时不会把本地合成结果传上去。

## 类别与标注

默认类别顺序为 `ordinary_supply`、`core_supply`、`casualty`、`hazard`。开启安全区识别后，红色安全区和蓝色安全区分别追加为 `red_safety_zone`、`blue_safety_zone`。位于安全区内的救援目标仍保留各自类别标注。

安全区类别只标注相机射线实际可见的彩色垫片区域。被围栏遮挡或画面外可见比例不足 35% 时会跳过标签，框不会套住整块安全区地面。安全区框仍可能与区域内物资框重叠。

类别 ID 顺序写入 `data.yaml` 与 `classes.txt`。YOLO 标签采用归一化的 `class_id x_center y_center width height` 格式。普通目标框根据网格真实顶点投影，安全区框根据射线命中的可见彩色垫片生成。

GUI 的“类别覆盖与易混淆场景”可以设置普通物资、核心目标、伤员和危险目标在含目标图像中的覆盖目标。渲染时会根据已生成标签的类别缺口调整后续相机关注点，尽量补足较少类别。各类目标的近景比例会分别统计，避免只有某一种目标有近景。颜色扰动在每个类别的基准色附近独立变化，用于模拟同类物块的耗材色差，不跨越其他类别的典型色。光照变化幅度会同时改变每张图的灯光能量、环境亮度和曝光。橘色目标进入红安全区、浅蓝目标进入蓝安全区、不同类别目标成对靠近和核心目标处于较暗光照等场景可单独启用。每次生成结束后检查 `sampling_report.json` 中的全部类别（含红蓝安全区）实例数、空标签图数量、类别组合、尺度分布、实际覆盖率和困难场景计数。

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
python3 kendryte_export.py --source projects/cli-demo --output projects/cli-demo__dataset.zip
```

平台压缩包根目录包含 `images/`、`xml/` 和 `labels.txt`。格式细节见 [docs/PROJECT_FORMAT.md](docs/PROJECT_FORMAT.md)。

