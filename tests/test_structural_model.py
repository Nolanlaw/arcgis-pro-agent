"""Analytical structural expectations, using the real installed modeling library."""
import copy
import math
from pathlib import Path
import sys
import unittest
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'python_libs')]
from structural_model import validate_structural_spec, solve_structural_model, evaluate_structural, check_validation_points


def base(series):
    return {'wkid':26909,'units':'m','verticalDatum':'SYNTHETIC','bounds':[[0,0,0],[100,100,100]],'grid':[10,10,10],'nelements':5000,'series':series,'faults':[]}


def layer(name,unit_id,fn=lambda x,y,z:z):
    return {'name':name,'scalarUnit':'m','contacts':[{'x':x,'y':y,'z':z,'value':fn(x,y,z)} for x in (20,80) for y in (20,80) for z in (20,80)],
            'classes':[{'id':unit_id,'name':name,'min':-100,'max':200}],'faults':[]}


class StructuralTests(unittest.TestCase):
    def test_fault_jump_survives_realistic_utm_coordinates_and_nonzero_elevation_origin(self):
        shift=np.array([500000.,7000000.,1000.]);series=layer('S',1);series['faults']=['F']
        series['contacts']=[{'x':x+shift[0],'y':y+shift[1],'z':z+shift[2]-(10 if x>50 else 0),'value':z} for x in (20,35,65,80) for y in (20,50,80) for z in (20,80)]
        spec=base([series]);spec['bounds']=[shift.tolist(),(shift+100).tolist()]
        spec['faults']=[{'name':'F','displacement':10,'center':(shift+50).tolist(),'normal':[1,0,0],'slip':[0,0,1],'axes':[200,200,200],'profile':'constant_hanging_wall',
            'surfacePoints':[{'x':50+shift[0],'y':y+shift[1],'z':z+shift[2]} for y in (20,50,80) for z in (20,50,80)],'affectedBy':[]}]
        _,features,_=solve_structural_model(spec)
        world=np.array([[49,50,40],[51,50,40]],float)+shift
        np.testing.assert_allclose(evaluate_structural(spec,features,world)['fields']['S'],[40,50],atol=.5,rtol=0)

    def test_withheld_validation_is_not_used_as_a_fitting_constraint(self):
        spec=base([layer('S',1)])
        spec['series'][0]['validationPoints']=[{'x':50,'y':50,'z':40,'value':90,'tolerance':1}]
        _,features,_=solve_structural_model(spec)
        with self.assertRaisesRegex(ValueError,'VALIDATION_FAILED'):check_validation_points(spec,features)
        self.assertAlmostEqual(float(features['S'].evaluate_value(np.array([[50,50,40.]]))[0]),40,delta=.1)

    def test_onlap_uses_its_explicit_opposite_scalar_halfspace(self):
        young=layer('young',2);young['unconformity']={'kind':'onlap','value':50}
        spec=base([layer('old',1),young]);_,features,_=solve_structural_model(spec)
        self.assertEqual(evaluate_structural(spec,features,np.array([[25,50,25],[25,50,75]],float))['unitIds'].tolist(),[2,1])

    def test_two_fault_chronology_restores_both_independently_observed_offsets(self):
        series=layer('S',1);series['faults']=['Fy','Fx']
        series['contacts']=[{'x':x,'y':y,'z':z-(10 if x>50 else 0)-(5 if y>50 else 0),'value':z} for x in (20,80) for y in (20,80) for z in (20,80)]
        spec=base([series]);spec['faults']=[
            {'name':'Fy','displacement':5,'center':[50,50,50],'normal':[0,1,0],'slip':[0,0,1],'axes':[200,200,200],'profile':'constant_hanging_wall','surfacePoints':[{'x':x,'y':50,'z':z} for x in (20,50,80) for z in (20,50,80)],'affectedBy':[]},
            {'name':'Fx','displacement':10,'center':[50,50,50],'normal':[1,0,0],'slip':[0,0,1],'axes':[200,200,200],'profile':'constant_hanging_wall','surfacePoints':[{'x':50,'y':y,'z':z} for y in (20,50,80) for z in (20,50,80)],'affectedBy':['Fy']}]
        _,features,_=solve_structural_model(spec)
        np.testing.assert_allclose(evaluate_structural(spec,features,np.array([[25,25,40],[75,25,40],[25,75,40],[75,75,40]],float))['fields']['S'],[40,50,45,55],atol=.2,rtol=0)

    def test_two_series_have_global_unique_unit_ids_and_explicit_fault_relations(self):
        s=base([layer('old',1),layer('young',2)])
        validate_structural_spec(s)
        bad=copy.deepcopy(s);bad['series'][1]['classes'][0]['id']=1
        with self.assertRaises(ValueError):validate_structural_spec(bad)
        bad=copy.deepcopy(s);bad['series'][1]['faults']=['unknown']
        with self.assertRaises(ValueError):validate_structural_spec(bad)

    def test_erosional_unconformity_cuts_older_tilted_series_at_the_younger_surface(self):
        old=layer('old',1,lambda x,y,z:z+0.25*x)
        young=layer('young',2);young['classes'][0].update(min=50,max=100);young['unconformity']={'kind':'erosional','value':50}
        model,features,faults=solve_structural_model(base([old,young]))
        result=evaluate_structural(base([old,young]),features,np.array([[25,50,25],[25,50,45],[25,50,75]],float))
        self.assertEqual(result['unitIds'].tolist(),[1,1,2])
        self.assertTrue(np.isnan(result['fields']['old'][2]))
        self.assertTrue(np.isnan(result['fields']['young'][0]))

    def test_constant_hanging_wall_fault_restores_ten_metres_and_offsets_the_scalar(self):
        series=layer('S',1)
        series['contacts']=[{'x':x,'y':y,'z':z-(10 if x>50 else 0),'value':z} for x in (20,35,65,80) for y in (20,80) for z in (20,80)]
        series['faults']=['F']
        spec=base([series]);spec['faults']=[{'name':'F','displacement':10,'center':[50,50,50],'normal':[1,0,0],'slip':[0,0,1],'axes':[200,200,200],
           'profile':'constant_hanging_wall','surfacePoints':[{'x':50,'y':y,'z':z} for y in (20,50,80) for z in (20,50,80)],'affectedBy':[]}]
        model,features,faults=solve_structural_model(spec)
        pts=np.array([[25,50,40],[75,50,40]],float)
        np.testing.assert_allclose(faults['F'].apply_to_points(pts),[[25,50,40],[75,50,50]],atol=0.2,rtol=0)
        np.testing.assert_allclose(evaluate_structural(spec,features,pts)['fields']['S'],[40,50],atol=1,rtol=0)
        bad=copy.deepcopy(spec);bad['faults'][0]['slip']=[1,0,0]
        with self.assertRaises(ValueError):validate_structural_spec(bad)

    def test_observed_fold_constraints_recover_held_out_crest_and_trough(self):
        series=layer('folded',1)
        series['contacts']=[{'x':x,'y':y,'z':v+10*math.sin(2*math.pi*x/100),'value':v} for x in range(10,100,10) for y in (20,80) for v in (20,50,80)]
        series['orientations']=[{'x':x,'y':50,'z':50,'nx':-0.2*math.pi*math.cos(2*math.pi*x/100),'ny':0,'nz':1} for x in range(10,100,10)]
        series['interpolation']={'regularisation':0.1}
        spec=base([series]);spec['nelements']=10000
        _,features,_=solve_structural_model(spec)
        values=evaluate_structural(spec,features,np.array([[25,50,50],[75,50,50]],float))['fields']['folded']
        np.testing.assert_allclose(values,[40,60],atol=1,rtol=0)


if __name__=='__main__':unittest.main()
