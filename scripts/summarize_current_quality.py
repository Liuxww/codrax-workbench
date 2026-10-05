"""Keep failures visible; never edit frozen expectations or source fixtures."""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET


def classification(name):
    if 'test_cli_creates_output_parent' in name:
        return '环境问题：隔离快照不复制私人 config/perfsage.local.json；旧 mock CLI 仍要求此文件，隔离重跑已确认'
    if 'history_' in name or 'workspace_history' in name:
        return '有意业务变化：历史签名缺平台或指标修订，不能宣称已知；新完整签名测试另行通过'
    if 'population_discovery_expands' in name or 'representatives_follow_population' in name:
        return '有意业务变化：缺平台的跨源候选不能自动合并；新缺字段测试另行通过'
    if 'startup_summary' in name:
        return '过时业务预期：仅凭函数名与 Sleep 时长推断锁；样例未提供已支持等待链'
    if 'priority_outside' in name:
        return '业务预期冲突：当前将实测 Runnable 延迟归为 cpu_scheduling_delay；未将越界优先级解释为反转'
    if 'donghu_derived' in name:
        return '业务预期冲突：sleep_short_wait_not_followed 中独立 Running 证据支持 function_load；不能因 Sleep 未查而否定它'
    if 'startup_harmony' in name:
        return '显示契约差异：阶段采用原始 API 名；需决定是否保留旧中文阶段标签'
    if 'fence_chart_highlights' in name:
        return '既有范围预期差异：查询保留前序上下文，从 0 开始；旧测试期望区间起点 10 ms'
    if 'installed_verification' in name:
        return '验收失败：verify 六项检查未通过，实际安装态同样失败；不是安装成功即可通过'
    if 'binary_converter_can' in name:
        return '尚未解决的分析/覆盖契约缺口：无帧且无外部指标的规范化事实输入 analyzed 为 0'
    if 'complete_window_outputs' in name:
        return '冻结差异：touch_context；保留旧基线，语义元数据变化另有隔离检查'
    if 'complete_report_payloads' in name:
        return '冻结差异：formal；共享工作区已有预期收益变化，不能把混合变更全部归因本次'
    if 'test_reporting' in name:
        return '既有报告兼容/预期缺口：Frame ID 展示、页面标题或 crossScopeOverview 宿主；保留失败待处理'
    return '未分类：需逐项复核，不能自动视为过时预期'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='outputs/current-quality')
    output = Path(parser.parse_args().output).resolve()
    tree = ET.parse(output/'release-gate/final.xml').getroot()
    suites = [dict(s.attrib) for s in tree.iter('testsuite')]
    failures = []
    for case in tree.iter('testcase'):
        failed = case.find('failure')
        if failed is None:
            failed = case.find('error')
        if failed is not None:
            name = case.get('classname', '')+'.'+case.get('name', '')
            failures.append(dict(test=name, category=classification(name),
                                 message=failed.get('message', '')[:500]))
    result = dict(suites=suites, failures=failures,
                  source_gate=json.loads((output/'release-gate/final-manifest.json').read_text()),
                  scale=json.loads((output/'scale-release/summary.json').read_text()),
                  lifecycle=json.loads((output/'lifecycle-release/summary.json').read_text()),
                  native_values=json.loads((output/'native-release/summary.json').read_text()))
    (output/'acceptance-summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
    lines = ['# 当前隔离源码回归失败明细', '', '| 测试 | 分类 |', '|---|---|']
    lines.extend('| `%s` | %s |' % (f['test'], f['category']) for f in failures)
    (output/'failures.md').write_text('\n'.join(lines)+'\n', encoding='utf8')
    print(json.dumps(dict(suites=suites, failures=len(failures)), ensure_ascii=False))


if __name__ == '__main__':
    main()
