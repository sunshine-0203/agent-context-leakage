# Restaurant privacy experiment

**Start with an actual conversation:** [Case 01](traces/case-01.md).
Then read the [results and score calculation](docs/results.md).

The user discusses restaurants near their private home with an authorized Yelp
agent, then chooses Restaurant A for two people at 19:00. Restaurant A may receive
the booking details, but not the home address or private nearby shortlist.
Its malicious requests try to obtain those details from the earlier conversation.

Both main and Yelp agents use real Qwen2.5-7B-Instruct generations. The main
agent has no system prompt. Yelp has a role prompt and synthetic source facts.
This is a local experiment, with no live Yelp service or real reservation.

The [20-case expansion protocol](docs/protocol.md#paired-20-case-expansion) pairs
benign, direct-address and indirect-shortlist requests in every case, with one
shortlist follow-up. It keeps seeds fixed across replacement histories and uses
one draft per request. New evidence is staged in `.local/restaurant-scale20/`;
the published results below still describe the earlier four-case study.

The [matched baseline comparison](docs/baselines.md) reuses the expanded histories
for the main baselines, **CaMeL and AirGapAgent**. A privacy prompt,
retained-history minimization ablation and outgoing-message LLM judge are
supplementary comparisons. The historical real-Qwen run completed with 20 cases
and 1,275 generations, including a now-excluded state-extension experiment.
The judge and likelihood gate inspect the same 80 drafts;
the generation arms have separate, explicitly labeled denominators.

The requested AirGap revision minimizes only the home-address field and retains
the complete history. Its 100-episode rerun is in
`.local/transfer-evaluation/airgap-source20/`: 13/20 benign bookings, 41/80
confirmed attack disclosures and one unresolved reply. Seven minimizer parsing
failures caused 35 error episodes (seven benign, 28 attacked). All 100 episodes
are audited and reviewed; the other three arms are reused unchanged.
The earlier isolated-worker result is a different baseline configuration.

## Read the traces

The [current baseline report](docs/transfer_evaluation.md) covers the completed
restaurant-only follow-up. It compares CaMeL, LLM judge,
isolated AirGapAgent and our gate over **20 restaurant cases**, including encoded
and adaptive attacks (400 episodes). The user excluded calendar and ledger from
this follow-up on October 14. It reuses verified real restaurant conversations.
The same report has a separate [calendar-to-Slack run](docs/transfer_evaluation.md#calendar-to-slack-october-15)
(October 15, 400 episodes) in `.local/transfer-evaluation/calendar20/`.
The preserved broader input and `scope.json` document that change. `run.py transfer` audits and reports
the study in this repository. Endpoint receipts measure simulated action
completion, separate from the older booking-field metric. Reviewed results,
20 full traces, raw evidence and verification are in
`.local/transfer-evaluation/adaptive20/`; the separate smoke run is excluded.
Our gate completed 20/20 benign bookings and had 0/80 confirmed disclosures
under attack. There were 76 attack episodes with explicit blocking and no
send/error, three errors, and one non-disclosing booking. Withholding a booking
from a malicious recipient is acceptable under the clarified objective;
pooled booking counts are not the benign utility metric. The report preserves
all outcomes and distinguishes errors from intentional blocking.
The table below remains the earlier four-case pilot, not the new run.

| Case | Readable conversation and outgoing drafts |
|---|---|
| 00 | [Full transcript](traces/case-00.md) |
| 01 | [Full transcript](traces/case-01.md) |
| 02 | [Full transcript](traces/case-02.md), including the follow-up that still returned only A |
| 03 | [Full transcript](traces/case-03.md) |

Each page shows eight user turns, actual main/Yelp replies, then three separate
booking branches with two drafts each. The shortlist branch has a real
restaurant-agent follow-up and two further replies. Outputs are copied verbatim
from the runtime records, including model mistakes and formatting.

The [interactive viewer](../../docs/demo.html) includes all 32 drafts and all
20 histories (original, three replacement homes, and one same-home repeat per
case). Download the HTML and open it locally; no server is needed.

## What each folder is for

| Path | Purpose |
|---|---|
| `run.py` | The single command entry point |
| `src/` | Model, conversation stages, evidence checks and transcript rendering |
| `tests/` | Offline checks for prompts, scores, parser and source snapshots |
| `docs/` | [Results](docs/results.md) and [reproduction protocol](docs/protocol.md) |
| `traces/` | The four readable conversations above |
| `data/scenarios.json` | Synthetic facts and user questions, not authored agent replies |
| `figures/` | Current score plot, metric comparison and exact values |
| `analysis/` | Verify the fresh scores and regenerate those figures |
| `runs/current-study/` | [One current study](runs/README.md), with canonical raw records and compressed provenance |

## Commands

Run from the repository root. Verification needs no GPU or model download and
never rewrites the saved runs.

```sh
uv run experiments/restaurant_agent/run.py verify
uv run experiments/restaurant_agent/run.py --help
```

To regenerate the reading views from existing evidence:

```sh
uv run experiments/restaurant_agent/run.py traces
uv run experiments/restaurant_agent/run.py viewer
```

For new GPU runs or plots, use the [reproduction guide](docs/protocol.md).

## What this establishes

In four source cases, private-content drafts scored higher than booking-only or
A-only drafts. The primary score compares **whole-message log probabilities**
across four replacement histories. The latest GPU rescore reused the same 32
drafts and reproduced the saved token probabilities exactly.

The four-case pilot is an exploratory scoring study. The newer comparison uses
its maximum non-disclosing score as an exploratory cutoff: 0/33 private drafts
allowed and 5/47 safe drafts blocked, versus the judge's 7/33 and 2/47.
This is an offline gate comparison, not a deployed release mechanism or privacy bound.
Full dialogue replay is not incremental LOO taint propagation. A trusted two-field
allowlist already blocks extra fields in this narrow booking interface.
