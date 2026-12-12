import io, os, sys, unittest, tempfile, json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from notes import run
from migrate import make_demo

class CLITests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(tmp.cleanup)
        p=Path(tmp.name)
        env=patch.dict(os.environ,RENOVATION_HOME=str(p/'profile'))
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('RENOVATION_LIBRARY',None)
        self.url='https://www.bilibili.com/video/BV1234567890'
        self.opts=['--local',str(p/'local.xlsx')]
        make_demo(self.opts[1])
        self.library=p/'library'
        self.library.mkdir()
        self.export=self.library/'a.md'
        self.export.write_text('# 测试\n## 元信息\n- 来源链接：'+self.url+'\n## 原文全文\n有效原文',encoding='utf8')
        run(['library',str(self.library)])
    def test_preview_apply(self):
        with patch('aihaoji.fetch',side_effect=AssertionError):
            data=run(['prepare',self.url,*self.opts])
        self.assertEqual(data['source']['transcript'],'有效原文')
        plan=self.library/'changes.json'
        plan.write_text(json.dumps(dict(job=data['job'],revision=data['revision'],items=[])))
        args=['apply',str(plan),*self.opts]
        self.assertEqual(run(args)['status'],'preview')
        self.assertEqual(run(args+['--commit'])['status'],'no_change')
        self.assertEqual(run(['prepare',self.url,*self.opts])['status'],'duplicate')
    def test_reject_mismatched_export(self):
        with self.assertRaises(ValueError): run(['prepare',self.url+'?p=2',*self.opts,'--export',str(self.export)])
    def test_ambiguous(self):
        (self.library/'b.md').write_text(self.export.read_text(encoding='utf8')+'x',encoding='utf8')
        with self.assertRaises(ValueError): run(['prepare',self.url,*self.opts])
    def test_no_submit_on_preview(self):
        with patch('aihaoji.fetch',return_value={'status':'missing'}) as m, patch('settings.ai_key',return_value='dummy'):
            run(['prepare',self.url+'?p=2',*self.opts,'--api'])
            self.assertFalse(m.call_args.kwargs['create'])

    def test_no_implicit_credentials_and_no_web_creation(self):
        with patch('settings.ai_key',side_effect=AssertionError), patch('aihaoji.fetch',side_effect=AssertionError):
            url=self.url+'?p=2'
            pending=run(['prepare',url,*self.opts])
            self.assertEqual(pending['status'],'needs_web_note')
            self.assertFalse(pending['web_task']['may_submit'])
            for flags in (['--create'], ['--api','--create'], ['--api','--web-note','-'],
                          ['--export',str(self.export),'--web-note','-']):
                with self.subTest(flags=flags), self.assertRaises(ValueError):
                    run(['prepare',url,*self.opts,*flags])
            with self.assertRaises(ValueError):
                run(['prepare',url,'--create'])

    def test_web_import_and_duplicate_across_cache(self):
        url=self.url+'?p=2'
        item=dict(title='样例',source_url=url+'&tracking=x',note_id='Ab_1',transcript='涂料',complete=True)
        args=['prepare',url,*self.opts]
        with patch('settings.ai_key',side_effect=AssertionError), patch('aihaoji.fetch',side_effect=AssertionError):
            task=run(['web-task',url,'--begin'])
            run(['web-task',url,'--submitted','--attempt',task['attempt']])
            with patch('sys.stdin',io.StringIO(json.dumps(item))):
                data=run([*args,'--web-note','-'])
            self.assertEqual(data['source']['url'],url)
            self.assertEqual(data['source']['note_id'],'Ab_1')
            self.assertEqual(run(['web-task',url,'--status'])['status'],'ready')
            self.assertEqual(run(args)['job'],data['job'])
            from localbook import LocalBook
            book=LocalBook(self.opts[1])
            book._spreadsheet='target'
            with patch('owner.configured_book',return_value=book):
                self.assertEqual(run(['prepare',url])['job'],data['job'])
            with self.assertRaises(RuntimeError): run(['web-task',url,'--begin'])
            with self.assertRaises(ValueError): run(['prepare',url,'--offline','--api'])
            source_file=self.library/'snippet.json'
            source_file.write_text(json.dumps(item),encoding='utf8')
            self.assertEqual(run([*args,'--web-note',str(source_file)])['job'],data['job'])
            with self.assertRaises(ValueError):
                run(['prepare',self.url,*self.opts,'--web-note',str(source_file)])

    def test_mismatch_keeps_ambiguous_task_locked(self):
        url=self.url+'?p=2'
        run(['web-task',url,'--begin'])
        item=dict(title='样例',source_url=self.url,transcript='其他分 P',complete=True)
        with patch('sys.stdin',io.StringIO(json.dumps(item))),self.assertRaises(ValueError):
            run(['prepare',url,*self.opts,'--web-note','-'])
        self.assertEqual(run(['web-task',url,'--status'])['status'],'reserved')
        with self.assertRaises(RuntimeError): run(['web-task',url,'--begin'])

    def test_existing_web_task_also_blocks_paid_api(self):
        url=self.url+'?p=2'
        run(['web-task',url,'--begin'])
        from localbook import LocalBook
        book=LocalBook(self.opts[1])
        book._spreadsheet='dummy'
        with patch('owner.configured_book',return_value=book), patch('aihaoji.fetch',side_effect=AssertionError), \
                patch('settings.ai_key',return_value='dummy'), self.assertRaises(RuntimeError):
            run(['prepare',url,'--api','--create'])

    def test_paid_api_requires_opt_in_then_recheck_without_recreating(self):
        from localbook import LocalBook
        url=self.url+'?p=2'
        book=LocalBook(self.opts[1])
        book._spreadsheet='dummy'
        with patch('owner.configured_book',return_value=book), patch('settings.ai_key',return_value='dummy'), \
                patch('aihaoji.fetch',return_value={'status':'pending'}) as fetch:
            run(['prepare',url,'--api','--create'])
            self.assertTrue(fetch.call_args.kwargs['create'])
            with self.assertRaises(RuntimeError): run(['web-task',url,'--begin'])
            with self.assertRaises(RuntimeError): run(['prepare',url,'--api','--create'])
            self.assertEqual(fetch.call_count,1)
            run(['prepare',url,'--api'])
            self.assertFalse(fetch.call_args.kwargs['create'])

    def test_conflicting_cache_requires_explicit_choice(self):
        for n in ('a','b'):
            file=self.library/f'{n}.json'
            item=dict(title='样例',source_url=self.url,transcript=n,complete=True)
            file.write_text(json.dumps(item),encoding='utf8')
            run(['prepare',self.url,*self.opts,'--web-note',str(file)])
        with self.assertRaises(ValueError): run(['prepare',self.url,*self.opts])
    def test_offline_never_connects_or_modifies_baseline(self):
        base=Path(os.environ['RENOVATION_HOME'])/'baseline.xlsx'
        content=Path(self.opts[1]).read_bytes()
        base.write_bytes(content)
        with patch('aihaoji.fetch',side_effect=AssertionError),patch('aihaoji._redirect',side_effect=AssertionError), \
                patch('owner.configured_book',side_effect=AssertionError):
            data=run(['prepare',self.url,'--offline'])
            self.assertEqual(data['status'],'ready')
            self.assertEqual(run(['prepare',self.url+'?p=2','--offline'])['status'],'needs_web_note')
            plan=self.library/'plan.json'
            plan.write_text(json.dumps(dict(job=data['job'],revision=data['revision'],items=[])))
            self.assertEqual(run(['apply',str(plan),'--offline'])['status'],'preview')
            with self.assertRaises(RuntimeError): run(['prepare','https://b23.tv/demo','--offline'])
            with self.assertRaises(ValueError): run(['prepare',self.url,'--offline','--create'])
            with self.assertRaises(ValueError): run(['apply',str(plan),'--offline','--commit'])
            with self.assertRaises(ValueError): run(['apply',str(plan),'--local',str(base),'--commit'])
        self.assertEqual(base.read_bytes(),content)
