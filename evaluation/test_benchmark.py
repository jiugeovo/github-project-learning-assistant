import unittest
from benchmark import load_suite,recall_at_10,score_review,citation_valid
class Metrics(unittest.TestCase):
 def test_pins(self):self.assertEqual(len(load_suite()[0]['cases']),10)
 def test_no_answer(self):self.assertIsNone(recall_at_10([],[]))
 def test_partial(self):self.assertEqual(recall_at_10([dict(path='a',start_line=1,end_line=2)],[dict(path='a',start_line=1,end_line=1)]),0)
 def test_union(self):self.assertEqual(recall_at_10([dict(path='a',start_line=1,end_line=2)],[dict(path='a',start_line=1,end_line=1),dict(path='a',start_line=2,end_line=2)]),1)
 def test_path(self):self.assertEqual(recall_at_10([dict(path='a',start_line=1,end_line=1)],[dict(path='b',start_line=1,end_line=1)]),0)
 def test_top10(self):self.assertEqual(recall_at_10([dict(path='a',start_line=1,end_line=1)],[dict(path='b',start_line=1,end_line=1)]*10+[dict(path='a',start_line=1,end_line=1)]),0)
 def test_unreviewed(self):self.assertIsNone(score_review(dict(claims=[dict(citations=[dict(path='a',start_line=1,end_line=1)])]),[dict(path='a',content='x')])['citation_accuracy'])
 def test_false_claim(self):
  r=score_review(dict(claims=[dict(supported=False,citations=[dict(path='a',start_line=1,end_line=1)])]),[dict(path='a',content='x')]);self.assertEqual(r['citation_accuracy'],0);self.assertEqual(r['citation_validity'],1)
 def test_empty(self):self.assertIsNone(score_review({},[])['citation_accuracy'])
 def test_invalid_lines(self):
  self.assertFalse(citation_valid(dict(path='a',start_line=1,end_line=2),[dict(path='a',content='x')]))
  self.assertFalse(citation_valid(dict(path='a',start_line=True,end_line=1),[dict(path='a',content='x')]))
if __name__=='__main__':unittest.main()
