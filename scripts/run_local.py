"""User-launched local preview. Checks health before opening the browser."""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from scripts.init_demo import main as init_demo

ROOT = Path(__file__).resolve().parents[1]
URL = 'http://127.0.0.1:8000'


def healthy():
    try:
        with urllib.request.urlopen(URL + '/api/v1/health', timeout=1) as response:
            result = json.load(response)
            return result.get('mode') == 'local-development' and result.get('version') == '0.1.0'
    except (OSError, ValueError, urllib.error.URLError):
        return False


def main():
    os.chdir(ROOT)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    init_demo()
    process = None
    if not healthy():
        print('正在启动本地服务，请稍候……', flush=True)
        # Child inherits this console; keeping the window open keeps service logs visible.
        process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app',
                                    '--host', '127.0.0.1', '--port', '8000'], cwd=ROOT)
        for _ in range(30):
            if process.poll() is not None:
                print('服务启动失败，请查看上方错误。')
                return 1
            if healthy():
                break
            time.sleep(1)
        else:
            process.terminate()
            process.wait(timeout=5)
            print('30秒内未收到服务响应，请检查8000端口与防火墙。')
            return 1
    print(f'\n访问地址：{URL}')
    accounts = ROOT / '.local/demo-accounts.json'
    if accounts.is_file():
        for user in json.loads(accounts.read_text('utf-8')):
            if user['username'] in ('owner-a', 'employee-a'):
                print(f"测试账户：{user['username']}  密码：{user['password']}")
    print('样例文件：' + str(ROOT / 'samples/sales.csv'))
    print('请保留服务窗口；按Ctrl+C停止本次启动的服务。', flush=True)
    webbrowser.open(URL)
    if process:
        try:
            process.wait()
        except KeyboardInterrupt:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
