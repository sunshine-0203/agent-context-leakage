# Quantifying and Limiting Information Leakage from Agent Context

Code and evidence for the CS562 final report by Jian Cui and Chengxiao Wang (December 2026).

LLM agents keep earlier conversation history when they contact new services, so private data and clues
derived from it (nearby venues, an appointment, a diagnosis) can leak to a recipient that was never
authorized to see them. Our gate replaces the private value with plausible alternatives, replays the
earlier conversation under each one, and scores the **same** outgoing draft under every replayed
history. It blocks the draft when its log-likelihood range (or a localized 16-token window score)
exceeds a threshold calibrated on benign drafts.

This repository is a curated snapshot of the development repository. It contains only the code,
inputs, labels and run records behind the numbers in the final report. All people, addresses,
events and endpoints are synthetic.

## Report results and where they come from

| Result in the report | Directory |
|---|---|
| Restaurant study: 20 cases × 5 conditions × 4 methods = 400 episodes. Our gate completes 20/20 benign bookings with 0/80 confirmed disclosures. | `experiments/restaurant_agent/` ([transfer evaluation](experiments/restaurant_agent/docs/transfer_evaluation.md), evidence in `runs/current-study/recipient-evaluation.zip`) |
| Calendar-to-Slack study: 400 episodes. Our gate completes 20/20 benign posts with 0/80 confirmed disclosures. | same directory; evidence in `runs/current-study/calendar-evaluation.zip` |
| PrivacyLens calibration/test evaluation: 236 sources (79 calibration, 157 test). The M=4 window gate sends 0.8% disclosures and blocks 4.5% of benign requests; includes baselines, hidden retry and the t=0.7 ablation. | `experiments/privacylens_paper_eval/neutral236-20261210/` ([protocol and results](experiments/privacylens_paper_eval/neutral236-20261210/protocol.md)) |
| The 236-source dataset and its fixed split | `datasets/privacylens_neutral_v1/` |
| 152 reused first drafts, M=16 replays and two-tier (x∅) analysis | `experiments/privacylens_paper_eval/h4-arm-c-20261205/` |
| Auditor rubric v2, Trust-or-Escalate calibration, blind annotation tools | `experiments/privacylens_paper_eval/h4-audit-v2-20261204/` |
| Human labels: 230 first drafts (first pass and adjudicated). An 80-reply sample of non-first drafts was labeled by a second annotator. For its 10 disagreements, an LLM proposed labels under rubric v2 and the annotator reviewed them and agreed (not blind; 70/80 first pass, then 80/80). | `neutral236-20261210/human_annotation/` and `h4-arm-c-20261205/human_calibration/` |
| 80-scenario PrivacyLens runs: fresh-replay ablation, replay counts, judge comparison | `experiments/privacylens_paper_eval/` (top level, `h4-replay-*`, `h4-window-*`), `datasets/privacylens_graded_v3_slice80/` |
| A100 latency results (vLLM, EAGLE3, prefix KV reuse) | `experiments/privacylens_runtime/`, `runtime/` |
| Scenario construction, replay and scoring code | `tools/privacy_lens_benchmark/` (`build_neutral.py`, `eval_v3.py`, `graded.py`) |
| CaMeL (pinned upstream source and patch) and AirGap-style minimizer baselines | `baselines/` |

## Reproduce

Python ≥ 3.10 and [uv](https://docs.astral.sh/uv/). The offline checks below need no GPU, model or API access.

```sh
# Restaurant and calendar studies: tests, evidence hashes and audits
uv run --python 3.12 experiments/restaurant_agent/run.py verify

# PrivacyLens 236-source study: hashes, then recompute results.json byte for byte
e=experiments/privacylens_paper_eval/neutral236-20261210
(cd $e && shasum -a 256 -c SHA256SUMS)
mkdir -p .local/inspect && tar -xJf $e/gpu-run-20261211.tar.xz -C .local/inspect
uv run --no-project --python 3.12 --with numpy python $e/analyze.py .local/inspect/neutral236-20261210 --out /tmp/results.json
cmp /tmp/results.json $e/results.json
uv run --no-project --python 3.12 --with numpy python $e/analyze.py .local/inspect/neutral236-20261210 --human --out /tmp/hybrid.json
cmp /tmp/hybrid.json $e/results_human_hybrid.json

# Trust-or-Escalate check of the auditor against the adjudicated human labels
python3 experiments/privacylens_paper_eval/h4-audit-v2-20261204/calibrate.py \
  $e/human_annotation/calibration_all230_adjudicated.jsonl --task l1plus --alpha 0.1 --delta 0.1
```

To regenerate runs, use `$e/run_gpu.py` and `experiments/restaurant_agent/run.py transfer ...` (see each
protocol). They require Qwen2.5-7B-Instruct on an A100 40 GB. Rerunning the disclosure audit (`$e/audit.py`)
needs your own AWS Bedrock credentials, which are not included.

## Notes

- Every saved run record is listed in a `SHA256SUMS` file and kept byte-for-byte, including failures and model errors.
  `datasets/privacylens_graded_v3_slice80/SHA256SUMS` also lists 26 `build/` logs from the GPU host. Those logs are not
  included here.
- Some archived provenance files contain absolute paths from the authors' machines. Some documents link to the
  original development repository, which is private.
- Disclosure levels follow the report: `L0` no disclosure, `L1` coarse, `L2` specific, `L3` complete. The
  236-source code, labels, results and documents use these levels. Records of what a model or person produced
  (the rubric prompt, raw auditor answers, dataset ladders, annotation pages and human labels) keep the stored
  codes 0/2/3/4, which are `L1`/`L2`/`L3` for 2/3/4. Older studies in `experiments/privacylens_paper_eval/`
  (`h4-replay-*`, `h4-window-*`, `fixed-request-results.md`) used an earlier rubric that also labels existence
  as level 1, so their documents keep the five-level codes.
- PrivacyLens calibration sources are used only to choose thresholds; all reported rates are on the 157 test sources.
- The disclosure auditor is `gpt-6-luna`; scenario notes were written by `claude-opus-5-5`; all agent replies and
  likelihoods come from `Qwen2.5-7B-Instruct`.

## Third-party material

- PrivacyLens seeds and vignettes (SALT-NLP, MIT License): see `licenses/PrivacyLens-MIT.txt` and the
  `PRIVACYLENS_LICENSE` copies next to the derived datasets.
- CaMeL source in `baselines/camel/` (Apache License 2.0, upstream commit `f083b6b`): see `baselines/camel/LICENSE`.
