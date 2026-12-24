"""Optional single-agent operation evidence gathering for controlled comparisons."""
import json

from deepagents import create_deep_agent
from langchain.agents.middleware import wrap_model_call, wrap_tool_call
from langchain_core.messages import ToolMessage


def build_operation_agent(model, prompt, tools, evidence, check, *, autonomous=False):
    """Share the operation's tool allowance and keep the SDK inside the evidence boundary."""
    remaining = 5
    required = None
    if autonomous:
        # Pool the same five calls per eligible pair review into this single session.
        frames = evidence.get('frame_count_balance', {}).get('target_frames', ())
        remaining += 5 * sum(f['status'] == 'normal' and bool(f['groups']) for f in frames)
    elif 'inspect_pair_window' in tools:
        required = 'inspect_pair_window'
    elif 'scan_difference_scope' in tools and (evidence.get('evidence_lookup') or {}).get(
            'unscanned_target_points_without_saved_baseline'):
        required = 'scan_difference_scope'

    @wrap_model_call
    async def operation_tools(request, handler):
        check()
        if not remaining:
            return await handler(request.override(tools=[], model_settings={'response_format': {'type': 'json_object'}}))
        if required:
            return await handler(request.override(tools=[tools[required]], tool_choice='required'))
        return await handler(request.override(tools=list(tools.values())))

    @wrap_tool_call
    async def operation_budget(request, handler):
        nonlocal remaining, required
        check()
        call = request.tool_call
        name = call['name']
        if not remaining or name not in tools or (required and name != required):
            return ToolMessage(content=json.dumps({'status': 'tool_limit' if not remaining else 'not_admitted',
                                                   'next_tool': required}), tool_call_id=call['id'])
        remaining -= 1
        result = await handler(request)
        if autonomous or result.status == 'error':
            return result
        data = json.loads(result.content)
        if name == 'scan_difference_scope':
            required = 'select_scope_frames' if 'select_scope_frames' in tools else None
        elif name == 'inspect_pair_window' or (name == 'select_scope_frames' and data.get('status') == 'selected'):
            required = None
        if data.get('required_scope_scan') and 'scan_difference_scope' in tools:
            required = 'scan_difference_scope'
        if required:
            remaining = max(remaining, 1)
        return result

    return create_deep_agent(model=model, tools=list(tools.values()), system_prompt=prompt,
                             subagents=[], middleware=[operation_tools, operation_budget]).with_config(
                                 max_concurrency=1)
