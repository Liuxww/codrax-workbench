"""Conservative operation intent inference from names, not trace events."""
import re


_INTENTS = {
    'home': r'返回桌面|回到桌面|回桌面|\bhome\b',
    'switch_app': r'切换应用|应用切换|切换到.*应用|最近任务切换|\bswitch[ _-]+apps?\b',
    'launch': r'启动|打开应用|进入应用|\blaunch\b',
    'back': r'返回|回退|关闭页面|\bback\b',
    'long_press': r'长按|\blong[ _-]+press\b',
    'swipe': r'滑动|滚动|翻页|拖动|\b(?:swipe|scroll|drag)\b',
    'text_input': r'输入文字|输入文本|文字输入|文本输入|输入内容|删除文字|粘贴|\btext[ _-]+input\b',
    'click': r'点击|点按|打开页面|切换页签|\b(?:click|tap)\b',
    'wait': r'等待|静置|观看自动播放|\bwait\b',
    'other': r'缩放|旋转手势|\b(?:pinch|zoom)\b',
}


def infer_operation_type(name):
    if not isinstance(name, str) or not name.strip():
        return 'unknown'
    hits = {kind for kind, pattern in _INTENTS.items() if re.search(pattern, name, re.I)}
    # Explicit destination/action intent wins over the gesture used to reach it.
    special = hits & {'home', 'back', 'switch_app', 'launch'}
    if 'home' in special:
        special.discard('back')
    if len(special) == 1 and hits <= special | {'back', 'click', 'swipe', 'long_press'}:
        return next(iter(special))
    if len(hits) == 1:
        return next(iter(hits))
    # A compound/ambiguous name is not proof of one dominant user action.
    return 'unknown'
