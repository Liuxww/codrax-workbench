import logging


def record(message, level=logging.INFO):
    return logging.LogRecord('perfsage.pipeline',level,'',0,message,(),None)


