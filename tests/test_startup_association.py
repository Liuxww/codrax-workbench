from test_startup_auto import _line


def launch(app='com.app',time=200):
    return dict(application_name=app,start_us=50,activation_us=time,first_frame_us=300,
                milestone_evidence=dict(start='application_lifecycle_start_not_input_up'))


def click(time=100,**kw):
    return dict(time_us=time,thread_id=1,process_id=1,source='harmony_desktop_UP',**kw)


















