"""Convert a YOLOv5 dataset to the Kendryte cloud Pascal VOC ZIP layout."""

import argparse
import ast
import json
import math
import re
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape


MAX_IMAGES = 1000
MIN_IMAGES = 30
MAX_ARCHIVE_BYTES = 200 * 1024 * 1024
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}


def read_class_names(dataset_dir):
    yaml_path = dataset_dir / "data.yaml"
    if yaml_path.is_file():
        match = re.search(r"(?m)^names:\s*(\[.*\])\s*$", yaml_path.read_text(encoding="utf-8"))
        if match:
            names = ast.literal_eval(match.group(1))
            if isinstance(names, list) and names and all(isinstance(name, str) for name in names):
                return names

    classes_path = dataset_dir / "classes.txt"
    if classes_path.is_file():
        entries = re.findall(r"\d+\s*:\s*([^,\n]+)", classes_path.read_text(encoding="utf-8"))
        if entries:
            return [entry.strip() for entry in entries]
    raise ValueError(f"无法从 {dataset_dir} 读取类别名称，请检查 data.yaml 或 classes.txt")


def image_dimensions(path):
    data = path.read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if not data.startswith(b"\xff\xd8"):
        raise ValueError(f"不支持的图片格式：{path.name}")

    offset = 2
    start_of_frame = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while offset + 4 <= len(data):
        if data[offset] != 0xFF:
            offset += 1
            continue
        while offset < len(data) and data[offset] == 0xFF:
            offset += 1
        if offset >= len(data):
            break
        marker = data[offset]
        offset += 1
        if marker in {0xD8, 0xD9, 0x01, *range(0xD0, 0xD8)}:
            continue
        segment_length = int.from_bytes(data[offset:offset + 2], "big")
        if marker in start_of_frame and offset + 7 <= len(data):
            height = int.from_bytes(data[offset + 3:offset + 5], "big")
            width = int.from_bytes(data[offset + 5:offset + 7], "big")
            return width, height
        offset += segment_length
    raise ValueError(f"无法读取图片尺寸：{path.name}")


def label_to_object(line, class_names, width, height, label_path, line_number):
    values = line.split()
    if len(values) != 5:
        raise ValueError(f"标签格式错误：{label_path}:{line_number}")
    try:
        class_id = int(values[0])
        center_x, center_y, box_width, box_height = map(float, values[1:])
    except ValueError as error:
        raise ValueError(f"标签包含非数字内容：{label_path}:{line_number}") from error
    if not 0 <= class_id < len(class_names):
        raise ValueError(f"类别编号超出范围：{label_path}:{line_number}")
    if not all(math.isfinite(value) for value in (center_x, center_y, box_width, box_height)):
        raise ValueError(f"标签包含无效坐标：{label_path}:{line_number}")
    if box_width <= 0 or box_height <= 0:
        raise ValueError(f"标签框宽高必须大于零：{label_path}:{line_number}")

    x_min = max(1, math.floor((center_x - box_width / 2) * width) + 1)
    y_min = max(1, math.floor((center_y - box_height / 2) * height) + 1)
    x_max = min(width, math.ceil((center_x + box_width / 2) * width))
    y_max = min(height, math.ceil((center_y + box_height / 2) * height))
    if x_max < x_min or y_max < y_min:
        raise ValueError(f"标签框不在图片范围内：{label_path}:{line_number}")
    return (class_names[class_id], x_min, y_min, x_max, y_max)


def make_voc_xml(image_name, image_path, width, height, objects):
    xml_objects = []
    for name, x_min, y_min, x_max, y_max in objects:
        xml_objects.append(
            "    <object>\n"
            f"      <name>{escape(name)}</name>\n"
            "      <pose>Unspecified</pose>\n"
            "      <truncated>0</truncated>\n"
            "      <difficult>0</difficult>\n"
            "      <bndbox>\n"
            f"        <xmin>{x_min}</xmin><ymin>{y_min}</ymin>\n"
            f"        <xmax>{x_max}</xmax><ymax>{y_max}</ymax>\n"
            "      </bndbox>\n"
            "    </object>"
        )
    return (
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<annotation>\n"
        "  <folder>images</folder>\n"
        f"  <filename>{escape(image_name)}</filename>\n"
        f"  <path>{escape(image_path)}</path>\n"
        "  <source><database>Unknown</database></source>\n"
        "  <size>\n"
        f"    <width>{width}</width><height>{height}</height><depth>3</depth>\n"
        "  </size>\n"
        "  <segmented>0</segmented>\n"
        + "\n".join(xml_objects)
        + "\n</annotation>\n"
    )


def collect_images(dataset_dir):
    images_dir = dataset_dir / "images"
    images = sorted(path for path in images_dir.rglob("*") if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES)
    if not images:
        raise ValueError(f"没有在 {images_dir} 找到 JPG 或 PNG 图片")
    return images


def read_image_objects(image_path, dataset_dir, class_names):
    relative = image_path.relative_to(dataset_dir / "images")
    split = relative.parts[0] if len(relative.parts) > 1 else "train"
    label_path = dataset_dir / "labels" / split / f"{image_path.stem}.txt"
    width, height = image_dimensions(image_path)
    objects = []
    if label_path.is_file():
        for line_number, line in enumerate(label_path.read_text(encoding="utf-8").splitlines(), start=1):
            if line.strip():
                objects.append(label_to_object(line, class_names, width, height, label_path, line_number))
    return width, height, objects


def export_dataset(dataset_dir, archive_path):
    dataset_dir = Path(dataset_dir).expanduser().resolve()
    archive_path = Path(archive_path).expanduser().resolve()
    if not dataset_dir.is_dir():
        raise ValueError(f"数据集目录不存在：{dataset_dir}")
    class_names = read_class_names(dataset_dir)
    images = collect_images(dataset_dir)
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    image_names = [path.name for path in images]
    if len(set(image_names)) != len(image_names):
        raise ValueError("不同 split 中存在重名图片，无法平铺到平台要求的 images 目录")

    annotated_images = []
    empty_count = 0
    for image_path in images:
        width, height, objects = read_image_objects(image_path, dataset_dir, class_names)
        if objects:
            annotated_images.append((image_path, width, height, objects))
        else:
            empty_count += 1
    if len(annotated_images) < MIN_IMAGES:
        raise ValueError(
            f"移除 {empty_count} 张无目标图片后只剩 {len(annotated_images)} 张有效标注图片，"
            f"平台训练至少需要 {MIN_IMAGES} 张"
        )
    if len(annotated_images) > MAX_IMAGES:
        raise ValueError(f"平台最多接受 {MAX_IMAGES} 张有效标注图片，当前找到 {len(annotated_images)} 张")

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix=f".{archive_path.name}.", suffix=".tmp", dir=archive_path.parent, delete=False) as temp_file:
            temporary_path = Path(temp_file.name)
        with zipfile.ZipFile(temporary_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            archive.writestr("labels.txt", "\n".join(class_names) + "\n")
            for index, (image_path, width, height, objects) in enumerate(annotated_images, start=1):
                image_name = image_path.name
                archive.write(image_path, f"images/{image_name}")
                archive.writestr(
                    f"xml/{image_path.stem}.xml",
                    make_voc_xml(image_name, f"images/{image_name}", width, height, objects),
                )
                print(f"[{index}/{len(annotated_images)}] 已转换 {image_name}", flush=True)

        archive_size = temporary_path.stat().st_size
        if archive_size > MAX_ARCHIVE_BYTES:
            raise ValueError(f"压缩包为 {archive_size / 1024 / 1024:.1f} MB，超过平台 200 MB 限制")
        temporary_path.replace(archive_path)
        summary = {
            "images": len(annotated_images),
            "skipped_empty_images": empty_count,
            "classes": class_names,
            "archive_bytes": archive_size,
            "archive": str(archive_path),
        }
        if empty_count:
            print(f"已跳过 {empty_count} 张没有目标标注的图片", flush=True)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        return summary
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parent / "dataset")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "kendryte_dataset.zip")
    args = parser.parse_args()
    export_dataset(args.source, args.output)


if __name__ == "__main__":
    main()
