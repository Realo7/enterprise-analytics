import io
import json

import httpx
from openpyxl import Workbook
from test_app import client, auth

from app.database import connect
from app.deepseek import DeepSeekProvider


def test_sales_suggest_publish(client, tmp_path, monkeypatch):
    wb = Workbook()
    ws = wb.active
    ws.append(['员工名', '客户名', '通话时长', '是否继续跟进', '成交金额', '回款金额'])
    ws.append(['Example employee', 'private-customer', '4分02秒', '否', 12000, 10000])
    ws.append(['Example employee', 'private-customer-2', '1分', '是', 0, 0])
    file = io.BytesIO()
    wb.save(file)
    content = '{"mappings":[{"column":"1","target":"员工名","extra":1},{"column":2,"target":"unknown","needs_confirmation":false}]}'
    def respond(request):
        fields = json.loads(json.loads(request.content)['messages'][1]['content'])['fields']
        assert all(set(f) == {'column', 'source_name'} for f in fields)
        assert 'private-customer' not in request.content.decode()
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': content}}]})
    with httpx.Client(transport=httpx.MockTransport(respond)) as model:
        monkeypatch.setattr(DeepSeekProvider, 'from_env', classmethod(
            lambda cls: cls(api_key='fake', model='test', client=model)))
        employee, owner = auth(client, 'employee'), auth(client, 'owner')
        preview = client.post('/api/v1/imports/preview', headers=employee,
                              files={'file': ('calls.xlsx', file.getvalue())}).json()
        path = '/api/v1/imports/' + preview['id']
        expected = ['employee_name', 'customer_name', 'call_duration', 'follow_up', 'order_amount', 'received_amount']
        assert [f['target'] for f in preview['preview']['fields']] == expected
        for output in (content, '{broken json'):
            content = output
            response = client.post(path + '/ai-mapping', headers=employee, json={'send_field_names': True})
            assert response.status_code == 200, response.text
            result = response.json()
            assert [m['target'] for m in result['mappings']] == expected
            assert result['local_columns']
            assert all(m['needs_confirmation'] is True for m in result['mappings'])
        with connect(tmp_path) as db:
            assert db.execute('select count(*) from mapping_proposals').fetchone()[0] == 0
        mappings = [{'column': m['column'], 'target': m['target']} for m in result['mappings']]
        proposal = client.post(path + '/mapping-proposals', headers=employee,
                               json={'mappings': mappings, 'notes': 'test'}).json()
        summary = '/api/v1/dashboard/summary?profile=sales'
        assert client.get(summary, headers=owner).json()['metrics']['records'] == 0
        approve = '/api/v1/mapping-proposals/' + proposal['id'] + '/approve'
        approval = {'content_hash': proposal['content_hash'], 'publish': True}
        assert client.post(approve, headers=employee, json=approval).status_code == 403
        published = client.post(approve, headers=owner, json=approval)
        assert published.status_code == 200, published.text
        metrics = client.get(summary, headers=owner).json()['metrics']
        assert (metrics['call_count'], metrics['deal_count'], metrics['order_amount'], metrics['received_amount']) == (2, 1, '12000.00', '10000.00')
