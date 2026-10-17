import json
from pathlib import Path
import runpy
from zipfile import ZipFile
import pytest
from perfsage.vnext.window_inputs import read_windows, read_window_kind


def workbook(path,kind=None):
    builder=runpy.run_path(str(Path(__file__).with_name('test_vnext_window_inputs.py')))['_workbook']
    builder(path,trace='sample.ftrace')
    (path.parent/'sample.ftrace').write_text('sample Trace',encoding='utf-8')
    if kind:
        with ZipFile(path) as archive:files={name:archive.read(name) for name in archive.namelist()}
        name='xl/worksheets/sheet1.xml';sheet=files[name].decode('utf-8')
        sheet=sheet.replace('</row>', '<c r="H1" t="inlineStr"><is><t>分析类型</t></is></c></row>',1)
        offset=sheet.index('<row r="2">')
        sheet=sheet[:offset]+sheet[offset:].replace('</row>','<c r="H2" t="inlineStr"><is><t>'+kind+'</t></is></c></row>',1)
        files[name]=sheet.encode('utf-8')
        with ZipFile(path,'w') as archive:
            for name,data in files.items():archive.writestr(name,data)














