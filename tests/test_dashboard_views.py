import json

from app.analytics import dashboard_facts


def batches():
    return [
        {'batch_id': 'production', 'commit_hash': 'p', 'proposal_id': 'p', 'created_at': '2026-01-01',
         'records': json.dumps([{'values': {'business_date': '2025-01-02',
                                           'inbound_quantity': '100', 'loss_quantity': '2'}}])},
        {'batch_id': 'sales', 'commit_hash': 's', 'proposal_id': 's', 'created_at': '2026-01-02',
         'records': json.dumps([{'values': {'employee_name': 'Example',
                                           'order_amount': '138000', 'received_amount': '108000'}}])},
    ]


def test_new_sales_import_is_visible_with_old_production_data():
    result = dashboard_facts(batches())
    assert result['profile'] == 'sales'
    assert result['available_profiles'] == ['sales', 'production']
    assert result['metrics']['records'] == 1
    assert result['metrics']['order_amount'] == '138000.00'
    assert result['metrics']['received_amount'] == '108000.00'
    assert [batch['batch_id'] for batch in result['batches']] == ['sales']
    production = dashboard_facts(batches(), profile='production')
    assert production['production']['metrics']['records'] == 1
    assert production['production']['metrics']['avg_loss_rate'] == '2.00'


def test_undated_sales_are_explained_and_not_given_fake_dates():
    result = dashboard_facts(batches(), start='2026-01-01', end='2026-12-31')
    assert result['profile'] == 'sales'
    assert result['metrics']['records'] == 0
    assert result['quality']['undated_records'] == 1
    assert result['trend'] == []
    assert result['undated_employees'] == []
    unfiltered = dashboard_facts(batches())
    assert unfiltered['metrics']['records'] == 1
    assert unfiltered['undated_employees'] == [
        {'name': 'Example', 'records': 1, 'received_amount': '108000.00', 'order_amount': '138000.00'}]


def test_employee_comparison_keeps_undated_rows_separate_from_date_trends():
    rows = batches()
    rows[1]['records'] = json.dumps([
        {'values': {'employee_name': 'A', 'order_amount': '100', 'received_amount': '80'}},
        {'values': {'employee_name': 'A', 'order_amount': '50', 'received_amount': '20'}},
        {'values': {'employee_name': 'B', 'order_amount': '0'}},
        {'values': {'employee_name': 'A', 'business_date': '2026-01-01', 'order_amount': '300'}},
    ])
    result = dashboard_facts(rows, profile='sales')
    assert result['metrics']['order_amount'] == '450.00'
    assert result['undated_employees'] == [
        {'name': 'A', 'records': 2, 'received_amount': '100.00', 'order_amount': '150.00'},
        {'name': 'B', 'records': 1, 'received_amount': None, 'order_amount': '0.00'},
    ]
    assert len(result['trend']) == 1
    assert result['trend'][0]['order_amount'] == '300.00'


def test_auto_view_tracks_latest_business_and_manual_view_stays_available():
    rows = list(reversed(batches()))
    assert dashboard_facts(rows)['profile'] == 'production'
    assert dashboard_facts(rows, profile='sales')['metrics']['received_amount'] == '108000.00'
    assert dashboard_facts([])['metrics']['records'] == 0
    assert [item['profile'] for item in dashboard_facts(rows)['other_businesses']] == ['sales']


def test_unknown_records_receive_generic_view_without_inventing_metrics():
    unknown = {'batch_id': 'unknown', 'commit_hash': 'u', 'proposal_id': 'u',
               'created_at': '2026-01-03', 'records': json.dumps([
                   {'values': {}}, {'values': {'employee_name': 'Example'}}])}
    result = dashboard_facts([unknown])
    assert result['profile'] == 'generic'
    assert result['metrics']['records'] == 2
    assert result['metrics']['order_amount'] is None
    assert result['batches'][0]['row_count'] == 2
    combined = dashboard_facts([*batches(), unknown])
    assert combined['profile'] == 'sales'
    assert combined['generic_summary']['metrics']['records'] == 2
    assert combined['metrics']['records'] == 1
