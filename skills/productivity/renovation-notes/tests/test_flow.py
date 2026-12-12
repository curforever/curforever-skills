import copy, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from flow import execute, restore, inspect, text, Conflict
from migrate import make_demo
from localbook import LocalBook

def example():
    return dict(url='https://www.bilibili.com/video/BV1234567890?p=1',
                status='ready',title='案例',author='甲',note_id='123',
                transcript='00:00:00 - 00:01:05 显色指数是为了还原颜色；材料到场时核对型号；核对封板时机。')
def change(**kw):
    row=dict(kind='refine',where='客厅/灯',before='显色指数 ≥95',
             after='**显色指数** ≥95（还原颜色）',quote='显色指数是为了还原颜色',
             time='00:00:00 - 00:01:05')
    row.update(kw)
    return row

class FlowTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        p=self.root/'demo.xlsx'
        make_demo(p)
        self.b=LocalBook(p)
        self.src=example()
        self.base=inspect(self.b)['revision']
    def runplan(self, items, commit=True):
        return execute(self.b,self.root,self.src,dict(revision=self.base,items=items),commit)
    def cell(self,a1,sheet='装修'):
        return text(self.b.read(sheet,a1)[0][0])

    def test_preview_repeat_restore(self):
        self.runplan([change()],False)
        self.assertEqual(self.cell('E2'),'显色指数 ≥95')
        first=self.runplan([change()])
        self.assertIn('还原颜色',self.cell('E2'))
        self.assertEqual(self.runplan([change()])['status'],'duplicate')
        self.assertTrue(self.cell('A2','视频来源'))
        self.assertFalse(self.cell('A3','视频来源'))
        self.assertIn('还原颜色',self.cell('G2','更新记录'))
        restore(self.b,self.root,first['batch'], True)
        self.assertEqual(self.cell('E2'),'显色指数 ≥95')
    def test_manual_edit_before(self):
        self.b.write('装修','E2',[['改过']])
        with self.assertRaises(Conflict): self.runplan([change()])
        self.assertEqual(self.cell('E2'),'改过')
    def test_manual_edit_after(self):
        r=self.runplan([change()])
        self.b.write('装修','E2',[['用户修改']])
        with self.assertRaises(Conflict): restore(self.b,self.root,r['batch'],True)
        self.assertEqual(self.cell('E2'),'用户修改')
    def test_no_hallucinations(self):
        for x in [change(after='**显色指数** ≥90'),change(quote='无证据'),change(time='00:00:23'),change(after='=SUM(C2:C9)'),change(where='预算下限')]:
            with self.assertRaises((ValueError,Conflict)): self.runplan([x])
    def test_empty(self):
        self.assertEqual(self.runplan([])['status'],'no_change')
        self.assertFalse(self.cell('A2','更新记录'))
    def test_markdown_evidence(self):
        self.src['transcript']+='**95以上** 的显色指数'
        self.assertEqual(self.runplan([change(quote='**95以上** 的显色指数')],False)['would_be'],'done')
        with self.assertRaises(ValueError): self.runplan([change(quote='****')])
    def test_no_reversal(self):
        with self.assertRaises(ValueError):
            self.runplan([change(after='**显色指数** 不推荐 ≥95')])
    def test_exact_approval(self):
        c=change(kind='review',reason='存在分歧',after='**显色指数** ≥90',quote='')
        self.runplan([c])
        proposal={'items':[change(after='**显色指数** ≥91')],'revision':self.base}
        with self.assertRaises(Conflict):
            execute(self.b,self.root,self.src,proposal,True,True)
        proposal['items'][0]['after']='**显色指数** ≥90'
        self.assertEqual(execute(self.b,self.root,self.src,proposal,True,True)['status'],'done')
    def test_different_workbook(self):
        import shutil
        job=self.runplan([change()])
        other=self.root/'copy.xlsx'
        shutil.copyfile(self.b.path,other)
        with self.assertRaises(Conflict): restore(LocalBook(other),self.root,job['batch'],True)
    def test_anchor_check(self):
        self.runplan([change()])
        self.b.write('视频来源','D2',[[[dict(type="url",text=self.src['url'],link="https://example.com/")]]])
        with self.assertRaises(Conflict): self.runplan([change()])
    def test_pending(self):
        c=change(kind='review',reason='待核对',after='调整',quote='')
        self.assertEqual(self.runplan([c])['status'],'review')
        self.assertEqual(self.cell('E2'),'显色指数 ≥95')
    def test_after_write_failure(self):
        orig=self.b.write
        def cut(sid,addr,rows):
            orig(sid,addr,rows)
            if sid=='装修': raise RuntimeError('network')
        self.b.write=cut
        with self.assertRaises(RuntimeError): self.runplan([change()])
        self.b.write=orig
        result=self.runplan([change()])
        self.assertEqual(result['status'],'done')
        self.assertEqual(self.cell('E2').count('还原颜色'),1)
    def test_group(self):
        c=change(kind='add',where='防范在先',before='',after='**到场** 核对型号',quote='到场时核对型号')
        self.runplan([c])
        self.assertEqual(self.cell('E8'),'到场 核对型号')
    def test_add_same_cell(self):
        new=change(kind='add',before='',after='**到场** 核对型号',quote='到场时核对型号')
        self.runplan([change(),new])
        self.assertEqual(self.cell('E2'),'显色指数 ≥95（还原颜色）\n到场 核对型号')
    def test_creation(self):
        self.runplan([change(kind='new',where='客厅/灯带',before='')])
        self.assertEqual(self.cell('B3'),'灯带')
        self.assertFalse(self.cell('D3'))
        self.assertEqual(self.cell('C4'),'=SUM(C2:C3)')
