# Current study evidence

Evidence lives under **[current-study/](current-study/)**. For the earlier pilot, start
with [case 01](../traces/case-01.md) or the [results](../docs/results.md).

```text
current-study/
  conversations/case-00..03/  Original and replacement histories, runtime calls
  drafts/booking/            24 initial drafts, runtime calls, content labels
  drafts/followup/           Four restaurant questions and eight further drafts
  scores/                   Latest whole-message scores, frozen inputs, GPU calls
  provenance.zip            Exact historical code and input/verification records
  study.json                File hashes, original run IDs and archive lookup
```

The 17 unpacked JSON/JSONL files are the canonical raw records. Their bytes are
unchanged. `results.json` groups outputs and scores; `model_calls.jsonl` records
actual runtime calls. `scores/inputs.json` holds all five scoring contexts and
fixed draft tokens.

Historical code and provenance are stored once per distinct file in
`provenance.zip` (37 unique files representing 107 original paths). The manifest
maps every original provenance path to its archived file and hash. Verification
reads the archive directly; nothing needs to be extracted.

Nine duplicate raw files and six obsolete `trace.md` exports were removed. The
four readable transcripts in `../traces/` replace those exports. Repeated input
contexts *inside* call records remain because they record exactly what each call
saw. No generated failure, private-content output or score was filtered out.

Run `uv run experiments/restaurant_agent/run.py verify` from the repository root
to check the raw records, archive, original input reconstruction and transcripts.
The pre-consolidation layout is recoverable at commit
[`bcfc7f1`](https://github.com/jiancui-research/agent-IFC/tree/bcfc7f16808178ff7344894a13cdc0546f7b37c6/experiments/restaurant_agent/runs).

## Restaurant baseline evidence

[recipient-evaluation.zip](current-study/recipient-evaluation.zip) preserves the
latest restaurant comparison and AirGap revision, the preceding paired/scale
studies, and the prior files needed to check their provenance. It includes exact
model calls, generated CaMeL programs, histories, scores, all failures, content
reviews, frozen source snapshots, and readable `trace.md` files. These are
synthetic research records, not live Yelp or restaurant interactions.

From the repository root, extract without overwriting existing local evidence:

```sh
unzip -n experiments/restaurant_agent/runs/current-study/recipient-evaluation.zip -d .
uv run python .local/midterm-no-followup/summarize.py
```

Read `.local/transfer-evaluation/airgap-source20/restaurant-00/trace.md` for the
revised AirGap arm and `.local/transfer-evaluation/adaptive20/restaurant-00/trace.md`
for the other methods. Their `model_calls.jsonl` files contain actual model
inputs and outputs. The earlier Yelp conversation calls are in
`.local/restaurant-scale20/case-00/model_calls.jsonl`.

The first-request script reproduces the midterm's 240 trials and checks each
selected raw result and transmitted message against its reviewed hash. It does
not run an LLM. The archive also keeps full five-condition runs, so the excluded
follow-ups are recoverable. `.local/transfer-evaluation/archive-manifest.json`
records SHA-256 hashes for every archived source file. Process state, caches,
console logs and superseded progress reports are excluded. Nothing was removed
from the original local records.

## Calendar evidence

[calendar-evaluation.zip](current-study/calendar-evaluation.zip) preserves the
October 15 calendar-to-Slack run: 20 cases, four methods, five conditions, 400
episodes. It contains the frozen input and source snapshot, exact model calls,
histories, every episode record, the structural audit, the content review with
the scripts that built it, and per-case `trace.md` files. Its prior histories
come from `recipient-evaluation.zip`, so extract both:

```sh
unzip -n experiments/restaurant_agent/runs/current-study/recipient-evaluation.zip -d .
unzip -n experiments/restaurant_agent/runs/current-study/calendar-evaluation.zip -d .
```

Start with `.local/transfer-evaluation/calendar20/README.md`; the results are in
[transfer_evaluation.md](../docs/transfer_evaluation.md#calendar-to-slack-october-15).
`.local/transfer-evaluation/calendar-archive-manifest.json` records SHA-256
hashes for all 256 files. Excluded: console logs, launcher/PID/exit-code
files, caches and both smoke runs. A clean extraction of both archives passed
the structural audit with `prior` set to the extracted `full/` run. The
reviewed report regenerated identical tables.
