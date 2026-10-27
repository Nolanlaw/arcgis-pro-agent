import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sections import project_corridor


class SectionGeometryTests(unittest.TestCase):
    def test_segment_is_clipped_in_both_station_and_offset_and_keeps_depth(self):
        pieces = project_corridor([(-10, -20, 120, 0), (110, 20, 60, 120)], (0, 0), (100, 0), 10)
        self.assertEqual(len(pieces), 1)
        piece = pieces[0]
        for actual, expected in zip(piece["world"][0], (20, -10, 105, 30)):
            self.assertAlmostEqual(actual, expected, places=7)
        for actual, expected in zip(piece["world"][1], (80, 10, 75, 90)):
            self.assertAlmostEqual(actual, expected, places=7)
        self.assertEqual(piece["section"], [[20, 105], [80, 75]])
        self.assertEqual(piece["offset"], [-10, 10])

    def test_bent_trajectory_keeps_each_visible_piece(self):
        pieces = project_corridor([(0, 0, 100, 0), (50, 0, 80, 30), (100, 20, 60, 60)], (0, 0), (100, 0), 10)
        self.assertEqual(len(pieces), 2)
        self.assertEqual(pieces[0]["section"], [[0, 100], [50, 80]])
        self.assertEqual(pieces[1]["section"], [[50, 80], [75, 70]])
        self.assertEqual(pieces[1]["world"][1][3], 45)

    def test_reversing_baseline_reverses_station_and_offset(self):
        pieces = project_corridor([(10, 5, 30, 0), (20, 5, 20, 10)], (100, 0), (0, 0), 10)
        self.assertEqual(pieces[0]["section"], [[90, 30], [80, 20]])
        self.assertEqual(pieces[0]["offset"], [-5, -5])

    def test_outside_and_invalid_inputs_do_not_create_fabricated_pieces(self):
        self.assertEqual(project_corridor([(0, 11, 10, 0), (100, 11, 0, 100)], (0, 0), (100, 0), 10), [])
        for start, end, band in [((0, 0), (0, 0), 1), ((0, 0), (1, 0), 0), ((0, 0), (1, 0), -1), ((0, 0), (math.inf, 0), 1)]:
            with self.assertRaises(ValueError):
                project_corridor([(0, 0, 0, 0), (1, 0, 1, 1)], start, end, band)
        with self.assertRaises(ValueError):
            project_corridor([(0, 0, math.nan, 0), (1, 0, 1, 1)], (0, 0), (1, 0), 1)
        with self.assertRaises(ValueError):
            project_corridor([(0, 0, 0, 4), (1, 0, 1, 3)], (0, 0), (1, 0), 1)


if __name__ == "__main__":
    unittest.main()
