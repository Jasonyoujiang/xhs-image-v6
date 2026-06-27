---
name: xhs-image-v6
description: Use when turning a local food, drink, cooking, craft, or tutorial video into a Xiaohongshu image-note package that needs subtitles, spoken transcript, lively Chinese copy, keyframes, cover folder, 美食展示 folder, step folders, exact prompt markdown files, and final generated cover/step images saved in 成品.
---

# XHS Image V6

## Principle

Run the workflow strictly in sequence. Finish and verify the current stage before starting the next stage. All outputs belong in the source video folder, not a separate scratch folder.

Use the helper for deterministic file work:

```bash
XHS_IMAGE_V6="${CODEX_HOME:-$HOME/.codex}/skills/xhs-image-v6/scripts/xhs_image_v6.py"
python3 "$XHS_IMAGE_V6" --help
```

Use the built-in `image_gen` channel for final image generation. If the user says `image2`, `image2模型`, or `内置图片生成通道`, treat that as the built-in image generation path.

## Required Outputs

- `字幕.md`
- `视频文字稿.md`
- `视频文案.md`
- `关键帧/`
- `封面/封面提示词.md` plus one or more cover reference images
- `美食展示/展示1.jpg`, `美食展示/展示2.jpg`, `美食展示/展示3.jpg`
- `步骤1/步骤提示词.md`, `步骤2/步骤提示词.md`, ... with reference images
- `成品/封面图.png`, `成品/步骤1.png`, `成品/步骤2.png`, ...

## 1. Extract Subtitles

1. Identify the target local video. If multiple videos are present and no target is obvious, ask the user.
2. Inspect embedded subtitles with `ffprobe`.
3. If embedded subtitles exist, extract them first.
4. If no embedded subtitles exist, inspect sampled frames for hard subtitles, recipe cards, ingredient cards, measurement cards, and explanatory captions. Use OCR or visual inspection as needed.
5. Save all subtitle and recipe-card information into `字幕.md`.

Gate: `字幕.md` exists, and recipe cards or explanatory captions are included when present.

## 2. Transcribe Speech

Extract the audio and create `视频文字稿.md`.

Rules:

- Use available local Whisper/API tooling when possible.
- If there is no clear continuous narration, state that clearly in `视频文字稿.md`.
- Do not invent ingredients, timing, quantities, or steps from low-confidence audio.

Gate: `视频文字稿.md` exists and clearly contains either the speech transcript or a no-clear-narration note.

## 3. Write Xiaohongshu Copy

Create `视频文案.md` with exactly:

- `## 标题`
- `## 教程文案`
- `## 话题`

Rules:

- The title should reference the video filename.
- The tutorial copy is for a future image-text tutorial, not a video analysis.
- Use at least 3 explicit steps, such as `第一步，...`, `第二步，...`.
- `教程文案` must be at least 300 Chinese characters.
- Topics should be about 8 Xiaohongshu-style hashtags.
- Do not use `视频中`, `可能`, `某种`, or similar uncertain/video-analysis wording.
- Steps must match `字幕.md`, `视频文字稿.md`, and visible actions.

Gate: `视频文案.md` exists, the step count is known, and later `步骤N` folders must match that count exactly.

## 4. Extract Keyframes

Create candidate frames:

```bash
python3 "$XHS_IMAGE_V6" candidates --video "<video>" --interval 0.5 --width 180
```

Create `关键帧抽取计划.tsv` with enough rows to cover every text expression in `视频文案.md`. More frames are better than missing a step. Include non-process frames for cover and food display.

Example:

```tsv
01	00:00.500	非制作_成品预览	成品展示，覆盖标题和成品质感
02	00:07.000	非制作_配方信息卡	配方信息卡，覆盖材料信息
03	00:10.500	步骤1_苹果切片	覆盖第一步动作
```

Extract:

```bash
python3 "$XHS_IMAGE_V6" extract --video "<video>" --plan "关键帧抽取计划.tsv" --output-dir "关键帧"
```

Also create or update `关键帧/文案覆盖说明.md` to explain how frames cover the copy.

Gate:

- `关键帧/` contains enough numbered JPGs to cover all copy claims.
- `00_关键帧总览.jpg` and `关键帧说明.md` exist.
- Title, ingredient/recipe cards, finished food visuals, and every step have visual support.

## 5. Stage Cover, Showcase, And Step Images

Create `图片分组计划.tsv` from files in `关键帧/`.

Group values:

- `cover` for cover references.
- `showcase`, `showcase1`, `showcase2`, `showcase3`, or `展示1`-`展示3` for the 3 food display images.
- Numeric step numbers such as `1`, `2`, `3` for `步骤1/`, `步骤2/`, `步骤3/`.

Example:

```tsv
cover	01_非制作_成品预览.jpg	封面
showcase1	04_非制作_成品特写.jpg	成品特写
showcase2	05_非制作_掰开展示.jpg	层次展示
showcase3	06_非制作_摆盘展示.jpg	摆盘展示
1	10_步骤1_苹果切片.jpg	苹果切片
1	11_步骤1_苹果煮软.jpg	苹果煮软
2	16_步骤2_铺手抓饼.jpg	铺底
```

Run:

```bash
python3 "$XHS_IMAGE_V6" stage-images --keyframes-dir "关键帧" --plan "图片分组计划.tsv" --replace
```

Rules:

- `封面/` gets one or more strong cover reference images.
- `美食展示/` gets exactly 3 non-process images named `展示1.jpg`, `展示2.jpg`, `展示3.jpg`.
- A selected cover source image cannot be reused as a showcase image.
- Create exactly one folder for each tutorial step: `步骤1`, `步骤2`, ...
- Each step folder contains no more than 6 images by default.
- Step images must fully show that step's process; do not use one token image just to satisfy folder shape.

Gate: cover references, 3 showcase images, and every `步骤N/` reference set exist before prompt writing.

## 6. Write Prompt Markdown

Run:

```bash
python3 "$XHS_IMAGE_V6" write-prompts --copy "视频文案.md"
```

This creates `封面/封面提示词.md` and every `步骤N/步骤提示词.md`.

`封面/封面提示词.md` content is fixed exactly to the v6 cover prompt generated by the helper. Do not append title, hashtags, or extra instructions.

Each `步骤N/步骤提示词.md` starts with this fixed text:

```text
根据参考图生成一张图文教程，要求高清2k，宽高比为3:4，ins 奶油风，暖调自然光，文字使用日系软萌圆体，细体/常规粗细，奶白色/浅咖色，字体柔和圆润，清晰无锯齿，与暖调画面适配。每段文字的位置和文字大小根据情况调整，表现出层次错落感。如果参考图中有影响展示效果的水印、字幕等内容，去掉原图中影响展示效果的水印、字幕等内容。图中文案参考以下：
```

Then include only the matching step paragraph from `视频文案.md`. Do not include other steps, intro text, topics, or notes. If the user loosely says the step folder has `封面提示词.md`, use `步骤提示词.md` for step folders unless they explicitly asks to rename it.

Gate: every prompt file exists and contains only its corresponding prompt content.

## 7. Generate Final Images

Create `成品/` first.

Generate images strictly one by one:

1. `封面` using one or more images in `封面/` and the exact text from `封面/封面提示词.md`.
2. `步骤1` using images in `步骤1/` and the exact text from `步骤1/步骤提示词.md`.
3. Continue with `步骤2`, `步骤3`, ...

For each job:

```bash
python3 "$XHS_IMAGE_V6" scan-jobs
```

Then inspect the reference image(s), read the prompt markdown, call `image_gen` with the prompt text exactly as written, and immediately copy the newest generated image into `成品/`:

```bash
python3 "$XHS_IMAGE_V6" copy-latest --dest "成品/封面图.png" --replace
python3 "$XHS_IMAGE_V6" copy-latest --dest "成品/步骤1.png" --replace
```

Do not move to the next generation job until the current image is saved in `成品/`.

If an output is not exactly 3:4, report its dimensions. Do not crop or resize generated images unless the user explicitly asks for that tradeoff.

Gate: `成品/封面图.png` and every `成品/步骤N.png` exist.

## 8. Final Verification

Run:

```bash
python3 "$XHS_IMAGE_V6" verify
```

If verification fails, return to the failed stage and fix it before reporting completion. Final reply should briefly list the saved folder paths, counts, and any dimension warnings.
