"""Isolated official Whisper fallback using already cached weights only."""
import json
from pathlib import Path
import sys


def transcribe(media,language='zh'):
    import whisper
    root=Path.home()/'Library/Application Support/AzuVideoBreakdown/models'
    model=root/'base.pt'
    if not model.is_file():raise ValueError('Whisper 模型未安装，未自动下载。')
    target=Path(media)
    if not target.is_file():raise ValueError('音视频文件不存在。')
    loaded=whisper.load_model(str(model),device='cpu')
    result=loaded.transcribe(str(target),language=language,fp16=False,verbose=None)
    segments=[{'start':s['start'],'end':s['end'],'text':s['text'].strip()} for s in result.get('segments',[]) if s.get('text','').strip()]
    return {'ok':True,'text':result.get('text','').strip(),'segments':segments,
            'duration':max((s['end'] for s in segments),default=0)}


if __name__=='__main__':
    try:print(json.dumps(transcribe(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else 'zh'),ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({'ok':False,'error':type(exc).__name__}));sys.exit(1)
