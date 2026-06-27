from __future__ import annotations

import json
import time
from pathlib import Path

import cv2
import numpy as np
import pyautogui


def main() -> None:
    config_path = Path("config.json")
    if not config_path.exists():
        raise FileNotFoundError("config.json not found")

    config = json.loads(config_path.read_text(encoding="utf-8"))
    region = config.get("start_level_region")
    if not region:
        raise ValueError("start_level_region missing from config.json")

    left = int(region["left"])
    top = int(region["top"])
    width = int(region["width"])
    height = int(region["height"])

    print("Switch to DBD window now. Capturing level OCR region in 3 seconds...")
    time.sleep(3)

    image = pyautogui.screenshot(region=(left, top, width, height))
    out_path = Path("debug_level_region.png")
    image.save(out_path)

    bgr = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    upscaled = cv2.resize(gray, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
    _, thr = cv2.threshold(upscaled, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    cv2.imwrite("debug_level_region_upscaled.png", upscaled)
    cv2.imwrite("debug_level_region_threshold.png", thr)
    cv2.imwrite("debug_level_region_threshold_invert.png", 255 - thr)

    print(f"Saved cropped region to {out_path.resolve()}")
    print("Saved OCR debug variants: debug_level_region_upscaled.png, debug_level_region_threshold.png, debug_level_region_threshold_invert.png")
    print(f"Region: left={left}, top={top}, width={width}, height={height}")


if __name__ == "__main__":
    main()
