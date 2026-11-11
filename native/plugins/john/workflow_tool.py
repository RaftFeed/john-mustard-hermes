"""Small owner-DM interface. Native cron, not the secretary turn, runs workers."""

import json
import hashlib
from pathlib import Path

SCHEMA = {
    'name': 'john_workflow',
    'description': 'Owner DM only: persist technical jobs, query evidence, steer existing jobs, explicitly resume reconciled interrupted jobs or cancel stopped jobs. Never use for personal tasks/agenda. No recipient override.',
    'parameters': {'type': 'object', 'additionalProperties': False,
        'properties': {'action': {'type': 'string', 'enum': ['start', 'status', 'steer', 'resume', 'cancel']},
                       'id': {'type': 'string'}, 'title': {'type': 'string'}, 'instructions': {'type': 'string'}},
        'required': ['action']}}


def execute(args, *, read_session=None, read_config=None, home=None, dispatch=None):
    from .identity import resolve_caller
    from .workflow import Workflow
    if read_session is None:
        from gateway.session_context import get_session_env
        read_session = get_session_env
    if read_config is None:
        from agent.secret_scope import get_secret
        read_config = get_secret
    try:
        caller = resolve_caller(read_session, read_config('JOHN_OWNER_IDS', '') or '')
        caller.require_owner()
        if not isinstance(args, dict) or args.keys() - SCHEMA['parameters']['properties'].keys():
            raise ValueError('Argumen workflow tidak valid.')
        if any(not isinstance(value, str) for value in args.values()):
            raise ValueError('Field workflow harus berupa teks.')
        action = args.get('action')
        if action not in SCHEMA['parameters']['properties']['action']['enum']:
            raise ValueError('Aksi workflow tidak valid.')
        if home is None:
            from hermes_constants import get_hermes_home
            home = get_hermes_home()
        home = Path(home)
        workflow = Workflow(home / 'runtime/john-workflow.db')
        try:
            if action == 'status':
                result = workflow.list(caller)
                if args.get('id'):
                    result = workflow.decode(workflow.owned(caller, args['id']))
            elif action == 'start':
                message = read_session('HERMES_SESSION_MESSAGE_ID', '')
                if not message:
                    raise PermissionError('ID pesan transport diperlukan untuk deduplikasi.')
                result = workflow.enqueue(caller, caller.chat_id + ':' + message,
                    args.get('title', ''), args.get('instructions', ''))
                # Persist queue before schedule: a scheduling failure must not
                # lose work or turn a retry into a second job.
                from .identity import Caller
                ensure_supervisor(home, Caller(result['origin'], caller.aliases, True), dispatch)
            else:
                result = workflow.control(caller, args.get('id'), action, args.get('instructions', ''))
            return json.dumps({'ok': True, 'result': result}, ensure_ascii=False)
        finally:
            workflow.close()
    except (ValueError, PermissionError, LookupError, RuntimeError, OSError) as error:
        return json.dumps({'ok': False, 'error_type': type(error).__name__,
                           'error': 'Workflow belum berhasil; periksa status sebelum mengulang.'}, ensure_ascii=False)


def ensure_supervisor(home, caller, dispatch):
    from .jobs import TaskCron
    from .locks import exclusive_lock
    if dispatch is None:
        from .tools import dispatch_business_cron
        dispatch = dispatch_business_cron
    cron = TaskCron(None, home, dispatch)
    with exclusive_lock(home / 'runtime/workflow-cron.lock'):
        jobs = cron.call({'action': 'list', 'include_disabled': True}).get('jobs', [])
        origin_key = hashlib.sha256(caller.chat_id.encode()).hexdigest()[:16]
        name = 'john-owner-workflow-supervisor-' + origin_key
        matches = [job for job in jobs if job.get('name') == name]
        if len(matches) > 1:
            raise RuntimeError('Duplicate supervisor jobs.')
        if matches:
            if not matches[0].get('enabled', True):
                raise RuntimeError('Supervisor paused; operator reconciliation required.')
            return
        scripts = home / 'scripts'
        scripts.mkdir(parents=True, exist_ok=True, mode=0o700)
        script = scripts / ('john-workflow-supervisor-' + origin_key + '.py')
        script.write_text('import sys\n' + f'sys.path.insert(0, {str(home / "plugins")!r})\n' +
                          'from john.workflow_supervisor import tick\n' +
                          f'print(tick({str(home)!r}, {caller.chat_id!r}), end="")\n')
        script.chmod(0o600)
        from .workflow_supervisor import policy
        cron.call({'action': 'create', 'name': name, 'schedule': policy(home)['supervisor_schedule'],
                   'script': script.name, 'no_agent': True,
                   'deliver': 'whatsapp:' + caller.chat_id})


def register(ctx):
    ctx.register_tool(name=SCHEMA['name'], toolset='john', schema=SCHEMA,
                      handler=execute, description=SCHEMA['description'])
