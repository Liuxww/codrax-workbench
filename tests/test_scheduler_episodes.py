import random

from perfsage.scheduler_episodes import ClosedEpisodeIndex


def test_candidates_match_original_full_scan_with_consumption_and_boundaries():
    rng=random.Random(824)
    rows=[(rng.randrange(-5_000_000,5_000_000),rng.randrange(-5_000_000,5_000_000),
           rng.choice(('d','sleep')),i,i+1) for i in range(400)]
    rows.extend([(0,1_000_000,'d',1,2),(1_000_000,2_000_000,'d',2,3)])
    index=ClosedEpisodeIndex(rows,'d')
    available={i for i,row in enumerate(rows) if row[2]=='d'}
    for stamp in [-1_000_000,0,1_000_000,2_000_000]+[rng.randrange(-6_000_000,6_000_000) for _ in range(100)]:
        expected={i for i in available if rows[i][0]<=stamp<rows[i][1]
                  or abs(stamp-rows[i][0])<=1_000_000}
        assert index.candidates(available,stamp,1_000_000)==expected
        if expected:available.remove(min(expected))


def test_exact_duplicate_episode_ties_keep_original_available_set_choice():
    rows=[(i,i+1,'sleep',i,i) for i in range(200)]
    rows.extend([(40,41,'sleep',0,0)]*4)
    index=ClosedEpisodeIndex(rows,'sleep')
    available=set(range(len(rows)))
    for a,b in [(40,41)]*6+[(199,200),(99,100),(-1,0)]:
        expected=next((i for i in available if rows[i][:2]==(a,b)),None)
        assert index.take_exact(available,a,b)==expected
        if expected is not None:assert expected not in available
