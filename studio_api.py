"""Reference layout backed by Radar's real evidence and durable local records.

No demo fixtures, remote requests or model calls happen during page reads.
Collection and analysis continue to use the existing, guarded workbench actions.
"""
from datetime import date, timedelta
import hashlib
import json
import re
import uuid
import time
import unicodedata
from urllib.parse import unquote

import radar
import workbench
import monitor
import evidence
import latest
import today_recommendations
import own_account
import creator_feed
import track_hot
import video_breakdown

COLORS = ['#F3A2B6', '#F5C66E', '#B7A3F0', '#8ED7B4']


def init_schema(db):
    own_account.init_schema(db)
    creator_feed.init_schema(db)
    track_hot.init_schema(db)
    video_breakdown.init_schema(db)
    db.executescript('''
      create table if not exists studio_notes(
        id text primary key,profile_id text not null,day text not null,text text not null,
        color text not null,remind integer not null,done integer not null default 0,
        publish_time text not null default '',created_at text not null,updated_at text not null);
      create table if not exists studio_done(
        id text primary key,profile_id text not null,title text not null,source_id text not null,
        created_at text not null,unique(profile_id,title));
      create table if not exists studio_topic_sources(
        profile_id text not null,source_id text not null,topic_id text not null,
        primary key(profile_id,source_id));
      create table if not exists studio_account_snapshots(
        profile_id text not null,day text not null,fans integer not null,
        source text not null,updated_at text not null,primary key(profile_id,day));
    ''')
    db.commit()


def current(db):
    pid = radar.setting(db, 'studio_current_profile') or 'legacy'
    workbench.profile(db, pid)
    return pid


def prefs(db, pid):
    return radar.setting(db, 'studio_preferences:' + pid) or {}


def put_prefs(db, pid, **values):
    radar.put(db, 'studio_preferences:' + pid, dict(prefs(db, pid), **values))


def checked_day(value):
    try:
        result = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError('请选择有效日期') from None
    if not 2000 <= result.year <= 2100:
        raise ValueError('日期超出可用范围')
    return result.isoformat()


def saved_topics(db, pid):
    return [workbench.get_topic(db, row[0]) for row in db.execute(
        "select id from production_topics where profile_id=? and stage!='parked' order by updated_at desc", (pid,))]


def video(db, pid, vid):
    ref = workbench.get_ref(db, vid, pid)
    ev = evidence.get(db, pid, vid) or {}
    report = ev.get('report') or {}
    comments = ev.get('comments') or []
    car = ref.get('car_comments') or {}
    groups = car.get('topics', []) if car.get('status') == 'done' else []
    original=(ref.get('transcript') or '')+'\n'+'\n'.join(c.get('text','') for c in comments)
    idea_checks=[]
    for idea in report.get('topics',[]):
        claims=re.findall(r'\d+(?:\.\d+)?\s*(?:次|%|公里|英寸)',idea.get('title','')+' '+idea.get('opening',''))
        idea_checks.append([claim for claim in claims if claim.replace(' ','') not in original.replace(' ','')])
    return dict(ref, title=ref['desc'], summary=ref['desc'], pub=ref['published_at'],
                date=ref['published_at'][:10] if ref['published_at'] else '', dur=ref['duration'],
                play=ref['views'], like=ref['likes'], cmt=ref['comments'], fav=ref['favorites'],
                category=(prefs(db,pid).get('video_categories') or {}).get(vid,''),idea_checks=idea_checks,
                mult=(ref.get('benchmark') or {}).get('ratio'), evidence=ev, report=report,
                comments=comments, sample_count=len(comments),
                comment_insights=today_recommendations.comment_insights(dict(comments=comments,car_comments=car,evidence=ev,cmt=ref['comments'])),
                hook=(report.get('structure') or [{}])[0].get('quote', ''),
                hookType='开头原话' if report.get('structure') else '待拆解',
                hook_reason=report.get('summary', ''),
                segments=[dict(time='', name=part['part'], text=part['quote'], color=COLORS[i % 4])
                          for i, part in enumerate(report.get('structure', []))],
                transcript=[dict(time='', text=text) for text in (ref.get('transcript') or '').splitlines() if text.strip()],
                audience=groups[0]['question'] if groups else '',
                extensions=[dict(title=group['question'], source=f"评论区 · {group['comment_count']} 条提到",
                                 selected=False, index=i, opening=group.get('opening', ''),
                                 angle=group.get('shoot', '')) for i, group in enumerate(groups)])


def library(db, pid):
    if latest.enabled(db):
        ids = creator_feed.tracked_video_ids(db, pid)
    else:
        ids = [r[0] for r in db.execute(
            "select r.video_id from research_refs r join videos v on v.aweme_id=r.video_id where r.profile_id=? and v.platform='douyin' order by r.added_at desc",
            (pid,),
        )]
    return [video(db, pid, ident) for ident in dict.fromkeys(ids)]


def reference(v):
    return dict(id=v['id'], title=v['title'], author=v['author'], url=v['url'],
                like=v['like'], play=v['play'], pub=v['pub'], ratio=v['mult'])


def recommendations(db, pid, videos):
    by = {v['id']: v for v in videos}
    links = {r['source_id']: r['topic_id'] for r in db.execute(
        'select source_id,topic_id from studio_topic_sources where profile_id=?', (pid,))}
    topics = []
    for raw in latest.recommendations(db, pid, limit=100, include_single=True):
        v = by.get(raw['video_id'])
        if not v:
            continue
        ident = 'comment:' + v['id'] + ':' + str(raw['topic_index'])
        saved = links.get(ident)
        if not saved:
            prior = db.execute('''select topic_id from car_comment_topic_links where profile_id=? and video_id=?
                and source_hash=? and topic_index=?''', (pid, v['id'], raw['version'], raw['topic_index'])).fetchone()
            saved = prior[0] if prior else None
        if saved and not db.execute("select 1 from production_topics where id=? and profile_id=? and stage!='parked'",(saved,pid)).fetchone():saved=None
        topics.append(dict(id=ident, title=raw['question'], one=raw['question'], source='评论选题',
            author=raw['creator'], date=v['date'], url=v['url'], like=v['like'], play=v['play'],
            videos=[reference(v)], opening=raw['opening'], angle=raw['shoot'],
            why=f"数据：{raw['comment_count']} 条评论提到，评论获赞合计 {raw['likes']}。\n来源：{raw['creator']}《{v['title']}》\n拍法：{raw['shoot']}",
            video_id=v['id'], topic_index=raw['topic_index'], quotes=raw['quotes'],
            comment_count=raw['comment_count'], sample_count=v['sample_count'], fav=bool(saved), saved_id=saved))
    # Existing transcript-backed suggestions are another real recommendation source.
    for v in videos:
        epoch=latest.parse_epoch(v.get('published_at'))
        if not v.get('transcript') or not v.get('report') or (v.get('relevance') or {}).get('status')!='related' or epoch is None or time.time()-epoch>30*86400:
            continue
        for i, idea in enumerate(v['report'].get('topics', [])):
            if v['idea_checks'][i]:continue
            ident='evidence:'+v['id']+':'+str(i)
            saved=links.get(ident)
            if saved and not db.execute("select 1 from production_topics where id=? and profile_id=? and stage!='parked'",(saved,pid)).fetchone():saved=None
            topics.append(dict(id=ident,title=idea['title'],one=idea['title'],source='拆解延伸',
                author=v['author'],date=v['date'],url=v['url'],videos=[reference(v)],video_id=v['id'],
                evidence_index=i,opening=idea['opening'],angle=idea['angle'],outline=idea['outline'],
                why='数据：依据已保存的逐字稿与拆解。\n来源：'+v['author']+'《'+v['title']+'》\n拍法：'+idea['angle'],
                comment_count=0,sample_count=v['sample_count'],quotes=[],fav=bool(saved),saved_id=saved))
    return topics


def topic_card(topic, videos, persona=None):
    import viral_prob
    doc = topic['document']
    refs = [reference(v) for v in videos if v['id'] in topic['source_ids']]
    prob = doc.get('viral_prob')
    formula = doc.get('viral_formula', '')
    if not isinstance(prob, int) or not 1 <= prob <= 100:
        ref_likes = refs[0]['like'] if refs and refs[0].get('like') is not None else 0
        base = 74 if ref_likes >= 5000 else 66
        sc = viral_prob.score_topic_suggestion(
            f"{doc.get('title', '')} {doc.get('angle', '')}",
            base_prob=base,
            persona=persona,
            source_label='选题库',
        )
        prob = sc['viral_prob']
        formula = sc['viral_formula']
    return dict(id=topic['id'], title=doc['title'], one=doc['title'], source='我的选题',
                angle=doc.get('angle', ''), opening=doc.get('opening', ''), why=doc.get('reason', ''),
                note=doc['note'] if 'note' in doc else (topic.get('creator_notes') or topic.get('result_notes', '')),
                viral_prob=prob, viral_level='high' if prob >= 75 else ('mid' if prob >= 55 else 'low'),
                viral_formula=formula,
                videos=refs, url=refs[0]['url'] if refs else '', fav=True, saved_id=topic['id'],
                date=topic['created_at'][:10], source_ids=topic['source_ids'], stage=topic['stage'],
                published_url=topic.get('published_url', ''), result_notes=topic.get('result_notes', ''),
                document=doc)


def accounts(db, pid):
    rows = monitor.creators(db, pid)
    counts = creator_feed.creator_video_counts(db, pid)
    result = []
    for row in rows:
        slot = db.execute('select video_id,checked_at,error from latest_creator_slots where creator_id=?', (row['id'],)).fetchone()
        vid = slot['video_id'] if slot else None
        ev = evidence.get(db, pid, vid) if vid else None
        extra=(prefs(db,pid).get('accounts') or {}).get(row['id'],{})
        result.append(dict(dict(row, **extra), name=row['display_name'] or '待识别博主',
            status='已启用' if row['enabled'] else (extra.get('status') if extra.get('status') in ('待确认','已拒绝','已暂停') else '已暂停'),
            works=max(row['video_count'], counts.get(row['id'], 0)),
            avatar='/api/workbench/creator-avatar?profile=' + pid + '&id=' + row['id'] if row['avatar_at'] else '',
            video_id=vid, has_report=bool(ev and ev['report']),
            last=(slot['checked_at'] if slot else '') or '',
            error=(slot['error'] if slot else '') or row['last_error']))
    return result


def hot_items(db, pid, day):
    profile = workbench.profile(db, pid)
    # Only use the real saved Douyin list; never fill an empty list with demo news or creator comments.
    rows = radar.hot_items(db, day, radar.hot_context(db), 'douyin')
    result=[dict(id='hot:' + day + ':' + str(r['rank']), title=r['word'], one=r['word'],
        source='抖音', platform='抖音', heat=r['hot_value'], track=r.get('track') or '未分类',
        related=r.get('related') is True, how=r.get('related_reason') or r.get('reason') or '',
        discovered_at='', date=day,
        url='https://www.douyin.com/search/' + __import__('urllib.parse', fromlist=['quote']).quote(r['word']),
        fav=False, _kind='hot') for r in rows]
    return result


def home(db, pid):
    vs = library(db, pid)
    persona = workbench.persona(db, pid)
    favs = []
    for t in saved_topics(db, pid):
        card = topic_card(t, vs, persona=persona)
        favs.append(dict(id=t['id'], source_id=t['id'], kind='topic', title=t['document']['title'],
                         days=max(0, (date.fromisoformat(radar.today()) - date.fromisoformat(t['created_at'][:10])).days),
                         used=t['stage'] in ('ready', 'producing', 'published', 'reviewed'), snapshot=card))
    notes = [dict(r) for r in db.execute('select * from studio_notes where profile_id=? order by day,created_at', (pid,))]
    day=date.fromisoformat(radar.today()); start=day-timedelta(days=day.weekday())
    published=db.execute("select count(*) from production_topics where profile_id=? and stage='published' and substr(updated_at,1,10)>=?",(pid,start.isoformat())).fetchone()[0]
    return dict(ok=True, today=radar.today(), weekly_goal=prefs(db, pid).get('weekly_goal', 3),
                weekly_published=published, notes=notes, favs=favs)


def own_metrics(db,pid):
    connected = own_account.metrics(db,pid)
    if connected and connected['ok']:
        return connected
    day=date.fromisoformat(radar.today())
    rows={r['day']:dict(r) for r in db.execute('select * from studio_account_snapshots where profile_id=? order by day',(pid,))}
    latest_row=next(reversed(rows.values()),None) if rows else None
    current=rows.get(day.isoformat()); yesterday=rows.get((day-timedelta(days=1)).isoformat()); week=rows.get((day-timedelta(days=7)).isoformat())
    if connected and not latest_row:
        return connected
    return dict(connected or {}, fans=latest_row['fans'] if latest_row else None,
        today=current['fans']-yesterday['fans'] if current and yesterday else None,
        week=current['fans']-week['fans'] if current and week else None,
        today_ready=bool(current and yesterday and week),ok=bool(latest_row),
        fetched_at=latest_row['updated_at'] if latest_row else '',source=latest_row['source'] if latest_row else '',
        reason='粉丝统计待接入，可先记录每日粉丝数。' if not rows else '按手动记录的每日快照计算，缺少对应日期时不计算增长。')


def identity(db, pid):
    p = workbench.persona(db, pid)
    result = {label: p.get(key, '') for label, key in workbench.PERSONA_FIELDS.items()}
    pillars = p.get('pillars', [])
    return dict(result, id=pid, IP名称=p.get('name', ''), 一句话定位=p.get('field', ''),
                目标受众=p.get('audience', ''), 视频形式=p.get('format', ''),
                雷达关键词='、'.join(p.get('keywords', [])), 禁区=p.get('constraints', ''),
                内容支柱='、'.join(pillars), pillars=pillars, is_auto_track=track_hot.is_auto_profile(db, pid))


def available_categories(db, pid):
    if track_hot.is_auto_profile(db, pid):
        return ['选车建议','实车试驾','用车知识','车型介绍','观点讨论','其他']
    pillars = workbench.persona(db, pid).get('pillars', [])
    saved = (prefs(db, pid).get('video_categories') or {}).values()
    return list(dict.fromkeys(x for x in [
        *pillars, '干货教程','案例拆解','观点讨论','测评对比','行业热点','故事复盘','其他', *saved
    ] if x))


def all_data(db, pid):
    videos=library(db,pid)
    creators=accounts(db,pid)
    topics=recommendations(db,pid,videos)
    saved=saved_topics(db,pid)
    vb=video_breakdown.build(db,pid,videos)
    all_videos=vb['items']
    p=workbench.profile(db,pid)
    cards=[topic_card(t,all_videos,persona=p) for t in saved]
    project_id=prefs(db,pid).get('project_id')
    project=next((t for t in saved if t['id']==project_id),None)
    return dict(ok=True,profile_id=pid,ip=dict(name=p['name'],stage=p['field']),
        persona=identity(db,pid),
        monitor=dict(own_metrics(db,pid),creator_count=len(creators),video_count=len(videos),
                     comment_count=sum(v['sample_count'] for v in videos)),
        topics=topics,pool=cards,library=videos,accounts=creators,hots=hot_items(db,pid,radar.today()),
        project=dict(project,videos=[v for v in all_videos if v['id'] in project['source_ids']]) if project else None,
        connection=radar.setting(db,'qovia_connection_state') or {},latest_only=latest.enabled(db),
        recommendation_feed=today_recommendations.build(db,pid,topics,videos),
        creator_feed=creator_feed.build(db,pid,videos,creators),
        track_hot=track_hot.build(db,pid),
        video_breakdown=vb, available_categories=available_categories(db,pid))


def read(db, route, query, job):
    pid = current(db)
    if route == '/own-account':
        return dict(ok=True, account=own_account.binding(db,pid), metrics=own_account.metrics(db,pid))
    if route == '/all':
        return all_data(db, pid)
    if route == '/recommendations':
        return dict(ok=True, **all_data(db,pid)['recommendation_feed'])
    if route == '/creator-feed':
        return dict(ok=True, **creator_feed.build(db,pid,library(db,pid),accounts(db,pid)))
    if route == '/track-hot':
        return dict(ok=True, **track_hot.build(db, pid))
    if route == '/track-hot/videos':
        return dict(ok=True, **track_hot.videos_payload(db, pid))
    if route == '/breakdown/state':
        return dict(ok=True, **video_breakdown.build(db, pid, library(db, pid)))
    if route == '/video-tools':
        import video_tools
        return dict(ok=True, **video_tools.status(db,pid))
    if route == '/home':
        return home(db, pid)
    if route == '/ips':
        return dict(ok=True, current_id=pid, ips=[identity(db, r[0]) for r in db.execute('select id from research_profiles order by created_at,id')])
    if route == '/done_topics':
        items = [dict(r, marked_topic_ids=[r['source_id']] if r['source_id'] else [], sources=['手动'])
                 for r in db.execute('select * from studio_done where profile_id=? order by created_at desc', (pid,))]
        return dict(ok=True, done_topics=items, count=len(items))
    if route == '/grab':
        err = job.get('error') or (job['result'][3:] if str(job.get('result') or '').startswith('出错：') else '')
        return dict(ok=True, running=bool(job.get('name')), name=job.get('name'), result=job.get('result'),
                    last_at=(db.execute('select max(checked_at) from latest_creator_slots').fetchone()[0] or ''), error=err)
    if route == '/accounts':
        return dict(ok=True, accounts=accounts(db, pid))
    if route == '/hot':
        day = checked_day(query.get('day', radar.today()))
        return dict(ok=True, day=day, items=hot_items(db, pid, day), tracks=radar.hot_context(db)[1])
    if route == '/jobs':
        jobs = []
        for v in library(db, pid):
            state = v.get('collection') or {}
            complete = bool(state.get('complete') and v.get('report'))
            running = state.get('status') == 'running'
            status = '完成' if complete else '读取中' if running else '等待连接' if state.get('status') in ('waiting_connection','blocked') else '等待补齐'
            jobs.append(dict(id=v['id'], video_id=v['id'], title=v['title'], progress=100 if complete else None,
                             status=status, error=state.get('error', ''), active=running))
        return dict(ok=True, jobs=jobs, job=job)
    if route == '/research':
        import studio_analytics
        import studio_research
        import weekly
        videos = library(db, pid)
        analytics = studio_analytics.build(db, pid, accounts(db, pid), videos, query.get('range', '0'))
        return dict(ok=True, videos=videos, range_days=int(query.get('range', '0')), **analytics,
            available_categories=available_categories(db, pid),
            weekly_current=weekly.summary(db, pid, 'current'),
            weekly_previous=weekly.summary(db, pid, 'previous'),
            comparisons=[workbench.comparison(db,r[0]) for r in db.execute(
                'select id from research_comparisons where profile_id=? order by created_at desc limit 20', (pid,))],
            job=job,run=studio_research.state(db,pid))
    if route == '/monitor':
        return dict(ok=True, monitor=all_data(db, pid)['monitor'])
    if route == '/account-snapshots':
        return dict(ok=True,metrics=own_metrics(db,pid),items=[dict(r) for r in db.execute('select * from studio_account_snapshots where profile_id=? order by day desc',(pid,))])
    if route == '/survey/state':
        import topic_survey
        return dict(ok=True, **topic_survey.state(db, pid))
    if route == '/survey/report':
        import topic_survey
        rep = topic_survey.get_report(db, pid, query.get('id', ''))
        if not rep:
            raise ValueError('找不到这份调研报告')
        return dict(ok=True, report=rep, plain_text=topic_survey.to_plain_report(rep))
    if route == '/lowfan/state':
        import topic_survey
        return dict(ok=True, **topic_survey.lowfan_state(db, pid))
    if route == '/comments/state':
        import topic_survey
        return dict(ok=True, **topic_survey.comments_state(db, pid, query.get('video_id', '')))
    if route == '/comments/video':
        import topic_survey
        return dict(ok=True, **topic_survey.video_comments_panel(db, pid, query.get('video_id', '')))
    raise ValueError('找不到这个功能')


def store(db, pid, title, source_id='', vid=None, index=None, document=None, regenerated=False):
    title = workbench.text(title, '选题名称', 200, True)
    prior = db.execute('select topic_id from studio_topic_sources where profile_id=? and source_id=?', (pid, source_id)).fetchone() if source_id else None
    if prior:
        topic = workbench.get_topic(db, prior[0])
        if topic['stage'] == 'parked':
            topic = workbench.save_topic(db, dict(profile_id=pid, id=topic['id'], stage='draft'))
        return topic, False
    if source_id.startswith('evidence:'):
        pieces=source_id.split(':')
        if len(pieces) == 4:
            ev_vid, ver_tag, ev_idx_raw = pieces[1], pieces[2], pieces[3]
            ev_doc = evidence.get(db, pid, ev_vid) or {}
            cur_ver = str(ev_doc.get('report_version') or '')
            if not cur_ver or cur_ver[:8] != ver_tag:
                raise ValueError('这份拆解报告已更新，请刷新后再收藏选题。')
        elif len(pieces) == 3:
            ev_vid, ev_idx_raw = pieces[1], pieces[2]
        else:
            raise ValueError('选题来源编号格式不正确')
        try:
            ev_idx = int(ev_idx_raw)
        except ValueError:
            raise ValueError('选题来源编号格式不正确') from None
        topic=evidence.save_suggestion(db,dict(profile_id=pid,id=ev_vid,index=ev_idx))
        checks = video(db,pid,ev_vid)['idea_checks']
        flags = checks[ev_idx] if 0 <= ev_idx < len(checks) else []
        if flags:
            topic=workbench.save_topic(db,dict(profile_id=pid,id=topic['id'],document=dict(topic['document'],
                risks=topic['document'].get('risks','')+'\nAI 开场草稿，未核实的数字：'+'、'.join(flags)+'。需按实际拍摄修改。')))
    elif vid and index is not None:
        topic = latest.save_topic(db, pid, vid, index)
    else:
        same = next((t for t in saved_topics(db, pid) if t['document']['title'] == title), None)
        if same:
            return same, False
        topic = workbench.save_topic(db, dict(profile_id=pid, document=document or dict(title=title), source_ids=[vid] if vid else []))
    if regenerated and document:
        updated = dict(topic['document'], opening=document['opening'], angle=document['angle'])
        topic = workbench.save_topic(db, dict(profile_id=pid,id=topic['id'],document=updated))
    if source_id:
        db.execute('insert or replace into studio_topic_sources values(?,?,?)', (pid, source_id, topic['id']))
        db.commit()
    return topic, True


def _resolve_topic_item(data, ident):
    if not isinstance(ident, str) or not ident:
        return None
    feed_topics = [t for row in (data.get('creator_feed') or {}).get('items', []) for t in row.get('topics', [])]
    vb_items = (data.get('video_breakdown') or {}).get('items', [])
    vb_ideas = [idea for row in vb_items for idea in row.get('ideas', [])]
    th = data.get('track_hot') or {}
    hot_candidates = list(th.get('events') or []) + list(th.get('videos') or [])
    rewritten = [x for x in (data.get('recommendation_feed') or {}).get('items', []) if x.get('regenerated')]
    item = next((x for x in rewritten + data['topics'] + data['hots'] + data['pool'] + feed_topics + vb_ideas + hot_candidates if x['id'] == ident), None)
    if item:
        return item
    all_videos = list(data['library']) + [v for v in vb_items if v['id'] not in {x['id'] for x in data['library']}]
    match = re.fullmatch(r'evidence:([A-Za-z0-9_-]+)(?::([A-Za-z0-9_-]+))?:(\d+)', ident)
    if match:
        v = next((v for v in all_videos if v['id'] == match[1]), None)
        ver_tag = match[2]
        index = int(match[3])
        if ver_tag:
            cur_ver = str(((v or {}).get('evidence') or {}).get('report_version') or '')
            if not cur_ver or cur_ver[:8] != ver_tag:
                return None
        ideas = (v or {}).get('report', {}).get('topics', [])
        if 0 <= index < len(ideas):
            idea = ideas[index]
            return dict(id=ident, title=idea['title'], video_id=v['id'], angle=idea['angle'], opening=idea['opening'])
    match = re.fullmatch(r'comment:([A-Za-z0-9_-]+):(\d+)', ident)
    if match:
        v = next((v for v in all_videos if v['id'] == match[1]), None)
        index = int(match[2])
        report = (v or {}).get('car_comments') or {}
        groups = report.get('topics', []) if report.get('status') == 'done' else []
        if 0 <= index < len(groups):
            g = groups[index]
            return dict(id=ident, title=g['question'], video_id=v['id'], topic_index=index,
                        angle=g.get('shoot', ''), opening=g.get('opening', ''))
    return None


def mutate(db, route, body, method='POST'):
    pid = current(db)
    if route == '/video-tools/auto':
        import video_tools
        if type(body.get('enabled')) is not bool:raise ValueError('自动处理开关必须是布尔值。')
        radar.put(db,'video_tools_auto',body['enabled'])
        if body['enabled']:video_tools.queue_all(db)
        return dict(ok=True,**video_tools.status(db,pid))
    if route == '/video-tools/import-crawler':
        import video_tools
        vid=workbench.text(body.get('video_id'),'视频编号',80,True)
        return dict(ok=True,**video_tools.import_crawler_export(db,pid,vid,body.get('records')))
    if route == '/breakdown/import-link':
        result = video_breakdown.import_links(
            db, pid, body.get('text'),
            title=body.get('title', ''),
            author=body.get('author', ''),
            source_kind=body.get('source_kind', 'manual_link'),
        )
        return {**result, 'ok': True, 'video_breakdown': video_breakdown.build(db, pid, library(db, pid))}
    if route == '/breakdown/import-track-hot':
        result = video_breakdown.import_from_track_hot(db, pid, body.get('video_id'))
        return {**result, 'ok': True, 'video_breakdown': video_breakdown.build(db, pid, library(db, pid))}
    if route == '/breakdown/transcript':
        result = video_breakdown.save_transcript(
            db, pid, body.get('video_id'), body.get('transcript'),
            title=body.get('title'), author=body.get('author'),
        )
        return {**result, 'ok': True, 'video_breakdown': video_breakdown.build(db, pid, library(db, pid))}
    if route == '/breakdown/meta':
        result = video_breakdown.update_meta(db, pid, body.get('video_id'), title=body.get('title'), author=body.get('author'))
        return {**result, 'ok': True, 'video_breakdown': video_breakdown.build(db, pid, library(db, pid))}
    if route == '/breakdown/remove':
        result = video_breakdown.remove_item(db, pid, body.get('video_id'))
        return {**result, 'ok': True, 'video_breakdown': video_breakdown.build(db, pid, library(db, pid))}
    if route == '/own-account/bind':
        return dict(ok=True, account=own_account.bind(db,pid,body))
    if route in ('/own-account/preview','/own-account/import'):
        return own_account.import_export(db,pid,body,preview=route.endswith('/preview'))
    if route == '/creator-feed/view':
        viewed = body.get('viewed', True)
        result = creator_feed.set_viewed(db, pid, body.get('video_id'), viewed)
        feed = creator_feed.build(db, pid, library(db, pid), accounts(db, pid))
        return dict(ok=True, **result, unread_videos=feed['unread_videos'],
                    creators=[dict(id=c['id'], unread_count=c['unread_count']) for c in feed['creators']])
    if route == '/creator-feed/view-all':
        result = creator_feed.mark_all_viewed(db, pid, body.get('creator_id') or '')
        feed = creator_feed.build(db, pid, library(db, pid), accounts(db, pid))
        return dict(ok=True, **result, unread_videos=feed['unread_videos'],
                    creators=[dict(id=c['id'], unread_count=c['unread_count']) for c in feed['creators']])
    if route == '/recommendations/setup':
        return dict(ok=True, setup=today_recommendations.configure(db,pid,body,library(db,pid)))
    if route == '/recommendations/refresh':
        videos=library(db,pid)
        feed=today_recommendations.build(db,pid,recommendations(db,pid,videos),videos,refresh=True)
        return dict(ok=True, **feed)
    if route == '/account-snapshots':
        day=checked_day(body.get('day')); fans=body.get('fans')
        if day>radar.today() or type(fans) is not int or not 0<=fans<=10000000000:raise ValueError('请填写今天或过去日期，以及有效的整数粉丝数')
        db.execute('insert into studio_account_snapshots values(?,?,?,?,?) on conflict(profile_id,day) do update set fans=excluded.fans,updated_at=excluded.updated_at',(pid,day,fans,'手动记录',workbench.stamp()));db.commit()
        return dict(ok=True,metrics=own_metrics(db,pid))
    if route == '/videos/category':
        vid=body.get('id');workbench.get_ref(db,vid,pid)
        category=workbench.text(body.get('category'),'作品分类',30)
        if (track_hot.is_auto_profile(db, pid) and category and category not in available_categories(db, pid)
                or any(unicodedata.category(char).startswith('C') for char in (body.get('category') or ''))):
            raise ValueError('作品分类不正确')
        values=dict(prefs(db,pid).get('video_categories') or {});values[vid]=category;put_prefs(db,pid,video_categories=values)
        return dict(ok=True)
    if route == '/topics/stage':
        topic=workbench.get_topic(db,body.get('id'))
        if topic['profile_id']!=pid:raise ValueError('找不到这个选题')
        return workbench.save_topic(db,dict(profile_id=pid,id=topic['id'],stage=body.get('stage'),**{k:body[k] for k in ('published_url','result_notes') if k in body}))
    if route == '/home':
        action = body.get('action')
        if action == 'goal':
            goal = body.get('goal')
            if type(goal) is not int or not 1 <= goal <= 30:
                raise ValueError('每周目标须为 1–30 条')
            put_prefs(db, pid, weekly_goal=goal)
        elif action in ('add', 'edit'):
            day = checked_day(body.get('day'))
            text = workbench.text(body.get('text'), '待办内容', 160, True)
            color = body.get('color', COLORS[0])
            clock = body.get('publish_time') or ''
            if color not in COLORS or (clock and not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', clock)):
                raise ValueError('备注颜色或发布时间不正确')
            if type(body.get('remind', True)) is not bool:
                raise ValueError('提醒状态不正确')
            stamp = workbench.stamp()
            if action == 'add':
                db.execute('insert into studio_notes values(?,?,?,?,?,?,0,?,?,?)',
                    (uuid.uuid4().hex, pid, day, text, color, int(body.get('remind', True)), clock, stamp, stamp))
            else:
                changed = db.execute('update studio_notes set day=?,text=?,color=?,remind=?,publish_time=?,updated_at=? where id=? and profile_id=?',
                    (day,text,color,int(body.get('remind',True)),clock,stamp,body.get('id'),pid)).rowcount
                if not changed:
                    raise ValueError('找不到这条待办')
            db.commit()
        elif action == 'delete':
            if not db.execute('delete from studio_notes where id=? and profile_id=?',
                              (body.get('id'), pid)).rowcount:
                raise ValueError('找不到这条待办')
            db.commit()
        elif action == 'toggle':
            if not db.execute('update studio_notes set done=1-done,updated_at=? where id=? and profile_id=?',
                              (workbench.stamp(),body.get('id'),pid)).rowcount:
                raise ValueError('找不到这条待办')
            db.commit()
        else:
            raise ValueError('待办操作不正确')
        return home(db, pid)
    if route == '/topics/store':
        items = body.get('items')
        if not isinstance(items, list) or not 1 <= len(items) <= 20 or any(not isinstance(x,dict) for x in items):
            raise ValueError('请选择 1–20 条选题')
        vid = body.get('video_id')
        v = video(db,pid,vid) if vid else None
        added = 0
        for item in items:
            match = next((x for x in (v['extensions'] if v else []) if x['title']==item.get('title')), None)
            _, created = store(db,pid,item.get('title'),
                source_id='comment:'+vid+':'+str(match['index']) if match else '',
                vid=vid,index=match['index'] if match else None)
            added += created
        return dict(ok=True, added_count=added)
    if route == '/topics/edit':
        topic = workbench.get_topic(db, body.get('id'))
        if topic['profile_id'] != pid:raise ValueError('找不到这个选题')
        doc_val = body.get('document')
        if 'note' in body:
            base_doc = dict(doc_val if isinstance(doc_val, dict) else (topic.get('document') or {}))
            base_doc['note'] = workbench.text(body.get('note') or '', '备注', 500)
            doc_val = base_doc
        return workbench.save_topic(db, dict(profile_id=pid, id=topic['id'], document=doc_val,**{k:body[k] for k in ('stage','published_url','result_notes') if k in body}))
    if route == '/topics/fav':
        if type(body.get('fav')) is not bool:
            raise ValueError('收藏状态不正确')
        ident = body.get('id')
        data = all_data(db,pid)
        item = _resolve_topic_item(data, ident)
        if body['fav']:
            if not item:raise ValueError('找不到这条选题')
            doc_fav = dict(title=item['title'],angle=item.get('angle',''),opening=item.get('opening',''),reason=item.get('why',''))
            if isinstance(item.get('viral_prob'), int):
                doc_fav['viral_prob'] = item['viral_prob']
            if item.get('viral_formula'):
                doc_fav['viral_formula'] = str(item['viral_formula'])[:300]
            topic, added = store(db,pid,item['title'],ident,item.get('video_id'),item.get('topic_index'),
                doc_fav,
                regenerated=item.get('regenerated',False))
            return dict(ok=True,id=topic['id'],added_count=int(added))
        tid = (item or {}).get('saved_id') or ident
        row = db.execute('select id from production_topics where id=? and profile_id=?',(tid,pid)).fetchone()
        if not row:raise ValueError('找不到已收藏的选题')
        workbench.save_topic(db,dict(profile_id=pid,id=tid,stage='parked'))
        return dict(ok=True)
    if route == '/projects':
        name = workbench.text(body.get('name'),'选题名',200,True)
        data=all_data(db,pid)
        item=_resolve_topic_item(data, body.get('ref_id'))
        if body.get('ref_id') and not item:
            raise ValueError('这条来源已不在当前资料中，请刷新后重试')
        ref_vid = body.get('ref_video_id')
        valid_vids = {v['id'] for v in data['library']} | {v['id'] for v in (data.get('video_breakdown') or {}).get('items', [])}
        if ref_vid and ref_vid not in valid_vids:
            ref_vid = None
        opening = workbench.text(body.get('opening', ''), '开场口播', 400) if body.get('opening') else ''
        angle = workbench.text(body.get('angle', ''), '切入角度', 500) if body.get('angle') else ''
        note = workbench.text(body.get('note', ''), '备注', 500) if body.get('note') else ''
        raw_vp = body.get('viral_prob')
        vp_val = int(raw_vp) if type(raw_vp) is int and 1 <= raw_vp <= 100 else (item.get('viral_prob') if isinstance((item or {}).get('viral_prob'), int) else None)
        vf_val = workbench.text(body.get('viral_formula', ''), '概率依据', 300) if body.get('viral_formula') else (item or {}).get('viral_formula', '')
        outline = [workbench.text(x, '提纲', 200) for x in (body.get('outline') or []) if str(x or '').strip()][:10] if isinstance(body.get('outline'), list) else []
        tid=(item or {}).get('saved_id')
        if tid:
            topic=workbench.get_topic(db,tid)
            doc_patch = dict(topic['document'], title=name)
            if opening: doc_patch['opening'] = opening
            if angle: doc_patch['angle'] = angle
            if outline: doc_patch['outline'] = outline
            if note: doc_patch['note'] = note
            if vp_val is not None: doc_patch['viral_prob'] = vp_val
            if vf_val: doc_patch['viral_formula'] = vf_val
            topic=workbench.save_topic(db,dict(profile_id=pid,id=tid,stage='ready',document=doc_patch))
        else:
            doc_new = dict(
                title=name,
                angle=angle or (item or {}).get('angle',''),
                opening=opening or (item or {}).get('opening',''),
                reason=(item or {}).get('why',''),
            )
            if outline: doc_new['outline'] = outline
            if note: doc_new['note'] = note
            if vp_val is not None: doc_new['viral_prob'] = vp_val
            if vf_val: doc_new['viral_formula'] = vf_val
            topic,_=store(db,pid,name,(item or {}).get('id',''),(item or {}).get('video_id') or ref_vid,(item or {}).get('topic_index'),
                doc_new, regenerated=(item or {}).get('regenerated',False))
            topic=workbench.save_topic(db,dict(profile_id=pid,id=topic['id'],stage='ready',
                document=dict(topic['document'],title=name)))
        put_prefs(db,pid,project_id=topic['id'])
        return dict(ok=True,project=topic)
    if route == '/monitor/refresh':
        return dict(ok=True, monitor=own_metrics(db, pid))
    if route == '/done_topics' or route.startswith('/topics/') and route.endswith('/mark_done'):
        ident=unquote(route.split('/')[2]) if route.startswith('/topics/') else ''
        data=all_data(db,pid)
        card=_resolve_topic_item(data, ident) or {}
        title=workbench.text(body.get('title') or card.get('title'),'选题名称',200,True)
        db.execute('insert or ignore into studio_done values(?,?,?,?,?)',(uuid.uuid4().hex,pid,title,ident,workbench.stamp()));db.commit()
        return dict(ok=True)
    if route.startswith('/done_topics/') and method=='DELETE':
        db.execute('delete from studio_done where id=? and profile_id=?',(route.rsplit('/',1)[-1],pid));db.commit()
        return dict(ok=True)
    if route == '/ips/current':
        workbench.profile(db,body.get('id'));radar.put(db,'studio_current_profile',body['id'])
        return dict(ok=True)
    if route == '/ips' or route.startswith('/ips/'):
        ident=route.rsplit('/',1)[-1] if route!='/ips' else uuid.uuid4().hex
        old=workbench.profile(db,ident) if route!='/ips' else dict(id=ident,name='',field='',audience='',format='',keywords=[],creators=[],materials=[],constraints='')
        fields={'IP名称':'name','一句话定位':'field','目标受众':'audience','视频形式':'format','禁区':'constraints',
                **workbench.PERSONA_FIELDS}
        for source,target in fields.items():
            if source in body:old[target]=body[source]
        if '雷达关键词' in body:
            keywords = body['雷达关键词']
            old['keywords'] = ([s.strip() for s in re.split(r'[、，,\n]',keywords) if s.strip()][:20]
                               if isinstance(keywords, str) else keywords)
        if not old['field']:old['field']=old['name']
        if route=='/ips':
            workbench.validate_profile(old)
            db.execute('insert into research_profiles values(?,?,?,?)',(ident,workbench.encode(old),workbench.stamp(),workbench.stamp()));db.commit()
        else:workbench.save_profile(db,old)
        return dict(ok=True,id=ident)
    if route == '/accounts':
        resolved=monitor.resolve_creator_input(db,pid,body.get('url'))
        row=monitor.add_creator(db,dict(profile_id=pid,url=resolved['url']))
        custom_name=workbench.text(body['name'],'账号名',60,True) if body.get('name') else ''
        fallback_name='' if row.get('display_name') else (resolved.get('name') or '')
        chosen=custom_name or fallback_name
        if chosen:
            db.execute('update monitored_creators set display_name=? where id=?',(chosen,row['id']));db.commit()
        return dict(ok=True,id=row['id'],url=resolved['url'])
    if route.startswith('/accounts/'):
        ident=route.rsplit('/',1)[-1]
        if method == 'DELETE':
            monitor.delete_creator(db, ident, pid)
            extra = dict(prefs(db,pid).get('accounts') or {})
            if ident in extra:
                del extra[ident]
                put_prefs(db,pid,accounts=extra)
            return dict(ok=True)
        monitor.creator(db,ident,pid)
        if 'followers' in body:
            fans = body['followers']
            if fans is not None and (type(fans) is not int or not 0 <= fans <= 9007199254740991):
                raise ValueError('粉丝数须为非负整数或留空')
        if 'signature' in body:
            if not isinstance(body['signature'], str) or len(body['signature']) > 300:
                raise ValueError('签名须为 300 字以内的文字')
        if 'enabled' in body and type(body['enabled']) is not bool:
            raise ValueError('跟踪状态不正确。')
        if 'name' in body:
            name=workbench.text(body['name'],'账号名',60,True)
        data=dict(prefs(db,pid).get('accounts') or {})
        extra=dict(data.get(ident,{}))
        for key in ('note','position','mode','status'):
            if key in body:extra[key]=workbench.text(body[key],key,500)
        if extra.get('status') not in (None,'已启用','待确认','已拒绝','已暂停'):raise ValueError('账号状态不正确')
        if extra.get('mode') not in (None,'深拆','数据'):raise ValueError('拆法不正确')
        enabled = body['status']=='已启用' if 'status' in body else body.get('enabled')
        with db:
            if enabled is not None:
                monitor.set_enabled(db,ident,pid,enabled,commit=False)
            if 'name' in body:
                db.execute('update monitored_creators set display_name=? where id=?',(name,ident))
            if 'followers' in body:
                db.execute('update monitored_creators set followers=? where id=?', (fans, ident))
            if 'signature' in body:
                db.execute('update monitored_creators set signature=? where id=?', (body['signature'].strip(), ident))
            data[ident]=extra
            put_prefs(db,pid,accounts=data)
        return dict(ok=True)
    raise ValueError('找不到这个功能')
