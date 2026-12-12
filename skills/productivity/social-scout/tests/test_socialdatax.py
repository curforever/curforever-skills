import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import socialdatax as s


class Budget(unittest.TestCase):
    def setUp(self):
        self.action='xhs-search'
        self.spec={'paths':{}}
        for path,method,cost,unit in [(s.BALANCE,'get',0,'query'),(s.PATHS[self.action],'post',10,'request')]:
            self.spec['paths'][s.PREFIX+path]={method:{'x-socialdatax-cost-points':cost,
                                                      'x-socialdatax-cost-unit':unit}}

    def test_prices(self):
        for cost in (11,'10',None,9):
            self.spec['paths'][s.PREFIX+s.PATHS[self.action]]['post']['x-socialdatax-cost-points']=cost
            with patch.object(s,'request',return_value=self.spec), patch.object(s,'win_key') as key:
                with self.assertRaises(s.Stop):
                    s.query(self.action,{},100,50,10)
                key.assert_not_called()

    def test_no_permission_or_no_budget(self):
        with patch.object(s,'request') as req:
            for args in ((100,50,None),(100,None,10),(50,50,10),(10,-1,10),(99,90,10)):
                with self.assertRaises(s.Stop):
                    s.query(self.action,{},*args)
            req.assert_not_called()

    def test_changed_balance(self):
        with patch.object(s,'win_key',return_value='fixture'),patch.object(s,'request',side_effect=[self.spec,{'balance':90}]) as req:
            with self.assertRaisesRegex(s.Stop,'BALANCE_CHANGED'):
                s.query(self.action,{},100,50,10)
            self.assertEqual(req.call_count,2)

    def test_no_replay_on_timeout(self):
        seq=[self.spec,{'balance':100},s.Stop('TIMEOUT'),{'balance':90}]
        with patch.object(s,'win_key',return_value='fixture'),patch.object(s,'request',side_effect=seq) as req:
            with self.assertRaisesRegex(s.Stop,'TIMEOUT_BALANCE_90'):
                s.query(self.action,{},100,50,10)
            self.assertEqual(sum(t.args[0] in s.PATHS.values() for t in req.call_args_list),1)

    def test_last_page_can_finish_at_floor(self):
        seq=[self.spec,{'balance':60},{'items':[],'points':{'cost':10,'balance':50},'next_page_token':'private'}]
        with patch.object(s,'win_key',return_value='fixture'),patch.object(s,'request',side_effect=seq) as req:
            r=s.query(self.action,{},60,50,10)
            self.assertEqual(r['balance'],50)
            self.assertTrue(r['another_page'])
            self.assertNotIn('private',str(r))
            self.assertEqual(req.call_count,3)

    def test_projection(self):
        item=dict(content='12345678910 正文 https://example.test/?key=private',author={'user_id':'private'},
                  like_count=0,ip_location='private',is_ad=False)
        r=s.project({'items':[item,item,{}]})
        self.assertNotIn('private',str(r))
        self.assertNotIn('12345678910',str(r))
        self.assertEqual(r['field_counts']['like_count'],2)
        self.assertEqual(r['items'][0]['page_author'],r['items'][1]['page_author'])

    def test_scope(self):
        for name,value in [('wechat-comments','https://example.test/sph/x123'),
                           ('xhs-search','https://example.test'),('douyin-replies','1')]:
            with self.assertRaises(s.Stop):
                s.arguments(name,value)
        with self.assertRaises(s.Stop):
            s.request('other',key='fixture')

    def test_reply_has_same_object_and_parent(self):
        parent='2'*19
        item='3'*19
        self.assertEqual(s.arguments('douyin-replies',item,parent),
                         {'aweme_id':item,'comment_id':parent})
        with self.assertRaises(s.Stop):
            s.arguments('douyin-replies',item)
        self.assertEqual(s.arguments('xhs-replies','a'*24,'b'*24),
                         {'note_id':'a'*24,'comment_id':'b'*24})

    def test_response_mismatch_stops(self):
        seq=[self.spec,{'balance':60},{'items':[],'points':{'cost':10,'balance':49}}]
        with patch.object(s,'win_key',return_value='fixture'),patch.object(s,'request',side_effect=seq) as req:
            with self.assertRaisesRegex(s.Stop,'CHECK_SPEND_NO_RETRY'):
                s.query(self.action,{},60,50,10)
            self.assertEqual(req.call_count,3)

    def test_not_free_no_key(self):
        self.spec['paths'][s.PREFIX+s.BALANCE]['get']['x-socialdatax-cost-points']=1
        with patch.object(s,'request',return_value=self.spec),patch.object(s,'win_key') as key:
            with self.assertRaises(s.Stop):
                s.query(self.action,{},100,50,10)
            key.assert_not_called()

    def test_reject_redirects(self):
        with patch.object(s.http.client,'HTTPSConnection') as https:
            conn=https.return_value
            conn.getresponse.return_value.status=302
            with self.assertRaisesRegex(s.Stop,'HTTP_302'):
                s.request(s.BALANCE,key='fixture')
            self.assertEqual(https.call_count,1)
            self.assertEqual(https.call_args.args[0],'mcp.socialdatax.com')
            self.assertEqual(conn.request.call_count,1)
