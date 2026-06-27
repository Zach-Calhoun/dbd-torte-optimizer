# TorteOptimizer

Python automation for Dead by Daylight bloodweb routing that:

1. Buys the event cake manually on checkpoint levels.
2. Uses autobuy to skip from checkpoint to checkpoint.

Configured checkpoint list (default):

`3, 5, 10, 12, 15, 20, 25, 28, 30, 35, 40, 42, 45, 50`

## Important

- This is for educational purposes only
- Use at your own risk. Game automation can violate game terms/policies.
- This script is template/image based; it will not work until templates are captured for your exact setup.
- Keep DBD window stable (same resolution, UI scale, language).

## Setup

1. Create a virtual environment (optional but recommended).
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Copy config:

```bash
copy config.example.json config.json
```

4. Prepare template images in `templates/` (see [templates/README.md](templates/README.md)).

## Capturing Template Source Screenshots

You can capture raw full-screen images (then crop manually):

```bash
python capture_templates.py
```

Raw files are saved in `templates/raw/`.

## Run

```bash
python bot.py --config config.json --template-root .
```

When the script starts, it waits 5 seconds so you can focus the game window.
After start-level detection, it prompts: "How many levels to buy this run?" and stops when that amount is reached.

Optional non-interactive controls:

```bash
python bot.py --config config.json --template-root . --levels 10
python bot.py --config config.json --template-root . --cakes 5
```

- `--levels N`: stop after buying `N` levels.
- `--cakes N`: stop after buying `N` detected cakes.
- When level cap is reached (50), the bot OCR-detects the rollover level and continues (for example, 50 -> 1 -> autobuy toward checkpoint 3).

## Config Notes

- `start_level`: set to your **current bloodweb level** before starting.
- `max_level`: usually `50`.
- `auto_detect_start_level`: when `true`, reads current bloodweb level from upper-left UI before loop starts.
- `start_level_region`: screen region for the upper-left bloodweb level badge.
- `level_ocr_min_confidence`: OCR confidence floor for accepting level reads.
- If OCR cannot identify the current level, the bot aborts immediately.
- `cake_search_timeout_seconds`: longer timeout for cake-only matching.
- `cake_confidence_floor`: lowest confidence the cake matcher will try before giving up.
- `debug_on_find_failure`: save `debug_find_<template>.png` when a required template is not found.
- `autobuy_increment_click_delay_seconds`: delay between each `+` increment click in autobuy panel.
- `post_autobuy_level_detect_timeout_seconds`: OCR timeout used to verify actual level after autobuy.
- If post-autobuy OCR detects no level increase, the bot retries autobuy toward the same target instead of failing immediately.
- `click_hold_seconds`: how long each click is held down before release.
- `mouse_move_duration_seconds`: how slowly the cursor moves to click targets.
- `hover_park_position`: safe screen position where the cursor is parked before image matching to avoid hover-state UI changes.
- `missing_cake_policy`:
  - `skip`: continue even if cake is not detected on a checkpoint.
  - `stop`: abort immediately if cake is missing.
- `regions`: optional search region per template for speed/reliability. Keep `null` first, then tune later.
- `purchase_button` template is optional; omit it if clicking the cake node already buys automatically.
- `confirm_results` template is used to dismiss the post-autobuy tally screen (`OK`).

## Practical Calibration

- Start with one checkpoint interval only (example: level 3 to 5).
- Watch every click during first runs.
- If a button is misdetected, recapture that template tighter.
- If the bot is too strict, lower `confidence` by small steps (`0.88` -> `0.86` -> `0.84`).
- If start-level OCR misses the value, adjust `start_level_region` tighter around the top-left level number.
- No external OCR installer is required; OCR is handled directly by Python dependencies.

## Safety Stop

PyAutoGUI fail-safe is enabled: quickly move mouse to top-left corner to abort.
