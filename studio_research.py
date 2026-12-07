"""A durable, sequential queue for the reference account research controls."""
import radar
import workbench
import monitor
import latest
import collection
import time
import shutil
import subprocess


def state(db,pid):
    doc=radar.setting(db,'studio_research:'+pid) or dict(items=[],paused=False,status='idle',auto_summary=True)
    return dict(doc,keep_awake_supported=bool(shutil.which('caffeinate')))


def save(db,pid,doc):
    radar.put(db,'studio_research:'+pid,doc)
    return doc


def prepare(db,pid,body):
    if body.get('resume') is True:
        doc=state(db,pid)
        if not doc['items']:raise ValueError('还没有待继续的调研任务')
        doc['paused']=False;doc['status']='queued'
        return save(db,pid,doc)
    ids=body.get('creators');modes=body.get('modes') or {};days=body.get('range',60)
    if not isinstance(ids,list) or not 1<=len(ids)<=10 or any(not isinstance(x,str) for x in ids):raise ValueError('请选择 1–10 位博主')
    if type(days) is not int or days not in (0,7,30,60):raise ValueError('调研范围不正确')
    if type(body.get('auto_summary',True)) is not bool or type(body.get('keep_awake',False)) is not bool or not isinstance(modes,dict):raise ValueError('调研选项不正确')
    items=[]
    for ident in dict.fromkeys(ids):
        row=monitor.creator(db,ident,pid);mode=modes.get(ident,'深拆')
        if mode not in ('深拆','数据'):raise ValueError('拆法不正确')
        items.append(dict(id=ident,name=row['display_name'],mode=mode,status='排队中',message=''))
    return save(db,pid,dict(items=items,paused=False,status='queued',range=days,
        auto_summary=body.get('auto_summary',True),keep_awake=body.get('keep_awake',False),started_at=workbench.stamp(),comparison_id=''))


def pause(db,pid,value):
    if type(value) is not bool:raise ValueError('暂停状态不正确')
    doc=state(db,pid);doc['paused']=value
    return save(db,pid,doc)


def run(db,pid,refresh=None,collect=None,compare=None):
    task=None;doc=state(db,pid);executable=shutil.which('caffeinate')
    try:
        if doc.get('keep_awake') and executable:
            task=subprocess.Popen([executable,'-i'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            doc['awake_active']=True;save(db,pid,doc)
        return run_queue(db,pid,refresh,collect,compare)
    finally:
        if task is not None:
            task.terminate()
            try:task.wait(timeout=3)
            except subprocess.TimeoutExpired:task.kill();task.wait(timeout=3)
            doc=state(db,pid);doc['awake_active']=False;save(db,pid,doc)


def run_queue(db,pid,refresh=None,collect=None,compare=None):
    refresh=refresh or latest.refresh_creator;collect=collect or collection.run_next
    doc=state(db,pid);doc['status']='running';save(db,pid,doc)
    for item in doc['items']:
        if item['status'] in ('已读取','已拆完','等待连接','失败','超出范围'):continue
        if state(db,pid).get('paused'):
            doc['paused']=True;doc['status']='paused';save(db,pid,doc)
            return '已暂停，当前账号已处理到安全位置；点击继续可接着处理。'
        item['status']='读取中';save(db,pid,doc)
        try:
            message=refresh(db,item['id'])
            slot=db.execute('select video_id,published_epoch from latest_creator_slots where creator_id=?',(item['id'],)).fetchone()
            if not slot or not slot['video_id']:raise ValueError('还未读到这位博主的视频')
            item['video_id']=slot['video_id']
            if doc['range'] and time.time()-slot['published_epoch']>doc['range']*86400:
                item['status']='超出范围';item['message']='最新一条不在选定日期范围内；已保存的资料仍可查看。';save(db,pid,doc);continue
            if item['mode']=='深拆':
                collection.enqueue(db,slot['video_id'])
                message=collect(db,video_id=slot['video_id']) or message
                info=collection.video_status(db,slot['video_id'])
                item['status']='已拆完' if info.get('complete') else '等待连接'
            else:item['status']='已读取'
            item['message']=str(message or '')
        except Exception as error:
            item['status']='失败';item['message']=str(error)[:600]
        doc['paused']=state(db,pid).get('paused',False);save(db,pid,doc)
    ids=[i['video_id'] for i in doc['items'] if i.get('video_id') and i['status']=='已拆完']
    if doc['auto_summary'] and len(ids)>=2 and not doc['paused']:
        try:
            if compare:doc['comparison_id']=compare(db,ids)
            else:
                ident=workbench.prepare_comparison(db,dict(profile_id=pid,ids=ids,title='对标博主 · 最新作品汇总'))
                workbench.run_comparison(db,ident);doc['comparison_id']=ident
        except Exception as error:doc['summary_error']=str(error)[:600]
    doc['status']='finished';doc['finished_at']=workbench.stamp();save(db,pid,doc)
    pending=sum(i['status'] in ('等待连接','失败') for i in doc['items'])
    return f"已检查 {len(doc['items'])} 位博主"+(f'，{pending} 位需要补齐连接或重试。' if pending else '。')
