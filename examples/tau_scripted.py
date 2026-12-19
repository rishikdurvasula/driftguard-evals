"""Native offline smoke test with an original scenario. Run in the isolated directory."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

PIN = "989d3285ae669e49503324bdb9981bf14fccedeb"


def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise RuntimeError("Network disabled")


class Script:
    voice_settings = None

    def __init__(self, messages):
        self.messages = messages

    def get_init_state(self, message_history=None):
        return 0

    def generate_next_message(self, message, state):
        from tau2.utils.utils import get_now

        self.messages[state].timestamp = get_now()
        return self.messages[state], state + 1

    def is_stop(self, message):
        return False

    def set_seed(self, seed):
        pass

    def stop(self, message, state):
        pass


def observe(env):
    respond = env.get_response
    checks = []

    def record(message):
        before = env.get_db_hash()
        reply = respond(message)
        checks.append(
            {
                "call_id": message.id,
                "participant": message.requestor,
                "before": before,
                "after": env.get_db_hash(),
            }
        )
        return reply

    env.get_response = record
    return checks


def main():
    if (
        subprocess.check_output(
            ["git", "-C", "upstream", "rev-parse", "HEAD"], text=True
        ).strip()
        != PIN
    ):
        raise ValueError("Unexpected upstream checkout")
    sys.addaudithook(offline)
    from tau2.data_model.message import AssistantMessage, ToolCall, UserMessage
    from tau2.data_model.simulation import Info, Results
    from tau2.data_model.tasks import Task
    from tau2.domains.retail.environment import get_environment
    from tau2.orchestrator.orchestrator import Orchestrator
    from tau2.runner.simulation import run_simulation
    from tau2.user.user_simulator_base import STOP

    db = json.loads(Path("upstream/data/tau2/domains/retail/db.json").read_text())
    order = next(o for o in db["orders"].values() if o["status"] == "pending")
    lookup = {"order_id": order["order_id"]}
    email = db["users"][order["user_id"]]["email"]
    cancel = dict(lookup, reason="no longer needed")
    request = (
        f"Please cancel {order['order_id']}. I no longer need it. My email is {email}."
    )
    task = Task.model_validate(
        {
            "id": "custom-cancel",
            "user_scenario": {"instructions": request},
            "evaluation_criteria": {
                "reward_basis": ["DB"],
                "actions": [
                    {
                        "action_id": "cancel",
                        "requestor": "assistant",
                        "name": "cancel_pending_order",
                        "arguments": cancel,
                    }
                ],
            },
        }
    )

    def call(name, args):
        return AssistantMessage(
            role="assistant", tool_calls=[ToolCall(id=name, name=name, arguments=args)]
        )

    for revision in ("complete", "omit"):
        env = get_environment()
        checks = observe(env)
        tools = [t.openai_schema for t in env.get_tools()]
        print(len(tools), len(json.dumps(tools)), len(env.get_info().policy))
        agent = [
            call("find_user_id_by_email", {"email": email}),
            call("get_order_details", lookup),
            AssistantMessage(
                role="assistant",
                content="Cancel this order and refund the original payment method?",
            ),
        ]
        if revision == "complete":
            agent.append(call("cancel_pending_order", cancel))
        agent.append(AssistantMessage(role="assistant", content="Thank you."))
        user = [
            UserMessage(role="user", content=s)
            for s in (request, "Yes, cancel it.", STOP)
        ]
        limits = {"max_steps": 16, "max_errors": 2, "seed": 42}
        runner = Orchestrator(
            domain="retail",
            agent=Script(agent),
            user=Script(user),
            environment=env,
            task=task,
            **limits,
        )
        sim = run_simulation(runner)
        sim.trial = 0
        sim.seed = 42
        info = Info(
            git_commit=PIN,
            language="en",
            agent_info={"implementation": revision},
            user_info={"implementation": "script-confirm"},
            environment_info=env.get_info(),
            num_trials=1,
            **limits,
        )
        Results(info=info, tasks=[task], simulations=[sim]).save(
            Path(revision + ".json")
        )
        digest = sha256(Path(revision + ".json").read_bytes()).hexdigest()
        Path(revision + ".state.json").write_text(
            json.dumps({"sha256": digest, "simulation_id": sim.id, "checks": checks})
        )
        print(
            revision,
            sim.reward_info.reward,
            sim.reward_info.reward_breakdown,
            sim.termination_reason,
        )


if __name__ == "__main__":
    main()
