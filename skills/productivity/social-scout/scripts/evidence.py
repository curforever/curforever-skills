"""A conservative upper bound for ONE proposition. No network or credentials."""
import argparse
import json
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

CHECKS = ('reverse', 'current', 'conflict_resolved', 'robust')
UNKNOWN = {'', '?', 'unknown', '未知', '匿名', '不明', 'n/a', 'none', 'null'}
URL_IDS = {'id', 'v', 'item_id', 'modal_id', 'note_id', 'review_id', 'aweme_id',
           'mid', 'idx', '__biz', 'sn', 'topic_id'}


def field(row, key):
    val = row.get(key)
    return val.strip().casefold() if isinstance(val, str) else ''


def canonical(link):
    """Conservative fallback. Never emit URLs, credentials or query strings."""
    try:
        u = urlsplit(link)
        if u.scheme not in ('https', 'http') or not u.hostname or u.username or u.password:
            return ''
        ids = sorted((k,v) for k,v in parse_qsl(u.query) if k in URL_IDS)
        return u.hostname.removeprefix('www.') + u.path.rstrip('/') + '?' + urlencode(ids)
    except (ValueError, TypeError):
        return ''


def groups(rows, labels=('author','origin')):
    # Merge transitively even if a later row connects two earlier ones.
    clusters = []
    for row in rows:
        keys = {(key, field(row, key)) for key in labels if field(row,key) not in UNKNOWN}
        link = canonical(row.get('url','')) if isinstance(row.get('url'),str) else ''
        if link:
            keys.add(('url',link))
        if not keys:
            continue
        members = [row]
        rest = []
        for seen, other in clusters:
            if keys & seen:
                keys |= seen
                members.extend(other)
            else:
                rest.append((seen,other))
        clusters = rest + [(keys,members)]
    return clusters


def eligible(row):
    return (all(field(row,k) not in UNKNOWN
                for k in ('author','origin','platform'))
            and isinstance(row.get('url'),str) and canonical(row['url'])
            and field(row,'access') == 'full' and field(row,'risk') == 'clear'
            and field(row,'kind') in ('experience','opinion')
            and field(row,'side') in ('support','against'))


def upper_bound(independent, platforms, consumer, reviewed):
    if independent < 2 or not consumer:
        return '低'
    return '高' if independent >= 3 and platforms >= 2 and reviewed else '中'


def evaluate(data):
    if not isinstance(data,dict) or not field(data,'claim'):
        raise ValueError('需要非空 claim，每次只核查一个观点。')
    rows, checks = data.get('sources'), data.get('checks',{})
    if not isinstance(rows,list) or not all(isinstance(row,dict) for row in rows):
        raise ValueError('sources 应为记录数组。')
    if not isinstance(checks,dict):
        raise ValueError('checks 应为对象。')

    # A label on the original also covers copies, even without a disclosure.
    # The author's unrelated, independent reports are not part of this exclusion.
    usable_rows = []
    for index, (_, same_work) in enumerate(groups(rows, ('origin',))):
        if not any(field(r, 'risk') in ('ad','high') for r in same_work):
            usable_rows.extend(dict(r, origin=str(index)) for r in same_work if eligible(r))
    independent = counter = mixed = 0
    consumer = False
    platforms = set()
    for _, usable in groups(usable_rows):
        sides = {field(row,'side') for row in usable}
        if 'against' in sides:
            counter += 1
            mixed += int('support' in sides)
            continue
        if 'support' not in sides:
            continue
        independent += 1
        consumer |= any(field(row,'kind') == 'experience' for row in usable)
        # A cross-post can't supply a second platform. Mark ambiguous origin as unknown.
        names = {field(row,'platform') for row in usable}
        if len(names) == 1:
            platforms.update(names)

    gaps = [key for key in CHECKS if checks.get(key) is not True]
    if independent < 3:
        gaps.append('少于三组独立支持')
    if len(platforms) < 2:
        gaps.append('已确认独立平台少于两个')
    if not consumer:
        gaps.append('缺具体一手体验')
    if counter >= independent and counter:
        gaps.append('反例不少于支持，复核分歧')
    return dict(ceiling=upper_bound(independent,len(platforms),consumer,not gaps),
                independent=independent, platforms=len(platforms), counter=counter,
                mixed=mixed, excluded=len(rows)-len(usable_rows), gaps=gaps)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', nargs='?', help='UTF-8 JSON，省略则从标准输入读取')
    args = parser.parse_args()
    try:
        raw = Path(args.file).read_bytes() if args.file else sys.stdin.buffer.read()
        print(json.dumps(evaluate(json.loads(raw.decode('utf-8-sig'))), ensure_ascii=False))
    except (ValueError, OSError) as exc:
        print('输入错误：' + str(exc),file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
