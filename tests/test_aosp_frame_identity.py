from perfsage.aosp_frame_identity import same_frame


def test_numbered_identity_not_nearest_time():
    assert same_frame('Choreographer#doFrame 123','DrawFrames 123')
    assert same_frame('doFrame 123','syncAndDrawFrame 123')
    assert not same_frame('Choreographer#doFrame 123','DrawFrames 124')
    assert not same_frame('Choreographer#doFrame 123','DrawFrame')




