# 项目与数据格式

## 项目目录

GUI 以用户输入的名称作为项目文件夹名：

```text
projects/<project-name>/
  generation_config.json
  rescue_arena.blend
  data.yaml
  classes.txt
  images/
    train/
    val/
    test/
  labels/
    train/
    val/
    test/
  kendryte_dataset.zip
```

`kendryte_dataset.zip` 仅在选择自动导出时出现。GUI 不会复用已存在的项目目录。测试渲染使用独立缓存目录 `projects/.previews/<project-name>/`，不会写入 `images/` 和 `labels/`。单独导出的 ZIP 也必须保存在 `projects/` 内。

## YOLOv5 配置

`data.yaml` 写入类别数、类别名称和相对 split 路径。标签文件每行使用五列：

```text
class_id x_center y_center width height
```

中心坐标与宽高都相对于图像宽高归一化到 0 到 1。类别 ID 与 `data.yaml` 中 `names` 列表下标一致。启用安全区识别后，类别顺序为四种目标类别、红色安全区、蓝色安全区。

安全区框来自地面区域的四角投影，并裁切到图像范围。只有至少 55% 的投影面积位于图像内时才写入标签。安全区作为区域目标时，其矩形框可能包含区域内未着色的地面，并与安全区中的目标框重叠，这是区域检测的标注语义。画面边缘只露出一小部分的安全区会跳过标注。

## 测试预览

测试渲染使用和正式数据集相同的场景构建、相机、灯光和标签投影逻辑，但只生成一张图，不写训练用 `data.yaml`。输出图与标签临时保存在项目内隐藏目录，并由 GUI 将 YOLO 框和类别名叠加显示。

## 勘智 Pascal VOC ZIP

导出器将 YOLO 标签转为 Pascal VOC XML。ZIP 内的条目直接位于压缩包根目录：

```text
images/<image-name>.jpg
xml/<image-name>.xml
labels.txt
```

`labels.txt` 中类别顺序与 YOLO 数据集一致。平台上传时选择此 ZIP，不要上传整个项目目录的二次压缩包。

## Git 忽略策略

`.gitignore` 排除 `projects/` 下的所有生成结果、传统 CLI 默认的 `dataset/`、导出数据、Python 缓存和 Blender 自动备份。源码和内置场地资源仍可提交。空的 `projects/` 目录由 `.gitkeep` 保留。
