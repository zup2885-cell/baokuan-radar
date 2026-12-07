"""Durable, bounded video-material pipeline. No agent is needed to dispatch work.

Public ShareXtract metadata, installed Whisper and existing authorized collectors
share one persistent queue. MediaCrawler exports are accepted; its commercial
execution stays disabled until written permission has been supplied.
"""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import time

import radar
import workbench

TOOLS_ROOT = Path.home() / 'Library/Application Support/AzuVideoBreakdown'
TOOLS_PYTHON = TOOLS_ROOT / 'venv/bin/python'
CRAWLER_ROOT = TOOLS_ROOT / 'sources/MediaCrawler'
MAX_ATTEMPTS = 3
RETRY_SECONDS = (300, 1800, 7200)
_HEALTH = None


def tool_health():
    global _HEALTH
    if _HEALTH is None:
        code="import importlib.metadata as m,json; print(json.dumps({n:m.version(n) for n in ['sharextract','openai-whisper']}))"
        try:_HEALTH={'versions':json.loads(run([TOOLS_PYTHON,'-c',code],timeout=15))}
        except (OSError,ValueError):_HEALTH={'versions':{}}
    return _HEALTH


def init_schema(db):
    db.execute('''create table if not exists video_tool_jobs(
      profile_id text not null, video_id text not null,
      status text not null default 'queued', phase text not null default '排队中',
      attempts integer not null default 0, next_attempt real not null default 0,
      started_at real not null default 0, updated_at text not null,
      error text not null default '', stages text not null default '{}',
      primary key(profile_id,video_id))''')
    db.commit()


def enabled(db):
    return radar.setting(db, 'video_tools_auto') is not False


def run(argv, timeout=90, cwd=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    env['PATH'] = str(Path.home()/'.local/bin') + os.pathsep + env.get('PATH', '')
    with subprocess.Popen([str(x) for x in argv], cwd=cwd, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, start_new_session=True) as process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            try: process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
            raise ValueError('工具读取超时，已停止本轮任务。') from None
        if process.returncode:
            raw = (stderr or stdout)[-1800:]
            if 'Non-public destination' in raw:
                raise ValueError('公开链接被网络地址检查拦住；请检查代理的 DNS 设置。软件没有绕过检查。')
            raise ValueError('工具没有返回可用资料；已有资料已保留。')
        if len(stdout) > 8 * 1024 * 1024:
            raise ValueError('工具返回内容过大，本轮未导入。')
        return stdout


def extract_share(url):
    import video_breakdown
    if not video_breakdown.CANONICAL_LINK_RE.fullmatch(url):
        raise ValueError('这里只读取明确的抖音作品完整链接。')
    raw = run([TOOLS_PYTHON, '-m', 'sharextract', url, '--format', 'json'], timeout=60)
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('公开链接没有返回有效资料。')
    return value


def number(value, integer=False):
    if type(value) not in (int, float) or not 0 <= value <= 9007199254740991 or not math.isfinite(value):
        return None
    if integer and int(value) != value:
        return None
    return int(value) if integer else float(value)


def apply_share(db, pid, vid, doc):
    """Only import explicit fields for this exact work. Page body is NOT a transcript."""
    meta = doc.get('metadata') if isinstance(doc.get('metadata'), dict) else {}
    if str(meta.get('video_id') or '') != vid or doc.get('platform') != 'douyin':
        raise ValueError('公开链接返回的作品编号不匹配，未写入资料。')
    if doc.get('kind') != 'video' or not str(doc.get('extraction_method') or '').startswith('first_party_public_'):
        raise ValueError('没有取得可核对的抖音原站作品资料。')
    row = db.execute('select * from videos where aweme_id=?', (vid,)).fetchone()
    stats = meta.get('stats') if isinstance(meta.get('stats'), dict) else {}
    title = str(doc.get('title') or '').strip()[:300]
    author = str(doc.get('author') or '').strip()[:80]
    duration = number(meta.get('duration_seconds'))
    values = {'views': number(stats.get('play_count'), True), 'likes': number(stats.get('digg_count'), True)}
    if values['views']==0 and (values['likes'] or row['likes'] or 0)>0:values['views']=None
    # Public metadata is a fallback, not a replacement for already verified service counters.
    db.execute('''update videos set
        desc=case when trim(coalesce(desc,''))='' or desc like '抖音视频 %' then coalesce(nullif(?,''),desc) else desc end,
        author=coalesce(nullif(author,''),nullif(?,'')),
        duration=coalesce(duration,?), views=coalesce(views,?), likes=coalesce(likes,?),updated_at=?
        where aweme_id=?''', (title, author, duration, values['views'], values['likes'], workbench.stamp(), vid))
    observed = {'views': values['views'], 'likes': values['likes'], 'duration': duration,
                'extraction_method': doc.get('extraction_method'),
                'retrieved_at': str(doc.get('retrieved_at') or '')[:80],
                'warnings': [str(x)[:400] for x in (doc.get('warnings') or [])[:10]],
                'metadata_only': True}
    db.execute('insert into research_observations(video_id,observed_at,origin,document) values(?,?,?,?)',
               (vid, datetime.now(timezone.utc).isoformat(timespec='microseconds'), 'ShareXtract 公开元数据', workbench.encode(observed)))
    db.commit()
    return {'status': 'obtained', 'reason': '公开标题与元数据已保存；没有把标题或简介当作逐字稿。', **observed}


def enqueue(db, pid, vid, retry=False):
    import video_breakdown
    if not video_breakdown._is_member_video(db, pid, vid):
        raise ValueError('这条作品不属于当前拆解列表。')
    db.execute('insert or ignore into video_tool_jobs(profile_id,video_id,updated_at) values(?,?,?)',
               (pid, vid, workbench.stamp()))
    if retry:
        db.execute("""update video_tool_jobs set status='queued',phase='排队中',attempts=0,next_attempt=0,error='',updated_at=?
                      where profile_id=? and video_id=? and status!='running'""", (workbench.stamp(), pid, vid))
    db.commit()


def queue_all(db):
    if not enabled(db): return
    import video_breakdown
    video_breakdown.init_schema(db)
    rows = [
        dict(r) for r in db.execute(
            'select profile_id,video_id from breakdown_items union select profile_id,video_id from breakdown_picks'
        )
    ]
    for row in rows:
        enqueue(db, row['profile_id'], row['video_id'])
    # A user-supplied transcript wakes a previously blocked job without doing another public read.
    db.execute('''update video_tool_jobs set status='queued',phase='资料已补充',next_attempt=0
       where status in ('waiting_material','waiting_login') and exists(
         select 1 from videos v where v.aweme_id=video_tool_jobs.video_id and length(trim(coalesce(v.transcript,'')))>=15)
       and not exists(select 1 from reference_evidence e where e.profile_id=video_tool_jobs.profile_id
         and e.video_id=video_tool_jobs.video_id and e.report is not null)''')
    account=radar.account(db)
    import video_breakdown
    if account.get('status') not in ('NEED_LOGIN','PLATFORM_BLOCKED','RATE_LIMITED') or video_breakdown._qovia_ready(db):
        db.execute("update video_tool_jobs set status='queued',phase='验证后继续',next_attempt=0 where status='waiting_login'")
    db.commit()


def recover(db):
    # Must only be called while holding Radar's shared tick lock.
    db.execute("update video_tool_jobs set status='queued',phase='中断后继续',next_attempt=0,error='上次任务中断，已保存的资料保留。' where status='running'")
    db.commit()


def pending(db, at=None):
    if not enabled(db): return False
    return bool(db.execute("select 1 from video_tool_jobs where status in ('queued','retry') and next_attempt<=? limit 1",
                           (time.time() if at is None else at,)).fetchone())


def save_state(db, pid, vid, status, phase, stages, error='', next_attempt=0):
    db.execute('''update video_tool_jobs set status=?,phase=?,stages=?,error=?,next_attempt=?,updated_at=?
                  where profile_id=? and video_id=?''',
               (status, phase, workbench.encode(stages), error[:500], next_attempt, workbench.stamp(), pid, vid))
    db.commit()


def transcribe_whisper(db,row):
    """Preserve real ASR time segments even for remotely collected works."""
    import evidence
    import video_breakdown
    doc=evidence.local_transcribe(row,prefer_whisper=True,return_document=True)
    text=str(doc.get('text') or '').strip()
    if len(re.sub(r'\W','',text))<15:raise ValueError('未识别出足够的口播，不能生成完整拆解。')
    segments=[]
    for raw in doc.get('segments') or []:
        start=number(raw.get('start'));end=number(raw.get('end'));body=str(raw.get('text') or '').strip()
        if not body or start is None or end is None or end<start:continue
        segments.append({'start':start,'end':end,'time':video_breakdown.format_time(start),'text':body})
    duration=number(doc.get('duration'))
    db.execute('''insert into breakdown_transcripts(video_id,segments,duration,updated_at) values(?,?,?,?)
      on conflict(video_id) do update set segments=excluded.segments,duration=excluded.duration,updated_at=excluded.updated_at''',
      (row['aweme_id'],workbench.encode(segments),duration,workbench.stamp()))
    db.commit()
    return text,'whisper'


def run_next(db, at=None, extractor=None, collector=None, transcriber=None, analyzer=None,
             interactive=False,video_id=None,profile_id=None):
    """Shared tick lock is held by caller; one job per turn, capped retries."""
    import evidence
    import video_breakdown
    moment = time.time() if at is None else at
    if not enabled(db): return None
    query="select * from video_tool_jobs where status in ('queued','retry') and next_attempt<=?"
    params=[moment]
    if video_id is not None:
        query+=' and video_id=? and profile_id=?';params.extend([video_id,profile_id])
    job = db.execute(query+' order by next_attempt,updated_at limit 1', params).fetchone()
    if not job: return None
    pid, vid = job['profile_id'], job['video_id']
    if not video_breakdown._is_member_video(db, pid, vid):
        save_state(db,pid,vid,'cancelled','作品已移出列表',{})
        return '已停止处理移出列表的作品。'
    attempts = job['attempts'] + 1
    db.execute("update video_tool_jobs set status='running',attempts=?,started_at=? where profile_id=? and video_id=?",
               (attempts,moment,pid,vid)); db.commit()
    stages = json.loads(job['stages'])
    import mediacrawler_adapter
    crawler_allowed=mediacrawler_adapter.permitted(db)
    if stages.get('mediacrawler',{}).get('status') not in ('export_imported','obtained'):
        stages['mediacrawler'] = {'status':'waiting_interaction' if crawler_allowed else 'purpose_required',
            'reason':'已按确认用途接入；首次读取请点「采集这条视频」，本人完成登录或验证。' if crawler_allowed else '等待确认个人非商业学习研究用途，或提供商用书面授权；已有导出可导入。'}
    try:
        row = db.execute('select * from videos where aweme_id=?', (vid,)).fetchone()
        existing = evidence.get(db,pid,vid) or {}
        has_text = len(re.sub(r'\W','',row['transcript'] or '')) >= 15
        # Preserve existing reviewed reports. A deliberate re-analysis remains a separate action.
        stale=video_breakdown.is_report_stale(db,pid,vid,existing,video_breakdown.profile_signature(db,pid),
                                             row['transcript'] or '',existing.get('comments') or [],row['desc'] or '')[0]
        if existing.get('report') and not stale and not interactive:
            stages.update(sharextract={'status':'reused','reason':'已有作品资料，未重复读取。'},
                          whisper={'status':'reused' if has_text else 'awaiting_media','reason':'保留已有逐字稿。' if has_text else '现有报告没有完整逐字稿，未伪造。'},
                          analysis={'status':'reused','reason':'已有拆解保留。'})
            save_state(db,pid,vid,'done' if has_text else 'waiting_material','已复用本地资料' if has_text else '等待音视频或逐字稿',stages)
            return '三工具流程已检查，已有资料与拆解保留。'
        if row['platform']=='douyin' and not has_text and stages.get('sharextract',{}).get('status') != 'obtained':
            save_state(db,pid,vid,'running','读取公开链接',stages)
            try:
                url='https://www.douyin.com/video/'+vid
                stages['sharextract']=apply_share(db,pid,vid,(extractor or extract_share)(url))
            except Exception as exc:
                stages['sharextract']={'status':'failed','reason':str(exc)[:300]}
        else:
            stages.setdefault('sharextract',{'status':'reused' if has_text else 'not_applicable','reason':'使用已有逐字稿。' if has_text else '本地文件没有公开分享链接。'})
        if interactive and crawler_allowed and row['platform']=='douyin':
            save_state(db,pid,vid,'running','MediaCrawler 采集（本人完成验证）',stages)
            try:
                message=mediacrawler_adapter.collect(db,pid,vid)
                stages['mediacrawler']={'status':'obtained','reason':message}
                row=db.execute('select * from videos where aweme_id=?',(vid,)).fetchone()
                has_text=len(re.sub(r'\W','',row['transcript'] or ''))>=15
            except Exception as exc:
                stages['mediacrawler']={'status':'failed','reason':str(exc)[:300]}
        account = radar.account(db)
        login_blocked = account.get('status') in ('NEED_LOGIN','PLATFORM_BLOCKED','RATE_LIMITED')
        if not has_text and row['platform']=='douyin':
            save_state(db,pid,vid,'running','补齐作品与评论',stages)
            if collector is not None:
                stages['collector']=collector(db,pid,vid)
            elif video_breakdown._qovia_ready(db):
                # The public adapter supports standalone works as well as tracked works.
                import qovia
                evidence.enqueue(db,pid,vid,allow_irrelevant=True)
                message=evidence.run_next(db,reader=lambda ident:qovia.fetch(ident),
                                          transcriber=lambda row:qovia.transcribe(row['aweme_id']),external=True,
                                          video_id=vid,profile_id=pid,analyze_material=False)
                stages['collector']={'status':'attempted','reason':str(message or '')[:300]}
            elif login_blocked:
                stages['collector']={'status':'waiting_login','reason':account.get('message') or '抖音需要本人登录或验证。'}
            elif moment < evidence.next_read(db):
                stages['collector']={'status':'waiting_interval','reason':'遵守原有的抖音读取间隔。'}
            else:
                evidence.enqueue(db,pid,vid,allow_irrelevant=True)
                message=evidence.run_next(db,transcriber=lambda row:transcribe_whisper(db,row),
                                          video_id=vid,profile_id=pid,analyze_material=False)
                stages['collector']={'status':'attempted','reason':str(message or '')[:300]}
        row = db.execute('select * from videos where aweme_id=?',(vid,)).fetchone()
        has_text = len(re.sub(r'\W','',row['transcript'] or '')) >= 15
        if has_text:
            stages['whisper']={'status':'reused','reason':'已有完整文字稿，未重复转写。'}
        elif row['play_url']:
            save_state(db,pid,vid,'running','Whisper 语音转文字',stages)
            value=(transcriber or (lambda value:transcribe_whisper(db,value)))(row)
            text=value[0] if isinstance(value,tuple) else value
            source=value[1] if isinstance(value,tuple) else 'whisper'
            if not isinstance(text,str) or len(re.sub(r'\W','',text))<15 or source not in ('whisper','aliyun-asr'):
                raise ValueError('语音转写没有取得足够文字，原资料保留。')
            db.execute("update videos set transcript=?,transcript_source=?,updated_at=? where aweme_id=? and trim(coalesce(transcript,''))=''",
                       (text,source,workbench.stamp(),vid));db.commit()
            has_text=True
            stages['whisper']={'status':'obtained','reason':'已从实际媒体取得逐字稿。','characters':len(text)}
        else:
            stages['whisper']={'status':'awaiting_media','reason':'未取得可转写音视频；标题和简介不会充当逐字稿。'}
        if not has_text:
            state='waiting_login' if stages.get('collector',{}).get('status')=='waiting_login' else 'retry' if attempts<MAX_ATTEMPTS else 'waiting_material'
            reason='抖音需要本人验证；可在连接与设置中打开验证窗口。' if state=='waiting_login' else '没有取到完整文字稿，等待可读取的音视频或逐字稿。'
            stages['analysis']={'status':'waiting_material','reason':'完整拆解等待逐字稿，不根据标题编造内容。'}
            save_state(db,pid,vid,state,'等待本人验证' if state=='waiting_login' else '等待视频资料',stages,reason,
                       moment+RETRY_SECONDS[min(attempts-1,2)] if state=='retry' else 0)
            return reason
        save_state(db,pid,vid,'running','AI 拆解与原句核对',stages)
        video_breakdown.analyze_video(db,pid,vid,analyzer=analyzer)
        stages['analysis']={'status':'obtained','reason':'已保存拆解，并核对引用是否来自真实材料。'}
        save_state(db,pid,vid,'done','拆解已完成',stages)
        video_breakdown.clear_item_error(db,pid,vid)
        return '视频资料已处理，逐字稿与拆解已保存。'
    except Exception as exc:
        error=str(exc)[:400] or '处理未完成，已保存的资料保留。'
        state='retry' if attempts<MAX_ATTEMPTS else 'failed'
        save_state(db,pid,vid,state,'等待重试' if state=='retry' else '处理未完成',stages,error,
                   moment+RETRY_SECONDS[min(attempts-1,2)] if state=='retry' else 0)
        return error


def import_crawler_export(db,pid,vid,records):
    """Import a user-provided export, not licensed crawler code or fabricated data."""
    import evidence
    import video_breakdown
    if not video_breakdown._is_member_video(db,pid,vid):raise ValueError('找不到当前列表中的作品。')
    if not isinstance(records,list) or not 1<=len(records)<=201:
        raise ValueError('请提供一条作品及最多 200 条评论的 JSON 数组。')
    if any(not isinstance(r,dict) for r in records):raise ValueError('导出格式不正确。')
    # Every row must explicitly identify the requested work; reject mixed imports atomically.
    if any(str(r.get('aweme_id') or '')!=vid for r in records):
        raise ValueError('导出中混有其他作品或缺少作品编号，未导入。')
    works=[r for r in records if not r.get('comment_id') and not r.get('cid')]
    if len(works)!=1:raise ValueError('导出必须包含且只包含一条作品资料。')
    def count(value):
        if isinstance(value,str) and re.fullmatch(r'\d{1,16}',value):value=int(value)
        return number(value,True)
    work=works[0];counts={k:count(work.get(src)) for k,src in
        [('likes','liked_count'),('comments','comment_count'),('favorites','collected_count'),('shares','share_count')]}
    db.execute('''update videos set likes=coalesce(likes,?),comments=coalesce(comments,?),
       favorites=coalesce(favorites,?),shares=coalesce(shares,?),
       desc=case when trim(coalesce(desc,''))='' or desc like '抖音视频 %' then coalesce(nullif(?,''),desc) else desc end,
       author=coalesce(nullif(author,''),nullif(?,'')),updated_at=? where aweme_id=?''',
       (counts['likes'],counts['comments'],counts['favorites'],counts['shares'],str(work.get('desc') or work.get('title') or '')[:300],
        str(work.get('nickname') or '')[:80],workbench.stamp(),vid))
    comments=[];seen=set()
    for raw in records:
        cid=str(raw.get('comment_id') or raw.get('cid') or '')
        text=raw.get('content') or raw.get('text')
        if not re.fullmatch(r'\d{5,30}',cid) or cid in seen or not isinstance(text,str) or not text.strip():continue
        seen.add(cid);comments.append({'id':cid,'text':text.strip()[:1000],
          'likes':count(raw.get('digg_count')),'replies':count(raw.get('sub_comment_count'))})
    # Merge comments by ID; never discard an earlier, larger verified sample.
    db.execute('''insert or ignore into reference_evidence(profile_id,video_id,status,requested_at,updated_at)
                  values(?,?,'materials',?,?)''',(pid,vid,time.time(),workbench.stamp()))
    old=(evidence.get(db,pid,vid) or {}).get('comments') or []
    merged={c['id']:c for c in old};merged.update({c['id']:c for c in comments})
    if comments:
        db.execute("update reference_evidence set comments=?,comments_status='sample',comments_at=?,updated_at=? where profile_id=? and video_id=?",
                   (workbench.encode(list(merged.values())[:200]),workbench.stamp(),workbench.stamp(),pid,vid))
    db.execute('insert into research_observations(video_id,observed_at,origin,document) values(?,?,?,?)',
               (vid,datetime.now(timezone.utc).isoformat(timespec='microseconds'),'MediaCrawler 用户导出',
                workbench.encode(dict(counts,comment_sample_count=len(comments),imported_at=workbench.stamp()))))
    db.commit()
    enqueue(db,pid,vid,retry=True)
    row=db.execute('select stages from video_tool_jobs where profile_id=? and video_id=?',(pid,vid)).fetchone()
    stages=json.loads(row[0]);stages['mediacrawler']={'status':'export_imported','reason':'用户提供的采集导出已导入；没有启动受限的商业采集。','comments':len(comments)}
    db.execute('update video_tool_jobs set stages=? where profile_id=? and video_id=?',(workbench.encode(stages),pid,vid));db.commit()
    return {'video_id':vid,'comments_imported':len(comments)}


def status(db,pid):
    import mediacrawler_adapter
    versions=tool_health()['versions']
    permission=mediacrawler_adapter.permitted(db)
    jobs=[dict(r) for r in db.execute('select * from video_tool_jobs where profile_id=? order by updated_at desc',(pid,))]
    for row in jobs:
        row['stages']=json.loads(row['stages'])
        row['title']=(db.execute('select desc from videos where aweme_id=?',(row['video_id'],)).fetchone() or ['已移出的作品'])[0]
    return {'auto_enabled':enabled(db), 'tools':{
        'sharextract':{'installed':bool(versions.get('sharextract')),'version':versions.get('sharextract'),'connected':True,'purpose':'公开链接与作品元数据'},
        'whisper':{'installed':bool(radar.WHISPER_PYTHON.is_file() and radar.WHISPER_MODEL.is_dir()) or bool(versions.get('openai-whisper') and (TOOLS_ROOT/'models/base.pt').is_file()),'version':versions.get('openai-whisper'),'connected':True,'purpose':'实际音视频转文字'},
        'mediacrawler':{'installed':(CRAWLER_ROOT/'main.py').is_file(),'connected':True,'execution_enabled':permission,'status':'manual_login_required' if permission else 'purpose_required',
                        'purpose':(radar.setting(db,'video_tools_mediacrawler_authorization') or {}).get('kind') or '尚未确认用途'}},
        'jobs':jobs,'counts':{name:sum(r['status']==name for r in jobs) for name in ['queued','running','retry','done','waiting_login','waiting_material','failed']}}
