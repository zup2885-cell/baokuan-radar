"""Video breakdown (#hen) workbench: standalone link/local imports, whisper transcription,
stale-profile detection, on-demand grounded analysis, and unified extension ideas."""
import hashlib
import ipaddress
import json
import math
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import uuid

import evidence
import latest
import radar
import today_recommendations
import workbench

ALLOWED_MEDIA_EXTS = {
    '.mp4', '.mov', '.m4v', '.mkv', '.webm',
    '.mp3', '.m4a', '.wav', '.aac', '.flac',
}
MAX_MEDIA_BYTES = 300 * 1024 * 1024  # 300 MB
FAKE_IP_NET = ipaddress.ip_network('198.18.0.0/15')
DOUYIN_REDIRECT_HOSTS = (
    'v.douyin.com', 'douyin.com', 'www.douyin.com',
    'iesdouyin.com', 'www.iesdouyin.com', 'm.douyin.com',
)
CANONICAL_LINK_RE = re.compile(
    r'https?://(?:www\.|m\.)?(?:douyin\.com/(?:video|note)|iesdouyin\.com/share/video)/(\d{10,24})(?:[/?#\s]|$)'
)
SHORT_LINK_RE = re.compile(r'https?://v\.douyin\.com/[A-Za-z0-9_-]+/?')
TIMESTAMP_LINE_RE = re.compile(r'^\s*[\[\(]?(\d{1,2}:\d{2}(?::\d{2})?)[\]\)]?\s+(.*)$')
SOURCE_LABELS = {
    'creator': '对标博主',
    'manual_link': '手动链接',
    'local_media': '本地视频',
    'track_hot': '赛道热点',
    'lowfan': '低粉爆款',
}
TRANSCRIPT_SOURCE_LABELS = {
    'whisper': '本机语音转写',
    'manual': '手动填写',
    'qovia-xingtu': 'Qovia 字幕',
    'aliyun-asr': '百炼识别',
    'subtitles': '平台字幕',
}


def init_schema(db):
    db.executescript('''
      create table if not exists breakdown_items(
        profile_id text not null,
        video_id text not null,
        source_kind text not null default 'manual_link',
        source_label text not null default '',
        file_name text not null default '',
        created_at text not null,
        updated_at text not null,
        primary key(profile_id, video_id)
      );
      create table if not exists breakdown_transcripts(
        video_id text primary key,
        segments text not null default '[]',
        duration real,
        updated_at text not null
      );
      create table if not exists breakdown_report_meta(
        profile_id text not null,
        video_id text not null,
        report_version text not null,
        profile_hash text not null,
        profile_summary text not null default '',
        analyzed_at text not null,
        material_hash text not null default '',
        primary key(profile_id, video_id)
      );
      create table if not exists breakdown_item_state(
        profile_id text not null,
        video_id text not null,
        last_error text not null default '',
        updated_at text not null,
        primary key(profile_id, video_id)
      );
      create table if not exists breakdown_picks(
        profile_id text not null,
        video_id text not null,
        created_at text not null,
        primary key(profile_id, video_id)
      );
    ''')
    cols = {r['name'] for r in db.execute('pragma table_info(breakdown_report_meta)')}
    if 'material_hash' not in cols:
        db.execute("alter table breakdown_report_meta add column material_hash text not null default ''")
    db.commit()


def format_time(seconds):
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
        return ''
    total = int(math.floor(seconds + 0.5))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f'{h:02d}:{m:02d}:{s:02d}'
    return f'{m:02d}:{s:02d}'


def _safe_nonneg_float(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return float(value)


def _parse_clock(clock):
    try:
        parts = [int(p) for p in clock.split(':')]
    except ValueError:
        return None
    if len(parts) == 2:
        minutes, seconds = parts
        if 0 <= minutes <= 999 and 0 <= seconds < 60:
            return float(minutes * 60 + seconds)
        return None
    if len(parts) == 3:
        hours, minutes, seconds = parts
        if 0 <= hours <= 99 and 0 <= minutes < 60 and 0 <= seconds < 60:
            return float(hours * 3600 + minutes * 60 + seconds)
        return None
    return None


def parse_transcript_lines(raw_text):
    """Split raw transcript text; strip optional leading timestamps into structured segments."""
    lines = [line.strip() for line in str(raw_text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n') if line.strip()]
    plain_lines = []
    segments = []
    saw_timestamp = False
    for line in lines:
        m = TIMESTAMP_LINE_RE.match(line)
        if m and m.group(2).strip():
            clock = m.group(1)
            parsed_sec = _parse_clock(clock)
            if parsed_sec is not None:
                saw_timestamp = True
                body = m.group(2).strip()
                plain_lines.append(body)
                segments.append({'time': format_time(parsed_sec), 'start': parsed_sec, 'end': None, 'text': body})
                continue
        plain_lines.append(line)
        segments.append({'time': '', 'start': None, 'end': None, 'text': line})
    return '\n'.join(plain_lines), (segments if saw_timestamp else [])


def get_transcript_segments(db, vid, plain_text):
    row = db.execute('select segments from breakdown_transcripts where video_id=?', (vid,)).fetchone()
    if row:
        try:
            segs = json.loads(row['segments'] or '[]')
            if isinstance(segs, list) and segs:
                return [
                    {
                        'time': str(s.get('time') or (format_time(s.get('start')) if s.get('start') is not None else '')),
                        'start': s.get('start'),
                        'end': s.get('end'),
                        'text': str(s.get('text') or '').strip(),
                    }
                    for s in segs
                    if isinstance(s, dict) and str(s.get('text') or '').strip()
                ]
        except (ValueError, TypeError):
            pass
    return [{'time': '', 'start': None, 'end': None, 'text': line.strip()}
            for line in str(plain_text or '').splitlines() if line.strip()]


def profile_signature(db, pid):
    prof = workbench.profile(db, pid)
    setup = radar.setting(db, 'recommendation_setup:' + pid) or {}
    confirmed_at = str(setup.get('confirmed_at') or '')
    row = db.execute('select updated_at from research_profiles where id=?', (pid,)).fetchone()
    profile_updated_at = str(row['updated_at'] or '') if row else ''
    payload = {
        'persona': workbench.persona(db, pid),
        'field': str(prof.get('field') or '').strip(),
        'audience': str(prof.get('audience') or '').strip(),
        'keywords': sorted(str(k).strip() for k in (prof.get('keywords') or []) if str(k).strip()),
        'constraints': str(prof.get('constraints') or '').strip(),
    }
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    summary = payload['field'] or str(prof.get('name') or '当前创作方向')
    return {
        'hash': digest,
        'field': payload['field'],
        'audience': payload['audience'],
        'summary': summary,
        'confirmed_at': confirmed_at,
        'updated_at': profile_updated_at,
    }


def _material_hash(transcript_text, comments):
    norm_transcript = re.sub(r'\s+', ' ', str(transcript_text or '')[:12000]).strip()
    norm_comments = [
        re.sub(r'\s+', ' ', str((c.get('text') if isinstance(c, dict) else c) or '')[:1000]).strip()
        for c in (comments or [])[:200]
    ]
    payload = {'transcript': norm_transcript, 'comments': norm_comments}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def set_item_error(db, pid, vid, message):
    db.execute(
        '''insert into breakdown_item_state(profile_id,video_id,last_error,updated_at)
           values(?,?,?,?)
           on conflict(profile_id,video_id) do update set last_error=excluded.last_error,updated_at=excluded.updated_at''',
        (pid, vid, str(message or '')[:300], workbench.stamp()),
    )
    db.commit()


def clear_item_error(db, pid, vid):
    db.execute('delete from breakdown_item_state where profile_id=? and video_id=?', (pid, vid))
    db.commit()


def _qovia_ready(db):
    conn = radar.setting(db, 'qovia_connection_state') or {}
    return bool(conn.get('douyin') is True and conn.get('xingtu') is True)


def delete_orphan_local_video(db, pid, vid):
    if not str(vid or '').startswith('local_'):
        return
    row = db.execute("select transcript from videos where aweme_id=? and platform='local'", (vid,)).fetchone()
    if row and (row['transcript'] or '').strip():
        return
    db.execute('delete from breakdown_item_state where profile_id=? and video_id=?', (pid, vid))
    db.execute('delete from breakdown_items where profile_id=? and video_id=?', (pid, vid))
    db.execute('delete from research_refs where profile_id=? and video_id=?', (pid, vid))
    if not db.execute('select 1 from research_refs where video_id=?', (vid,)).fetchone():
        db.execute("delete from videos where aweme_id=? and platform='local'", (vid,))
    db.commit()


def is_report_stale(db, pid, vid, ev, sig, current_transcript='', current_comments=None, current_title=''):
    if not ev or not ev.get('report'):
        return False, '', ''
    report_version = str(ev.get('report_version') or '')
    report_at = str(ev.get('report_at') or '')
    meta = db.execute(
        'select report_version, profile_hash, material_hash, analyzed_at from breakdown_report_meta where profile_id=? and video_id=?',
        (pid, vid),
    ).fetchone()
    cur_mat_hash = _material_hash(current_transcript, current_comments or [])
    mat_row = db.execute(
        'select report_material from reference_evidence where profile_id=? and video_id=?',
        (pid, vid),
    ).fetchone()
    mat_doc = None
    if mat_row and (mat_row['report_material'] or '').strip():
        try:
            parsed = json.loads(mat_row['report_material'])
            if isinstance(parsed, dict):
                mat_doc = parsed
        except (ValueError, TypeError):
            mat_doc = None
    if meta and report_version and meta['report_version'] == report_version and (meta['material_hash'] or ''):
        if meta['material_hash'] != cur_mat_hash:
            return True, 'material', '逐字稿或评论资料已更新，这份拆解是基于旧资料生成的，建议重新拆解。'
    elif mat_doc:
        saved_hash = _material_hash(mat_doc.get('transcript') or '', mat_doc.get('comments') or [])
        if saved_hash != cur_mat_hash:
            return True, 'material', '逐字稿或评论资料已更新，这份拆解是基于旧资料生成的，建议重新拆解。'

    if mat_doc and 'title' in mat_doc:
        saved_title = re.sub(r'\s+', ' ', str(mat_doc.get('title') or '')[:4000]).strip()
        cur_title = re.sub(r'\s+', ' ', str(current_title or '')[:4000]).strip()
        if saved_title != cur_title:
            return True, 'material', '视频标题已修改，这份拆解是基于旧标题生成的，建议重新拆解。'

    if meta and report_version and meta['report_version'] == report_version:
        if meta['profile_hash'] == sig['hash']:
            return False, '', ''
        return True, 'profile', '当前创作方向已调整，这份拆解是基于旧方向生成的，建议重新拆解。'
    rep_epoch = latest.parse_epoch(report_at)
    conf_epoch = latest.parse_epoch(sig.get('confirmed_at') or '')
    if conf_epoch is not None and (rep_epoch is None or rep_epoch < conf_epoch):
        day_label = report_at[:10] if report_at else '历史'
        return True, 'profile', f'旧定位拆解（{day_label} 生成，早于当前方向确认），建议按当前方向重拆。'
    upd_epoch = latest.parse_epoch(sig.get('updated_at') or '')
    if upd_epoch is not None and rep_epoch is not None and rep_epoch + 60 < upd_epoch:
        day_label = report_at[:10] if report_at else '历史'
        return True, 'profile', f'旧版本拆解（{day_label} 生成，早于最近一次定位更新），建议按当前方向重拆。'
    return False, '', ''


def _allowed_douyin_url(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or parsed.username or parsed.password:
        return False
    host = (parsed.hostname or '').lower()
    if host not in DOUYIN_REDIRECT_HOSTS:
        return False
    try:
        infos = socket.getaddrinfo(host, 443 if parsed.scheme == 'https' else 80, type=socket.SOCK_STREAM)
        return bool(infos) and all(
            (ip.is_global or (ip.version == 4 and ip in FAKE_IP_NET))
            for ip in (ipaddress.ip_address(a[4][0].split('%')[0]) for a in infos)
        )
    except (OSError, ValueError):
        return False


class _SafeDouyinRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed_douyin_url(newurl):
            raise ValueError('短链接跳转地址不属于抖音域名，请打开后复制完整链接。')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def resolve_short_url(short_url):
    if not _allowed_douyin_url(short_url):
        raise ValueError('短链接无法校验或不在抖音域名内，请在浏览器打开后复制完整的 douyin.com/video/数字 链接。')
    opener = urllib.request.build_opener(_SafeDouyinRedirect())
    req = urllib.request.Request(short_url, headers={'User-Agent': radar.UA})
    try:
        with opener.open(req, timeout=8) as resp:
            final_url = resp.geturl() or ''
    except ValueError:
        raise
    except (OSError, urllib.error.URLError):
        raise ValueError('短链接解析失败（网络受限或平台拦截），请在抖音/浏览器打开后复制完整链接，或直接导入本地视频。') from None
    match = CANONICAL_LINK_RE.search(final_url)
    if not match:
        raise ValueError('未能从短链接解析出作品编号，请复制包含 douyin.com/video/数字 的完整链接。')
    return match.group(1)


def _extract_caption_from_share_text(raw_text):
    cleaned = SHORT_LINK_RE.sub('', raw_text or '')
    cleaned = CANONICAL_LINK_RE.sub('', cleaned)
    cleaned = re.sub(r'https?://\S+', '', cleaned)
    cleaned = re.sub(r'^\s*\d+(?:\.\d+)?\s+', '', cleaned)
    cleaned = re.sub(r'复制此链接.*?直接观看视频[!！]?', '', cleaned)
    cleaned = re.sub(r'复制打开抖音.*?看看', '', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip(' ：:，,。-—|｜')
    return cleaned[:160]


def _is_member_video(db, pid, vid):
    import creator_feed
    if creator_feed.is_tracked_video(db, pid, vid):
        return True
    if db.execute('select 1 from breakdown_items where profile_id=? and video_id=?', (pid, vid)).fetchone():
        return True
    try:
        return bool(db.execute('select 1 from breakdown_picks where profile_id=? and video_id=?', (pid, vid)).fetchone())
    except Exception:
        return False


def import_links(db, pid, raw_text, title='', author='', source_kind='manual_link', resolver=None):
    import creator_feed
    workbench.profile(db, pid)
    text = workbench.text(raw_text, '抖音链接', 8000, True)
    custom_title = workbench.text(title or '', '视频标题', 300)
    custom_author = workbench.text(author or '', '作者', 80)
    if source_kind not in ('manual_link', 'track_hot'):
        source_kind = 'manual_link'

    ids = []
    for m in CANONICAL_LINK_RE.finditer(text):
        ids.append(m.group(1))
    for m in SHORT_LINK_RE.finditer(text):
        resolved = (resolver or resolve_short_url)(m.group(0))
        if resolved:
            ids.append(resolved)
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise ValueError('没有识别到抖音视频链接。请粘贴 douyin.com/video/数字、v.douyin.com 短链或抖音分享文案。')
    if len(ids) > 10:
        raise ValueError('一次最多导入 10 条链接，请分批粘贴。')

    fallback_caption = _extract_caption_from_share_text(text) if len(ids) == 1 else ''
    moment = workbench.stamp()
    imported = []
    for vid in ids:
        existing = db.execute('select * from videos where aweme_id=?', (vid,)).fetchone()
        if not existing:
            item_title = (custom_title if len(ids) == 1 and custom_title else '') or fallback_caption or f'抖音视频 {vid[-6:]}'
            db.execute(
                '''insert into videos(aweme_id,day,keyword,url,desc,author,platform,status,created_at,updated_at)
                   values(?,?,?,?,?,?,'douyin','imported',?,?)''',
                (vid, radar.today(), '手动拆解导入', 'https://www.douyin.com/video/' + vid,
                 item_title, custom_author if len(ids) == 1 else '', moment, moment),
            )
        else:
            if len(ids) == 1:
                new_title = custom_title if custom_title and (not (existing['desc'] or '').strip() or existing['desc'].startswith('抖音视频 ')) else existing['desc']
                new_author = custom_author if custom_author and not (existing['author'] or '').strip() else existing['author']
                if new_title != existing['desc'] or new_author != existing['author']:
                    db.execute('update videos set desc=?,author=?,updated_at=? where aweme_id=?',
                               (new_title, new_author, moment, vid))

        db.execute(
            '''insert or ignore into research_refs(profile_id,video_id,role,judgement,selected,origin,added_at,updated_at)
               values(?,?,'unassigned','',0,'视频拆解手动导入',?,?)''',
            (pid, vid, moment, moment),
        )
        tracked = creator_feed.is_tracked_video(db, pid, vid)
        if tracked:
            db.execute(
                '''insert or replace into breakdown_picks(profile_id,video_id,created_at) values(?,?,?)''',
                (pid, vid, moment),
            )
        else:
            label = SOURCE_LABELS.get(source_kind, '手动链接')
            db.execute(
                '''insert into breakdown_items(profile_id,video_id,source_kind,source_label,file_name,created_at,updated_at)
                   values(?,?,?,?,'',?,?)
                   on conflict(profile_id,video_id) do update set updated_at=excluded.updated_at''',
                (pid, vid, source_kind, label, moment, moment),
            )
            db.execute(
                '''insert or replace into breakdown_picks(profile_id,video_id,created_at) values(?,?,?)''',
                (pid, vid, moment),
            )
        imported.append({'id': vid, 'tracked': tracked})
    db.commit()
    import video_tools
    if video_tools.enabled(db):
        for item in imported:video_tools.enqueue(db,pid,item['id'],retry=True)
    return {
        'imported': imported,
        'count': len(imported),
        'first_id': imported[0]['id'],
    }


def import_from_track_hot(db, pid, video_id):
    import creator_feed
    workbench.profile(db, pid)
    vid = workbench.text(video_id, '视频编号', 40, True)
    if not re.fullmatch(r'\d{10,24}', vid):
        raise ValueError('视频编号格式不正确。')
    moment = workbench.stamp()
    hot_row = db.execute(
        '''select r.document, r.observed_at,
                  coalesce(nullif(s.last_success_query,''), nullif(s.query,''), '赛道热点') as query_text
           from track_video_results r
           left join track_video_searches s on s.profile_id=r.profile_id and s.track=r.track
           where r.profile_id=? and r.video_id=?
           order by r.observed_at desc limit 1''',
        (pid, vid),
    ).fetchone()
    if hot_row:
        try:
            raw = json.loads(hot_row['document'])
        except (ValueError, TypeError):
            raise ValueError('赛道热点视频记录损坏，请重新搜索后再导入。') from None
        if not isinstance(raw, dict):
            raise ValueError('赛道热点视频记录格式不正确。')
        raw.setdefault('aweme_id', vid)
        workbench.save_public_items(db, pid, [raw], hot_row['query_text'], observed_at=hot_row['observed_at'])
    else:
        existing = db.execute("select 1 from videos where aweme_id=? and platform='douyin'", (vid,)).fetchone()
        if not existing:
            raise ValueError('未在赛道热点记录中找到这条视频。')
        db.execute(
            '''insert or ignore into research_refs(profile_id,video_id,role,judgement,selected,origin,added_at,updated_at)
               values(?,?,'unassigned','',0,'赛道热点导入',?,?)''',
            (pid, vid, moment, moment),
        )
    if not creator_feed.is_tracked_video(db, pid, vid):
        db.execute(
            '''insert into breakdown_items(profile_id,video_id,source_kind,source_label,file_name,created_at,updated_at)
               values(?,?,'track_hot','赛道热点','',?,?)
               on conflict(profile_id,video_id) do update set updated_at=excluded.updated_at''',
            (pid, vid, moment, moment),
        )
    db.commit()
    return {'id': vid}


def validate_media_filename(filename):
    clean = Path(str(filename or '').strip()).name
    ext = Path(clean).suffix.lower()
    if ext not in ALLOWED_MEDIA_EXTS:
        allowed = '、'.join(sorted(ALLOWED_MEDIA_EXTS))
        raise ValueError(f'暂不支持这种文件格式。支持：{allowed}')
    return clean[:180], ext


def create_local_video(db, pid, filename, title='', author=''):
    workbench.profile(db, pid)
    clean_name, _ = validate_media_filename(filename)
    custom_title = workbench.text(title or '', '视频标题', 300)
    custom_author = workbench.text(author or '', '作者', 80)
    display_title = custom_title or Path(clean_name).stem[:120] or '本地视频'
    vid = 'local_' + uuid.uuid4().hex[:12]
    moment = workbench.stamp()
    db.execute(
        '''insert into videos(aweme_id,day,keyword,url,desc,author,platform,status,created_at,updated_at)
           values(?,?,?,'',?,?,'local','imported',?,?)''',
        (vid, radar.today(), '本地视频导入', display_title, custom_author, moment, moment),
    )
    db.execute(
        '''insert or ignore into research_refs(profile_id,video_id,role,judgement,selected,origin,added_at,updated_at)
           values(?,?,'unassigned','',0,'本地视频导入',?,?)''',
        (pid, vid, moment, moment),
    )
    db.execute(
        '''insert into breakdown_items(profile_id,video_id,source_kind,source_label,file_name,created_at,updated_at)
           values(?,?,'local_media','本地视频',?,?,?)''',
        (pid, vid, clean_name, moment, moment),
    )
    db.commit()
    return vid


def _find_ffmpeg():
    return radar.find_ffmpeg()


def _invoke_whisper(media_path, language='zh'):
    if not radar.WHISPER_PYTHON.is_file() or not radar.WHISPER_MODEL.is_dir():
        return _official_whisper(media_path,language)
    result = subprocess.run(
        [str(radar.WHISPER_PYTHON), str(radar.HERE / 'transcribe.py'), str(radar.WHISPER_MODEL), str(media_path), language],
        capture_output=True, text=True, timeout=900,
    )
    lines = [ln for ln in (result.stdout or '').strip().splitlines() if ln.strip()]
    if result.returncode != 0 or not lines:
        return _official_whisper(media_path,language)
    try:
        doc = json.loads(lines[-1])
    except ValueError:
        return None
    if not isinstance(doc, dict) or not doc.get('ok'):
        return _official_whisper(media_path,language)
    return doc


def _official_whisper(media_path,language='zh'):
    import video_tools
    if not video_tools.TOOLS_PYTHON.is_file() or not (video_tools.TOOLS_ROOT/'models/base.pt').is_file():return None
    try:
        doc=json.loads(video_tools.run([video_tools.TOOLS_PYTHON,radar.HERE/'tool_whisper.py',media_path,language],timeout=900))
        return doc if isinstance(doc,dict) and doc.get('ok') else None
    except (ValueError,OSError):return None


def run_local_whisper(media_path, language='zh'):
    doc = _invoke_whisper(media_path, language)
    if doc is None:
        ffmpeg = _find_ffmpeg()
        if ffmpeg:
            radar.MEDIA.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(prefix='vb-wav-', suffix='.wav', dir=radar.MEDIA, delete=False) as tmp:
                wav_path = Path(tmp.name)
            try:
                conv = subprocess.run(
                    [ffmpeg, '-y', '-i', str(media_path), '-vn', '-ac', '1', '-ar', '16000', str(wav_path)],
                    capture_output=True, text=True, timeout=180,
                )
                if conv.returncode == 0 and wav_path.stat().st_size > 0:
                    doc = _invoke_whisper(wav_path, language)
            finally:
                try:
                    wav_path.unlink()
                except OSError:
                    pass
    if not doc:
        raise ValueError('本机语音转写未能解析这个文件；请确认文件含有人声音轨，或改为手动粘贴逐字稿。')
    raw_segments = doc.get('segments') if isinstance(doc.get('segments'), list) else []
    segments = []
    lines = []
    for seg in raw_segments:
        if not isinstance(seg, dict):
            continue
        t = str(seg.get('text') or '').strip()
        if not t:
            continue
        if language == 'zh':
            t = radar.simplified(t)
        start = _safe_nonneg_float(seg.get('start'))
        end = _safe_nonneg_float(seg.get('end'))
        segments.append({
            'start': start,
            'end': end,
            'time': format_time(start) if start is not None else '',
            'text': t,
        })
        lines.append(t)
    full_text = '\n'.join(lines).strip()
    if not full_text:
        raw_text = str(doc.get('text') or '').strip()
        full_text = radar.simplified(raw_text) if language == 'zh' else raw_text
    if len(re.sub(r'\W', '', full_text)) < 10:
        raise ValueError('视频中没有识别出足够的人声口播（可能是纯音乐或无声片段），可以手动粘贴逐字稿。')
    duration = doc.get('duration')
    return {
        'text': full_text,
        'segments': segments,
        'duration': float(duration) if not isinstance(duration, bool) and isinstance(duration, (int, float)) and math.isfinite(duration) and duration > 0 else None,
    }


def transcribe_media_file(db, pid, vid, media_path, language='zh', runner=None, auto_analyze=False, analyzer=None):
    target = Path(media_path)
    try:
        if not _is_member_video(db, pid, vid):
            raise ValueError('找不到这条视频记录。')
        if language not in ('zh', 'en'):
            language = 'zh'
        res = (runner or run_local_whisper)(target, language)
        text = str(res.get('text') or '').strip()
        if len(re.sub(r'\W', '', text)) < 10:
            raise ValueError('没有识别出可用的口播文字，请改为手动粘贴逐字稿。')
        raw_segments = res.get('segments') if isinstance(res.get('segments'), list) else []
        segments = []
        for seg in raw_segments:
            if not isinstance(seg, dict):
                continue
            seg_text = str(seg.get('text') or '').strip()
            if not seg_text:
                continue
            start = _safe_nonneg_float(seg.get('start'))
            end = _safe_nonneg_float(seg.get('end'))
            seg_time = str(seg.get('time') or (format_time(start) if start is not None else ''))
            segments.append({'start': start, 'end': end, 'time': seg_time, 'text': seg_text})
        raw_dur = _safe_nonneg_float(res.get('duration'))
        duration = raw_dur if raw_dur and raw_dur > 0 else None
        moment = workbench.stamp()
        db.execute(
            '''update videos set transcript=?,transcript_source='whisper',
                 duration=coalesce(duration,?),updated_at=? where aweme_id=?''',
            (text, duration, moment, vid),
        )
        db.execute(
            '''insert into breakdown_transcripts(video_id,segments,duration,updated_at)
               values(?,?,?,?)
               on conflict(video_id) do update set segments=excluded.segments,duration=coalesce(excluded.duration,breakdown_transcripts.duration),updated_at=excluded.updated_at''',
            (vid, workbench.encode(segments), duration, moment),
        )
        db.execute(
            'insert or ignore into research_observations(video_id,observed_at,origin,document) values(?,?,?,?)',
            (vid, moment, '本地音视频语音转写', workbench.encode({'transcript_length': len(text), 'segments': len(segments), 'duration': duration})),
        )
        db.execute('update breakdown_items set updated_at=? where profile_id=? and video_id=?', (moment, pid, vid))
        db.execute('delete from breakdown_item_state where profile_id=? and video_id=?', (pid, vid))
        db.commit()
    except Exception as exc:
        err_msg = str(exc)[:300] or '本地音视频转写失败，可以改为手动粘贴逐字稿。'
        set_item_error(db, pid, vid, err_msg)
        raise ValueError(err_msg) from None
    finally:
        try:
            target.unlink()
        except OSError:
            pass

    if auto_analyze:
        try:
            analyze_video(db, pid, vid, analyzer=analyzer)
            return f'转写并拆解完成（共 {len(text)} 字，原始临时文件已自动清理）。'
        except Exception as exc:
            msg = f'逐字稿已保存（共 {len(text)} 字），但自动拆解未完成：{str(exc)[:120]}。可点「按当前方向拆解」重试。'
            set_item_error(db, pid, vid, msg)
            return msg
    return f'本地音视频转写完成（共 {len(text)} 字，已保留时间段并清理临时文件）。'


def save_transcript(db, pid, vid, raw_transcript, title=None, author=None):
    import creator_feed
    workbench.profile(db, pid)
    if not _is_member_video(db, pid, vid):
        raise ValueError('找不到这条视频记录。')
    cleaned_raw = workbench.text(raw_transcript, '逐字稿', 60000, True)
    plain_text, segments = parse_transcript_lines(cleaned_raw)
    if not plain_text.strip():
        raise ValueError('请填写逐字稿内容。')
    moment = workbench.stamp()
    db.execute(
        "update videos set transcript=?,transcript_source='manual',updated_at=? where aweme_id=?",
        (plain_text, moment, vid),
    )
    if segments:
        db.execute(
            '''insert into breakdown_transcripts(video_id,segments,duration,updated_at)
               values(?,?,null,?)
               on conflict(video_id) do update set segments=excluded.segments,updated_at=excluded.updated_at''',
            (vid, workbench.encode(segments), moment),
        )
    else:
        db.execute('delete from breakdown_transcripts where video_id=?', (vid,))

    if not creator_feed.is_any_tracked_video(db, vid):
        if title is not None and str(title).strip():
            new_title = workbench.text(title, '视频标题', 300, True)
            db.execute('update videos set desc=?,updated_at=? where aweme_id=?', (new_title, moment, vid))
        if author is not None:
            new_author = workbench.text(author, '作者', 80)
            db.execute('update videos set author=?,updated_at=? where aweme_id=?', (new_author, moment, vid))
        db.execute('update breakdown_items set updated_at=? where profile_id=? and video_id=?', (moment, pid, vid))

    db.execute(
        'insert or ignore into research_observations(video_id,observed_at,origin,document) values(?,?,?,?)',
        (vid, moment, '手动补充逐字稿', workbench.encode({'transcript_length': len(plain_text)})),
    )
    db.execute('delete from breakdown_item_state where profile_id=? and video_id=?', (pid, vid))
    db.commit()
    return {'video_id': vid, 'transcript_length': len(plain_text), 'has_timestamps': bool(segments)}


def update_meta(db, pid, vid, title=None, author=None):
    import creator_feed
    workbench.profile(db, pid)
    if not _is_member_video(db, pid, vid):
        raise ValueError('找不到这条视频记录。')
    if creator_feed.is_any_tracked_video(db, vid):
        raise ValueError('已关注对标博主的作品标题和作者保持原始记录，不支持手动改写。')
    moment = workbench.stamp()
    if title is not None:
        clean_title = workbench.text(title, '视频标题', 300, True)
        db.execute('update videos set desc=?,updated_at=? where aweme_id=?', (clean_title, moment, vid))
    if author is not None:
        clean_author = workbench.text(author, '作者', 80)
        db.execute('update videos set author=?,updated_at=? where aweme_id=?', (clean_author, moment, vid))
    db.execute('update breakdown_items set updated_at=? where profile_id=? and video_id=?', (moment, pid, vid))
    db.commit()
    return {'video_id': vid}


def remove_item(db, pid, vid):
    import creator_feed
    workbench.profile(db, pid)
    if creator_feed.is_tracked_video(db, pid, vid):
        raise ValueError('这是已关注对标博主的作品，请在「对标分析」里管理博主。')
    changed = db.execute('delete from breakdown_items where profile_id=? and video_id=?', (pid, vid)).rowcount
    db.execute('delete from breakdown_item_state where profile_id=? and video_id=?', (pid, vid))
    try:
        db.execute('delete from breakdown_picks where profile_id=? and video_id=?', (pid, vid))
    except Exception:
        pass
    db.commit()
    if not changed:
        raise ValueError('找不到这条临时拆解记录。')
    return {'video_id': vid}


def pick_videos(db, pid, video_ids):
    """Explicitly select 1..20 videos (from creators, lowfan search, or DB) into the breakdown workbench."""
    import creator_feed
    workbench.profile(db, pid)
    init_schema(db)
    if isinstance(video_ids, str):
        raw_ids = [video_ids]
    elif isinstance(video_ids, list):
        raw_ids = video_ids
    else:
        raise ValueError('请先勾选至少一条视频。')
    clean_ids = []
    for x in raw_ids:
        if isinstance(x, str) and x.strip():
            s = workbench.text(x.strip(), '视频编号', 80, True)
            if s not in clean_ids:
                clean_ids.append(s)
    if not clean_ids:
        raise ValueError('请先勾选至少一条视频。')
    if len(clean_ids) > 20:
        raise ValueError('一次最多选入 20 条视频。')

    moment = workbench.stamp()
    for vid in clean_ids:
        v_row = db.execute('select * from videos where aweme_id=?', (vid,)).fetchone()
        if not v_row:
            found = None
            for sr in db.execute('select items_json, fetched_at from survey_search_cache where profile_id=? order by fetched_at desc limit 24', (pid,)):
                try:
                    arr = json.loads(sr['items_json'] or '[]')
                except (ValueError, TypeError):
                    continue
                hit = next((it for it in arr if isinstance(it, dict) and str(it.get('aweme_id') or it.get('id') or '') == vid), None)
                if hit:
                    found = dict(hit)
                    break
            if not found:
                tr = db.execute('select document, observed_at from track_video_results where profile_id=? and video_id=? order by observed_at desc limit 1', (pid, vid)).fetchone()
                if tr:
                    try:
                        found = json.loads(tr['document'] or '{}')
                    except (ValueError, TypeError):
                        found = None
            if not found or not isinstance(found, dict):
                raise ValueError(f'找不到选中的视频记录（{vid}）。')
            db.execute(
                """insert or ignore into videos(aweme_id,day,keyword,url,desc,author,followers,likes,comments,favorites,shares,published_at,cover,play_url,duration,platform,status,created_at,updated_at)
                   values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'douyin','imported',?,?)""",
                (
                    vid, radar.today(), str(found.get('keyword') or '低粉爆款'),
                    str(found.get('url') or f'https://www.douyin.com/video/{vid}'),
                    str(found.get('title') or found.get('desc') or f'视频 {vid[-6:]}'),
                    str(found.get('author') or ''), found.get('followers'),
                    found.get('likes'), found.get('comments') or found.get('comments_count'),
                    found.get('favorites'), found.get('shares'),
                    str(found.get('published_at') or ''), str(found.get('cover') or ''),
                    str(found.get('play_url') or ''), found.get('duration'), moment, moment,
                ),
            )
            db.execute(
                '''insert or ignore into research_refs(profile_id,video_id,role,judgement,selected,origin,added_at,updated_at)
                   values(?,?,'unassigned','',0,'低粉爆款选入',?,?)''',
                (pid, vid, moment, moment),
            )
        tracked = creator_feed.is_tracked_video(db, pid, vid)
        if not tracked:
            db.execute(
                '''insert into breakdown_items(profile_id,video_id,source_kind,source_label,file_name,created_at,updated_at)
                   values(?,?,'lowfan','低粉爆款','',?,?)
                   on conflict(profile_id,video_id) do update set updated_at=excluded.updated_at''',
                (pid, vid, moment, moment),
            )
        db.execute(
            '''insert into breakdown_picks(profile_id,video_id,created_at) values(?,?,?)
               on conflict(profile_id,video_id) do update set created_at=excluded.created_at''',
            (pid, vid, moment),
        )
    db.commit()
    import video_tools
    if video_tools.enabled(db):
        for vid in clean_ids:
            video_tools.enqueue(db, pid, vid, retry=True)
    return {'picked': clean_ids, 'count': len(clean_ids), 'first_id': clean_ids[0]}


def unpick_video(db, pid, vid):
    """Remove any video (tracked or standalone) from the breakdown workbench without deleting source data."""
    import creator_feed
    workbench.profile(db, pid)
    init_schema(db)
    vid = workbench.text(vid, '视频编号', 80, True)
    db.execute('delete from breakdown_picks where profile_id=? and video_id=?', (pid, vid))
    db.execute('delete from breakdown_item_state where profile_id=? and video_id=?', (pid, vid))
    if not creator_feed.is_tracked_video(db, pid, vid):
        db.execute('delete from breakdown_items where profile_id=? and video_id=?', (pid, vid))
    try:
        db.execute(
            "update video_tool_jobs set status='cancelled',phase='已移出拆解台' where profile_id=? and video_id=? and status in ('queued','retry')",
            (pid, vid),
        )
    except Exception:
        pass
    db.commit()
    return {'video_id': vid}


def assert_can_analyze(db, pid, vid):
    workbench.profile(db, pid)
    if not _is_member_video(db, pid, vid):
        raise ValueError('找不到这条视频记录。')
    row = db.execute('select * from videos where aweme_id=?', (vid,)).fetchone()
    if not row:
        raise ValueError('找不到这条视频记录。')
    ev = evidence.get(db, pid, vid) or {}
    comments = ev.get('comments') or []
    transcript_chars = len(re.sub(r'\W', '', row['transcript'] or ''))
    if transcript_chars < 15 and not comments:
        raise ValueError('这条视频还没有逐字稿和评论样本，请先粘贴逐字稿或上传本地视频自动转写。')
    return row, comments


def analyze_video(db, pid, vid, analyzer=None):
    row, comments = assert_can_analyze(db, pid, vid)
    sig_before = profile_signature(db, pid)
    title_snap = (row['desc'] or '')[:4000]
    transcript_snap = (row['transcript'] or '')[:12000]
    comments_snap = [c['text'][:1000] for c in comments[:200]]
    mat_hash_before = _material_hash(transcript_snap, comments_snap)
    moment = workbench.stamp()
    db.execute(
        '''insert into reference_evidence(profile_id,video_id,status,requested_at,updated_at)
           values(?,?,'running',?,?)
           on conflict(profile_id,video_id) do update set status='running',error='',updated_at=excluded.updated_at''',
        (pid, vid, radar.now().timestamp(), moment),
    )
    db.commit()
    try:
        report = (analyzer or evidence.analyze)(db, pid, row, comments)
        radar.validate_result(report, 'evidence.json')
        evidence.validate_report(
            report,
            title_snap,
            transcript_snap,
            comments_snap,
        )
    except Exception as exc:
        err_msg = str(exc)[:300] or '拆解分析未通过核验，原资料已保留。'
        db.execute(
            "update reference_evidence set status='partial',error=?,updated_at=? where profile_id=? and video_id=?",
            (err_msg, workbench.stamp(), pid, vid),
        )
        set_item_error(db, pid, vid, err_msg)
        db.commit()
        raise ValueError(err_msg) from None

    version = uuid.uuid4().hex
    done_at = workbench.stamp()
    snapshot = {
        'title': title_snap,
        'transcript': transcript_snap,
        'comments': comments_snap,
    }
    db.execute(
        '''update reference_evidence
             set report=?,report_version=?,report_at=?,report_material=?,status='done',error='',updated_at=?
           where profile_id=? and video_id=?''',
        (workbench.encode(report), version, done_at, workbench.encode(snapshot), done_at, pid, vid),
    )
    db.execute(
        '''insert into breakdown_report_meta(profile_id,video_id,report_version,profile_hash,profile_summary,analyzed_at,material_hash)
           values(?,?,?,?,?,?,?)
           on conflict(profile_id,video_id) do update set
             report_version=excluded.report_version,profile_hash=excluded.profile_hash,
             profile_summary=excluded.profile_summary,analyzed_at=excluded.analyzed_at,
             material_hash=excluded.material_hash''',
        (pid, vid, version, sig_before['hash'], sig_before['summary'], done_at, mat_hash_before),
    )
    db.execute('update breakdown_items set updated_at=? where profile_id=? and video_id=?', (done_at, pid, vid))
    db.execute('delete from breakdown_item_state where profile_id=? and video_id=?', (pid, vid))
    db.commit()
    return {
        'video_id': vid,
        'report_version': version,
        'report_at': done_at,
        'message': '视频拆解完成（已按当前创作方向核验原句）。',
    }


def _active_saved_topic_id(db, pid, topic_id):
    if not topic_id:
        return ''
    row = db.execute(
        "select id from production_topics where id=? and profile_id=? and stage!='parked'",
        (topic_id, pid),
    ).fetchone()
    return row['id'] if row else ''


def _build_ideas(db, pid, v, links):
    vid = v['id']
    ev = v.get('evidence') or {}
    report = v.get('report') or {}
    report_ver = str(ev.get('report_version') or '')
    ver_tag = report_ver[:8] if report_ver else ''
    saved_ev_links = ev.get('saved_ideas') or {}
    car = v.get('car_comments') or {}
    car_groups = car.get('topics', []) if car.get('status') == 'done' else []
    car_hash = car.get('source_hash') or ''
    idea_checks = v.get('idea_checks') or []

    ideas = []
    seen_titles = set()

    for idx, g in enumerate(car_groups):
        title = str(g.get('question') or '').strip()
        if not title:
            continue
        ident = f'comment:{vid}:{idx}'
        saved = _active_saved_topic_id(db, pid, links.get(ident))
        if not saved and car_hash:
            prior = db.execute(
                '''select topic_id from car_comment_topic_links
                   where profile_id=? and video_id=? and source_hash=? and topic_index=?''',
                (pid, vid, car_hash, idx),
            ).fetchone()
            saved = _active_saved_topic_id(db, pid, prior['topic_id'] if prior else '')
        norm = re.sub(r'\s+', '', title).casefold()
        seen_titles.add(norm)
        count = g.get('comment_count') or 0
        ideas.append({
            'id': ident,
            'kind': 'comment',
            'index': idx,
            'title': title,
            'source_label': f'评论痛点 · {count} 条提到' if count else '评论痛点',
            'opening': str(g.get('opening') or ''),
            'angle': str(g.get('shoot') or ''),
            'outline': [],
            'saved_id': saved,
            'fav': bool(saved),
            'unverified_claims': [],
            'video_id': vid,
            'topic_index': idx,
        })

    for idx, idea in enumerate(report.get('topics') or []):
        title = str(idea.get('title') or '').strip()
        if not title:
            continue
        norm = re.sub(r'\s+', '', title).casefold()
        if norm in seen_titles:
            continue
        seen_titles.add(norm)
        ident = f'evidence:{vid}:{ver_tag}:{idx}' if ver_tag else f'evidence:{vid}:{idx}'
        legacy_ident = f'evidence:{vid}:{idx}'
        saved = _active_saved_topic_id(db, pid, links.get(ident) or saved_ev_links.get(str(idx)) or (links.get(legacy_ident) if not ver_tag else ''))
        ideas.append({
            'id': ident,
            'kind': 'report',
            'index': idx,
            'title': title,
            'source_label': '拆解延伸',
            'opening': str(idea.get('opening') or ''),
            'angle': str(idea.get('angle') or ''),
            'outline': [str(s) for s in (idea.get('outline') or []) if str(s).strip()],
            'saved_id': saved,
            'fav': bool(saved),
            'unverified_claims': list(idea_checks[idx]) if idx < len(idea_checks) else [],
            'video_id': vid,
            'topic_index': None,
        })

    import viral_prob
    persona = workbench.persona(db, pid)
    likes_val = v.get('like') or v.get('likes') or 0
    base_score = 76 if (isinstance(likes_val, (int, float)) and likes_val >= 5000) else 69
    for item in ideas:
        sc = viral_prob.score_topic_suggestion(
            f"{item['title']} {item.get('angle') or ''}",
            base_prob=base_score + (4 if item['kind'] == 'comment' else 0),
            persona=persona,
            source_label=item.get('source_label') or '拆解延伸',
        )
        item.update(sc)
    return ideas


def build(db, pid, tracked_videos):
    import studio_api
    sig = profile_signature(db, pid)
    links = {
        r['source_id']: r['topic_id']
        for r in db.execute('select source_id, topic_id from studio_topic_sources where profile_id=?', (pid,))
    }
    item_errors = {
        r['video_id']: r['last_error']
        for r in db.execute('select video_id, last_error from breakdown_item_state where profile_id=?', (pid,))
    }
    tracked_by_id = {v['id']: v for v in (tracked_videos or [])}
    standalone_rows = db.execute(
        'select * from breakdown_items where profile_id=? order by updated_at desc, created_at desc',
        (pid,),
    ).fetchall()

    combined = []
    seen = set()

    def hydrate(raw_v, source_kind, source_label, file_name='', removable=False, sort_at=''):
        ev = raw_v.get('evidence') or {}
        report = raw_v.get('report') or {}
        transcript_text = raw_v.get('transcript') or ''
        if isinstance(transcript_text, list):
            transcript_text = '\n'.join(str(x.get('text') or '') for x in transcript_text if isinstance(x, dict))
        segments = get_transcript_segments(db, raw_v['id'], transcript_text)
        has_transcript = len(re.sub(r'\W', '', transcript_text)) >= 15
        comments = raw_v.get('comments') or []
        has_comments = len(comments) > 0
        has_report = bool(report and (report.get('summary') or report.get('structure') or report.get('takeaways')))
        stale, stale_kind, stale_reason = is_report_stale(
            db, pid, raw_v['id'], ev, sig, transcript_text, comments, current_title=raw_v.get('title') or ''
        )

        if has_report and stale:
            status_key = 'stale'
            status_label = '资料已更新待重拆' if stale_kind == 'material' else '旧定位待重拆'
        elif has_report:
            status_key, status_label = 'ready', '已拆完'
        elif has_transcript or has_comments:
            status_key, status_label = 'needs_analyze', '待拆解'
        else:
            status_key, status_label = 'needs_material', '缺逐字稿'

        ts_src = raw_v.get('transcript_source') or ''
        ts_src_label = TRANSCRIPT_SOURCE_LABELS.get(ts_src, '已有逐字稿' if has_transcript else '待补充')
        ideas = _build_ideas(db, pid, raw_v, links)
        ci = raw_v.get('comment_insights') or today_recommendations.comment_insights(raw_v)
        car_topics = (raw_v.get('car_comments') or {}).get('topics') or []
        repeated_enriched = []
        for rq in (ci.get('repeated_questions') or []):
            if not isinstance(rq, dict):
                continue
            entry = dict(rq)
            if not entry.get('quotes'):
                t_idx = entry.get('topic_index')
                if isinstance(t_idx, int) and 0 <= t_idx < len(car_topics):
                    raw_quotes = car_topics[t_idx].get('quotes') or []
                    entry['quotes'] = [
                        {'text': str(q.get('text') or ''), 'likes': q.get('likes')}
                        for q in raw_quotes[:2]
                        if isinstance(q, dict) and str(q.get('text') or '').strip()
                    ]
            repeated_enriched.append(entry)
        ci_clean = {
            'sample_count': ci.get('sample_count', len(comments)),
            'platform_count': ci.get('platform_count'),
            'updated_at': ci.get('updated_at', ''),
            'top_comments': ci.get('top_comments') or [],
            'repeated_questions': repeated_enriched,
            'missing_likes': ci.get('missing_likes', 0),
            'intent_breakdown': ci.get('intent_breakdown'),
            'facet_counts': ci.get('facet_counts') or [],
            'all_samples': [
                {'id': str(c.get('id') or ''), 'text': str(c.get('text') or ''), 'likes': c.get('likes'), 'replies': c.get('replies')}
                for c in comments[:80] if isinstance(c, dict) and str(c.get('text') or '').strip()
            ],
        }
        last_error = str(item_errors.get(raw_v['id']) or '').strip()
        if not last_error and ev.get('status') in ('partial', 'failed') and (ev.get('error') or '').strip():
            last_error = str(ev.get('error') or '').strip()

        item = dict(raw_v)
        item.update({
            'source_kind': source_kind,
            'source_label': source_label or SOURCE_LABELS.get(source_kind, '临时拆解'),
            'file_name': file_name,
            'removable': removable,
            'transcript_text': transcript_text,
            'transcript_segments': segments,
            'transcript_source_label': ts_src_label,
            'has_timestamps': any(bool(s.get('time')) for s in segments),
            'has_transcript': has_transcript,
            'has_comments': has_comments,
            'has_report': has_report,
            'report_at': str(ev.get('report_at') or ''),
            'report_version': str(ev.get('report_version') or ''),
            'report_stale': stale,
            'report_stale_kind': stale_kind,
            'report_stale_reason': stale_reason,
            'last_error': last_error,
            'status_key': status_key,
            'status_label': status_label,
            'comment_insights': ci_clean,
            'ideas': ideas,
            'sort_at': sort_at or raw_v.get('pub') or raw_v.get('updated_at') or '',
        })
        return item

    for row in standalone_rows:
        vid = row['video_id']
        if vid in seen or vid in tracked_by_id:
            continue
        try:
            raw_v = studio_api.video(db, pid, vid)
        except ValueError:
            continue
        seen.add(vid)
        combined.append(hydrate(
            raw_v,
            source_kind=row['source_kind'] or 'manual_link',
            source_label=row['source_label'] or SOURCE_LABELS.get(row['source_kind'], '手动链接'),
            file_name=row['file_name'] or '',
            removable=True,
            sort_at=row['updated_at'] or row['created_at'] or '',
        ))

    for raw_v in (tracked_videos or []):
        vid = raw_v['id']
        if vid in seen:
            continue
        seen.add(vid)
        combined.append(hydrate(
            raw_v,
            source_kind='creator',
            source_label='对标博主',
            file_name='',
            removable=False,
            sort_at=raw_v.get('pub') or raw_v.get('updated_at') or '',
        ))

    combined.sort(key=lambda x: (latest.parse_epoch(x.get('sort_at') or '') or 0.0, x.get('sort_at') or ''), reverse=True)
    try:
        picked_map = {
            r['video_id']: r['created_at']
            for r in db.execute('select video_id, created_at from breakdown_picks where profile_id=?', (pid,))
        }
    except Exception:
        picked_map = {}
    for x in combined:
        is_picked = bool(x['id'] in picked_map or x['source_kind'] != 'creator')
        x['picked'] = is_picked
        x['picked_at'] = picked_map.get(x['id']) or (x.get('sort_at') or '' if x['source_kind'] != 'creator' else '')

    counts = {
        'total': len(combined),
        'picked': sum(1 for x in combined if x.get('picked')),
        'ready': sum(1 for x in combined if x['status_key'] == 'ready'),
        'stale': sum(1 for x in combined if x['status_key'] == 'stale'),
        'needs_analyze': sum(1 for x in combined if x['status_key'] == 'needs_analyze'),
        'needs_material': sum(1 for x in combined if x['status_key'] == 'needs_material'),
        'creator': sum(1 for x in combined if x['source_kind'] == 'creator'),
        'standalone': sum(1 for x in combined if x['source_kind'] != 'creator'),
    }
    account = radar.account(db)
    return {
        'profile': {
            'field': sig['field'],
            'audience': sig['audience'],
            'summary': sig['summary'],
            'confirmed_at': sig['confirmed_at'],
        },
        'capabilities': {
            'whisper_ready': bool(radar.WHISPER_PYTHON.is_file() and radar.WHISPER_MODEL.is_dir()),
            'ffmpeg_ready': bool(_find_ffmpeg()),
            'qovia_connected': _qovia_ready(db),
            'douyin_status': account.get('status') or 'NEED_LOGIN',
            'douyin_message': account.get('message') or '',
            'max_media_mb': MAX_MEDIA_BYTES // (1024 * 1024),
        },
        'counts': counts,
        'picked_ids': [x['id'] for x in combined if x.get('picked')],
        'items': combined,
    }
