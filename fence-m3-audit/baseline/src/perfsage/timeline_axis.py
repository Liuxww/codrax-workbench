"""Display-only broken time axis; timestamps and analysis windows stay unchanged."""
from bisect import bisect_right
from collections import defaultdict


class TimeAxis:
    def __init__(self, start, end, intervals, left=105, width=820):
        self.start, self.end = start, max(start + .001, end)
        self.left, self.width = left, width
        occupied = []
        for low, high in sorted(intervals):
            if high < start or low > end:
                continue
            low, high = max(start, low - 20), min(end, high + 20)
            if occupied and low <= occupied[-1][1]:
                occupied[-1][1] = max(occupied[-1][1], high)
            else:
                occupied.append([low, high])
        gaps = []
        cursor = start
        for low, high in occupied:
            if low - cursor >= 500:
                gaps.append((cursor, low))
            cursor = high
        if occupied and end - cursor >= 500:
            gaps.append((cursor, end))
        self.gaps = gaps
        gap_width = min(24, width * .2 / len(gaps)) if gaps else 0
        retained = self.end - start - sum(b-a for a,b in gaps)
        scale = (width - gap_width * len(gaps)) / max(retained, .001)
        self.segments = []
        cursor, x = start, left
        for low, high in gaps:
            if low > cursor:
                next_x = x + (low-cursor)*scale
                self.segments.append((cursor, low, x, next_x, False))
                x = next_x
            self.segments.append((low, high, x, x+gap_width, True))
            cursor, x = high, x+gap_width
        if cursor < self.end:
            self.segments.append((cursor, self.end, x, left+width, False))
        self.ends = [s[1] for s in self.segments]

    def segment(self, stamp):
        return min(bisect_right(self.ends, stamp), len(self.segments)-1)

    def x(self, stamp):
        stamp = max(self.start, min(self.end, stamp))
        a,b,x,y,_ = self.segments[self.segment(stamp)]
        return x+(y-x)*(stamp-a)/max(.001,b-a)

    def buckets(self, rows, origin=0, count=80):
        output=defaultdict(list)
        for row in rows:
            stamp=row['_t']-origin
            bucket=max(0,min(count-1,int((self.x(stamp)-self.left)*count/self.width)))
            output[(self.segment(stamp),bucket)].append(row)
        return output

    def ticks(self, y):
        labels=[]
        for i in range(5):
            pixel=self.left+self.width*i/4
            segment=next((s for s in self.segments if s[2]<=pixel<=s[3]),self.segments[-1])
            a,b,x,z,folded=segment
            if folded and i not in (0,4):
                continue
            stamp=a+(b-a)*(pixel-x)/max(.001,z-x)
            labels.append('<text x="%.2f" y="%d" fill="#64748b" font-size="12" text-anchor="%s">%.2f ms</text>' %
                          (pixel,y,'end' if i==4 else 'start',stamp))
        return ''.join(labels)

    def marks(self, top, bottom):
        output=''
        for index,(a,b,x,y,folded) in enumerate(s for s in self.segments if s[4]):
            mid=(x+y)/2
            hint='折叠 %.2f ms（%.2f～%.2f ms，无绘帧记录）' % (b-a,a,b)
            output+='<g class="timeline-axis-break" data-start-ms="%.3f" data-end-ms="%.3f"><title>%s</title>' % (a,b,hint)
            output+='<rect x="%.2f" y="%d" width="%.2f" height="%d" fill="white" fill-opacity=".88"/>' % (x,top,y-x,bottom-top)
            for line_y in (top+6,bottom-4):
                output+='<path d="M %.2f %d l 4 -6 m 2 6 l 4 -6" fill="none" stroke="#64748b" stroke-width="1.5"/>' % (mid-5,line_y)
            output+='</g>'
        return output

    def note(self):
        if not self.gaps:
            return ''
        ranges='；'.join('%.2f～%.2f ms：折叠 %.2f ms' % (a,b,b-a) for a,b in self.gaps)
        return '<p class="timeline-fold-note">断轴 // · '+ranges+'。刻度保留真实时间；折叠区间无绘帧记录。</p>'
