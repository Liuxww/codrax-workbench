from html.parser import HTMLParser
import json



class ProblemVisibility(HTMLParser):
    def __init__(self):
        super().__init__()
        self.details=[]
        self.visible=[]
        self.folded=[]
        self.visible_text=[]
        self.folded_text=[]

    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='details': self.details.append('open' in attrs)
        if 'data-problem-title' in attrs:
            bucket=self.folded if False in self.details else self.visible
            bucket.append(attrs['data-problem-title'])

    def handle_endtag(self,tag):
        if tag=='details': self.details.pop()

    def handle_data(self,data):
        bucket=self.folded_text if False in self.details else self.visible_text
        bucket.append(data)


def findings():
    return [dict(problem_id='issue-'+str(n),title='Work-'+str(n),result_type='root_cause',
                 scope={'app_name':'app','test_scene_name':'case','operation_ordinal':1},
                 impact={'affected_frames':n,'affected_frame_keys':['t::1']}) for n in range(1,9)]








class TablePages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables=[]
        self.in_body=False
        self.row=None

    def handle_starttag(self,tag,attrs):
        if tag=='table': self.tables.append([])
        if tag=='tbody': self.in_body=True
        if tag=='tr' and self.in_body:
            self.row={'hidden':'hidden' in dict(attrs),'text':[]}

    def handle_data(self,data):
        if self.row is not None: self.row['text'].append(data)

    def handle_endtag(self,tag):
        if tag=='tr' and self.row is not None:
            self.tables[-1].append(self.row)
            self.row=None
        if tag=='tbody': self.in_body=False






