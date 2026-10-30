"""John business features for native Hermes; no transport or agent loop."""


def register(ctx):
    from .tools import register_tools
    register_tools(ctx)
