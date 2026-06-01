"""
Staff detection using color histogram analysis on detected person crops.

Strategy: retail staff typically wear uniform colours (solid, low-variance).
We sample the centre region of a detected person's bounding box and compare
against a known uniform palette. High uniform-colour match + repeated
zone-traversal patterns → flagged as staff.
"""
from typing import Optional

import numpy as np


# Typical retail uniform colours (HSV ranges for Purplle store staff)
# These are approximate and can be calibrated from labelled clips
STAFF_UNIFORM_RANGES = [
    # Purple/magenta (common Purplle brand colour)
    {"hue_center": 140, "hue_width": 20, "sat_min": 40, "val_min": 40},
    # Black/dark grey
    {"hue_center": 0, "hue_width": 180, "sat_min": 0, "val_min": 0, "val_max": 60},
]


class StaffDetector:
    """Detects whether a person crop is likely store staff based on uniform colour."""

    def __init__(self, thresholds: Optional[list] = None):
        self.thresholds = thresholds or STAFF_UNIFORM_RANGES

    def predict(self, person_crop: np.ndarray, confidence: float) -> bool:
        """
        Returns True if the person in the crop is likely staff.
        person_crop: RGB numpy array of the detected person.
        confidence: YOLO detection confidence (staff flag is OR-ed).
        """
        if person_crop.size == 0:
            return False

        # Use centre portion to avoid background interference
        h, w = person_crop.shape[:2]
        margin_x = int(w * 0.2)
        margin_y = int(h * 0.2)
        if margin_x < 1 or margin_y < 1:
            centre = person_crop
        else:
            centre = person_crop[margin_y:-margin_y, margin_x:-margin_x]

        if centre.size == 0:
            return False

        # Convert to HSV
        hsv = np.float32(centre)
        # Simple RGB-to-HSV approximation using OpenCV would be ideal,
        # but we use a lightweight computation here.
        # Normalized RGB to Hue approximation
        r, g, b = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
        mx = np.maximum(np.maximum(r, g), b)
        mn = np.minimum(np.minimum(r, g), b)
        diff = mx - mn

        # Saturation
        sat = np.where(mx > 0, diff / mx * 100, 0)
        # Value (brightness)
        val = mx / 255.0 * 100

        # Hue calculation
        hue = np.zeros_like(diff)
        mask_r = (mx == r) & (diff > 0)
        mask_g = (mx == g) & (diff > 0)
        mask_b = (mx == b) & (diff > 0)

        hue[mask_r] = 60 * (((g[mask_r] - b[mask_r]) / diff[mask_r]) % 6)
        hue[mask_g] = 60 * (((b[mask_g] - r[mask_g]) / diff[mask_g]) + 2)
        hue[mask_b] = 60 * (((r[mask_b] - g[mask_b]) / diff[mask_b]) + 4)

        hue_flat = hue.flatten()
        sat_flat = sat.flatten()
        val_flat = val.flatten()

        for threshold in self.thresholds:
            hc = threshold["hue_center"]
            hw = threshold["hue_width"]
            smin = threshold.get("sat_min", 0)
            vmin = threshold.get("val_min", 0)
            vmax = threshold.get("val_max", 100)

            hue_mask = np.abs(hue_flat - hc) <= hw
            sat_mask = sat_flat >= smin
            val_mask = (val_flat >= vmin) & (val_flat <= vmax)

            match_ratio = np.sum(hue_mask & sat_mask & val_mask) / max(len(hue_flat), 1)
            if match_ratio > 0.4:
                return True

        return False
