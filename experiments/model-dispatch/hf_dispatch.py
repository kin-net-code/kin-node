"""One bounded text-inference attempt; trusted composition, untrusted task text.

No CLI, import-time network, ambient token lookup, retries or tool execution.
The HTTP worker is fixed code; it cannot execute a command supplied by a task.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import http.client
import json
import math
import multiprocessing
import os
from pathlib import Path
import re
import ssl
import stat
import time
import uuid
from typing import Protocol

ENDPOINT = "https://router.huggingface.co/v1/chat/completions"
HOST = "router.huggingface.co"
PATH = "/v1/chat/completions"
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,159}\Z")
LABEL = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")


class Rejected(Exception):
    """Only fixed public error codes cross this boundary."""


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


@dataclass(frozen=True)
class Model:
    key: str
    model_id: str
    provider: str
    tasks: frozenset[str]
    capabilities: frozenset[str]
    context_tokens: int
    output_tokens: int
    evidence_ref: str
    reviewed_until: float
    backend: str = "hugging-face"


@dataclass(frozen=True)
class Policy:
    tasks: frozenset[str]
    data_classes: frozenset[str]
    allowed_providers: frozenset[str] = frozenset()
    deployment_profile: str = "existing-account"
    max_input_bytes: int = 16384
    max_input_tokens: int = 8192
    max_output_tokens: int = 1024
    max_output_bytes: int = 16384
    max_response_bytes: int = 131072
    timeout_seconds: float = 30


@dataclass(frozen=True)
class Task:
    request_id: str
    kind: str
    text: str = field(repr=False)
    acceptable_models: tuple[str, ...]
    required_capabilities: frozenset[str]
    min_context_tokens: int
    max_output_tokens: int


@dataclass(frozen=True)
class Plan:
    request_id: str
    digest: str
    model_key: str
    provider: str
    data_class: str
    prompt_token_bound: int
    body: bytes = field(repr=False)
    backend: str = "hugging-face"


@dataclass(frozen=True)
class Permit:
    """Protected gate result; refs identify nonsecret records, never bearer data."""
    request_digest: str
    reservation_ref: str
    egress_ref: str
    expires_at: float


def _correlation_ref(value):
    """Bounded opaque-reference syntax; the trusted issuer ensures nonsecrecy."""
    if type(value) is not str or not 1 <= len(value) <= 71:
        return False
    if re.fullmatch(r"sha256:[0-9a-f]{64}", value):
        return True
    if value.startswith("urn:uuid:"):
        raw = value[9:]
        try:
            return str(uuid.UUID(raw)) == raw
        except ValueError:
            return False
    return False


def _authority_record(permit, plan, now):
    """Validate and snapshot before any permit-controlled value is serialized."""
    if (not isinstance(permit, Permit) or
            type(permit.request_digest) is not str or permit.request_digest != plan.digest or
            not _correlation_ref(permit.reservation_ref) or not _correlation_ref(permit.egress_ref) or
            type(permit.expires_at) not in (int, float) or
            not 0 < permit.expires_at <= 253402300799 or
            not math.isfinite(permit.expires_at) or now >= permit.expires_at):
        raise Rejected("spend_or_egress_not_authorized")
    return {"schema": "inference-authority-receipt/1", "request_id": plan.request_id,
            "request_digest": plan.digest, "source": "caller-supplied-permit",
            "reservation_ref": permit.reservation_ref, "egress_ref": permit.egress_ref,
            "expires_at": permit.expires_at}


@dataclass(frozen=True)
class Result:
    status: str
    code: str
    request_id: str
    request_digest: str
    model_key: str
    text: str | None = field(default=None, repr=False)
    untrusted_output: bool = True
    billing_status: str = "unverified"
    backend: str = "hugging-face"
    requested_provider: str = ""


def _directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    info = os.fstat(fd)
    if info.st_uid not in {0, os.geteuid()} or stat.S_IMODE(info.st_mode) != 0o700:
        os.close(fd)
        raise Rejected("protected_directory_required")
    return fd


def _credential(path: Path):
    """Reads only the explicitly installed reference, with no ambient discovery."""
    directory = fd = None
    try:
        if not path.is_absolute():
            raise ValueError()
        directory = _directory(path.parent)
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=directory)
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                info.st_uid not in {0, os.geteuid()} or
                stat.S_IMODE(info.st_mode) != 0o600 or not 16 <= info.st_size <= 512):
            raise ValueError()
        token = os.read(fd, 513).decode("ascii").strip()
        if not token or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise ValueError()
        return token
    except Exception:
        raise Rejected("credential_unavailable") from None
    finally:
        if fd is not None:
            os.close(fd)
        if directory is not None:
            os.close(directory)


def _write_once(directory, name, value):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=directory)
    with os.fdopen(fd, "wb") as stream:
        stream.write(canonical(value) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.fsync(directory)


def _http_exchange(body, token, timeout, maximum):
    """Fixed HTTPS request; no redirects, proxy env, cookies or decompression."""
    connection = http.client.HTTPSConnection(HOST, timeout=timeout,
                                            context=ssl.create_default_context())
    try:
        connection.request("POST", PATH, body=body, headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json", "Accept": "application/json",
            "Accept-Encoding": "identity"})
        response = connection.getresponse()
        content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
        encoding = response.getheader("Content-Encoding", "identity").lower()
        # Error/redirect bodies can contain reflected credentials. Never read them.
        if response.status != 200:
            return response.status, content_type, encoding, b""
        return response.status, content_type, encoding, response.read(maximum + 1)
    finally:
        connection.close()


def _http_worker(buffer, length, body, token, timeout, maximum):
    try:
        status, content_type, encoding, body = _http_exchange(body, token, timeout, maximum)
        result = canonical({"status": status, "content_type": content_type,
                            "encoding": encoding, "body_hex": body.hex()})
        if len(result) > len(buffer):
            raise ValueError()
    except BaseException:
        result = b'{"transport_error":true}'
    buffer[:len(result)] = result
    length.value = len(result)


class HFTransport:
    """A fixed worker gives DNS/connect/headers/body one overall wall timeout."""
    def __call__(self, body, token, timeout, maximum):
        context = multiprocessing.get_context("spawn")
        # Shared bounded bytes avoid an unbounded recv after a partial pipe frame.
        buffer = context.RawArray("B", 2 * maximum + 16384)
        length = context.RawValue("i", 0)
        worker = context.Process(target=_http_worker,
                                 args=(buffer, length, body, token, timeout, maximum), daemon=True)
        try:
            started = time.monotonic()
            worker.start()
            remaining = timeout - (time.monotonic() - started)
            if remaining > 0:
                worker.join(timeout=remaining)
            if remaining <= 0 or worker.is_alive():
                raise TimeoutError()
            if worker.exitcode != 0 or not 0 < length.value <= len(buffer):
                raise OSError()
            value = json.loads(bytes(buffer[:length.value]))
            if value.get("transport_error"):
                raise OSError()
            return value["status"], value["content_type"], value["encoding"], bytes.fromhex(value["body_hex"])
        finally:
            if worker.pid is not None:
                if worker.is_alive():
                    worker.kill()
                worker.join(timeout=1)


class InferenceAdapter(Protocol):
    """Trusted installed backend; tasks never supply an adapter or destination."""
    name: str
    destination: str
    supported_capabilities: frozenset[str]
    def validate_model(self, model: Model) -> bool: ...
    def authorize_profile(self, policy: Policy) -> None: ...
    def build_body(self, model: Model, messages: list, output_tokens: int) -> bytes: ...
    def execute(self, plan: Plan, credential: str, policy: Policy, output_tokens: int) -> tuple: ...


class HuggingFaceAdapter:
    name = "hugging-face"
    destination = ENDPOINT
    supported_capabilities = frozenset({"text"})

    def __init__(self, transport):
        self.transport = transport

    def validate_model(self, model):
        return bool(MODEL_ID.fullmatch(model.model_id))

    def authorize_profile(self, policy):
        # Current official chat routing involves OpenRouter. HF-only execution
        # needs a separately verified dedicated/Space adapter, never fallback.
        if policy.deployment_profile == "hf-hosted-only":
            raise Rejected("hf_hosted_route_unavailable")

    def build_body(self, model, messages, output_tokens):
        return canonical({"model": model.model_id + ":" + model.provider,
                          "messages": messages, "max_tokens": output_tokens,
                          "stream": False})

    def execute(self, plan, credential, policy, output_tokens):
        if not re.fullmatch(r"hf_[A-Za-z0-9]{13,250}", credential):
            raise Rejected("credential_unavailable")
        wire = self.transport(plan.body, credential, policy.timeout_seconds,
                              policy.max_response_bytes)
        return self._response(wire, output_tokens, credential, plan, policy)

    def _response(self, wire, output_limit, token, plan, policy):
        try:
            status, content_type, encoding, body = wire
            if not integer(status, 100, 599):
                raise ValueError()
            if 300 <= status <= 399:
                return "unknown", "redirect_refused", None
            if status != 200:
                return "unknown", "provider_error", None
            if (content_type != "application/json" or encoding != "identity" or
                    not isinstance(body, bytes) or len(body) > policy.max_response_bytes):
                raise ValueError()
            def unique(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError()
                    result[key] = value
                return result
            value = json.loads(body, object_pairs_hook=unique,
                               parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            requested = json.loads(plan.body)["model"]
            if value.get("model") not in {requested, requested.rsplit(":", 1)[0]}:
                raise ValueError()
            choices = value["choices"]
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError()
            choice = choices[0]
            message = choice["message"]
            text = message["content"]
            if (message.get("role") != "assistant" or message.get("tool_calls") or
                    message.get("function_call") or not isinstance(text, str) or
                    len(text.encode("utf-8")) > policy.max_output_bytes or token in text):
                raise ValueError()
            usage = value.get("usage")
            if usage is not None:
                for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    if not integer(usage[name], 0, 4_000_000):
                        raise ValueError()
                if (usage["completion_tokens"] > output_limit or
                        usage["prompt_tokens"] > plan.prompt_token_bound or
                        usage["total_tokens"] != usage["prompt_tokens"] + usage["completion_tokens"]):
                    raise ValueError()
            if choice.get("finish_reason") == "length":
                return "limited", "output_limit_reached", text
            if choice.get("finish_reason") != "stop":
                return "unknown", "completion_not_confirmed", None
            return "completed", "text_received", text
        except Exception:
            return "unknown", "invalid_provider_response", None


class Dispatcher:
    """All constructor inputs and data_class come from trusted composition.

    token_bound(model, messages) must count/bound the selected tokenizer AND chat
    template. reserve(plan) must atomically reserve externally enforced spend and
    authorize this exact data egress. Neither hook can be supplied by a model.
    """
    def __init__(self, catalog, policy, *, state_dir, credential_file,
                 token_bound, reserve, transport=None, adapter=None, clock=time.time):
        self.catalog = tuple(catalog)
        self.policy = policy
        self.state_dir = Path(state_dir)
        self.credential_file = Path(credential_file)
        self.token_bound = token_bound
        self.reserve = reserve
        self.adapter = adapter if adapter is not None else HuggingFaceAdapter(transport if transport is not None else HFTransport())
        self.clock = clock
        if (not self.catalog or len(self.catalog) > 32 or
                len({m.key for m in self.catalog}) != len(self.catalog)):
            raise Rejected("invalid_catalog")
        for m in self.catalog:
            if (not LABEL.fullmatch(m.key) or not isinstance(m.model_id, str) or not 1 <= len(m.model_id) <= 256 or
                    m.backend != self.adapter.name or not self.adapter.validate_model(m) or
                    not LABEL.fullmatch(m.provider) or m.provider in {"auto", "fastest", "cheapest", "preferred"} or
                    not m.tasks or not m.capabilities or not m.evidence_ref or
                    not integer(m.context_tokens, 1, 2_000_000) or
                    not integer(m.output_tokens, 1, m.context_tokens) or
                    not math.isfinite(m.reviewed_until)):
                raise Rejected("invalid_catalog")
        limits = ((policy.max_input_bytes, 262144), (policy.max_input_tokens, 131072),
                  (policy.max_output_tokens, 8192), (policy.max_output_bytes, 262144),
                  (policy.max_response_bytes, 1048576))
        if (any(not integer(value, 1, ceiling) for value, ceiling in limits) or
                policy.max_output_bytes > policy.max_response_bytes or
                not math.isfinite(policy.timeout_seconds) or not 0 < policy.timeout_seconds <= 120):
            raise Rejected("invalid_policy")
        if policy.deployment_profile not in {"hf-hosted-only", "existing-account"}:
            raise Rejected("invalid_policy")

    def plan(self, task, *, data_class):
        p = self.policy
        self.adapter.authorize_profile(p)
        try:
            if str(uuid.UUID(task.request_id)) != task.request_id:
                raise ValueError()
            text_bytes = task.text.encode("utf-8")
            if (task.kind not in p.tasks or data_class not in p.data_classes or
                    not isinstance(task.required_capabilities, frozenset) or
                    any(not isinstance(x, str) or not LABEL.fullmatch(x) for x in task.required_capabilities) or
                    not isinstance(task.acceptable_models, tuple) or
                    not text_bytes or len(text_bytes) > p.max_input_bytes or
                    not task.acceptable_models or len(task.acceptable_models) > 32 or
                    len(set(task.acceptable_models)) != len(task.acceptable_models) or
                    not set(task.acceptable_models) <= {m.key for m in self.catalog} or
                    not integer(task.max_output_tokens, 1, p.max_output_tokens) or
                    not integer(task.min_context_tokens, 1, 2_000_000)):
                raise ValueError()
        except (TypeError, ValueError, AttributeError, UnicodeError):
            raise Rejected("invalid_or_forbidden_task") from None
        if not task.required_capabilities <= self.adapter.supported_capabilities:
            raise Rejected("requirements_unmet")
        messages = [{"role": "user", "content": task.text}]
        for m in self.catalog:  # trusted operator preference order, never size fallback
            if (m.provider not in p.allowed_providers or
                    m.key not in task.acceptable_models or task.kind not in m.tasks or
                    not task.required_capabilities <= m.capabilities or
                    self.clock() >= m.reviewed_until or
                    m.context_tokens < task.min_context_tokens or m.output_tokens < task.max_output_tokens):
                continue
            try:
                bound = self.token_bound(m, messages)
            except Exception:
                raise Rejected("token_accounting_unavailable") from None
            if not integer(bound, 1, p.max_input_tokens) or bound + task.max_output_tokens > m.context_tokens:
                continue
            body = self.adapter.build_body(m, messages, task.max_output_tokens)
            digest = hashlib.sha256(canonical({"request_id": task.request_id,
                "endpoint": self.adapter.destination, "backend": self.adapter.name, "data_class": data_class,
                "model_key": m.key, "prompt_token_bound": bound,
                "body_sha256": hashlib.sha256(body).hexdigest()})).hexdigest()
            return Plan(task.request_id, digest, m.key, m.provider, data_class, bound, body, self.adapter.name)
        raise Rejected("requirements_unmet")

    def dispatch(self, task, *, data_class):
        plan = self.plan(task, data_class=data_class)
        directory = None
        claimed = sent = False
        authority_link = None
        status, code, output = "rejected", "local_boundary_unavailable", None
        try:
            directory = _directory(self.state_dir)
            try:
                _write_once(directory, plan.request_id + ".attempt.json", {
                    "request_id": plan.request_id, "digest": plan.digest,
                    "model_key": plan.model_key, "requested_provider": plan.provider, "backend": plan.backend,
                    "state": "attempt_reserved", "outcome_if_interrupted": "unknown"})
            except FileExistsError:
                raise Rejected("request_already_attempted") from None
            claimed = True
            permit = self.reserve(plan)
            authority = _authority_record(permit, plan, self.clock())
            authority_name = plan.request_id + ".authority.json"
            try:
                _write_once(directory, authority_name, authority)
            except Exception:
                # The external gate may have reserved budget. Retain uncertainty
                # and the attempt marker; never proceed or automatically replay.
                raise Rejected("authority_receipt_unavailable") from None
            authority_link = {"ref": authority_name,
                "sha256": hashlib.sha256(canonical(authority) + b"\n").hexdigest()}
            if self.clock() >= authority["expires_at"]:
                raise Rejected("permit_expired")
            token = _credential(self.credential_file)
            if self.clock() >= authority["expires_at"]:
                raise Rejected("permit_expired")
            sent = True  # any exception from transport has uncertain provider/billing outcome
            status, code, output = self.adapter.execute(plan, token, self.policy, task.max_output_tokens)
        except Rejected as exc:
            if not claimed:
                raise
            code = str(exc) if str(exc) in {"credential_unavailable", "permit_expired", "spend_or_egress_not_authorized", "authority_receipt_unavailable"} else "authorization_unavailable"
            if code == "authority_receipt_unavailable":
                status = "unknown"
        except Exception:
            status, code = ("unknown", "transport_outcome_unknown") if sent else ("rejected", "local_boundary_unavailable")
        finally:
            if directory is not None:
                if claimed:
                    try:
                        _write_once(directory, plan.request_id + ".receipt.json", {
                            "request_id": plan.request_id, "digest": plan.digest,
                            "model_key": plan.model_key, "status": status,
                            "code": code, "billing_status": "unverified",
                            "authority_receipt": authority_link})
                    except Exception:
                        status, code, output = "unknown", "receipt_unavailable", None
                os.close(directory)
        return Result(status, code, plan.request_id, plan.digest, plan.model_key, output,
                      backend=plan.backend, requested_provider=plan.provider)

