"""Account-scoped official daily exports. No invented current-day or weekly data."""
import base64
from datetime import date, timedelta
import hashlib
from io import BytesIO
import posixpath
import re
import time
import xml.etree.ElementTree as ET
import zipfile

import radar
import workbench
import monitor

HEADERS = ['日期', '总粉丝量', '粉丝净增', '吸粉量', '脱粉量', '回访粉丝量']
EXPORT_ERROR = '请选择数据中心「粉丝数据」导出的 Excel，作品数据表不适用'
CELL_NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def init_schema(db):
    db.execute('''create table if not exists studio_own_daily(
        profile_id text not null,account_id text not null,day text not null,
        fans integer not null,net integer not null,gained integer not null,lost integer not null,
        returning_fans integer not null,source_hash text not null,imported_at text not null,
        primary key(profile_id,account_id,day))''')
    db.commit()


def binding(db, pid):
    return radar.setting(db, 'own_account:' + pid) or {}


def bind(db, pid, body):
    ident = workbench.text(body.get('account_id'), '抖音号', 32, True)
    name = workbench.text(body.get('name'), '抖音昵称', 80, True)
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,32}', ident):
        raise ValueError('抖音号格式不正确')
    old = binding(db, pid)
    if old and old['account_id'] != ident:
        raise ValueError('当前方向已绑定其他账号，请先新建创作方向，避免混合账号数据')
    track = workbench.text(body.get('track', old.get('track', '')), '计划赛道', 100)
    result = dict(old, account_id=ident, name=name, bound_at=old.get('bound_at') or workbench.stamp(),
                  mode='官方 Excel 导入', track=track)
    if 'homepage_url' in body:
        url = workbench.text(body['homepage_url'], '主页链接', 4000)
        normalized = monitor.normalize_creator_url(url) if url else ''
        if normalized != old.get('homepage_url', ''):
            for stale_key in ('followers', 'recent_7d_posts', 'public_synced_at'):
                result.pop(stale_key, None)
            db.execute("delete from studio_account_snapshots where profile_id=? and source='抖音公开主页'", (pid,))
            db.commit()
        result['homepage_url'] = normalized
    radar.put(db, 'own_account:' + pid, result)
    return result


def sync_public_profile(db, pid, reader=None):
    from latest import parse_epoch

    account = binding(db, pid)
    if not account.get('homepage_url'):
        raise ValueError('请先绑定本人抖音主页链接')
    workbench.track_read_guard(db)
    now = time.time()
    radar.set_account(db, last_search_at=now, last_read_kind='own_account')
    result = (reader or radar.dy)('creator', account['homepage_url'], 1, int(now - 30 * 86400), timeout=150)
    if not isinstance(result, dict) or not result.get('ok'):
        error = (result.get('error') or {}) if isinstance(result, dict) else {}
        code = error.get('code', 'UPSTREAM_BROKEN')
        message = monitor.ERRORS.get(code, monitor.ERRORS['UPSTREAM_BROKEN'])
        if code in ('NEED_LOGIN', 'PLATFORM_BLOCKED', 'RATE_LIMITED'):
            radar.set_account(db, status=code, blocked_at=now, message=message)
        raise ValueError(message)
    profile = result.get('profile')
    if not isinstance(profile, dict):
        profile = {}
    followers = profile.get('followers')
    known_followers = type(followers) is int and 0 <= followers <= 9007199254740991
    raw_items = result.get('items')
    items_complete = isinstance(raw_items, list) and (
        result.get('complete') is True or (result.get('complete') is not False and len(raw_items) > 0)
    )
    if not known_followers and not items_complete:
        raise ValueError('公开主页尚未读取完整，请稍后重试')
    recent = set()
    if items_complete:
        for item in result.get('items') or []:
            if not isinstance(item, dict):
                continue
            epoch = parse_epoch(item.get('published_epoch') or item.get('published_at'))
            if epoch is not None and now - 7 * 86400 <= epoch <= now and item.get('aweme_id'):
                recent.add(str(item['aweme_id']))
    current = binding(db, pid)
    if current.get('homepage_url') != account['homepage_url'] or current.get('account_id') != account['account_id']:
        raise ValueError('同步期间绑定已改变，请重新同步')
    current.update(public_synced_at=workbench.stamp())
    if items_complete:
        current['recent_7d_posts'] = len(recent)
    if known_followers:
        current['followers'] = followers
        db.execute('''insert into studio_account_snapshots values(?,?,?,?,?)
            on conflict(profile_id,day) do update set fans=excluded.fans,source=excluded.source,updated_at=excluded.updated_at''',
            (pid, radar.today(), followers, '抖音公开主页', workbench.stamp()))
    radar.put(db, 'own_account:' + pid, current)
    radar.account_ready(db, '已同步本人公开主页')
    fans_label = f'粉丝 {followers}，' if known_followers else ''
    posts_label = f'读到近 7 天作品 {len(recent)} 条。' if items_complete else '作品列表未读完整，发片数未更新。'
    return f'已同步公开主页，{fans_label}{posts_label}'


def save_avatar(db, pid, account_id, raw):
    """Save an explicitly verified account portrait locally, independent of CDN expiry."""
    account = binding(db, pid)
    if not account or account.get('account_id') != account_id:
        raise ValueError('头像与当前绑定账号不匹配')
    if not isinstance(raw, bytes) or not 20 <= len(raw) <= 120000:
        raise ValueError('头像文件大小不正确')
    if not raw.startswith(b'\xff\xd8\xff') or not raw.endswith(b'\xff\xd9'):
        raise ValueError('请使用已核对的 JPEG 头像')
    account.update(avatar_data='data:image/jpeg;base64,' + base64.b64encode(raw).decode('ascii'),
                   avatar_source='抖音创作者中心', avatar_saved_at=workbench.stamp())
    radar.put(db, 'own_account:' + pid, account)
    return account


def validate(rows, today=None):
    today = today or radar.today()
    if not isinstance(rows, list) or not 1 <= len(rows) <= 366:
        raise ValueError('表格需要 1–366 天的数据')
    result = []
    seen = set()
    for row in rows:
        try:
            day = date.fromisoformat(row['day'])
        except (ValueError, TypeError, KeyError):
            raise ValueError('表格日期不正确') from None
        if not '2000-01-01' <= day.isoformat() <= today or row['day'] in seen:
            raise ValueError('日期重复、超出范围或晚于今天')
        seen.add(row['day'])
        for key in ('fans', 'net', 'gained', 'lost', 'returning'):
            n = row.get(key)
            if type(n) is not int or not (-10_000_000_000 if key == 'net' else 0) <= n <= 10_000_000_000:
                raise ValueError('粉丝指标必须是有效整数，空值不能视为零')
        if row['net'] != row['gained'] - row['lost']:
            raise ValueError('粉丝净增不等于吸粉量减脱粉量')
        result.append(row)
    result.sort(key=lambda x: x['day'])
    for previous, current in zip(result, result[1:]):
        if date.fromisoformat(current['day']) - date.fromisoformat(previous['day']) == timedelta(days=1):
            if current['fans'] - previous['fans'] != current['net']:
                raise ValueError('相邻两天的总粉丝变化与净增不一致，请核对原表')
    return result


def _first_sheet(archive):
    workbook = 'xl/workbook.xml'
    relationships = 'xl/_rels/workbook.xml.rels'
    if workbook in archive.namelist() and relationships in archive.namelist():
        first = ET.fromstring(archive.read(workbook)).find(f'{CELL_NS}sheets/{CELL_NS}sheet')
        if first is not None:
            ident = first.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
            for rel in ET.fromstring(archive.read(relationships)):
                if rel.get('Id') == ident and rel.get('TargetMode') != 'External':
                    path = rel.attrib['Target']
                    return posixpath.normpath(path.lstrip('/') if path.startswith('/') else f'xl/{path}')
            raise ValueError(EXPORT_ERROR)
    return 'xl/worksheets/sheet1.xml'


def _sheet_rows(archive):
    def cell_text(node):
        return ''.join(t.text or '' for t in node.iter(CELL_NS + 't'))

    shared = []
    if 'xl/sharedStrings.xml' in archive.namelist():
        root = ET.fromstring(archive.read('xl/sharedStrings.xml'))
        shared = [cell_text(node) for node in root.findall(CELL_NS + 'si')]
    sheet = ET.fromstring(archive.read(_first_sheet(archive)))
    for row in sheet.iter(CELL_NS + 'row'):
        cells = {}
        for cell in row.findall(CELL_NS + 'c'):
            address = re.fullmatch(r'([A-Z]+)[1-9][0-9]*', cell.get('r', ''))
            if not address:
                raise ValueError(EXPORT_ERROR)
            kind = cell.get('t', 'n')
            value = cell.findtext(CELL_NS + 'v', '')
            if kind == 'inlineStr':
                value = cell_text(cell)
            elif kind == 's':
                if not value.strip().isdecimal():
                    raise ValueError(EXPORT_ERROR)
                value = shared[int(value)]
            if value:
                cells[address[1]] = (kind, value)
        if cells:
            yield cells


def parse(body):
    encoded = body.get('file_base64')
    if not isinstance(encoded, str) or len(encoded) > 160000:
        raise ValueError('Excel 文件不能超过 120 KB')
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise ValueError('文件内容不正确') from None
    if not raw or len(raw) > 120000:
        raise ValueError('Excel 文件为空或超过 120 KB')
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 5_000_000:
                raise ValueError('Excel 解压后不能超过 5 MB')
            sheets = iter(_sheet_rows(archive))
            columns = 'ABCDEF'
            header = next(sheets, {})
            if set(header) != set(columns) or [header[c][1] for c in columns] != HEADERS:
                raise ValueError(EXPORT_ERROR)
            rows = []
            for cells in sheets:
                if len(rows) == 366 or set(cells) != set(columns):
                    raise ValueError(EXPORT_ERROR)
                kind, day = cells['A']
                day = day.strip()
                try:
                    if kind == 'n':
                        day = (date(1899, 12, 30) + timedelta(days=round(float(day)))).isoformat()
                    elif kind == 'd':
                        day = day.split('T', 1)[0]
                    counts = [int(float(cells[c][1])) for c in columns[1:] if cells[c][0] not in ('b', 'e')]
                except (ValueError, OverflowError):
                    raise ValueError('表格日期或粉丝指标不正确') from None
                if len(counts) != 5:
                    raise ValueError(EXPORT_ERROR)
                rows.append(dict(zip(('day', 'fans', 'net', 'gained', 'lost', 'returning'), [day, *counts])))
            if not rows:
                raise ValueError(EXPORT_ERROR)
    except (OSError, zipfile.BadZipFile, ET.ParseError, IndexError, KeyError, OverflowError, RuntimeError):
        raise ValueError('Excel 读取失败，请重新导出粉丝数据') from None
    return raw, validate(rows)


def import_export(db, pid, body, preview=False):
    account = binding(db, pid)
    if not account or body.get('account_id') != account['account_id']:
        raise ValueError('请先核对并绑定抖音号')
    raw, rows = parse(body)
    digest = hashlib.sha256(raw).hexdigest()
    summary = dict(count=len(rows), start=rows[0]['day'], end=rows[-1]['day'],
                   fans=rows[-1]['fans'], net=sum(r['net'] for r in rows), account=account)
    if preview:
        return dict(ok=True, preview=summary)
    if body.get('confirmed_account') is not True:
        raise ValueError('导出表不含账号身份，请确认此文件来自当前绑定的抖音号')
    directory = radar.DATA / 'account-imports'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = directory / (digest + '.xlsx')
    if not destination.exists():
        destination.write_bytes(raw)
        destination.chmod(0o600)
    stamp = workbench.stamp()
    with db:
        for r in rows:
            db.execute('''insert into studio_own_daily values(?,?,?,?,?,?,?,?,?,?)
                on conflict(profile_id,account_id,day) do update set fans=excluded.fans,
                net=excluded.net,gained=excluded.gained,lost=excluded.lost,returning_fans=excluded.returning_fans,
                source_hash=excluded.source_hash,imported_at=excluded.imported_at''',
                (pid, account['account_id'], r['day'], r['fans'], r['net'], r['gained'], r['lost'], r['returning'], digest, stamp))
    return dict(ok=True, imported=summary, metrics=metrics(db,pid))


def metrics(db, pid):
    account = binding(db,pid)
    if not account:
        return None
    rows = {r['day']:dict(r) for r in db.execute('select * from studio_own_daily where profile_id=? and account_id=? order by day',
                                              (pid,account['account_id']))}
    last = next(reversed(rows.values()), None) if rows else None
    today = rows.get(radar.today())
    days = [(date.fromisoformat(last['day']) - timedelta(days=i)).isoformat() for i in range(7)] if last else []
    complete = bool(days and all(d in rows for d in days))
    return dict(account=account, fans=last['fans'] if last else None, today=today['net'] if today else None,
                week=sum(rows[d]['net'] for d in days) if complete else None,
                week_start=days[-1] if complete else '', week_end=days[0] if complete else '',
                as_of=last['day'] if last else '', fetched_at=last['imported_at'] if last else '',
                source='抖音创作者中心 · 粉丝数据 Excel', ok=bool(last), today_ready=bool(today),
                count=len(rows), reason='今日数据尚未发布或尚未导入，保留为空。' if not today else '今日数据来自已导入的官方日报。')
