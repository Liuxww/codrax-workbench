"""Explicit application-frame selection, independent of parser/container format."""
from ..startup_identity import is_container_infrastructure

PLATFORMS = ('all', 'aosp', 'harmony', 'guest', 'auto')


def inferred_application(scope):
    owner = scope.get('frame_application')
    return owner['application'] if owner and owner['status'] == 'inferred' else None


def frame_application_label(scope, application, *, card_title=False):
    """Keep operation keys stable while labelling the observed frame producer."""
    owner = scope.get('frame_application')
    if not owner:
        return application
    if owner['status'] == 'resolved_process':
        return owner['application']
    if name := inferred_application(scope):
        return name + ('（推断）' if card_title else '')
    return '应用未识别'


def application_display_name(name, environment):
    platform = {'harmony': '鸿蒙应用', 'guest': '卓易通应用', 'aosp': '安卓应用',
                'unknown': '平台待核实'}.get(environment)
    return f'{platform} · {name}' if name and platform else name


def validate_side_platforms(value):
    if not isinstance(value,dict) or set(value)!= {'target','baseline'} or any(
            platform not in ('aosp','harmony','guest') for platform in value.values()):
        raise ValueError('frame_platform_by_side requires target and baseline application platforms')
    return dict(value)


def source_platform(config,source):
    sides=config.get('frame_platform_by_side')
    if sides is not None:return validate_side_platforms(sides)[source.get('side','target')]
    selected=config.get('frame_platform','all')
    if selected=='guest' and source.get('analysis_platform')=='aosp':
        return 'aosp'
    if selected=='auto' and source.get('frame_platform') in ('aosp','guest','harmony'):
        return source['frame_platform']
    return selected


def select_platform_metrics(metrics, platform='all', *, source_platforms=None):
    if platform not in PLATFORMS:
        raise ValueError('invalid frame_platform')
    if platform == 'all' and (not source_platforms or all(p=='all' for p in source_platforms.values())):
        return metrics, {}
    aliases={'aosp':'aosp','android':'aosp','harmony':'harmony','openharmony':'harmony'}
    kept, summaries = [], {}
    for row in metrics:
        selected=(source_platforms or {}).get(row.get('source_id'),platform)
        if selected not in PLATFORMS:raise ValueError('invalid source platform')
        if row.get('metric_kind') != 'jank':
            kept.append(row)
            continue
        summary=summaries.setdefault(row['source_id'],dict(selected_platform=selected,
            metrics_in_scope=0,metrics_outside_scope=0,unclassified_platform_metrics=0))
        scope=row.get('scope') or {}
        names=[scope.get(key) for key in ('application','application_name','app_name','thread_name')]
        if selected=='guest' and any(is_container_infrastructure(name) for name in names if name):
            summary['metrics_outside_scope']+=1
            continue
        actual=aliases.get((row.get('scope') or {}).get('platform'))
        if selected not in ('all','auto') and actual is not None and actual != ('aosp' if selected=='guest' else selected):
            summary['metrics_outside_scope']+=1
            continue
        kept.append(row)
        summary['metrics_in_scope']+=1
        if actual is None:summary['unclassified_platform_metrics']+=1
    return kept, summaries
