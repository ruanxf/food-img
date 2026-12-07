#!/usr/bin/env python3
"""检查菜品封面和做法图尺寸。

默认只检查，不改任何图片；只有显式加 `--apply` 才会覆盖。
已有线上图不要跑 `--apply`，只对新生成、尚未上线的图做压缩。

封面：512×512，JPEG quality 80。
做法图：768×1024，JPEG quality 82。
用法：
    python3 scripts/normalize_wx_food_images.py          # 只检查
    python3 scripts/normalize_wx_food_images.py --apply  # 确认要覆盖时才用
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime

from PIL import Image, ImageOps

PROJECT = "/Users/mac/Desktop/my-info/my-pro/love-eat"
FOOD_ROOT = "/Users/mac/Desktop/my-info/my-pro/food-img"
WX_ROOT = os.path.join(FOOD_ROOT, "wx-food")
MINI_ROOT = os.path.join(PROJECT, "miniprogram")
BACKUP_ROOT = os.path.join(FOOD_ROOT, "temp", f"image-backup-{datetime.now():%Y%m%d-%H%M%S}")
APPLY = "--apply" in sys.argv

COVER_SIZE = (512, 512)
COOK_SIZE = (768, 1024)


def load_dishes() -> list[dict]:
    script = (
        "const d=require('./miniprogram/utils/dishes');"
        "console.log(JSON.stringify(d.dishes.map(x=>({"
        "name:x.name,category:x.category,image:x.image||'',cookImage:x.cookImage||'',hasCook:!!x.hasCook"
        "}))))"
    )
    raw = subprocess.check_output(["node", "-e", script], cwd=PROJECT, text=True)
    return json.loads(raw)


def resolve(path: str, bucket: str, category: str, name: str) -> str:
    if path:
        if path.startswith("/assets/"):
            return os.path.join(MINI_ROOT, path.lstrip("/"))
        if path.startswith("/"):
            return os.path.join(MINI_ROOT, path.lstrip("/"))
        return path

    return os.path.join(WX_ROOT, bucket, category, f"{name}.jpg")


def backup(path: str) -> None:
    if not os.path.exists(path):
        return

    if os.path.commonpath([path, WX_ROOT]) == WX_ROOT:
        relative = os.path.relpath(path, FOOD_ROOT)
    elif os.path.commonpath([path, MINI_ROOT]) == MINI_ROOT:
        relative = os.path.join("miniprogram", os.path.relpath(path, MINI_ROOT))
    else:
        relative = os.path.basename(path)

    target = os.path.join(BACKUP_ROOT, relative)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if not os.path.exists(target):
        shutil.copy2(path, target)


def normalize(path: str, size: tuple[int, int], quality: int) -> str:
    if not os.path.exists(path):
        return "missing"

    try:
        with Image.open(path) as source:
            image = source.convert("RGB")
            if image.size == size:
                return "ok"
            if not APPLY:
                return "would-fix"
            image = ImageOps.fit(image, size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            backup(path)
            image.save(path, "JPEG", quality=quality, optimize=True, progressive=True)
        return "fixed"
    except Exception as error:  # noqa: BLE001 - 批处理里保留单张失败，不中断其余图片
        return f"error: {error}"


def main() -> int:
    dishes = load_dishes()
    stats = {"cover": {"ok": 0, "would-fix": 0, "fixed": 0, "missing": 0, "error": 0},
             "cook": {"ok": 0, "would-fix": 0, "fixed": 0, "missing": 0, "error": 0}}

    for dish in dishes:
        name = dish["name"]
        category = dish["category"]
        cover = resolve(dish.get("image", ""), "food", category, name)
        result = normalize(cover, COVER_SIZE, 80)
        key = result if result in ("ok", "would-fix", "fixed", "missing") else "error"
        stats["cover"][key] += 1
        if result.startswith("error"):
            print(f"[cover] {category}/{name}: {result}")

        if dish.get("hasCook"):
            cook = resolve(dish.get("cookImage", ""), "food-cook", category, name)
            result = normalize(cook, COOK_SIZE, 82)
            key = result if result in ("ok", "would-fix", "fixed", "missing") else "error"
            stats["cook"][key] += 1
            if result.startswith("error"):
                print(f"[cook] {category}/{name}: {result}")

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    if APPLY:
        print(f"备份目录：{BACKUP_ROOT}")
    else:
        print("当前为只读检查，没有修改任何图片。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
