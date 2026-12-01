#!/usr/bin/env python3
"""Batch resize and compress PNG/JPEG images while preserving aspect ratio.

Examples:
    python resize_images.py ./photos --scale 0.5 --width-threshold 1920
    python resize_images.py ./photos --scale 0.5 --width-threshold 1920 --height-threshold 1080
    python resize_images.py ./photos --scale 0.7 --quality 82 --in-place
    python resize_images.py ./photos --scale 0.8 --dry-run
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg"}
DEFAULT_OUTPUT_DIRNAME = "resized"


@dataclass
class Stats:
    scanned: int = 0
    processed: int = 0
    skipped: int = 0
    failed: int = 0
    bytes_before: int = 0
    bytes_after: int = 0


def scale_arg(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("scale must be a number") from exc
    if not 0 < number <= 1:
        raise argparse.ArgumentTypeError("scale must be in (0, 1]")
    return number


def nonnegative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return number


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Resize and compress PNG/JPEG images with aspect ratio preserved.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("src", type=Path, help="source file or directory")
    parser.add_argument(
        "--scale",
        type=scale_arg,
        default=0.8,
        help="retained resolution ratio, e.g. 0.5 halves width and height",
    )
    parser.add_argument(
        "--width-threshold",
        type=nonnegative_int,
        default=None,
        help="process only if width is greater than this; omit to disable",
    )
    parser.add_argument(
        "--height-threshold",
        type=nonnegative_int,
        default=None,
        help="process only if height is greater than this; when both thresholds "
             "are given, BOTH must be exceeded",
    )
    parser.add_argument("--quality", type=int, default=85, help="JPEG quality (1-95)")
    parser.add_argument(
        "--png-colors",
        type=nonnegative_int,
        default=256,
        help="quantize PNG to at most N colors (0 disables quantization / lossless; "
             "256 suits screenshots)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="output directory (default: <source directory>/resized)",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="overwrite source files (incompatible with --output)",
    )
    parser.add_argument("--no-recursive", action="store_true", help="skip subdirectories")
    parser.add_argument(
        "--dry-run", action="store_true", help="list affected files without writing"
    )
    parser.add_argument(
        "--keep-smaller",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="keep original bytes if processing would grow the file "
             "(enabled by default; disable with --no-keep-smaller)",
    )

    args = parser.parse_args(argv)
    if not 1 <= args.quality <= 95:
        parser.error("--quality must be in 1..95")
    if args.png_colors and not 2 <= args.png_colors <= 256:
        parser.error("--png-colors must be in 2..256 when specified")
    if args.in_place and args.output:
        parser.error("--in-place and --output are mutually exclusive")
    if not args.src.exists():
        parser.error(f"path not found: {args.src}")
    if not (args.src.is_dir() or args.src.is_file()):
        parser.error(f"not a file or directory: {args.src}")
    if args.src.is_file() and args.src.suffix.lower() not in IMAGE_EXTENSIONS:
        parser.error(f"unsupported image extension: {args.src.suffix}")
    return args


def iter_images(src: Path, recursive: bool, excluded: list[Path]):
    if src.is_file():
        yield src
        return
    pattern = "**/*" if recursive else "*"
    for path in sorted(src.glob(pattern)):
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        if any(path.is_relative_to(directory) for directory in excluded):
            continue
        yield path


def target_size(width: int, height: int, scale: float) -> tuple[int, int]:
    return max(1, round(width * scale)), max(1, round(height * scale))


def clears_thresholds(width: int, height: int, args: argparse.Namespace) -> bool:
    """Thresholds are lower bounds; when both are set, both must be exceeded."""
    if args.width_threshold is not None and width <= args.width_threshold:
        return False
    if args.height_threshold is not None and height <= args.height_threshold:
        return False
    return True


def prepare_image(image: Image.Image, fmt: str, png_colors: int) -> Image.Image:
    if fmt == "JPEG":
        if image.mode in ("RGBA", "LA") or (
            image.mode == "P" and "transparency" in image.info
        ):
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel("A"))
            return background
        if image.mode != "RGB":
            return image.convert("RGB")
    elif fmt == "PNG" and png_colors and image.mode not in ("P", "1"):
        method = (
            Image.Quantize.FASTOCTREE
            if image.mode == "RGBA"
            else Image.Quantize.MEDIANCUT
        )
        return image.quantize(colors=png_colors, method=method)
    return image


def save_image(image: Image.Image, dst: Path, fmt: str, quality: int) -> None:
    kwargs: dict[str, object] = {"format": fmt}
    if fmt == "JPEG":
        kwargs.update(quality=quality, optimize=True, progressive=True)
    else:
        kwargs.update(optimize=True)
    image.save(dst, **kwargs)


def process(args: argparse.Namespace) -> int:
    src = args.src.resolve()
    base = src.parent if src.is_file() else src
    if args.in_place:
        output = base
    else:
        output = (args.output or base / DEFAULT_OUTPUT_DIRNAME).resolve()

    excluded = [output] if output.is_relative_to(base) and output != base else []
    stats = Stats()
    planned: list[tuple[Path, Path, tuple[int, int], tuple[int, int]]] = []

    for source in iter_images(src, not args.no_recursive, excluded):
        stats.scanned += 1
        try:
            with Image.open(source) as raw:
                image = ImageOps.exif_transpose(raw)
                width, height = image.size
                if not clears_thresholds(width, height, args):
                    stats.skipped += 1
                    continue
                new_size = target_size(width, height, args.scale)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            stats.failed += 1
            print(f"  [FAIL] {source.relative_to(base)}: {exc}", file=sys.stderr)
            continue

        relative = source.relative_to(base)
        destination = output / relative if not args.in_place else source
        planned.append((source, destination, (width, height), new_size))

    if args.dry_run:
        print(f"DRY RUN - {len(planned)} image(s) would be processed -> {output}")
        for source, _, size, new_size in planned:
            print(f"  {source.relative_to(base)}: {size[0]}x{size[1]} -> "
                  f"{new_size[0]}x{new_size[1]}")
    else:
        output.mkdir(parents=True, exist_ok=True)
        for source, destination, size, new_size in planned:
            before = source.stat().st_size
            temporary = None
            try:
                if args.in_place:
                    temporary = destination.with_name(destination.name + ".resize-tmp")
                    target = temporary
                else:
                    target = destination
                    target.parent.mkdir(parents=True, exist_ok=True)

                with Image.open(source) as raw:
                    image = ImageOps.exif_transpose(raw)
                    image = image.resize(new_size, Image.Resampling.LANCZOS)
                    fmt = "JPEG" if source.suffix.lower() in {".jpg", ".jpeg"} else "PNG"
                    image = prepare_image(image, fmt, args.png_colors)
                    save_image(image, target, fmt, args.quality)

                if temporary is not None:
                    if args.keep_smaller and temporary.stat().st_size > before:
                        temporary.unlink()
                        stats.skipped += 1
                        print(f"  {source.relative_to(base)}: kept original "
                              "(resized file would be larger)")
                        continue
                    os.replace(temporary, destination)

                after = destination.stat().st_size
                if args.keep_smaller and after > before:
                    shutil.copy2(source, destination)
                    after = destination.stat().st_size
                    note = " (kept original: resized file was larger)"
                else:
                    note = ""
                stats.processed += 1
                stats.bytes_before += before
                stats.bytes_after += after
                print(f"  {source.relative_to(base)}: {size[0]}x{size[1]} -> "
                      f"{new_size[0]}x{new_size[1]}, "
                      f"{before / 1024:.1f} -> {after / 1024:.1f} KiB{note}")
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the batch
                if temporary is not None and temporary.exists():
                    temporary.unlink()
                stats.failed += 1
                print(f"  [FAIL] {source.relative_to(base)}: {exc}", file=sys.stderr)

    print(
        f"\nScanned {stats.scanned}, processed {stats.processed}, "
        f"skipped {stats.skipped} (threshold / kept original), failed {stats.failed}."
    )
    if stats.processed:
        saved = stats.bytes_before - stats.bytes_after
        ratio = saved / stats.bytes_before * 100 if stats.bytes_before else 0
        print(
            f"Disk usage: {stats.bytes_before / 1048576:.2f} MiB -> "
            f"{stats.bytes_after / 1048576:.2f} MiB "
            f"({'saved' if saved >= 0 else 'extra'} {abs(saved) / 1048576:.2f} MiB, "
            f"{abs(ratio):.1f}%)."
        )
    return 1 if stats.failed else 0


def main() -> int:
    return process(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
