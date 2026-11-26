"""Run the reviewed CN visual chain through the ordinary API loopback adapter."""
from hashlib import sha256
import json
from time import monotonic
from uuid import uuid4

import fresh_poster_agent_runtime as runtime
from fresh_poster_agent_bridge import NewPosterSession
from interactive_agent_bridge import SessionError, require
from interactive_agent_runtime import WORD, digest
import planned_poster
import poster_copy_executor

SELL_TOOL = "dt_run_registered_selling_skill"
ROLE_FILE = "runtime-agents/douyin-shop-ops/agent.md"
ROLE_SKILL = ".agents/skills/douyin-shop-ops-playbook/SKILL.md"


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def definition(root, relative, expected):
    path = root / relative
    require(path.resolve(strict=True) == path and path.stat().st_size < 24000, "registered_role_missing")
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    require(text.startswith(f"---\nname: {expected}\n") or text.startswith(f"---\r\nname: {expected}\r\n"),
            "registered_role_missing")
    return text, sha256(raw).hexdigest()


class OrdinaryVisualChain(NewPosterSession):
    """Only enabled under the explicitly isolated customer loopback profile."""

    def __init__(self, bench, task, ident, save, account_id, model_id):
        super().__init__(bench, task, ident, save)
        self.record.update(transport="ordinary_api_loopback", simulated=True, spend=0, token_plan_used=False,
                           provider_authorization="unverified", fixture_requests=0,
                           model_assignment={"account_id": account_id, "model_id": model_id,
                                             "provider": "bailian", "method": "workspace-payg"})
        self.account_id = account_id
        self.model_id = model_id
        self.model = model_id
        self.result_frame = None
        self.role_proof = None

    def request(self, messages, tools, phase):
        require(monotonic() < self.deadline and self.bench.ordinary_visual_chain_fixture, "session_deadline")
        child = self.bench.customer_models.operation_child("language", self.account_id, self.model_id)
        self.proc = child.proc
        message = child.operate("language", self.model_id, {"messages": messages, "tools": tools})["message"]
        self.record["fixture_requests"] += 1
        self.note("ordinary_loopback_response", phase=phase, worker_pid=self.proc.pid,
                  request_sha256=digest({"messages": messages, "tools": tools}), response_sha256=digest(message))
        return ("tool_calls" if message.get("tool_calls") else "stop"), message

    def __call__(self, messages, tools):
        return self.request(messages, tools, "main")

    def send(self, value):
        require(self.result_frame is None, "unexpected_tool_result")
        self.result_frame = value

    def receive_result(self):
        frame, self.result_frame = self.result_frame, None
        require(frame is not None, "missing_tool_roundtrip")
        return frame

    def emit_event(self, event, **row):
        if event == "foreground_confirmed":
            require(not self.confirmed and row["simulated"] is True and row["model"] == self.model_id,
                    "invalid_fixture_confirmation")
            self.confirmed = True
            self.note("ordinary_loopback_confirmed", model=self.model_id, tools_sha256=row["tools_sha256"])
            self.update("drafting")
        elif event == "model_request":
            refs = [{"call_id": call, "sha256": h} for call, h in self.calls.items()]
            require(self.confirmed and row["turn"] == self.models + 1 == len(refs) + 1
                    and self.models <= self.tool_turns and row["tool_results"] == refs, "wrong_model_history")
            self.models += 1
            self.note("interactive_model_turn", turn=self.models, returned_tool_results=refs)
        elif event == "model_tool_call":
            self.tool(row)
        elif event == "completed":
            refs = [{"call_id": call, "sha256": h} for call, h in self.calls.items()]
            require(not self.child_failed and self.child_id and self.role_proof and len(refs) == self.tool_turns
                    and row["turns"] == self.models == self.tool_turns + 1 and row["result_refs"] == refs
                    and row["acknowledgement_sha256"] == self.result_nonce_digest, "missing_tool_roundtrip")
            self.note("same_model_received_and_acknowledged_mall_tool", result_sha256=refs[-1]["sha256"])
            self.update("completed", mall_task_id=self.child_id, model_turns=self.models,
                        proof_scope="ordinary_api_loopback")
        else:
            raise SessionError("unexpected_visual_event")

    def run(self):
        try:
            boot = self.bootstrap()
            runtime.validate_boot(boot)
            runtime.exchange(boot, self, simulated=True, send_event=self.emit_event, receive_result=self.receive_result)
        except Exception as error:
            reason = str(error) if isinstance(error, (SessionError, runtime.Denied)) else "ordinary_visual_chain_failed"
            self.note("blocked", reason=reason)
            self.update("blocked", reason=reason, model_turns=self.models)
            self.on_blocked()
        finally:
            with self.bench.gate:
                self.bench.agent_active = self.bench.foreground_active = None

    def selling_point_new(self, task, _args, call):
        scope = poster_copy_executor.FRESH_TEST

        def execute(binding, prompt):
            fields = {"task_id": {"type": "string", "enum": [binding["task_id"]]},
                      "version": {"type": "integer", "enum": [binding["target_version"]]},
                      "skill_sha256": {"type": "string", "enum": [binding["skill_sha256"]]},
                      "title": {"type": "string"}, "subtitle": {"type": "string"}}
            tools = [{"type": "function", "function": {"name": SELL_TOOL,
                "description": "Return the assigned installed Skill's fact-bound copy.",
                "parameters": runtime.object_shape(fields)}}]
            model_binding = {key: binding[key] for key in (
                "task_id", "target_version", "site", "product_ref", "asset_sha256", "route", "skill", "skill_sha256")}
            messages = [
                {"role": "system", "content": prompt["guidance"]},
                {"role": "user", "content": json_text({"skill_binding": model_binding,
                    "product_facts": {"title": prompt["title"], "facts": prompt["facts"]}})},
            ]
            finish, reply = self.request(messages, tools, "registered_selling_skill")
            require(finish == "tool_calls" and len(reply["tool_calls"]) == 1, "registered_skill_no_tool")
            selected = reply["tool_calls"][0]
            answer = json.loads(selected["function"]["arguments"])
            require(selected["function"]["name"] == SELL_TOOL and selected["id"] != call
                    and WORD.fullmatch(selected["id"]) and isinstance(answer, dict) and set(answer) == set(fields)
                    and digest({k: answer[k] for k in ("task_id", "version", "skill_sha256")}) == digest({
                        "task_id": binding["task_id"], "version": binding["target_version"],
                        "skill_sha256": binding["skill_sha256"]}), "registered_skill_binding_mismatch")
            self.note("registered_selling_skill_model_result", parent_call_id=call,
                      invocation_id=selected["id"], binding=model_binding,
                      applied_guidance_sha256=digest(prompt["guidance"]))
            return {"binding": binding, "copy": {key: answer[key] for key in ("title", "subtitle")},
                    "invocation_id": selected["id"]}

        self.bench.run_reviewed_poster_copy(task, scope, execute, None)
        with self.bench.gate:
            actual = self.bench.task(task["id"])
            receipt = actual["run"]["workflow"]
            executions = [event for event in self.record["events"] if event["event"] == "registered_selling_skill_model_result"]
            require(actual["status"] == planned_poster.AWAITING_PLAN and receipt.get("execution_kind") == scope
                    and len(executions) == 1 and executions[0]["invocation_id"] == receipt["invocation_id"],
                    "local_skill_rejected")
        self.sell_nonce = uuid4().hex
        self.note("fresh_selling_point_skill", call_id=call, invocation_id=receipt["invocation_id"],
                  skill=receipt["skill"], receipt_sha256=receipt["copy_receipt_sha256"],
                  skill_sha256=receipt["skill_sha256"], execution_kind=scope)
        return {"status": "ok", "nonce": self.sell_nonce, "skill": receipt["skill"],
                "skill_sha256": receipt["skill_sha256"], "copy_receipt_sha256": receipt["copy_receipt_sha256"],
                "copy": actual["confirmed_copy"]}

    def mall_receipt(self, task):
        require(self.visual_outputs is not None and self.role_proof is None, "mall_visual_payload_missing")
        role, role_hash = definition(self.bench.project, ROLE_FILE, "douyin-shop-ops")
        guide, guide_hash = definition(self.bench.project, ROLE_SKILL, "douyin-shop-ops-playbook")
        pin = {"role_subsession_id": uuid4().hex, "parent_session_id": self.binding["session_id"],
               "task_id": task["id"], "version": self.binding["version"], "site": task["site"],
               "sku": task["source"]["sku"], "poster_release_sha256": self.release,
               "visual_receipt_sha256": digest(self.visual_outputs), "role_sha256": role_hash,
               "playbook_sha256": guide_hash}
        messages = [
            {"role": "system", "content": (
                "D&T registered mall role. Independent offline acceptance sub-session. Use the supplied role "
                "and playbook for local commodity-card intake only. Never claim live store or human approval. "
                "Check the same SKU and version and all three verified visual deliverables. "
                'Return JSON only with {"binding": <exact supplied binding>, "decision":"accept" or "hold"}.'
                "\n\n" + role + "\n\n" + guide)},
            {"role": "user", "content": json_text({"binding": pin, "visual": self.visual_outputs})},
        ]
        finish, reply = self.request(messages, [], "registered_mall_role")
        result = json.loads(reply["content"] or "null")
        require(finish == "stop" and isinstance(result, dict) and set(result) == {"binding", "decision"}
                and digest(result["binding"]) == digest(pin) and result["decision"] == "accept",
                "mall_role_binding_or_decision")
        self.role_proof = digest(result)
        self.note("registered_mall_role_accepted", binding=pin, response_sha256=self.role_proof,
                  role_file=ROLE_FILE, playbook_file=ROLE_SKILL, proof_scope="ordinary_api_loopback")
        local = super().mall_receipt(task)
        local["role_review"] = {"role_subsession_id": pin["role_subsession_id"],
                                "response_sha256": self.role_proof, "visual_receipt_sha256": pin["visual_receipt_sha256"]}
        return local
