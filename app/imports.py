"""Bounded, deterministic preview. No model calls and no business data commits."""
import csv
import io
import zipfile
from pathlib import Path

from openpyxl import load_workbook
import xlrd

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 100
ALIASES = {
    '业务日期':'business_date','通话次数':'calls','成交单数':'orders','成交笔数':'orders',
    '成交金额（元）':'order_amount','回款金额（元）':'received_amount',
    '生产量':'output','产量':'output','投入量':'inputs','损耗量':'loss_quantity','规格':'specification',
    '单位':'unit','计量单位':'unit','库位':'location','已完成任务':'done','未完成任务':'pending','期末库存':'stock',
    '员工名': 'employee_name', '客户名': 'customer_name', '客户姓名': 'customer_name',
    '通话时长': 'call_duration', '是否继续跟进': 'follow_up', '成交金额': 'order_amount',
    '单据编号': 'business_id', '员工姓名': 'employee_name',
    '生产厂家': 'manufacturer', '物料名称': 'material_name', '规格型号': 'specification',
    '生产部门': 'department', '入库数量': 'inbound_quantity', '出库数量': 'outbound_quantity',
    '损耗数量': 'loss_quantity', '损耗率': 'loss_rate',
    '订单号': 'business_id', '业务流水号': 'business_id', '订单编号': 'business_id',
    '员工': 'employee_name', '业务员': 'employee_name', '销售姓名': 'employee_name',
    '日期': 'business_date', '成交时间': 'business_date',
    '成交额': 'order_amount', '订单金额': 'order_amount',
    '实收': 'received_amount', '回款': 'received_amount', '回款金额': 'received_amount',
}


class PreviewError(ValueError):
    pass


def preview_file(filename: str, data: bytes, sheet: str | None = None,
                 header_row: int | None = None, *, capture_rows=False, capture_grid=False) -> dict:
    if not data or len(data) > MAX_BYTES:
        raise PreviewError('文件为空或超过本地预览上限5MB')
    suffix = Path(filename).suffix.lower()
    rows = []
    sheets = []
    selected = 'CSV'
    format_warnings = []
    excel_date_mode = 0
    merges = []
    if suffix == '.csv':
        text = None
        for encoding in ('utf-8-sig', 'gb18030'):
            try:
                text = data.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise PreviewError('无法识别编码，请另存为UTF-8 CSV')
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=',;\t')
        except csv.Error:
            dialect = csv.excel
        for row in csv.reader(io.StringIO(text), dialect):
            rows.append(row)
            if len(row) > MAX_COLUMNS or len(rows) > MAX_ROWS:
                raise PreviewError('超过本地预览上限5000行或100列')
    elif suffix == '.xls':
        try:
            if xlrd.inspect_format(content=data) != 'xls':
                raise PreviewError('文件内容不是真正的.xls工作簿，请按实际格式另存后上传')
            book = xlrd.open_workbook(file_contents=data, on_demand=True, formatting_info=capture_grid, logfile=io.StringIO())
            try:
                excel_date_mode = book.datemode
                sheets = book.sheet_names()
                if not sheets:
                    raise PreviewError('工作簿没有可读取的工作表')
                if sheet and sheet not in sheets:
                    raise PreviewError('工作表不存在')
                selected = sheet or sheets[0]
                ws = book.sheet_by_name(selected)
                if capture_grid:
                    merges = [[r1+1,r2,c1+1,c2] for r1,r2,c1,c2 in ws.merged_cells]
                if ws.nrows > MAX_ROWS or ws.ncols > MAX_COLUMNS:
                    raise PreviewError('超过本地预览上限5000行或100列')
                for r in range(ws.nrows):
                    values = []
                    for cell in ws.row(r):
                        if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                            value = ''
                        elif cell.ctype == xlrd.XL_CELL_DATE:
                            value = xlrd.xldate_as_datetime(cell.value, book.datemode).isoformat(sep=' ')
                        elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                            value = 'TRUE' if cell.value else 'FALSE'
                        elif cell.ctype == xlrd.XL_CELL_ERROR:
                            value = xlrd.error_text_from_code.get(cell.value, '#ERROR!')
                        elif cell.ctype == xlrd.XL_CELL_NUMBER:
                            value = str(int(cell.value)) if cell.value.is_integer() else str(cell.value)
                        else:
                            value = str(cell.value)
                        values.append(value)
                    rows.append(values)
            finally:
                book.release_resources()
            format_warnings.append('.xls仅读取已保存的单元格结果，不重算公式、不执行宏；请先在Excel中重新计算并保存。')
        except PreviewError:
            raise
        except Exception as exc:
            raise PreviewError('无法读取.xls工作簿，请检查文件是否损坏或加密；加密文件请解密后上传') from exc
    elif suffix == '.xlsx':
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                entries = z.infolist()
                if len(entries) > 1000 or sum(i.file_size for i in entries) > 30 * 1024 * 1024:
                    raise PreviewError('工作簿解压体积过大')
                if any('vbaProject' in i.filename or 'externalLinks/' in i.filename for i in entries):
                    raise PreviewError('请移除宏和外部链接后重新上传')
            book = load_workbook(io.BytesIO(data), read_only=not capture_grid, data_only=False, keep_links=False)
            try:
                excel_date_mode = int(book.epoch.year == 1904)
                sheets = book.sheetnames
                if sheet and sheet not in sheets:
                    raise PreviewError('工作表不存在')
                selected = sheet or sheets[0]
                ws = book[selected]
                if capture_grid:
                    merges = [[m.min_row,m.max_row,m.min_col,m.max_col] for m in ws.merged_cells.ranges]
                if (ws.max_column or 0) > MAX_COLUMNS or (ws.max_row or 0) > MAX_ROWS:
                    raise PreviewError('超过本地预览上限5000行或100列')
                for row in ws.iter_rows():
                    if len(rows) >= MAX_ROWS or len(row) > MAX_COLUMNS:
                        raise PreviewError('超过本地预览上限5000行或100列')
                    rows.append([str(c.value) if c.value is not None else '' for c in row])
            finally:
                book.close()
        except PreviewError:
            raise
        except Exception as exc:
            raise PreviewError('无法读取工作簿，请检查文件是否损坏或加密') from exc
    else:
        raise PreviewError('仅支持.xls、.xlsx和.csv格式')
    candidates = [(i, r) for i, r in enumerate(rows[:30]) if any(str(v).strip() for v in r)]
    if not candidates:
        raise PreviewError('没有找到有效表头或数据')
    if header_row is not None:
        index = header_row - 1
        if index < 0 or index >= len(rows):
            raise PreviewError('表头行超出范围')
    else:
        index = max(candidates, key=lambda item: (
            sum(str(v).strip() in ALIASES for v in item[1]),
            sum(bool(str(v).strip()) for v in item[1]), -item[0]))[0]
    headers = [str(v).strip() for v in rows[index]]
    if not any(headers):
        raise PreviewError('选择的表头为空')
    fields = [{'column': i + 1, 'source_name': h, 'target': ALIASES.get(h),
               'needs_confirmation': True} for i, h in enumerate(headers)]
    records = [{'source_row': i + 1, 'values': r} for i, r in enumerate(rows)
               if i > index and any(str(v).strip() for v in r)]
    converted_dates = 0
    if suffix in ('.xls', '.xlsx'):
        for field in fields:
            if field['target'] != 'business_date':
                continue
            col = field['column'] - 1
            for record in records:
                if col >= len(record['values']):
                    continue
                raw = str(record['values'][col]).strip()
                try:
                    serial = float(raw)
                    if 20000 <= serial <= 80000:
                        record['values'][col] = xlrd.xldate_as_datetime(serial, excel_date_mode).date().isoformat()
                        converted_dates += 1
                except (ValueError, OverflowError):
                    continue
    if converted_dates:
        format_warnings.append(f'已按日期列识别并转换{converted_dates}个Excel日期序列，使用工作簿日期系统。')
    document_candidate=any('数量' in str(h) for h in headers) and any('金额' in str(h) or '单价' in str(h) for h in headers) and (index>0 or any(r['values'] and ''.join(str(r['values'][0]).split()).startswith(('合计','总计','应付','运费')) for r in records))
    return {'engine': 'rules', 'llm_connected': False, 'status': 'needs_confirmation',
            'document_candidate':document_candidate,
            'sheet': selected, 'sheets': sheets, 'header_row': index + 1,
            'fields': fields, 'row_count': len(records), 'sample_rows': records[:20],
            **({'_records': records} if capture_rows else {}),
            **({'_grid': rows, '_merges': merges, '_date_mode': excel_date_mode} if capture_grid else {}),
            'warnings': ['仅为结构预览，未清洗、未计算经营指标、未正式入库。',
                         '合计行、公式、单位和业务含义必须核对；当前没有调用AI。'] + format_warnings}
