"""Shared workbench decision loop. Each entry supplies its own authorized tools."""


def build_agent(factory, model, instructions, tools, *, model_limit, tool_limit,
                checks=(), observers=(), **options):
    from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware

    # After-model hooks run in reverse order. Account for a rejected answer too.
    return factory(model=model, tools=tools, system_prompt=instructions, middleware=[
        *checks,
        ModelCallLimitMiddleware(run_limit=model_limit, exit_behavior='error'),
        ToolCallLimitMiddleware(run_limit=tool_limit, exit_behavior='continue'),
        *observers,
    ], **options)
