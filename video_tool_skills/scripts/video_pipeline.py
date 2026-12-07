#!/usr/bin/env python3
"""Build a provenance bundle from provisioned tools, without installing software."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
from crawler_bridge import collect, health as crawler_health, run
from urllib.parse import urlsplit, urlencode
from urllib.request import urlopen

ROOT=Path.home()/'Library/Application Support/AzuVideoBreakdown'
PYTHON=ROOT/'venv/bin/python'


def write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False))


def doctor():
    packages={}
    if PYTHON.exists():
        packages=json.loads(run([PYTHON,'-c','import importlib.metadata as m,json; print(json.dumps({n:next((d.version for d in m.distributions() if d.metadata["Name"]==n),None) for n in ["sharextract","openai-whisper"]}))']))
    return dict(python_exists=PYTHON.exists(),packages=packages,ffmpeg=shutil.which('ffmpeg'),
        mediacrawler_source=(ROOT/'sources/MediaCrawler/main.py').is_file(),
        mediacrawler_execution='restricted to noncommercial learning by upstream license',
        mediacrawler_runtime=crawler_health(),
        models=[p.name for p in (ROOT/'models').glob('*.pt')])


def bundle(args):
    if args.crawl and args.crawler_export:raise ValueError('实际采集和导入已有导出请选择一种。')
    out=Path(args.out).expanduser().resolve()
    if (out/'bundle.json').exists():
        out=out/'runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    out.mkdir(parents=True,exist_ok=True)
    stages={};data=dict(retrieved_at=datetime.now(timezone.utc).isoformat(),url=args.url,stages=stages)
    stages['mediacrawler']=dict(status='not_run',reason='本次未请求实际采集，也未提供已有导出。')
    media=[]
    if args.crawl:
        try:stages['mediacrawler'],media=collect(args,out)
        except Exception as exc:stages['mediacrawler']=dict(status='failed',reason=str(exc)[:800])
    if args.crawler_export:
        p=Path(args.crawler_export).expanduser().resolve();write(out/'crawler-export.json',json.loads(p.read_text()))
        stages['mediacrawler']=dict(status='export_imported',source=str(p),reason='归档指定导出，未启动采集器。')
    if args.radar_id:
        if not args.radar_id.isdigit():raise ValueError('抖音作品 ID 格式不正确')
        route='http://127.0.0.1:8777/api/workbench/reference?'+urlencode(dict(profile='legacy',id=args.radar_id))
        try:
            with urlopen(route,timeout=10) as r:raw=json.load(r)
            write(out/'radar-reference.json',raw);data['radar_reference']='radar-reference.json'
            stages['authorized_source']=dict(status='obtained',id=args.radar_id)
        except Exception as exc:stages['authorized_source']=dict(status='failed',reason=str(exc)[:300])
    if args.url:
        try:
            u=urlsplit(args.url)
            if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or any(ord(c)<32 for c in args.url):
                raise ValueError('需要有效的公开 HTTP/HTTPS 链接')
            raw=json.loads(run([PYTHON,'-m','sharextract',args.url,'--format','json']))
            write(out/'sharextract.json',raw)
            stages['sharextract']=dict(status='obtained',file='sharextract.json',method=raw.get('extraction_method'),warnings=raw.get('warnings',[]))
        except Exception as exc:stages['sharextract']=dict(status='failed',reason=str(exc)[:800])
    else:stages['sharextract']=dict(status='not_applicable',reason='没有公开链接，使用本地素材。')
    if args.media:
        p=Path(args.media).expanduser().resolve()
        if not p.is_file() or p.suffix.lower() not in ('.mp4','.mov','.mkv','.webm','.m4a','.mp3','.wav','.flac','.aiff','.aif'):
            raise ValueError('本地音视频不存在或格式不受支持')
        media.insert(0,p)
    results=[]
    for index,p in enumerate(dict.fromkeys(media),1):
        result=dict(source=str(p),model=args.model)
        try:
            t=out/'transcript'/f'{index}-{p.parent.name}';t.mkdir(parents=True,exist_ok=True)
            run([PYTHON,'-m','whisper',p,'--model',args.model,'--language','zh','--device','cpu','--fp16','False',
                '--output_format','all','--output_dir',t,'--model_dir',ROOT/'models'],timeout=1800)
            transcript=json.loads((t/(p.stem+'.json')).read_text())
            if not transcript.get('text','').strip() or not transcript.get('segments'):
                raise ValueError('未取得含文本和时间段的有效转写，不能视为逐字稿成功。')
            result.update(status='obtained',files=[str(x.relative_to(out)) for x in t.iterdir()])
        except Exception as exc:result.update(status='failed',reason=str(exc)[:800])
        results.append(result)
    success=sum(r['status']=='obtained' for r in results)
    if results:stages['whisper']=dict(status='obtained' if success==len(results) else 'partial' if success else 'failed',results=results)
    else:stages['whisper']=dict(status='awaiting_media',reason='没有音视频材料；检查采集结果或复用完整字幕，不把标题当逐字稿。')
    write(out/'bundle.json',data)
    print(json.dumps(dict(output=str(out/'bundle.json'),stages=stages),ensure_ascii=False,indent=2))


def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['doctor','bundle'])
    p.add_argument('--request');p.add_argument('--url');p.add_argument('--media');p.add_argument('--radar-id')
    p.add_argument('--crawler-export');p.add_argument('--out')
    p.add_argument('--crawl',action='store_true')
    p.add_argument('--crawler-purpose',choices=['noncommercial-learning'])
    p.add_argument('--video-id',dest='video_ids',action='append',default=[])
    p.add_argument('--model',choices=['tiny','base','small','medium','large','turbo'],default='base')
    args=p.parse_args()
    if args.request:
        data=json.loads(Path(args.request).read_text());allowed={'url','media','radar_id','crawler_export','out','model','crawl','crawler_purpose','video_ids'}
        if not isinstance(data,dict) or set(data)-allowed:raise ValueError('参数文件格式不正确')
        for k,v in data.items():
            if k=='crawl':
                if not isinstance(v,bool):raise ValueError('crawl 必须是布尔值')
            elif k=='video_ids':
                if not isinstance(v,list) or not all(isinstance(i,str) for i in v):raise ValueError('video_ids 必须是作品ID字符串列表')
            elif not isinstance(v,str):raise ValueError('参数必须是文字')
            setattr(args,k,v)
    if args.action=='doctor':print(json.dumps(doctor(),ensure_ascii=False,indent=2))
    else:
        if not args.out:p.error('bundle 需要 out 输出目录')
        if args.model not in ['tiny','base','small','medium','large','turbo']:raise ValueError('模型名不正确')
        if args.crawler_purpose not in (None,'noncommercial-learning'):raise ValueError('采集用途不受支持')
        bundle(args)


if __name__=='__main__':main()
