"""One current video per followed creator. Old content is kept in recoverable archives."""
from datetime import datetime, timezone
import json
import math
import re
import time
from urllib.parse import parse_qs, urlsplit

import radar
import workbench

CONTENT_TABLES=('evidence_topic_links','monitored_topic_links','storyboard_exports','topic_events',
 'production_topics','research_comparisons','research_refs','research_observations','reference_evidence',
 'video_relevance','video_analyses','weekly_reports','track_video_results','track_video_searches',
 'author_baseline_samples','author_baseline_jobs','video_author_ids','automatic_search_results',
 'monitored_videos','collection_jobs','topics','keywords','hot','videos','log')


def init_schema(db):
    db.execute('''create table if not exists latest_creator_slots(
      creator_id text primary key,video_id text,published_epoch real,checked_at text not null default '',
      checked_epoch real not null default 0,source text not null default '',error text not null default '',
      failures integer not null default 0,next_attempt real not null default 0)''')
    db.execute('''insert or ignore into latest_creator_slots(creator_id)
      select id from monitored_creators''')
    db.commit()


def enabled(db):return radar.setting(db,'latest_only') is True


def parse_epoch(value):
    if isinstance(value,str):
        try:
            date=datetime.fromisoformat(value.replace('Z','+00:00'))
            return date.timestamp() if date.tzinfo else None
        except ValueError:return None
    return float(value) if type(value) in (int,float) and math.isfinite(value) else None


def select_videos(rows,uid,at=None,limit=20):
    """Never use list position, likes, photos, a wrong creator, or a future date."""
    now=time.time() if at is None else at
    valid={}
    for raw in rows:
        if not isinstance(raw,dict):continue
        extra=raw.get('extra') if isinstance(raw.get('extra'),dict) else {}
        author=raw.get('author') if isinstance(raw.get('author'),dict) else {}
        if extra:
            if author.get('sec_uid')!=uid or extra.get('content_type')!='video':continue
            vid=str(extra.get('source_id') or '')
            epoch=parse_epoch(extra.get('published_at'))
            metrics=raw.get('metrics') if isinstance(raw.get('metrics'),dict) else {}
            item={'aweme_id':vid,'desc':str(raw.get('text') or ''),'author':str(author.get('nickname') or ''),
                  'author_sec_uid':uid,'published_at':extra.get('published_at') or '',
                  'published_epoch':epoch,'cover':extra.get('cover_url') or '',
                  'duration':extra.get('video_dur_s'),'likes':metrics.get('likes'),
                  'comments':metrics.get('comments'),'shares':metrics.get('shares'),
                  'favorites':metrics.get('saves'),'followers':author.get('followers'),
                  'views':None,'play_url':''}
        else:
            # The built-in public reader returns a sanitized flat video record.
            author_uid=raw.get('author_sec_uid')
            if author_uid and author_uid!=uid:continue
            if raw.get('aweme_type') in (2,68) or raw.get('content_type') in ('image','photo','note'):continue
            epoch=parse_epoch(raw.get('published_epoch')) or parse_epoch(raw.get('published_at'))
            item=dict(raw,published_epoch=epoch)
            vid=str(raw.get('aweme_id') or '')
            if not (type(raw.get('duration')) in (int,float) and raw['duration']>0 or raw.get('play_url')):continue
        if not re.fullmatch(r'\d{15,20}',vid) or epoch is None or not 0<epoch<=now+300:continue
        item['author_sec_uid']=uid
        item['url']='https://www.douyin.com/video/'+vid
        if vid not in valid or (item['published_epoch'],vid)>(valid[vid]['published_epoch'],vid):
            valid[vid]=item
    ordered=sorted(valid.values(),key=lambda item:(item['published_epoch'],item['aweme_id']),reverse=True)
    return ordered[:limit] if limit else ordered


def select_latest(rows,uid,at=None):
    found=select_videos(rows,uid,at=at,limit=1)
    return found[0] if found else None


def reset_content(db,backup_path):
    """Caller holds tick lock and has created an online SQLite backup before calling."""
    from pathlib import Path
    backup=Path(backup_path)
    if not backup.is_file() or backup.stat().st_size<4096:raise ValueError('旧资料尚未备份，停止清空。')
    import sqlite3
    active=db.execute('pragma database_list').fetchone()[2]
    if active and backup.resolve()==Path(active).resolve():raise ValueError('备份不能是正在使用的数据文件。')
    try:
        with sqlite3.connect(backup.resolve().as_uri()+'?mode=ro',uri=True) as saved:
            if saved.execute('pragma integrity_check').fetchone()[0]!='ok':raise ValueError()
            saved.execute('select count(*) from videos').fetchone()
    except (sqlite3.DatabaseError,ValueError):raise ValueError('旧资料备份未通过检查，停止清空。') from None
    db.execute('begin immediate')
    tables={r[0] for r in db.execute("select name from sqlite_master where type='table'")}
    for table in CONTENT_TABLES+('car_comment_reports','car_comment_topic_links','latest_creator_slots'):
        if table in tables:db.execute('delete from '+table)
    for key,value in {'latest_only':True,'auto':False,'bilibili_enabled':False,'youtube_enabled':False,
                      'x_enabled':False,'min_likes':10000,'douyin_min_ratio':2,'content_archive_path':str(backup),
                      'evidence_pipeline_verified':False}.items():
        db.execute('insert or replace into settings values(?,?)',(key,workbench.encode(value)))
    db.execute("delete from settings where key='workbench_collector'")
    db.execute('insert into log values(?,?,?)',(workbench.stamp(),'info','已清空旧内容；保留关注博主和设置。旧资料已备份。'))
    db.commit()
    init_schema(db)


def _creator_uid(url):
    parsed=urlsplit(str(url or '').strip())
    match=re.match(r'^/(?:share/)?user/([^/?#]+)',parsed.path)
    if match:return match.group(1)
    sec=(parse_qs(parsed.query).get('sec_uid') or [''])[0]
    if re.fullmatch(r'MS4wLjAB[A-Za-z0-9_-]{5,200}',sec):return sec
    if (parsed.hostname or '').lower()=='v.douyin.com':return ''
    tail=str(url or '').rstrip('/').rsplit('/',1)[-1]
    return tail if tail and (tail.startswith('MS4wLjAB') or 'douyin.com' not in str(url or '')) else ''


def accept_many(db,creator_id,items,source='Qovia 最新作品列表',checked_at=None,profile=None):
    """Save a creator's continuous video history without deleting previous works."""
    creator=db.execute('select * from monitored_creators where id=?',(creator_id,)).fetchone()
    if not creator:raise ValueError('找不到这个博主。')
    uid=_creator_uid(creator['url'])
    if not uid:
        found={str(x.get('author_sec_uid') or '').strip() for x in (items or []) if isinstance(x,dict) and x.get('author_sec_uid')}
        valid={u for u in found if re.fullmatch(r'MS4wLjAB[A-Za-z0-9_-]{5,200}',u)}
        if len(valid)==1:
            uid=next(iter(valid))
            canonical='https://www.douyin.com/user/'+uid
            dup=db.execute('select id from monitored_creators where profile_id=? and url=? and id!=?',(creator['profile_id'],canonical,creator_id)).fetchone()
            if not dup:
                db.execute('update monitored_creators set url=? where id=?',(canonical,creator_id))
    if not uid:raise ValueError('视频作者与博主不匹配。')
    now=time.time() if checked_at is None else checked_at
    by_id={}
    for item in items or []:
        if not isinstance(item,dict):continue
        if item.get('author_sec_uid')!=uid:raise ValueError('视频作者与博主不匹配。')
        vid=str(item.get('aweme_id') or '');epoch=parse_epoch(item.get('published_epoch'))
        if not re.fullmatch(r'\d{15,20}',vid) or epoch is None or not 0<epoch<=now+300:
            raise ValueError('最新视频的编号或发布时间无效。')
        clean=dict(item,aweme_id=vid,published_epoch=epoch)
        if vid not in by_id or epoch>by_id[vid]['published_epoch']:
            by_id[vid]=clean
    if not by_id:raise ValueError('没有可保存的有效视频。')
    valid=list(by_id.values())
    valid.sort(key=lambda item:(item['published_epoch'],item['aweme_id']),reverse=True)
    pid=creator['profile_id']
    checked_stamp=datetime.fromtimestamp(now,timezone.utc).isoformat(timespec='seconds')
    workbench.save_public_items(db,pid,valid,'博主作品更新')
    import author_baselines
    existing_ids={r[0] for r in db.execute('select video_id from monitored_videos where creator_id=?',(creator_id,))}
    new_ids=[]
    for item in valid:
        vid=item['aweme_id'];epoch=item['published_epoch']
        author_baselines.note_identity(db,vid,uid)
        if vid not in existing_ids:
            existing_ids.add(vid)
            new_ids.append((vid,epoch))
        db.execute('''insert into monitored_videos(creator_id,video_id,first_seen,published_epoch,state)
          values(?,?,?,?,'queued') on conflict(creator_id,video_id) do update set
          published_epoch=coalesce(excluded.published_epoch,monitored_videos.published_epoch)''',
          (creator_id,vid,now,epoch))
    newest=valid[0]
    old=db.execute('select * from latest_creator_slots where creator_id=?',(creator_id,)).fetchone()
    slot_vid=newest['aweme_id'];slot_epoch=newest['published_epoch']
    if old and old['video_id'] and old['published_epoch'] and old['published_epoch']>slot_epoch:
        slot_vid=old['video_id'];slot_epoch=old['published_epoch']
    db.execute('''insert into latest_creator_slots(creator_id,video_id,published_epoch,checked_at,checked_epoch,source)
      values(?,?,?,?,?,?) on conflict(creator_id) do update set video_id=excluded.video_id,
      published_epoch=excluded.published_epoch,checked_at=excluded.checked_at,checked_epoch=excluded.checked_epoch,
      source=excluded.source,error='',failures=0,next_attempt=0''',
      (creator_id,slot_vid,slot_epoch,checked_stamp,now,source))
    author_name=next((item.get('author','') for item in valid if item.get('author')),'')
    db.execute("update monitored_creators set display_name=coalesce(nullif(?,''),display_name),last_complete=?,last_attempt=?,last_error='' where id=?",
               (author_name,now,now,creator_id))
    import monitor
    monitor.update_public_profile(db, creator_id, profile)
    db.commit()
    import collection
    recent_new=[vid for vid,epoch in new_ids if now-epoch<=30*86400][:3]
    for vid in recent_new:collection.enqueue(db,vid)
    if (not old or old['video_id']!=slot_vid) and slot_vid not in recent_new:collection.enqueue(db,slot_vid)
    return {'total':len(valid),'added':len(new_ids),'latest_id':slot_vid,'video_ids':[item['aweme_id'] for item in valid]}


def accept(db,creator_id,item,source='Qovia 最新作品列表',checked_at=None):
    creator=db.execute('select * from monitored_creators where id=?',(creator_id,)).fetchone()
    if not creator:raise ValueError('找不到这个博主。')
    uid=_creator_uid(creator['url'])
    if not uid and isinstance(item,dict) and re.fullmatch(r'MS4wLjAB[A-Za-z0-9_-]{5,200}',str(item.get('author_sec_uid') or '')):
        uid=item['author_sec_uid']
    if item.get('author_sec_uid')!=uid:raise ValueError('视频作者与博主不匹配。')
    vid=str(item.get('aweme_id') or '');epoch=parse_epoch(item.get('published_epoch'))
    if not re.fullmatch(r'\d{15,20}',vid) or epoch is None or not 0<epoch<=time.time()+300:
        raise ValueError('最新视频的编号或发布时间无效。')
    old=db.execute('select * from latest_creator_slots where creator_id=?',(creator_id,)).fetchone()
    if old and old['published_epoch'] and old['published_epoch']>epoch:
        raise ValueError('本次返回的作品比已保存的视频更旧，已保留较新的记录。')
    pid=creator['profile_id'];now=time.time() if checked_at is None else checked_at
    checked_stamp=datetime.fromtimestamp(now,timezone.utc).isoformat(timespec='seconds')
    workbench.save_public_items(db,pid,[item],'博主最新视频')
    import author_baselines
    author_baselines.note_identity(db,vid,uid)
    db.execute('''insert into latest_creator_slots(creator_id,video_id,published_epoch,checked_at,checked_epoch,source)
      values(?,?,?,?,?,?) on conflict(creator_id) do update set video_id=excluded.video_id,
      published_epoch=excluded.published_epoch,checked_at=excluded.checked_at,checked_epoch=excluded.checked_epoch,
      source=excluded.source,error='',failures=0,next_attempt=0''',
      (creator_id,vid,epoch,checked_stamp,now,source))
    db.execute('''insert into monitored_videos(creator_id,video_id,first_seen,published_epoch,state)
      values(?,?,?,?,'queued') on conflict(creator_id,video_id) do update set
      published_epoch=coalesce(excluded.published_epoch,monitored_videos.published_epoch)''',
      (creator_id,vid,now,epoch))
    db.execute('update monitored_creators set display_name=coalesce(nullif(?,\'\'),display_name),last_complete=?,last_attempt=?,last_error=\'\' where id=?',
               (item.get('author',''),now,now,creator_id))
    db.commit()
    import collection
    if not old or old['video_id']!=vid:collection.enqueue(db,vid)
    return vid


def fetch_creator(db,creator_id,requester=None,token=None):
    import qovia
    row=db.execute('select * from monitored_creators where id=?',(creator_id,)).fetchone()
    if not row:raise ValueError('找不到这个博主。')
    uid=_creator_uid(row['url'])
    if not uid:raise ValueError('请先刷新一次这位博主，以解析完整抖音主页地址。')
    call=requester or qovia.request
    doc=call('douyin/creator_videos',{'user_id':uid,'sort':'latest','cursor':0},qovia.key('douyin') if token is None else token)
    if not isinstance(doc,dict) or not isinstance(doc.get('items'),list):raise ValueError('作品列表返回格式不正确。')
    items=select_videos(doc['items'],uid)
    if not items:raise ValueError('本次列表中没有可核对发布时间的视频；生活照片不会作为视频导入。')
    return accept_many(db,creator_id,items,profile=doc.get('profile'))['latest_id']


def slot(db,vid):
    row=db.execute('''select s.*,c.display_name,c.enabled from latest_creator_slots s
      join monitored_creators c on c.id=s.creator_id where s.video_id=?''',(vid,)).fetchone()
    if not row:return None
    doc=dict(row);doc['stale']=time.time()-(row['published_epoch'] or 0)>30*86400
    return doc


def summary(db):
    rows=[dict(r) for r in db.execute('''select c.id,c.display_name,c.enabled,s.video_id,s.checked_at,s.error,
      s.next_attempt,s.published_epoch from monitored_creators c left join latest_creator_slots s on s.creator_id=c.id
      order by c.added_epoch,c.id''')]
    ready=sum(bool(r['video_id']) for r in rows)
    errors=[r['display_name']+'：'+r['error'] for r in rows if r['error']]
    return {'mode':'latest','creators':rows,'total_creators':len(rows),'ready':ready,
            'error':'；'.join(errors),'archive':radar.setting(db,'content_archive_path') or ''}


def record_failure(db,creator_id,message):
    now=time.time()
    db.execute('''update latest_creator_slots set failures=failures+1,error=?,next_attempt=? where creator_id=?''',
               (message,now+3600,creator_id));db.commit()
    row=db.execute('select failures from latest_creator_slots where creator_id=?',(creator_id,)).fetchone()
    if row and row[0]==3:radar.notify('热点雷达：博主最新视频已连续 3 次读取失败，请打开设置检查。')


def refresh_creator(db,creator_id,manual=False):
    import qovia,monitor
    row=db.execute('select * from monitored_creators where id=?',(creator_id,)).fetchone()
    if not row:raise ValueError('找不到这个博主。')
    try:
        if qovia.status()['douyin'] and _creator_uid(row['url']):
            fetch_creator(db,creator_id);return '已按发布时间更新博主作品记录。'
        result=monitor.scan_creator(db,creator_id,row['profile_id'],manual=manual)
        current=db.execute('select last_error from monitored_creators where id=?',(creator_id,)).fetchone()
        if current and current['last_error']:raise ValueError(current['last_error'])
        return result
    except Exception as exc:
        message=str(exc) if isinstance(exc,ValueError) else '作品读取未完成，已保留原记录。'
        record_failure(db,creator_id,message);raise ValueError(message) from None


def due_creator(db,at=None):
    if not enabled(db):return None
    now=time.time() if at is None else at
    row=db.execute('''select s.creator_id from latest_creator_slots s join monitored_creators c on c.id=s.creator_id
      where c.enabled=1 and s.next_attempt<=? and (s.checked_epoch=0 or s.checked_epoch<?) order by s.checked_epoch limit 1''',
      (now,now-6*3600)).fetchone()
    return row['creator_id'] if row else None


def refresh_due(db):
    creator_id=due_creator(db)
    if not creator_id:return None
    try:return refresh_creator(db,creator_id)
    except ValueError as exc:return str(exc)


def slot(db,vid):
    row=db.execute('select * from latest_creator_slots where video_id=?',(vid,)).fetchone()
    if not row:return None
    return dict(row,stale=time.time()-row['published_epoch']>30*86400)


def summary(db,pid):
    import collection
    rows=[]
    for row in db.execute('''select c.id,c.display_name,c.url,c.enabled,s.* from monitored_creators c
      left join latest_creator_slots s on s.creator_id=c.id where c.profile_id=? order by c.added_epoch,c.id''',(pid,)):
        item=dict(row);vid=item['video_id']
        item['stale']=bool(item['published_epoch'] and time.time()-item['published_epoch']>30*86400)
        item['collection']=collection.video_status(db,vid) if vid else None
        rows.append(item)
    return {'enabled':enabled(db),'creators':rows,'archive':radar.setting(db,'content_archive_path') or '',
            'search_mode':'按对标博主保留连续作品记录，全站自动搜索已关闭。',
            'connection':radar.setting(db,'qovia_connection_state') or {},
            'trial_remaining':radar.setting(db,'qovia_trial_remaining')}

def recommendations(db,pid,limit=3,include_single=False):
    import car_comments, creator_feed
    candidates=[]
    creators={r['id']:r['display_name'] for r in db.execute('select id,display_name from monitored_creators where profile_id=?',(pid,))}
    for tracked in creator_feed.tracked_rows(db,pid):
        vid=tracked['video_id']
        row=db.execute('select desc,url,likes,published_at from videos where aweme_id=?',(vid,)).fetchone()
        if not row:continue
        epoch=tracked['published_epoch'] if tracked['published_epoch'] is not None else parse_epoch(row['published_at'])
        if epoch is None or time.time()-epoch>30*86400:continue
        import focus
        if focus.relevance(db,pid,vid)['status']!='related':continue
        report=car_comments.get(db,vid)
        if not report or report['status']!='done':continue
        creator_name=creators.get(tracked['creator_id'],'')
        for index,topic in enumerate(report['topics']):
            if topic['comment_count']<2 and not include_single:continue
            candidates.append(dict(topic,video_id=vid,creator=creator_name,
                source_title=row['desc'],source_url=row['url'],topic_index=index,version=report['source_hash']))
    candidates.sort(key=lambda t:(t['comment_count'],t['likes'],t['replies']),reverse=True)
    return candidates[:limit]


def save_topic(db,pid,vid,index):
    import car_comments
    report=car_comments.get(db,vid)
    if not report or report['status']!='done' or type(index) is not int or not 0<=index<len(report['topics']):
        raise ValueError('这个评论选题还没有准备好。')
    prior=db.execute('''select topic_id from car_comment_topic_links where profile_id=? and video_id=?
      and source_hash=? and topic_index=?''',(pid,vid,report['source_hash'],index)).fetchone()
    if prior:return workbench.get_topic(db,prior[0])
    topic=report['topics'][index]
    doc={'title':topic['question'],'angle':topic['shoot'],'reason':f"本次 {report['sample_count']} 条评论中，有 {topic['comment_count']} 条提到这个问题。",
         'opening':topic['opening'],'outline':[topic['question'],topic['shoot'],'用实测给出答案，并说明适用条件。']}
    saved=workbench.save_topic(db,{'profile_id':pid,'document':doc,'source_ids':[vid]})
    db.execute('insert into car_comment_topic_links values(?,?,?,?,?)',(pid,vid,report['source_hash'],index,saved['id']));db.commit()
    return saved
