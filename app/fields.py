from typing import Literal

FieldName = Literal['business_id', 'employee_name', 'business_date', 'order_amount', 'received_amount',
                    'manufacturer', 'material_name', 'specification', 'department',
                    'inbound_quantity', 'outbound_quantity', 'loss_quantity', 'loss_rate', 'purchase_amount', 'purchase_price', 'supplier', 'warehouse', 'location', 'unit']

QUANTITIES = ('inbound_quantity', 'outbound_quantity', 'loss_quantity')
