"""Durable data completion for every collected Douyin video, independent of analysis."""
from datetime import datetime
import json
import math
import time

import radar
import workbench
import qovia

FIELDS={'views':'播放量','finish_rate':'完播率','likes':'点赞','transcript':'逐字稿','comments':'评论内容'}
SATISFIED=('obtained','empty')
BLOCKED=('AUTH_REQUIRED','PERMISSION','BALANCE','NOT_CONNECTED')


def init_schema(db):
    db.execute('''create table if not exists collection_jobs(
      video_id text primary key, status text not null default 'queued', attempts integer not null default 0,
      next_attempt real not null default 0, started_at real not null default 0,
      updated_at text not null, error text not null default '', fields text not null default '{}')''')
    trigger=db.execute("select sql from sqlite_master where type='trigger' and name='queue_collected_douyin'").fetchone()
    if trigger and 'latest_only' not in trigger[0]:db.execute('drop trigger queue_collected_douyin')
    db.execute('''create trigger if not exists queue_collected_douyin after insert on videos
      when new.platform='douyin' and not exists(select 1 from settings where key='latest_only' and value='true') begin
      insert or ignore into collection_jobs(video_id,updated_at) values(new.aweme_id,coalesce(new.created_at,''));
      end''')
    db.commit()


def queue_all(db):
    """All collected Douyin works, including history, search and manual imports. No creator limit."""
    import latest, creator_feed
    if latest.enabled(db):
        db.execute(f"update collection_jobs set status='archived' where video_id not in ({creator_feed.TRACKED_VIDEO_IDS_ALL_SQL})")
        result=db.execute('''insert or ignore into collection_jobs(video_id,updated_at)
          select distinct v.aweme_id,? from videos v join latest_creator_slots s on s.video_id=v.aweme_id''',(workbench.stamp(),))
    else:
        result=db.execute('''insert or ignore into collection_jobs(video_id,updated_at)
          select aweme_id,? from videos where platform='douyin' ''',(workbench.stamp(),))
    db.commit()
    return result.rowcount


def enqueue(db,vid):
    import latest, creator_feed
    if latest.enabled(db) and not creator_feed.is_any_tracked_video(db,vid):
        raise ValueError('当前只处理已关注博主的作品。')
    if not db.execute("select 1 from videos where aweme_id=? and platform='douyin'",(vid,)).fetchone():
        raise ValueError('找不到这条抖音作品。')
    db.execute('''insert into collection_jobs(video_id,updated_at) values(?,?)
      on conflict(video_id) do update set status=case when status='running' then status else 'queued' end,
      next_attempt=0,error='',updated_at=excluded.updated_at''',(vid,workbench.stamp()))
    db.commit()


def _valid_number(value):return type(value) is int and 0<=value<=9007199254740991


def resume(db):
    queue_all(db)
    db.execute("update collection_jobs set status='queued',next_attempt=0,error='' where status in ('blocked','waiting_connection','unavailable','partial')")
    db.commit()


def fields(db,vid):
    row=db.execute('select views,likes,transcript,transcript_source from videos where aweme_id=?',(vid,)).fetchone()
    job=db.execute('select fields from collection_jobs where video_id=?',(vid,)).fetchone()
    saved=json.loads(job['fields']) if job else {}
    result={key:dict(saved.get(key) or {'status':'missing','reason':'尚未取得'}) for key in FIELDS}
    for value in result.values():
        if value['status'] in SATISFIED:value.update(status='missing',available=False)
    if not row:return result
    for key in ('views','likes'):
        if _valid_number(row[key]) and not (key=='views' and row[key]==0 and (row['likes'] or 0)>0):
            result[key].update(status='obtained',available=True)
    if (row['transcript'] or '').strip():
        source={'qovia-xingtu':'Qovia 字幕/转写','aliyun-asr':'百炼语音识别','manual':'手动保存的逐字稿','whisper':'本机语音识别'}.get(row['transcript_source'],'已有逐字稿')
        result['transcript'].update(status='obtained',available=True,reason=source)
    for observation in db.execute('''select document from research_observations where video_id=?
      and origin in ('Qovia 星图','飞书历史数据 · Qovia 星图') order by observed_at desc,id desc''',(vid,)):
        try:rate=json.loads(observation[0]).get('finish_rate')
        except (ValueError,TypeError,AttributeError):continue
        if type(rate) in (int,float) and math.isfinite(rate) and 0<=rate<=1:
            result['finish_rate'].update(status='obtained',available=True);break
    comments=db.execute('''select comments,comments_status from reference_evidence where video_id=?
      and comments_status in ('sample','empty') order by comments_at desc limit 1''',(vid,)).fetchone()
    if comments:result['comments'].update(status='obtained' if json.loads(comments['comments']) else 'empty',available=True)
    return result


def video_status(db,vid):
    row=db.execute('select status,updated_at,error,attempts from collection_jobs where video_id=?',(vid,)).fetchone()
    result=dict(row) if row else {'status':'queued','updated_at':'','error':'','attempts':0}
    result['fields']=fields(db,vid)
    result['complete']=all(f['status'] in SATISFIED for f in result['fields'].values())
    result['missing']=[label for key,label in FIELDS.items() if result['fields'][key]['status'] not in SATISFIED]
    # A historical value can be available even when its last refresh failed.
    return result


def summary(db):
    counts={r[0]:r[1] for r in db.execute("select status,count(*) from collection_jobs where status!='archived' group by status")}
    total=sum(counts.values())
    return {'total':total,'complete':counts.get('complete',0),'running':counts.get('running',0),
            'waiting_connection':counts.get('waiting_connection',0),'blocked':counts.get('blocked',0),
            'queued':counts.get('queued',0),'partial':counts.get('partial',0),
            'unavailable':counts.get('unavailable',0),
            'message':('尚未连接 Qovia，未完成的视频等待补齐' if counts.get('waiting_connection') else
                       '接口受限，查看具体原因后重试' if counts.get('blocked') else
                       '收录后自动逐条补齐；缺失的数据会保留原因')}


def recover(db):
    db.execute("update collection_jobs set status='queued',error='上次读取中断，等待重试。' where status='running'")
    db.commit()


def run_next(db,reader=None,transcriber=None,keys=None,at=None,video_id=None):
    """Caller holds tick lock. Missing credentials never trigger public-page fallback or paid requests."""
    import evidence
    import qovia
    queue_all(db)
    supplied=keys if keys is not None else {scope:qovia.key(scope) for scope in qovia.ACCOUNTS}
    if not all(supplied.values()):
        db.execute("update collection_jobs set status='waiting_connection',error='尚未连接 Qovia 作品和星图接口。' where status in ('queued','waiting_connection','blocked')")
        db.commit();return None
    db.execute("update collection_jobs set status='queued',error='' where status='waiting_connection'");db.commit()
    now=time.time() if at is None else at
    if video_id:
        job=db.execute("select * from collection_jobs where video_id=? and status in ('queued','partial') and next_attempt<=?",(video_id,now)).fetchone()
    else:
        job=db.execute("select * from collection_jobs where status in ('queued','partial') and next_attempt<=? order by attempts,video_id desc limit 1",(now,)).fetchone()
    if not job:return None
    vid=job['video_id']
    prior=fields(db,vid)
    needed=set(FIELDS) if not job['attempts'] else {k for k,v in prior.items() if v['status'] not in SATISFIED}
    if not needed:
        db.execute("update collection_jobs set status='complete',error='',updated_at=? where video_id=?",(workbench.stamp(),vid));db.commit()
        return '这条视频资料已齐全。'
    # Data is shared between profiles. Never fetch the same work twice for two libraries.
    profiles=[r[0] for r in db.execute('select profile_id from research_refs where video_id=? order by added_at,profile_id',(vid,))]
    pid=profiles[0] if profiles else 'legacy'
    db.execute('''insert or ignore into research_refs values(?,?,'unassigned','',0,'自动收录',?,?)''',(pid,vid,workbench.stamp(),workbench.stamp()))
    db.execute("update collection_jobs set status='running',attempts=attempts+1,started_at=?,updated_at=?,error='' where video_id=?",(now,workbench.stamp(),vid));db.commit()
    result={};transcript_failure={}
    def read(video):
        nonlocal result
        if reader:result=reader(video)
        else:
            import latest
            if latest.enabled(db) and 'comments' in needed:
                result=qovia.fetch(video,keys=supplied,needed=needed-{'comments'})
                if not result.get('global_error'):
                    sample=qovia.comment_sample(video,token=supplied['douyin'],pages=2)
                    result.update(comments=sample['comments'],comments_received=sample['received'])
                    result.setdefault('field_results',{})['comments']=sample['field_result']
                    if sample.get('warning'):result.setdefault('warnings',[]).append(sample['warning'])
                    if sample.get('global_error'):result['global_error']=sample['global_error']
            else:result=qovia.fetch(video,keys=supplied,needed=needed)
        return result
    def transcript(row):
        if (result or {}).get('global_error'):
            error=result['global_error']
            transcript_failure.update(status='blocked',**error)
            raise qovia.QoviaError(error['code'],error['reason'])
        try:return (transcriber or (lambda value:qovia.transcribe(value['aweme_id'],token=supplied['xingtu'])))(row)
        except Exception as exc:
            code=getattr(exc,'code','TRANSCRIPTION_FAILED')
            if code in BLOCKED:
                transcript_failure.update(status='blocked',code=code,reason=str(exc));raise
            try:return evidence.local_transcribe(row)
            except Exception:
                reason=(str(exc) if isinstance(exc,ValueError) else '逐字稿读取未完成')+'；语音转写也未完成。'
                transcript_failure.update(status='unavailable' if code in ('NOT_FOUND','EMPTY') else 'retryable',code=code,reason=reason)
                raise ValueError(reason) from None
    try:
        evidence.enqueue(db,pid,vid,allow_irrelevant=True)
        evidence.run_next(db,reader=read,transcriber=transcript,external=True,video_id=vid,profile_id=pid,analyze_material=False)
        fresh=fields(db,vid)
        reported=(result or {}).get('field_results') or {}
        for key in FIELDS:
            value=dict(reported.get(key) or prior[key])
            if key=='transcript' and transcript_failure:value=transcript_failure.copy()
            if fresh[key]['status'] in SATISFIED:
                value.update(status=fresh[key]['status'],available=True)
            elif key in needed and key not in reported and key!='transcript':
                value={'status':'retryable','reason':'接口未取得这一项，等待重试。'}
            if key in needed:value['checked_at']=workbench.stamp()
            fresh[key]=value
        fatal=(result or {}).get('global_error') or next((v for v in fresh.values() if v['status']=='blocked' and v.get('code') in BLOCKED),None)
        missing=[v for v in fresh.values() if v['status'] not in SATISFIED]
        state='blocked' if fatal else 'complete' if not missing else 'partial' if any(v['status'] in ('retryable','missing') for v in missing) else 'unavailable'
        error='；'.join(dict.fromkeys(FIELDS[k]+'：'+v.get('reason','尚未取得') for k,v in fresh.items() if v['status'] not in SATISFIED))[:1200]
        attempts=job['attempts']+1
        retry=now+min(86400,600*(6**min(attempts-1,3)))
        db.execute('update collection_jobs set status=?,next_attempt=?,updated_at=?,error=?,fields=? where video_id=?',
                   (state,retry,workbench.stamp(),error,workbench.encode(fresh),vid))
        if fatal:
            # Stop the rest of the queue on auth/balance failures; no repeated billable retries.
            db.execute("update collection_jobs set status='blocked',error=? where status in ('queued','partial')",(fatal.get('reason','接口受限，请检查连接或余额。'),))
        # Share comments without another upstream request. Preserve existing per-profile reports.
        saved=evidence.get(db,pid,vid)
        if saved and saved['comments_status'] in ('sample','empty'):
            for other in profiles[1:]:
                db.execute('''insert into reference_evidence(profile_id,video_id,status,requested_at,updated_at,comments,comments_status,comments_at)
                  values(?,?,'materials',?,?,?,?,?) on conflict(profile_id,video_id) do update set
                  comments=excluded.comments,comments_status=excluded.comments_status,comments_at=excluded.comments_at''',
                  (other,vid,now,workbench.stamp(),workbench.encode(saved['comments']),saved['comments_status'],saved['comments_at']))
        db.commit()
        return f'资料补齐 {vid}：'+('五项资料已齐全。' if state=='complete' else error or '接口受限。')
    except Exception:
        db.execute("update collection_jobs set status='partial',next_attempt=?,error='本次补齐中断，已有资料已保留。',updated_at=? where video_id=?",(now+600,workbench.stamp(),vid));db.commit()
        return '资料补齐中断，已有资料已保留，稍后重试。'
