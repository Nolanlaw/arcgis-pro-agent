"""Independent behavioral expectations for the reusable drillhole workflow."""
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from drillhole_reuse.intake import validate_intake_data
from drillhole_reuse.trajectory import desurvey
from drillholes import trace_vertices
from cartography import validate_pages

CONVENTIONS = {"dip_convention": "SURPAC_STANDARD", "azimuth_convention": "AZIMUTH_0_360_CW",
               "units": "m", "crs": "EPSG:26909"}


class DrillholeBehavior(unittest.TestCase):
    def test_batch_never_expands_an_empty_or_unknown_page_selection(self):
        for pages in [[{"id": "one", "holeIds": []}], [{"id": "one", "holeIds": ["wrong"]}],
                      [{"id": "same"}, {"id": "same"}]]:
            with self.assertRaises(ValueError):
                validate_pages(pages, {"001", "002"})

    def test_trace_preserves_measured_depth_and_collar_without_fake_survey(self):
        collar = {"x": 400000, "y": 7000000, "z": 1000, "max_depth": 100}
        stations = [{"depth": d, "dip": -90, "azimuth": 0} for d in [0, 100]]
        result = trace_vertices(collar, stations, step=30)
        self.assertEqual([v[3] for v in result], [0, 30, 60, 90, 100])
        self.assertEqual(result[0], (400000, 7000000, 1000, 0))
        self.assertAlmostEqual(result[-1][2], 900)

    def test_missing_end_survey_is_rejected_unless_policy_is_explicit(self):
        collar = {"x": 0, "y": 0, "z": 1000, "max_depth": 100}
        stations = [{"depth": d, "dip": -60, "azimuth": 90} for d in [0, 50]]
        with self.assertRaisesRegex(ValueError, "SURVEY_COVERAGE"):
            trace_vertices(collar, stations)

    def test_assays_are_optional_for_a_valid_survey_only_import(self):
        tables = {"collar": [{"hole_id": "001", "x": "400000", "y": "7000000", "z": "1000", "max_depth": "100"}],
                  "survey": [{"hole_id": "001", "depth": str(d), "dip": "-90", "azimuth": "0"} for d in [0, 100]]}
        result = validate_intake_data(tables, CONVENTIONS)
        self.assertTrue(result["can_proceed_to_native"], result["issues"])
        self.assertEqual(result["hole_count"], 1)

    def test_circular_arc_matches_a_hand_solved_quarter_circle(self):
        collar = {"x": 0, "y": 0, "z": 0, "max_depth": 100, "hole_path": "CURVED"}
        stations = [{"depth": 0, "dip": -90, "azimuth": 0}, {"depth": 100, "dip": 0, "azimuth": 0}]
        x, y, z, azi, dip = desurvey(collar, stations, 100)
        self.assertAlmostEqual(x, 0, places=10)
        self.assertAlmostEqual(y, 200 / math.pi, places=9)
        self.assertAlmostEqual(z, -200 / math.pi, places=9)
        self.assertAlmostEqual(dip, 0, places=9)

    def test_orphan_survey_and_invalid_depth_cannot_enter_gis(self):
        tables = {"collar": [{"hole_id": "001", "x": "1", "y": "2", "z": "3", "max_depth": "100"}],
                  "survey": [{"hole_id": "unknown", "depth": "-1", "dip": "-90", "azimuth": "0"}]}
        result = validate_intake_data(tables, CONVENTIONS)
        self.assertFalse(result["can_proceed_to_native"])
        self.assertIn("ORPHAN_HOLE", result["issues_by_rule"])


if __name__ == "__main__":
    unittest.main()
