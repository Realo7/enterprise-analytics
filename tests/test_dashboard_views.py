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
    assert dashboard_facts(batches())['metrics']['records'] == 1


def test_auto_view_tracks_latest_business_and_manual_view_stays_available():
    rows = list(reversed(batches()))
    assert dashboard_facts(rows)['profile'] == 'production'
    assert dashboard_facts(rows, profile='sales')['metrics']['received_amount'] == '108000.00'
    assert dashboard_facts([])['metrics']['records'] == 0
