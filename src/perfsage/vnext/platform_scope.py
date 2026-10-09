"""Explicit application-frame selection, independent of parser/container format."""

PLATFORMS = ('all', 'aosp', 'harmony')


def select_platform_metrics(metrics, platform='all'):
    if platform not in PLATFORMS:
        raise ValueError('frame_platform must be all, aosp or harmony')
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
        actual=aliases.get((row.get('scope') or {}).get('platform'))
        if actual is not None and actual != platform:
            summary['metrics_outside_scope']+=1
            continue
        kept.append(row)
        summary['metrics_in_scope']+=1
        if actual is None:summary['unclassified_platform_metrics']+=1
    return kept, summaries
