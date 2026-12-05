"""Isolated browser acceptance using fictional records and the installed Edge browser."""
import io
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

import httpx

from app.database import connect
from app.main import create_app
from app.security import hash_password


def main():
    from playwright.sync_api import sync_playwright
    root = Path('.local/browser-qa') / secrets.token_hex(4)
    root = root.resolve()
    create_app(root)
    password = secrets.token_urlsafe(18)
    with connect(root) as db:
        db.execute('INSERT INTO tenants VALUES(?,?)', ('qa', '虚构验收企业'))
        db.execute('INSERT INTO users VALUES(?,?,?,?,?,1)', ('qa-owner', 'qa', 'qa-owner', hash_password(password), 'owner'))
    env = dict(os.environ, ANALYTICS_DATA_DIR=str(root))
    log = (root/'server.log').open('w', encoding='utf-8')
    server = subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8031'],env=env,stdout=log,stderr=log)
    url='http://127.0.0.1:8031'
    try:
        with httpx.Client(trust_env=False,timeout=2) as http:
            for _ in range(30):
                try:
                    if http.get(url+'/api/v1/health').status_code==200:
                        break
                except httpx.HTTPError:
                    time.sleep(1)
            else:
                raise RuntimeError('QA server did not start')
        with sync_playwright() as p:
            browser=p.chromium.launch_persistent_context(str(root/'edge-profile'),channel='msedge',headless=True,viewport={'width':1440,'height':1000})
            page=browser.new_page()
            errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(url)
            page.locator('#username').fill('qa-owner');page.locator('#password').fill(password)
            page.locator('#loginForm button').click()
            page.locator('#workspace').wait_for(state='visible')
            csv='订单号,业务员,日期,实收\nprev,A,2026-10-08,100\nnow,A,2026-11-08,150'
            page.locator('#file').set_input_files({'name':'qa.csv','mimeType':'text/csv','buffer':csv.encode()})
            page.locator('#preview').click();page.locator('#fields select').first.wait_for()
            page.locator('textarea').fill('虚构订单数据，业务日期，金额元')
            page.get_by_role('button',name='提交字段映射审批',exact=True).click()
            page.wait_for_function("document.getElementById('status').textContent.includes('已提交')")
            page.get_by_role('button',name='字段审批',exact=True).click()
            page.get_by_role('button',name='确认该版本并保存模板',exact=True).click()
            page.wait_for_function("document.getElementById('status').textContent.includes('字段模板已保存')")
            page.get_by_role('button',name='字段审批',exact=True).click()
            page.on('dialog',lambda dialog:dialog.accept('订单编号') if dialog.type=='prompt' else dialog.accept())
            page.get_by_role('button',name='按已确认映射入库本批次',exact=True).click()
            page.wait_for_function("document.getElementById('status').textContent.includes('已入库2行')")
            page.locator('#navDashboard').click()
            page.wait_for_selector('#dashboardPanel .metricCards')
            page.locator('#dashboardStart').fill('2026-11-01');page.locator('#dashboardEnd').fill('2026-11-30')
            page.locator('#refreshDashboard').click()
            page.wait_for_function("document.querySelector('#dashboardPanel .metricCards').textContent.includes('150.00')")
            page.locator('#navReports').click()
            labels=page.locator('#reportPanel .periodFilter label')
            # A report uses the fictional November dataset and a real DeepSeek request.
            page.locator('#reportPanel input[type=date]').nth(0).fill('2026-11-01')
            page.locator('#reportPanel input[type=date]').nth(1).fill('2026-11-30')
            page.get_by_role('button',name='生成报告',exact=True).click()
            page.wait_for_selector('#reportPanel details',timeout=90000)
            text=page.locator('#reportPanel').inner_text()
            assert '150.00' in text and '建议' in text
            assert 'DeepSeek分析与已校验事实' in text
            assert not errors, errors
            page.screenshot(path=str(root/'report.png'),full_page=True)
            browser.close()
            print(json.dumps({'status':'passed','screenshots':str(root/'report.png'),'deepseek': 'DeepSeek分析与已校验事实' in text, 'javascript_errors':errors},ensure_ascii=False))
    finally:
        server.terminate();server.wait(timeout=10);log.close()


if __name__=='__main__':
    main()
