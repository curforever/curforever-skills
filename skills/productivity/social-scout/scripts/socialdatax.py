"""Opt-in SocialDataX reads. Uses only the specified Windows Generic Credential."""
import argparse
import ctypes
from ctypes import wintypes as wt
import http.client
import json
import os
import re
import sys

HOST = 'mcp.socialdatax.com'
PREFIX = '/socialdatax/api/v1/'
TARGET = 'SocialDataX/social-scout'
BALANCE = 'points/balance'
PATHS = {
    'xhs-search': 'xhs/note/search',
    'xhs-comments': 'xhs/note/comment/list',
    'xhs-replies': 'xhs/note/comment/sub/list',
    'douyin-comments': 'douyin/video/comment/list',
    'douyin-replies': 'douyin/video/comment/reply/list',
    'wechat-comments': 'wechat/video/comment/list',
}


class Stop(Exception):
    """Only raise with safe diagnostic codes. Never include provider payloads."""


def win_key():
    if os.name != 'nt':
        raise Stop('WINDOWS_ONLY')

    class Cred(ctypes.Structure):
        _fields_ = [('Flags',wt.DWORD),('Type',wt.DWORD),('TargetName',wt.LPWSTR),
                    ('Comment',wt.LPWSTR),('LastWritten',wt.FILETIME),
                    ('CredentialBlobSize',wt.DWORD),('CredentialBlob',ctypes.c_void_p),
                    ('Persist',wt.DWORD),('AttributeCount',wt.DWORD),
                    ('Attributes',ctypes.c_void_p),('TargetAlias',wt.LPWSTR),('UserName',wt.LPWSTR)]
    api = ctypes.WinDLL('Advapi32.dll', use_last_error=True)
    ptr = ctypes.POINTER(Cred)()
    api.CredReadW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.POINTER(Cred))]
    api.CredReadW.restype = wt.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    if not api.CredReadW(TARGET, 1, 0, ctypes.byref(ptr)):
        raise Stop('WIN_CREDENTIAL_' + str(ctypes.get_last_error()))
    try:
        obj = ptr.contents
        if not obj.CredentialBlob or obj.CredentialBlobSize % 2:
            raise Stop('CREDENTIAL_FORMAT')
        value = ctypes.wstring_at(obj.CredentialBlob, obj.CredentialBlobSize // 2).strip().rstrip('\x00')
        if not re.fullmatch(r'[!-~]{8,1024}',value):
            raise Stop('CREDENTIAL_FORMAT')
        return value
    finally:
        api.CredFree(ptr)


def request(endpoint, data=None, key=None):
    if endpoint not in (BALANCE, 'docs/openapi.json', *PATHS.values()):
        raise Stop('ENDPOINT')
    if (key is None) != (endpoint == 'docs/openapi.json'):
        raise Stop('AUTH_SCOPE')
    headers={'Accept':'application/json','User-Agent':'social-scout/1.1'}
    if key:
        headers['Authorization']='Bearer ' + key
    body=None
    if data is not None:
        headers['Content-Type']='application/json'
        body=json.dumps(data,ensure_ascii=False).encode()
    conn=http.client.HTTPSConnection(HOST,timeout=90)
    try:
        conn.request('GET' if body is None else 'POST',PREFIX+endpoint,body,headers)
        res=conn.getresponse()
        if res.status != 200:
            raise Stop('HTTP_'+str(res.status))
        doc=json.loads(res.read(10_000_000))
        if not isinstance(doc,dict):
            raise Stop('UNEXPECTED_RESPONSE')
        if 'code' in doc:
            code=doc['code']
            raise Stop('SERVICE_'+(str(code) if type(code) is int else 'ERROR'))
        return doc
    except (http.client.HTTPException,OSError,ValueError) as exc:
        raise Stop('TRANSPORT_'+type(exc).__name__) from None
    finally:
        conn.close()


def price(spec,path,expected):
    method='get' if path==BALANCE else 'post'
    op=spec.get('paths',{}).get(PREFIX+path,{}).get(method,{})
    cost=op.get('x-socialdatax-cost-points')
    if (type(cost) is not int or cost!=expected or
            op.get('x-socialdatax-cost-unit')!=('query' if path==BALANCE else 'request')):
        raise Stop('PRICE_UNCONFIRMED')
    return cost


def balance(key):
    value=request(BALANCE,key=key).get('balance')
    if type(value) is not int or value<0:
        raise Stop('BALANCE_UNAVAILABLE')
    return value


def arguments(action, target, parent=None):
    if action == 'xhs-search':
        if not 1 <= len(target.strip()) <= 80 or '://' in target or parent:
            raise Stop('KEYWORD')
        return {'keyword':target.strip(), 'sort_type':'comment_count_descending',
                'publish_time_range':'half_year'}
    if action == 'wechat-comments':
        if parent or not re.fullmatch(r'https://weixin\.qq\.com/sph/[A-Za-z0-9_-]{3,80}',target):
            raise Stop('PUBLIC_WECHAT_VIDEO_LINK_REQUIRED')
        return {'url':target}
    xhs = action.startswith('xhs-')
    pattern = r'[a-fA-F0-9]{24}' if xhs else r'[0-9]{12,25}'
    if not re.fullmatch(pattern,target):
        raise Stop('CONTENT_ID')
    payload = {'note_id' if xhs else 'aweme_id':target}
    if action.endswith('-replies'):
        if not parent or not re.fullmatch(pattern,parent):
            raise Stop('PARENT_ID')
        payload['comment_id']=parent
    elif parent:
        raise Stop('UNEXPECTED_PARENT')
    return payload


def safe_text(text, limit=420):
    if not isinstance(text,str):
        return ''
    text=re.sub(r'https?://\S+|@[^\s]+|[\w.-]+@[\w.-]+|[0-9]{7,}|[A-Za-z0-9_-]{22,}','…',text)
    return ' '.join(text.split())[:limit]


def project(doc):
    rows=doc.get('items')
    if not isinstance(rows,list):
        raise Stop('NO_ITEMS')
    ids=('note_id','aweme_id','comment_id','parent_comment_id','reply_to_comment_id')
    counts=('like_count','reply_count','comment_count','collect_count','publish_time','create_time')
    flags=('is_ad','is_cooperation_note','is_author_comment','is_deleted','is_hot','is_folded','is_pinned')
    clean=[]
    authors={}
    for row in rows:
        if not isinstance(row,dict):
            raise Stop('INVALID_ROW')
        item={k:row[k] for k in ids if re.fullmatch(r'[A-Fa-f0-9]{8,32}',str(row.get(k,'')))}
        item.update({k:row[k] for k in counts if type(row.get(k)) is int})
        item.update({k:row[k] for k in flags if type(row.get(k)) is bool})
        for name in ('title','summary','content'):
            if row.get(name):
                item[name]=safe_text(row[name])
        author=row.get('author') or {}
        if isinstance(author,dict):
            uid=author.get('user_id') or author.get('id')
            if isinstance(uid,(str,int)) and uid:
                item['page_author']=authors.setdefault(uid, len(authors)+1)
        clean.append(item)
    stats={k:sum(k in r for r in clean) for k in ['content','like_count','reply_count','is_ad',
                                               'is_cooperation_note','parent_comment_id','is_author_comment']}
    return {'returned':len(clean), 'field_counts':stats, 'another_page':bool(doc.get('next_page_token')),
            'items':clean}


def query(action, payload, expected, floor, confirmed):
    if (confirmed != 10 or type(expected) is not int or type(floor) is not int or
            floor < 0 or expected-10 < floor):
        raise Stop('NO_BUDGET')
    path=PATHS[action]
    spec=request('docs/openapi.json')
    price(spec,BALANCE,0)
    cost=price(spec,path,10)
    key=win_key()
    before=balance(key)
    if before!=expected:
        raise Stop('BALANCE_CHANGED')
    try:
        result=request(path, payload, key=key)
    except Stop as exc:
        # Never repeat paid requests. A lost response may still have been billed.
        try:
            after=balance(key)
        except Stop:
            raise Stop(str(exc)+'_COST_UNKNOWN') from None
        raise Stop(str(exc)+'_BALANCE_'+str(after)) from None
    points=result.get('points') or {}
    charged=points.get('cost')
    remaining=points.get('balance')
    if (type(charged) is not int or charged!=cost or type(remaining) is not int
            or remaining!=before-cost or remaining<floor):
        raise Stop('CHECK_SPEND_NO_RETRY')
    return {'action':action,'cost':charged,'balance':remaining,**project(result)}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['balance',*PATHS])
    p.add_argument('target',nargs='?',default='')
    p.add_argument('--parent')
    p.add_argument('--expect',type=int,help='exact pre-call balance')
    p.add_argument('--floor',type=int,help='balance to reserve')
    p.add_argument('--allow-cost',type=int,help='authorized cost of this ONE call')
    args=p.parse_args()
    if args.action=='balance':
        spec=request('docs/openapi.json')
        price(spec,BALANCE,0)
        out={'balance':balance(win_key()),'cost':0}
    else:
        payload=arguments(args.action,args.target,args.parent)
        out=query(args.action,payload,args.expect,args.floor,args.allow_cost)
    print(json.dumps(out,ensure_ascii=False))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        main()
    except Stop as exc:
        print(json.dumps({'stop':str(exc)}))
        sys.exit(2)
    except Exception as exc:
        print(json.dumps({'stop':type(exc).__name__}))
        sys.exit(3)
