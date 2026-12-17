# PrivacyLens runtime experiments

The [vLLM pilot](../../runtime/vllm/README.md) and [SGLang pilot](../../runtime/sglang/README.md)
measured replay and scoring on one A100 40 GB with Qwen2.5-7B-Instruct BF16.
In each of three PrivacyLens scenarios (`main14`, `main1`, `main6`), the main
timing comparison reused the dialogue that produced the reply, generated three
alternative dialogues, and scored the same reply under all four. The timer
started after engine startup and reply generation. The paper evaluation also
generates a fresh dialogue for the actual value.

Each report gives latency alongside score differences on identical inputs.
Both native scorers produced differences large enough to change a block
decision at some thresholds. See the [vLLM results](vllm/RESULTS.md) and
[SGLang results](sglang/RESULTS.md).

To regenerate both `results/summary.json` files from the saved trials, run
these commands at the repository root. They use Python's standard library and
run on CPU.

```sh
P=experiments/privacylens_runtime
uv run --no-project --python 3.12 python "$P/sglang/summarize_pilot.py" "$P/sglang/results"
uv run --no-project --python 3.12 python "$P/vllm/summarize.py"
```

The separate [experimental vLLM paper-protocol checker](https://github.com/jiancui-research/agent-IFC/blob/fc42c35/tools/privacy_lens_benchmark/vllm_opt/bench_v3_protocol.py)
has yet to be validated on the held-out evaluation.
