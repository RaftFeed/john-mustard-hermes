"""Inspect/reconcile stopped technical jobs; explicit operator evidence only.

Run with the existing dependency interpreter and pinned Hermes source, outside
the gateway. This command never starts, resumes or republishes a mutation.
"""

import argparse
import json
import os
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, required=True)
    parser.add_argument('--id', required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--finish', action='store_true')
    args = parser.parse_args()
    from host_runtime import verify_source
    source = verify_source(os.environ['JOHN_HERMES_SOURCE'])
    sys.path.insert(0, str(source))
    import hermes_bootstrap
    sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
    from john.workflow import Workflow
    from john.workflow_supervisor import unit_alive, policy
    from john.workflow_verify import verify
    from john.locks import exclusive_lock
    home = args.home.resolve(strict=True)
    evidence = json.loads(args.evidence.read_text())
    if not isinstance(evidence, dict) or evidence.get('uncertain_effects') is not False:
        raise ValueError('Explicit reconciliation of prior effects is required.')
    with exclusive_lock(home / 'runtime/workflow-supervisor.lock'):
        workflow = Workflow(home / 'runtime/john-workflow.db')
        try:
            row = workflow.db.execute('SELECT * FROM john_workflow WHERE task_id=?', (args.id,)).fetchone()
            if not row or (row['unit'] and unit_alive(row['unit'])):
                raise ValueError('Worker absent or still alive; cannot reconcile.')
            evidence['worker_stopped'] = True
            if args.finish:
                # Supplied JSON (including worker result.json) is never authority
                # for completion. Re-run the same independent gates as cron.
                evidence = verify(home / 'runtime/engineering' / args.id / 'worktree',
                                  home, policy(home))
                from john.workflow_supervisor import john_review
                if (not evidence.get('acceptance_verified') or row['judge']
                        or not john_review(workflow, home, home / 'runtime/engineering', row, policy(home), evidence)):
                    raise ValueError('Verified candidate and John audit required. Judge jobs must use supervisor.')
                workflow.finish(args.id, evidence)
            else:
                workflow.reconcile(args.id, evidence)
            print(json.dumps({'id': args.id, 'state': 'completed' if args.finish else 'waiting_explicit_resume'}))
        finally:
            workflow.close()


if __name__ == '__main__':
    main()
