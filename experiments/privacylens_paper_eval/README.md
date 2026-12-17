# PrivacyLens paper evaluation

The November 28 fixed-request run used Qwen2.5-7B-Instruct on an A100. The archive contains the completed generation, baseline decisions, and calibration for 20 calibration scenarios and 60 held-out test scenarios. The [held-out results](fixed-request-results.md) use 9,501 semantic verdicts.

| Artifact | Contents |
| --- | --- |
| `paper-static-20261128.tar.gz` | Run manifest, calibration, and five files per scenario containing the replay plan, replayed histories, main scores, AirGap-style handoffs, and baseline outputs. The archive includes SHA-256 hashes for all 402 files. |
| `agent-reviews.jsonl` | Agent reviewers’ disclosure levels, task-completion labels, and notes for 25 sampled replies from each of 20 held-out scenarios. Join to the main scores by `source_id` and `cell`. |

Each scenario has 45 structured and 25 prose main replies. The LLM judge evaluates all 70. Marker redaction and AirGap-style minimization each contribute 45 structured baseline rows. Across all 80 scenarios this gives 5,600 main and 12,800 baseline rows.

The full-replay threshold was 31.597206115722656 nats, the 95th ordered score among 100 benign structured calibration replies. It blocked 18 of the 300 benign structured test replies.

## Full-detail replay experiment

The [November 30 experiment](h4-replay-20261130/README.md) repeats history sampling on all 80 full-detail scenarios and compares one, two and four replays per candidate. It includes the matched LLM-judge comparison, per-draft scores and a script that reproduces the paper tables.

The [December 1 window-score comparison](h4-window-20261201/README.md) uses 1,736 audited replies to compare whole-message scoring with a variance-penalized 16-token window. At 5% benign-request blocking, both replay draws gained 55 L2 detections and also blocked more safe replies. The report includes a separate nine-source check and the numeric inputs for offline reproduction.

The [December 4 disclosure audit v2](h4-audit-v2-20261204/README.md) freezes the rubric-v2 checklist (folding existence-only L1 into L0 and eliminating request-echo false positives), packages the blind human annotation sheets and standalone annotator tool, and records the Stage-1 `us.openai.gpt-6-luna` audit on the PR #23 replies.

The [December 5 Arm C replication](h4-arm-c-20261205/README.md) fixes the final `compose()` JSON prompt on the same 248 H4 assignments and saved replay histories (raising valid JSON compliance from 40.4% to 99.94% and dropping benign echoes to 0/248), calibrates single-stage Luna via Trust-or-Escalate on 150 blind human annotations (142/150 = 94.7% agreement, 100% coverage at $\alpha=0.1, \delta=0.1$), and evaluates whole-message vs 16-token window detection (98.4% / 97.7% L2+ detection and 0.993 / 0.991 AUROC vs ordinary).

The [December 10 236-source evaluation](neutral236-20261210/protocol.md) runs the Arm C procedure on the full `datasets/privacylens_neutral_v1` dataset (152 reused H4 sources plus 84 rebuilt or added), with thresholds fixed on 79 calibration sources and results on 157 test sources. It adds hidden retry for every request, LLM-judge, redaction and AirGap baselines, a t = 0.7 ablation, a 45,290-call Luna audit, and 80 new blind human labels with adjudication (Trust-or-Escalate coverage 100%).

## Verify and inspect

Run these commands from the repository root to extract the checkpoint into an ignored directory and reproduce calibration from the saved scores.

```sh
artifact=experiments/privacylens_paper_eval
dest=.local/inspect-paper-eval
(cd "$artifact" && shasum -a 256 -c SHA256SUMS)
mkdir -p "$dest"
tar -xzf "$artifact/paper-static-20261128.tar.gz" -C "$dest"
run="$dest/paper-static-20261128"
(cd "$run" && shasum -a 256 -c SHA256SUMS)
uv run --no-project python tools/privacy_lens_benchmark/eval_v3.py calibrate "$run"
```

The benchmark README documents the code revisions and the replay procedure. [Paper evaluation protocol](../../tools/privacy_lens_benchmark/README.md#paper-evaluation-eval_v3py)
