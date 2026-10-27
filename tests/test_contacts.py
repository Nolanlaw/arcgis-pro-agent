import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from contacts import extract_contacts


def interval(hole,a,b,rock):
    return {'hole_id':hole,'from':a,'to':b,'lithology':rock,'start':[10,20,100-a,a],'end':[10,20,100-b,b]}


class ContactsTests(unittest.TestCase):
    def test_only_mapped_and_contiguous_observed_transitions_become_contacts(self):
        rows=[interval('A',0,50,'upper'),interval('A',50,100,'lower'),interval('B',0,40,'upper'),interval('B',50,100,'lower'),interval('C',0,50,'unknown'),interval('C',50,100,'lower')]
        result=extract_contacts(rows,[{'above':'upper','below':'lower','value':50}])
        self.assertEqual(len(result['contacts']),1)
        self.assertEqual(result['contacts'][0]['hole_id'],'A')
        self.assertEqual([result['contacts'][0][k] for k in ('x','y','z','value','depth')],[10,20,50,50,50])
        self.assertEqual({x['hole_id'] for x in result['issues']},{'B','C'})

    def test_inconsistent_geometry_never_produces_a_contact(self):
        rows=[interval('A',0,50,'upper'),interval('A',50,100,'lower')]
        rows[1]['start'][0]+=1
        result=extract_contacts(rows,[{'above':'upper','below':'lower','value':50}])
        self.assertEqual(result['contacts'],[])
        self.assertEqual(result['issues'][0]['reason'],'geometry_mismatch')

    def test_ambiguous_rules_and_overlapping_intervals_are_rejected(self):
        rows=[interval('A',0,50,'upper'),interval('A',40,100,'lower')]
        with self.assertRaises(ValueError):extract_contacts(rows,[{'above':'upper','below':'lower','value':50}])
        with self.assertRaises(ValueError):extract_contacts([], [{'above':'upper','below':'lower','value':50},{'above':'upper','below':'lower','value':60}])


if __name__=='__main__':unittest.main()
