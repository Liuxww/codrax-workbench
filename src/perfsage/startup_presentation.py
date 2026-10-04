"""Correlate Harmony surface draws to presentation using recorded identifiers.

The boundary is the observed fence wait end, not a fabricated hardware signal
timestamp. No nearest-time fence substitution is permitted.
"""
import re
from bisect import bisect_left


class HarmonyPresentationIndex:
    def __init__(self, facts):
        slices = facts.get('slices') or []
        self.by_id = {str(s['id']): s for s in slices if s.get('id') is not None}
        self.nodes = {}
        self.draws = {}
        self.commits = {}
        self.fences = {}
        self.waits = {}
        for s in slices:
            name = s['name']
            owner = re.search(r'QuickPrepare:.*?nodeId\[(\d+)\].*?pid\[(\d+)\]', name)
            if owner:
                self.nodes.setdefault(int(owner[2]), set()).add(owner[1])
            draw = re.search(r'RSSurfaceRenderNodeDrawable::OnDraw\[.*?\].*?\bid:(\d+)', name)
            if draw:
                self.draws.setdefault(draw[1], []).append(s)
            commit = re.search(r'CommitLayers\b.*?vsyncId:(\d+)', name)
            if commit:
                self.commits.setdefault(commit[1], []).append(s)
            fence = re.search(r'(?:^|:)PresentFence_(\d+)\s+(\d+)\b', name)
            if fence:
                self.fences.setdefault((fence[1], fence[2]), []).append(s)
            wait = re.search(r'Waiting for PresentFence_(\d+)\s+(\d+)\b', name)
            if wait:
                self.waits.setdefault((wait[1], wait[2]), []).append(s)
        self.commit_fences = {}
        for key, spans in self.fences.items():
            for span in spans:
                commit = next((p for p in self.ancestors(span) if 'CommitLayers' in p['name']), None)
                if commit is not None:
                    self.commit_fences.setdefault(str(commit.get('id')), []).append((key, span))
        for rows in self.draws.values():
            rows.sort(key=lambda s: s['start_us'])
        self.draw_starts = {node: [s['start_us'] for s in rows] for node, rows in self.draws.items()}

    def ancestors(self, span):
        seen = set()
        while span.get('parent_id') is not None:
            key = str(span['parent_id'])
            if key in seen or key not in self.by_id:
                break
            seen.add(key)
            parent = self.by_id[key]
            if parent['start_us'] > span['start_us'] or parent['end_us'] < span['end_us']:
                break
            yield parent
            span = parent

    def first(self, pid, start, end):
        candidates = []
        for node in self.nodes.get(pid, ()):
            rows = self.draws.get(node, [])
            offset = bisect_left(self.draw_starts.get(node, []), start)
            for draw in rows[offset:]:
                if draw['start_us'] >= end:
                    break
                if draw.get('incomplete'):
                    continue
                render = next((p for p in self.ancestors(draw)
                               if re.search(r'\bRender vsyncId:', p['name'])), None)
                if render is None:
                    continue
                vsync = re.search(r'vsyncId:(\d+)', render['name'])[1]
                for commit in self.commits.get(vsync, []):
                    if commit.get('incomplete') or commit['start_us'] < render['start_us'] or commit['start_us'] >= end:
                        continue
                    for key, fence in self.commit_fences.get(str(commit.get('id')), []):
                        waits = [w for w in self.waits.get(key, [])
                                 if not w.get('incomplete') and not fence.get('incomplete')
                                 and fence['start_us'] <= w['start_us'] and w['end_us'] <= end]
                        if not waits:
                            continue
                        wait = min(waits, key=lambda s: s['start_us'])
                        candidates.append(dict(presentation_us=wait['end_us'],
                            timestamp_source='present_fence_wait_end', node_id=node, process_id=pid,
                            vsync_id=vsync, fence_display=key[0], fence_serial=key[1],
                            draw=draw, render=render, commit=commit, fence=fence, wait=wait))
        return min(candidates, key=lambda c: c['presentation_us']) if candidates else None
