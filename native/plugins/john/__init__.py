"""John business features for native Hermes; no transport or agent loop."""


def register(ctx):
    from .cron_notices import install as install_cron_notices
    install_cron_notices()
    from .shared_delivery import install
    install()
    from .group_context import install_group_observer, install_group_queue_policy
    install_group_observer()
    install_group_queue_policy()
    from .mentions import install_outbound_mentions, install_silence_guard
    install_outbound_mentions()
    install_silence_guard()
    from .tools import register_tools
    from .inbound import pre_gateway_dispatch
    from .speech import FishVoice
    from .stt import JohnWhisper
    from .attachments import install_vision_resilience, register as register_attachments
    register_tools(ctx)
    from .workflow_tool import register as register_workflow
    register_workflow(ctx)
    ctx.register_tts_provider(FishVoice())
    ctx.register_transcription_provider(JohnWhisper())
    install_vision_resilience()
    register_attachments(ctx)
    ctx.register_hook('pre_gateway_dispatch', pre_gateway_dispatch)
    from .quick_lists import quick_lists
    ctx.register_hook('post_gateway_admission', quick_lists)
