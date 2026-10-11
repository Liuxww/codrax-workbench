"""Explicit application-frame selection, independent of parser/container format."""
from ..startup_identity import is_container_infrastructure

PLATFORMS = ('all', 'aosp', 'harmony', 'guest')


def select_platform_metrics(metrics, platform='all'):
    if platform not in PLATFORMS:
        raise ValueError('frame_platform must be all, aosp, harmony or guest')
    if platform == 'all':
        return metrics, {}
    aliases={'aosp':'aosp','android':'aosp','harmony':'harmony','openharmony':'harmony'}
    kept, summaries = [], {}
    for row in metrics:
        if row.get('metric_kind') != 'jank':
            kept.append(row)
            continue
        summary=summaries.setdefault(row['source_id'],dict(selected_platform=platform,
            metrics_in_scope=0,metrics_outside_scope=0,unclassified_platform_metrics=0))
        scope=row.get('scope') or {}
        names=[scope.get(key) for key in ('application','application_name','app_name','thread_name')]
        if platform=='guest' and any(is_container_infrastructure(name) for name in names if name):
            summary['metrics_outside_scope']+=1
            continue
        actual=aliases.get((row.get('scope') or {}).get('platform'))
        if actual is not None and actual != ('aosp' if platform=='guest' else platform):
            summary['metrics_outside_scope']+=1
            continue
        kept.append(row)
        summary['metrics_in_scope']+=1
        if actual is None:summary['unclassified_platform_metrics']+=1
    return kept, summaries
