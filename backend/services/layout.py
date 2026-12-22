"""Rebuild visual rows from OCR lines so that `label ... value` pairs survive column-wise reading order.

Both OCR engines often return a two-column card as all labels followed by all values. Grouping by geometry (after
removing page skew) restores the rows, and gives every extracted value a box to highlight on the page image.
"""

import math
from statistics import median
from typing import Any

Fragment = dict[str, Any]  # {"text": str, "polygon": [x0, y0, x1, y1, x2, y2, x3, y3]}


def build_rows(fragments: list[Fragment], width: float, height: float, tilt: float | None = None) -> list[dict[str, Any]]:
    """`tilt` is the page skew in radians when the caller measured it; otherwise it is taken from the polygons."""
    items = [item for item in fragments if item["text"].strip() and len(item["polygon"]) >= 8]
    if not items or width <= 0 or height <= 0:
        return []
    angles = [
        math.atan2(item["polygon"][3] - item["polygon"][1], item["polygon"][2] - item["polygon"][0])
        for item in items
        if abs(item["polygon"][2] - item["polygon"][0]) > width * 0.05
    ]
    skew = tilt if tilt is not None else median(angles) if angles else 0.0
    if abs(skew) > math.radians(20):  # sideways page: leave the OCR order alone
        skew = 0.0
    cosine, sine = math.cos(-skew), math.sin(-skew)
    placed = []
    for item in items:
        xs, ys = item["polygon"][0:8:2], item["polygon"][1:8:2]
        turned = [(x * cosine - y * sine, x * sine + y * cosine) for x, y in zip(xs, ys, strict=True)]
        top, bottom = min(y for _, y in turned), max(y for _, y in turned)
        placed.append(
            {
                "text": " ".join(item["text"].split()),
                "x": min(x for x, _ in turned),
                "middle": (top + bottom) / 2,
                "height": max(bottom - top, 1e-6),
                "bounds": (min(xs), min(ys), max(xs), max(ys)),
            }
        )
    placed.sort(key=lambda item: item["middle"])
    groups: list[list[dict[str, Any]]] = []
    for item in placed:
        group = groups[-1] if groups else None
        if group:
            middle = sum(entry["middle"] for entry in group) / len(group)
            reach = min(median(entry["height"] for entry in group), item["height"]) * 0.5
            if abs(item["middle"] - middle) <= reach:
                group.append(item)
                continue
        groups.append([item])
    rows = []
    for group in groups:
        group.sort(key=lambda item: item["x"])
        rows.append(
            {
                "text": " ".join(item["text"] for item in group),
                "box": [
                    round(max(0.0, min(item["bounds"][0] for item in group) / width), 4),
                    round(max(0.0, min(item["bounds"][1] for item in group) / height), 4),
                    round(min(1.0, max(item["bounds"][2] for item in group) / width), 4),
                    round(min(1.0, max(item["bounds"][3] for item in group) / height), 4),
                ],
            }
        )
    return rows
