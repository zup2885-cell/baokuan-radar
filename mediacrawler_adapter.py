"""Single-work MediaCrawler execution adapter, gated by a confirmed allowed use.

No third-party crawler code is bundled here. Never auto-open a login browser
from the timer: an authorized person must start this action in the UI.
"""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import uuid

import radar
import video_tools


def permitted(db):
    consent=radar.setting(db,'video_tools_mediacrawler_authorization') or {}
    return isinstance(consent,dict) and consent.get('kind') in ('noncommercial-learning','written-commercial') and bool(str(consent.get('reference') or '').strip())


def collect(db,pid,vid):
    import video_breakdown
    if not permitted(db):
        raise ValueError('MediaCrawler 需要先确认个人非商业学习研究用途，或提供商用书面授权。已有导出仍可导入。')
    if not video_breakdown._is_member_video(db,pid,vid) or not str(vid).isdigit():
        raise ValueError('只能读取当前拆解列表中的一条明确作品。')
    bridge_path=radar.HERE/'video_tool_skills/scripts/crawler_bridge.py'
    spec=importlib.util.spec_from_file_location('radar_mediacrawler_bridge',bridge_path)
    bridge=importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)
    if not bridge.health()['ready']:raise ValueError('MediaCrawler 的运行环境不完整，尚未开始采集。')
    destination=radar.DATA/'video-tool-runs'/uuid.uuid4().hex
    destination.mkdir(parents=True,mode=0o700)
    # The stored purpose comes from an explicit user confirmation, never inferred
    # from using a local app. No timer is permitted to invoke this interactive action.
    bridge.run(bridge.command([vid],destination),cwd=bridge.SOURCE,timeout=900)
    records=[]
    for path in destination.rglob('*.json'):
        if path.stat().st_size>8*1024*1024:continue
        try:
            value=json.loads(path.read_text());rows=value if isinstance(value,list) else [value]
            records.extend(r for r in rows if isinstance(r,dict) and str(r.get('aweme_id') or '')==vid)
        except (ValueError,OSError):continue
    works=[r for r in records if not r.get('comment_id') and not r.get('cid')]
    comments=[r for r in records if r.get('comment_id') or r.get('cid')]
    if not works:raise ValueError('采集进程已退出，但没有取得这条作品的资料；请检查本人登录或验证是否完成。')
    result=video_tools.import_crawler_export(db,pid,vid,[works[-1]]+comments[:200])
    row=db.execute('select transcript from videos where aweme_id=?',(vid,)).fetchone()
    if not (row['transcript'] or '').strip():
        media=next((p for p in destination.rglob('*') if p.is_file() and p.suffix.lower() in bridge.MEDIA and vid in p.relative_to(destination).parts and 0<p.stat().st_size<=video_breakdown.MAX_MEDIA_BYTES),None)
        if media:
            with tempfile.NamedTemporaryFile(suffix=media.suffix,dir=destination,delete=False) as f:target=Path(f.name)
            shutil.copyfile(media,target)
            video_breakdown.transcribe_media_file(db,pid,vid,target,auto_analyze=False)
    video_tools.enqueue(db,pid,vid,retry=True)
    return '已读取指定作品与评论；取得音视频时已转写，后续拆解继续排队。'
