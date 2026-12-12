"""Use UTF-8 JSON on stdout; private run state is scoped to the exact target."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import aihaoji
import settings
import owner
import websource
from grid import digest, load, snapshot, inspect, LOG, plain, Conflict
from flow import execute, prior, resume, restore, _pending

FOLDER='车房装修'


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def _lib():
    cfg=settings.root()/'library.json'
    v=os.getenv("RENOVATION_LIBRARY") or (_read(cfg)['directory'] if cfg.exists() else '')
    return Path(v) if v else None


def _from_file(path, *, offline=False):
    return aihaoji.parse_export(Path(path).read_text(encoding="utf-8-sig"),offline=offline)


def _lookup(url):
    folder=_lib()
    if not folder: return None
    if not folder.is_dir(): raise ValueError('本地笔记目录不可用，请先重新绑定')
    candidates={}
    for md in folder.glob('*.md'):
        if md.is_symlink() or md.name.startswith('导出索引'): continue
        raw=md.read_text(encoding="utf-8-sig")
        meta=re.search(r'(?m)^- 来源链接[：:]\s*(https?://(?:www\.|m\.)?bilibili\.com/video/[^ \r\n]+)',raw[:3000])
        if not meta: continue
        try: link=aihaoji.canonical(meta[1],offline=True)
        except RuntimeError: continue
        if link==url:
            item=aihaoji.parse_export(raw,offline=True)
            candidates[digest(item['transcript'])]=item
    if len(candidates)>1:
        raise ValueError('本地同一链接有不同原文，请核对后用 --export 选择一个文件')
    return next(iter(candidates.values()),None)


def _cached(state,url):
    item=_lookup(url)
    matches={digest(item['transcript']):item} if item else {}
    shared=settings.root()/'web-notes'/digest(url)[:24]
    for path in sorted(state.glob('source-*.json'))+sorted(shared.glob('source-*.json')):
        item=_read(path)
        if item.get('url')!=url or item.get('status')!='ready': continue
        if path.stem!='source-'+digest(item)[:24] or not item.get('transcript','').strip():
            raise ValueError('本地来源缓存内容不完整，请核对后再处理')
        key=digest(item['transcript'])
        if key not in matches or item.get('note_id'):
            matches[key]=item
    if len(matches)>1:
        raise ValueError('本地缓存有多份不同原文，请用 --web-note 或 --export 选择正确的笔记')
    return next(iter(matches.values()),None)


def _book(args):
    if args.local:
        from localbook import LocalBook
        book=LocalBook(args.local)
        identity=['local',os.path.normcase(str(Path(args.local).resolve()))]
    else:
        book=owner.configured_book()
        identity=['feishu-user',book._spreadsheet]
    target=digest(identity)[:32]
    return book, settings.root()/target


def doctor(online,api=False):
    info={'aihaoji':"网页模式，未检查登录状态",'feishu':"未配置",'library':bool(_lib() and _lib().is_dir())}
    if api:
        info['aihaoji']="未配置"
        try:
            key,info['aihaoji_source']=settings.ai_credential()
            if key: info['aihaoji']=aihaoji.verify(key,FOLDER) if online else "已配置，未联网"
        except (ValueError,RuntimeError,OSError) as e: info['aihaoji']=str(e)
    try:
        if owner.target():
            book=owner.configured_book()
            info['feishu']="已绑定个人身份，未联网"
            if online:
                data=inspect(book)
                info['feishu']={'read':True,'entries':len(data['entries']),'write':'尚未实测'}
    except (ValueError,RuntimeError,OSError) as e: info['feishu']=str(e)
    return info


def cli():
    p=argparse.ArgumentParser(description="装修速查，所有表格修改都需要 --commit")
    sub=p.add_subparsers(dest="cmd",required=True)
    check=sub.add_parser("doctor",allow_abbrev=False)
    check.add_argument("--online",action="store_true")
    check.add_argument("--api",action="store_true",help="仅显式要求时检查 AI 好记的 API 配置")
    task=sub.add_parser("web-task",allow_abbrev=False,help="仅登记网页进度，不点击或解析链接")
    task.add_argument("url")
    actions=task.add_mutually_exclusive_group(required=True)
    for action in ("status","begin","submitted","reset"):
        actions.add_argument('--'+action,dest='action',action='store_const',const=action)
    task.add_argument('--attempt',help='--begin 返回的任务批次')
    task.add_argument('--confirmed-not-submitted',action='store_true',
                      help='仅在用户明确核实未成功提交后用于重置')
    sub.add_parser("library").add_argument("directory",type=Path)
    sub.add_parser("target").add_argument("url")
    sub.add_parser("bind-owner")
    for cmd in ['inspect','prepare','apply','resume','restore']:
        q=sub.add_parser(cmd,allow_abbrev=False)
        target=q.add_mutually_exclusive_group()
        target.add_argument('--local',type=Path,help="仅已隔离的三页测试副本")
        if cmd in ('inspect','prepare','apply'):
            target.add_argument('--offline',action='store_true',help='仅在迁移快照上预演，不联网或提交')
        if cmd=='prepare':
            q.add_argument('url')
            q.add_argument('--api',action='store_true',help="仅在查找不到本地来源时访问 AI 好记 API")
            q.add_argument('--create',action='store_true',help="仅配合 --api 且已授权消耗解析额度时使用")
            q.add_argument('--wait',type=int,default=120)
            q.add_argument('--export',type=Path)
            q.add_argument('--web-note',metavar='JSON',help='网页完整笔记 JSON 文件，- 表示标准输入')
            q.add_argument('--review',action='store_true')
        if cmd=='apply':
            q.add_argument('plan',type=Path)
            q.add_argument('--approved',action='store_true',help='仅用户确认过的待处理项')
        if cmd=='restore': q.add_argument('batch')
        if cmd in ('apply','restore','resume'): q.add_argument('--commit',action='store_true')
    return p


def run(argv):
    args=cli().parse_args(argv)
    if args.cmd=='doctor': return doctor(args.online,args.api)
    if args.cmd=='web-task':
        if (args.action!='reset' and args.confirmed_not_submitted) or (
                args.attempt and args.action not in ('submitted','reset')):
            raise ValueError("网页进度参数不匹配")
        url=aihaoji.canonical(args.url)
        if args.action=='begin' and _lookup(url):
            raise RuntimeError("已有匹配的本地原文，请直接 prepare，不再提交网页解析")
        return websource.task(url,args.action,args.attempt,confirmed=args.confirmed_not_submitted)
    if args.cmd=='target': return owner.set_target(args.url)
    if args.cmd=='bind-owner':
        url=owner.target()
        if not url: raise ValueError("请先设置个人飞书目标")
        snapshot_data=owner.bind_user(url, inspect)
        return {"read":True, "entries":len(snapshot_data['entries']), "write":"尚未实测"}
    if args.cmd=='library':
        folder=args.directory.resolve(strict=True)
        if not folder.is_dir() or not next(folder.glob('*.md'),None):
            raise ValueError("请指定本地装修笔记导出文件夹")
        home=settings.root()
        home.mkdir(exist_ok=True,parents=True)
        aihaoji._save(home/'library.json',{'directory':str(folder)})
        return {'bound':True}
    offline=getattr(args,'offline',False)
    if args.cmd=='prepare':
        if args.api and (offline or args.export or args.web_note is not None):
            raise ValueError("--api 不能与离线、网页笔记或导出文件同时使用")
        if args.export and args.web_note is not None:
            raise ValueError("一次只可指定一份导出文件或网页笔记")
        if args.create and (not args.api or args.review or args.local):
            raise ValueError("只有显式 --api 且非本地测试和审批时才允许 --create")
    if offline:
        if getattr(args,'commit',False) or getattr(args,'create',False) or getattr(args,'review',False):
            raise ValueError("离线快照只供预演，不允许写入、创建任务或审批")
        args.local=settings.root()/'baseline.xlsx'
        if not args.local.is_file(): raise ValueError("未找到本机迁移快照，请用 --local 指定隔离副本")
    if args.local and getattr(args,'commit',False) and args.local.resolve()==(settings.root()/'baseline.xlsx').resolve():
        raise ValueError("禁止向迁移快照写入")
    book,state=_book(args)
    if args.cmd=='inspect': return inspect(book)
    state.mkdir(parents=True,exist_ok=True)
    if args.cmd=='resume':
        if args.commit: return resume(book,state)
        pending=_pending(state)
        return {'pending':pending[1]['result'] if pending else None}
    if args.cmd=='restore': return restore(book,state,args.batch,args.commit)
    if args.cmd=='apply':
        data=_read(args.plan)
        if not re.fullmatch(r'[a-f0-9]{24}',data['job']): raise ValueError("无效任务")
        src=_read(state/('source-'+data['job']+'.json'))
        if data['job']!=digest(src)[:24]: raise ValueError("来源记录不符")
        return execute(book,state,src,data,args.commit,args.approved)
    if _pending(state): raise Conflict("有未确认完成的批次，请先检查 resume")
    url=aihaoji.canonical(args.url,offline=offline)
    tables,tabs=load(book)
    current=snapshot(tables,tabs)
    done=prior(tables,url)
    if done and done[7]!='restored' and not (args.review and done[7]=='review'):
        return {'status':'duplicate','previous_status':done[7],'batch':done[8],
                'entries':done[5],'url':url}
    if not 0<=args.wait<=1800: raise ValueError('轮询时间应在 0 到 1800 秒之间')
    if args.review and (not done or done[7]!='review'): raise ValueError("没有该视频的待核对批次")
    if args.export:
        src=_from_file(args.export,offline=offline)
    elif args.web_note is not None:
        src=websource.read(args.web_note,url)
    else:
        src=_cached(state,url)
    if not src and not args.api:
        return {'status':'needs_web_note','url':url,'offline':offline,
                'web_task':websource.task(url,'status')}
    if not src:
        home=settings.root()/'tasks'
        home.mkdir(exist_ok=True)
        key=settings.ai_key()
        if not key: raise ValueError("未配置 AI 好记 API Key，可直接使用网页笔记")
        if args.create:
            websource.task(url,'begin_api')
        src=aihaoji.fetch(url,home,key,FOLDER,create=args.create,wait=args.wait)
    if src['status']!='ready': return src
    if src['url']!=url: raise ValueError('指定的原文与视频或分 P 不匹配')
    job=digest(src)[:24]
    aihaoji._save(state/('source-'+job+'.json'),src)
    if args.web_note is not None:
        shared=settings.root()/'web-notes'/digest(url)[:24]
        shared.mkdir(parents=True,exist_ok=True)
        aihaoji._save(shared/('source-'+job+'.json'),src)
    websource.task(url,'ready')
    if args.review:
        current['review']=[plain(row) for row in tables[LOG]
                           if plain(row)[0]==done[8] and plain(row)[8]=='待确认']
    return dict(status='ready',job=job,source=src,**current)


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        print(json.dumps(run(sys.argv[1:]),ensure_ascii=False,indent=2))
    except (OSError,RuntimeError,ValueError,TypeError,IndexError,KeyError,ImportError) as exc:
        msg=str(exc) if isinstance(exc,(RuntimeError,ValueError)) else type(exc).__name__
        print(json.dumps({'status':'incomplete','detail':msg},ensure_ascii=False))
        sys.exit(1)
