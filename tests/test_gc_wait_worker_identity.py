"""Old paired GC roots must not be resumed under the new evidence contract."""
from perfsage.vnext import run_identity


def test_old_gc_conclusions_have_a_different_analysis_identity(monkeypatch):
    manifest=dict(sources=[],metrics=[])
    current=run_identity._analysis_fingerprint(manifest,'cpp')
    stable_id=run_identity.stable_id

    def previous_identity(kind,payload):
        implementation=dict(payload['implementation'],gc_wait_explanations='scoped-worker-evidence/1')
        return stable_id(kind,dict(payload,implementation=implementation))

    monkeypatch.setattr(run_identity,'stable_id',previous_identity)
    assert run_identity._analysis_fingerprint(manifest,'cpp')!=current
