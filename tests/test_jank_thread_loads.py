

def sample(side,key,value,jank=True,name='system / Worker'):
    return dict(side=side,frame_key=key,is_jank=jank,available=['load'],
                values=[dict(kind='load',name=name,value=value)] if value is not None else [])






