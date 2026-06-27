# TorteOptimizer

Python automation for Dead by Daylight bloodweb routing that:

1. Buys the event cake manually on checkpoint levels.
2. Uses autobuy to skip from checkpoint to checkpoint.

Configured checkpoint list (default):

`3, 5, 10, 12, 15, 20, 25, 28, 30, 35, 40, 42, 45, 50`

## Important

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

## Config Notes

- `start_level`: set to your **current bloodweb level** before starting.
- `max_level`: usually `50`.
- `auto_detect_start_level`: when `true`, reads current bloodweb level from upper-left UI before loop starts.
- `start_level_region`: screen region for the upper-left bloodweb level badge.
- `level_ocr_min_confidence`: OCR confidence floor for accepting level reads.
- If OCR cannot identify the current level, the bot aborts immediately.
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
