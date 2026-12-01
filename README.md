# image-resizer

批量缩放并压缩 PNG/JPEG 图片，保持原始宽高比。Python + Pillow，单文件脚本。

## 安装

```bash
pip install Pillow
```

需要 Python 3.9 及以上。

## 用法

```bash
python resize_images.py <文件或目录> [选项]
```

### 示例

```bash
# 预览会处理哪些文件，不写入
python resize_images.py ./photos --scale 0.5 --width-threshold 1920 --dry-run

# 宽度 > 1920 的图片缩到 50%，输出到 ./photos/resized/
python resize_images.py ./photos --scale 0.5 --width-threshold 1920

# 宽 > 1920 且 高 > 1080 才处理
python resize_images.py ./photos --scale 0.5 --width-threshold 1920 --height-threshold 1080

# 原地覆盖原图，JPEG 质量 82
python resize_images.py ./photos --scale 0.7 --quality 82 --in-place

# 只处理单张图片，输出到该文件所在目录的 resized/ 下
python resize_images.py ./photos/image-3-1-1.png --scale 0.5
```

### 参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `src` | 必填 | 源文件或目录 |
| `--scale` | `0.8` | 保留的分辨率比例，范围 `(0, 1]`；`0.5` 表示宽高各减半 |
| `--width-threshold` | 无 | 仅处理宽度严格大于该值的图片 |
| `--height-threshold` | 无 | 仅处理高度严格大于该值的图片 |
| `--quality` | `85` | JPEG 质量，1–95 |
| `--png-colors` | `256` | PNG 量化颜色上限，2–256；设 `0` 关闭量化（保持无损） |
| `--output` | `<src>/resized` | 输出目录 |
| `--in-place` | 关 | 覆盖原图，与 `--output` 互斥 |
| `--no-recursive` | 关 | 不扫描子目录 |
| `--dry-run` | 关 | 只列出待处理文件，不写入 |
| `--keep-smaller` | 开 | 处理后体积反而变大时保留原文件；用 `--no-keep-smaller` 关闭 |

## 阈值规则

- 两个阈值都是下限，必须**严格大于**才处理（等于不算）。
- 只指定一个：只判断那一项。
- 两个都指定：必须**同时满足**（宽 > 阈值 且 高 > 阈值）。
- 都不指定：处理全部图片。
- 判断基于 EXIF 方向转正后的实际宽高。

## 行为说明

- 默认输出到源目录下的 `resized/`，保留原有子目录结构，不改动原图。输出目录会自动跳过，可重复运行。
- 传单个文件时，以该文件所在目录为基准：默认输出到 `<所在目录>/resized/<文件名>`，`--output` 与 `--in-place` 同样适用。
- 递归扫描 `.png` / `.jpg` / `.jpeg`，扩展名大小写不敏感。
- JPEG 使用 `quality + optimize + progressive`，`--quality` 只对 JPEG 生效。PNG 默认量化到 256 色并用 `optimize` 编码（有损，透明通道保留）；设 `--png-colors 0` 可关闭量化、保持无损。`--scale` 降分辨率对两种格式都有效。
- 默认启用 `--keep-smaller`：处理结果若比原文件更大则保留原文件；`--in-place` 下直接跳过该文件，不覆盖原图。用 `--no-keep-smaller` 关闭。
- 输出不保留 EXIF 信息；原地覆盖采用临时文件 + 原子替换，写一半失败不会破坏原图。
- 单张图片损坏只报错不中断，最后汇总节省的磁盘空间；出现失败时退出码为 1。

## 为什么 PNG 缩小分辨率后体积降得不多

PNG 是无损格式，文件大小取决于像素的**颜色复杂度**，而不是像素数。文档截图、界面截图本身颜色就不多，但文字边缘的抗锯齿会产生大量中间灰阶；Lanczos 缩放又引入新的中间色，压缩率反而下降，个别图片甚至变大。

这类图片真正有效的手段是**调色板量化**：把颜色压到 256 色以内，视觉几乎无损，体积通常能降到原来的 1/5 左右。因此 `--png-colors` 默认设为 256。照片类 PNG（渐变多、颜色丰富）量化可能出现色带，遇到时用 `--png-colors 0` 关闭量化。

已在 Python 3.13 / Pillow 13 上验证。
