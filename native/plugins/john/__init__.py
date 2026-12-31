"""John business features for native Hermes; no transport or agent loop."""


def register(ctx):
    from .cron_notices import install as install_cron_notices
    install_cron_notices()
    from .shared_delivery import drop_imitated_label, install, keep_labels_out_of_replies
    install()
    ctx.register_hook('transform_llm_output', drop_imitated_label)
    ctx.register_middleware('llm_execution', keep_labels_out_of_replies)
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
    from .loop_guard import install_loop_guard
    register_tools(ctx)
    install_loop_guard()
    from .permission_gate import register as register_permission_gate
    register_permission_gate(ctx)
    from .workflow_tool import register as register_workflow
    register_workflow(ctx)
    ctx.register_tts_provider(FishVoice())
    ctx.register_transcription_provider(JohnWhisper())
    install_vision_resilience()
    register_attachments(ctx)
    from .workflow_dm import capture_workflow_dm, workflow_dm
    ctx.register_hook('pre_gateway_dispatch', capture_workflow_dm)
    ctx.register_hook('pre_gateway_dispatch', pre_gateway_dispatch)
    from .outbound_wa import admit_wa
    ctx.register_hook('post_gateway_admission', admit_wa)
    ctx.register_hook('post_gateway_admission', workflow_dm)
    from .quick_lists import quick_lists
    ctx.register_hook('post_gateway_admission', quick_lists)
