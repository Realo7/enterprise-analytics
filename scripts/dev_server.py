"""Keep one Windows listener at a time without passing sockets between processes."""
import os
import sys
import threading
import uvicorn
from app.dev_reload import revisions


def serve(port):
    os.environ['ANALYTICS_DEV_RELOAD']='1'
    initial=revisions()['backend']
    server=uvicorn.Server(uvicorn.Config('app.main:app',host='127.0.0.1',port=port,access_log=False))
    changed=threading.Event()
    def watch():
        while not server.should_exit:
            try:
                current=revisions()['backend']
                if current!=initial and not changed.wait(.5) and current==revisions()['backend']:
                    changed.set()
                    server.should_exit=True
                    return
            except OSError:
                pass
            changed.wait(1)
    threading.Thread(target=watch,daemon=True).start()
    server.run()
    return 75 if changed.is_set() else 0


if __name__=='__main__':
    raise SystemExit(serve(int(sys.argv[1])))
