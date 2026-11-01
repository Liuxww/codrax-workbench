"""Optional shared-intake filename whitelist; never resolves client paths."""
from io import BytesIO
import hashlib
import json
from zipfile import ZipFile

from .contracts import WorkbenchError, fields

MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 20000
MAX_EXPANDED_BYTES = 32 * 1024 * 1024
HEADER = 'Trace文件名'


def filename(value, row=None):
    if not isinstance(value, str):
        raise WorkbenchError('invalid_trace_selection', message=f'清单第 {row} 行必须填写文本文件名。')
    name = value.strip().replace('\\', '/').rsplit('/', 1)[-1]
    if not name or name in ('.', '..') or len(name) > 255 or any(ord(c) < 32 for c in name):
        raise WorkbenchError('invalid_trace_selection', message=f'清单第 {row} 行没有有效的 Trace 文件名。')
    return name


def validate(value):
    fields(value, ('schema', 'source_name', 'filenames', 'row_count'), ('schema', 'source_name', 'filenames'))
    if type(value['schema']) is not int or value['schema'] != 1 or not isinstance(value['source_name'], str):
        raise WorkbenchError('invalid_trace_selection')
    source_name = filename(value['source_name'])
    names = value['filenames']
    if not isinstance(names, list) or not 1 <= len(names) <= MAX_ROWS:
        raise WorkbenchError('invalid_trace_selection', message='清单必须包含 1 至 20000 个文件名。')
    row_count=value.get('row_count',len(names))
    if type(row_count) is not int or not len(names)<=row_count<=MAX_ROWS:
        raise WorkbenchError('invalid_trace_selection', message='清单记录行数无效。')
    names = list(dict.fromkeys(filename(name, index + 2) for index, name in enumerate(names)))
    return dict(schema=1, source_name=source_name, filenames=names,row_count=row_count)


def digest(selection):
    return hashlib.sha256(json.dumps(sorted(selection['filenames']), ensure_ascii=False).encode()).hexdigest()


def template_bytes():
    from openpyxl import Workbook
    book = Workbook()
    sheet = book.active
    sheet.title = 'Trace清单'
    sheet.append([HEADER])
    sheet.column_dimensions['A'].width = 80
    sheet.freeze_panes = 'A2'
    info = book.create_sheet('填写说明')
    for line in ('每行填写一个 Trace 文件名或原始路径，包含扩展名。',
                 '支持 Windows、Linux 和混合路径；只按最后一级文件名精确匹配，区分大小写。',
                 '重复文件名自动去重，未找到的跳过；辅助文件不受影响。',
                 '请在 Trace清单 页填写数据，本说明页不参与筛选。'):
        info.append([line])
    info.column_dimensions['A'].width = 100
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def parse(content, source_name):
    from openpyxl import load_workbook
    if not source_name.lower().endswith('.xlsx') or len(content) > MAX_BYTES:
        raise WorkbenchError('invalid_trace_selection', message='请提交不超过 4 MiB 的 .xlsx 清单。')
    book = None
    try:
        with ZipFile(BytesIO(content)) as archive:
            if len(archive.infolist()) > 128 or sum(item.file_size for item in archive.infolist()) > MAX_EXPANDED_BYTES:
                raise WorkbenchError('invalid_trace_selection', message='Excel 解压规模超过限制。')
        book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
        if 'Trace清单' not in book.sheetnames:
            raise WorkbenchError('invalid_trace_selection', message='缺少 Trace清单 工作表，请使用平台模板。')
        sheet = book['Trace清单']
        # Do not trust producer-supplied worksheet dimensions.
        sheet.reset_dimensions()
        rows = sheet.iter_rows(max_col=1)
        header = next(rows, ())
        if not header or str(header[0].value).strip() != HEADER:
            raise WorkbenchError('invalid_trace_selection', message='Trace清单 第一列标题必须为 Trace文件名。')
        names = []
        for index, cells in enumerate(rows, 2):
            if index > MAX_ROWS + 1:
                raise WorkbenchError('invalid_trace_selection', message='Excel 最多支持 20000 行数据。')
            cell = cells[0]
            if cell.value is None or isinstance(cell.value, str) and not cell.value.strip():
                continue
            if cell.data_type == 'f':
                raise WorkbenchError('invalid_trace_selection', message=f'Trace清单 第 {index} 行不能使用公式。')
            names.append(filename(cell.value, index))
        selection = validate(dict(schema=1, source_name=source_name, filenames=names))
        return dict(selection=selection, row_count=len(names), unique_count=len(selection['filenames']),
                    duplicate_count=len(names)-len(selection['filenames']))
    except WorkbenchError:
        raise
    except Exception as exc:
        raise WorkbenchError('invalid_trace_selection', message=f'Excel 清单解析失败：{exc}') from exc
    finally:
        if book is not None:
            book.close()
