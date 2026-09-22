"""The compact DP must visit the original search space, not prune evidence."""
import math
import random

import pytest

from perfsage.frame_alignment import MonotoneFrameAligner


def reference_alignment(n, m, pair_score, band_width=8, gap_penalty=-1.25):
    """Original tuple/dictionary implementation, kept as an equivalence oracle."""
    band = max(band_width, abs(n - m) + 8)
    scores, moves = {(0, 0): 0.0}, {}
    visits = []
    for i in range(n + 1):
        center = int(round(i * m / n)) if n else 0
        for j in range(max(0, center - band), min(m, center + band) + 1):
            if i == j == 0:
                continue
            candidates = []
            if i and j and (i - 1, j - 1) in scores:
                visits.append((i - 1, j - 1))
                candidates.append((scores[(i - 1, j - 1)] + pair_score(i - 1, j - 1), "diag"))
            if i and (i - 1, j) in scores:
                candidates.append((scores[(i - 1, j)] + gap_penalty, "up"))
            if j and (i, j - 1) in scores:
                candidates.append((scores[(i, j - 1)] + gap_penalty, "left"))
            if candidates:
                scores[(i, j)], moves[(i, j)] = max(candidates,
                    key=lambda item: (item[0], {"diag": 2, "up": 1, "left": 0}[item[1]]))
    pairs = []
    i, j = n, m
    while i or j:
        move = moves.get((i, j), "")
        if move == "diag":
            if pair_score(i - 1, j - 1) >= .25:
                pairs.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif move == "up":
            i -= 1
        elif move == "left":
            j -= 1
        else:
            break
    return list(reversed(pairs)), visits


@pytest.mark.parametrize("n,m", [(0, 0), (0, 7), (7, 0), (1, 1), (3, 5),
                                   (24, 24), (51, 48), (48, 51), (37, 5), (5, 37)])
@pytest.mark.parametrize("kind", ["random", "tie", "forbidden"])
def test_compact_dp_preserves_scores_tie_order_and_every_candidate(n, m, kind):
    rng = random.Random(1234)
    scores = [[rng.choice([-math.inf, -4, -2.5, -1.25, 0, .5, 1.5, 3, 8])
               if kind == "random" else (-math.inf if kind == "forbidden" else 0)
               for _ in range(m)] for _ in range(n)]
    # Tie path includes the -2.5 score tied with two gap penalties.
    if kind == "tie":
        scores = [[-2.5 if (i + j) % 3 else 2.5 for j in range(m)] for i in range(n)]
    expected, visits = reference_alignment(n, m, lambda i, j: scores[i][j])
    actual_visits = []

    def score_only(target, baseline, *_):
        i, j = target["index"], baseline["index"]
        actual_visits.append((i, j))
        return scores[i][j]

    def score(target, baseline, *_):
        return scores[target["index"]][baseline["index"]], ["unchanged"]

    def rows(size, side):
        return [dict(index=i, trace_path_id=side, function_name=str(i),
                     kernel_time=i * 16667, function_cost=10) for i in range(size)]

    result = MonotoneFrameAligner(band_width=8, pair_scorer=score,
        pair_score_only=score_only).align(rows(n, "target"), rows(m, "baseline"))
    assert [(p["target_index"], p["baseline_index"]) for p in result["matches"]] == expected
    assert actual_visits == visits
    assert all(p["score"] == round(scores[p["target_index"]][p["baseline_index"]], 4)
               and p["reasons"] == ["unchanged"] for p in result["matches"])
    assert len(result["unmatched_target_frame_keys"]) == n - len(expected)
    assert len(result["unmatched_baseline_frame_keys"]) == m - len(expected)
