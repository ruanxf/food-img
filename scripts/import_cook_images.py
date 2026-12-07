#!/usr/bin/env python3
"""把批量生成的做法图导入 wx-food/food-cook。

用法:
    python3 scripts/import_cook_images.py /path/to/recipe-cards

源文件名约定:
    01-烤五花肉.png
    19-辣子鸡.png

规则:
    - 菜名取自第一个 "-" 后面的部分。
    - 优先查 dishes.json；新菜再查 love-eat/miniprogram/utils/dishes.js 的分类。
    - 默认只导入新图；目标已存在就跳过，不覆盖已有线上图。
    - 只有用户明确要求替换时，才加 `--replace`。
    - 输出统一 768x1024 JPG，quality 82，去元数据。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
WX = ROOT / "wx-food"
DISHES = WX / "dishes.json"
WIDTH, HEIGHT = 768, 1024
QUALITY = 82
EXTS = {".png", ".jpg", ".jpeg", ".webp"}
REPLACE = "--replace" in sys.argv


def dish_name(path: Path) -> str:
    stem = path.stem
    return stem.split("-", 1)[1].strip() if "-" in stem else stem.strip()


def current_dishes_by_name() -> dict[str, dict]:
    """读取小程序当前菜品数据，给 dishes.json 没收录的新菜兜底。"""
    project = ROOT.parent / "love-eat"
    script = (
        "const d=require('./miniprogram/utils/dishes');"
        "console.log(JSON.stringify(d.dishes.map(x=>({"
        "name:x.name,category:x.category,cookImage:x.cookImage||''"
        "}))))"
    )
    try:
        raw = subprocess.check_output(["node", "-e", script], cwd=project, text=True)
        rows = json.loads(raw)
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError):
        return {}

    return {row["name"]: row for row in rows}


def main() -> int:
    positional = [arg for arg in sys.argv[1:] if not arg.startswith("--")]
    if len(positional) != 1:
        print("用法: python3 scripts/import_cook_images.py /path/to/recipe-cards [--replace]")
        return 2

    src_dir = Path(positional[0]).expanduser().resolve()
    if not src_dir.is_dir():
        print(f"目录不存在: {src_dir}")
        return 2

    data = json.loads(DISHES.read_text(encoding="utf-8"))
    by_name = {d["name"]: d for d in data.get("dishes", []) if d.get("cook")}
    current = current_dishes_by_name()

    sources = sorted(
        [p for p in src_dir.iterdir() if p.is_file() and p.suffix.lower() in EXTS],
        key=lambda p: p.name,
    )
    if not sources:
        print(f"没有找到图片: {src_dir}")
        return 1

    backup_root = ROOT / "temp" / f"food-cook-backup-{datetime.now():%Y%m%d-%H%M%S}"

    ok = 0
    skipped = []
    total_before = 0
    total_after = 0

    for src in sources:
        name = dish_name(src)
        dish = by_name.get(name)
        if not dish:
            current_dish = current.get(name)
            if current_dish and not current_dish.get("cookImage"):
                dish = {
                    "name": name,
                    "cook": f"food-cook/{current_dish['category']}/{name}.jpg"
                }
        if not dish:
            skipped.append(f"{src.name}（dishes.json 没有「{name}」；dishes.js 也没有可导入的分类）")
            continue

        target = WX / dish["cook"]
        target.parent.mkdir(parents=True, exist_ok=True)

        if target.exists() and not REPLACE:
            skipped.append(f"{src.name}（目标已存在，默认不替换；要替换加 --replace）")
            continue

        if target.exists():
            backup = backup_root / Path(dish["cook"])
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup)
            total_before += target.stat().st_size

        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", im.size, "white")
                bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
            im = ImageOps.fit(im, (WIDTH, HEIGHT), method=Image.LANCZOS, centering=(0.5, 0.5))
            im.save(target, "JPEG", quality=QUALITY, optimize=True, progressive=True)

        total_after += target.stat().st_size
        ok += 1
        print(f"{src.name} -> {dish['cook']} ({target.stat().st_size / 1024:.0f}KB)")

    print(f"\n导入 {ok} 张，跳过 {len(skipped)} 张。")
    if skipped:
        print("跳过：")
        for item in skipped:
            print(f"  - {item}")
    if total_before:
        print(f"旧图 {total_before / 1024 / 1024:.1f}MB -> 新图 {total_after / 1024 / 1024:.1f}MB")
    if ok and backup_root.exists():
        print(f"旧图备份: {backup_root}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
