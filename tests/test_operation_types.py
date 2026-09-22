import pytest
from perfsage.operation_types import infer_operation_type


@pytest.mark.parametrize('name,expected', [
    ('点击搜索按钮','click'), ('列表滑动','swipe'), ('长按列表项','long_press'),
    ('冷启动应用','launch'), ('点击打开应用','launch'), ('滑动返回桌面','home'),
    ('返回上一页','back'), ('最近任务切换应用','switch_app'),
    ('输入文字','text_input'), ('打开输入框','unknown'), ('等待加载','wait'),
    ('双指缩放','other'), ('浏览内容','unknown'), ('resume','unknown'),
    ('列表高负载','unknown'), ('点击后滑动','unknown'), ('启动后等待','unknown'),
    ('Scroll list','swipe'), ('homepage','unknown'), ('', 'unknown'), (None,'unknown'),
])
def test_name_inference(name, expected):
    assert infer_operation_type(name)==expected
