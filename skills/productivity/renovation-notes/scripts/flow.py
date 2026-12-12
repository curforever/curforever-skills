"""Compile once. Verify each write against its preimage, including partial retries."""
import json
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from aihaoji import _lock, _save, canonical
from grid import (MAIN, SOURCE, LOG, GROUPS, Conflict, compact, digest, inspect, load,
                  matrix, plain, snapshot, text, transaction)


def _safe(v):
    s = str(v)
    if s.lstrip().startswith(('=','+','-','@')):
        return [{"type":"text","text":s}]
    return s


def _url(s):
    return [{"type":"url","link":s,"text":s}]


def _now():
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def prior(tables,url):
    for row in reversed(tables[SOURCE][1:]):
        if text(row[0])==url.split('/')[-1]:
            if not _matches_link(row[3],url): raise Conflict('来源地址与视频标识不一致')
            return plain(row)


def _matches_link(cell,expected):
    if isinstance(cell,list) and len(cell)==1: cell=cell[0]
    if isinstance(cell,dict): return cell.get('link')==expected
    return cell==expected


def _identity(book,tabs):
    key=str(book.path.resolve()) if hasattr(book,'path') else book._base
    return digest([key,sorted((k,s['sheet_id']) for k,s in tabs.items())])


def _aux(tables,changes,src,batch,stamp,status,undo=False):
    url = src["url"]
    key = url.split('/')[-1]
    names={'new':'新增物品','refine':'补充','add':'新增','review':'待确认','skip':'跳过'}
    source_table = tables[SOURCE]
    def label(c):
        topic=re.split(r'[\s：:（【]',c['after'] or c['before'])[0][:28]
        return c['where']+(' · '+topic if topic else '')
    where = list(dict.fromkeys(label(c) for c in changes))
    ranges = list(dict.fromkeys(label(c)+' '+c['time'] for c in changes if c['time']))
    record = [key,_safe(src["title"]),_safe(src.get("author","")),_url(url),
              _safe(src.get('note_id','')),_safe('\n'.join(where)),_safe('\n'.join(ranges)),
              status,batch,stamp]
    result=[]
    for i,c in enumerate(changes):
        if c['kind']=='skip': continue
        ident=digest([batch,i,c["where"]])[:16]
        old,new=c['before'],c['after']
        row=[batch,stamp,key,c['where'],names[c['kind']],old,new,c['reason'],
             '待确认' if c['kind']=='review' else '已写入',ident]
        if undo:
            row[4],row[5],row[6],row[8]='恢复',new,old,'已恢复'
        result.append(list(map(_safe,row)))
    # Source is the completion marker, so log rows always come first.
    aux=[]
    if result: aux.append((LOG,len(tables[LOG])+1,result))
    aux.append((SOURCE,len(source_table)+1,[record]))
    return aux


def _main(book):
    meta=next(s for s in book.sheets() if s['title']==MAIN)
    return meta,matrix(book,meta,5)


def _read_range(b,sid,addr):
    rows=b.read(sid,addr)
    return rows[0][0] if rows and rows[0] else None


def _after_insert(book,op,meta,grid):
    expected = op["after_grid"]
    current = list(map(plain,grid))
    n=op['limit']
    if op['insert']<=n and len(current)==len(expected) and current[n][2:4]==op['budget']:
        # A row inserted just above SUM might sit outside the range in Sheets.
        # Only expand the two exact standard formulas after confirming the rest.
        copy=[list(v) for v in current]
        copy[n][2:4]=expected[n][2:4]
        if copy==expected:
            vals=[{"type":"formula","text":v} for v in expected[n][2:4]]
            book.write(meta['sheet_id'],f'C{n+1}:D{n+1}',[vals])
            meta,grid=_main(book)
            current=list(map(plain,grid))
    if current!=expected or sorted(op['merges'])!=sorted(meta['merges']):
        raise Conflict("插行后合并范围、内容或预算合计有差异，停止后续写入并保留记录")


def _do_main(book,path,j):
    for i,op in enumerate(j['ops']):
        if i<j['cursor']: continue
        meta,grid=_main(book)
        sid=meta['sheet_id']
        if 'insert' in op:
            if digest(list(map(plain,grid)))==op['before_grid']:
                if op.get("sent"):
                    raise Conflict("上次插行结果未知，先核实表格，不能重复插入")
                op["sent"]=True
                _save(path,j)
                book.insert(sid,op["insert"])
                meta,grid=_main(book)
            _after_insert(book,op,meta,grid)
            j['expected']=op['after_grid']
        else:
            row,col=op['row'],op['col']
            addr=col+str(row)
            idx=ord(col)-65
            old,new=text(op['old']),text(op['new'])
            actual=list(map(plain,grid))
            target=[list(r) for r in j['expected']]
            if row>len(target) or target[row-1][idx]!=old:
                raise Conflict("快照不匹配，已暂停")
            target[row-1][idx]=new
            if actual==j["expected"]:
                if digest(grid[row-1][idx])!=digest(op['old']) and not (
                        not text(op['old']) and not text(grid[row-1][idx])):
                    if not op.get("prior_step"):
                        raise Conflict("待写入单元格的格式发生变化")
                if text(_read_range(book,sid,addr))!=old:
                    raise Conflict("写入前出现手工修改")
                book.write(sid,addr,[[op["new"] if op["new"] is not None else ""]])
            elif actual!=target:
                raise Conflict("主表已发生其他改动，保留当前进度，请复核")
            written=_read_range(book,sid,addr)
            if text(written)!=new:
                raise Conflict("写入回读不一致，未确认完成")
            op["written"]=written
            if col=="E" and new:
                where=op.get('group')
                if where:
                    book.style(sid,addr,{"foreColor":GROUPS[where],
                                         "textDecoration":2 if where=="狗都不使" else 0})
                if len(new.splitlines())>len(old.splitlines()) or len(new)>len(old)+35:
                    lines=sum(max(1,(len(line)+49)//50) for line in new.splitlines())
                    book.height(sid,row,row,min(500,max(34,lines*25+10)))
            j['expected']=target
        j['cursor']=i+1
        _save(path,j)
    meta,grid=_main(book)
    if list(map(plain,grid))!=j['expected'] or sorted(meta['merges'])!=sorted(j['final_merges']):
        raise Conflict("回读时出现外部改动或合并范围变化，请核对后再续跑")


def _checked_aux(book,tabs,title,start,rows):
    sid=tabs[title]['sheet_id']
    end=start+len(rows)-1
    if end>tabs[title]['row_count']:
        book.append_rows(sid,end-tabs[title]['row_count'])
    area=f'A{start}:J{end}'
    data=book.read(sid,area)
    expected=list(map(plain,rows))
    if list(map(plain,data))!=expected:
        if any(any(plain(r)) for r in data):
            raise Conflict(f"{title}有后续编辑，暂停以免覆盖")
        book.write(sid,area,rows)
    actual=book.read(sid,area)
    if list(map(plain,actual))!=expected:
        raise Conflict(f"{title}回读失败，请续跑原批次")
    if title==SOURCE and not _matches_link(actual[0][3],expected[0][3]):
        raise Conflict('来源超链接回读不一致')
    book.style(sid,area,{'wrapStrategy':2,'vAlign':1})
    size=max((max(sum(max(1,(len(s)+19)//20) for s in text(c).split('\n')) for c in row) for row in rows),default=1)
    book.height(sid,start,end,min(400, max(58, 23*size+8)))


def _finish(book,path,j):
    if j["binding"]!=_identity(book,{t["title"]:t for t in book.sheets()}):
        raise Conflict('目标工作簿与批次不一致')
    _do_main(book,path,j)
    tabs={s['title']:s for s in book.sheets()}
    for args in j['aux']:
        _checked_aux(book,tabs,*args)
    j['done']=True
    _save(path,j)
    return j['result']


def _pending(root):
    for file in root.glob('run-*.json'):
        job=json.loads(file.read_text('utf-8'))
        if not job.get("done"): return file,job
    return None


def resume(book,root):
    with _lock(root/'sheet'):
        state=_pending(root)
        if not state: raise ValueError("没有待恢复的写入批次")
        return _finish(book,*state)


def _start(book,root,tables,tabs,ops,logs,source,ident,status,undo=False):
    stamp=_now()
    batch=digest([ident,stamp,len(tables[SOURCE]),len(tables[LOG])])[:18]
    path=root/f'run-{batch}.json'
    result=dict(status=status,batch=batch,changes=logs)
    state=dict(done=False,cursor=0,result=result,source=source,ident=ident,binding=_identity(book,tabs),
               expected=list(map(plain,tables[MAIN])),ops=ops,
               aux=_aux(tables,logs,source,batch,stamp,status,undo),
               final_merges=next((x['merges'] for x in reversed(ops) if 'insert' in x),tabs[MAIN]['merges']))
    _save(path,state)
    return _finish(book,path,state)


def execute(book,root,source,plan,commit=False,approved=False):
    """Never infer approval from extracted data. Only the explicit CLI can supply it."""
    if not isinstance(plan,dict) or not isinstance(plan.get('items'),list):
        raise ValueError("请提供 revision 与 items 列表")
    if source.get("status")!='ready' or not source.get("transcript","").strip():
        raise ValueError("缺少原文，不能处理")
    url=canonical(source['url'])
    if url!=source['url']: raise ValueError("视频来源未规范化")
    src={k:source.get(k,'') for k in ('url','title','author','note_id')}
    root=Path(root)
    root.mkdir(exist_ok=True,parents=True)
    ident=digest([src,plan,approved])
    with _lock(root/'sheet'):
        state=_pending(root)
        if state:
            if commit and state[1]['ident']==ident: return _finish(book,*state)
            raise Conflict("有未完成批次，先用 resume 核对原批次")
        tables,tabs=load(book)
        done=prior(tables,url)
        if done and done[7]!='restored':
            if not approved: return dict(status='duplicate',batch=done[8],changes=[])
            if done[7]!='review': raise Conflict("没有待确认项")
            history=[plain(r) for r in tables[LOG] if text(r[0])==done[8] and text(r[8])=='待确认']
            remaining={(r[3],r[5],r[6]) for r in history}
            for c in plan['items']:
                key=(c['where'],c.get('before',''),c.get('after','').replace('**',''))
                if key not in remaining: raise Conflict("请仅应用原批次中明确确认的修改")
                remaining.remove(key)
            if remaining:
                raise Conflict("未决定的事项请保留为 review")
        elif approved: raise Conflict("未找到待批准的来源批次")
        if plan.get("revision")!=snapshot(tables,tabs)['revision']:
            raise Conflict("原清单已经变化，请读取新快照后重新比对")
        ops,logs=transaction(tables,tabs,plan['items'],source,approved)
        status='review' if any(c['kind']=='review' for c in logs) else ('done' if ops else 'no_change')
        if not commit: return dict(status="preview",would_be=status,changes=logs)
        return _start(book,root,tables,tabs,ops,logs,src,ident,status)


def restore(book,root,batch,commit=False):
    if not re.fullmatch('[a-f0-9]{18}',batch): raise ValueError('批次格式无效')
    root=Path(root)
    with _lock(root/'sheet'):
        if _pending(root): raise Conflict("请先处理未完成的批次")
        job=json.loads((root/f'run-{batch}.json').read_text('utf-8'))
        tables,tabs=load(book)
        if job['binding']!=_identity(book,tabs) or sorted(tabs[MAIN]['merges'])!=sorted(job['final_merges']):
            raise Conflict("目标工作簿或分区已改变，拒绝按行号恢复")
        if not job['done'] or job['result']['status']=='restored':
            raise Conflict('该批次无法恢复')
        prev=prior(tables,job['source']['url'])
        if not prev or prev[8]!=batch: raise Conflict('该来源已有后续批次')
        grid=[list(r) for r in tables[MAIN]]
        ops=[]
        # Leave empty inserted rows in place. Removing them can shift unrelated edits.
        for i in reversed(range(len(job['ops']))):
            op=job['ops'][i]
            if 'insert' in op: continue
            row=op['row']
            for later in job['ops'][i+1:]:
                if 'insert' in later and later['insert']<=row: row+=1
            col=ord(op['col'])-65
            if row>len(grid) or digest(grid[row-1][col])!=digest(op["written"]):
                raise Conflict("条目已移动或手改，暂停恢复")
            if plain(grid[row-1])[:4]!=job['expected'][row-1][:4] and op['col']=='E':
                raise Conflict('定位信息已变化，拒绝按旧行号恢复')
            undo=dict(op,row=row,old=grid[row-1][col],new=op['old'])
            ops.append(undo)
            grid[row-1][col]=op['old']
        log=[c for c in job['result']['changes'] if c['kind'] not in ('skip','review')]
        if not commit: return dict(status='preview_restore',batch=batch,changes=log)
        return _start(book,root,tables,tabs,ops,log,job['source'],digest(['restore',batch]),'restored',True)
