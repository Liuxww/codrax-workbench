"""All paired janks are investigated before difference witnesses."""
import re

from test_native_frame_difference import trace
from test_native_frame_matching_parity import _native


def _population(path, scratch, duration):
    chunks=[]
    for index in range(6):
        name=('Alpha','Beta','Gamma','Delta','Epsilon','Zeta')[index]
        trace(scratch,duration=duration,work=[(1.001,1.003,'BusinessPaint'+name)],
              switches=[(1.005,100,200,'S',120),(1.035,200,100,'S',120)])
        text=scratch.read_text(encoding='utf-8')
        # Repeated business frames retain their own original marker IDs and
        # scheduler episodes; only the synthetic recording time is translated.
        text=text.replace('Choreographer#doFrame 41','Choreographer#doFrame %d'%(41+index))
        text=re.sub(r'(\.\.\.\. )(\d+\.\d+)(:)',
                    lambda match:match[1]+'%.9f'%(float(match[2])+index)+match[3],text)
        chunks.append(text)
    path.write_text(''.join(chunks),encoding='utf-8')


def test_low_intensity_paired_sleep_population_is_deep_without_sampling(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'markers.sqlite'))
    target,baseline=tmp_path/'target.ftrace',tmp_path/'baseline.ftrace'
    _population(target,tmp_path/'one.ftrace',.08)
    _population(baseline,tmp_path/'one.ftrace',.04)
    result=_native(tmp_path,target,baseline,config_overrides={
        'analysis_intensity':'low',
        'iterative_analysis':{'max_rounds':3,'max_representatives_per_group':1,
                              'max_residual_representatives_per_branch':1,
                              'max_normal_control_frames_per_source':16,
                              'cross_frame_validation':{'max_normal_hit_rate':.2,
                                                       'min_control_frames':5,'min_relative_risk':2.0}}})
    paired=[row for row in result['findings'] if row.get('side')=='target'
            and row.get('comparison',{}).get('frame_match',{}).get('status') in ('baseline_jank','baseline_normal')]
    assert len(paired)==6
    assert all(row["analysis_depth"]=="deep" for row in paired)
    assert all(row['primary_conclusion'] for row in paired)
    assert all(row['comparison']['investigation']['schema']=='native-frame-difference/1' for row in paired)
