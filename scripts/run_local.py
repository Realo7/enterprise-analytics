"""User-launched local preview. Checks health before opening the browser."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from scripts.init_demo import main as init_demo
from app.build import source_identity

ROOT = Path(__file__).resolve().parents[1]


def read_health(port):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/v1/health', timeout=1) as response:
            return json.load(response)
    except (OSError, ValueError, urllib.error.URLError):
        return None


def matches(result, expected):
    return isinstance(result, dict) and result.get('mode') == 'local-development' and all(
        result.get(key) == expected[key] for key in ('version', 'build_id', 'workspace_id'))


def port_available(port):
    with socket.socket() as sock:
        try:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(('127.0.0.1', port))
            return True
        except OSError:
            return False


def choose_port(expected, probe=read_health, available=port_available):
    free_port = None
    stale_ports = []
    for port in range(8000, 8011):
        if matches(probe(port), expected):
            return port, True, stale_ports
        if available(port):
            if free_port is None:
                free_port = port
        else:
            stale_ports.append(port)
    if free_port is None:
        raise RuntimeError('8000至8010端口均被占用，请关闭旧服务窗口后重试。')
    return free_port, False, stale_ports


def main():
    os.chdir(ROOT)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    init_demo()
    expected = source_identity()
    try:
        port, reuse, stale = choose_port(expected)
    except RuntimeError as exc:
        print(str(exc))
        return 1
    url = f'http://127.0.0.1:{port}'
    if stale:
        print('检测到旧版本或其他服务端口：' + ', '.join(map(str, stale)))
        print(f'不会结束其他进程；本次使用端口{port}。')
    process = None
    if not reuse:
        print('正在启动本地服务，请稍候……', flush=True)
        # Child inherits this console; keeping the window open keeps service logs visible.
        process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app',
                                    '--host', '127.0.0.1', '--port', str(port)], cwd=ROOT)
        for _ in range(30):
            if process.poll() is not None:
                print('服务启动失败，请查看上方错误。')
                return 1
            if matches(read_health(port), expected):
                break
            time.sleep(1)
        else:
            process.terminate()
            process.wait(timeout=5)
            print('30秒内未收到当前版本响应，请检查端口与防火墙。')
            return 1
    print(f'\n当前版本：{expected["version"]}；支持.xls / .xlsx / .csv')
    print(f'访问地址：{url}')
    accounts = ROOT / '.local/demo-accounts.json'
    if accounts.is_file():
        for user in json.loads(accounts.read_text('utf-8')):
            if user['username'] in ('owner-a', 'employee-a'):
                print(f"测试账户：{user['username']}  密码：{user['password']}")
    print('样例文件：' + str(ROOT / 'samples/sales.csv'))
    print('请使用本次自动打开的地址；保留窗口，Ctrl+C停止本次服务。', flush=True)
    webbrowser.open(url)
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
