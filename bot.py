from __future__ import annotations

import argparse
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

import cv2
import numpy as np
import pyautogui

try:
    import easyocr
except ImportError:  # pragma: no cover - runtime dependency guard
    easyocr = None


pyautogui.PAUSE = 0.12
pyautogui.FAILSAFE = True


@dataclass
class Region:
    left: int
    top: int
    width: int
    height: int

    def to_tuple(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.width, self.height)


@dataclass
class RuntimeConfig:
    checkpoints: list[int]
    start_level: int
    max_level: int
    auto_detect_start_level: bool
    start_level_region: Optional[Region]
    level_detect_timeout_seconds: float
    level_ocr_min_confidence: float
    confidence: float
    search_timeout_seconds: float
    screen_settle_seconds: float
    after_click_delay_seconds: float
    missing_cake_policy: str
    regions: dict[str, Optional[Region]]
    templates: dict[str, str]


class BloodwebBot:
    def __init__(self, config: RuntimeConfig, template_root: Path) -> None:
        self.config = config
        self.template_root = template_root
        self.level = config.start_level
        self._ocr_reader = None

    def run(self) -> None:
        print("=== DBD Anniversary Cake Optimizer ===")
        print("Switch to the DBD window now. Starting in 5 seconds...")
        print("Move mouse to top-left corner at any time to trigger PyAutoGUI fail-safe.")
        time.sleep(5)
        time.sleep(self.config.screen_settle_seconds)

        if self.config.auto_detect_start_level:
            detected_level = self.detect_current_level()
            if detected_level is None:
                raise RuntimeError(
                    "Could not auto-detect current bloodweb level. "
                    "Adjust start_level_region / OCR settings."
                )
            else:
                self.level = detected_level
                print(f"[INFO] Auto-detected starting bloodweb level: {self.level}")

        while self.level <= self.config.max_level:
            print(f"\n[INFO] Current level: {self.level}")

            if self.level in self.config.checkpoints:
                self.buy_checkpoint_cake()
                self.level += 1
                if self.level > self.config.max_level:
                    break

            next_checkpoint = self.next_checkpoint(self.level)
            if next_checkpoint is None:
                print("[INFO] No more checkpoints ahead in configured range. Stopping.")
                break

            levels_to_autobuy = next_checkpoint - self.level
            if levels_to_autobuy <= 0:
                continue

            self.autobuy_levels(levels_to_autobuy)
            self.level += levels_to_autobuy

        print("\n[DONE] Loop finished.")

    def detect_current_level(self) -> Optional[int]:
        if easyocr is None:
            raise RuntimeError("easyocr package is not installed; start-level OCR unavailable.")

        region = self.config.start_level_region
        if region is None:
            raise RuntimeError(
                "auto_detect_start_level is enabled but start_level_region is not configured."
            )

        end_at = time.time() + self.config.level_detect_timeout_seconds
        region_tuple = region.to_tuple()
        reader = self.get_ocr_reader()

        while time.time() < end_at:
            screenshot = pyautogui.screenshot(region=region_tuple)
            bgr = cv2.cvtColor(np.array(screenshot), cv2.COLOR_RGB2BGR)
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

            processed_variants = []

            upscaled = cv2.resize(gray, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
            processed_variants.append(upscaled)

            _, thr = cv2.threshold(upscaled, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            processed_variants.append(thr)
            processed_variants.append(255 - thr)

            blurred = cv2.GaussianBlur(upscaled, (3, 3), 0)
            adaptive = cv2.adaptiveThreshold(
                blurred,
                255,
                cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY,
                31,
                2,
            )
            processed_variants.append(adaptive)
            processed_variants.append(255 - adaptive)

            for image in processed_variants:
                text_results = reader.readtext(
                    image,
                    detail=1,
                    paragraph=False,
                    allowlist="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ",
                )
                digit_results = reader.readtext(
                    image,
                    detail=1,
                    paragraph=False,
                    allowlist="0123456789",
                )

                line_level = self.extract_level_from_text_results(text_results)
                if line_level is not None:
                    return line_level

                level_anchor = None
                for result in text_results:
                    if len(result) != 3:
                        continue

                    bbox, text, conf = result
                    confidence = float(conf)
                    normalized = str(text).strip().upper()
                    if confidence < max(0.15, self.config.level_ocr_min_confidence * 0.5):
                        continue
                    if "BLOODWEB" in normalized or "LEVEL" in normalized:
                        x_right = float(max(point[0] for point in bbox))
                        y_center = float(sum(point[1] for point in bbox) / max(1, len(bbox)))
                        height = float(max(point[1] for point in bbox) - min(point[1] for point in bbox))
                        if level_anchor is None or x_right > level_anchor[0]:
                            level_anchor = (x_right, y_center, max(height, 1.0))

                candidates: list[tuple[float, float, int, float]] = []
                for result in digit_results:
                    if len(result) != 3:
                        continue

                    bbox, text, conf = result
                    confidence = float(conf)
                    if confidence < self.config.level_ocr_min_confidence:
                        continue

                    digit_groups = re.findall(r"\d+", str(text))
                    if not digit_groups:
                        continue

                    for digits in digit_groups:
                        value = int(digits)
                        if 1 <= value <= self.config.max_level:
                            x_center = float(sum(point[0] for point in bbox) / max(1, len(bbox)))
                            y_center = float(sum(point[1] for point in bbox) / max(1, len(bbox)))
                            candidates.append((x_center, y_center, value, confidence))

                if level_anchor is not None and candidates:
                    anchor_x, anchor_y, anchor_h = level_anchor
                    anchored_candidates = [
                        item
                        for item in candidates
                        if item[0] > anchor_x and abs(item[1] - anchor_y) <= max(anchor_h * 2.2, 42.0)
                    ]
                    if anchored_candidates:
                        anchored_candidates.sort(key=lambda item: (item[0], item[3]))
                        return anchored_candidates[0][2]

                if candidates:
                    image_center_x = image.shape[1] / 2.0
                    candidates.sort(
                        key=lambda item: (item[3], -abs(item[0] - image_center_x)),
                        reverse=True,
                    )
                    return candidates[0][2]

            time.sleep(0.2)

        return None

    def extract_level_from_text_results(self, text_results: list) -> Optional[int]:
        ordered_parts: list[tuple[float, str]] = []

        for result in text_results:
            if len(result) != 3:
                continue

            bbox, text, conf = result
            confidence = float(conf)
            if confidence < max(0.10, self.config.level_ocr_min_confidence * 0.5):
                continue

            normalized_text = str(text).strip().upper()
            if not normalized_text:
                continue

            x_left = float(min(point[0] for point in bbox))
            ordered_parts.append((x_left, normalized_text))

        if not ordered_parts:
            return None

        ordered_parts.sort(key=lambda item: item[0])
        full_text = " ".join(text for _, text in ordered_parts)
        compact_text = re.sub(r"\s+", " ", full_text).strip()

        patterns = (
            r"BLOODWEB\s*LEVEL\s*(\d{1,2})",
            r"LEVEL\s*(\d{1,2})",
            r"BLOODWEB\s*(\d{1,2})",
            r"(\d{1,2})$",
        )

        for pattern in patterns:
            match = re.search(pattern, compact_text)
            if not match:
                continue

            value = int(match.group(1))
            if 1 <= value <= self.config.max_level:
                return value

        return None

    def get_ocr_reader(self):
        if self._ocr_reader is None:
            self._ocr_reader = easyocr.Reader(["en"], gpu=False, verbose=False)
        return self._ocr_reader

    def buy_checkpoint_cake(self) -> None:
        print(f"[ACTION] Searching for cake at checkpoint level {self.level}...")
        cake = self.find_on_screen("cake", timeout=self.config.search_timeout_seconds)

        if cake is None:
            message = "[WARN] Cake template not found on this checkpoint."
            if self.config.missing_cake_policy == "stop":
                raise RuntimeError(f"{message} Stopping due to missing_cake_policy=stop.")
            print(f"{message} Continuing because missing_cake_policy=skip.")
            return

        self.click(cake)
        print("[OK] Clicked cake node.")

        purchase = self.find_on_screen(
            "purchase_button",
            timeout=1.2,
            raise_on_missing=False,
            allow_missing_template=True,
        )
        if purchase is not None:
            self.click(purchase)
            print("[OK] Clicked purchase/confirm button.")

        time.sleep(self.config.screen_settle_seconds)

        bloodweb_ready = self.find_on_screen(
            "bloodweb_anchor", timeout=self.config.search_timeout_seconds, raise_on_missing=False
        )
        if bloodweb_ready is None:
            print("[WARN] Bloodweb anchor not re-detected after purchase; continuing anyway.")

    def autobuy_levels(self, levels_to_autobuy: int) -> None:
        print(f"[ACTION] Autobuying {levels_to_autobuy} levels...")
        auto_buy_button = self.find_on_screen("autobuy_button", timeout=self.config.search_timeout_seconds)
        if auto_buy_button is None:
            raise RuntimeError("Could not find autobuy button.")

        self.click(auto_buy_button)

        increase_button = self.find_on_screen("autobuy_increase", timeout=self.config.search_timeout_seconds)
        if increase_button is None:
            raise RuntimeError("Could not find autobuy '+'/'>>' button.")

        for _ in range(max(0, levels_to_autobuy - 1)):
            self.click(increase_button, post_delay=0.04)

        confirm = self.find_on_screen("autobuy_confirm", timeout=self.config.search_timeout_seconds)
        if confirm is None:
            raise RuntimeError("Could not find autobuy confirm button.")

        self.click(confirm)
        print("[OK] Autobuy confirmed.")

        time.sleep(self.config.screen_settle_seconds)

        results_confirm = self.find_on_screen(
            "confirm_results",
            timeout=max(6.0, self.config.search_timeout_seconds),
            raise_on_missing=False,
            allow_missing_template=True,
        )
        if results_confirm is not None:
            self.click(results_confirm)
            print("[OK] Clicked results confirmation.")
            time.sleep(self.config.screen_settle_seconds)

        bloodweb_ready = self.find_on_screen(
            "bloodweb_anchor", timeout=max(8.0, self.config.search_timeout_seconds), raise_on_missing=False
        )
        if bloodweb_ready is None:
            print("[WARN] Bloodweb anchor not found after autobuy timeout. Continuing with expected level state.")

    def next_checkpoint(self, current_level: int) -> Optional[int]:
        for checkpoint in self.config.checkpoints:
            if checkpoint >= current_level:
                return checkpoint
        return None

    def click(self, point: tuple[int, int], post_delay: Optional[float] = None) -> None:
        pyautogui.moveTo(point[0], point[1], duration=0.08)
        pyautogui.click()
        time.sleep(post_delay if post_delay is not None else self.config.after_click_delay_seconds)

    def find_on_screen(
        self,
        key: str,
        timeout: float,
        raise_on_missing: bool = True,
        allow_missing_template: bool = False,
    ) -> Optional[tuple[int, int]]:
        template_value = self.config.templates.get(key)
        if template_value is None:
            if allow_missing_template:
                return None
            raise KeyError(f"Template key '{key}' is missing from config.")

        path = self.template_root / template_value
        if not path.exists():
            if allow_missing_template:
                return None
            raise FileNotFoundError(f"Template '{key}' was not found at: {path}")

        end_at = time.time() + timeout
        region = self.config.regions.get(key)
        region_tuple = region.to_tuple() if region else None

        while time.time() < end_at:
            try:
                hit = pyautogui.locateCenterOnScreen(
                    str(path),
                    confidence=self.config.confidence,
                    grayscale=True,
                    region=region_tuple,
                )
            except pyautogui.ImageNotFoundException:
                hit = None
            if hit is not None:
                return (hit.x, hit.y)
            time.sleep(0.08)

        if raise_on_missing:
            raise RuntimeError(f"Timed out finding template '{key}' in {timeout:.1f}s")
        return None


def load_config(path: Path) -> RuntimeConfig:
    raw = json.loads(path.read_text(encoding="utf-8"))

    checkpoints = sorted(set(int(value) for value in raw["checkpoints"]))
    start_level = int(raw["start_level"])
    max_level = int(raw["max_level"])

    regions_raw: dict[str, Optional[dict[str, int]]] = raw.get("regions", {})
    regions: dict[str, Optional[Region]] = {}
    for key, value in regions_raw.items():
        if value is None:
            regions[key] = None
        else:
            regions[key] = Region(
                left=int(value["left"]),
                top=int(value["top"]),
                width=int(value["width"]),
                height=int(value["height"]),
            )

    start_level_region_raw = raw.get("start_level_region")
    start_level_region = None
    if start_level_region_raw is not None:
        start_level_region = Region(
            left=int(start_level_region_raw["left"]),
            top=int(start_level_region_raw["top"]),
            width=int(start_level_region_raw["width"]),
            height=int(start_level_region_raw["height"]),
        )

    return RuntimeConfig(
        checkpoints=checkpoints,
        start_level=start_level,
        max_level=max_level,
        auto_detect_start_level=bool(raw.get("auto_detect_start_level", True)),
        start_level_region=start_level_region,
        level_detect_timeout_seconds=float(raw.get("level_detect_timeout_seconds", 4.0)),
        level_ocr_min_confidence=float(raw.get("level_ocr_min_confidence", 0.35)),
        confidence=float(raw.get("confidence", 0.88)),
        search_timeout_seconds=float(raw.get("search_timeout_seconds", 5.0)),
        screen_settle_seconds=float(raw.get("screen_settle_seconds", 0.35)),
        after_click_delay_seconds=float(raw.get("after_click_delay_seconds", 0.18)),
        missing_cake_policy=str(raw.get("missing_cake_policy", "skip")).lower(),
        regions=regions,
        templates={key: str(value) for key, value in raw["templates"].items()},
    )


def validate_config(config: RuntimeConfig) -> None:
    required_templates: Sequence[str] = (
        "cake",
        "bloodweb_anchor",
        "autobuy_button",
        "autobuy_increase",
        "autobuy_confirm",
    )

    missing = [key for key in required_templates if key not in config.templates]
    if missing:
        raise ValueError(f"Config missing templates: {', '.join(missing)}")

    if config.start_level < 1:
        raise ValueError("start_level must be >= 1")
    if config.max_level < config.start_level:
        raise ValueError("max_level must be >= start_level")
    if config.missing_cake_policy not in {"skip", "stop"}:
        raise ValueError("missing_cake_policy must be 'skip' or 'stop'")
    if config.level_detect_timeout_seconds <= 0:
        raise ValueError("level_detect_timeout_seconds must be > 0")
    if not (0 <= config.level_ocr_min_confidence <= 1):
        raise ValueError("level_ocr_min_confidence must be between 0 and 1")
    if config.auto_detect_start_level and config.start_level_region is None:
        raise ValueError(
            "auto_detect_start_level=true requires start_level_region"
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Automate checkpoint cake buys + autobuy skips on DBD bloodweb."
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help="Path to JSON config file (default: config.json)",
    )
    parser.add_argument(
        "--template-root",
        default=".",
        help="Base folder for template file paths in config (default: current folder)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config_path = Path(args.config).resolve()
    template_root = Path(args.template_root).resolve()

    if not config_path.exists():
        raise FileNotFoundError(
            f"Config not found: {config_path}\n"
            "Copy config.example.json to config.json and adjust it for your resolution/UI."
        )

    config = load_config(config_path)
    validate_config(config)

    bot = BloodwebBot(config=config, template_root=template_root)
    bot.run()


if __name__ == "__main__":
    main()
