"""Profile-scoped followed creator feed, persistent view state, and safe local cover cache."""
from datetime import datetime, timezone
import ipaddress
import math
import os
from pathlib import Path
import re
import socket
import statistics
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
import urllib.request

import latest
import monitor
import radar
import today_recommendations
import viral_prob
import workbench

MAX_COVER_BYTES = 4 * 1024 * 1024
COVER_FAIL_TTL = 300
_FAILED_COVERS = {}
FAKE_IP_NET = ipaddress.ip_network('198.18.0.0/15')

TRACKED_VIDEO_IDS_ALL_SQL = '''
  select video_id from monitored_videos
  union
  select video_id from latest_creator_slots where video_id is not null
  union
  select r.video_id from research_refs r
    join video_author_ids a on a.video_id=r.video_id
    join monitored_creators c on c.profile_id=r.profile_id
      and c.url='https://www.douyin.com/user/'||a.sec_uid
    where a.sec_uid like 'MS4wLjAB%'
'''


def init_schema(db):
    db.executescript('''
      create table if not exists studio_video_views(
        profile_id text not null,
        video_id text not null,
        viewed_at text not null,
        primary key(profile_id, video_id)
      );
      create table if not exists video_covers(
        video_id text primary key,
        mime text not null,
        image blob not null,
        source_url text not null default '',
        observed_at text not null
      );
    ''')
    db.commit()


def _valid_epoch(value, fallback_iso=None):
    if type(value) in (int, float) and math.isfinite(value) and value > 0:
        return float(value)
    parsed = latest.parse_epoch(fallback_iso)
    if parsed is not None and math.isfinite(parsed) and parsed > 0:
        return float(parsed)
    return None


def tracked_rows(db, pid):
    """Return profile-scoped creator->video records sorted by publication time descending.

    Uses monitored_videos, latest_creator_slots, and exact sec_uid recovery from research_refs.
    Never matches creators by display nickname. Purely read-only.
    """
    rows = db.execute('''
      select creator_id, video_id, published_epoch, published_at, priority from (
        select m.creator_id as creator_id, m.video_id as video_id, m.published_epoch as published_epoch,
               v.published_at as published_at, 1 as priority
        from monitored_videos m
        join monitored_creators c on c.id=m.creator_id
        join videos v on v.aweme_id=m.video_id
        where c.profile_id=?
        union all
        select s.creator_id as creator_id, s.video_id as video_id, s.published_epoch as published_epoch,
               v.published_at as published_at, 2 as priority
        from latest_creator_slots s
        join monitored_creators c on c.id=s.creator_id
        join videos v on v.aweme_id=s.video_id
        where c.profile_id=? and s.video_id is not null
        union all
        select c.id as creator_id, r.video_id as video_id, null as published_epoch,
               v.published_at as published_at, 3 as priority
        from research_refs r
        join video_author_ids a on a.video_id=r.video_id
        join monitored_creators c on c.profile_id=r.profile_id
          and c.url='https://www.douyin.com/user/'||a.sec_uid
        join videos v on v.aweme_id=r.video_id
        where r.profile_id=? and a.sec_uid like 'MS4wLjAB%'
      ) order by priority asc
    ''', (pid, pid, pid)).fetchall()
    merged = {}
    for row in rows:
        vid = row['video_id']
        epoch = _valid_epoch(row['published_epoch'], row['published_at'])
        prior = merged.get(vid)
        if prior is None:
            merged[vid] = dict(creator_id=row['creator_id'], video_id=vid, published_epoch=epoch)
        elif epoch is not None and (prior['published_epoch'] is None or epoch > prior['published_epoch']):
            prior['published_epoch'] = epoch
    result = list(merged.values())
    result.sort(key=lambda r: (r['published_epoch'] if r['published_epoch'] is not None else -1.0, r['video_id']), reverse=True)
    return result


def tracked_video_ids(db, pid):
    return [r['video_id'] for r in tracked_rows(db, pid)]


def creator_video_counts(db, pid):
    counts = {}
    for row in tracked_rows(db, pid):
        counts[row['creator_id']] = counts.get(row['creator_id'], 0) + 1
    return counts


def is_tracked_video(db, pid, vid, creator_id=None):
    if not isinstance(vid, str) or not vid:
        return False
    for row in tracked_rows(db, pid):
        if row['video_id'] == vid and (creator_id is None or row['creator_id'] == creator_id):
            return True
    return False


def is_any_tracked_video(db, vid):
    if not isinstance(vid, str) or not vid:
        return False
    return bool(db.execute(f'select 1 from ({TRACKED_VIDEO_IDS_ALL_SQL}) where video_id=?', (vid,)).fetchone())


def set_viewed(db, pid, video_id, viewed=True):
    workbench.profile(db, pid)
    if not isinstance(video_id, str) or not video_id.strip():
        raise ValueError('作品编号不正确。')
    if type(viewed) is not bool:
        raise ValueError('已看状态不正确。')
    vid = video_id.strip()
    has_ref = db.execute('select 1 from research_refs where profile_id=? and video_id=?', (pid, vid)).fetchone()
    if not is_tracked_video(db, pid, vid) and not has_ref:
        raise ValueError('找不到这条对标作品。')
    stamp = workbench.stamp()
    if viewed:
        db.execute('''insert into studio_video_views(profile_id,video_id,viewed_at) values(?,?,?)
          on conflict(profile_id,video_id) do update set viewed_at=excluded.viewed_at''', (pid, vid, stamp))
    else:
        db.execute('delete from studio_video_views where profile_id=? and video_id=?', (pid, vid))
    db.commit()
    return dict(video_id=vid, viewed=viewed, viewed_at=stamp if viewed else '')


def mark_all_viewed(db, pid, creator_id=''):
    workbench.profile(db, pid)
    cid = ''
    if creator_id:
        if not isinstance(creator_id, str):
            raise ValueError('博主编号不正确。')
        monitor.creator(db, creator_id, pid)
        cid = creator_id
    rows = tracked_rows(db, pid)
    stamp = workbench.stamp()
    marked = 0
    for row in rows:
        if cid and row['creator_id'] != cid:
            continue
        res = db.execute('insert or ignore into studio_video_views(profile_id,video_id,viewed_at) values(?,?,?)',
                         (pid, row['video_id'], stamp))
        marked += res.rowcount
    db.commit()
    return dict(marked=marked, creator_id=cid)


def sniff_image(data):
    if not isinstance(data, (bytes, bytearray)) or len(data) < 12:
        return None
    head = bytes(data[:16])
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if head.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    if head.startswith(b'RIFF') and head[8:12] == b'WEBP':
        return 'image/webp'
    if head[4:8] == b'ftyp' and head[8:12] in (b'heic', b'heix', b'hevc', b'hevx', b'mif1', b'msf1'):
        return 'image/heic'
    return None


def convert_heic_to_jpeg(data):
    sips = '/usr/bin/sips'
    if not os.path.isfile(sips):
        return None
    try:
        with tempfile.TemporaryDirectory(prefix='baokuan-cover-') as tmp:
            src = Path(tmp) / 'cover.heic'
            dst = Path(tmp) / 'cover.jpg'
            src.write_bytes(data)
            proc = subprocess.run(
                [sips, '-s', 'format', 'jpeg', '-s', 'formatOptions', '82', str(src), '--out', str(dst)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
            if proc.returncode != 0 or not dst.is_file():
                return None
            out = dst.read_bytes()
            if not out or len(out) > MAX_COVER_BYTES or not out.startswith(b'\xff\xd8\xff'):
                return None
            return out
    except (OSError, subprocess.SubprocessError):
        return None


def cover_url_allowed(value):
    """Allow HTTPS Douyin CDN URLs only; accept global IPs and local TUN Fake-IP (198.18.0.0/15)."""
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or '').lower()
        if len(value) > 4096 or parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port not in (None, 443):
            return False
        if not any(host == suffix or host.endswith('.' + suffix) for suffix in monitor.AVATAR_HOSTS):
            return False
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not addresses:
            return False
        for addr in addresses:
            ip = ipaddress.ip_address(addr[4][0])
            if ip.is_global:
                continue
            if ip.version == 4 and ip in FAKE_IP_NET:
                continue
            return False
        return True
    except (OSError, ValueError, TypeError):
        return False


class CoverRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not cover_url_allowed(newurl):
            raise ValueError('封面地址不受支持')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_cover_bytes(url):
    if not cover_url_allowed(url):
        return None
    request = urllib.request.Request(url, headers={'User-Agent': radar.UA, 'Referer': 'https://www.douyin.com/'})
    with urllib.request.build_opener(CoverRedirect()).open(request, timeout=12) as response:
        data = response.read(MAX_COVER_BYTES + 1)
    if not data or len(data) > MAX_COVER_BYTES:
        return None
    return data


def cache_cover(db, video_id, url, fetcher=None):
    """Safely fetch and cache one Douyin CDN cover locally; convert HEIC to JPEG."""
    if not isinstance(video_id, str) or not video_id or not isinstance(url, str) or not url:
        return False
    try:
        data = fetcher(url) if fetcher is not None else _fetch_cover_bytes(url)
    except (OSError, ValueError):
        return False
    if not isinstance(data, (bytes, bytearray)) or not data or len(data) > MAX_COVER_BYTES:
        return False
    raw = bytes(data)
    mime = sniff_image(raw)
    if mime == 'image/heic':
        converted = convert_heic_to_jpeg(raw)
        if not converted:
            return False
        raw, mime = converted, 'image/jpeg'
    if mime not in ('image/jpeg', 'image/png', 'image/gif', 'image/webp'):
        return False
    db.execute('''insert into video_covers(video_id,mime,image,source_url,observed_at)
      values(?,?,?,?,?) on conflict(video_id) do update set
      mime=excluded.mime,image=excluded.image,source_url=excluded.source_url,observed_at=excluded.observed_at''',
      (video_id, mime, raw, url[:2000], workbench.stamp()))
    db.commit()
    _FAILED_COVERS.pop(video_id, None)
    return True


def _is_profile_video_authorized(db, pid, video_id):
    if is_tracked_video(db, pid, video_id):
        return True
    if db.execute('select 1 from research_refs where profile_id=? and video_id=?', (pid, video_id)).fetchone():
        return True
    if db.execute('select 1 from breakdown_items where profile_id=? and video_id=?', (pid, video_id)).fetchone():
        return True
    if re.fullmatch(r'[A-Za-z0-9_-]{4,64}', video_id):
        pat = f'%"{video_id}"%'
        if db.execute('select 1 from track_video_results where profile_id=? and document like ? limit 1', (pid, pat)).fetchone():
            return True
        if db.execute('select 1 from survey_search_cache where profile_id=? and items_json like ? limit 1', (pid, pat)).fetchone():
            return True
    return False


def _fallback_cover_url(db, pid, video_id):
    row = db.execute('select cover from videos where aweme_id=?', (video_id,)).fetchone()
    url = (row['cover'] or '').strip() if row else ''
    if url:
        return url
    import json
    for r in db.execute('select items_json from survey_search_cache where profile_id=? order by fetched_at desc limit 24', (pid,)):
        try:
            items = json.loads(r['items_json'] or '[]')
        except (ValueError, TypeError):
            continue
        for it in items:
            if isinstance(it, dict) and str(it.get('aweme_id') or it.get('id') or '') == video_id:
                c = str(it.get('cover') or '').strip()
                if c:
                    return c
    return ''


def get_cover(db, pid, video_id, fetch=True, fetcher=None):
    workbench.profile(db, pid)
    if not isinstance(video_id, str) or not video_id:
        raise ValueError('找不到这条作品的封面。')
    if not _is_profile_video_authorized(db, pid, video_id):
        raise ValueError('找不到这条作品的封面。')
    cached = db.execute('select mime,image,observed_at from video_covers where video_id=?', (video_id,)).fetchone()
    if cached:
        return dict(mime=cached['mime'], image=bytes(cached['image']), observed_at=cached['observed_at'])
    if not fetch or os.environ.get('BAOKUAN_DISABLE_COVER_FETCH') == '1':
        return None
    url = _fallback_cover_url(db, pid, video_id)
    if not url:
        return None
    now = time.time()
    failed = _FAILED_COVERS.get(video_id)
    if failed and failed[0] == url and failed[1] > now:
        return None
    if cache_cover(db, video_id, url, fetcher=fetcher):
        cached = db.execute('select mime,image,observed_at from video_covers where video_id=?', (video_id,)).fetchone()
        if cached:
            return dict(mime=cached['mime'], image=bytes(cached['image']), observed_at=cached['observed_at'])
    _FAILED_COVERS[video_id] = (url, now + COVER_FAIL_TTL)
    return None


def _video_topics(db, pid, v, done_ids, done_titles, links):
    report = v.get('car_comments') or {}
    if report.get('status') != 'done':
        return []
    actual = {}
    for raw in v.get('comments') or []:
        if isinstance(raw, dict) and raw.get('id') is not None and isinstance(raw.get('text'), str) and raw['text'].strip():
            cid = str(raw['id'])
            if cid not in actual:
                actual[cid] = dict(
                    id=cid,
                    text=raw['text'],
                    likes=today_recommendations.comment_number(raw.get('likes')),
                    replies=today_recommendations.comment_number(raw.get('replies')),
                )
    insight = v.get('comment_insights') or today_recommendations.comment_insights(v)
    top_ids = {c['id'] for c in insight.get('top_comments') or []}
    version = report.get('source_hash') or ''
    items = []
    for index, group in enumerate(report.get('topics') or []):
        if not isinstance(group, dict):
            continue
        question = str(group.get('question') or '').strip()
        if not question:
            continue
        selected = [actual[cid] for cid in dict.fromkeys(map(str, group.get('comment_ids') or [])) if cid in actual]
        count = len(selected)
        quotes = []
        for q in group.get('quotes') or []:
            if not isinstance(q, dict):
                continue
            saved_c = actual.get(str(q.get('id')))
            if saved_c and saved_c['text'] == q.get('text'):
                quotes.append(dict(id=saved_c['id'], text=saved_c['text'], likes=saved_c['likes']))
        if not quotes and selected:
            ranked = sorted(selected, key=lambda c: (c['likes'] or 0, c['replies'] or 0), reverse=True)
            quotes = [dict(id=c['id'], text=c['text'], likes=c['likes']) for c in ranked[:2]]
        high_liked = any(c['id'] in top_ids for c in selected) or any(q['id'] in top_ids for q in quotes)
        if count < 2 and not (count == 1 and high_liked):
            continue
        ident = f"comment:{v['id']}:{index}"
        saved_id = links.get(ident)
        if not saved_id and version:
            prior = db.execute('''select topic_id from car_comment_topic_links where profile_id=? and video_id=?
              and source_hash=? and topic_index=?''', (pid, v['id'], version, index)).fetchone()
            saved_id = prior[0] if prior else None
        if saved_id and not db.execute(
            "select 1 from production_topics where id=? and profile_id=? and stage!='parked'", (saved_id, pid)
        ).fetchone():
            saved_id = None
        max_likes = max((c['likes'] or 0 for c in selected), default=0)
        likes_sum = sum(c['likes'] or 0 for c in selected)
        likes_complete = all(c['likes'] is not None for c in selected)
        is_done = ident in done_ids or today_recommendations.title_key(question) in done_titles
        items.append(dict(
            id=ident,
            video_id=v['id'],
            topic_index=index,
            title=question,
            one=question,
            source='评论选题',
            demand_signal='反复提问' if count >= 2 else '单条高赞线索',
            comment_count=count,
            likes=likes_sum,
            likes_complete=likes_complete,
            max_comment_likes=max_likes,
            verified_quotes=quotes[:2],
            opening=group.get('opening') or '',
            angle=group.get('shoot') or '',
            fav=bool(saved_id),
            saved_id=saved_id,
            done=is_done,
        ))
    items.sort(key=lambda t: (t['comment_count'] >= 2, t['comment_count'], t['max_comment_likes'], t['likes']), reverse=True)
    return items


def build(db, pid, videos, creators):
    """Build the continuous creator feed payload (purely read-only)."""
    tracked = tracked_rows(db, pid)
    video_map = {v['id']: v for v in videos}
    creator_map = {c['id']: c for c in creators}
    viewed_map = {r['video_id']: r['viewed_at'] for r in db.execute(
        'select video_id,viewed_at from studio_video_views where profile_id=?', (pid,))}
    cached_covers = {r[0] for r in db.execute('select video_id from video_covers')}
    slots = {r['creator_id']: dict(r) for r in db.execute('select * from latest_creator_slots')}
    done_rows = db.execute('select source_id,title from studio_done where profile_id=?', (pid,)).fetchall()
    done_ids = {r['source_id'] for r in done_rows if r['source_id']}
    done_titles = {today_recommendations.title_key(r['title']) for r in done_rows if r['title']}
    links = {r['source_id']: r['topic_id'] for r in db.execute(
        'select source_id,topic_id from studio_topic_sources where profile_id=?', (pid,))}

    per_creator = {}
    creator_likes = defaultdict_likes = {}
    for row in tracked:
        vid = row['video_id']
        cid = row['creator_id']
        v = video_map.get(vid)
        if not v:
            continue
        lk = today_recommendations.number(v.get('like'))
        if isinstance(lk, int) and lk > 0:
            defaultdict_likes.setdefault(cid, []).append(lk)
    creator_medians = {
        cid: int(round(statistics.median(vals)))
        for cid, vals in defaultdict_likes.items()
        if len(vals) >= 2
    }
    persona = workbench.persona(db, pid)

    items = []
    for row in tracked:
        vid = row['video_id']
        cid = row['creator_id']
        v = video_map.get(vid)
        c = creator_map.get(cid)
        if not v or not c:
            continue
        viewed_at = viewed_map.get(vid, '')
        viewed = bool(viewed_at)
        slot = slots.get(cid) or {}
        insight = v.get('comment_insights') or today_recommendations.comment_insights(v)
        topics = _video_topics(db, pid, v, done_ids, done_titles, links)
        has_cover = bool((v.get('cover') or '').strip() or vid in cached_covers)
        cover_url = f'/api/workbench/video-cover?profile={pid}&id={vid}' if has_cover else ''
        published_at = v.get('published_at') or v.get('pub') or ''
        epoch = row['published_epoch']
        if not published_at and epoch is not None:
            published_at = datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec='seconds')
        stat = per_creator.setdefault(cid, dict(total=0, unread=0, latest_epoch=-1.0, latest_at=''))
        stat['total'] += 1
        if not viewed:
            stat['unread'] += 1
        if epoch is not None and epoch > stat['latest_epoch']:
            stat['latest_epoch'] = epoch
            stat['latest_at'] = published_at
        med_likes = creator_medians.get(cid)
        entry = dict(
            id=vid,
            creator_id=cid,
            creator_name=c['name'],
            creator_avatar=c.get('avatar') or '',
            creator_enabled=bool(c.get('enabled')),
            creator_status=c.get('status') or ('已启用' if c.get('enabled') else '已暂停'),
            title=v.get('title') or v.get('desc') or '未命名作品',
            url=v.get('url') or '',
            published_at=published_at,
            published_epoch=epoch,
            date=v.get('date') or (published_at[:10] if published_at else ''),
            cover_url=cover_url,
            has_cached_cover=vid in cached_covers,
            viewed=viewed,
            viewed_at=viewed_at,
            likes=today_recommendations.number(v.get('like')),
            comments=today_recommendations.number(v.get('cmt')),
            views=today_recommendations.number(v.get('play')),
            favorites=today_recommendations.number(v.get('fav')),
            shares=today_recommendations.number(v.get('shares')),
            duration=today_recommendations.number(v.get('dur')),
            median_likes=med_likes,
            sample_count=insight.get('sample_count', 0),
            comment_insights=insight,
            topics=topics,
            collection=v.get('collection') or {},
            checked_at=slot.get('checked_at') or c.get('last') or '',
            source_note=v.get('source_note') or '',
            has_report=bool(v.get('report')),
        )
        entry.update(viral_prob.score_creator_video(entry, median_likes=med_likes, persona=persona))
        items.append(entry)

    creator_cards = []
    issues = []
    checked_times = []
    for c in creators:
        cid = c['id']
        slot = slots.get(cid) or {}
        stat = per_creator.get(cid) or dict(total=0, unread=0, latest_epoch=-1.0, latest_at='')
        checked_at = slot.get('checked_at') or c.get('last') or ''
        if checked_at:
            checked_times.append(checked_at)
        err = (slot.get('error') or c.get('error') or '').strip()
        if c.get('enabled') and err:
            issues.append(dict(creator_id=cid, creator=c['name'], message=err))
        creator_cards.append(dict(
            id=cid,
            name=c['name'],
            url=c.get('url') or '',
            avatar=c.get('avatar') or '',
            followers=c.get('followers'),
            signature=c.get('signature') or '',
            enabled=bool(c.get('enabled')),
            status=c.get('status') or ('已启用' if c.get('enabled') else '已暂停'),
            video_count=stat['total'],
            unread_count=stat['unread'],
            median_likes=creator_medians.get(cid),
            latest_published_at=stat['latest_at'],
            latest_published_epoch=stat['latest_epoch'] if stat['latest_epoch'] > 0 else None,
            checked_at=checked_at,
            error=err,
            added_epoch=c.get('added_epoch') or 0,
        ))
    creator_cards.sort(key=lambda c: (c['enabled'], c['latest_published_epoch'] or -1.0, c['added_epoch']), reverse=True)
    for c in creator_cards:
        c.pop('added_epoch', None)

    enabled_count = sum(1 for c in creator_cards if c['enabled'])
    paused_count = len(creator_cards) - enabled_count
    unread_videos = sum(1 for item in items if not item['viewed'])
    last_checked_at = max(checked_times, key=lambda s: (latest.parse_epoch(s) or -1.0, s)) if checked_times else ''
    return dict(
        creators=creator_cards,
        items=items,
        total_creators=len(creator_cards),
        enabled_creators=enabled_count,
        paused_creators=paused_count,
        total_videos=len(items),
        unread_videos=unread_videos,
        last_checked_at=last_checked_at,
        issues=issues,
        connection=radar.setting(db, 'qovia_connection_state') or {},
    )
