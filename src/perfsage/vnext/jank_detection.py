"""Shared input or saved-result helpers; native units own analysis decisions."""

import math

import re

JANK_MODES=('jank_event_sync','trace_marker','frame_duration','frame_interval','present_fence','external')


DEFAULT_JANK_FRAME_PERIOD_MS = 16.6
JANK_DETECTION_VERSION='jank-detection/12-jank-marker-render-window'


def validate_config(value):
    value=dict(value or {})
    mode=str(value.get('mode') or 'external').strip()
    if mode not in JANK_MODES:
        raise ValueError('jank_detection.mode must be one of '+', '.join(JANK_MODES))
    value['mode']=mode
    radar=value.get('radar_frames_gt')
    if radar is None:
        value.pop('radar_frames_gt',None)
    else:
        if mode!='jank_event_sync':
            raise ValueError('jank_detection.radar_frames_gt is only supported in jank_event_sync mode')
        if isinstance(radar,bool) or not isinstance(radar,int) or not 0<=radar<=9223372036854775807:
            raise ValueError('jank_detection.radar_frames_gt must be a nonnegative int64 integer')
        if 'jank_frames_gt' in value and (type(value['jank_frames_gt']) is not int or value['jank_frames_gt']!=radar):
            raise ValueError('jank_detection.radar_frames_gt conflicts with jank_frames_gt')
        value['jank_frames_gt']=radar
    if mode=='jank_event_sync':
        threshold=value.get('jank_frames_gt',6)
        if isinstance(threshold,bool) or not isinstance(threshold,int) or threshold<0:
            raise ValueError('jank_detection.jank_frames_gt must be a nonnegative integer')
        period=value.get('jank_frame_period_ms',DEFAULT_JANK_FRAME_PERIOD_MS)
        if (isinstance(period,bool) or not isinstance(period,(int,float)) or
                not math.isfinite(period) or period<=0):
            raise ValueError('jank_detection.jank_frame_period_ms must be a positive finite number')
        value.update(jank_frames_gt=threshold,jank_frame_period_ms=period)
    if mode=='trace_marker':
        marker=dict(value.get('marker') or {})
        name=marker.get('name')
        if not isinstance(name,str) or not name.strip():
            raise ValueError('jank_detection.marker.name: required for trace_marker')
        marker['name']=name.strip()
        marker.setdefault('match','exact');marker.setdefault('rule','occurrence')
        if marker['match'] not in ('exact','prefix'):
            raise ValueError('jank_detection.marker.match: expected exact or prefix')
        if marker['rule'] not in ('occurrence','positive_field','duration'):
            raise ValueError('jank_detection.marker.rule: expected occurrence, positive_field or duration')
        if marker['rule']=='positive_field':
            field=marker.get('field')
            if not isinstance(field,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',field):
                raise ValueError('jank_detection.marker.field: required field name')
        if marker['rule']=='duration':
            threshold=marker.get('threshold_ms')
            if (isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or
                    not math.isfinite(threshold) or threshold<=0):
                raise ValueError('jank_detection.marker.threshold_ms: required positive finite number')
        value['marker']=marker
    refresh=value.get('refresh_hz',60.0)
    if isinstance(refresh,bool) or not isinstance(refresh,(int,float)) or not 0<float(refresh)<=1000:
        raise ValueError('jank_detection.refresh_hz must be a positive number')
    value['refresh_hz']=float(refresh)
    for name in ('frame_duration_ms','frame_interval_ms','fence_gap_ms'):
        threshold=value.get(name)
        if threshold is not None:
            if isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or float(threshold)<=0:
                raise ValueError('jank_detection.%s must be a positive number or null' % name)
            value[name]=float(threshold)
    fence_rate=value.get('fence_refresh_hz')
    if fence_rate is not None:
        if isinstance(fence_rate,bool) or not isinstance(fence_rate,(int,float)) or not 0<float(fence_rate)<=1000:
            raise ValueError('jank_detection.fence_refresh_hz must be a positive number or null')
        value['fence_refresh_hz']=float(fence_rate)
    tolerance=value.get('fence_period_tolerance',.20)
    if isinstance(tolerance,bool) or not isinstance(tolerance,(int,float)) or not 0<=float(tolerance)<=.5:
        raise ValueError('jank_detection.fence_period_tolerance must be between 0 and 0.5')
    value['fence_period_tolerance']=float(tolerance)
    return value
