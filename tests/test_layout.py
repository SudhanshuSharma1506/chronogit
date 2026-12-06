"""Tests for ChronoGit's squarified treemap city layout engine."""

from __future__ import annotations

import unittest

from chronogit.layout import Rect, build_city_layout, squarify


class LayoutTests(unittest.TestCase):
    def test_squarify_preserves_total_area(self) -> None:
        bounds = Rect(0.0, 0.0, 400.0, 200.0)
        rects = squarify([60.0, 30.0, 10.0], bounds)
        self.assertEqual(len(rects), 3)
        total_area = sum(r.w * r.h for r in rects)
        self.assertAlmostEqual(total_area, 80000.0, places=3)

    def test_build_city_layout_places_all_files_within_bounds_without_overlap(self) -> None:
        weights = {
            "README.md": 20.0,
            "src/core/engine.py": 120.0,
            "src/core/parser.py": 80.0,
            "src/web/index.html": 45.0,
            "tests/test_engine.py": 55.0,
        }
        plots, districts = build_city_layout(weights, world_size=1000.0)
        self.assertEqual(set(plots.keys()), set(weights.keys()))
        self.assertTrue(any(d.path == "src" and d.depth == 1 for d in districts))
        self.assertTrue(any(d.path == "src/core" and d.depth == 2 for d in districts))

        plot_list = list(plots.values())
        for rect in plot_list:
            self.assertGreater(rect.w, 0.0)
            self.assertGreater(rect.h, 0.0)
            self.assertGreaterEqual(rect.x, 0.0)
            self.assertGreaterEqual(rect.y, 0.0)
            self.assertLessEqual(rect.x + rect.w, 1000.01)
            self.assertLessEqual(rect.y + rect.h, 1000.01)

        # Verify pairwise non-overlap of building footprints
        for i in range(len(plot_list)):
            for j in range(i + 1, len(plot_list)):
                a, b = plot_list[i], plot_list[j]
                overlaps_x = a.x < b.x + b.w - 0.01 and a.x + a.w > b.x + 0.01
                overlaps_y = a.y < b.y + b.h - 0.01 and a.y + a.h > b.y + 0.01
                self.assertFalse(overlaps_x and overlaps_y, f"Plots overlap: {a} vs {b}")


if __name__ == "__main__":
    unittest.main()
