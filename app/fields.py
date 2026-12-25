from typing import Literal

FieldName = Literal['business_id', 'employee_name', 'business_date', 'order_amount', 'received_amount',
                    'calls','orders','inputs','output','done','pending','stock','customer_name', 'call_duration', 'follow_up',
                    'manufacturer', 'material_name', 'specification', 'department',
                    'inbound_quantity', 'outbound_quantity', 'loss_quantity', 'loss_rate', 'purchase_amount', 'purchase_price', 'supplier', 'warehouse', 'location', 'unit']

QUANTITIES = ('inbound_quantity', 'outbound_quantity', 'loss_quantity')
BUSINESS_METRICS = frozenset(('calls','orders','inputs','output','done','pending','stock','order_amount', 'received_amount', 'purchase_amount', 'loss_rate', *QUANTITIES))
