"""Generate a small synthetic BIFF8 XLS fixture using the documented record format.

BIFF8 workbook inside a minimal OLE container; no VBA, links or customer data.
This script is a test fixture writer only, never used by the production parser.
"""
import struct
from pathlib import Path


def record(kind, body=b''):
    return struct.pack('<HH', kind, len(body)) + body


def workbook_bytes(datemode=0, oversized=False):
    def bof(kind):
        return record(0x0809, struct.pack('<HHHHII', 0x0600, kind, 0x0DBB, 1996, 0x41, 6))
    labels = ['说明', '示例销售表', '业务员', '日期', '实收', '已确认', '异常', '示例员工A', '合计']
    sst = record(0x00FC, struct.pack('<II', len(labels), len(labels)) + b''.join(
        struct.pack('<HB', len(s), 1) + s.encode('utf-16le') for s in labels))
    def label(row, col, text):
        return record(0x00FD, struct.pack('<HHHI', row, col, 0, labels.index(text)))
    def number(row, col, value, xf=0):
        return record(0x0203, struct.pack('<HHHd', row, col, xf, value))
    def dimensions(rows, cols):
        return record(0x0200, struct.pack('<IIHHH', 0, rows, 0, cols, 0))
    info = bof(0x10) + dimensions(1, 1) + label(0, 0, '说明') + record(0x000A)
    sales = bof(0x10) + dimensions(5001 if oversized else 4, 5)
    sales += label(0, 0, '示例销售表')
    for col, text in enumerate(['业务员', '日期', '实收', '已确认', '异常']):
        sales += label(1, col, text)
    sales += label(2, 0, '示例员工A') + number(2, 1, 46327 if datemode == 0 else 44865, 1)
    sales += number(2, 2, 800.5)
    sales += record(0x0205, struct.pack('<HHHBB', 2, 3, 0, 1, 0))
    sales += record(0x0205, struct.pack('<HHHBB', 2, 4, 0, 7, 1))
    sales += label(3, 0, '合计') + number(3, 2, 800.5)
    if oversized:
        sales += number(5000, 0, 1)
    sales += record(0x000A)
    def bound(offset, name):
        return record(0x0085, struct.pack('<IBBBB', offset, 0, 0, len(name), 1) + name.encode('utf-16le'))
    prefix = bof(5) + record(0x0042, struct.pack('<H', 1200)) + record(0x0022, struct.pack('<H', datemode))
    prefix += record(0x00E0, bytes(20)) + record(0x00E0, struct.pack('<HH', 0, 14) + bytes(16)) + sst
    global_len = len(prefix + bound(0, '说明') + bound(0, '销售') + record(0x000A))
    stream = prefix + bound(global_len, '说明') + bound(global_len + len(info), '销售') + record(0x000A) + info + sales
    # Regular 4096-byte stream avoids the compound-file mini-stream mechanism.
    if len(stream) > 4096:
        raise ValueError('Fixture exceeds the fixed OLE stream allocation')
    free, end = 0xFFFFFFFF, 0xFFFFFFFE
    header = bytearray(512)
    header[:8] = bytes.fromhex('D0CF11E0A1B11AE1')
    struct.pack_into('<HHHHH', header, 24, 0x3E, 3, 0xFFFE, 9, 6)
    struct.pack_into('<IIIIIIIII', header, 40, 0, 1, 0, 0, 4096, end, 0, end, 0)
    struct.pack_into('<109I', header, 76, 9, *([free] * 108))
    def directory(name, kind, child, start, size):
        entry = bytearray(128)
        encoded = (name + '\0').encode('utf-16le')
        entry[:len(encoded)] = encoded
        struct.pack_into('<HBBIII', entry, 64, len(encoded), kind, 1, free, free, child)
        struct.pack_into('<IQ', entry, 116, start, size)
        return bytes(entry)
    directory_sector = directory('Root Entry', 5, 1, end, 0) + directory('Workbook', 2, free, 1, 4096) + bytes(256)
    fat = [end] + list(range(2, 9)) + [end, 0xFFFFFFFD] + [free] * 118
    return bytes(header) + directory_sector + stream.ljust(4096, b'\0') + struct.pack('<128I', *fat)


if __name__ == '__main__':
    (Path(__file__).resolve().parents[1] / 'samples/sales_legacy.xls').write_bytes(workbook_bytes())
