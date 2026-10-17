









def facts():
    def s(id,tid,a,b,name,parent=None):
        return dict(id=id,thread_id=tid,start_us=a,end_us=b,name=name,parent_id=parent)
    return dict(slices=[
        s('owner',1,10,11,'H:RSUniRender::QuickPrepare:[photos0] nodeId[123] pid[42]'),
        s('render',2,20,40,'H:Render vsyncId:3750'),
        s('draw',2,25,30,'H:RSSurfaceRenderNodeDrawable::OnDraw[photos0](0,0), id:123','render'),
        s('commit',3,42,50,'H:CommitLayers rate:60,vsyncId:3750,size:3'),
        s('repaint',3,43,49,'H:Repaint','commit'),
        s('fence',3,44,45,'H:PresentFence_0 1202','repaint'),
        s('wait',4,45,60,'H:Waiting for PresentFence_0 1202'),
        s('unrelated',4,40,46,'H:Waiting for PresentFence_0 1201')])
















