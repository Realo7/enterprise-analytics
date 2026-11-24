from pathlib import Path

import pytest

from app.imports import PreviewError, preview_file
from scripts.build_xls_sample import workbook_bytes


@pytest.mark.parametrize('datemode', [0, 1], ids=['1900-calendar', '1904-calendar'])
def test_real_xls_chinese_fields_and_cell_types(datemode):
    result = preview_file('sales.XLS', workbook_bytes(datemode), sheet='销售')
    assert result['sheets'] == ['说明', '销售']
    assert result['header_row'] == 2
    assert result['fields'][2]['target'] == 'received_amount'
    assert result['row_count'] == 2
    row = result['sample_rows'][0]
    assert row['source_row'] == 3
    assert row['values'] == ['示例员工A', '2026-11-01 00:00:00', '800.5', 'TRUE', '#DIV/0!']
    assert result['sample_rows'][1]['values'][1] == ''
    assert any('不重算公式' in text for text in result['warnings'])


def test_xls_default_sheet_and_manual_header():
    data = workbook_bytes()
    assert preview_file('sales.xls', data)['sheet'] == '说明'
    assert preview_file('sales.xls', data, sheet='销售', header_row=2)['header_row'] == 2
    with pytest.raises(PreviewError, match='工作表不存在'):
        preview_file('sales.xls', data, sheet='missing')
    with pytest.raises(PreviewError, match='表头行超出范围'):
        preview_file('sales.xls', data, sheet='销售', header_row=99)


def test_xls_row_limit():
    with pytest.raises(PreviewError, match='5000行'):
        preview_file('too_many.xls', workbook_bytes(oversized=True), sheet='销售')


@pytest.mark.parametrize('data', [b'broken', b'<html><table></table></html>', b'a,b\n1,2'],
                         ids=['corrupt', 'html-disguised-as-xls', 'csv-disguised-as-xls'])
def test_xls_misnamed_content_is_rejected(data):
    with pytest.raises(PreviewError):
        preview_file('not-really.xls', data)


def test_unsupported_format_and_upload_control():
    with pytest.raises(PreviewError, match='仅支持'):
        preview_file('sales.xlsb', b'test')
    page = (Path(__file__).resolve().parents[1] / 'app/static/index.html').read_text('utf-8')
    assert 'accept=".xls,.xlsx,.csv"' in page


def test_distributed_sample_is_parseable():
    sample = Path(__file__).resolve().parents[1] / 'samples/sales_legacy.xls'
    assert preview_file(sample.name, sample.read_bytes(), sheet='销售')['row_count'] == 2
