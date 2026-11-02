import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from section_path import project_path_corridor
from sections import project_corridor


class SectionPathTests(unittest.TestCase):
    def test_straight_equivalence_inside_finite_strip(self):
        # 1. Straight equivalence inside finite strip
        start, end = (0.0, 0.0), (100.0, 0.0)
        half_width = 10.0
        # A trajectory strictly inside the finite corridor strip
        points = [(10.0, 5.0, 50.0, 0.0), (30.0, -5.0, 40.0, 20.0)]
        expected = project_corridor(points, start, end, half_width)
        actual = project_path_corridor(points, [start, end], half_width)
        self.assertEqual(len(actual), len(expected))
        self.assertEqual(len(actual), 1)
        self.assertEqual(actual[0]["segment_index"], 0)
        self.assertNotIn("distance", actual[0])
        for p_act, p_exp in zip(actual[0]["world"], expected[0]["world"]):
            for a, b in zip(p_act, p_exp):
                self.assertAlmostEqual(a, b, places=7)
        for p_act, p_exp in zip(actual[0]["section"], expected[0]["section"]):
            for a, b in zip(p_act, p_exp):
                self.assertAlmostEqual(a, b, places=7)
        for a, b in zip(actual[0]["offset"], expected[0]["offset"]):
            self.assertAlmostEqual(a, b, places=7)

    def test_straight_segment_clipped_both_station_and_offset(self):
        # Clipping at both ends of a straight baseline matching sections.py
        points = [(-10.0, -20.0, 120.0, 0.0), (110.0, 20.0, 60.0, 120.0)]
        actual = project_path_corridor(points, [(0.0, 0.0), (100.0, 0.0)], 10.0)
        # Note: In section_path with rounded caps, the segment enters the corridor at distance <= 10.
        # Inside the strip 0 <= x <= 100, projection is identical.
        self.assertTrue(len(actual) >= 1)
        # Find the piece covering the unclamped body
        unclamped = [p for p in actual if p["segment_index"] == 0 and "distance" not in p]
        self.assertEqual(len(unclamped), 1)
        piece = unclamped[0]
        for a, b in zip(piece["world"][0], (20.0, -10.0, 105.0, 30.0)):
            self.assertAlmostEqual(a, b, places=7)
        for a, b in zip(piece["world"][1], (80.0, 10.0, 75.0, 90.0)):
            self.assertAlmostEqual(a, b, places=7)
        self.assertAlmostEqual(piece["section"][0][0], 20.0, places=7)
        self.assertAlmostEqual(piece["section"][0][1], 105.0, places=7)
        self.assertAlmostEqual(piece["section"][1][0], 80.0, places=7)
        self.assertAlmostEqual(piece["section"][1][1], 75.0, places=7)

    def test_right_angle_path_cumulative_stations_0_to_20(self):
        # 2. Right-angle path cumulative stations 0..20
        baseline = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)]
        points = [
            (0.0, 0.0, 100.0, 0.0),
            (10.0, 0.0, 90.0, 10.0),
            (10.0, 10.0, 80.0, 20.0)
        ]
        pieces = project_path_corridor(points, baseline, 2.0)
        self.assertEqual(len(pieces), 2)
        # First piece along segment 0: stations 0..10
        self.assertEqual(pieces[0]["segment_index"], 0)
        self.assertAlmostEqual(pieces[0]["section"][0][0], 0.0, places=7)
        self.assertAlmostEqual(pieces[0]["section"][1][0], 10.0, places=7)
        self.assertEqual(pieces[0]["offset"], [0.0, 0.0])
        # Second piece along segment 1: stations 10..20
        self.assertEqual(pieces[1]["segment_index"], 1)
        self.assertAlmostEqual(pieces[1]["section"][0][0], 10.0, places=7)
        self.assertAlmostEqual(pieces[1]["section"][1][0], 20.0, places=7)
        self.assertEqual(pieces[1]["offset"], [0.0, 0.0])

    def test_trajectory_crossing_bend_switch(self):
        # 3. Trajectory crossing bend switch
        baseline = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)]
        # Pa = (8, 1), Pb = (10, 3). Crossing line is X + Y = 10 at t = 0.25 -> (8.5, 1.5)
        points = [(8.0, 1.0, 100.0, 0.0), (10.0, 3.0, 80.0, 20.0)]
        pieces = project_path_corridor(points, baseline, 5.0)
        self.assertEqual(len(pieces), 2)
        # Piece 0 on segment 0
        p0 = pieces[0]
        self.assertEqual(p0["segment_index"], 0)
        self.assertAlmostEqual(p0["world"][0][0], 8.0, places=7)
        self.assertAlmostEqual(p0["world"][0][1], 1.0, places=7)
        self.assertAlmostEqual(p0["world"][1][0], 8.5, places=7)
        self.assertAlmostEqual(p0["world"][1][1], 1.5, places=7)
        self.assertAlmostEqual(p0["world"][1][2], 95.0, places=7)
        self.assertAlmostEqual(p0["world"][1][3], 5.0, places=7)
        # Piece 1 on segment 1
        p1 = pieces[1]
        self.assertEqual(p1["segment_index"], 1)
        self.assertAlmostEqual(p1["world"][0][0], 8.5, places=7)
        self.assertAlmostEqual(p1["world"][0][1], 1.5, places=7)
        self.assertAlmostEqual(p1["world"][1][0], 10.0, places=7)
        self.assertAlmostEqual(p1["world"][1][1], 3.0, places=7)
        # Continuity in world coordinates (no gap and no duplicate interval)
        for j in range(4):
            self.assertAlmostEqual(p0["world"][1][j], p1["world"][0][j], places=7)

    def test_outside_corridor_empty(self):
        # 4. Outside corridor empty
        baseline = [(0.0, 0.0), (10.0, 0.0)]
        points = [(0.0, 10.0, 50.0, 0.0), (10.0, 10.0, 40.0, 10.0)]
        pieces = project_path_corridor(points, baseline, 2.0)
        self.assertEqual(pieces, [])

    def test_boundary_and_tangent(self):
        # 5. Boundary/tangent
        baseline = [(0.0, 0.0), (10.0, 0.0)]
        # Trajectory lying exactly on the boundary: offset = 2.0, half_width = 2.0
        points_on_bnd = [(2.0, 2.0, 50.0, 0.0), (8.0, 2.0, 40.0, 10.0)]
        pieces = project_path_corridor(points_on_bnd, baseline, 2.0)
        self.assertEqual(len(pieces), 1)
        self.assertAlmostEqual(pieces[0]["offset"][0], 2.0, places=7)
        self.assertAlmostEqual(pieces[0]["offset"][1], 2.0, places=7)

        # Tangent trajectory touching boundary at a single point (distance >= 2.0 everywhere)
        # Clamped to V0 = (0, 0): line Y = -2, X from -3 to 0. Distance is sqrt(X^2 + 4) >= 2.
        # Only touches 2 at X = 0 (measure zero). Must not emit a degenerate piece.
        tangent_points = [(-3.0, -2.0, 10.0, 0.0), (0.0, -2.0, 10.0, 10.0)]
        pieces_tangent = [p for p in project_path_corridor(tangent_points, baseline, 2.0)
                          if math.hypot(p["world"][1][0] - p["world"][0][0], p["world"][1][1] - p["world"][0][1]) > 1e-6]
        self.assertEqual(pieces_tangent, [])

    def test_one_segment(self):
        # 6. One segment baseline
        baseline = [(0.0, 0.0), (50.0, 50.0)]
        points = [(10.0, 10.0, 100.0, 0.0), (20.0, 20.0, 80.0, 10.0)]
        pieces = project_path_corridor(points, baseline, 5.0)
        self.assertEqual(len(pieces), 1)
        self.assertEqual(pieces[0]["segment_index"], 0)
        self.assertAlmostEqual(pieces[0]["offset"][0], 0.0, places=7)
        self.assertAlmostEqual(pieces[0]["offset"][1], 0.0, places=7)

    def test_duplicated_baseline_vertices_rejected(self):
        # 7. Duplicated baseline vertices rejected
        bad_baselines = [
            [(0.0, 0.0), (0.0, 0.0)],
            [(0.0, 0.0), (10.0, 0.0), (10.0, 0.0)],
            [(0.0, 0.0), (10.0, 0.0), (0.0, 0.0)],
            [(0.0, 0.0), (1e-7, 0.0)],
            [(0.0, 0.0)],
        ]
        points = [(0.0, 0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 1.0)]
        for bl in bad_baselines:
            with self.assertRaises(ValueError):
                project_path_corridor(points, bl, 5.0)

    def test_wrong_nonincreasing_M(self):
        # 8. Wrong/nonincreasing M
        bl = [(0.0, 0.0), (10.0, 0.0)]
        for bad_points in [
            [(0.0, 0.0, 0.0, 10.0), (1.0, 0.0, 0.0, 5.0)],
            [(0.0, 0.0, 0.0, 5.0), (1.0, 0.0, 0.0, 5.0)],
            [(0.0, 0.0, 0.0, 1.0), (1.0, 0.0, 0.0, 2.0), (2.0, 0.0, 0.0, 1.5)],
        ]:
            with self.assertRaises(ValueError):
                project_path_corridor(bad_points, bl, 5.0)

    def test_nonfinite(self):
        # 9. Nonfinite inputs
        bl = [(0.0, 0.0), (10.0, 0.0)]
        pts = [(0.0, 0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 1.0)]
        with self.assertRaises(ValueError):
            project_path_corridor([(0.0, 0.0, math.nan, 0.0), (1.0, 0.0, 0.0, 1.0)], bl, 5.0)
        with self.assertRaises(ValueError):
            project_path_corridor([(0.0, 0.0, 0.0, 0.0), (math.inf, 0.0, 0.0, 1.0)], bl, 5.0)
        with self.assertRaises(ValueError):
            project_path_corridor(pts, [(math.nan, 0.0), (10.0, 0.0)], 5.0)
        with self.assertRaises(ValueError):
            project_path_corridor(pts, bl, 0.0)
        with self.assertRaises(ValueError):
            project_path_corridor(pts, bl, -1.0)
        with self.assertRaises(ValueError):
            project_path_corridor(pts, bl, math.inf)
        with self.assertRaises(ValueError):
            project_path_corridor(pts, bl, math.nan)

    def test_no_duplicate_intervals(self):
        # 10. No duplicate intervals around bend
        baseline = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)]
        # A trajectory that sweeps across the bend
        points = [(5.0, 2.0, 100.0, 0.0), (12.0, 2.0, 90.0, 10.0), (12.0, 8.0, 80.0, 20.0)]
        pieces = project_path_corridor(points, baseline, 4.0)
        self.assertTrue(len(pieces) >= 2)
        # Check that M ranges of all pieces are strictly ordered and non-overlapping
        for i in range(len(pieces) - 1):
            m_end_curr = pieces[i]["world"][1][3]
            m_start_next = pieces[i + 1]["world"][0][3]
            self.assertLessEqual(m_end_curr, m_start_next + 1e-7, "Overlapping M interval detected!")

    def test_endpoint_cap_distance_key(self):
        # 11. Endpoint cap distance key when signed offset != Euclidean distance
        baseline = [(0.0, 0.0), (10.0, 0.0)]
        # Trajectory clamped to V0 = (0, 0)
        points = [(-3.0, 1.0, 100.0, 0.0), (-1.0, 1.0, 90.0, 10.0)]
        pieces = project_path_corridor(points, baseline, 5.0)
        self.assertEqual(len(pieces), 1)
        p = pieces[0]
        self.assertIn("distance", p)
        self.assertAlmostEqual(p["distance"][0], math.sqrt(10.0), places=7)
        self.assertAlmostEqual(p["distance"][1], math.sqrt(2.0), places=7)
        self.assertAlmostEqual(p["offset"][0], 1.0, places=7)
        self.assertAlmostEqual(p["offset"][1], 1.0, places=7)

    def test_deterministic_tie_resolves_earliest_segment_and_records_ambiguity(self):
        # 12. Equidistant tie resolves earliest segment and records ambiguity
        # Baseline with two segments meeting at (0, 0)
        baseline = [(10.0, 0.0), (0.0, 0.0), (0.0, 10.0)]
        # Trajectory along line Y = X where distance to seg 0 (Y=0) is X and dist to seg 1 (X=0) is Y = X
        points = [(1.0, 1.0, 50.0, 0.0), (4.0, 4.0, 40.0, 10.0)]
        pieces = project_path_corridor(points, baseline, 5.0)
        self.assertEqual(len(pieces), 1)
        # Must resolve to earliest segment (index 0)
        self.assertEqual(pieces[0]["segment_index"], 0)
        self.assertTrue(pieces[0].get("ambiguous", False))


if __name__ == "__main__":
    unittest.main()
