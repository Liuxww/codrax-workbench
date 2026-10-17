from perfsage.vnext.catalog import Catalog


def context():return dict(evidence_ids=['ev'],evidence_snapshot='snapshot',constraints={})


def proposal(ctx,tool='query',**extra):
    return dict(schema_version='investigation-decision/1',context_revision=ctx['context_revision'],
                action='query',tool_id=tool,arguments={'thread_id':10},evidence_refs=['ev'],**extra)












