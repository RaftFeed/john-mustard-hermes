"""John business features for native Hermes; no transport or agent loop."""


def register(ctx):
    from .tools import register_tools
    from .inbound import pre_gateway_dispatch
    register_tools(ctx)
    ctx.register_hook('pre_gateway_dispatch', pre_gateway_dispatch)
