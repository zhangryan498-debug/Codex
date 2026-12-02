"""Provider operations scoped to a saved local workbench task."""
from hashlib import sha256
import json
import re
from threading import Event, Thread, current_thread

from copy_constraints import copy_schema, model_width_guidance, normalize_copy
from local_cli_subscription import CLIError
from provider_inference_wire import InferenceWireError
from provider_model_workspace import KEY_LIKE, PURPOSES
from provider_task_state import OperationSpec, OperationStateError, OperationStore

PATH = re.compile(r"/api/tasks/([0-9a-f]{32})/provider-operations(?:/([0-9a-f]{64})/(poll|output|stop))?")
DIGEST = re.compile(r"[0-9a-f]{64}")
NONCE = re.compile(r"[0-9a-f]{32}")
START_FIELDS = {"approved", "purpose", "account_id", "model_id", "prompt", "task_version", "revision"}
CLI_START_FIELDS = {"attempt_id", "cli_revision"}
LANGUAGE_TOOL = "dt_propose_selling_points"
BUSY_STATES = {"submitting", "submitted", "pending", "unknown"}
REJECTIONS = {"provider_permission_denied", "provider_rate_limited", "invalid_payload", "unsupported_route"}
EXTENSIONS = {"language": "json", "image": "png", "video": "mp4"}


class TaskModelError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code = status, code
        super().__init__(message)


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def task_binding(task):
    source = task["source"]
    version = max((v["version"] for v in task.get("versions", ())), default=1)
    details = {field: task.get(field) for field in (
        "title", "facts", "site", "confirmed_copy", "foreground_detail", "versions"
    )}
    details.update(source=source, version=version)
    return version, sha256(packed(details)).hexdigest()


def model_input(task, purpose, prompt):
    if purpose != "language":
        limit = 2100 if purpose == "image" else 5000
        if not 0 < len(prompt) <= limit:
            raise TaskModelError(400, "prompt_required", f"请填写 1 至 {limit} 字的生成说明。")
        return {"prompt": prompt}
    if task.get("confirmed_copy"):
        raise TaskModelError(409, "copy_already_confirmed", "本任务已有确认文案，请沿用。")
    if len(prompt) > 500:
        raise TaskModelError(400, "prompt_too_long", "语言补充说明最多 500 字。")
    saved = {"product": task["title"], "facts": task["facts"]}
    if prompt:
        saved["instruction"] = prompt
    return {
        "messages": [
            {"role": "system", "content": (
                "You are preparing a draft selling point for human review. Use only the confirmed product facts "
                "in the user message. Do not invent product claims. Call the supplied function to propose the draft. "
                + model_width_guidance()
            )},
            {"role": "user", "content": packed(saved).decode("utf-8")},
        ],
        "tools": [{
            "type": "function",
            "function": {"name": LANGUAGE_TOOL, "description": "Propose a title and subtitle for human review.",
                         "parameters": copy_schema()},
        }],
    }


def language_candidate(result):
    try:
        call, = result["message"]["tool_calls"]
        if call["function"]["name"] != LANGUAGE_TOOL:
            raise ValueError
        data = json.loads(call["function"]["arguments"])
        if not isinstance(data, dict) or set(data) != {"title", "subtitle"}:
            raise ValueError
        candidate = {field: normalize_copy(data[field], field) for field in ("title", "subtitle")}
        if any(KEY_LIKE.search(text) for text in candidate.values()):
            raise ValueError
        return packed(candidate)
    except (ValueError, KeyError, TypeError, RecursionError):
        raise InferenceWireError("language_tool_missing_or_invalid") from None


class TaskModelOperations:
    def __init__(self, root, models, task_lookup, gate):
        self.db = OperationStore(root / "provider-task-operations")
        self.db.recover_cli()
        self.models = models
        self.task_lookup = task_lookup
        self.gate = gate
        self.active = {}
        self.cli_workers = set()
        self.poll_errors = {}

    def summary(self, task_id):
        with self.gate:
            task = self.task_lookup(task_id)
            version, revision = task_binding(task)
            records = [self.public(row) for row in self.db.operations_by_task(task_id)]
            return {"task_id": task_id, "version": version, "revision": revision, "operations": records}

    def public(self, record):
        spec = OperationSpec(**record["binding"])
        state = record["state"]
        if state == "submitting" and spec.operation_id not in self.active:
            record = (self.db.failed(spec, "cli_interrupted") if spec.cli_attempt is not None
                      else self.db.unknown(spec, "operation_interrupted"))
            state = record["state"]
        result = {
            "id": spec.operation_id, "purpose": spec.purpose,
            "state": "succeeded" if state == "done" else state, "account_id": spec.provider_account,
            "model_id": spec.model, "task_version": int(spec.task_version), "revision": spec.task_revision,
            "job_id": record["job_id"], "error": record["reason_code"] or self.poll_errors.get(spec.operation_id),
            "fixture": bool(self.models.fixture),
        }
        if spec.cli_attempt is not None:
            result["submission_may_have_started"] = record["submission_may_have_started"]
        if state == "done":
            result["sha256"] = record["output_sha256"]
            result["output_href"] = f"/api/tasks/{spec.task_id}/provider-operations/{spec.operation_id}/output"
            if spec.purpose == "language":
                data, _ = self.db.read_output(spec)
                candidate = json.loads(data)
                result["preview"] = candidate["title"] + "\n" + candidate["subtitle"]
        return result

    def start(self, task_id, request, *, interactive=False):
        cli_request = set(request) == START_FIELDS | CLI_START_FIELDS
        if ((not cli_request and set(request) != START_FIELDS)
                or request["approved"] is not True or type(request["task_version"]) is not int
                or any(not isinstance(request[k], str) for k in ("purpose", "account_id", "model_id", "prompt", "revision"))
                or request["purpose"] not in PURPOSES
                or (cli_request and any(not isinstance(request[key], str) or not NONCE.fullmatch(request[key])
                                        for key in CLI_START_FIELDS))):
            raise TaskModelError(400, "approval_required", "请在当前任务确认调用的账户、模型和版本。")
        if cli_request and not interactive:
            raise TaskModelError(400, "cli_interactive_only", "请在工作台确认本次语言模型调用。")
        purpose = request["purpose"]
        with self.gate:
            task = self.task_lookup(task_id)
            source = task["source"]
            asset = source.get("sha256", "")
            if (source.get("kind") != "local_upload" or not DIGEST.fullmatch(asset)
                    or task.get("site") not in {"CN", "PH"} or task.get("kind")):
                raise TaskModelError(400, "task_scope", "请先保存带商品原图的本机商品任务。")
            version, revision = task_binding(task)
            if (request["task_version"], request["revision"]) != (version, revision):
                raise TaskModelError(409, "task_changed", "任务内容已有更新，请刷新并确认新版本。")
            self.models.cli_language_only(purpose, request["account_id"])
            payload = model_input(task, purpose, request["prompt"].strip())
            if KEY_LIKE.search(packed(payload).decode("utf-8")):
                raise TaskModelError(400, "protected_text", "提交内容疑似含密钥，请移除后再确认。")
            try:
                spec = OperationSpec(task_id, version, revision, purpose, request["account_id"], request["model_id"],
                                     sha256(packed(payload)).hexdigest(), asset, request.get("attempt_id"))
            except ValueError:
                raise TaskModelError(400, "invalid_selection", "请重新选择用途模型。") from None
            existing = self.db.get(spec)
            if existing:
                return self.public(existing)
            if purpose == "video":
                for record in self.db.operations_by_task(task_id):
                    if record["binding"]["purpose"] == "video" and record["state"] in BUSY_STATES:
                        raise TaskModelError(409, "existing_video", "该任务已有视频提交或提交结果不明，请先核对现有回执。")
            child = self.models.operation_child(purpose, spec.provider_account, spec.model,
                                                cli_revision=request.get("cli_revision"))
            try:
                record, created = self.db.start(spec)
            except Exception:
                child.operation_gate.release()
                raise
            if created:
                self.launch(spec, child, "video_submit" if purpose == "video" else purpose, payload)
            else:
                child.operation_gate.release()
            return self.public(record)

    def find(self, task_id, ident):
        self.task_lookup(task_id)
        row = self.db.lookup(task_id, ident)
        if row is None:
            raise TaskModelError(404, "missing_operation", "此任务没有这条回执。")
        return row, OperationSpec(**row["binding"])

    def poll(self, task_id, ident, payload):
        if payload != {"approved": True} or payload.get("approved") is not True:
            raise TaskModelError(400, "approval_required", "请在本机任务中确认查询。")
        with self.gate:
            row, spec = self.find(task_id, ident)
            if spec.purpose != "video" or not row["job_id"] or row["state"] not in {"submitted", "pending"}:
                raise TaskModelError(409, "no_pollable_video", "当前没有可查询的视频任务号。")
            if ident not in self.active:
                child = self.models.operation_child("video", spec.provider_account, spec.model, continuation=True)
                self.launch(spec, child, "video_status", {"task_id": row["job_id"]})
            return self.public(row)

    def stop(self, task_id, ident, payload):
        if payload != {"approved": True} or payload.get("approved") is not True:
            raise TaskModelError(400, "approval_required", "请在工作台确认停止。")
        with self.gate:
            row, spec = self.find(task_id, ident)
            if spec.cli_attempt is None or spec.purpose != "language":
                raise TaskModelError(409, "not_cli_language_operation",
                                     "只有本地命令行订阅的文案任务可以在这里停止，该任务记录保持不变。")
            if ident not in self.active:
                return self.public(row)
            cancel, completed = self.active[ident]
            cancel.cancel()
        completed.wait()
        with self.gate:
            return self.public(self.db.get(spec))

    def launch(self, spec, child, operation, payload):
        ident = spec.operation_id
        is_cli = spec.cli_attempt is not None
        self.active[ident] = (child.cancel, Event()) if is_cli else None
        worker = Thread(target=self.execute, args=(spec, child, operation, payload), daemon=True)
        try:
            if is_cli:
                self.cli_workers.add(worker)
            worker.start()
        except RuntimeError:
            self.active.pop(ident)
            self.cli_workers.discard(worker)
            child.operation_gate.release()
            if is_cli:
                self.db.failed(spec, "cli_failed")
            elif operation != "video_status":
                self.db.failed(spec, "worker_start_failed")
            raise

    def execute(self, spec, child, operation, payload):
        if spec.cli_attempt is not None:
            self.execute_cli(spec, child, operation, payload)
            return
        poll_error = None
        try:
            result = child.operate(operation, spec.model, payload)
            if operation == "language":
                self.db.finish(spec, language_candidate(result), media_type="application/json")
            elif operation == "image":
                self.db.finish(spec, result["media"], media_type=result["mime_type"])
            elif operation == "video_submit":
                self.db.submitted(spec, result["task_id"])
                self.update_video(spec, result)
            else:
                self.update_video(spec, result)
                if result["status"] == "unknown":
                    poll_error = "video_status_unknown"
        except (InferenceWireError, OperationStateError, OSError, ValueError, TypeError, KeyError) as error:
            code = error.code if isinstance(error, InferenceWireError) else "operation_interrupted"
            if operation == "video_submit":
                row = self.db.get(spec)
                if row["state"] == "submitting":
                    if code in REJECTIONS:
                        self.db.failed(spec, code)
                    else:
                        self.db.unknown(spec, "submission_uncertain")
            elif operation != "video_status":
                self.db.failed(spec, code)
            else:
                poll_error = code
        finally:
            with self.gate:
                if operation == "video_status":
                    if poll_error:
                        self.poll_errors[spec.operation_id] = poll_error
                    else:
                        self.poll_errors.pop(spec.operation_id, None)
                self.active.pop(spec.operation_id)

    def execute_cli(self, spec, child, operation, payload):
        ident = spec.operation_id
        cancel, completed = self.active[ident]

        def mark_submission():
            with self.gate:
                if cancel.cancelled():
                    raise CLIError("cancelled")
                self.db.mark_cli_submission(spec)

        try:
            try:
                result = child.operate(operation, spec.model, payload, before_write=mark_submission)
                candidate = language_candidate(result)
                with self.gate:
                    if cancel.cancelled():
                        raise CLIError("cancelled")
                    self.db.finish(spec, candidate, media_type="application/json")
                return
            except CLIError as error:
                code = "cli_" + error.code
            except InferenceWireError:
                code = "cli_bad_response"
            except Exception:
                code = "cli_failed"
            with self.gate:
                self.db.failed(spec, "cli_cancelled" if cancel.cancelled() else code)
        finally:
            with self.gate:
                child.operation_gate.release()
                self.active.pop(ident)
                self.cli_workers.discard(current_thread())
                completed.set()

    def wait_for_cli_workers(self):
        with self.gate:
            workers = tuple(self.cli_workers)
        for worker in workers:
            worker.join()

    def update_video(self, spec, result):
        job_id, status = result["task_id"], result["status"]
        if status in {"pending", "running"} and self.db.get(spec)["state"] == "submitted":
            self.db.pending(spec, job_id)
        elif status == "succeeded":
            self.db.finish(spec, result["media"], media_type=result["mime_type"], job_id=job_id)
        elif status in {"failed", "canceled"}:
            self.db.failed(spec, "video_" + status, job_id=job_id)

    def output(self, task_id, ident):
        with self.gate:
            row, spec = self.find(task_id, ident)
            if row["state"] != "done":
                raise TaskModelError(409, "output_unavailable", "任务尚无可取回的结果。")
            data, mime = self.db.read_output(spec)
            return data, mime, f"{spec.purpose}-v{spec.task_version}.{EXTENSIONS[spec.purpose]}"
