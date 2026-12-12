import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from evidence import evaluate


def source(i, **overrides):
    return dict(dict(url=f'https://p{i%2}.example/post/{i}', platform=f'P{i%2}',
                     author=f'a{i}', origin=f't{i}', access='full', kind='experience',
                     risk='clear', side='support'), **overrides)


def trial(*rows, **checks):
    return evaluate(dict(claim='甲口味冰镇后清爽', sources=list(rows),
                         checks=dict(dict(reverse=True, current=True, conflict_resolved=True,
                                          robust=True), **checks)))


class TestEvidence(unittest.TestCase):
    def test_ceiling(self):
        self.assertEqual(trial(*map(source, range(3)))['ceiling'], '高')
        self.assertEqual(trial(*map(source, (0,2,4)))['ceiling'], '中')
        for field in ['reverse', 'current','conflict_resolved','robust']:
            self.assertNotEqual(trial(*map(source, range(3)), **{field:False})['ceiling'],'高')

    def test_no_advertising_or_inferred_reviews(self):
        for change in [dict(risk='ad'), dict(risk='high'), dict(risk='mild'),
                       dict(access='snippet'), dict(kind='official'),dict(author=''),
                       dict(kind='summary'),dict(side='neutral')]:
            r=trial(source(0),source(1),source(2,**change))
            self.assertEqual(r['independent'], 2, change)
        self.assertEqual(trial(*[source(i,kind='opinion') for i in range(5)])['ceiling'], '低')

    def test_same_source(self):
        r=trial(source(0), source(1,author='a0'), source(2,origin='t1'))
        self.assertEqual(r['independent'],1)
        r=trial(source(0),source(1,url='https://p0.example/post/0?utm_source=x#part'),source(2))
        self.assertEqual(r['independent'],2)

    def test_no_double_vote_on_one_discussion(self):
        r=trial(source(0),source(1,origin='t0'),source(2,origin='t0'))
        self.assertEqual(r['independent'],1)

    def test_ad_cannot_reappear_as_clean_copy(self):
        for level in ('ad','high'):
            for duplicate in (dict(origin='t0'),dict(url='https://p0.example/post/0?src=x')):
                result=trial(source(0,risk=level),source(1,**duplicate),source(2),source(3))
                self.assertEqual(result['ceiling'],'中')
                self.assertEqual(result['independent'],2)

    def test_same_author_can_report_different_unrelated_items(self):
        r=trial(source(0,risk='ad'),source(1,author='a0'),source(2))
        self.assertEqual(r['independent'],2)

    def test_unknown_values_do_not_join_unrelated_origins(self):
        for value in ('unknown','未知','?','匿名'):
            r=trial(source(0),source(1),source(2,origin='t0',author=value,access='snippet'),
                    source(3,origin='t1',author=value,access='snippet'))
            self.assertEqual(r['independent'],2)

    def test_counterclaim(self):
        r=trial(source(0),source(1),source(2),source(3,side='against'),conflict_resolved=False)
        self.assertEqual(r['counter'],1)
        self.assertNotEqual(r['ceiling'],'高')

    def test_missing_and_bad_input(self):
        self.assertEqual(trial()['ceiling'],'低')
        self.assertEqual(trial(source(0,url='javascript:void(0)'))['independent'],0)
        with self.assertRaises(ValueError):
            evaluate({'claim':'','sources':[]})
        self.assertNotEqual(trial(source(0),source(1),source(2),robust='false')['ceiling'],'高')
