"""One independently scheduled collector per explicitly configured platform."""
import os
import signal
import subprocess
import sys
import time
from app.lol import PLATFORMS

def main():
    names=list(dict.fromkeys(s.strip().lower() for s in (os.getenv("COLLECTOR_PLATFORMS") or os.getenv("COLLECTOR_PLATFORM","ru")).split(",") if s.strip()))
    if not names or any(p not in PLATFORMS for p in names):raise SystemExit("Invalid COLLECTOR_PLATFORMS")
    children=[]
    def stop(*_):
        for child in children:
            if child.poll() is None:child.terminate()
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    try:
        children=[subprocess.Popen([sys.executable,"-m","app.collector"],env={**os.environ,"COLLECTOR_PLATFORM":name}) for name in names]
        while all(child.poll() is None for child in children):time.sleep(1)
        code=next((c.returncode for c in children if c.poll() is not None),0)
    finally:
        stop()
        for child in children:
            try:child.wait(timeout=10)
            except subprocess.TimeoutExpired:child.kill();child.wait()
    return code

if __name__=="__main__":sys.exit(main())
