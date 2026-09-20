from perfsage.jank_delta import reconcile_jank_delta


def data():
    return dict(target_jank_keys={'t::new','t::both','t::unknown'},
        baseline_jank=[{'trace_path_id':'b','function_name':n} for n in ('both','fixed','unknown')],
        target_by_key={f't::{n}':{} for n in ('new','both','fixed','unknown')},
        baseline_by_key={f'b::{n}':{} for n in ('new','both','fixed','unknown')},
        matches={f't::{n}':{'baseline_frame_key':f'b::{n}','quality':'high'} for n in ('new','both','fixed')})


def test_exact_ledger_and_overlapping_evidence_are_not_causal_counts():
    problems=[{'impact':{'affected_frame_keys':['t::new','t::both'],
                         'benefit_frame_keys':['t::new']}} for _ in range(2)]
    ledger=reconcile_jank_delta(data(),problems)
    assert ledger['target_coverage_complete'] and ledger['net_delta']==0
    assert ledger['counts']==dict(new=1,persistent=1,unmatched_target=1)
    assert {r['target_frame_key'] for r in ledger['rows']}==data()['target_jank_keys']
    assert all('delta' not in r for r in ledger['rows'])
    assert ledger['supported_new_frame_keys']==['t::new']
    assert all(p['increment_relation']['causal_claim'] is False for p in problems)


def test_non_unique_and_weak_matches_never_claim_new_or_improved():
    d=data()
    d['matches']['t::unknown']={'baseline_frame_key':'b::new','quality':'high'}
    d['matches']['t::fixed']['quality']='medium'
    ledger=reconcile_jank_delta(d,[])
    assert ledger['target_coverage_complete']
    assert ledger['counts'].get('new',0)==0
    assert ledger['counts'].get('improved',0)==0


def test_missing_contribution_keeps_impact_without_supported_increment():
    p={'impact':{'affected_frame_keys':['t::new']}}
    ledger=reconcile_jank_delta(data(),[p])
    assert p['increment_relation']['new_frame_keys']==['t::new']
    assert ledger['unsupported_new_frame_keys']==['t::new']


def test_baseline_only_jank_changes_totals_not_target_matching_rows():
    d=data()
    before=reconcile_jank_delta(d,[])
    d['baseline_jank'].append({'trace_path_id':'b','function_name':'extra'})
    after=reconcile_jank_delta(d,[])
    assert after['rows']==before['rows']
    assert after['net_delta']==before['net_delta']-1


def test_matching_summary_is_optional_target_only_detail():
    from perfsage.scoped_preview import jank_reconciliation
    result={'jank_delta':reconcile_jank_delta(data(),[])}
    sides={side:[{'trace_id':prefix,'frame_id':n} for n in ('new','both','fixed','unknown')]
           for side,prefix in (('target','t'),('baseline','b'))}
    html=jank_reconciliation([result],sides)
    assert '<details' in html and '目标丢帧匹配情况' in html
    assert '基线未匹配' not in html and '已优化' not in html and '丢帧差值构成' not in html
