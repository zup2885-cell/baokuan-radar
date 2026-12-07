"""Entrypoint for the user's local daily creator check."""
import sys
sys.dont_write_bytecode=True
import monitor

if __name__=='__main__':
    try:print(monitor.run_scheduled())
    except Exception:
        print('博主自动检查未完成，原有资料未改动；请打开软件查看。',file=sys.stderr)
        raise SystemExit(1)
