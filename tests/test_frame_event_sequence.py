

def prepared(name, tokens):
    return dict(frame={'function_name':name},sequence=tokens,
                vectors={'main':{n[1]:1 for n in tokens if n[0]=='main'},'main_context':{},'render':{},'render_context':{}})












