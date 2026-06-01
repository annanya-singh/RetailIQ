"""
Zone classification: maps bounding box centroids to named zones via polygon containment.
"""
import json
import os
from typing import Optional

import numpy as np
from shapely.geometry import Point, Polygon


def _load_layout(layout_path: str) -> dict:
    with open(layout_path) as f:
        return json.load(f)


class ZoneClassifier:
    """Classifies person bounding boxes into store zones using polygon containment."""

    def __init__(self, layout_path: str):
        self.layout = _load_layout(layout_path)
        self._build_zone_polygons()

    def _build_zone_polygons(self):
        self.zones: dict[str, dict] = {}
        for z in self.layout["zones"]:
            poly = Polygon(z["polygon"])
            self.zones[z["zone_id"]] = {
                "polygon": poly,
                "display_name": z["display_name"],
                "category": z["category"],
                "is_entry_threshold": z["is_entry_threshold"],
                "camera_ids": z["camera_ids"],
            }

    def classify(self, bbox: tuple[float, float, float, float],
                 camera_id: str) -> Optional[str]:
        """
        Return the zone_id that contains the bbox center, or None.
        bbox: (x1, y1, x2, y2) in pixel coordinates.
        """
        cx = (bbox[0] + bbox[2]) / 2.0
        cy = (bbox[1] + bbox[3]) / 2.0
        point = Point(cx, cy)

        for zone_id, info in self.zones.items():
            if camera_id in info["camera_ids"] and info["polygon"].contains(point):
                return zone_id
        return None

    def is_entry_zone(self, zone_id: str) -> bool:
        info = self.zones.get(zone_id)
        return info["is_entry_threshold"] if info else False

    def is_billing_zone(self, zone_id: str) -> bool:
        return zone_id == "BILLING_COUNTER"

    def get_zone_name(self, zone_id: str) -> str:
        info = self.zones.get(zone_id)
        return info["display_name"] if info else zone_id
