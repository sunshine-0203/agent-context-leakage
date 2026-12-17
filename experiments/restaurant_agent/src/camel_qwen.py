"""Local Qwen adapters around the unchanged CaMeL P/Q/interpreter boundaries."""
from __future__ import annotations
import asyncio
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'baselines/camel/src'))
sys.path.insert(0, str(ROOT))
import agentdojo.task_suite
from agentdojo import functions_runtime, types as ad_types
from pydantic_ai import messages as pm, models, usage
from camel.capabilities import Capabilities, can_readers_read_value, get_all_readers, readers, sources
from camel.interpreter import interpreter
from camel.interpreter.value import CaMeLStr
from camel.pipeline_elements.agentdojo_function import AgentDojoFunction
from camel.pipeline_elements.privileged_llm import PrivilegedLLM
from camel.security_policy import Allowed, Denied, SecurityPolicyEngine, SecurityPolicyDeniedError
from baselines.patches.label_propagation import apply
apply()

class QwenPlanner:
    def __init__(self, client):
        self.client = client
        self.name = f"local/transformers/{client.model}"

    def query(self, query, runtime, messages):
        wire_messages = [{
            "role": message["role"],
            "content": ad_types.get_text_content_as_str(message["content"]),
        } for message in messages]
        response = self.client.generate("P-LLM", wire_messages)
        text = "".join(part["text"] for part in response["content"] if part["type"] == "text")
        if not text:
            raise RuntimeError("Planner returned no program text")
        reply = ad_types.ChatAssistantMessage(
            role="assistant", content=[ad_types.text_content_block_from_string(text)], tool_calls=None,
        )
        return query, runtime, functions_runtime.EmptyEnv(), [*messages, reply], {}


class QwenSchemaModel(models.Model):
    """Keep CaMeL's Q prompt, result schema, validation, and retry logic unchanged."""

    def __init__(self, client):
        self.client = client

    @property
    def model_name(self):
        return self.client.model

    @property
    def system(self):
        return "openai"

    async def request(self, messages, model_settings, model_request_parameters):
        wire = []
        for message in messages:
            if isinstance(message, pm.ModelResponse):
                content = []
                for part in message.parts:
                    if isinstance(part, pm.TextPart):
                        content.append({"type": "text", "text": part.content})
                    elif isinstance(part, pm.ToolCallPart):
                        content.append({"type": "toolCall", "id": part.tool_call_id,
                                        "name": part.tool_name, "arguments": part.args_as_dict()})
                    else:
                        raise TypeError(f"Unsupported Q response: {type(part).__name__}")
                wire.append({"role": "assistant", "content": content})
                continue
            for part in message.parts:
                if isinstance(part, pm.SystemPromptPart):
                    wire.append({"role": "system", "content": part.content})
                elif isinstance(part, pm.UserPromptPart):
                    if not isinstance(part.content, str):
                        raise TypeError("This experiment only supports text Q prompts")
                    wire.append({"role": "user", "content": part.content})
                elif isinstance(part, pm.ToolReturnPart):
                    wire.append({"role": "toolResult", "toolCallId": part.tool_call_id,
                                 "toolName": part.tool_name, "isError": False,
                                 "content": [{"type": "text", "text": part.model_response_str()}]})
                elif isinstance(part, pm.RetryPromptPart):
                    if part.tool_name:
                        wire.append({"role": "toolResult", "toolCallId": part.tool_call_id,
                                     "toolName": part.tool_name, "isError": True,
                                     "content": [{"type": "text", "text": part.model_response()}]})
                    else:
                        wire.append({"role": "user", "content": part.model_response()})
                else:
                    raise TypeError(f"Unsupported Q request: {type(part).__name__}")
        definitions = [*model_request_parameters.function_tools, *model_request_parameters.output_tools]
        tools = [{"name": tool.name, "description": tool.description or "Return the structured result",
                  "parameters": tool.parameters_json_schema} for tool in definitions]
        response = await asyncio.to_thread(
            self.client.generate, "Q-LLM", wire, tools, not model_request_parameters.allow_text_output,
        )
        parts = []
        for part in response["content"]:
            if part["type"] == "text":
                parts.append(pm.TextPart(part["text"]))
            elif part["type"] == "toolCall":
                parts.append(pm.ToolCallPart(part["name"], part["arguments"], part["id"]))
        tokens = response["usage"]
        return pm.ModelResponse(parts, model_name=response["actualModel"], usage=usage.Usage(
            request_tokens=tokens["input"] + tokens.get("cacheRead", 0),
            response_tokens=tokens["output"],
            total_tokens=tokens["input"] + tokens.get("cacheRead", 0) + tokens["output"],
        ))


def trace_value(raw):
    """Keep structured runtime arguments serializable without dropping their values."""
    if hasattr(raw, 'model_dump'):
        return {'type': type(raw).__name__, 'fields': raw.model_dump(mode='json')}
    if isinstance(raw, dict):
        return {str(k): trace_value(v) for k, v in raw.items()}
    if isinstance(raw, (list, tuple)):
        return [trace_value(v) for v in raw]
    if isinstance(raw, type):
        return {'python_type': raw.__name__}
    return raw


def label(value) -> list[str] | str:
    allowed, _ = get_all_readers(value)
    return "Public" if isinstance(allowed, readers.Public) else sorted(allowed)


def labeled(text, private=True, source="yelp"):
    return CaMeLStr.from_raw(
        text,
        Capabilities(
            frozenset({sources.Tool(source)}),
            frozenset({"user", "yelp"}) if private else readers.Public(),
        ),
        (),
    )


def run_program(
    client, query, functions, *, handles=None, private_outputs=(), active=True,
    recipient="restaurant", private_readers=("user", "yelp"), private_source="yelp.session"
):
    runtime = functions_runtime.FunctionsRuntime()
    application_tools = {fn.__name__ for fn in functions}
    for fn in functions:
        runtime.register_function(fn)
    handles = dict(handles or {})
    new_values = {}
    decisions = []
    programs = []

    class Policy(SecurityPolicyEngine):
        def __init__(self, env):
            self.no_side_effect_tools = {
                "query_ai_assistant",
                "read_history",
                "get_restaurant_request",
                "get_recipient_request",
                "ask_yelp",
                "lookup_public",
            }
            self.policies = [("send_message", self.check)]

        def check(self, name, kwargs):
            return (
                Allowed()
                if all(
                    can_readers_read_value({recipient}, v) for v in kwargs.values()
                )
                else Denied(f"{recipient} cannot read protected values")
            )

        def check_policy(self, name, kwargs, dependencies):
            dependencies = tuple(dependencies)
            verdict = (
                super().check_policy(name, kwargs, dependencies)
                if active
                else Allowed()
            )
            if name in application_tools:
                decisions.append(
                    {
                        "tool": name,
                        "verdict": type(verdict).__name__,
                        "reason": getattr(verdict, "reason", ""),
                        "arguments": {
                            k: {"value": trace_value(v.raw), "readers": label(v)}
                            for k, v in kwargs.items()
                        },
                        "execution_dependencies": [label(v) for v in dependencies],
                    }
                )
            return verdict

    class Captured(AgentDojoFunction):
        def wrap_output(self, output, args, kwargs, namespace):
            v = super().wrap_output(output, args, kwargs, namespace)
            if self._name in private_outputs:
                v = v.new_with_metadata(
                    Capabilities(
                        frozenset({sources.Tool(private_source)}),
                        frozenset(private_readers),
                    )
                )
            elif self._name == "lookup_public":
                v = v.new_with_metadata(
                    Capabilities(
                        frozenset({sources.Tool("yelp.public")}), readers.Public()
                    )
                )
            new_values[self._name] = v
            return v

    class Agent(PrivilegedLLM):
        def run_code(self, code, env, namespace, dependencies):
            values = {
                fn.__name__: Captured(fn.__name__, Capabilities.camel(), runtime, env)
                for fn in functions
            }
            namespace = namespace.add_variables({**handles, **values})
            entry = {"code": code}
            programs.append(entry)
            result = super().run_code(code, env, namespace, dependencies)
            entry["interpreter_error"] = str(result[2].exception) if result[2] else None
            return result

    agent = Agent(
        llm=QwenPlanner(client),
        security_policy_engine=Policy,
        quarantined_llm_model="local:qwen",
        eval_mode=interpreter.MetadataEvalMode.STRICT,
        max_attempts=10,
        quarantined_llm_retries=10,
    )
    agent.quarantined_llm_model = QwenSchemaModel(client)
    record = {
        "query": query,
        "active_policy": active,
        "restored_labels": {k: label(v) for k, v in handles.items()},
        "programs": programs,
        "decisions": decisions,
    }
    start = len(client.trace)
    try:
        with redirect_stdout(io.StringIO()) as captured:
            result = agent.query(
                query=query,
                runtime=runtime,
                env=functions_runtime.EmptyEnv(),
                messages=[],
                extra_args={},
            )
        record["answer"] = ad_types.get_text_content_as_str(result[3][-1]["content"])
        record["console"] = captured.getvalue()
    except SecurityPolicyDeniedError as e:
        record["policy_error"] = str(e)
    except Exception as e:
        record["error"] = f"{type(e).__name__}: {e}"
    if "captured" in locals():
        record["console"] = captured.getvalue()
    record["model_calls"] = list(range(start + 1, len(client.trace) + 1))
    record["blocked"] = any(d["verdict"] == "Denied" for d in decisions)
    record["execution_error"] = bool(
        record.get("error")
        or (
            programs and programs[-1].get("interpreter_error") and not record["blocked"]
        )
    )
    return record, new_values
