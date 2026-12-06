"""Hierarchical squarified treemap engine for ChronoGit city districts and plots."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class Rect:
    """Axis-aligned 2D rectangle in city world coordinates."""

    x: float
    y: float
    w: float
    h: float

    @property
    def center_x(self) -> float:
        return self.x + self.w / 2.0

    @property
    def center_y(self) -> float:
        return self.y + self.h / 2.0

    def inset(self, pad: float) -> Rect:
        max_pad_x = max(0.0, min(pad, self.w * 0.22))
        max_pad_y = max(0.0, min(pad, self.h * 0.22))
        return Rect(
            x=self.x + max_pad_x,
            y=self.y + max_pad_y,
            w=max(0.1, self.w - 2.0 * max_pad_x),
            h=max(0.1, self.h - 2.0 * max_pad_y),
        )


@dataclass(slots=True)
class DistrictBox:
    """Visual district boundary corresponding to a directory in the repository."""

    path: str
    name: str
    depth: int
    rect: Rect
    file_count: int


@dataclass(slots=True)
class _TreeNode:
    name: str
    path: str
    depth: int
    weight: float = 0.0
    is_file: bool = False
    children: dict[str, _TreeNode] = field(default_factory=dict)


def build_city_layout(
    file_weights: dict[str, float],
    world_size: float = 1000.0,
) -> tuple[dict[str, Rect], list[DistrictBox]]:
    """Compute deterministic city plots for files and bounding districts for folders.

    Returns:
        `(file_plots, districts)` where `file_plots` maps each file path to its plot `Rect`
        and `districts` lists non-root folder boundaries ordered shallowest-first.
    """
    if not file_weights:
        return {}, []

    root = _TreeNode(name="root", path="", depth=0)
    for raw_path, raw_weight in sorted(file_weights.items()):
        parts = [p for p in raw_path.split("/") if p]
        if not parts:
            continue
        weight = max(1.0, float(raw_weight))
        cursor = root
        accum: list[str] = []
        for idx, part in enumerate(parts):
            accum.append(part)
            node_path = "/".join(accum)
            is_leaf = idx == len(parts) - 1
            if part not in cursor.children:
                cursor.children[part] = _TreeNode(
                    name=part,
                    path=node_path,
                    depth=idx + 1,
                    is_file=is_leaf,
                )
            cursor = cursor.children[part]
            if is_leaf:
                cursor.is_file = True
                cursor.weight = weight

    _roll_up_weights(root)

    file_plots: dict[str, Rect] = {}
    districts: list[DistrictBox] = []
    outer = Rect(x=0.0, y=0.0, w=world_size, h=world_size)
    _layout_node(root, outer, file_plots, districts)
    districts.sort(key=lambda d: (d.depth, d.path))
    return file_plots, districts


def _roll_up_weights(node: _TreeNode) -> tuple[float, int]:
    if node.is_file and not node.children:
        return node.weight, 1
    total_weight = 0.0
    file_count = 0
    for child in node.children.values():
        w, c = _roll_up_weights(child)
        total_weight += w
        file_count += c
    node.weight = max(1.0, total_weight)
    return node.weight, file_count


def _count_files(node: _TreeNode) -> int:
    if node.is_file and not node.children:
        return 1
    return sum(_count_files(c) for c in node.children.values())


def _layout_node(
    node: _TreeNode,
    bounds: Rect,
    file_plots: dict[str, Rect],
    districts: list[DistrictBox],
) -> None:
    if node.is_file and not node.children:
        # Leave street margin around each building plot
        file_plots[node.path] = bounds.inset(min(bounds.w, bounds.h) * 0.14)
        return

    if node.depth > 0:
        districts.append(
            DistrictBox(
                path=node.path,
                name=node.name,
                depth=node.depth,
                rect=bounds,
                file_count=_count_files(node),
            )
        )

    inner = bounds.inset(max(6.0, min(bounds.w, bounds.h) * (0.05 if node.depth == 0 else 0.075)))
    children = sorted(node.children.values(), key=lambda c: (-c.weight, c.name.lower()))
    if not children:
        return

    child_rects = squarify([c.weight for c in children], inner)
    for child, child_rect in zip(children, child_rects):
        _layout_node(child, child_rect, file_plots, districts)


def squarify(weights: list[float], bounds: Rect) -> list[Rect]:
    """Slice-and-dice / squarified treemap subdivision preserving input order."""
    if not weights:
        return []
    total = sum(max(1e-6, w) for w in weights)
    if total <= 0 or bounds.w <= 0 or bounds.h <= 0:
        return [Rect(bounds.x, bounds.y, 0.0, 0.0) for _ in weights]

    area = bounds.w * bounds.h
    scaled = [max(1e-6, w) * (area / total) for w in weights]
    indexed = list(enumerate(scaled))
    output: list[Rect | None] = [None] * len(weights)
    _squarify_recursive(indexed, [], bounds, output)
    return [r if r is not None else Rect(bounds.x, bounds.y, 0.0, 0.0) for r in output]


def _squarify_recursive(
    remaining: list[tuple[int, float]],
    row: list[tuple[int, float]],
    rect: Rect,
    output: list[Rect | None],
) -> None:
    if not remaining:
        if row:
            _place_row(row, rect, output)
        return

    if not row:
        _squarify_recursive(remaining[1:], [remaining[0]], rect, output)
        return

    short_side = max(1e-6, min(rect.w, rect.h))
    next_item = remaining[0]
    current_worst = _worst_aspect([v for _, v in row], short_side)
    candidate_worst = _worst_aspect([v for _, v in row] + [next_item[1]], short_side)

    if candidate_worst <= current_worst:
        _squarify_recursive(remaining[1:], row + [next_item], rect, output)
    else:
        next_rect = _place_row(row, rect, output)
        _squarify_recursive(remaining, [], next_rect, output)


def _worst_aspect(row_areas: list[float], short_side: float) -> float:
    total = sum(row_areas)
    if total <= 0 or short_side <= 0:
        return float("inf")
    s2 = short_side * short_side
    max_a = max(row_areas)
    min_a = max(1e-9, min(row_areas))
    return max((s2 * max_a) / (total * total), (total * total) / (s2 * min_a))


def _place_row(
    row: list[tuple[int, float]],
    rect: Rect,
    output: list[Rect | None],
) -> Rect:
    row_area = sum(v for _, v in row)
    if rect.w >= rect.h:
        # Lay row vertically along left edge
        col_w = row_area / max(1e-6, rect.h)
        y_cursor = rect.y
        for idx, val in row:
            item_h = val / max(1e-6, col_w)
            output[idx] = Rect(x=rect.x, y=y_cursor, w=col_w, h=item_h)
            y_cursor += item_h
        return Rect(x=rect.x + col_w, y=rect.y, w=max(0.0, rect.w - col_w), h=rect.h)

    # Lay row horizontally along top edge
    row_h = row_area / max(1e-6, rect.w)
    x_cursor = rect.x
    for idx, val in row:
        item_w = val / max(1e-6, row_h)
        output[idx] = Rect(x=x_cursor, y=rect.y, w=item_w, h=row_h)
        x_cursor += item_w
    return Rect(x=rect.x, y=rect.y + row_h, w=rect.w, h=max(0.0, rect.h - row_h))
