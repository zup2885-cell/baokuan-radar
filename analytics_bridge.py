"""Read existing creator exports without changing the analytics app or its files."""
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path

COUNTS = {'plays':'播放量', 'likes':'点赞量', 'comments':'评论量', 'shares':'分享量',
          'favorites':'收藏量', 'follower_gain':'粉丝增量'}
RATES = {'finish':'完播率', 'ctr5s':'5s完播率', 'bounce':'2s跳出率'}


def metric(value, rate=False, raw=False):
    if value is None or isinstance(value, bool) or str(value).strip() in ('', '-', '—', '--'):
        return None
    try:
        text = str(value).strip().replace(',', '')
        n = float(text.removesuffix('%'))
        if rate and raw and not text.endswith('%'):
            n *= 100
        if not math.isfinite(n) or n < 0 or rate and n > 100:
            return None
        if not rate and (n != int(n) or n > 9007199254740991):
            return None
        return n if rate else int(n)
    except (ValueError, TypeError, OverflowError):
        return None


def read_works(root=None):
    root = Path(root or os.environ.get('BAOKUAN_ANALYTICS_DATA') or
                Path.home()/'Library/Application Support/TzFilmDouyin')
    files = list((root/'exports').glob('抖音数据_*.json')) + list((root/'dashboard-imports').glob('*.json'))
    snapshots, errors = [], 0
    for path in files:
        try:
            if path.stat().st_size > 10*1024*1024:
                raise ValueError()
            doc = json.loads(path.read_text(encoding='utf-8'))
            captured = str(doc.get('capture_time', ''))
            datetime.strptime(captured, '%Y-%m-%d %H:%M:%S')
            raw = doc.get('raw_rows')
            is_raw = isinstance(raw, list) and bool(raw)
            entries = raw if is_raw else doc.get('parsed_rows')
            if not isinstance(entries, list) or not 1 <= len(entries) <= 20000:
                raise ValueError()
            rows, seen = [], set()
            for item in entries:
                if not isinstance(item, dict):
                    raise ValueError()
                title = str(item.get('作品名称' if is_raw else 'title', '')).strip()
                published = str(item.get('发布时间' if is_raw else 'pub_date', '')).strip()
                status = item.get('审核状态' if is_raw else 'status')
                datetime.strptime(published, '%Y-%m-%d %H:%M:%S')
                key = title+'\0'+published
                if not title or len(title) > 5000 or key in seen:
                    raise ValueError()
                seen.add(key)
                if status != '公开':
                    continue
                metrics = {k:metric(item.get(label if is_raw else k), raw=is_raw)
                           for k, label in COUNTS.items()}
                metrics.update({k:metric(item.get(label if is_raw else k), rate=True, raw=is_raw)
                                for k, label in RATES.items()})
                plays, gain = metrics['plays'], metrics['follower_gain']
                metrics['followers_per_1000'] = round(gain/plays*1000, 2) if plays and gain is not None else None
                rows.append({'id':hashlib.sha256(key.encode()).hexdigest()[:20], 'title':title,
                             'pub_date':published, 'metrics':metrics})
            snapshots.append({'id':path.stem, 'capture_time':captured, 'works':rows,
                              'time_verified':doc.get('time_kind', 'capture') == 'capture'})
        except (ValueError, TypeError, OSError, AttributeError):
            errors += 1
    snapshots.sort(key=lambda s:(s['capture_time'], s['id']), reverse=True)
    if not snapshots:
        return {'works':[], 'snapshot':None, 'errors':errors,
                'limitation':'尚未找到可用的公开作品快照。可以先填写发布链接和自己的复盘。'}
    latest = snapshots[0]
    return {'works':latest['works'], 'snapshot':{k:v for k,v in latest.items() if k != 'works'},
            'errors':errors, 'limitation':'这些是快照中的累计指标；采集时间不同，不能直接当作同龄对照，也不能证明改法导致了变化。'}
