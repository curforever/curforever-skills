"""Validate the fixed five-column sheet and build reversible, narrow edits."""
import copy
import hashlib
import json
import re
from layout import SOURCE_HEADERS, LOG_HEADERS

MAIN, SOURCE, LOG = "装修", "视频来源", "更新记录"
GROUPS = {"推荐": "#00B050", "防范在先": "#FF8000", "狗都不使": "#FF3344"}
HEADERS = {MAIN: ["地点","名称","预算下限","预算上限","组成材质颜色"],
           SOURCE: SOURCE_HEADERS, LOG: LOG_HEADERS}


class Conflict(RuntimeError):
    pass


def digest(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',',':'))
    return hashlib.sha256(raw.encode()).hexdigest()


def text(value):
    if value is None:
        return ""
    if isinstance(value, list):
        return "".join(map(text, value))
    if isinstance(value, dict):
        if 'text' in value:
            return str(value['text'])
        if 'formula' in value:
            return '=' + str(value['formula']).lstrip('=')
        raise Conflict("无法安全识别原有单元格类型")
    return str(value).replace('\r\n','\n')


def plain(row):
    return [text(c) for c in row]


def pad(rows, n, m):
    return [(r + [None]*m)[:m] for r in (rows + [[]]*n)[:n]]


def compact(s):
    return re.sub(r'\s+', '', s)


def matrix(book, meta, n):
    size = meta['row_count']
    if size > 100000 or size < 1 or meta['column_count'] < n:
        raise Conflict("表格尺寸异常，需核对目标")
    rows = []
    for first in range(1,size+1,1000):
        end = min(first+999,size)
        vals = book.read(meta['sheet_id'], f'A{first}:{chr(64+n)}{end}')
        rows.extend(pad(vals,end-first+1,n))
    minimum = max((m[2] for m in meta.get("merges",[])), default=0)
    while len(rows)>minimum and not any(plain(rows[-1])):
        rows.pop()
    return rows


def load(book):
    meta = book.sheets()
    tabs = {t["title"]:t for t in meta}
    if set(tabs) != set(HEADERS) or len(meta)!=3:
        raise Conflict("目标必须是迁移后的三页副本，请勿绑定原始工作簿")
    tables = {}
    for title, h in HEADERS.items():
        s = tabs[title]
        rows = matrix(book,s,len(h))
        if not rows or list(map(compact,plain(rows[0]))) != list(map(compact,h)):
            raise Conflict(f"「{title}」列顺序或标题已变化")
        tables[title] = rows
    return tables, tabs


def grouping(rows, merges):
    """Never infer a missing room by filling past its real merged area."""
    groups, items, rooms = {}, {}, {}
    covered = {}
    for top,left,end,right in merges:
        if left == 1 and right == 1:
            for r in range(top,end+1):
                covered[r] = text(rows[top-1][0])
        if left == 1 and right == 4 and top <= len(rows):
            name = text(rows[top-1][0])
            if name in GROUPS:
                if name in groups: raise Conflict("分区重复")
                groups[name] = (top,end)
    limit = next((i for i,row in enumerate(rows,1) if text(row[0]) == '合计'),0)
    if limit < 3 or set(groups)!=set(GROUPS) or min(t[0] for t in groups.values())<=limit:
        raise Conflict("合计行或三色分区已变化，请先核对合并区域")
    for i in range(2,limit):
        room = covered.get(i,text(rows[i-1][0]))
        item = text(rows[i-1][1])
        if not room:
            continue
        rooms.setdefault(room,[]).append(i)
        if item:
            k = room + "/" + item
            if k in items: raise Conflict("存在重名物品，无法安全定位")
            items[k] = i
    return items, groups, rooms, limit


def snapshot(tables,tabs):
    rows = tables[MAIN]
    merges = tabs[MAIN]["merges"]
    items, groups, _, limit = grouping(rows,merges)
    index = {r:k for k,r in items.items()}
    for k,(a,b) in groups.items():
        for r in range(a,b+1): index[r] = k
    return {"revision":digest([rows,sorted(merges)]),
            "budget_totals":plain(rows[limit-1])[2:4],
            "entries":[{"row":i,"where":index.get(i,"只读"),"item":text(row[1]),
                        "content":text(row[4])} for i,row in enumerate(rows,1)
                       if i>1 and (i in index or text(row[4]))]}


def inspect(book):
    return snapshot(*load(book))


def parts(val):
    if val is None or val=="": return []
    if isinstance(val,dict): val=[val]
    if isinstance(val,str) and not val.startswith('='):
        return [{"type":"text","text":val}]
    if isinstance(val,list) and all(isinstance(v,dict) and v.get("type")=="text" and
                                    isinstance(v.get("text"),str) for v in val):
        return val
    raise Conflict("存在非文本内容，不能覆盖")


def slice_parts(val,a,b):
    out, pos = [], 0
    for v in parts(val):
        end = pos + len(v["text"])
        if end>a and pos<b:
            out.append(dict(v,text=v["text"][max(a-pos,0):min(b,end)-pos]))
        pos=end
    return out


def rich(line,where):
    if (not isinstance(line,str) or not line.strip() or line.count('**')%2 or
        len(line)>800 or re.search(r"[\x00-\x1f]",line) or
        line.replace("**","").lstrip().startswith(('=','+','-','@'))):
        raise ValueError("每项只写一行普通文字，关键词用成对的 ** 加粗")
    result=[]
    for i,bit in enumerate(line.split('**')):
        if not bit: continue
        style={}
        if i%2: style['bold']=True
        if where in GROUPS:
            style["foreColor"]=GROUPS[where]
            if where=="狗都不使": style["strikeThrough"]=True
        part={"type":"text","text":bit}
        if style: part['segmentStyle']=style
        result.append(part)
    if not result: raise ValueError("空白要点")
    return result


def edit(val, before, after, approved):
    orig=text(val)
    if not before:
        return parts(val)+([{"type":"text","text":"\n"}] if orig else [])+after
    matches=list(re.finditer("^"+re.escape(before)+"$",orig,re.M))
    if len(matches)!=1:
        raise Conflict("原行已改变或不唯一，请按最新原文重做差异")
    a,b=matches[0].span()
    new=text(after)
    if approved:
        return slice_parts(val,0,a)+after+slice_parts(val,b,len(orig))
    # A new negative inside an explicitly bracketed pitfall can be explanatory.
    # Opposite conclusions and changes to an existing exclusion require review.
    decision=r'不推荐|不适合|不需要|不用|不要|不能|不选|禁用|避免|拒绝|不建议|别买|不买|不做'
    if set(re.findall(decision,re.sub('【[^】]*】','',new))) - set(re.findall(decision,before)):
        raise ValueError('结论可能反转，请改为 review')
    if any(compact(w) not in compact(new) for w in re.findall('【[^】]+】',before)):
        raise ValueError('已有避坑内容发生变化，请改为 review')
    # An unreviewed refinement cannot change quantities, signs or remove warnings.
    numbers=r'(?:[≥≤><=≈±]+\s*)?\d+(?:\.\d+)?(?:\s*(?:[a-zA-Z%°㎡]+|毫米|厘米|米|元|瓦|套|层|个|年|天))?'
    for v in re.findall(numbers,before):
        if compact(v) not in [compact(x) for x in re.findall(numbers,new)]:
            raise ValueError("旧数值、单位或比较符号有变动，请改为 review")
    if any(t in before and t not in new for t in ('【','不','除非','仅','禁止','避免','别','无','不能')):
        raise ValueError("原有否定词或条件可能丢失，请改为 review")
    return slice_parts(val,0,a)+after+slice_parts(val,b,len(orig))


def transaction(tables,tabs,changes,source,approved=False):
    """Compile row insertions and cell updates against a private simulation first."""
    rows=copy.deepcopy(tables[MAIN])
    spans=copy.deepcopy(tabs[MAIN]['merges'])
    ops,logs=[],[]
    transcript=compact(source['transcript'].replace("**",""))
    times=re.findall(r'\d\d:\d\d:\d\d\s*[-–]\s*\d\d:\d\d:\d\d',source['transcript'])
    for note in changes:
        kind,where=note['kind'],note['where']
        before,after=note.get('before',''),note.get('after','')
        reason,when,quote=(note.get(k,'') for k in ('reason','time','quote'))
        if not all(isinstance(s,str) and len(s)<2000 for s in [kind,where,before,after,reason,when,quote]):
            raise ValueError("改动字段应为短文本")
        if kind not in ('refine','add','review','new','skip') or not where:
            raise ValueError('未知动作或位置')
        if when and compact(when) not in set(map(compact,times)):
            raise ValueError("回看时间必须取自转写原始时间段")
        clean_quote=compact(quote.replace("**",""))
        if kind not in ('skip','review') and (not clean_quote or clean_quote not in transcript):
            raise ValueError("必须提供可在视频原文中找到的短证据 quote")
        if kind=='review' and not reason: raise ValueError("请说明待确认原因")
        if kind not in ('skip','review'):
            items,groups,rooms,total=grouping(rows,spans)
            group=where in GROUPS
            if not approved and (where in ('推荐','狗都不使') and kind!='refine'):
                raise ValueError('新个人取舍先用 review，获得确认后再执行')
            if (kind=='refine') != bool(before) or '\n' in before:
                raise ValueError("refine 需提供精确单行 before，新增不得指定旧值")
            formatted=rich(after,where)
            insert=None
            if group:
                if kind=='new': raise ValueError("new 只用于新物品")
                a,b=groups[where]
                matches=[r for r in range(a,b+1) if text(rows[r-1][4])==before]
                if before and len(matches)!=1: raise Conflict('分区中匹配的旧条目不唯一')
                if any(compact(text(rows[r-1][4]))==compact(text(formatted)) for r in range(a,b+1)):
                    kind='skip'
                elif matches: row=matches[0]
                else:
                    if b<=a: raise Conflict("分区无安全插行点")
                    insert=row=b
            elif kind=='new':
                if where.count('/')!=1: raise ValueError("物品位置应为 地点/名称")
                room,name=where.split('/')
                if not room.strip() or not name.strip() or room in GROUPS or room=='合计':
                    raise ValueError('物品位置异常')
                if where in items: raise Conflict("物品已存在，应补充到现有物品")
                rich(room,'');rich(name,'')
                rr=rooms.get(room,[])
                if len(rr)>1 and rr!=list(range(rr[0],rr[-1]+1)): raise Conflict("同名空间不连续")
                insert=row=rr[-1] if len(rr)>1 else (rr[0]+1 if rr else total)
            else:
                if where not in items: raise Conflict("物品无法唯一定位，请按最新表格核对")
                row=items[where]
                if compact(text(formatted)) in map(compact,text(rows[row-1][4]).splitlines()):
                    kind='skip'
            if kind!='skip':
                if insert:
                    ops.append({"insert":row,"before_grid":digest(list(map(plain,rows))),
                                "limit":total,"budget":plain(rows[total-1])[2:4]})
                    rows.insert(row-1,[None]*5)
                    for span in spans:
                        if span[0]>=row: span[0]+=1
                        if span[2]>=row: span[2]+=1
                    if row<=total:
                        for col,letter in [(2,'C'),(3,'D')]:
                            old=text(rows[total][col])
                            if compact(old).upper()!=f'=SUM({letter}2:{letter}{total-1})':
                                raise Conflict('预算合计公式与迁移模板不同，暂停自动插入物品')
                            rows[total][col]=f'=SUM({letter}2:{letter}{total})'
                    ops[-1].update(after_grid= list(map(plain,rows)),merges=copy.deepcopy(spans))
                    if kind=='new':
                        if len(rr)<=1:
                            ops.append(dict(row=row,col="A",old=None,new=room))
                            rows[row-1][0]=room
                        ops.append(dict(row=row,col="B",old=None,new=name))
                        rows[row-1][1]=name
                val=rows[row-1][4]
                result=edit(val,before,formatted,approved)
                if len(text(result))>9000: raise Conflict("单元格过长，请先整理该物品")
                ops.append(dict(row=row,col='E',old=val,new=result,group=where if group else ''))
                rows[row-1][4]=result
        logs.append(dict(where=where,kind=kind,before=before,after=after.replace("**",""),
                         reason=reason or quote, time=when))
    return ops,logs
