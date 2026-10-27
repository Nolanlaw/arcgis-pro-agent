"""Targeted semantic mutations in memory; never edits code used by live workers."""
import importlib.util,io,json,sys,types,unittest
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path[:0]=[str(root/'src'),str(root/'python_libs')]
source=(root/'src/model_products.py').read_text(encoding='utf-8');reports=[]
mutants=[('terrain-north-south','(extent[3]-xyz[:,1])','(xyz[:,1]-extent[1])','test_terrain_rows_use_north_to_south_order_and_nodata_is_excluded'),
         ('mesh-xyz-order','vertices[:,::-1]+np.asarray','vertices+np.asarray','test_reused_marching_cubes_returns_closed_world_xyz_mesh'),
         ('large-class-byte-wrap',"output[codes==unit['id']]=index","output[codes==unit['id']]=unit['id']",'test_native_voxel_byte_codes_preserve_large_scientific_unit_ids')]
for name,old,new,test in mutants:
    assert source.count(old)==1,'Review changed mutation anchor'
    module=types.ModuleType('model_products');exec(compile(source.replace(old,new),str(root/'src/model_products.py'),'exec'),module.__dict__);sys.modules['model_products']=module
    spec=importlib.util.spec_from_file_location('mutated_product_tests',root/'tests/test_model_products.py');tests=importlib.util.module_from_spec(spec);spec.loader.exec_module(tests)
    result=unittest.TextTestRunner(stream=io.StringIO()).run(unittest.TestSuite([tests.ProductsTests(test)]))
    assert not result.wasSuccessful(),'Mutation survived: '+name
    reports.append({'mutation':name,'test':test,'caught':True,'failures':len(result.failures),'errors':len(result.errors)})
output=root/'work/structural-v2/product-mutations.json';output.write_text(json.dumps(reports,indent=2),encoding='utf-8');print(json.dumps(reports))
