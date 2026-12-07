"""Send a saved topic to the local storyboard app as a new editable draft."""
import json
import os
import re
import urllib.error
import urllib.request

import workbench

_port=int(os.environ.get('BAOKUAN_STORYBOARD_PORT','43218'))
if not 1<=_port<=65535:raise ValueError('分镜台端口不正确')
BASE='http://127.0.0.1:'+str(_port)


def init_schema(db):
    db.execute('''create table if not exists storyboard_exports(
      profile_id text not null,topic_id text not null,status text not null,
      project_id text not null default '',created_at text not null,
      primary key(profile_id,topic_id))''')
    db.commit()


def _read(base,path):
    with urllib.request.urlopen(base+path,timeout=3) as response:
        return json.load(response)


def export_topic(db,pid,ident,base=BASE):
    topic=workbench.get_topic(db,ident)
    if topic['profile_id']!=pid:raise ValueError('找不到这个选题')
    try:
        health=_read(base,'/api/health')
        if health.get('app')!='agent-storyboard' or health.get('ok') is not True:
            raise ValueError('请先打开分镜台，再导入选题。')
    except (OSError,ValueError,urllib.error.URLError):
        raise ValueError('请先打开分镜台，再导入选题。') from None
    existing=db.execute('select * from storyboard_exports where profile_id=? and topic_id=?',(pid,ident)).fetchone()
    if existing:
        if existing['status']=='done' and re.fullmatch(r'[A-Za-z0-9_-]+',existing['project_id']):
            try:_read(base,'/api/projects/'+existing['project_id'])
            except (OSError,ValueError,urllib.error.URLError):
                raise ValueError('原分镜草稿无法读取，请先在分镜台检查。') from None
            return {'id':existing['project_id'],'created':False}
        raise ValueError('上次导入结果尚未确认，请先打开分镜台查看，避免重复创建。')
    document=topic['document'];outline=document.get('outline') or []
    shots=[]
    if document.get('opening'):
        shots.append({'rollType':'A-ROLL','mediaType':'video','dialogue':document['opening'],
                      'visualPrompt':'开场画面待完善','notes':'来自选题开场建议，时长和拍法需自己核对。'})
    for part in outline:
        shots.append({'rollType':'B-ROLL','mediaType':'video','visualPrompt':part,
                      'notes':'来自选题提纲，口播、时长和具体拍法待完善。'})
    if not shots:
        shots=[{'rollType':'B-ROLL','mediaType':'video','visualPrompt':document.get('angle') or '拍摄画面待完善',
                'notes':'由选题创建的空白分镜草稿，口播和拍法待完善。'}]
    refs=[{'id':r['id'],'title':r['desc'] or '参考视频','url':r['url'] or ''} for r in topic['sources']]
    payload={'title':document['title'],'aspectRatio':'9:16','scriptDraft':document.get('opening') or '',
             'references':refs,'shots':shots}
    try:
        db.execute('insert into storyboard_exports values(?,?,?, ?,?)',(pid,ident,'creating','',workbench.stamp()));db.commit()
    except Exception:
        db.rollback();raise ValueError('这条选题正在导入，请先查看分镜台。') from None
    req=urllib.request.Request(base+'/api/projects',data=json.dumps(payload,ensure_ascii=False).encode(),
                               headers={'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.urlopen(req,timeout=15) as response:project=json.load(response)
        project_id=project.get('id')
        if not isinstance(project_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]+',project_id):
            raise ValueError()
        check=_read(base,'/api/projects/'+project_id)
        if check.get('id')!=project_id:raise ValueError()
        db.execute("update storyboard_exports set status='done',project_id=? where profile_id=? and topic_id=?",(project_id,pid,ident));db.commit()
        return {'id':project_id,'created':True}
    except (OSError,ValueError,TypeError,urllib.error.URLError,json.JSONDecodeError):
        db.execute("update storyboard_exports set status='unknown' where profile_id=? and topic_id=?",(pid,ident));db.commit()
        raise ValueError('分镜台没有确认结果，请先打开分镜台检查，避免重复创建。') from None
