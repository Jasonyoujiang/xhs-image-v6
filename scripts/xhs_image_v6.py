#!/usr/bin/env python3
"""Deterministic helpers for the xhs-image-v6 workflow."""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageStat


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic"}

COVER_PROMPT_OPENING = (
    "根据参考图生成一张小红书封面，要求高清2k，宽高比为3:4，ins 奶油风，暖调自然光，"
    "去掉原图中影响展示效果的水印、字幕等内容。请仔细观察图片内容，为画面中的所有元素加上白色手绘风格的注释与轮廓线。"
    "【绘制风格】 使用白色细线手绘，单线完成，略带粗糙与不均匀感沿物体外轮廓描边。"
    "线条可以有些微抖动，搭配箭头、虚线、弧线引导视线，整体像随手写下的笔记，兼具轻松感与设计感。"
    "呈现日系生活调性，低饱和度，柔光，轻微胶片感，画面保有\"呼吸感\"，不要堆满元素。 "
    "【文字风格】 中文手写风，自然且不工整。短句表达，像日记里的随口记录。语气轻松、带情绪、有点可爱。"
    "字体颜色为纯白色，字号小巧，手写在画面边缘。不要使用大标题。 "
    "【内容规划】 饮料：写口感＋温度＋情绪（如\"清爽 / 微甜 / 很治愈\"） "
    "食物：写口感＋满足感（如\"酥脆 / 软糯 / 好吃到停不下来\"） "
    "环境：写氛围（如\"放松 / 温暖 / 有烟火气\"） 整体：一句话总结，简单但有共鸣。 "
    "【装饰元素】 少量添加：蒸汽、闪光、星星、爱心、小表情点缀即可，保留画面留白。 "
    "原则：像不经意画上去的，而非过度设计。 "
    "【画面控制】 注释分散排布，不遮挡主体。 保持呼吸感，不要过于密集。 "
    "整体风格：Instagram 故事感 + 杂志手写笔记风 "
    "【最终效果】 时髦、干净、轻松，像随手记录生活的一张 Instagram Story 风格高级日常图。"
)

STEP_PROMPT_OPENING = (
    "根据参考图生成一张图文教程，要求高清2k，宽高比为3:4，ins 奶油风，暖调自然光，"
    "文字使用日系软萌圆体，细体/常规粗细，奶白色/浅咖色，字体柔和圆润，清晰无锯齿，"
    "与暖调画面适配。每段文字的位置和文字大小根据情况调整，表现出层次错落感。"
    "如果参考图中有影响展示效果的水印、字幕等内容，去掉原图中影响展示效果的水印、字幕等内容。"
    "图中文案参考以下："
)

def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def capture(cmd: list[str]) -> str:
    return subprocess.check_output(cmd, text=True).strip()


def sanitize_name(value: str) -> str:
    value = value.strip().replace("/", "_").replace("\\", "_").replace(":", "_")
    value = re.sub(r"\s+", "", value)
    return value or "未命名"


def natural_key(path: Path) -> list[object]:
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", path.name)]


def ffprobe_duration(video: Path) -> float:
    raw = capture(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(video)])
    return float(json.loads(raw)["format"]["duration"])


def ffprobe_summary(video: Path) -> str:
    return capture(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration,size,bit_rate:stream=index,codec_type,width,height,avg_frame_rate,duration",
            "-of",
            "json",
            str(video),
        ]
    )


@dataclass
class FrameRow:
    index: str
    timestamp: str
    label: str
    description: str

    @property
    def filename(self) -> str:
        return f"{int(self.index):02d}_{sanitize_name(self.label)}.jpg"


def read_tsv(path: Path, min_cols: int) -> list[list[str]]:
    rows: list[list[str]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < min_cols:
            raise SystemExit(f"{path}:{line_no}: expected at least {min_cols} tab-separated columns")
        rows.append(parts)
    return rows


def read_frame_plan(path: Path) -> list[FrameRow]:
    rows = [FrameRow(*parts[:4]) for parts in read_tsv(path, 4)]
    if len(rows) < 15:
        raise SystemExit("frame plan must contain at least 15 rows")
    return rows


def cmd_candidates(args: argparse.Namespace) -> None:
    video = Path(args.video).expanduser().resolve()
    if not video.exists():
        raise SystemExit(f"video not found: {video}")
    name = sanitize_name(video.stem)
    out_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else Path.cwd() / f"_候选帧_{name}"
    out_dir.mkdir(parents=True, exist_ok=True)

    duration = ffprobe_duration(video)
    interval = float(args.interval)
    count = int(math.floor(duration / interval)) + 1
    for i in range(count):
        ts = min(i * interval, max(0.0, duration - 0.05))
        ts_text = f"{ts:.3f}"
        target = out_dir / f"candidate_{i:03d}.jpg"
        run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(video),
                "-ss",
                ts_text,
                "-frames:v",
                "1",
                "-vf",
                f"scale={args.width}:-1,drawtext=text='{ts_text}':x=8:y=8:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6",
                "-q:v",
                "4",
                str(target),
            ]
        )

    cols = int(args.cols)
    rows = max(1, math.ceil(count / cols))
    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-pattern_type",
            "glob",
            "-framerate",
            "1",
            "-i",
            str(out_dir / "candidate_*.jpg"),
            "-vf",
            f"tile={cols}x{rows}",
            "-frames:v",
            "1",
            str(out_dir / "contact_sheet.jpg"),
        ]
    )
    (out_dir / "video_info.json").write_text(ffprobe_summary(video), encoding="utf-8")
    print(out_dir)


def cmd_extract(args: argparse.Namespace) -> None:
    video = Path(args.video).expanduser().resolve()
    rows = read_frame_plan(Path(args.plan).expanduser().resolve())
    if not video.exists():
        raise SystemExit(f"video not found: {video}")
    name = sanitize_name(args.name) if args.name else sanitize_name(video.stem)
    out_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else Path.cwd() / "关键帧"
    out_dir.mkdir(parents=True, exist_ok=True)

    for row in rows:
        run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(video),
                "-ss",
                row.timestamp,
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(out_dir / row.filename),
            ]
        )

    cols = 5
    tile_rows = max(1, math.ceil(len(rows) / cols))
    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-pattern_type",
            "glob",
            "-framerate",
            "1",
            "-i",
            str(out_dir / "[0-9][0-9]_*.jpg"),
            "-vf",
            f"scale=180:-1,drawtext=text='%{{eif\\:n+1\\:d}}':x=8:y=8:fontsize=24:fontcolor=white:box=1:boxcolor=black@0.6,tile={cols}x{tile_rows}",
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(out_dir / "00_关键帧总览.jpg"),
        ]
    )

    lines = [
        f"# {name}关键帧说明",
        "",
        f"源视频：`{video.name}`",
        "",
        f"说明：已导出 {len(rows)} 张关键帧。`00_关键帧总览.jpg` 是核对用总览图，不计入关键帧数量。",
        "",
        "| 帧号 | 时间点 | 文件 | 画面内容 |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(f"| {int(row.index):02d} | {row.timestamp} | `{row.filename}` | {row.description} |")
    (out_dir / "关键帧说明.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(out_dir)


def unique_destination(folder: Path, filename: str, replace: bool = False) -> Path:
    dest = folder / filename
    if replace or not dest.exists():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    i = 2
    while (folder / f"{stem}-v{i}{suffix}").exists():
        i += 1
    return folder / f"{stem}-v{i}{suffix}"


def cmd_stage_images(args: argparse.Namespace) -> None:
    keyframes = Path(args.keyframes_dir).expanduser().resolve()
    if not keyframes.is_dir():
        raise SystemExit(f"keyframes dir not found: {keyframes}")
    rows = read_tsv(Path(args.plan).expanduser().resolve(), 3)
    root = Path(args.workspace).expanduser().resolve()

    plan_cover_count = 0
    plan_showcase_sources: list[str] = []
    plan_cover_sources: set[str] = set()
    plan_step_seen: set[int] = set()
    for group, source_name, label in rows:
        source = keyframes / source_name
        if not source.exists():
            raise SystemExit(f"source image not found: {source}")
        if group == "cover":
            plan_cover_count += 1
            plan_cover_sources.add(source_name)
        elif group in {"showcase", "food", "display", "美食展示"} or re.fullmatch(r"(?:showcase|display|展示)\d+", group):
            plan_showcase_sources.append(source_name)
        else:
            try:
                step_num = int(group)
            except ValueError as exc:
                raise SystemExit("selection plan group must be 'cover', 'showcase'/'展示N', or a numeric step") from exc
            plan_step_seen.add(step_num)

    if plan_cover_count < 1:
        raise SystemExit("selection plan must include at least one cover row")
    if len(plan_showcase_sources) != 3:
        raise SystemExit("selection plan must include exactly 3 showcase rows")
    if plan_cover_sources.intersection(plan_showcase_sources):
        raise SystemExit("cover source image cannot be reused as a showcase image")
    if not plan_step_seen:
        raise SystemExit("selection plan must include step rows")

    showcase_index = 0
    for group, source_name, label in rows:
        source = keyframes / source_name
        safe_label = sanitize_name(label)
        if group == "cover":
            folder = root / "封面"
            folder.mkdir(parents=True, exist_ok=True)
            dest = unique_destination(folder, f"封面_{safe_label}.jpg", args.replace)
        elif group in {"showcase", "food", "display", "美食展示"} or re.fullmatch(r"(?:showcase|display|展示)\d+", group):
            folder = root / "美食展示"
            folder.mkdir(parents=True, exist_ok=True)
            match = re.search(r"(\d+)$", group)
            if match:
                showcase_index = int(match.group(1))
            else:
                showcase_index += 1
            dest = folder / f"展示{showcase_index}.jpg"
            if dest.exists() and not args.replace:
                raise SystemExit(f"showcase destination already exists; pass --replace to overwrite: {dest}")
        else:
            try:
                step_num = int(group)
            except ValueError as exc:
                raise SystemExit("selection plan group must be 'cover', 'showcase'/'展示N', or a numeric step") from exc
            folder = root / f"步骤{step_num}"
            folder.mkdir(parents=True, exist_ok=True)
            count = len(list(folder.glob("*.jpg"))) + 1
            dest = unique_destination(folder, f"{count:02d}_{safe_label}.jpg", args.replace)
        shutil.copy2(source, dest)
        print(dest)


def extract_markdown_sections(path: Path) -> tuple[str, list[str]]:
    text = path.read_text(encoding="utf-8")
    title_match = re.search(r"^#{1,2}\s*标题\s*\n+(.*?)\n+#{1,2}\s*(?:教程文案|过程文案)", text, re.S | re.M)
    body_match = re.search(r"^#{1,2}\s*(?:教程文案|过程文案)\s*\n+(.*?)\n+#{1,2}\s*话题", text, re.S | re.M)
    if not title_match or not body_match:
        raise SystemExit("copy markdown must contain #/## 标题, #/## 过程文案 or 教程文案, and #/## 话题 sections")
    title = title_match.group(1).strip()
    body = body_match.group(1).strip()
    step_matches = list(re.finditer(r"第\s*([0-9一二三四五六七八九十]+)\s*步[，、：:]", body))
    if not step_matches:
        raise SystemExit("copy markdown must contain explicit 第N步 sections")

    steps: list[str] = []
    for idx, match in enumerate(step_matches):
        start = match.start()
        end = step_matches[idx + 1].start() if idx + 1 < len(step_matches) else len(body)
        steps.append(body[start:end].strip())
    return title, steps


def cmd_write_prompts(args: argparse.Namespace) -> None:
    copy_path = Path(args.copy).expanduser().resolve()
    root = Path(args.workspace).expanduser().resolve()
    _, steps = extract_markdown_sections(copy_path)

    cover = root / "封面"
    cover.mkdir(parents=True, exist_ok=True)
    (cover / "封面提示词.md").write_text(f"{COVER_PROMPT_OPENING}\n", encoding="utf-8")
    print(cover / "封面提示词.md")

    for index, step_text in enumerate(steps, 1):
        folder = root / f"步骤{index}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "步骤提示词.md").write_text(f"{STEP_PROMPT_OPENING}\n\n{step_text}\n", encoding="utf-8")
        print(folder / "步骤提示词.md")


def reference_images(folder: Path, output_names: set[str] | None = None) -> list[Path]:
    output_names = output_names or set()
    images: list[Path] = []
    for path in sorted(folder.iterdir(), key=natural_key):
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        if path.name in output_names:
            continue
        images.append(path)
    return images


def generation_jobs(root: Path) -> list[dict[str, object]]:
    jobs: list[dict[str, object]] = []
    cover = root / "封面"
    if cover.is_dir():
        prompt = cover / "封面提示词.md"
        jobs.append(
            {
                "name": "封面图",
                "folder": str(cover),
                "prompt": str(prompt),
                "prompt_exists": prompt.is_file(),
                "reference_images": [str(p) for p in reference_images(cover)],
                "dest": str(root / "成品" / "封面图.png"),
            }
        )
    for folder in sorted([p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"步骤\d+", p.name)], key=natural_key):
        prompt = folder / "步骤提示词.md"
        jobs.append(
            {
                "name": folder.name,
                "folder": str(folder),
                "prompt": str(prompt),
                "prompt_exists": prompt.is_file(),
                "reference_images": [str(p) for p in reference_images(folder)],
                "dest": str(root / "成品" / f"{folder.name}.png"),
            }
        )
    return jobs


def cmd_scan_jobs(args: argparse.Namespace) -> None:
    root = Path(args.workspace).expanduser().resolve()
    jobs = generation_jobs(root)
    if args.json:
        print(json.dumps(jobs, ensure_ascii=False, indent=2))
        return
    if not jobs:
        print("No cover or step folders found.")
        return
    for job in jobs:
        refs = job["reference_images"]
        status = "valid" if job["prompt_exists"] and refs else "incomplete"
        print(f"## {job['name']} ({status})")
        print(f"- folder: {job['folder']}")
        print(f"- prompt: {job['prompt']} ({'found' if job['prompt_exists'] else 'missing'})")
        print(f"- dest: {job['dest']}")
        if refs:
            print("- reference images:")
            for ref in refs:
                print(f"  - {ref}")
        else:
            print("- reference images: none")
        print()


def latest_generated_image() -> Path:
    roots = [Path.home() / ".codex" / "generated_images"]
    files: list[Path] = []
    for root in roots:
        if root.is_dir():
            files.extend([p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}])
    if not files:
        raise SystemExit("no generated images found under ~/.codex/generated_images")
    return max(files, key=lambda p: p.stat().st_mtime)


def cmd_copy_latest(args: argparse.Namespace) -> None:
    source = latest_generated_image()
    dest = Path(args.dest).expanduser().resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    final_dest = dest if args.replace else unique_destination(dest.parent, dest.name, replace=False)
    shutil.copy2(source, final_dest)
    print(final_dest)


def sips_dimension(path: Path, key: str) -> int:
    raw = capture(["sips", "-g", key, str(path)])
    match = re.search(rf"{key}:\s*(\d+)", raw)
    if not match:
        raise SystemExit(f"could not read {key} for {path}")
    return int(match.group(1))


def resize_3x4_2k(path: Path) -> None:
    width = sips_dimension(path, "pixelWidth")
    height = sips_dimension(path, "pixelHeight")
    with tempfile.NamedTemporaryFile(suffix=path.suffix, delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        if width * 4 == height * 3:
            shutil.copy2(path, tmp_path)
        elif width * 4 < height * 3:
            crop_height = width * 4 // 3
            run(["sips", "-c", str(crop_height), str(width), str(path), "--out", str(tmp_path)])
        else:
            crop_width = height * 3 // 4
            run(["sips", "-c", str(height), str(crop_width), str(path), "--out", str(tmp_path)])
        run(["sips", "-z", "2048", "1536", str(tmp_path), "--out", str(path)])
    finally:
        tmp_path.unlink(missing_ok=True)


def image_dimensions(path: Path) -> tuple[int, int]:
    return sips_dimension(path, "pixelWidth"), sips_dimension(path, "pixelHeight")


def is_3x4(path: Path) -> bool:
    width, height = image_dimensions(path)
    return width * 4 == height * 3


def cmd_resize_products(args: argparse.Namespace) -> None:
    root = Path(args.workspace).expanduser().resolve()
    if not args.force:
        raise SystemExit(
            "resize-products crops/resizes generated images and may cut off text. "
            "Pass --force only when the user explicitly accepts that tradeoff."
        )
    products = sorted((root / "成品").glob("*.png"), key=natural_key)
    if args.only:
        wanted = {name if name.endswith(".png") else f"{name}.png" for name in args.only}
        products = [p for p in products if p.name in wanted]
    if not products:
        raise SystemExit("no product PNG files found under 成品")
    for product in products:
        resize_3x4_2k(product)
        print(product)


def channel_stats(image: Image.Image) -> tuple[list[float], list[float]]:
    stat = ImageStat.Stat(image.convert("RGB"))
    means = [float(v) for v in stat.mean]
    stddev = [max(float(v), 1.0) for v in stat.stddev]
    return means, stddev


def color_match_image(source: Image.Image, reference: Image.Image, strength: float) -> Image.Image:
    src = source.convert("RGB")
    ref = reference.convert("RGB").resize(src.size)
    src_means, src_stddev = channel_stats(src)
    ref_means, ref_stddev = channel_stats(ref)
    pixels = src.load()
    for y in range(src.height):
        for x in range(src.width):
            original = pixels[x, y]
            adjusted = []
            for channel, value in enumerate(original):
                matched = (value - src_means[channel]) * (ref_stddev[channel] / src_stddev[channel]) + ref_means[channel]
                blended = value * (1.0 - strength) + matched * strength
                adjusted.append(max(0, min(255, int(round(blended)))))
            pixels[x, y] = tuple(adjusted)
    return src


def cmd_color_match_products(args: argparse.Namespace) -> None:
    root = Path(args.workspace).expanduser().resolve()
    reference = Path(args.reference).expanduser().resolve() if args.reference else root / "封面" / "封面.jpg"
    if not reference.exists():
        raise SystemExit(f"reference image not found: {reference}")
    products_dir = root / "成品"
    if not products_dir.is_dir():
        raise SystemExit("missing 成品 folder")
    strength = float(args.strength)
    if not 0.0 <= strength <= 1.0:
        raise SystemExit("--strength must be between 0 and 1")
    products = sorted(products_dir.glob("*.png"), key=natural_key)
    if args.only:
        wanted = {name if name.endswith(".png") else f"{name}.png" for name in args.only}
        products = [p for p in products if p.name in wanted]
    if not products:
        raise SystemExit("no product PNG files found under 成品")
    backup_dir = products_dir / "颜色校正前备份"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ref_image = Image.open(reference).convert("RGB")
    for product in products:
        backup = backup_dir / product.name
        if not backup.exists():
            shutil.copy2(product, backup)
        matched = color_match_image(Image.open(product), ref_image, strength)
        matched.save(product)
        print(product)


def cmd_verify(args: argparse.Namespace) -> None:
    root = Path(args.workspace).expanduser().resolve()
    errors: list[str] = []
    warnings: list[str] = []

    subtitle_file = root / "字幕.md"
    transcript_file = root / "视频文字稿.md"
    if not subtitle_file.exists():
        errors.append("missing 字幕.md")
    if not transcript_file.exists():
        errors.append("missing 视频文字稿.md")

    copy_file = root / "视频文案.md"
    if not copy_file.exists():
        errors.append("missing 视频文案.md")
        copy_files: list[Path] = []
        steps: list[str] = []
    else:
        copy_files = [copy_file]
        try:
            _, steps = extract_markdown_sections(copy_file)
            if len(steps) < 3:
                errors.append("tutorial copy has fewer than 3 steps")
        except SystemExit as exc:
            errors.append(str(exc))
            steps = []

    keyframes = root / "关键帧"
    if not keyframes.is_dir():
        errors.append("missing 关键帧 folder")
    else:
        frames = [p for p in keyframes.glob("[0-9][0-9]_*.jpg") if not p.name.startswith("00_")]
        if len(frames) < 15:
            errors.append(f"keyframes fewer than 15: {len(frames)}")
        if not (keyframes / "00_关键帧总览.jpg").exists():
            errors.append("missing 00_关键帧总览.jpg")
        if not (keyframes / "关键帧说明.md").exists():
            errors.append("missing 关键帧说明.md")

    showcase = root / "美食展示"
    if not showcase.is_dir():
        errors.append("missing 美食展示 folder")
    else:
        for index in range(1, 4):
            if not (showcase / f"展示{index}.jpg").exists():
                errors.append(f"missing 美食展示/展示{index}.jpg")

    jobs = generation_jobs(root)
    if not jobs:
        errors.append("missing 封面 or 步骤 folders")
    expected_jobs = 1 + len(steps)
    if steps and len(jobs) != expected_jobs:
        errors.append(f"generation jobs mismatch: expected {expected_jobs}, got {len(jobs)}")
    for job in jobs:
        if not job["prompt_exists"]:
            errors.append(f"missing prompt: {job['prompt']}")
        if not job["reference_images"]:
            errors.append(f"missing reference images: {job['folder']}")
        dest = Path(str(job["dest"]))
        cover_2k = dest.parent / "封面图_2k.png" if dest.name == "封面图.png" else None
        if not dest.exists() and not (cover_2k and cover_2k.exists()):
            errors.append(f"missing generated product: {job['dest']}")
        else:
            product = dest if dest.exists() else cover_2k
            try:
                width, height = image_dimensions(product)
                if width * 4 != height * 3:
                    warnings.append(f"generated product is not 3:4: {product} ({width}x{height})")
            except (subprocess.CalledProcessError, SystemExit) as exc:
                errors.append(f"could not read generated product dimensions: {product} ({exc})")

    print(f"字幕文件: {1 if subtitle_file.exists() else 0}")
    print(f"文字稿文件: {1 if transcript_file.exists() else 0}")
    print(f"文案文件: {len(copy_files)}")
    print(f"生成任务: {len(jobs)}")
    print(f"成品图片: {len(list((root / '成品').glob('*.png'))) if (root / '成品').is_dir() else 0}")
    if warnings:
        for warning in warnings:
            print(f"WARNING: {warning}", file=sys.stderr)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
    print("OK")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    candidates = sub.add_parser("candidates", help="create timestamped candidate frames and a contact sheet")
    candidates.add_argument("--video", required=True)
    candidates.add_argument("--output-dir")
    candidates.add_argument("--interval", default="0.5")
    candidates.add_argument("--width", default="180")
    candidates.add_argument("--cols", default="6")
    candidates.set_defaults(func=cmd_candidates)

    extract = sub.add_parser("extract", help="extract keyframes from a TSV frame plan")
    extract.add_argument("--video", required=True)
    extract.add_argument("--plan", required=True)
    extract.add_argument("--name")
    extract.add_argument("--output-dir")
    extract.set_defaults(func=cmd_extract)

    stage = sub.add_parser("stage-images", help="copy keyframes into 封面, 美食展示, and 步骤N folders from a TSV plan")
    stage.add_argument("--keyframes-dir", required=True)
    stage.add_argument("--plan", required=True)
    stage.add_argument("--workspace", default=".")
    stage.add_argument("--replace", action="store_true")
    stage.set_defaults(func=cmd_stage_images)

    write_prompts = sub.add_parser("write-prompts", help="create cover and step prompt markdown files from copy")
    write_prompts.add_argument("--copy", required=True)
    write_prompts.add_argument("--workspace", default=".")
    write_prompts.set_defaults(func=cmd_write_prompts)

    scan = sub.add_parser("scan-jobs", help="list cover and step image-generation jobs")
    scan.add_argument("--workspace", default=".")
    scan.add_argument("--json", action="store_true")
    scan.set_defaults(func=cmd_scan_jobs)

    copy_latest = sub.add_parser("copy-latest", help="copy newest built-in generated image into a destination path")
    copy_latest.add_argument("--dest", required=True)
    copy_latest.add_argument("--replace", action="store_true")
    copy_latest.set_defaults(func=cmd_copy_latest)

    resize_products = sub.add_parser("resize-products", help="crop to 3:4 and resize product PNGs to 1536x2048; requires --force")
    resize_products.add_argument("--workspace", default=".")
    resize_products.add_argument("--only", nargs="*")
    resize_products.add_argument("--force", action="store_true", help="actually crop/resize products; may cut off generated text")
    resize_products.set_defaults(func=cmd_resize_products)

    color_match = sub.add_parser("color-match-products", help="match 成品 PNG colors to a reference image")
    color_match.add_argument("--workspace", default=".")
    color_match.add_argument("--reference")
    color_match.add_argument("--strength", default="0.65")
    color_match.add_argument("--only", nargs="*")
    color_match.set_defaults(func=cmd_color_match_products)

    verify = sub.add_parser("verify", help="verify the xhs-image-v6 workspace")
    verify.add_argument("--workspace", default=".")
    verify.set_defaults(func=cmd_verify)

    args = parser.parse_args()
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
