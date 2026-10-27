import sys, unittest
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'python_libs')]
from model_products import sample_terrain, voxel_volumes, unit_mesh, voxel_display_codes

class ProductsTests(unittest.TestCase):
    def test_native_voxel_byte_codes_preserve_large_scientific_unit_ids(self):
        values=np.array([[[128,256],[-9999,32767]]])
        codes,mapping=voxel_display_codes(values,[{'id':128,'name':'A'},{'id':256,'name':'B'},{'id':32767,'name':'C'}])
        self.assertEqual(codes.tolist(),[[[1,2],[0,3]]])
        self.assertEqual(codes.dtype,np.uint8)
        self.assertEqual(mapping,[{'code':1,'unitId':128,'label':'128 A'},{'code':2,'unitId':256,'label':'256 B'},{'code':3,'unitId':32767,'label':'32767 C'}])
    def test_terrain_rows_use_north_to_south_order_and_nodata_is_excluded(self):
        heights=np.array([[11.,12.],[21.,np.nan]])
        points=np.array([[.5,1.5,10],[1.5,1.5,13],[.5,.5,20],[1.5,.5,1],[-1,0,0]])
        keep,report=sample_terrain(points,heights,[0,0,2,2],1,1)
        self.assertEqual(keep.tolist(),[True,False,True,False,False])
        self.assertEqual(report,{'aboveTerrainCells':1,'missingTerrainCells':2})

    def test_unit_voxel_volume_counts_only_classified_cells_in_physical_units(self):
        codes=np.array([[[1,1],[2,-9999]],[[1,2],[2,-9999]]])
        self.assertEqual(voxel_volumes(codes,[[10,20,30],[14,26,38]],[1,2]),[{'unitId':1,'cells':3,'volumeM3':72.},{'unitId':2,'cells':3,'volumeM3':72.}])

    def test_reused_marching_cubes_returns_closed_world_xyz_mesh(self):
        codes=np.ones((4,6,8),dtype=np.int16)
        mesh=unit_mesh(codes,1,[[1000,2000,30],[1080,2030,38]])
        np.testing.assert_allclose(mesh['vertices'].min(axis=0),[1000,2000,30],rtol=0,atol=1e-5)
        np.testing.assert_allclose(mesh['vertices'].max(axis=0),[1080,2030,38],rtol=0,atol=1e-5)
        edges=np.sort(np.concatenate([mesh['faces'][:,[0,1]],mesh['faces'][:,[1,2]],mesh['faces'][:,[2,0]]]),axis=1)
        self.assertTrue(np.all(np.unique(edges,axis=0,return_counts=True)[1]==2))
        self.assertGreater(mesh['volumeM3'],15000)
        self.assertLess(mesh['volumeM3'],19200)

if __name__=='__main__':unittest.main()
