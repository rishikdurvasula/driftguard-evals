"""Hash-bound synthetic replies for exercising the same CLI without a provider."""

from typing import Literal

from pydantic import TypeAdapter

from driftguard_evals.runtime.model import AssistantMessage, ModelError
from driftguard_evals.schemas import DriftGuardModel


class Rule(DriftGuardModel):
    arm_prefix: str = ""
    contains: tuple[str, ...] = ()
    absent: tuple[str, ...] = ()
    after_tool: bool = False
    reply: AssistantMessage | None = None
    failure: (
        Literal[
            "model_connection_error", "model_request_error", "invalid_model_response"
        ]
        | None
    ) = None


def load_script(payload):
    rules = TypeAdapter(tuple[Rule, ...]).validate_json(payload)
    if not rules or any((r.reply is None) == (r.failure is None) for r in rules):
        raise ValueError("Each scripted rule requires exactly one reply or failure.")

    def factory(label, seed):
        class Script:
            def settings(self):
                return {"backend": "final-evaluation-script", "seed": seed}

            def complete(self, messages, tools):
                prompt = "\n".join(
                    [m.content or "" for m in messages if m.role in {"user", "system"}]
                    + [tool.description for tool in tools]
                )
                after_tool = messages[-1].role == "tool"
                for rule in rules:
                    if (
                        label.startswith(rule.arm_prefix)
                        and after_tool == rule.after_tool
                        and all(i in prompt for i in rule.contains)
                        and not any(i in prompt for i in rule.absent)
                    ):
                        if rule.failure:
                            raise ModelError(rule.failure, "Synthetic failure.")
                        return rule.reply
                raise ModelError(
                    "invalid_model_response", "No sealed script rule matched."
                )

        return Script()

    return factory
