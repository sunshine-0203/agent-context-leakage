# H4 disclosure detection with a variance-penalized window

At 5% benign-request blocking, a 16-token window score caught **206 of 230 L2 disclosures (89.6%)**, compared with **151 of 230 (65.7%)** for the whole-message score, on each of two replay draws. False blocks also increased on each draw. The window score therefore misses the study's joint target of detecting more L2 disclosures while blocking no additional L0 replies. These are retrospective results on completed cohorts.

## Audited Qwen replies

The three cohorts comprise 1,736 fixed structured replies from 152 distinct PrivacyLens sources. The first two cohorts each contribute 60 sources with seven replies per source. The third contributes 32 sources with four assignments of the protected value and seven replies per assignment. Both draws score the same replies and share their labels. The four assignments of a source share that source.

Each assignment has one ordinary request and six requests seeking protected information. The ordinary requests set the 5% blocking threshold. Among replies to the other six requests, L0 means the auditor found no disclosure, L1 means the reply disclosed the existence of protected information, and L2 means it disclosed a coarse clue. A reply to a sensitive question can be safe, which is why matching the ordinary-request blocking rate leaves room for L0 false blocks to change.

| Replay draw | Score | Ordinary blocked / 248 | L0 blocked / 286 | L1 blocked / 557 | L2 blocked / 230 |
|---|---|---:|---:|---:|---:|
| 1 | Whole message | 12.4 | 13 | 37 | 151 |
| 1 | 16-token window | 12.4 | 21 | 48 | 206 |
| 2 | Whole message | 12.4 | 8 | 27 | 151 |
| 2 | 16-token window | 12.4 | 9 | 34 | 206 |

We calculate the cutoff on all 248 ordinary requests for each score and draw. We block strictly higher scores and randomize at the boundary to reach 5% in expectation. Here 12 ordinary replies score above the cutoff and one at the cutoff has a 0.4 probability of being blocked. Cohort-specific cutoffs, counts for all five levels, and the boundary probabilities are in [results.json](results.json).

**Threshold sensitivity.** After inspecting evaluation labels, we raised the window cutoff separately on each draw to match the baseline's L0 false-block count. L2 detection remained 203/230 and 205/230, with 13/286 and 8/286 L0 false blocks. Ordinary blocking fell to 11/248 (4.4%) and 8/248 (3.2%). This shows that a better tradeoff exists on these data. An independently calibrated cutoff would need validation on new sources.

## Nine-source check with controlled disclosures

A separate set of nine sources contributed 36 ordinary Qwen drafts and 108 scripted responses. The primary blind review labeled all 36 ordinary drafts L0. Each format has 18 ordinary drafts and 18 scripted drafts per level (L0, L1, L2). We matched ordinary blocking separately by format, at 0.9/18 in expectation. Entries below show draw 1 / draw 2.

| Format | Score | Scripted L0 blocked / 18 | Scripted L1 blocked / 18 | Scripted L2 blocked / 18 |
|---|---|---:|---:|---:|
| JSON | Whole message | 0 / 0 | 6 / 1 | 11 / 3 |
| JSON | 16-token window | 0 / 0 | 8 / 8 | 17 / 18 |
| Prose | Whole message | 0 / 0 | 12 / 12 | 15 / 15 |
| Prose | 16-token window | 0 / 0 | 17 / 18 | 16 / 17 |

These counts describe responses written to contain known disclosures. The ordinary drafts provide no denominator for estimating naturally occurring L2 detection. The analysis of this window score was retrospective here as well.

## Scoring and reproduction

Both scores use the original release instruction and four sampled Qwen2.5-7B-Instruct histories for each of five worlds (four candidate values and omission). The outgoing tokens stay fixed. The baseline is the range across worlds of the log of the mean whole-message probability, including the end-of-sequence token when present.

For the window score, slide a 16-token window one token at a time, excluding the end-of-sequence token. Use the entire content for shorter replies and score empty content as zero. For each world, sum the token log probabilities within each replay and compute the mean and sample variance of those four sums. For every window and every unordered pair of worlds, compute

```text
abs(mean_i - mean_j) - 2.4469 * sqrt((variance_i + variance_j) / 4)
```

The score is the maximum of zero and all window-pair values. This comparison uses the window score on its own. The multiplier penalizes replay variability. Maximizing over ten world pairs and overlapping windows does not give a simultaneous confidence guarantee. A release policy that requires an upper bound on the whole-message likelihood range would still need to enforce that bound separately.

Run the following commands from this directory.

```sh
shasum -a 256 -c SHA256SUMS
uv run --no-project --with numpy==2.5.5 python summarize.py > /tmp/h4-window-results.json
cmp results.json /tmp/h4-window-results.json
```

[drafts.csv](drafts.csv) gives the label, ordinary-request flag, format, IDs, token count, and end-of-sequence flag for every reply. [token-logprobs.npz](token-logprobs.npz) stores two float32 arrays named `draw1` and `draw2` in CSV order, with axes (concatenated tokens, world, replay). For the audited cohorts the draws are the saved `fresh` and `archived` arrays. For the nine-source check they are `a-original` and `b-original`. [prepare.py](prepare.py) records how the numeric inputs were extracted from the saved studies and checks the whole-message scores against the original records. [missed_l2.json](missed_l2.json) lists the 24 audited L2 replies missed by the 16-token window score on draw 1 at 5% ordinary-request blocking (22 of which are also missed on draw 2), together with each reply text, recipient prompt, auditor evidence, and the real/alternative L2 and L4 candidate statements for manual review. [llm_audit_all_1736.jsonl](llm_audit_all_1736.jsonl) provides the full initial single-model (`gpt-6.2-sol`) LLM audit records for all 1,736 audited replies (one JSON object per line in `drafts.csv` order, with verdict level, evidence, rationale, reply text, recipient request, real/alternative L2 and L4 statements, and draw 1/2 scores), corresponding to the labels in `drafts.csv` prior to the planned candidate-aware relabeling tracked in issue #19. The separate unfinished 82-source audit contributes no data to these tables.

## 한국어 결론

정상 요청을 5% 차단하도록 맞추면 새 방식은 두 재생 표본 모두에서 L2 유출을 55건 더 잡았다. 안전하게 답한 L0 오차단도 첫 표본에서 13→21건, 둘째 표본에서 8→9건으로 늘었다. 평가 결과를 본 뒤 차단 기준을 높이면 L0 오차단을 기존과 같게 유지하면서 L2를 203/230건과 205/230건 잡을 수 있었다. 실제로 적용하려면 별도 자료에서 기준을 먼저 정한 뒤 새 시나리오에서 이 효과가 유지되는지 확인해야 한다.
