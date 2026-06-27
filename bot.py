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
    cake_search_timeout_seconds: float
    cake_confidence_floor: float
    debug_on_find_failure: bool
    search_timeout_seconds: float
    screen_settle_seconds: float
    after_click_delay_seconds: float
    autobuy_increment_click_delay_seconds: float
    post_autobuy_level_detect_timeout_seconds: float
    click_hold_seconds: float
    mouse_move_duration_seconds: float
    hover_park_position: tuple[int, int]
    missing_cake_policy: str
    regions: dict[str, Optional[Region]]
    templates: dict[str, str]


class BloodwebBot:
    def __init__(self, config: RuntimeConfig, template_root: Path) -> None:
        self.config = config
        self.template_root = template_root
        self.level = config.start_level
        self._ocr_reader = None

    def run(self, levels_to_buy: Optional[int] = None, cakes_to_buy: Optional[int] = None) -> None:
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

        session_end_level = self.resolve_session_end_level(levels_to_buy=levels_to_buy, cakes_to_buy=cakes_to_buy)
        print(f"[INFO] Session target end level: {session_end_level}")
        if cakes_to_buy is not None:
            print(f"[INFO] Session target cakes: {cakes_to_buy}")

        cakes_bought = 0

        while (
            self.level < session_end_level
            and self.level <= self.config.max_level
            and (cakes_to_buy is None or cakes_bought < cakes_to_buy)
        ):
            print(f"\n[INFO] Current level: {self.level}")

            if self.level in self.config.checkpoints:
                level_before_cake = self.level
                purchased_cake = self.buy_checkpoint_cake()
                if purchased_cake:
                    cakes_bought += 1
                    if cakes_to_buy is not None and cakes_bought >= cakes_to_buy:
                        print(f"[INFO] Cake target reached ({cakes_bought}/{cakes_to_buy}).")
                        break
                synced_level = self.detect_current_level(
                    timeout_seconds=self.config.post_autobuy_level_detect_timeout_seconds,
                )
                if synced_level is None:
                    raise RuntimeError("Could not OCR-detect current level after cake purchase.")
                if synced_level != level_before_cake:
                    print(f"[INFO] Post-cake OCR detected level change: {level_before_cake} -> {synced_level}")
                self.level = synced_level

                if self.level >= session_end_level:
                    break

            next_checkpoint = self.next_checkpoint(self.level)
            if next_checkpoint is None:
                levels_to_autobuy = session_end_level - self.level
            else:
                levels_to_autobuy = min(next_checkpoint, session_end_level) - self.level

            if levels_to_autobuy <= 0:
                continue

            expected_level = self.level + levels_to_autobuy
            detected_level = None
            max_autobuy_retries = 3
            for attempt in range(1, max_autobuy_retries + 1):
                detected_level = self.autobuy_levels(levels_to_autobuy)
                if detected_level is not None and detected_level > self.level:
                    break

                if attempt < max_autobuy_retries:
                    print(
                        f"[WARN] Level did not increase after autobuy attempt {attempt}/{max_autobuy_retries}. "
                        "Retrying autobuy to target level..."
                    )

            if detected_level is None or detected_level <= self.level:
                raise RuntimeError(
                    "Autobuy retries completed but level still did not increase. "
                    "Increase increment click delay or OCR timeout."
                )

            if detected_level != expected_level:
                print(
                    f"[WARN] Autobuy requested +{levels_to_autobuy} (expected level {expected_level}) "
                    f"but OCR detected level {detected_level}. Using OCR value."
                )
            self.level = detected_level

        print(f"\n[DONE] Loop finished at level {self.level}. Cakes bought: {cakes_bought}.")

    def resolve_session_end_level(self, levels_to_buy: Optional[int], cakes_to_buy: Optional[int]) -> int:
        max_levels_can_buy = (self.config.max_level + 1) - self.level
        if max_levels_can_buy <= 0:
            raise RuntimeError(
                f"Current level {self.level} is already above configured max_level={self.config.max_level}."
            )

        if levels_to_buy is not None:
            if levels_to_buy < 1:
                raise ValueError("--levels must be at least 1")
            if levels_to_buy > max_levels_can_buy:
                raise ValueError(
                    f"--levels {levels_to_buy} exceeds available levels before max_level ({max_levels_can_buy})."
                )
            return self.level + levels_to_buy

        if cakes_to_buy is not None:
            return self.config.max_level + 1

        while True:
            raw = input(f"How many levels to buy this run? (1-{max_levels_can_buy}): ").strip()
            try:
                requested_levels = int(raw)
            except ValueError:
                print("[WARN] Enter a whole number.")
                continue

            if requested_levels < 1:
                print("[WARN] Levels to buy must be at least 1.")
                continue

            if requested_levels > max_levels_can_buy:
                print(
                    f"[WARN] Requested {requested_levels} but only {max_levels_can_buy} can be bought before max_level."
                )
                continue

            return self.level + requested_levels

    def detect_current_level(
        self,
        timeout_seconds: Optional[float] = None,
        min_level: Optional[int] = None,
    ) -> Optional[int]:
        if easyocr is None:
            raise RuntimeError("easyocr package is not installed; start-level OCR unavailable.")

        region = self.config.start_level_region
        if region is None:
            raise RuntimeError(
                "auto_detect_start_level is enabled but start_level_region is not configured."
            )

        detect_timeout = self.config.level_detect_timeout_seconds if timeout_seconds is None else timeout_seconds
        end_at = time.time() + detect_timeout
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
                if line_level is not None and (min_level is None or line_level >= min_level):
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
                        value = anchored_candidates[0][2]
                        if min_level is None or value >= min_level:
                            return value

                if candidates:
                    image_center_x = image.shape[1] / 2.0
                    candidates.sort(
                        key=lambda item: (item[3], -abs(item[0] - image_center_x)),
                        reverse=True,
                    )
                    value = candidates[0][2]
                    if min_level is None or value >= min_level:
                        return value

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

    def buy_checkpoint_cake(self) -> bool:
        print(f"[ACTION] Searching for cake at checkpoint level {self.level}...")
        cake = self.find_on_screen_with_fallback(
            "cake",
            timeout=self.config.cake_search_timeout_seconds,
            confidence_floor=self.config.cake_confidence_floor,
        )

        if cake is None:
            message = "[WARN] Cake template not found on this checkpoint."
            if self.config.missing_cake_policy == "stop":
                raise RuntimeError(f"{message} Stopping due to missing_cake_policy=stop.")
            print(f"{message} Continuing because missing_cake_policy=skip.")
            return False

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
        return True

    def find_on_screen_with_fallback(
        self,
        key: str,
        timeout: float,
        confidence_floor: float,
    ) -> Optional[tuple[int, int]]:
        base = self.config.confidence
        floors = max(0.0, min(base, confidence_floor))
        confidence_values: list[float] = []
        value = base
        while value >= floors:
            confidence_values.append(round(value, 3))
            value -= 0.04

        if confidence_values[-1] != round(floors, 3):
            confidence_values.append(round(floors, 3))

        per_try_timeout = max(0.5, timeout / max(1, len(confidence_values) * 2))

        for confidence in confidence_values:
            for grayscale in (True, False):
                hit = self.find_on_screen(
                    key,
                    timeout=per_try_timeout,
                    raise_on_missing=False,
                    confidence_override=confidence,
                    grayscale_override=grayscale,
                )
                if hit is not None:
                    print(f"[INFO] Matched '{key}' at confidence={confidence:.2f}, grayscale={grayscale}.")
                    return hit

        return None

    def autobuy_levels(self, levels_to_autobuy: int) -> Optional[int]:
        print(f"[ACTION] Autobuying {levels_to_autobuy} levels...")
        auto_buy_button = self.find_on_screen("autobuy_button", timeout=self.config.search_timeout_seconds)
        if auto_buy_button is None:
            raise RuntimeError("Could not find autobuy button.")

        self.click(auto_buy_button)

        increase_button = self.find_on_screen("autobuy_increase", timeout=self.config.search_timeout_seconds)
        if increase_button is None:
            raise RuntimeError("Could not find autobuy '+'/'>>' button.")

        for _ in range(max(0, levels_to_autobuy - 1)):
            self.click(increase_button, post_delay=self.config.autobuy_increment_click_delay_seconds)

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

        detected_level = None
        max_ocr_retries = 4
        for attempt in range(1, max_ocr_retries + 1):
            detected_level = self.detect_current_level(
                timeout_seconds=self.config.post_autobuy_level_detect_timeout_seconds,
                min_level=self.level + 1,
            )
            if detected_level is not None:
                break

            if attempt < max_ocr_retries:
                print(
                    f"[WARN] Post-autobuy OCR did not detect level > {self.level} "
                    f"(attempt {attempt}/{max_ocr_retries}). Retrying..."
                )
                time.sleep(max(0.6, self.config.screen_settle_seconds))

        if detected_level is None:
            print(
                "[WARN] Could not OCR-detect a progressed level after autobuy; "
                "will retry autobuy from loop controller."
            )
            return None

        print(f"[INFO] Post-autobuy OCR detected level: {detected_level}")
        return detected_level

    def next_checkpoint(self, current_level: int) -> Optional[int]:
        for checkpoint in self.config.checkpoints:
            if checkpoint > current_level:
                return checkpoint
        return None

    def click(self, point: tuple[int, int], post_delay: Optional[float] = None) -> None:
        pyautogui.moveTo(point[0], point[1], duration=self.config.mouse_move_duration_seconds)
        pyautogui.mouseDown()
        time.sleep(self.config.click_hold_seconds)
        pyautogui.mouseUp()
        time.sleep(post_delay if post_delay is not None else self.config.after_click_delay_seconds)
        self.park_mouse()

    def park_mouse(self) -> None:
        park_x, park_y = self.config.hover_park_position
        pyautogui.moveTo(park_x, park_y, duration=min(0.08, self.config.mouse_move_duration_seconds))

    def find_on_screen(
        self,
        key: str,
        timeout: float,
        raise_on_missing: bool = True,
        allow_missing_template: bool = False,
        confidence_override: Optional[float] = None,
        grayscale_override: Optional[bool] = None,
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
        confidence = self.config.confidence if confidence_override is None else confidence_override
        grayscale = True if grayscale_override is None else grayscale_override

        self.park_mouse()

        while time.time() < end_at:
            try:
                hit = pyautogui.locateCenterOnScreen(
                    str(path),
                    confidence=confidence,
                    grayscale=grayscale,
                    region=region_tuple,
                )
            except pyautogui.ImageNotFoundException:
                hit = None
            if hit is not None:
                return (hit.x, hit.y)
            time.sleep(0.08)

        if raise_on_missing:
            if self.config.debug_on_find_failure:
                debug_shot = pyautogui.screenshot(region=region_tuple) if region_tuple else pyautogui.screenshot()
                debug_path = self.template_root / f"debug_find_{key}.png"
                debug_shot.save(debug_path)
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
        cake_search_timeout_seconds=float(raw.get("cake_search_timeout_seconds", 8.0)),
        cake_confidence_floor=float(raw.get("cake_confidence_floor", 0.72)),
        debug_on_find_failure=bool(raw.get("debug_on_find_failure", True)),
        search_timeout_seconds=float(raw.get("search_timeout_seconds", 5.0)),
        screen_settle_seconds=float(raw.get("screen_settle_seconds", 0.35)),
        after_click_delay_seconds=float(raw.get("after_click_delay_seconds", 0.18)),
        autobuy_increment_click_delay_seconds=float(raw.get("autobuy_increment_click_delay_seconds", 0.14)),
        post_autobuy_level_detect_timeout_seconds=float(raw.get("post_autobuy_level_detect_timeout_seconds", 8.0)),
        click_hold_seconds=float(raw.get("click_hold_seconds", 0.25)),
        mouse_move_duration_seconds=float(raw.get("mouse_move_duration_seconds", 0.16)),
        hover_park_position=(
            int(raw.get("hover_park_position", {}).get("x", 20)),
            int(raw.get("hover_park_position", {}).get("y", 200)),
        ),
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
    if not (0 <= config.cake_confidence_floor <= 1):
        raise ValueError("cake_confidence_floor must be between 0 and 1")
    if config.cake_search_timeout_seconds <= 0:
        raise ValueError("cake_search_timeout_seconds must be > 0")
    if config.autobuy_increment_click_delay_seconds < 0:
        raise ValueError("autobuy_increment_click_delay_seconds must be >= 0")
    if config.post_autobuy_level_detect_timeout_seconds <= 0:
        raise ValueError("post_autobuy_level_detect_timeout_seconds must be > 0")
    if config.click_hold_seconds <= 0:
        raise ValueError("click_hold_seconds must be > 0")
    if config.mouse_move_duration_seconds < 0:
        raise ValueError("mouse_move_duration_seconds must be >= 0")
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
    parser.add_argument(
        "--levels",
        type=int,
        default=None,
        help="How many levels to buy this run. If omitted, bot prompts interactively unless --cakes is provided.",
    )
    parser.add_argument(
        "--cakes",
        type=int,
        default=None,
        help="How many cakes to buy this run (stops when reached).",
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

    if args.levels is not None and args.levels < 1:
        raise ValueError("--levels must be at least 1")
    if args.cakes is not None and args.cakes < 1:
        raise ValueError("--cakes must be at least 1")

    bot = BloodwebBot(config=config, template_root=template_root)
    bot.run(levels_to_buy=args.levels, cakes_to_buy=args.cakes)


if __name__ == "__main__":
    main()
