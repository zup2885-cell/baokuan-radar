"""Qovia data completion. Credentials stay in the local Keychain."""
import json
import math
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request

import dy_worker

SERVICE='com.azu.baokuan-radar.qovia'
ACCOUNTS={'douyin':'douyin-data','xingtu':'xingtu-plays'}
API='https://api.qovia.ai/v1/raw/'


def key(scope):
    if scope not in ACCOUNTS:raise ValueError('未知的接口类型')
    try:
        result=subprocess.run(['/usr/bin/security','find-generic-password','-s',SERVICE,'-a',ACCOUNTS[scope],'-w'],
                              capture_output=True,text=True,timeout=5,stdin=subprocess.DEVNULL)
        return result.stdout.strip() if result.returncode==0 else ''
    except (OSError,subprocess.TimeoutExpired):return ''


def status():return {scope:bool(key(scope)) for scope in ACCOUNTS}


def save_key(scope,value):
    if scope not in ACCOUNTS or not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9._-]{12,512}',value):
        raise ValueError('密钥格式不正确，请检查后再保存。')
    # security 交互模式从 stdin 接收，密钥不会出现在进程参数里。
    command=f'add-generic-password -U -s {SERVICE} -a {ACCOUNTS[scope]} -w {value}\n'
    try:
        process=subprocess.run(['/usr/bin/security','-i'],input=command,text=True,stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL,timeout=10)
        if process.returncode or key(scope)!=value:raise ValueError()
    except (OSError,subprocess.TimeoutExpired,ValueError):
        raise ValueError('未能保存到本机钥匙串，请检查系统权限。') from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


class QoviaError(ValueError):
    def __init__(self,code,message):
        super().__init__(message)
        self.code=code


def request(path,params,token):
    if not token:raise QoviaError('NOT_CONNECTED','尚未连接 Qovia。')
    url=API+path+'?'+urllib.parse.urlencode(params)
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+token,'Accept':'application/json'})
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=60) as response:
            body=response.read(8*1024*1024+1)
        if len(body)>8*1024*1024 or token.encode() in body:raise ValueError()
        result=json.loads(body)
        if not isinstance(result,dict) or not isinstance(result.get('data'),dict):raise ValueError()
        if (result.get('meta') or {}).get('empty'):raise QoviaError('EMPTY','接口没有这条作品的对应资料。')
        return result['data']
    except urllib.error.HTTPError as exc:
        code,message={401:('AUTH_REQUIRED','Qovia 密钥无效'),402:('BALANCE','Qovia 余额不足'),
          403:('PERMISSION','Qovia 密钥没有接口权限'),404:('NOT_FOUND','这条作品在该接口未找到'),
          429:('RATE_LIMIT','Qovia 暂时限流')}.get(exc.code,('UPSTREAM','Qovia 暂时无法读取'))
        raise QoviaError(code,message) from None
    except QoviaError:raise
    except Exception:
        raise QoviaError('UPSTREAM','Qovia 暂时无法读取') from None


def transcribe(video_id,requester=None,token=None):
    """Read a matching video's existing Xingtu caption before attempting ASR."""
    if not isinstance(video_id,str) or not re.fullmatch(r'\d{15,20}',video_id):
        raise ValueError('作品编号不正确。')
    doc=(requester or request)('xingtu/video_transcript',{'item_id':video_id},key('xingtu') if token is None else token)
    if not isinstance(doc,dict) or str(doc.get('item_id') or '')!=video_id:
        raise ValueError('字幕与作品不匹配。')
    transcript=doc.get('text')
    if not isinstance(transcript,str) or len(transcript)>60000 or len(re.sub(r'\W','',transcript))<20:
        raise ValueError('没有取得足够的字幕内容。')
    return transcript.strip(),'qovia-xingtu'


def fetch(video_id,requester=None,keys=None,needed=None):
    if not isinstance(video_id,str) or not re.fullmatch(r'\d{15,20}',video_id):
        return {'ok':False,'error':{'code':'NO_PUBLIC_DATA'}}
    supplied=keys if keys is not None else {scope:key(scope) for scope in ACCOUNTS}
    call=requester or request
    needs=set(needed) if needed is not None else {'views','finish_rate','likes','comments'}
    item={'aweme_id':video_id,'views':None,'finish_rate':None}
    warnings=[];results={};global_error=None
    def failed(keys,exc):
        nonlocal global_error
        code=getattr(exc,'code','INVALID_RESPONSE')
        reason=str(exc) if isinstance(exc,QoviaError) else '接口返回资料不完整或作品编号不匹配。'
        state='blocked' if code in ('AUTH_REQUIRED','PERMISSION','BALANCE','NOT_CONNECTED') else 'unavailable' if code in ('NOT_FOUND','EMPTY') else 'retryable'
        for field in keys:results[field]={'status':state,'code':code,'reason':reason}
        if state=='blocked':global_error={'code':code,'reason':reason}
        warnings.append(reason)
    if 'likes' in needs:
        try:
            raw=call('douyin/video_v2',{'item_id':video_id},supplied.get('douyin',''))
            parsed=dy_worker.public_item(raw)
            if not parsed or parsed['aweme_id']!=video_id:raise ValueError()
            item.update(parsed);item['views']=None;item['finish_rate']=None
            if item.get('likes') is None:raise ValueError()
            results['likes']={'status':'obtained','reason':'Qovia 作品详情'}
        except Exception as exc:failed(['likes'],exc)
    star_fields=needs & {'views','finish_rate'}
    if star_fields and not global_error:
        try:
            star=call('xingtu/video_report',{'item_id':video_id},supplied.get('xingtu',''))
            extra=star.get('extra') or {};metrics=star.get('metrics') or {}
            views=metrics.get('plays')
            if str(extra.get('source_id') or '')!=video_id:raise ValueError()
            if 'views' in star_fields and type(views) is int and 0<=views<=9007199254740991 and (views>0 or item.get('likes')==0):
                item['views']=views
            rate=metrics.get('finish_rate')
            # Qovia's single-video report uses a decimal fraction, e.g. .0882 is 8.82%.
            if 'finish_rate' in star_fields and type(rate) in (int,float) and math.isfinite(rate) and 0<=rate<=1:
                item['finish_rate']=float(rate)
            for field in star_fields:
                if item[field] is not None:results[field]={'status':'obtained','reason':'Qovia 星图'}
                else:
                    message='星图未返回'+('可信播放量' if field=='views' else '完播率')+'，原数据已保留。'
                    results[field]={'status':'unavailable','code':'EMPTY_FIELD','reason':message};warnings.append(message)
        except Exception as exc:failed(star_fields,exc)
    comments=[];received=False
    if 'comments' in needs and not global_error:
        try:
            data=call('douyin/comments',{'item_id':video_id,'count':30},supplied.get('douyin',''))
            if not isinstance(data.get('items'),list):raise ValueError()
            received=True
            for raw_comment in data['items'][:30]:
                if not isinstance(raw_comment,dict):continue
                ident=str(raw_comment.get('cid') or '');content=raw_comment.get('text')
                if not re.fullmatch(r'\d{5,30}',ident) or not isinstance(content,str) or not content.strip():continue
                count=lambda v:v if type(v) is int and v>=0 else None
                comments.append({'id':ident,'text':content.strip()[:1000],'likes':count(raw_comment.get('likes')),
                                 'replies':count(raw_comment.get('reply_count'))})
            results['comments']={'status':'obtained' if comments else 'unavailable','reason':'已取得评论样本' if comments else '接口未返回可用评论内容。'}
        except Exception as exc:failed(['comments'],exc)
    if global_error:
        for field in needs:
            if field not in results:results[field]={'status':'blocked',**global_error}
    return {'ok':True,'items':[item],'comments':comments,'comments_received':received,
            'source':'Qovia','warnings':warnings,'field_results':results,'global_error':global_error}


def comment_sample(video_id,requester=None,token=None,pages=2):
    """A bounded sample, never an assertion about the whole comment section."""
    if not isinstance(video_id,str) or not re.fullmatch(r'\d{15,20}',video_id):raise ValueError('作品编号不正确。')
    if type(pages) is not int or not 1<=pages<=4:raise ValueError('评论页数不正确。')
    call=requester or request; credential=key('douyin') if token is None else token
    comments=[];seen=set();cursor=0;received=False;warning='';error=None;actual_pages=0
    for _ in range(pages):
        try:
            data=call('douyin/comments',{'item_id':video_id,'count':50,'cursor':cursor},credential)
            if not isinstance(data,dict) or not isinstance(data.get('items'),list):raise ValueError()
            actual_pages+=1;received=True
            for item in data['items'][:50]:
                if not isinstance(item,dict):continue
                cid=str(item.get('cid') or '');content=item.get('text')
                if item.get('aweme_id') and str(item['aweme_id'])!=video_id:raise ValueError()
                if not re.fullmatch(r'\d{5,30}',cid) or cid in seen or not isinstance(content,str) or not content.strip():continue
                count=lambda value:value if type(value) is int and 0<=value<=9007199254740991 else None
                seen.add(cid);comments.append({'id':cid,'text':content.strip()[:1000],
                    'likes':count(item.get('likes')),'replies':count(item.get('reply_count'))})
            next_cursor=data.get('cursor')
            if data.get('has_more') is not True:break
            if type(next_cursor) is not int or next_cursor<=cursor:break
            cursor=next_cursor
        except Exception as exc:
            code=getattr(exc,'code','INVALID_RESPONSE')
            warning=str(exc) if isinstance(exc,QoviaError) else '评论返回格式不正确，已保留已读到的样本。'
            if code in ('AUTH_REQUIRED','PERMISSION','BALANCE','NOT_CONNECTED'):error={'code':code,'reason':warning}
            break
    field={'status':'obtained' if comments else 'unavailable','reason':f'已读取 {len(comments)} 条去重评论样本' if comments else warning or '本次未返回评论内容。'}
    if not received:field.update(status='blocked' if error else 'retryable',code=(error or {}).get('code','UPSTREAM'))
    return {'comments':comments,'received':received,'field_result':field,'warning':warning,'global_error':error,'pages':actual_pages,'cursor':cursor}
