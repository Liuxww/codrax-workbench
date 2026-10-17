from perfsage.vnext.catalog import Catalog


def issue(identity='history',rule='rules/1'):
    return dict(id=identity,mechanism='function_load',function='draw',status='supported',affected_metric_count=1,
        members=['old-observation'],history_identity=dict(platform='aosp',application='app',
        metric_definition={'id':'duration','revision':'1'},object='draw',rule_version=rule))


def observation(identity='new'):
    return dict(observation_id=identity,side='target',scope={'platform':'aosp','application':'app'},
        metric_definition_id='duration',definition_revision='1')








