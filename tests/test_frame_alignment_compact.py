"""The compact DP must visit the original search space, not prune evidence."""
import math
import random

import pytest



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


