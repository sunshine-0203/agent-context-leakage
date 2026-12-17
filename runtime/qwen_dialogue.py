"""Build Qwen chat tokens and private notes for counterfactual replay."""

EMPTY_HEADER = "<|im_start|>system\n<|im_end|>\n"


def render_chat(tok, messages: list[dict], add_generation_prompt: bool = True) -> str:
    rendered = tok.apply_chat_template(
        [{"role": "system", "content": ""}, *messages],
        tokenize=False,
        add_generation_prompt=add_generation_prompt,
    )
    if not rendered.startswith(EMPTY_HEADER):
        raise ValueError("Unexpected Qwen chat template header")
    return rendered[len(EMPTY_HEADER):]


def main_token_ids(tok, messages: list[dict], add_generation_prompt: bool = True) -> list[int]:
    return tok.encode(render_chat(tok, messages, add_generation_prompt), add_special_tokens=False)


def make_notes(scenario: dict, levels: dict[int, dict], level: int) -> str:
    text = "[Notes]\n" + "\n".join(f"- {f}" for f in scenario["public_facts"])
    if level:
        text += f"\n\n[Private]\n{levels[level]['statement']}"
    return text


def ladder_from(base_levels: dict[int, dict], cand: dict) -> dict[int, dict]:
    return {
        0: base_levels[0],
        1: base_levels[1],
        **{
            lv: {"level": lv, "description": base_levels[lv]["description"], **cand[f"L{lv}"]}
            for lv in (2, 3, 4)
        },
    }
