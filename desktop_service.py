"""Start or reuse the local service without disturbing other programs or active work."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
PORT = 8777
URL = f'http://127.0.0.1:{PORT}'
VERSION = '2.14.0'


def read_json(path):
    try:
        with urllib.request.urlopen(URL + path, timeout=2) as response:
            doc = json.load(response)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError, urllib.error.URLError):
        return None


def health():
    doc = read_json('/api/health') or {}
    if doc.get('app') != 'baokuan-radar' or doc.get('version') != VERSION:
        return False
    # A living Python process is not proof that its moved/deleted UI still loads.
    try:
        with urllib.request.urlopen(URL + '/', timeout=3) as response:
            page = response.read(1024)
            if response.status != 200 or 'text/html' not in response.headers.get('Content-Type', ''):
                return False
            if b'<!doctype html' not in page.lower():
                return False
    except (OSError, ValueError, urllib.error.URLError):
        return False
    state = read_json('/api/studio/all') or {}
    return state.get('ok') is True and isinstance(state.get('library'), list) and isinstance(state.get('accounts'), list)


def port_in_use():
    with socket.socket() as connection:
        connection.settimeout(1)
        return connection.connect_ex(('127.0.0.1', PORT)) == 0


def own_server_pid():
    """Identify exactly one same-user listener running this installation's server.py."""
    try:
        result = subprocess.run(
            ['/usr/sbin/lsof', '-nP', '-t', f'-iTCP:{PORT}', '-sTCP:LISTEN'],
            capture_output=True, text=True, timeout=3, check=False,
        )
        ids = {int(line) for line in result.stdout.splitlines() if line.strip().isdigit()}
        if len(ids) != 1:
            return None
        pid = ids.pop()
        if pid <= 1 or pid == os.getpid():
            return None
        process = subprocess.run(
            ['/bin/ps', '-p', str(pid), '-o', 'uid=', '-o', 'command='],
            capture_output=True, text=True, timeout=3, check=False,
        )
        parts = process.stdout.strip().split(None, 1)
        if len(parts) != 2 or int(parts[0]) != os.getuid():
            return None
        if not parts[1].endswith(' ' + str(ROOT / 'server.py')):
            return None
        return pid
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def stop_idle_old_service(info):
    """Replace a verified idle Radar service after a version or readiness failure."""
    version = info.get('version')
    if info.get('app') != 'baokuan-radar' or not isinstance(version, str):
        return False
    pid = own_server_pid()
    if pid is None:
        raise RuntimeError('发现旧版雷达服务，但无法确认它属于当前软件，请检查后再打开。')
    status = read_json('/api/workbench/state?profile=legacy')
    job = status.get('job') if status else None
    if not isinstance(job, dict) or 'name' not in job:
        raise RuntimeError('无法确认旧版雷达是否有任务运行，请检查后再打开。')
    if job['name']:
        raise RuntimeError('旧版雷达正在处理任务，请等任务结束后再打开。')
    if own_server_pid() != pid:
        raise RuntimeError('雷达后台状态发生变化，请重新打开。')
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as error:
        raise RuntimeError('旧版雷达后台无法退出，请检查后再打开。') from error
    for _ in range(50):
        if not port_in_use():
            return True
        time.sleep(.1)
    raise RuntimeError('旧版雷达后台退出超时，请稍后重新打开。')


def main():
    if not (ROOT / 'server.py').is_file() or not (ROOT / 'ui/studio.html').is_file():
        raise RuntimeError('热点雷达的页面文件不完整，请把完整 App 放回桌面后再打开。')
    info = read_json('/api/health') or {}
    if health():
        print(URL)
        return
    if port_in_use() and not stop_idle_old_service(info):
        raise RuntimeError('本机 8777 端口被其他程序占用，无法启动热点雷达。')
    data = Path.home() / 'Library/Application Support/BaokuanRadar'
    logs = data / 'logs'
    logs.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = dict(os.environ, BAOKUAN_PORT=str(PORT), BAOKUAN_DATA=str(data))
    # Keep the signed app bundle immutable when Python imports its modules.
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    # Desktop apps do not inherit interactive shell PATH.
    env['PATH'] = str(Path.home() / '.local/bin') + ':/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin'
    with open(logs / 'workbench-server.log', 'ab') as output:
        task = subprocess.Popen([sys.executable, str(ROOT / 'server.py')], cwd=ROOT, env=env,
                                stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                start_new_session=True)
    for _ in range(60):
        if health():
            print(URL)
            return
        if task.poll() is not None:
            raise RuntimeError('本机服务没有启动成功，请查看热点雷达的 workbench-server.log。')
        time.sleep(.2)
    raise RuntimeError('本机服务启动超时，可以重新打开热点雷达。')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
