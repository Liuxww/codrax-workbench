"""Input validation for the native function candidate policy; no Trace parsing."""

FRAME_TOKENS=('frame','timeline','expected','actual','jank','deadline','vsync','choreographer',
              'render','draw','traversal','measure','layout','present','gpu','surface','compose',
              'uitaskscheduler::flushtask',
              'rsmainthread::processcommand','rsmainthread::docomposition',
              'rsmainthread::calcocclusion')


DEFAULT_FUNCTION_CANDIDATE_POLICY=dict(semantic_version='android-frame-names/1',
    match='contains_any',tokens=list(FRAME_TOKENS))


def validate_function_candidate_policy(value=None):
    policy=dict(DEFAULT_FUNCTION_CANDIDATE_POLICY if value is None else value)
    if policy.get('match')!='contains_any':
        raise ValueError('function candidate policy match must be contains_any')
    version=policy.get('semantic_version')
    tokens=policy.get('tokens')
    if not isinstance(version,str) or not version.strip():
        raise ValueError('function candidate policy semantic_version is required')
    if not isinstance(tokens,list) or not tokens or any(not isinstance(token,str) or not token.strip()
                                                        for token in tokens):
        raise ValueError('function candidate policy tokens must be a nonempty string array')
    policy['semantic_version']=version.strip()
    policy['tokens']=list(dict.fromkeys(token.strip().lower() for token in tokens))
    return policy

