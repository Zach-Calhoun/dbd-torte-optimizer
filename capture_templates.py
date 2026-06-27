from __future__ import annotations

import argparse
import time
from pathlib import Path

import pyautogui


TEMPLATE_NAMES = [
    "cake",
    "purchase_button",
    "bloodweb_anchor",
    "autobuy_button",
    "autobuy_increase",
    "autobuy_confirm",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture full-screen screenshots for template cropping."
    )
    parser.add_argument(
        "--out-dir",
        default="templates/raw",
        help="Folder for raw screenshots (default: templates/raw)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=4.0,
        help="Seconds before each screenshot (default: 4.0)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print("Capture helper running.")
    print("For each step, position the DBD UI so the target is visible.")
    print("The script saves full screenshots; crop them manually into templates/*.png.")

    for name in TEMPLATE_NAMES:
        print(f"\nPrepare UI for template: {name}")
        print(f"Capturing in {args.delay:.1f}s...")
        time.sleep(args.delay)
        image = pyautogui.screenshot()
        output_path = out_dir / f"{name}.png"
        image.save(output_path)
        print(f"Saved: {output_path}")

    print("\nDone. Crop each raw image to a tight, unique UI snippet.")


if __name__ == "__main__":
    main()
