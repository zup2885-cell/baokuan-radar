"""热点雷达本机界面：只监听 127.0.0.1:8777。"""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from contextlib import closing
import json
import math
import os
from pathlib import Path
import re
import sys
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit, parse_qs, unquote

sys.dont_write_bytecode=True

import radar
import workbench
import analytics_bridge
import monitor
import evidence
import collection
import latest
import car_comments
import studio_api
import creator_feed
import track_hot
import video_breakdown
import video_tools
import own_account
import today_recommendations

UI=Path(__file__).resolve().parent/'ui'
VERSION='2.14.0'
ASSET_TYPES={'.html':'text/html', '.css':'text/css', '.js':'application/javascript',
             '.woff2':'font/woff2', '.ttf':'font/ttf', '.svg':'image/svg+xml',
             '.png':'image/png', '.json':'application/json'}
PORT=int(os.environ.get('BAOKUAN_PORT','8777'))
JOB={'name':None,'started':0,'result':'','error':''}
JOB_LOCK=threading.Lock()
PAUSE_AUTO_UNTIL=time.time()+45


def start_job(name,work,lock=True,on_skip=None):
    with JOB_LOCK:
        if JOB['name']:return False
        JOB.update(name=name,started=time.time(),result='',error='')
    def run():
        err=''
        result=''
        try:
            if lock:
                acquired=False
                attempts=15 if name!='自动整理视频资料与拆解' else 1
                for idx in range(attempts):
                    with radar.single('tick') as ok:
                        if ok:
                            acquired=True
                            result=work() or '完成'
                            break
                    if idx<attempts-1:time.sleep(1)
                if not acquired:
                    if on_skip:
                        try:on_skip()
                        except Exception:pass
                    result='上一轮还没跑完，请稍后再试'
                    err=result
            else:result=work() or '完成'  # tick 自己持锁
        except Exception as error:
            err=str(error).strip()[:200] or type(error).__name__
            result='出错：'+err
        with JOB_LOCK:JOB.update(result=result,error=err,name=None)
    threading.Thread(target=run,daemon=True).start()
    return True


def start_interactive_job(name,work):
    global PAUSE_AUTO_UNTIL
    PAUSE_AUTO_UNTIL=time.time()+120
    with JOB_LOCK:
        current_name=JOB['name']
    if current_name!='自动整理视频资料与拆解':
        return start_job(name,work)
    PAUSE_AUTO_UNTIL=time.time()+300
    def queued():
        deadline=time.time()+360
        while time.time()<deadline:
            if start_job(name,work):return
            time.sleep(1)
    threading.Thread(target=queued,daemon=True).start()
    return True


def _send_macos_notification(text):
    result = subprocess.run(['/usr/bin/osascript', '-e',
        'on run argv\ndisplay notification (item 1 of argv) with title "热点雷达 · 今日提醒"\nend run',
        '--', text], timeout=5, check=False)
    return result.returncode == 0


def check_due_notifications(db, now_dt=None, notifier=None):
    moment = now_dt or radar.now()
    if moment.tzinfo is not None:
        moment = moment.astimezone(radar.CST)
    day, clock = moment.strftime('%Y-%m-%d'), moment.strftime('%H:%M')
    key = 'notified_notes:' + day
    sent = set(radar.setting(db, key) or [])
    count = 0
    for note in db.execute('''select id,text from studio_notes where day=? and remind=1 and done=0
                             and coalesce(nullif(publish_time,''),'09:00')<=? order by id''', (day, clock)):
        if note['id'] in sent:
            continue
        try:
            if (notifier or _send_macos_notification)(note['text']) is False:
                continue
        except (OSError, subprocess.TimeoutExpired):
            continue
        sent.add(note['id'])
        radar.put(db, key, sorted(sent))
        count += 1
    return count


def collection_worker():
    turn=0
    # A small durable worker; the existing launchd task also resumes this queue when the window is closed.
    while True:
        try:
            with closing(radar.connect()) as db:
                if os.environ.get('BAOKUAN_DISABLE_NOTIFICATIONS') != '1':
                    check_due_notifications(db)
                if time.time()<PAUSE_AUTO_UNTIL:
                    threading.Event().wait(10)
                    continue
                video_tools.queue_all(db)
                if video_tools.pending(db):
                    def pipeline_work():
                        with closing(radar.connect()) as connection:return video_tools.run_next(connection)
                    if start_job('自动整理视频资料与拆解',pipeline_work):
                        turn+=1
                        threading.Event().wait(30)
                        continue
                collection.queue_all(db)
                if latest.enabled(db):
                    available=db.execute(f'''select distinct m.video_id from ({creator_feed.TRACKED_VIDEO_IDS_ALL_SQL}) m
                        join reference_evidence e on e.video_id=m.video_id
                        where e.comments_status in ('sample','empty')''').fetchall()
                    ready=any(not (report:=car_comments.get(db,row[0])) or report['status']!='done' and report['next_attempt']<=time.time() for row in available)
                    if ready:
                        def summarize_comments():
                            with closing(radar.connect()) as connection:return car_comments.run_next(connection)
                        start_job('整理观众评论问题',summarize_comments)
                    elif latest.due_creator(db):
                        def refresh_latest():
                            with closing(radar.connect()) as connection:return latest.refresh_due(connection)
                        start_job('检查对标博主更新',refresh_latest)
                pending=db.execute("select 1 from collection_jobs where status in ('queued','partial','waiting_connection') and next_attempt<=? limit 1",(time.time(),)).fetchone()
                analyze_ready=db.execute("""select 1 from reference_evidence e join videos v on v.aweme_id=e.video_id
                    where e.status='materials' and trim(coalesce(v.transcript,''))!=''
                      and (exists(select 1 from breakdown_items b where b.profile_id=e.profile_id and b.video_id=e.video_id)
                        or exists(select 1 from breakdown_picks p where p.profile_id=e.profile_id and p.video_id=e.video_id))
                    limit 1""").fetchone()
                if analyze_ready and turn%3==2:
                    def analyze():
                        with closing(radar.connect()) as connection:return evidence.analyze_collected(connection)
                    start_job('整理视频拆解',analyze)
                elif pending:
                    import qovia
                    if not all(qovia.status().values()):
                        db.execute("update collection_jobs set status='waiting_connection',error='尚未连接 Qovia，等待连接后补齐。' where status in ('queued','partial')");db.commit()
                    else:
                        def work():
                            with closing(radar.connect()) as connection:return collection.run_next(connection)
                        start_job('自动补齐视频资料',work)
                elif analyze_ready:
                    def analyze():
                            with closing(radar.connect()) as connection:return evidence.analyze_collected(connection)
                    start_job('整理视频结构与评论',analyze)
        except Exception:pass  # Persistent queue keeps the work for the next attempt.
        turn+=1
        threading.Event().wait(30)


def video_dict(row,full=False,db=None):
    doc={k:row[k] for k in row.keys() if full or k not in ('transcript','play_url')}
    doc['analysis']=json.loads(row['analysis']) if row['analysis'] else None
    doc['analysis_model']=doc.get('analysis_model') or 'codex'
    doc['analysis_provider']=doc.get('analysis_provider') or 'codex'
    tags=json.loads(row['tags'] or '[]')
    doc['tags']=radar.unique_text(tags) if isinstance(tags,list) else []
    if row['platform']=='douyin':
        import focus
        benchmark=focus.video_benchmark(db,'legacy',row['aweme_id']) if db is not None else None
        doc['ratio']=(benchmark or {}).get('ratio')
        doc['benchmark']=benchmark
    return doc


def login_work():
    result=radar.dy('login')
    with closing(radar.connect()) as db:
        if result.get('ok'):
            radar.account_ready(db,'小号已登录，下一轮会按搜索间隔继续。');return '小号登录成功'
        code=(result.get('error') or {}).get('code') or 'NEED_LOGIN'
        message=radar.MESSAGES.get(code,'这次扫码没有完成，可以再试一次。')
        doc=radar.account(db)
        if doc.get('status')=='RATE_LIMITED' and time.time()-(doc.get('blocked_at') or 0)<24*3600:
            radar.set_account(db,message=message+' 仍需等待限流暂停期结束。')
        else:radar.set_account(db,status='NEED_LOGIN',message=message)
        return message


def challenge_work(query=None):
    with closing(radar.connect()) as db:
        doc=radar.account(db)
        if doc.get('status')=='RATE_LIMITED' and time.time()-(doc.get('blocked_at') or 0)<24*3600:
            return '限流暂停 24 小时中，请等待暂停期结束'
        word=(query or '').strip()[:60] if isinstance(query,str) else ''
        if not word:
            word=(db.execute("select word from keywords where day=? and platform='douyin' and status='queued' order by rowid limit 1",(radar.today(),)).fetchone() or ['新能源汽车'])[0]
        result=radar.dy('challenge',word)
        if result.get('ok'):
            radar.account_ready(db,'本人验证已完成，现在可以继续搜索抖音赛道视频。')
            return '验证完成；抖音搜索仍遵守原有读取间隔'
        code=(result.get('error') or {}).get('code') or 'PLATFORM_BLOCKED'
        status=code if code in ('NEED_LOGIN','RATE_LIMITED') else 'PLATFORM_BLOCKED'
        message=radar.MESSAGES[status] if code!='CHALLENGE_CLOSED' else '验证尚未确认完成，搜索继续暂停。请重新打开验证窗口并本人完成验证。'
        radar.set_account(db,status=status,blocked_at=time.time(),message=message)
        return message


def reanalyze_work(ident,provider=None):
    with closing(radar.connect()) as db:
        return '拆完了' if radar.process(db,ident,force=True,provider=provider) else '拆解失败，请查看视频详情和运行记录'


def classify_hot_work():
    with closing(radar.connect()) as db:
        return '；'.join(radar.platforms.NAMES[p]+'：'+radar.try_classify_hot(db,radar.today(),p) for p in radar.platforms.NAMES
                       if db.execute('select 1 from hot where day=? and platform=?',(radar.today(),p)).fetchone()) or '热榜没有待分类词条'


def refresh_douyin_hot_work():
    # The fetch happens before replacing today's rows: a network failure keeps the previous list.
    rows=radar.fetch_hot()
    with closing(radar.connect()) as db:
        radar.save_hot(db,radar.today(),rows,'douyin')
        return f'已读取 {len(rows)} 条抖音热点；'+radar.try_classify_hot(db,radar.today(),'douyin')


def classify_douyin_hot_work():
    with closing(radar.connect()) as db:
        return radar.try_classify_hot(db,radar.today(),'douyin')


def validate_settings(data,current):
    limits={'keywords_per_day':(1,12,'每天关键词数'),'per_keyword':(1,10,'每词拆解数'),
            'min_likes':(0,1000000000,'最低点赞数'),'recent_days':(1,180,'最近天数'),
            'search_gap_minutes':(20,1440,'搜索间隔分钟数'),'active_start':(0,23,'开始时间'),
            'active_end':(1,24,'结束时间')}
    for platform in ('bilibili','youtube'):
        limits[platform+'_search_gap_minutes']=(20,1440,'平台搜索间隔')
        limits[platform+'_min_views']=(0,1000000000,'最低播放数')
    limits['youtube_searches_per_day']=(1,50,'YouTube 每天 API 搜索上限')
    if any(k not in radar.DEFAULTS for k in data):raise ValueError('设置中包含未知项目')
    current=dict(current)
    for key,value in data.items():
        if key in ('douyin_min_ratio','bilibili_min_ratio','youtube_min_ratio'):
            if isinstance(value,str):
                try:value=float(value.strip())
                except ValueError:raise ValueError('最低爆款倍数须为 0–1000000 的数字，0 表示不限') from None
            if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1000000:
                raise ValueError('最低爆款倍数须为 0–1000000 的数字，0 表示不限')
        elif key in ('screening_provider','analysis_provider'):
            label='筛选模型' if key=='screening_provider' else '分析模型'
            if value not in ('codex','qwen'):raise ValueError(label+'须为 Codex 或千问')
        elif key=='qwen_model':
            if not isinstance(value,str) or not re.fullmatch(r'qwen[a-zA-Z0-9._-]{1,79}',value.strip()):
                raise ValueError('千问模型名须以 qwen 开头，最多 80 字，只能含字母、数字、点、下划线和短横线')
            value=value.strip()
        elif key in limits:
            low,high,label=limits[key]
            if isinstance(value,str) and re.fullmatch(r'[0-9]+',value.strip()):value=int(value.strip())
            if type(value) is not int or not low<=value<=high:raise ValueError(f'{label}须为 {low}–{high} 之间的整数')
        elif key=='auto' or key.endswith('_enabled'):
            if type(value) is not bool:raise ValueError('自动运行须为开启或关闭')
        elif key in ('fixed_keywords','youtube_fixed_keywords'):
            if not isinstance(value,list) or any(not isinstance(v,str) for v in value):raise ValueError('固定关键词须为文字列表')
            width=80 if key=='youtube_fixed_keywords' else 20
            if len(value)>10 or any(len(v.strip())>width for v in value):raise ValueError(f'固定关键词最多 10 个，每个最多 {width} 字')
            if key=='youtube_fixed_keywords' and any(v.strip() and (not re.search('[A-Za-z]',v) or re.search('[\u4e00-\u9fff]',v)) for v in value):raise ValueError('YouTube 固定关键词请填写英文搜索词')
            value=radar.unique_text(value,limit=10,width=width)
        elif key=='youtube_hot_category':
            if value not in ('','2'):raise ValueError('YouTube 热榜分类须为总榜或汽车')
        elif key=='field':
            if not isinstance(value,str) or not 1<=len(value.strip())<=200:raise ValueError('账号领域须为 1–200 字')
            value=value.strip()
        elif key=='benchmark_creators':
            if not isinstance(value,list) or len(value)>20:raise ValueError('对标博主须为列表，最多 20 位')
            creators=[];seen=set()
            for item in value:
                if not isinstance(item,dict) or set(item)!={'name','platform'}:raise ValueError('每位对标博主须包含名称和平台')
                name=item['name'];platform=item['platform']
                if (not isinstance(name,str) or not 1<=len(name.strip())<=60 or
                    re.search(r'[\r\n|｜]',name)):raise ValueError('对标博主名称须为 1–60 字，不能包含换行或竖线')
                if not isinstance(platform,str) or platform not in radar.platforms.NAMES:raise ValueError('对标博主平台须为抖音、B站、YouTube 或 X')
                name=name.strip();ident=(name.casefold(),platform)
                if ident not in seen:creators.append({'name':name,'platform':platform});seen.add(ident)
            value=creators
        current[key]=value
    if current['active_start']>=current['active_end']:raise ValueError('结束时间必须晚于开始时间，运行时段不能跨天')
    if len(current['youtube_fixed_keywords'])>current['keywords_per_day']:raise ValueError('英文固定关键词数量不能超过每天关键词数')
    if len(current['fixed_keywords'])>current['keywords_per_day']:raise ValueError('固定关键词数量不能超过每天关键词数')
    return current


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def send(self,body,status=200,kind='application/json; charset=utf-8'):
        data=body if isinstance(body,bytes) else json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)

    def body(self):
        try:size=int(self.headers.get('Content-Length') or 0)
        except ValueError:raise ValueError('请求长度不正确')
        if not 0<=size<=200000:raise ValueError('请求内容大小不正确')
        try:doc=json.loads(self.rfile.read(size) or b'{}')
        except (ValueError,UnicodeError):raise ValueError('请求必须是有效的 JSON 对象')
        if not isinstance(doc,dict):raise ValueError('请求必须是 JSON 对象')
        return doc

    def do_GET(self):
        url=urlsplit(self.path);q={k:v[0] for k,v in parse_qs(url.query).items()}
        aliases = {'/': 'studio.html', '/index.html': 'studio.html',
                   '/legacy': 'workbench.html', '/workbench.html': 'workbench.html'}
        if not url.path.startswith('/api/'):
            root = UI.resolve()
            rel = aliases.get(url.path, unquote(url.path).lstrip('/'))
            try:
                target = (root / rel).resolve()
                kind = ASSET_TYPES.get(target.suffix.lower())
                if kind and root in target.parents and target.is_file():
                    if target.suffix.lower() in ('.html', '.css', '.js', '.json'):
                        kind += '; charset=utf-8'
                    return self.send(target.read_bytes(), kind=kind)
            except (OSError, RuntimeError, ValueError):
                pass
            if url.path in aliases:
                return self.send('<h1>页面文件暂时无法读取，请重新打开热点雷达</h1>'.encode(),
                                 503, 'text/html; charset=utf-8')
            return self.send({'error':'找不到这个地址'},404)
        try:
            with closing(radar.connect()) as db:return self.get_api(db,url,q)
        except ValueError as error:return self.send({'error':str(error)},400)
        except Exception:return self.send({'error':'读取本地数据失败，请检查后台日志'},500)

    def get_api(self,db,url,q):
        if url.path=='/api/health':return self.send({'ok':True,'app':'baokuan-radar','version':VERSION,'ui_ready':(UI/'studio.html').is_file()})
        if url.path.startswith('/api/studio/'):
            with JOB_LOCK:job=dict(JOB)
            return self.send(studio_api.read(db,url.path[len('/api/studio'):],q,job))
        if url.path.startswith('/api/workbench/'):
            pid=q.get('profile','legacy')
            action=url.path.rsplit('/',1)[-1]
            if action=='state':
                doc=workbench.state(db,pid)
                import storyboard_bridge
                doc['storyboard_url']=storyboard_bridge.BASE
                with JOB_LOCK:doc['job']={'name':JOB['name'],'result':JOB['result']}
                return self.send(doc)
            if action=='references':return self.send(workbench.list_refs(db,pid,q.get('q',''),q.get('scope','matched'),q.get('material',''),q.get('page',1),q.get('order','recent'),q.get('creator','')))
            if action=='track-videos':
                doc=workbench.track_videos(db,pid,q.get('track','汽车'));doc['scheduler_enabled']=monitor.scheduler_enabled()
                return self.send(doc)
            if action=='creator-avatar':
                portrait=monitor.avatar(db,pid,q.get('id'))
                return self.send(bytes(portrait['image']),kind=portrait['mime']) if portrait else self.send({'error':'头像尚未获取'},404)
            if action=='video-cover':
                cover=creator_feed.get_cover(db,pid,q.get('id'))
                return self.send(bytes(cover['image']),kind=cover['mime']) if cover else self.send({'error':'封面尚未获取'},404)
            if action=='reference':
                doc=workbench.get_ref(db,q.get('id'),pid)
                doc['evidence']=evidence.get(db,pid,q.get('id'))
                return self.send(doc)
            if action=='qovia-status':
                import qovia
                connection=qovia.status();radar.put(db,'qovia_connection_state',connection)
                return self.send(connection)
            if action=='collection-status':return self.send(collection.summary(db))
            if action=='comparison':return self.send(workbench.comparison(db,q.get('id')))
            if action=='weekly':
                import weekly
                return self.send(weekly.summary(db,pid,q.get('week','previous')))
            if action=='topic':return self.send(workbench.get_topic(db,q.get('id')))
            if action=='works':return self.send(analytics_bridge.read_works())
            if action=='monitors':
                last=radar.account(db).get('last_search_at') or 0
                gap=max(20,radar.setting(db,'search_gap_minutes'))*60
                return self.send({'items':monitor.creators(db,pid),'scheduler_enabled':monitor.scheduler_enabled(),
                                  'pipeline_verified':bool(radar.setting(db,'evidence_pipeline_verified')),
                                  'next_read_at':last+gap if last else 0})
            return self.send({'error':'找不到这个地址'},404)
        platform=q.get('platform','')
        if platform and platform not in radar.platforms.NAMES:return self.send({'error':'未知平台'},400)
        if url.path=='/api/state':
            day=q.get('day') or radar.today()
            keywords=[dict(r) for r in db.execute('select * from keywords where day=? order by rowid',(day,))]
            today_keywords=keywords if day==radar.today() else [dict(r) for r in db.execute('select * from keywords where day=? order by rowid',(radar.today(),))]
            days=[r[0] for r in db.execute("select day from videos where status not in ('candidate','irrelevant') and day>'' union select day from keywords order by day desc limit 30")]
            logs=[dict(r) for r in db.execute('select * from log order by rowid desc limit 12')]
            counts={r[0]:r[1] for r in db.execute('select status,count(*) from videos where day=? group by 1',(day,))}
            with JOB_LOCK:job={'name':JOB['name'],'result':JOB['result'],'error':JOB.get('error','')}
            today_count=db.execute("select count(*) from videos where day=? and status not in ('candidate','irrelevant')",(radar.today(),)).fetchone()[0]
            return self.send({'today':radar.today(),'day':day,'days':days,'account':radar.account(db),'settings':radar.settings(db),
                              'youtube_key_configured':bool(radar.platforms.youtube_key()),
                              'aliyun_key_configured':bool(radar.aliyun.api_key()),
                              'platform_states':{p:radar.platform_state(db,p) for p in ('bilibili','youtube','x')},
                              'keywords':keywords,'today_keywords':today_keywords,'logs':logs,'counts':counts,'today_count':today_count,'job':job,
                              'saved':db.execute('select count(*) from videos where saved=1').fetchone()[0]})
        if url.path=='/api/videos':
            if q.get('view')=='library':
                rows=db.execute('select * from videos where saved=1 order by saved_at desc').fetchall()
                needle=(q.get('q') or '').strip();tag=q.get('tag') or ''
                if needle:rows=[r for r in rows if needle.casefold() in '\n'.join(str(r[k] or '') for k in ('desc','transcript','analysis','note','author','tags')).casefold()]
                items=[video_dict(r,db=db) for r in rows]
                if tag:items=[v for v in items if tag in v['tags']]
            else:
                rows=db.execute("select * from videos where day=? and status not in ('candidate','irrelevant') order by likes desc",(q.get('day') or radar.today(),)).fetchall()
                items=[video_dict(r,db=db) for r in rows]
            if platform:items=[v for v in items if v['platform']==platform]
            return self.send({'items':items})
        if url.path=='/api/video':
            row=db.execute('select * from videos where aweme_id=?',(q.get('id'),)).fetchone()
            if not row:return self.send({'error':'找不到这条视频'},404)
            doc=video_dict(row,True,db)
            records=list(db.execute('select * from video_analyses where aweme_id=? order by updated_at,rowid',(row['aweme_id'],)))
            versions={r['model']:{'provider':r['provider'],'model':r['model'],'analysis':json.loads(r['analysis']),'updated_at':r['updated_at']} for r in records}
            variants={r['provider']:versions[r['model']] for r in records}
            if doc['analysis']:
                versions[doc['analysis_model']]={'provider':doc['analysis_provider'],'model':doc['analysis_model'],'analysis':doc['analysis'],'updated_at':doc['updated_at']}
                variants[doc['analysis_provider']]=versions[doc['analysis_model']]
            provider=q.get('analysis_provider')
            if provider and provider not in ('codex','qwen'):return self.send({'error':'未知分析模型'},400)
            selected=versions.get(q.get('analysis_model')) or variants.get(provider)
            if selected:
                doc.update(analysis=selected['analysis'],analysis_provider=selected['provider'],analysis_model=selected['model'])
            doc['analyses']=variants
            doc['analysis_versions']=versions
            return self.send(doc)
        if url.path=='/api/hot':
            day=q.get('day') or radar.today()
            context=radar.hot_context(db);field,tracks,_=context
            items=radar.hot_items(db,day,context,platform or None)
            if not radar.platforms.youtube_key():items=[r for r in items if r['platform']!='youtube']
            counts={'all':len(items),'related':sum(r['related'] is True for r in items),
                    'tracks':{t:sum(r['track']==t for r in items) for t in tracks+['未分类']}}
            track=q.get('track','')
            if track and track not in tracks+['未分类']:return self.send({'error':'未知的热榜赛道'},400)
            if q.get('related','') not in ('','0','1'):return self.send({'error':'相关筛选须为 0 或 1'},400)
            if track:items=[r for r in items if r['track']==track]
            if q.get('related')=='1':items=[r for r in items if r['related'] is True]
            return self.send({'items':items,'tracks':tracks,'counts':counts,'field':field,'day':day})
        if url.path=='/api/tags':
            tags={}
            for (text,) in db.execute('select tags from videos where saved=1'+(' and platform=?' if platform else ''),(platform,) if platform else ()):
                for t in radar.unique_text(json.loads(text or '[]')):tags[t]=tags.get(t,0)+1
            return self.send({'items':sorted(tags.items(),key=lambda kv:-kv[1])})
        self.send({'error':'找不到这个地址'},404)

    def do_PATCH(self):
        return self.do_POST()

    def do_DELETE(self):
        return self.do_POST()

    def do_POST(self):
        if self.headers.get('Origin') not in (None,f'http://127.0.0.1:{PORT}',f'http://localhost:{PORT}'):return self.send({'error':'不允许从其他网站操作本机工具'},403)
        parsed=urlsplit(self.path)
        if self.command == 'POST' and parsed.path=='/api/studio/breakdown/upload-media':
            return self.handle_media_upload(parsed)
        try:data=self.body()
        except ValueError as error:return self.send({'error':str(error)},400)
        if self.command != 'POST':
            if not parsed.path.startswith('/api/studio/'):
                return self.send({'error':'找不到这个地址'},404)
            data['_method'] = self.command
        try:
            with closing(radar.connect()) as db:return self.post_api(db,parsed.path,data)
        except ValueError as error:return self.send({'error':str(error)},400)
        except Exception:return self.send({'error':'本地操作失败，请检查后台日志'},500)

    def handle_media_upload(self, parsed):
        q={k:v[0] for k,v in parse_qs(parsed.query).items()}
        temp_path=None
        try:
            try:size=int(self.headers.get('Content-Length') or 0)
            except ValueError:raise ValueError('上传文件大小不正确')
            if size<=0:raise ValueError('请选择有效的本地视频或音频文件')
            if size>video_breakdown.MAX_MEDIA_BYTES:
                raise ValueError(f'文件超过 {video_breakdown.MAX_MEDIA_BYTES//(1024*1024)} MB 限制，请压缩或先提取音频再导入')
            clean_name,ext=video_breakdown.validate_media_filename(q.get('filename',''))
            with JOB_LOCK:busy=JOB['name']
            if busy:
                return self.send({'ok':False,'running':False,'error':'正在处理：'+busy+'，请等当前任务完成后再上传。'},409)
            language=q.get('language','zh')
            if language not in ('zh','en'):language='zh'
            auto_analyze=q.get('auto_analyze','0') in ('1','true','yes')
            target_vid=(q.get('video_id') or '').strip()
            title=q.get('title','')
            author=q.get('author','')

            with closing(radar.connect()) as db:
                pid=studio_api.current(db)
                if target_vid:
                    if not video_breakdown._is_member_video(db,pid,target_vid):
                        raise ValueError('找不到要补转逐字稿的视频记录。')
                    vid=target_vid
                else:
                    vid=None
            created_local=False

            radar.MEDIA.mkdir(parents=True,exist_ok=True,mode=0o700)
            with tempfile.NamedTemporaryFile(prefix='vb-upload-',suffix=ext,dir=radar.MEDIA,delete=False) as tmp:
                temp_path=Path(tmp.name)
                remaining=size
                while remaining>0:
                    chunk=self.rfile.read(min(256*1024,remaining))
                    if not chunk:raise ValueError('文件上传中断，请重试。')
                    tmp.write(chunk)
                    remaining-=len(chunk)

            with closing(radar.connect()) as db:
                if not vid:
                    vid=video_breakdown.create_local_video(db,pid,clean_name,title=title,author=author)
                    created_local=True

            def transcribe_work():
                with closing(radar.connect()) as connection:
                    return video_breakdown.transcribe_media_file(
                        connection,pid,vid,temp_path,language=language,auto_analyze=auto_analyze
                    )

            def skip_cleanup():
                try:temp_path.unlink()
                except OSError:pass
                with closing(radar.connect()) as connection:
                    if created_local:
                        video_breakdown.delete_orphan_local_video(connection,pid,vid)
                    else:
                        video_breakdown.set_item_error(connection,pid,vid,'上一轮后台任务尚未结束，本次转写未开始，请稍后重试。')

            job_name='转写本地音视频并拆解' if auto_analyze else '转写本地音视频'
            accepted=start_job(job_name,transcribe_work,on_skip=skip_cleanup)
            if not accepted:
                try:temp_path.unlink()
                except OSError:pass
                if created_local:
                    with closing(radar.connect()) as db:
                        video_breakdown.delete_orphan_local_video(db,pid,vid)
                return self.send({'ok':False,'running':False,'error':'后台正在处理其他任务，请稍后再试。'},409)
            return self.send({
                'ok':True,'running':True,'video_id':vid,'name':job_name,
                'message':'文件已接收，正在用本机 faster-whisper 转写逐字稿（完成后会自动清理原临时文件）…',
            },202)
        except ValueError as error:
            if temp_path:
                try:temp_path.unlink()
                except OSError:pass
            return self.send({'error':str(error)},400)
        except Exception:
            if temp_path:
                try:temp_path.unlink()
                except OSError:pass
            return self.send({'error':'本地文件上传失败，请检查文件后重试'},500)

    def post_api(self,db,path,data):
        if path.startswith('/api/studio/'):
            global PAUSE_AUTO_UNTIL
            PAUSE_AUTO_UNTIL=time.time()+90
            route=path[len('/api/studio'):]
            method=data.pop('_method','POST')
            if method not in ('POST','PATCH','DELETE'):raise ValueError('请求方法不正确')
            pid=studio_api.current(db)
            if route in ('/login','/challenge'):
                return self.post_api(db,'/api'+route,data)
            if route=='/video-tools/retry':
                vid=workbench.text(data.get('video_id'),'视频编号',80,True)
                video_tools.enqueue(db,pid,vid,retry=True)
                def tools_work():
                    with closing(radar.connect()) as connection:return video_tools.run_next(connection)
                accepted=start_job('自动整理视频资料与拆解',tools_work)
                return self.send({'ok':True,'queued':True,'running':accepted})
            if route=='/video-tools/crawl':
                import mediacrawler_adapter
                if not mediacrawler_adapter.permitted(db):
                    raise ValueError('MediaCrawler 需要先确认个人非商业学习研究用途，或提供商用授权；当前可导入已有采集 JSON。')
                vid=workbench.text(data.get('video_id'),'视频编号',80,True)
                if not video_breakdown._is_member_video(db,pid,vid):raise ValueError('找不到当前列表中的作品。')
                video_tools.enqueue(db,pid,vid,retry=True)
                def crawl_work():
                    with closing(radar.connect()) as connection:
                        return video_tools.run_next(connection,interactive=True,video_id=vid,profile_id=pid)
                accepted=start_job('读取指定视频（本人完成登录或验证）',crawl_work)
                return self.send({'ok':accepted,'running':accepted},202 if accepted else 409)
            if route in ('/recommendations/regenerate', '/own-account/sync-public') and method == 'POST':
                name, operation = {
                    '/recommendations/regenerate': ('按当前人设重生成推荐拍法', today_recommendations.regenerate_for_profile),
                    '/own-account/sync-public': ('同步本人公开主页数据', own_account.sync_public_profile),
                }[route]
                def profile_work():
                    with closing(radar.connect()) as connection:
                        return operation(connection, pid)
                accepted = start_job(name, profile_work)
                return self.send(dict(ok=accepted, running=accepted, name=name), 202 if accepted else 409)
            if route=='/track-hot/refresh':
                return self.send(dict(ok=True,**track_hot.refresh_events(db,pid)))
            if route=='/track-hot/videos/search':
                query=workbench.text(data.get('query'),'搜索词',60,True)
                if track_hot.is_auto_profile(db,pid) and any(bad.lower() in query.lower() for bad in track_hot.NON_AUTO_EXCLUSIONS):
                    raise ValueError('汽车赛道请搜索车企、车型或用车相关词。')
                workbench.track_read_guard(db)
                def search_work():
                    with closing(radar.connect()) as connection:
                        return track_hot.search_videos(connection,pid,query)
                track = track_hot.track_name(db,pid)
                name = '搜索抖音赛道视频' if track_hot.is_auto_profile(db,pid) else f'搜索抖音 · {track}'
                accepted=start_job(name,search_work)
                return self.send({'ok':accepted,'running':accepted,'name':name,
                                  'message':f'正在搜索抖音近 7 天「{track}」视频样本，完成后会自动刷新…' if accepted else '正在处理其他任务，请稍后再试'},
                                 202 if accepted else 409)
            if route=='/grab':
                if data.get('kind')=='hot':
                    def hot_work():
                        with closing(radar.connect()) as connection:
                            res=track_hot.refresh_events(connection,pid)
                            return (res.get('event_run') or {}).get('message') or '热点已刷新'
                    name = f'刷新{track_hot.track_name(db,pid)}热点'
                    accepted=start_job(name,hot_work)
                    return self.send({'ok':accepted,'running':accepted,'name':name},202 if accepted else 409)
                def refresh():
                    messages=[]
                    with closing(radar.connect()) as connection:
                        enabled_rows=[c for c in monitor.creators(connection,pid) if c['enabled']]
                        for idx,creator in enumerate(enabled_rows):
                            if idx>0:time.sleep(2)
                            try:messages.append(latest.refresh_creator(connection,creator['id'],manual=True))
                            except ValueError as exc:messages.append((creator['display_name'] or '对标博主')+'：'+str(exc))
                        radar.put(connection,'studio_last_refresh',workbench.stamp())
                    return '；'.join(messages) or '请先添加并启用一个对标博主。'
                accepted=start_interactive_job('检查对标博主更新',refresh)
                return self.send({'ok':accepted,'running':accepted,'error':'' if accepted else '正在处理其他任务，请稍后再试'},202 if accepted else 409)
            if route in ('/breakdown','/breakdown/import-link'):
                result=video_breakdown.import_links(
                    db,pid,data.get('text'),title=data.get('title',''),author=data.get('author',''),
                )
                if video_tools.enabled(db):
                    first=result['first_id']
                    def imported_work():
                        with closing(radar.connect()) as connection:
                            return video_tools.run_next(connection,interactive=True,video_id=first,profile_id=pid)
                    result['auto_processing']=start_job('读取新提交的视频并拆解',imported_work)
                return self.send({**result,'ok':True,'video_breakdown':video_breakdown.build(db,pid,studio_api.library(db,pid))})
            if route=='/breakdown/pick':
                raw_ids=data.get('video_ids') or ([data['video_id']] if data.get('video_id') else [])
                res=video_breakdown.pick_videos(db,pid,raw_ids)
                running=False
                if data.get('auto_start',True) and video_tools.enabled(db):
                    first=res['first_id']
                    def picked_work():
                        with closing(radar.connect()) as connection:
                            return video_tools.run_next(connection,interactive=True,video_id=first,profile_id=pid)
                    running=start_interactive_job('拆解选中的视频',picked_work)
                return self.send({**res,'ok':True,'running':running,'video_breakdown':video_breakdown.build(db,pid,studio_api.library(db,pid))})
            if route=='/breakdown/unpick':
                vid=workbench.text(data.get('video_id'),'视频编号',80,True)
                video_breakdown.unpick_video(db,pid,vid)
                return self.send({'ok':True,'video_id':vid,'video_breakdown':video_breakdown.build(db,pid,studio_api.library(db,pid))})
            if route=='/breakdown/analyze':
                vid=workbench.text(data.get('video_id'),'视频编号',80,True)
                video_breakdown.assert_can_analyze(db,pid,vid)
                def analyze_work():
                    with closing(radar.connect()) as connection:
                        res=video_breakdown.analyze_video(connection,pid,vid)
                        return res['message']
                accepted=start_job('按当前方向拆解视频',analyze_work)
                return self.send({
                    'ok':accepted,'running':accepted,'video_id':vid,'name':'按当前方向拆解视频',
                    'error':'' if accepted else '后台正在处理其他任务，请稍后再试。',
                    'message':f'正在按「{track_hot.track_name(db,pid)}」方向拆解视频并核验原句…' if accepted else '后台正在处理其他任务，请稍后再试。',
                },202 if accepted else 409)
            if route=='/breakdown/fetch-public':
                vid=workbench.text(data.get('video_id'),'视频编号',80,True)
                if not video_breakdown._is_member_video(db,pid,vid):
                    raise ValueError('找不到这条视频记录。')
                row=db.execute('select platform from videos where aweme_id=?',(vid,)).fetchone()
                if not row or row['platform']!='douyin':
                    raise ValueError('本地导入的视频没有抖音公开页面，请直接上传音视频转写或手动粘贴逐字稿。')
                if video_breakdown._qovia_ready(db) and creator_feed.is_tracked_video(db,pid,vid):
                    return self.post_workbench(db,'evidence-request',dict(profile_id=pid,id=vid))
                account=radar.account(db)
                if account.get('status') in ('NEED_LOGIN','PLATFORM_BLOCKED','RATE_LIMITED'):
                    status_msg=account.get('message') or radar.MESSAGES.get(account['status'],'')
                    raise ValueError(f'目前未连接 Qovia，且抖音网页读取受限（{status_msg or account["status"]}）。可直接点「粘贴逐字稿」或「上传本地音视频转写」，或先点「打开抖音验证窗口」。')
                if time.time()<evidence.next_read(db):
                    raise ValueError('距离上次抖音读取间隔太近，请稍后再试；现在也可以直接粘贴逐字稿或上传本地音视频立刻拆解。')
                evidence.enqueue(db,pid,vid,allow_irrelevant=True)
                def fetch_work():
                    with closing(radar.connect()) as connection:
                        return evidence.run_next(connection,video_id=vid,profile_id=pid,analyze_material=False) or '已尝试读取公开资料。'
                accepted=start_job('尝试补齐公开资料',fetch_work)
                return self.send({
                    'ok':accepted,'running':accepted,'video_id':vid,'name':'尝试补齐公开资料',
                    'error':'' if accepted else '后台正在处理其他任务，请稍后再试。',
                    'message':'正在尝试从抖音公开页面读取基础信息与评论样本…' if accepted else '后台正在处理其他任务，请稍后再试。',
                },202 if accepted else 409)
            if route=='/research/run':
                creators=data.get('creators')
                if not isinstance(creators,list) or not 2<=len(creators)<=10:raise ValueError('请选择 2–10 位博主作对照')
                ids=[]
                for ident in dict.fromkeys(creators):
                    monitor.creator(db,ident,pid)
                    slot=db.execute('select video_id from latest_creator_slots where creator_id=?',(ident,)).fetchone()
                    if slot and slot[0]:ids.append(slot[0])
                if len(ids)<2:raise ValueError('至少两位博主需要有已收录的视频')
                return self.post_workbench(db,'compare',dict(profile_id=pid,ids=ids,title='对标博主最新视频对照'))
            if route=='/research/start':
                import studio_research
                with JOB_LOCK:busy=bool(JOB['name'])
                if busy:return self.send({'error':'后台正在处理任务，请等当前任务结束。'},409)
                studio_research.prepare(db,pid,data)
                def research_work():
                    with closing(radar.connect()) as connection:return studio_research.run(connection,pid)
                accepted=start_job('对标账号调研',research_work)
                return self.send({'ok':accepted,'running':accepted},202 if accepted else 409)
            if route=='/research/pause':
                import studio_research
                return self.send({'ok':True,'run':studio_research.pause(db,pid,data.get('paused'))})
            if route=='/survey/estimate':
                import topic_survey
                return self.send(topic_survey.estimate(db,pid,data.get('kind','radar'),data))
            if route=='/survey/radar/run':
                import topic_survey
                payload=dict(data)
                def radar_work():
                    with closing(radar.connect()) as connection:
                        rep=topic_survey.run_radar(connection,pid,payload)
                        return f"已生成「{rep['title']}」（{rep['meta'].get('sample_count',0)} 条样本）"
                accepted=start_job('赛道同质化雷达分析',radar_work)
                return self.send({'ok':accepted,'running':accepted,'name':'赛道同质化雷达分析'},202 if accepted else 409)
            if route=='/survey/pulse/run':
                import topic_survey
                payload=dict(data)
                def pulse_work():
                    with closing(radar.connect()) as connection:
                        rep=topic_survey.run_pulse(connection,pid,payload)
                        return f"已生成「{rep['title']}」"
                accepted=start_job('大盘风向归纳',pulse_work)
                return self.send({'ok':accepted,'running':accepted,'name':'大盘风向归纳'},202 if accepted else 409)
            if route=='/survey/bench/run':
                import topic_survey
                payload=dict(data)
                def bench_work():
                    with closing(radar.connect()) as connection:
                        rep=topic_survey.run_bench(connection,pid,payload)
                        return f"已生成「{rep['title']}」"
                accepted=start_job('多片横向对标分析',bench_work)
                return self.send({'ok':accepted,'running':accepted,'name':'多片横向对标分析'},202 if accepted else 409)
            if route=='/survey/report/delete':
                import topic_survey
                rid=workbench.text(data.get('id'),'报告编号',64,True)
                topic_survey.delete_report(db,pid,rid)
                return self.send(dict(ok=True,**topic_survey.state(db,pid)))
            if route=='/lowfan/search':
                import topic_survey
                query=workbench.text(data.get('query'),'搜索词',60,True)
                payload=dict(data,query=query)
                workbench.track_auth_guard(db)
                def lowfan_work():
                    with closing(radar.connect()) as connection:
                        res=topic_survey.search_lowfan(connection,pid,payload)
                        return res['message']
                accepted=start_interactive_job(f'挖掘「{query}」低粉爆款',lowfan_work)
                return self.send({'ok':accepted,'running':accepted,'name':'低粉爆款挖掘'},202 if accepted else 409)
            if route=='/comments/fetch':
                import topic_survey
                payload=dict(data)
                if 'use_ai' not in payload:
                    payload['use_ai']=False
                manual=str(payload.get('manual_comments') or '').strip()
                res=None
                if manual and not payload['use_ai']:
                    res=topic_survey.mine_comments(db,pid,payload)
                else:
                    acquired=False
                    for idx in range(20):
                        with radar.single('tick') as ok:
                            if ok:
                                acquired=True
                                res=topic_survey.mine_comments(db,pid,payload)
                                break
                        if idx<19:time.sleep(1)
                    if not acquired:
                        raise ValueError('后台正在访问抖音，请等几秒再试')
                vid=str(payload.get('video_id') or (res.get('report') or {}).get('query_key') or '')
                return self.send(dict(ok=True,**topic_survey.video_comments_panel(db,pid,vid)))
            if route=='/comments/mine':
                import topic_survey
                payload=dict(data)
                manual=str(payload.get('manual_comments') or '').strip()
                use_ai=payload.get('use_ai',True) is not False
                if manual and not use_ai:
                    return self.send(topic_survey.mine_comments(db,pid,payload))
                def comments_work():
                    with closing(radar.connect()) as connection:
                        res=topic_survey.mine_comments(connection,pid,payload)
                        return f"已提炼「{res['report']['title']}」"
                accepted=start_job('评论区痛点挖选题',comments_work)
                return self.send({'ok':accepted,'running':accepted,'name':'评论区痛点挖选题'},202 if accepted else 409)
            if route=='/accounts' and method=='POST':
                res=studio_api.mutate(db,route,data,method)
                cid=res['id']
                def sync_new_creator():
                    with closing(radar.connect()) as connection:
                        try:return latest.refresh_creator(connection,cid,manual=True)
                        finally:radar.put(connection,'studio_last_refresh',workbench.stamp())
                res['auto_syncing']=start_interactive_job('同步新添加的对标博主',sync_new_creator)
                return self.send(res)
            if route=='/accounts/refresh' and method=='POST':
                cid=workbench.text(data.get('id'),'博主编号',64,True)
                row=monitor.creator(db,cid,pid)
                def sync_one_creator():
                    with closing(radar.connect()) as connection:
                        try:
                            msg=latest.refresh_creator(connection,cid,manual=True)
                            return (row['display_name']+'：'+msg) if row['display_name'] else msg
                        finally:radar.put(connection,'studio_last_refresh',workbench.stamp())
                accepted=start_interactive_job(f"同步{row['display_name'] or '对标博主'}",sync_one_creator)
                return self.send({'ok':accepted,'running':accepted,'error':'' if accepted else '正在处理其他任务，请稍后再试'},202 if accepted else 409)
            return self.send(studio_api.mutate(db,route,data,method))
        if path.startswith('/api/workbench/'):
            return self.post_workbench(db,path.rsplit('/',1)[-1],data)
        stamp=radar.now().isoformat(timespec='seconds')
        if path in ('/api/save','/api/note','/api/reanalyze'):
            if not isinstance(data.get('id'),str) or not db.execute('select 1 from videos where aweme_id=?',(data['id'],)).fetchone():
                return self.send({'error':'找不到这条视频'},404)
        if path=='/api/save':
            if type(data.get('saved')) is not bool:raise ValueError('收藏状态须为开启或关闭')
            db.execute('update videos set saved=?,saved_at=?,updated_at=? where aweme_id=?',(int(data['saved']),stamp if data['saved'] else None,stamp,data['id']));db.commit()
            return self.send({'ok':True})
        if path=='/api/note':
            tags=data.get('tags',[]);note=data.get('note','')
            if not isinstance(tags,list) or any(not isinstance(t,str) for t in tags):raise ValueError('标签须为文字列表')
            if not isinstance(note,str) or len(note)>5000:raise ValueError('备注须为文字，且不超过 5000 字')
            tags=radar.unique_text(tags)
            db.execute('update videos set tags=?,note=?,updated_at=? where aweme_id=?',(json.dumps(tags,ensure_ascii=False),note,stamp,data['id']));db.commit()
            return self.send({'ok':True})
        if path=='/api/settings':
            current=validate_settings(data,radar.settings(db))
            db.executemany('insert into settings values(?,?) on conflict(key) do update set value=excluded.value',
                           [(key,json.dumps(value,ensure_ascii=False)) for key,value in current.items()]);db.commit()
            return self.send({'ok':True,'settings':current})
        challenge_q=data.get('query') if isinstance(data,dict) else None
        jobs={'/api/login':('扫码登录',login_work),'/api/challenge':('验证窗口',lambda:challenge_work(challenge_q)),
              '/api/classify-hot':('热榜分类',classify_hot_work),
              '/api/run':('立即运行',lambda:radar.tick(force=True))}
        if path=='/api/reanalyze':
            ident=data['id']
            provider=data.get('analysis_provider')
            if provider is not None and provider not in ('codex','qwen'):raise ValueError('分析模型须为 Codex 或千问')
            jobs[path]=('拆解文案',lambda:reanalyze_work(ident,provider))
        if path in jobs:
            name,work=jobs[path]
            accepted=start_job(name,work,lock=path!='/api/run')
            with JOB_LOCK:busy=JOB['name']
            return self.send({'ok':accepted,'busy':busy})
        self.send({'error':'找不到这个地址'},404)

    def post_workbench(self,db,action,data):
        if latest.enabled(db) and action in ('import','search','track-search'):
            raise ValueError('当前只跟踪博主的最新一条视频，请在爆款参考中添加或检查博主。')
        if action=='latest-topic':return self.send(latest.save_topic(db,data.get('profile_id'),data.get('id'),data.get('index')))
        if action=='car-comments':
            pid=data.get('profile_id')
            workbench.get_ref(db,data.get('id'),pid)
            def summarize():
                with closing(radar.connect()) as connection:
                    report=car_comments.generate(connection,data['id'],pid=pid)
                    unit=' 个汽车问题。' if track_hot.is_auto_profile(connection,pid) else ' 个观众评论问题。'
                    return '已整理 '+str(len(report['topics']))+unit
            accepted=start_job('整理观众评论问题',summarize)
            return self.send({'ok':accepted,'name':'整理观众评论问题'},202 if accepted else 409)
        if action=='profile':return self.send(workbench.save_profile(db,data))
        if action=='qovia-keys':
            import qovia
            values={scope:data.get(scope,'') for scope in qovia.ACCOUNTS}
            if not any(values.values()):raise ValueError('请填写需要连接的密钥。')
            for value in values.values():
                if value and (not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9._-]{12,512}',value)):
                    raise ValueError('密钥格式不正确，请检查后再保存。')
            for scope,value in values.items():
                if value:qovia.save_key(scope,value)
            collection.resume(db)
            connection=qovia.status();radar.put(db,'qovia_connection_state',connection)
            return self.send({'ok':True,'status':connection})
        if action in ('qovia-evidence','evidence-request'):
            pid=data.get('profile_id');vid=data.get('id')
            workbench.get_ref(db,vid,pid)
            collection.enqueue(db,vid)
            def qovia_work():
                with closing(radar.connect()) as connection:
                    return collection.run_next(connection,video_id=vid) or '已排队；连接 Qovia 后自动继续。'
            start_job('补齐视频的五项资料',qovia_work)
            return self.send({'ok':True,'collection':collection.video_status(db,vid)})
        if action=='collection-retry':
            collection.resume(db)
            return self.send({'ok':True,'collection':collection.summary(db)})
        if action=='relevance':
            import focus
            result=focus.save_relevance(db,data.get('profile_id'),data.get('id'),data.get('status'),'由你手动确认','manual')
            if data.get('status')=='related':
                db.execute("update reference_evidence set status='materials',error='' where profile_id=? and video_id=? and report is null",
                           (data.get('profile_id'),data.get('id')));db.commit()
            return self.send(result)
        if action=='weekly-generate':
            import weekly
            pid=data.get('profile_id');which=data.get('week','previous')
            if not weekly.summary(db,pid,which)['ready']:
                raise ValueError('这一周已完成的拆解还不够：至少需要 2 条作品和 3 条有依据的分析。')
            def weekly_work():
                with closing(radar.connect()) as connection:return weekly.generate(connection,pid,which)
            accepted=start_job('生成每周汇总',weekly_work)
            return self.send({'ok':accepted,'name':'生成每周汇总'},202 if accepted else 409)
        if action=='reference':return self.send(workbench.save_ref(db,data))
        if action=='transcript':return self.send(workbench.save_transcript(db,data))
        if action=='import':return self.send(workbench.import_link(db,data))
        if action=='topic':return self.send(workbench.save_topic(db,data))
        if action=='storyboard-export':
            import storyboard_bridge
            return self.send(storyboard_bridge.export_topic(db,data.get('profile_id'),data.get('id')))
        if action=='monitor-add':return self.send(monitor.add_creator(db,data))
        if action=='monitor-enabled':return self.send(monitor.set_enabled(db,data.get('id'),data.get('profile_id'),data.get('enabled')))
        if action=='monitor-suggestion':return self.send(monitor.save_suggestion(db,data))
        if action=='evidence-suggestion':return self.send(evidence.save_suggestion(db,data))
        if action=='track-reference':
            return self.send(workbench.save_track_reference(db,data.get('profile_id'),data.get('track'),data.get('id')))
        if action=='track-cancel':
            workbench.cancel_track_videos(db,data.get('profile_id'),data.get('track'))
            return self.send({'ok':True})
        if action=='track-search':
            pid=data.get('profile_id');track=workbench.valid_track(db,pid,data.get('track'))
            query=workbench.text(data.get('query'),'搜索词',60,True)
            workbench.track_auth_guard(db)
            if time.time()<workbench.track_next_read(db):
                if not monitor.scheduler_enabled():
                    workbench.track_read_guard(db)
                workbench.enqueue_track_videos(db,pid,track,query)
                return self.send({'ok':True,'queued':True,'name':'寻找赛道作品',
                                  'message':'已加入后台等待，达到读取间隔后会按顺序处理。'},202)
            workbench.track_read_guard(db)
            def track_work():
                with closing(radar.connect()) as connection:return workbench.discover_track_videos(connection,pid,track,query)
            accepted=start_job('寻找赛道作品',track_work)
            return self.send({'ok':accepted,'name':'寻找赛道作品'},202 if accepted else 409)
        if action in ('hot-refresh','hot-classify'):
            workbench.profile(db,data.get('profile_id'))
            name='更新热点' if action=='hot-refresh' else '热点分类'
            work=refresh_douyin_hot_work if action=='hot-refresh' else classify_douyin_hot_work
            accepted=start_job(name,work)
            return self.send({'ok':accepted,'name':name},202 if accepted else 409)
        if action in ('monitor-scan','monitor-analyze'):
            pid=data.get('profile_id');ident=data.get('id');monitor.creator(db,ident,pid)
            vid=data.get('video_id')
            if action=='monitor-analyze':
                found=creator_feed.is_tracked_video(db,pid,vid,creator_id=ident)
                if not found:raise ValueError('找不到这个博主的作品。')
            def monitor_work():
                with closing(radar.connect()) as connection:
                    if action=='monitor-analyze':
                        collection.enqueue(connection,vid)
                        return collection.run_next(connection,video_id=vid) or '已加入资料补齐队列。'
                    if latest.enabled(connection):return latest.refresh_creator(connection,ident)
                    message=monitor.scan_creator(connection,ident,pid)
                    collection.queue_all(connection)
                    return message+' 已收录的视频都会自动补齐资料。'
            accepted=start_job('检查博主更新' if action=='monitor-scan' else '拆解作品',monitor_work)
            return self.send({'ok':accepted,'name':'检查博主更新' if action=='monitor-scan' else '拆解作品'},202 if accepted else 409)
        if action=='comparison-note':
            workbench.comparison(db,data.get('id'))
            note=workbench.text(data.get('judgement'),'我的判断',5000)
            db.execute('update research_comparisons set judgement=?,updated_at=? where id=?',(note,workbench.stamp(),data['id']));db.commit()
            return self.send({'ok':True})
        if action not in ('compare','search','read-public','transcribe'):
            return self.send({'error':'找不到这个地址'},404)
        with JOB_LOCK:busy=JOB['name']
        if busy:return self.send({'error':'正在处理：'+busy+'。完成后再开始下一项。'},409)
        pid=data.get('profile_id');workbench.profile(db,pid)
        ident=None
        if action=='compare':
            ident=workbench.prepare_comparison(db,data)
            name='对照拆解'
            def task(connection):return workbench.run_comparison(connection,ident)
        elif action in ('search','read-public'):
            detail_id=data.get('id') if action=='read-public' else None
            if detail_id:workbench.get_ref(db,detail_id,pid)
            query=workbench.text(data.get('query') or ('作品 '+detail_id if detail_id else ''),'搜索词',60,True)
            name='读取抖音公开作品'
            def task(connection):return workbench.discover(connection,pid,query,detail_id)
        else:
            workbench.get_ref(db,data.get('id'),pid)
            name='参考视频转写'
            def task(connection):return workbench.transcribe_reference(connection,data['id'],pid)
        def work():
            with closing(radar.connect()) as connection:
                with radar.single('tick') as available:
                    if not available:
                        if ident:
                            connection.execute("update research_comparisons set status='failed',error='上一轮采集仍在运行，本次对照未启动。请稍后重试。' where id=?",(ident,));connection.commit()
                        raise ValueError('上一轮仍在运行，请稍后再试。')
                    return task(connection)
        accepted=start_job(name,work,lock=False)
        if not accepted and ident:
            db.execute("update research_comparisons set status='failed',error='另一个任务正在运行，本次未启动' where id=?",(ident,));db.commit()
        return self.send({'ok':accepted,'id':ident,'name':name},202 if accepted else 409)


if __name__=='__main__':
    httpd=ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
    with closing(radar.connect()) as db:
        studio_api.init_schema(db)
        import qovia
        radar.put(db,'qovia_connection_state',qovia.status())
        db.execute("update research_comparisons set status='failed',error='上次服务中断，对照未完成。原材料保留，请重新生成。' where status in ('queued','running')")
        collector=radar.setting(db,'workbench_collector')
        if collector and collector.get('status')=='running':
            radar.put(db,'workbench_collector',dict(collector,status='failed',message='上次公开页面读取中断，已保存资料仍可使用。'))
        db.commit()
        with radar.single('tick') as available:
            if available:
                collection.recover(db)
                video_tools.recover(db)
        collection.queue_all(db)
        video_tools.queue_all(db)
    if os.environ.get('BAOKUAN_DISABLE_COLLECTION_WORKER')!='1':
        threading.Thread(target=collection_worker,daemon=True).start()
    httpd.serve_forever()
