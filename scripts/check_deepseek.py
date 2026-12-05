"""One real provider call with synthetic aggregates, never customer data."""
from app.reports import ai_actions


def main():
    snapshot = {'current': {'quality': {'undated_records': 0, 'invalid_amounts': 0}},
                'facts': [{'id': 'received_amount', 'label': '实收金额', 'value': '150.00',
                           'previous': '100.00', 'delta': '50.00', 'change_pct': '50.00'}]}
    try:
        actions, model = ai_actions(snapshot)
        print({'status': 'verified', 'model': model, 'actions': actions, 'data': 'synthetic aggregates'})
        return 0
    except Exception as exc:
        status = getattr(getattr(exc, 'response', None), 'status_code', None)
        print({'status': 'unavailable', 'error_type': type(exc).__name__, 'http_status': status})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
