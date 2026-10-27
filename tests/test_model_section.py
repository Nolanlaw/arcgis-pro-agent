import sys
import unittest
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from model_section import sample_profile


class ModelSectionTests(unittest.TestCase):
    def test_section_samples_the_correct_xyz_cells_without_transposing_axes(self):
        data=np.arange(8,dtype=float).reshape(2,2,2)
        classes=np.array([[[1,2],[3,4]],[[5,6],[7,8]]])
        cells=sample_profile(data,classes,[[0,0,0],[2,2,2]],(0,1),(2,1),2)
        self.assertEqual([(c['scalar'],c['unit']) for c in cells],[(2,3),(3,4),(6,7),(7,8)])
        self.assertEqual(cells[0]['rect'],[0,0,1,1])
        self.assertEqual(cells[-1]['rect'],[1,1,2,2])

    def test_rejects_sections_outside_model_or_with_invalid_resolution(self):
        a=np.ones((2,2,2))
        with self.assertRaises(ValueError): sample_profile(a,a,[[0,0,0],[2,2,2]],(-1,1),(2,1),2)
        with self.assertRaises(ValueError): sample_profile(a,a,[[0,0,0],[2,2,2]],(0,1),(2,1),0)
        with self.assertRaises(ValueError): sample_profile(a,a,[[0,0,0],[2,2,2]],(1,1),(1,1),2)


if __name__ == '__main__': unittest.main()
