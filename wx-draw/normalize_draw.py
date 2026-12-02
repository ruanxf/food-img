#!/usr/bin/env python3
"""整理 draw 目录里的图片，并把结果压缩成 CDN 可直接使用的透明 PNG。

用途
----
1. 递归扫描 `wx-draw/draw/` 下的所有图片。
2. 同一个目录里，文件名不是自然数的图片，按自然排序改成 1、2、3……
   已经是自然数的文件不改名；如果已有数字，会跳过这些数字。
3. 把图片压缩到 `wx-draw/<分类>/<数字>.png`，和在线图库的取图规则一致：
   https://cdn.jsdmirror.com/gh/ruanxf/food-img@main/wx-draw/object/1.png

设计取舍
--------
- 默认会先给 `draw` 里的源文件改名，再输出压缩图；源文件保留在原目录。
- 输出始终是透明 PNG：白底会被转成 alpha 通道，线条保留为黑色。
- 统一输出 480×640，保持 3:4；用 LANCZOS 缩放，尽量保住线条边缘。
- 已经存在的输出默认拒绝覆盖，防止误覆盖手工维护的图；要覆盖请加 `--force`。

用法
----
    # 只看计划，不改名、不写文件
    python3 normalize_draw.py --dry-run

    # 正式执行：源文件改名，压缩图输出到 wx-draw 根目录
    python3 normalize_draw.py

    # 不改源文件名，只生成压缩图
    python3 normalize_draw.py --no-rename

    # 覆盖已经存在的同名输出
    python3 normalize_draw.py --force

    # 换输出目录
    python3 normalize_draw.py --output ./draw-compressed
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:
    sys.exit("需要 Pillow：pip install Pillow")


SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}

# CDN 只需一套固定尺寸：3:4、480×640、透明底。
OUTPUT_SIZE = (480, 640)
PNG_ALPHA_CUTOFF = 8

DEFAULT_INPUT = "draw"
SCRIPT_DIR = Path(__file__).resolve().parent


@dataclass
class ImageJob:
    """一张图片的改名和输出计划。"""

    src: Path
    number: int
    renamed_src: Path
    dst: Path


def natural_key(value: str) -> list[object]:
    """让 `图 (2).png` 排在 `图 (10).png` 前面，而不是按字典序。"""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", value)
    ]


def parse_natural_number(stem: str) -> int | None:
    """把纯数字文件名解析成正整数；`001` 也按 1 处理，0 不算。"""
    if not stem.isdigit():
        return None
    number = int(stem)
    return number if number > 0 else None


def collect_images(input_dir: Path, output_dir: Path) -> dict[Path, list[Path]]:
    """按所在目录分组收集图片；输出目录在输入目录里面时跳过它。"""
    groups: dict[Path, list[Path]] = {}
    output_is_inside_input = False
    try:
        output_is_inside_input = output_dir.resolve().is_relative_to(input_dir.resolve())
    except ValueError:
        pass

    for path in input_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_EXTS:
            continue
        if output_is_inside_input and path.resolve().is_relative_to(output_dir.resolve()):
            continue
        groups.setdefault(path.parent, []).append(path)

    return groups


def build_jobs(
    input_dir: Path,
    output_dir: Path,
    files: list[Path],
) -> list[ImageJob]:
    """给同一目录里的图片分配自然数编号。"""
    numeric_files: dict[int, Path] = {}
    for path in files:
        number = parse_natural_number(path.stem)
        if number is None:
            continue
        if number in numeric_files:
            raise ValueError(
                f"目录 {path.parent} 里数字文件名重复："
                f"{numeric_files[number].name} 和 {path.name}"
            )
        numeric_files[number] = path

    used_numbers = set(numeric_files)
    next_number = 1
    jobs: list[ImageJob] = []

    for path in sorted(files, key=lambda item: natural_key(item.name)):
        number = parse_natural_number(path.stem)
        if number is None:
            while next_number in used_numbers:
                next_number += 1
            number = next_number
            used_numbers.add(number)
            next_number += 1

        rel_parent = path.parent.relative_to(input_dir)
        dst_dir = output_dir / rel_parent
        renamed_src = path.with_name(f"{number}{path.suffix}")
        dst = dst_dir / f"{number}.png"
        jobs.append(ImageJob(path, number, renamed_src, dst))

    return jobs


def rename_sources(jobs: list[ImageJob], dry_run: bool) -> None:
    """先把非数字源文件改成数字名，再压缩。

    先检查所有目标名，确认不互相覆盖，再正式 rename。
    """
    for job in jobs:
        if job.src == job.renamed_src:
            continue
        if job.renamed_src.exists() and job.renamed_src != job.src:
            raise FileExistsError(f"改名目标已存在：{job.renamed_src}")

    for job in jobs:
        if job.src == job.renamed_src:
            continue
        if dry_run:
            print(f"[计划改名] {job.src} -> {job.renamed_src.name}")
            continue
        if job.renamed_src.exists():
            raise FileExistsError(f"改名目标已存在：{job.renamed_src}")
        job.src.rename(job.renamed_src)
        print(f"[改名] {job.src} -> {job.renamed_src.name}")


def has_alpha(img: Image.Image) -> bool:
    """判断图片是否带透明通道。"""
    if img.mode in ("RGBA", "LA"):
        return True
    return img.mode == "P" and "transparency" in img.info


def to_transparent_ink(img: Image.Image) -> Image.Image:
    """白底黑线转透明 PNG。

    先统一铺到白底，再从亮度反推 alpha：白色全透明，黑色不透明，
    灰阶抗锯齿边缘变成半透明黑边。这样不会把原图的透明区域压成黑块。
    """
    if has_alpha(img):
        rgba = img.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        rgb = Image.alpha_composite(white, rgba).convert("RGB")
    else:
        rgb = img.convert("RGB")

    luminance = rgb.convert("L")
    alpha = luminance.point(
        lambda value: 0 if value >= 250 else 255 - value
    )

    output = Image.new("RGBA", rgb.size, (0, 0, 0, 0))
    output.putalpha(alpha)
    return output


def compress_one(
    job: ImageJob,
    source_path: Path | None = None,
) -> tuple[int, int]:
    """把一张图转成 480×640 透明 PNG，返回 (原大小, 输出大小)。

    source_path 用于 --no-rename：这时压缩的是原始文件，不是改名后的路径。
    """
    src = source_path or job.renamed_src
    dst = job.dst
    dst.parent.mkdir(parents=True, exist_ok=True)

    original_size = src.stat().st_size
    tmp_dst = dst.with_name(dst.name + ".tmp")

    try:
        with Image.open(src) as source:
            image = ImageOps.exif_transpose(source)
            image = to_transparent_ink(image)
            image = image.resize(OUTPUT_SIZE, Image.Resampling.LANCZOS)
            image.putalpha(
                image.getchannel("A").point(
                    lambda value: 0 if value < PNG_ALPHA_CUTOFF else value
                )
            )
            image.save(tmp_dst, "PNG", optimize=True)

        os.replace(tmp_dst, dst)
    except Exception:
        if tmp_dst.exists():
            tmp_dst.unlink()
        raise

    return original_size, dst.stat().st_size


def format_kb(bytes_size: int) -> str:
    return f"{bytes_size / 1024:.1f}KB"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="把 draw 目录的图片改成自然数文件名，并压缩成 CDN 用的透明 PNG。"
    )
    parser.add_argument(
        "--input",
        default=str(SCRIPT_DIR / DEFAULT_INPUT),
        help="输入目录，默认是脚本旁边的 draw",
    )
    parser.add_argument(
        "--output",
        default=str(SCRIPT_DIR),
        help="输出目录，默认是脚本所在的 wx-draw 根目录",
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不修改文件")
    parser.add_argument("--no-rename", action="store_true", help="不改源文件名")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_dir = Path(args.input).expanduser().resolve()
    output_dir = Path(args.output).expanduser().resolve()

    if not input_dir.is_dir():
        sys.exit(f"输入目录不存在：{input_dir}")

    groups = collect_images(input_dir, output_dir)
    if not groups:
        print("没有找到可处理的图片")
        return

    all_jobs: list[ImageJob] = []
    for parent, files in sorted(groups.items(), key=lambda item: natural_key(str(item[0]))):
        all_jobs.extend(build_jobs(input_dir, output_dir, files))

    # 先做一次输出冲突检查，避免跑到一半才发现会覆盖
    if not args.force and not args.dry_run:
        for job in all_jobs:
            if job.dst.exists():
                raise FileExistsError(
                    f"输出已存在：{job.dst}。确认要覆盖请加 --force"
                )

    if not args.no_rename:
        rename_sources(all_jobs, args.dry_run)

    if args.dry_run:
        for job in all_jobs:
            src = job.renamed_src if not args.no_rename else job.src
            print(f"[计划压缩] {src} -> {job.dst}")
        print(f"\n共 {len(all_jobs)} 张图，dry-run 没有写入任何文件")
        return

    total_original = 0
    total_output = 0
    done = 0
    for job in all_jobs:
        if job.dst.exists() and not args.force:
            print(f"[跳过] {job.dst} 已存在")
            continue
        try:
            original_size, output_size = compress_one(
                job,
                job.src if args.no_rename else None,
            )
        except Exception as error:
            print(f"[失败] {job.src}: {error}")
            continue

        total_original += original_size
        total_output += output_size
        done += 1
        ratio = (1 - output_size / original_size) * 100 if original_size else 0
        print(
            f"[压缩] {job.src if args.no_rename else job.renamed_src} -> {job.dst} "
            f"{format_kb(original_size)} -> {format_kb(output_size)} ({ratio:.1f}%)"
        )

    if done:
        total_ratio = (1 - total_output / total_original) * 100 if total_original else 0
        print(
            f"\n共压缩 {done} 张，{format_kb(total_original)} -> "
            f"{format_kb(total_output)}（压缩 {total_ratio:.1f}%）"
        )
    print(f"输出目录：{output_dir}")


if __name__ == "__main__":
    main()
