"""Bounded MediaCrawler adapter; no imported browser cookies or persistent login."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
from urllib.parse import urlsplit

ROOT = Path.home() / 'Library/Application Support/AzuVideoBreakdown'
SOURCE = ROOT / 'sources/MediaCrawler'
PYTHON = SOURCE / '.venv/bin/python'
MEDIA = {'.mp4', '.mov', '.mkv', '.webm', '.m4a', '.mp3', '.wav', '.flac', '.aiff', '.aif'}


def run(argv, timeout=90, cwd=None):
    with subprocess.Popen([str(v) for v in argv], cwd=cwd, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, start_new_session=True) as process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.communicate(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
            raise RuntimeError('本次运行超时，已停止该进程及其子进程。')
        if process.returncode:
            raise RuntimeError(stderr[-1800:] or stdout[-1800:] or '工具未成功结束')
        return stdout


def health():
    result = {'source_exists': (SOURCE / 'main.py').is_file(), 'python_exists': PYTHON.is_file(),
              'browser_binary_exists': False}
    if result['python_exists']:
        code = '''import importlib.util,json
from pathlib import Path
modules=['playwright','httpx','typer','execjs','tenacity','pandas','cv2','xhshow']
missing=[n for n in modules if importlib.util.find_spec(n) is None]
browser=False
if 'playwright' not in missing:
 from playwright.sync_api import sync_playwright
 with sync_playwright() as p: browser=Path(p.chromium.executable_path).is_file()
print(json.dumps({'missing_modules':missing,'browser_binary_exists':browser}))'''
        try:
            result.update(json.loads(run([PYTHON, '-c', code], timeout=30)))
        except Exception as exc:
            result['error'] = str(exc)[:300]
    result['ready'] = bool(result['source_exists'] and result['python_exists'] and
                           result['browser_binary_exists'] and not result.get('missing_modules') and not result.get('error'))
    return result


def selected_ids(args):
    ids = list(dict.fromkeys(args.video_ids or []))
    if not ids and args.url:
        parsed = urlsplit(args.url)
        if parsed.hostname in ('www.douyin.com', 'douyin.com'):
            match = re.fullmatch(r'/video/(\d{15,25})/?', parsed.path)
            if match:
                ids = [match.group(1)]
    if not 1 <= len(ids) <= 5 or any(not re.fullmatch(r'\d{15,25}', value) for value in ids):
        raise ValueError('每次需要 1–5 个明确的抖音作品 ID，主页不能替代单条作品。')
    return ids


def command(ids, destination):
    bootstrap = '''import config,runpy
config.ENABLE_CDP_MODE=False
config.SAVE_LOGIN_STATE=False
config.MAX_CONCURRENCY_NUM=1
config.ENABLE_IP_PROXY=False
config.ENABLE_GET_WORDCLOUD=False
config.DISABLE_SSL_VERIFY=False
from media_platform.douyin.login import DouYinLogin
async def wait_for_person(self, move_step=10, slider_level='easy'):
    # Verification is performed by the person in the visible browser.
    # Never invoke the upstream automatic slider solver.
    await self.context_page.wait_for_selector('#captcha-verify-image',state='hidden',timeout=600000)
DouYinLogin.check_page_display_slider=wait_for_person
runpy.run_path('main.py',run_name='__main__')'''
    return [PYTHON, '-c', bootstrap, '--platform', 'dy', '--lt', 'qrcode', '--type', 'detail',
            '--specified_id', ','.join(ids), '--headless', 'false', '--save_data_option', 'json',
            '--save_data_path', destination, '--get_comment', 'true',
            '--max_comments_count_singlenotes', '10', '--get_sub_comment', 'false',
            '--crawler_max_notes_count', str(len(ids)), '--get_media', 'true']


def collect(args, out):
    if args.crawler_purpose != 'noncommercial-learning':
        return {'status': 'purpose_required', 'reason': '先确定是否为非商业学习，不能擅自声明用户用途。'}, []
    ids = selected_ids(args)
    runtime = health()
    if not runtime['ready']:
        return {'status': 'runtime_not_ready', 'runtime': runtime}, []
    destination = out / 'crawler'
    destination.mkdir(parents=True, exist_ok=True)
    error = None
    try:
        # Upstream allows ten minutes for a person to confirm login. Keep that
        # window open, with a bounded margin for the one selected work.
        run(command(ids, destination), cwd=SOURCE, timeout=900)
    except Exception as exc:
        error = str(exc)[:800]
    records, files = [], []
    for file in destination.rglob('*.json'):
        try:
            raw = json.loads(file.read_text())
            entries = raw if isinstance(raw, list) else [raw]
            records.extend(item for item in entries if isinstance(item, dict))
            files.append(str(file.relative_to(out)))
        except (ValueError, OSError):
            continue
    media = [file for file in sorted(destination.rglob('*')) if file.is_file() and
             file.suffix.lower() in MEDIA and file.stat().st_size > 0 and
             any(ident in file.relative_to(destination).parts for ident in ids)]
    returned = {str(item.get('aweme_id', item.get('id', ''))) for item in records}
    obtained = [ident for ident in ids if ident in returned]
    result = {'status': 'obtained' if len(obtained) == len(ids) and not error else
              'partial' if obtained or media else 'failed', 'requested_ids': ids,
              'obtained_ids': obtained, 'files': files, 'media': [str(p.relative_to(out)) for p in media],
              'media_status': 'obtained' if media else 'not_obtained',
              'scope': '每条最多10条一级评论，不抓回复；使用临时独立浏览器，不复制已有登录态。'}
    if error:
        result['reason'] = error
    elif not obtained:
        result['reason'] = '进程退出不代表采集成功，未取得对应作品数据。登录或验证需本人完成。'
    return result, media
