from __future__ import annotations

from typing import Protocol


class _Point(Protocol):
    x: float
    y: float


def polygon_area(points: list[_Point]) -> float:
    area = 0.0
    for index, point in enumerate(points):
        nxt = points[(index + 1) % len(points)]
        area += point.x * nxt.y - nxt.x * point.y
    return abs(area) / 2.0


def _orientation(start: _Point, end: _Point, point: _Point) -> float:
    return (end.x - start.x) * (point.y - start.y) - (end.y - start.y) * (point.x - start.x)


def _proper_intersection(first_start: _Point, first_end: _Point, second_start: _Point, second_end: _Point) -> bool:
    first = _orientation(first_start, first_end, second_start)
    second = _orientation(first_start, first_end, second_end)
    third = _orientation(second_start, second_end, first_start)
    fourth = _orientation(second_start, second_end, first_end)
    return first * second < 0 and third * fourth < 0


def polygon_self_intersects(points: list[_Point]) -> bool:
    count = len(points)
    if count < 4:
        return False
    for index in range(count):
        for other in range(index + 1, count):
            adjacent = (other + 1) % count == index or (index + 1) % count == other
            if adjacent:
                continue
            if _proper_intersection(
                points[index],
                points[(index + 1) % count],
                points[other],
                points[(other + 1) % count],
            ):
                return True
    return False
