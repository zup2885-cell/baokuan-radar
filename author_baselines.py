"""Cache recent public author samples for search results without auto-following them."""
import re
import statistics
import time

MIN_SAMPLES=5
MAX_SAMPLES=20
MAX_QUEUE=30
UID_PATTERN=re.compile(r'MS4wLjAB[A-Za-z0-9_-]{5,200}\Z')


def init_schema(db):
    db.executescript('''
    create table if not exists video_author_ids(
        video_id text not null, sec_uid text not null, primary key(video_id,sec_uid));
    create table if not exists author_baseline_jobs(
        profile_id text not null, sec_uid text not null, name text not null default '',
        status text not null, added_at real not null, last_attempt real,
        last_success real, error text not null default '', primary key(profile_id,sec_uid));
    create table if not exists author_baseline_samples(
        sec_uid text not null,video_id text not null,likes integer not null,
        published_epoch real not null,observed_at real not null,
        primary key(sec_uid,video_id));
    create table if not exists automatic_search_results(
        video_id text not null,day text not null,keyword text not null,observed_at text not null,
        primary key(video_id,day,keyword));
    ''')
    db.commit()


def valid_uid(value):
    return isinstance(value,str) and bool(UID_PATTERN.fullmatch(value))


def note_identity(db,video_id,uid):
    if re.fullmatch(r'\d{10,24}',str(video_id)) and valid_uid(uid):
        db.execute('insert or ignore into video_author_ids values(?,?)',(video_id,uid))


def video_uid(db,video_id):
    ids=[r['sec_uid'] for r in db.execute('select sec_uid from video_author_ids where video_id=?',(video_id,))]
    return ids[0] if len(ids)==1 else None


def video_baseline(db,pid,video_id):
    uid=video_uid(db,video_id)
    if not uid:return None
    import focus
    creator=db.execute('select id from monitored_creators where profile_id=? and url=?',
                       (pid,'https://www.douyin.com/user/'+uid)).fetchone()
    monitored=focus.creator_baseline(db,pid,creator['id'],video_id) if creator else None
    rows=db.execute('''select likes from author_baseline_samples where sec_uid=? and video_id!=?
         and typeof(likes)='integer' and likes>=0 order by published_epoch desc,video_id desc limit ?''',
         (uid,video_id,MAX_SAMPLES)).fetchall()
    values=[r['likes'] for r in rows]
    if monitored and monitored['sample_count']>=len(values):
        result=monitored
        result['creator_id']=creator['id']
    else:
        median=statistics.median(values) if len(values)>=MIN_SAMPLES else None
        result={'median_likes':median if median and median>0 else None,'sample_count':len(values),
                'minimum':MIN_SAMPLES,'limit':MAX_SAMPLES,'metric':'likes'}
    job=db.execute('select status,error from author_baseline_jobs where profile_id=? and sec_uid=?',(pid,uid)).fetchone()
    result['status']=job['status'] if job else ('ready' if result['median_likes'] is not None else 'missing')
    return result


def enqueue(db,pid,video_id,at=None):
    uid=video_uid(db,video_id)
    if not uid:return False
    current=video_baseline(db,pid,video_id)
    if current and current['median_likes'] is not None:return False
    if db.execute('select 1 from monitored_creators where profile_id=? and url=? and enabled=1',
                  (pid,'https://www.douyin.com/user/'+uid)).fetchone():
        # The followed-creator job will collect these same samples.
        return False
    now=at if at is not None else time.time()
    old=db.execute('select * from author_baseline_jobs where profile_id=? and sec_uid=?',(pid,uid)).fetchone()
    if old:
        if old['status'] in ('queued','running'):return False
        # An incomplete author page must not be repeatedly read on each search.
        if old['last_attempt'] and now-old['last_attempt']<24*3600:return False
        db.execute("update author_baseline_jobs set status='queued',added_at=?,error='' where profile_id=? and sec_uid=?",(now,pid,uid))
        return True
    queued=db.execute("select count(*) from author_baseline_jobs where status in ('queued','running')").fetchone()[0]
    if queued>=MAX_QUEUE:return False
    row=db.execute('select author from videos where aweme_id=?',(video_id,)).fetchone()
    db.execute('insert into author_baseline_jobs(profile_id,sec_uid,name,status,added_at) values(?,?,?,\'queued\',?)',
               (pid,uid,(row['author'] or '')[:150] if row else '',now))
    return True


def next_job(db):
    return db.execute("select * from author_baseline_jobs where status='queued' order by added_at,sec_uid limit 1").fetchone()


def fill_queue(db,pid='legacy'):
    import radar
    cutoff=radar.now()-radar.timedelta(days=radar.setting(db,'recent_days'))
    rows=db.execute("""select distinct v.aweme_id,v.published_at,v.created_at from videos v
      join video_author_ids a on a.video_id=v.aweme_id where v.platform='douyin' and v.status='baseline_pending'
      order by v.created_at,v.aweme_id""").fetchall()
    for row in rows:
        if db.execute("select count(*) from author_baseline_jobs where status in ('queued','running')").fetchone()[0]>=MAX_QUEUE:break
        try:
            published=radar.datetime.fromisoformat(row['published_at'])
            if published.tzinfo is None:published=published.replace(tzinfo=radar.CST)
            if not cutoff<=published<=radar.now():continue
        except (ValueError,TypeError):continue
        enqueue(db,pid,row['aweme_id'])
    db.commit()


def _promote(db,pid,uid,now):
    import focus
    import radar
    s=radar.settings(db)
    cutoff=radar.now()-radar.timedelta(days=s['recent_days'])
    rows=db.execute('''select v.* from videos v join video_author_ids a on a.video_id=v.aweme_id
      where a.sec_uid=? and v.platform='douyin' and v.status='baseline_pending' order by v.likes desc''',(uid,)).fetchall()
    promoted=0
    for row in rows:
        benchmark=focus.video_benchmark(db,pid,row['aweme_id'])
        ratio=(benchmark or {}).get('ratio')
        if ratio is None:continue
        try:
            published=radar.datetime.fromisoformat(row['published_at'])
            if published.tzinfo is None:published=published.replace(tzinfo=radar.CST)
            recent=cutoff<=published<=radar.now()
        except (ValueError,TypeError):recent=False
        count=db.execute("select count(*) from videos where platform='douyin' and day=? and keyword=? and status in ('pending','processing','done')",(row['day'],row['keyword'])).fetchone()[0]
        eligible=recent and type(row['likes']) is int and row['likes']>=s['min_likes'] and ratio>=max(1.0,s['douyin_min_ratio'])
        status='pending' if eligible and count<s['per_keyword'] else 'candidate'
        db.execute('update videos set ratio=?,status=?,error=? where aweme_id=?',
                   (ratio,status,'' if eligible else '未达到同作者表现门槛',row['aweme_id']))
        if status=='pending':promoted+=1
    return promoted


def run_one(db,reader=None,at=None):
    import radar
    job=next_job(db)
    if not job:return None
    now=at if at is not None else time.time()
    account=radar.account(db)
    gap=max(20,radar.setting(db,'search_gap_minutes'))*60
    if account.get('status') in ('NEED_LOGIN','PLATFORM_BLOCKED','RATE_LIMITED'):
        return '作者样本等待抖音账号恢复。'
    if not account.get('logged_in') or now-(account.get('last_search_at') or 0)<gap:
        return '作者样本等待读取间隔。'
    uid,pid=job['sec_uid'],job['profile_id']
    db.execute("update author_baseline_jobs set status='running',last_attempt=?,error='' where profile_id=? and sec_uid=?",(now,pid,uid));db.commit()
    radar.set_account(db,last_search_at=now,last_read_kind='baseline')
    url='https://www.douyin.com/user/'+uid
    try:
        response=(reader or (lambda u,s:radar.dy('creator',u,1,s,timeout=150)))(url,int(now))
        if not isinstance(response,dict) or not response.get('ok'):
            code=((response or {}).get('error') or {}).get('code','UPSTREAM_BROKEN') if isinstance(response,dict) else 'UPSTREAM_BROKEN'
            if code in ('NEED_LOGIN','PLATFORM_BLOCKED','RATE_LIMITED'):
                radar.set_account(db,status=code,blocked_at=now,message=radar.MESSAGES[code])
            raise ValueError('作者近期作品暂时读取失败。')
        if response.get('resolved_url')!=url or not isinstance(response.get('items'),list):
            raise ValueError('作者主页身份无法确认。')
        clean=[]
        for raw in response['items']:
            item=radar.search_item(raw)
            if not item or item.get('author_sec_uid') not in ('',uid):continue
            ts=raw.get('published_epoch')
            if type(ts) is not int or not 0<ts<=now+86400:continue
            if type(item['likes']) is not int:continue
            clean.append((uid,item['aweme_id'],item['likes'],ts,now))
        if not clean:raise ValueError('作者主页没有返回可用的点赞样本。')
        with db:
            db.executemany('''insert into author_baseline_samples values(?,?,?,?,?)
                on conflict(sec_uid,video_id) do update set likes=excluded.likes,
                published_epoch=excluded.published_epoch,observed_at=excluded.observed_at''',clean)
            db.execute("update author_baseline_jobs set status='done',last_success=?,error='' where profile_id=? and sec_uid=?",(now,pid,uid))
            promoted=_promote(db,pid,uid,now)
        radar.account_ready(db,'已读取搜索结果作者的公开作品。')
        return f'已读取作者作品样本，{promoted} 条达到相对表现门槛。'
    except Exception as exc:
        message=str(exc)[:180] if isinstance(exc,ValueError) else '作者样本读取失败，已保留现有资料。'
        db.execute("update author_baseline_jobs set status='failed',error=? where profile_id=? and sec_uid=?",(message,pid,uid));db.commit()
        return message


def turn(db,at=None,force=False):
    """Fairly rotate automatic searches, author samples, and followed creators."""
    import radar
    now=at if at is not None else time.time()
    s=radar.settings(db);hour=radar.now().hour
    active=bool(s['douyin_enabled'] and (force or (s['auto'] and s['active_start']<=hour<s['active_end'])))
    pending_search=active and bool(db.execute("select 1 from keywords where day=? and platform='douyin' and status='queued' limit 1",(radar.today(),)).fetchone())
    pending_sample=active and bool(next_job(db))
    gap=max(20,s['search_gap_minutes'])*60
    pending_creator=any(not row['last_attempt'] or now-row['last_attempt']>=24*3600 or
                        bool(row['last_error']) and now-row['last_attempt']>=gap
                        for row in db.execute('select last_attempt,last_error from monitored_creators where enabled=1'))
    available={'search':pending_search,'baseline':pending_sample,'creator':pending_creator}
    order=['search','baseline','creator']
    previous=(radar.setting(db,'dy_account') or {}).get('last_read_kind')
    start=(order.index(previous)+1)%3 if previous in order else 0
    return next((order[(start+i)%3] for i in range(3) if available[order[(start+i)%3]]),None)


def read_next(db,force=False,at=None):
    """All scheduled readers share one rate limit and rotate between kinds of work."""
    import radar
    import monitor
    if radar.setting(db,'auto') and radar.setting(db,'douyin_enabled'):
        fill_queue(db)
    now=at if at is not None else time.time()
    selected=turn(db,now,force)
    if not selected:return None
    account=radar.account(db)
    if account.get('status')=='RATE_LIMITED' and now-(account.get('blocked_at') or 0)>=24*3600:
        radar.account_ready(db,'限流暂停期已结束，按原间隔继续读取。');account=radar.account(db)
    if account.get('status') in ('NEED_LOGIN','PLATFORM_BLOCKED','RATE_LIMITED'):
        return '等待抖音账号恢复。'
    gap=max(20,radar.setting(db,'search_gap_minutes'))*60
    left=gap-(now-(account.get('last_search_at') or 0))
    if left>0:return f'距离下次抖音读取还需约 {int((left+59)//60)} 分钟。'
    if selected in ('search','baseline') and not account.get('logged_in'):
        return '等待登录抖音。'
    if selected=='search':
        row=db.execute("select word from keywords where day=? and platform='douyin' and status='queued' order by rowid limit 1",(radar.today(),)).fetchone()
        if not row:return None
        count=radar.search_keyword(db,radar.today(),row['word'])
        return '搜索未完成，稍后继续。' if count is None else f'搜索「{row["word"]}」，{count} 条达到同号倍数门槛。'
    if selected=='baseline':return run_one(db,at=now)
    rows=db.execute('select * from monitored_creators where enabled=1 order by coalesce(last_attempt,0),added_epoch').fetchall()
    gap=max(20,radar.setting(db,'search_gap_minutes'))*60
    for row in rows:
        if not row['last_attempt'] or now-row['last_attempt']>=monitor.DAY or (row['last_error'] and now-row['last_attempt']>=gap):
            return monitor.scan_creator(db,row['id'],row['profile_id'],at=now)
    return None
