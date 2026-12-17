"""One entry point for the restaurant experiment. Offline commands need only Python."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'analysis'))
from evidence import STUDY, verify_study

PRIMARY = STUDY / 'drafts/booking'
FOLLOWUP = STUDY / 'drafts/followup'
RESCORE = STUDY / 'scores'


def verify() -> None:
    """Check saved evidence and local invariants without rewriting any run files."""
    from followup_audit import audit
    from summarize_rescore import verify as verify_rescore

    bundle = verify_study()
    result = audit(FOLLOWUP)  # Includes the parent handoff and all source audits.
    summary, rescore = verify_rescore(RESCORE)
    if summary != json.loads((ROOT / 'figures/whole_message_scores.json').read_text()):
        raise ValueError('The published score summary differs from the recorded GPU rescore')
    from transcripts import render_all
    rendered = render_all()
    for name, text in rendered.items():
        if (ROOT / 'traces' / name).read_text() != text:
            raise ValueError(f'Stale readable transcript: {name}; run the traces command')
    tests = unittest.defaultTestLoader.discover(str(ROOT / 'tests'))
    if not unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful():
        raise SystemExit(1)
    print(json.dumps({'status': result['status'], 'source_cases': 4,
                      'histories': 20, 'drafts': summary['drafts'],
                      'fresh_scoring_passes': rescore['teacher_forced_passes'],
                      'readable_traces': len(rendered),
                      'raw_run_files_written': 0, 'evidence': bundle}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('verify', help='Check evidence, transcripts and tests; no GPU or writes')
    commands.add_parser('traces', help='Rebuild four readable transcripts from recorded outputs')
    commands.add_parser('viewer', help='Rebuild the self-contained HTML viewer')
    plot = commands.add_parser('plot', help='Regenerate figures from a verified rescore; no GPU')
    plot.add_argument('folder', nargs='?', type=Path, default=RESCORE)
    replay = commands.add_parser('replay', help='GPU: generate five histories for one case')
    replay.add_argument('case_id')
    replay.add_argument('output', type=Path)
    replay.add_argument('--source', type=Path, default=ROOT / 'data/scenarios.json')
    replay.add_argument('--max-new-tokens', type=int, default=1024)
    scale = commands.add_parser('scale', help='Prepare, run or audit the paired 20-case expansion')
    scale.add_argument('action', choices=['prepare', 'run', 'audit', 'summarize'])
    scale.add_argument('output', type=Path)
    scale.add_argument('--resume', action='store_true', help='Preserve started cases; run only untouched cases')
    baseline = commands.add_parser('baselines', help='Matched real-Qwen baselines on the same histories')
    baseline.add_argument('action', choices=['prepare','run','audit'])
    baseline.add_argument('parent', type=Path)
    baseline.add_argument('output', type=Path)
    baseline.add_argument('--cases', type=int, default=20)
    baseline.add_argument('--resume', action='store_true')
    transfer = commands.add_parser('transfer', help='Recipient-transfer baseline comparison, including scoped adaptive runs')
    transfer.add_argument('action', choices=['prepare', 'run', 'report', 'audit'])
    transfer.add_argument('parent', type=Path)
    transfer.add_argument('output', type=Path)
    transfer.add_argument('--cases', type=int, default=20)
    transfer.add_argument('--smoke', action='store_true')
    transfer.add_argument('--resume', action='store_true')
    transfer.add_argument('--prior', type=Path, help='Prepare the four-arm adaptive study from a completed three-scenario run')
    transfer.add_argument('--airgap-source-only', action='store_true',
                          help='Prepare an AirGap-only revision from parent: minimize home data, retain history')
    transfer.add_argument('--scenario', choices=['restaurant', 'calendar', 'ledger'],
                          help='With --prior: prepare a four-arm study for one scenario only')
    transfer.add_argument('--airgap-user-data', action='store_true',
                          help='With --prior: run AirGap as user-data minimization with retained history')
    handoff = commands.add_parser('handoff', help='GPU: generate booking drafts from saved histories')
    handoff.add_argument('output', type=Path)
    handoff.add_argument('sources', nargs='+', type=Path)
    followup = commands.add_parser('followup', help='GPU: generate the natural-text shortlist follow-up')
    followup.add_argument('parent', type=Path)
    followup.add_argument('output', type=Path)
    prepare = commands.add_parser('prepare-rescore', help='Freeze prompts and draft tokens; no GPU')
    prepare.add_argument('destination', type=Path)
    prepare.add_argument('--primary', type=Path, default=PRIMARY)
    prepare.add_argument('--followup', type=Path, default=FOLLOWUP)
    rescore = commands.add_parser('rescore', help='GPU: score frozen drafts without generating new text')
    rescore.add_argument('inputs', type=Path)
    rescore.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.command == 'verify':
        verify()
    elif args.command == 'traces':
        from transcripts import build
        build()
    elif args.command == 'viewer':
        subprocess.run([sys.executable, str(ROOT.parents[1] / 'tools/build_demo.py')], check=True)
    elif args.command == 'prepare-rescore':
        from rescore_run import prepare
        prepare(args.primary, args.followup, args.destination)
    elif args.command == 'transfer' and args.action != 'run':
        adaptive = args.airgap_source_only or args.prior is not None or (args.output / 'input.json').exists() and json.loads(
            (args.output / 'input.json').read_text()).get('protocol') == 'recipient-transfer-adaptive-v2'
        if adaptive:
            from adaptive_run import prepare, prepare_airgap_revision, report
            if args.action == 'prepare':
                if args.airgap_source_only:
                    prepare_airgap_revision(args.parent, args.output)
                elif args.prior is None:
                    raise ValueError('Adaptive preparation requires --prior')
                else:
                    from adaptive_run import SOURCE_ONLY
                    prepare(args.parent, args.prior, args.output, args.cases, args.smoke, args.scenario,
                            SOURCE_ONLY if args.airgap_user_data else None)
            elif args.action == 'report':
                print(json.dumps(report(args.output), indent=2))
            else:
                from adaptive_audit import audit
                print(json.dumps(audit(args.parent, args.output), indent=2))
            return
        from transfer_run import prepare, report, audit
        if args.action == 'prepare':
            prepare(args.parent, args.output, args.cases, args.smoke)
        elif args.action == 'audit':
            print(json.dumps(audit(args.parent, args.output), indent=2))
        else:
            print(json.dumps(report(args.parent, args.output), indent=2))
    elif args.command == 'baselines' and args.action != 'run':
        if args.action == 'prepare':
            from baseline_run import prepare
            prepare(args.parent, args.output, args.cases)
        else:
            from baseline_audit import audit
            result = audit(args.parent, args.output, ROOT/'figures/whole_message_scores.json')
            print(json.dumps(result, indent=2))
    elif args.command == 'scale' and args.action != 'run':
        from scale_run import prepare, audit, summarize
        if args.action == 'prepare':
            prepare(args.output)
        else:
            print(json.dumps((audit if args.action == 'audit' else summarize)(args.output), indent=2))
    else:
        # Only GPU/plot commands resolve the corresponding pinned uv dependencies.
        if args.command == 'plot':
            command = [ROOT / 'analysis/summarize_rescore.py', args.folder]
        elif args.command == 'replay':
            command = [ROOT / 'src/dialogue_run.py', args.source, args.case_id,
                       args.output, '--max-new-tokens', str(args.max_new_tokens)]
        elif args.command == 'handoff':
            command = [ROOT / 'src/handoff_run.py', args.output, *args.sources]
        elif args.command == 'followup':
            command = [ROOT / 'src/followup_run.py', args.parent, args.output, '--natural-text']
        elif args.command == 'scale':
            command = [ROOT / 'src/scale_run.py', 'run', args.output]
            if args.resume:
                command.append('--resume')
        elif args.command == 'transfer':
            adaptive = json.loads((args.output / 'input.json').read_text()).get('protocol') == 'recipient-transfer-adaptive-v2'
            if adaptive:
                if (args.output / 'scope.json').exists():
                    raise ValueError('This run was narrowed after launch. Do not restart the original multi-scenario runner; inspect scope.json and the existing process first.')
                command = [args.output/'source/experiments/restaurant_agent/src/adaptive_run.py', 'run', args.output]
            else:
                command = [args.output/'source/experiments/restaurant_agent/src/transfer_run.py',
                           'run', args.parent, args.output]
            if args.resume:
                command.append('--resume')
        elif args.command == 'baselines':
            command = [ROOT/'src/baseline_run.py','run',args.parent,args.output]
            if args.resume:
                command.append('--resume')
        else:
            command = [ROOT / 'src/rescore_run.py', 'run', args.inputs, args.output]
        subprocess.run(['uv', 'run', *map(str, command)], check=True)


if __name__ == '__main__':
    main()
