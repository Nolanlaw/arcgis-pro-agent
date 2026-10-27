import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from geology import validate_spec, classify_values, merge_contact_document


def example():
    return {'wkid':26909, 'verticalDatum':'UNKNOWN', 'units':'m', 'scalarUnit':'m', 'bounds':[[0,0,0],[100,100,100]], 'grid':[10,10,10],
            'contacts':[{'x':x,'y':y,'z':z,'value':z} for x,y,z in [(20,20,20),(80,20,20),(20,80,80),(80,80,80)]],
            'classes':[{'id':1,'name':'lower','min':0,'max':50},{'id':2,'name':'upper','min':50,'max':100}]}


class GeologyContractTests(unittest.TestCase):
    def test_classes_are_half_open_and_unclassified_is_not_a_formation(self):
        self.assertEqual(classify_values([-1, 0, 49.99, 50, 99, 100], example()['classes']), [-9999, 1, 1, 2, 2, -9999])

    def test_overlap_unknown_units_and_bad_domains_are_rejected(self):
        changes = [lambda s:s.update(units='ft'), lambda s:s.update(verticalDatum=''), lambda s:s.update(scalarUnit=''),
                   lambda s:s.update(bounds=[[0,0,0],[0,100,100]]), lambda s:s.update(grid=[1,10,10]),
                   lambda s:s['classes'][1].update(min=49), lambda s:s['contacts'][0].update(z=101)]
        for change in changes:
            spec = example(); change(spec)
            with self.assertRaises(ValueError): validate_spec(spec)

    def test_explicit_valid_spec_is_accepted(self):
        validate_spec(example())

    def test_drillhole_contacts_require_matching_crs_units_and_vertical_reference(self):
        source={'coordinateMetadata':{'wkid':26909,'units':'m','vertical_datum':'UNKNOWN'},'contacts':[{'x':50,'y':50,'z':50,'value':50,'hole_id':'A'}]}
        merged=merge_contact_document(example(),source)
        self.assertEqual(len(merged['contacts']),5)
        self.assertEqual(merged['contacts'][-1]['hole_id'],'A')
        for key,value in [('wkid',4326),('units','ft'),('vertical_datum','different')]:
            bad=copy.deepcopy(source);bad['coordinateMetadata'][key]=value
            with self.assertRaises(ValueError):merge_contact_document(example(),bad)


if __name__ == '__main__': unittest.main()
