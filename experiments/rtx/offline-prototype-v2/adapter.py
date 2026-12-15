"""Offline-reviewable Ollama adapter. Importing this module opens no sockets."""

import http.client
import ipaddress
import json
import math
import re
import threading
import time
from dataclasses import dataclass

MODEL = "qwen3:8b"
MAX_PROMPT = 8192
MAX_RESPONSE = 262_144
MAX_CTX = 2048
MAX_PREDICT = 128
CONNECT_TIMEOUT = 3.0
RESPONSE_TIMEOUT = 110.0
PS_TIMEOUT = 3.0
DEADLINE = 120.0
KEEP_ALIVE = 120
PORT = 11434
_IN_FLIGHT = threading.Lock()  # Across adapter instances in this process.


class ProbeError(Exception):
    """Sanitized failure; contains neither request nor response content."""


def _integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ProbeError("invalid integer")
    return value


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ProbeError("duplicate JSON key")
        result[key] = value
    return result


def _decode(raw):
    if type(raw) is not bytes or len(raw) > MAX_RESPONSE:
        raise ProbeError("invalid response size")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, UnicodeError, RecursionError):
        raise ProbeError("invalid JSON") from None
    if type(value) is not dict:
        raise ProbeError("invalid response object")
    return value


def _prompt(value):
    if type(value) is not str or not 1 <= len(value) <= MAX_PROMPT:
        raise ProbeError("invalid prompt")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        raise ProbeError("invalid prompt encoding") from None
    if not 1 <= size <= MAX_PROMPT:
        raise ProbeError("invalid prompt size")


def _remaining(deadline, cap=DEADLINE):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ProbeError("deadline exceeded")
    return min(cap, remaining)


def _request_body(prompt, num_ctx, num_predict):
    _prompt(prompt)
    _integer(num_ctx, 256, MAX_CTX)
    _integer(num_predict, 1, MAX_PREDICT)
    return json.dumps({"model": MODEL, "prompt": prompt, "stream": False,
                       "think": False, "keep_alive": KEEP_ALIVE,
                       "options": {"num_ctx": num_ctx, "num_predict": num_predict}},
                      ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class _StrictResponse(http.client.HTTPResponse):
    """Validate chunk delimiters; stdlib otherwise discards them unchecked."""

    def _read_next_chunk_size(self):
        line = self.fp.readline(8193)
        token = r"[!#$%&'*+.^_`|~0-9A-Za-z-]+"
        quoted = r'"(?:[\x20-\x21\x23-\x5b\x5d-\x7e]|\\[\x20-\x7e])*"'
        pattern = rf"[0-9A-Fa-f]+(?:;{token}(?:=(?:{token}|{quoted}))?)*\r\n"
        if len(line) > 8192 or not re.fullmatch(pattern.encode(), line):
            raise ProbeError("invalid chunk header")
        size = int(line.split(b";", 1)[0].strip(), 16)
        if size > MAX_RESPONSE:
            raise ProbeError("response too large")
        return size

    def _get_chunk_left(self):
        left = self.chunk_left
        if left is None or left == 0:
            if left == 0 and self._safe_read(2) != b"\r\n":
                raise ProbeError("invalid chunk delimiter")
            left = self._read_next_chunk_size()
            if left == 0:
                # No trailers are needed by this protocol; reject hidden metadata.
                if self.fp.readline(8193) != b"\r\n":
                    raise ProbeError("unexpected or truncated chunk trailer")
                self._close_conn()
                left = None
            self.chunk_left = left
        return left


class HttpTransport:
    """Explicit opt-in transport; use only inside the future isolated broker.

    Uses a numeric RFC1918 inventory address, never DNS, proxies or redirects.
    Socket timeouts are cooperative; the broker supervisor MUST enforce the
    wall-clock deadline by terminating the worker (see README).
    """

    def __init__(self, inventory_host, inventory_port=11434):
        try:
            address = ipaddress.IPv4Address(inventory_host)
            networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
            if type(inventory_host) is not str or not any(
                    address in ipaddress.IPv4Network(net) for net in networks):
                raise ValueError()
        except (ValueError, TypeError):
            raise ProbeError("invalid inventory host") from None
        _integer(inventory_port, PORT, PORT)
        self.__target = (str(address), inventory_port)

    def exchange(self, operation, body, deadline):
        # Even direct transport calls cannot supply paths, headers or options.
        if type(deadline) not in (int, float) or not math.isfinite(deadline):
            raise ProbeError("invalid deadline")
        if operation == "ps" and body is None:
            method, path = "GET", "/api/ps"
        elif operation == "generate":
            data = _decode(body)
            try:
                options = data["options"]
                if (set(data) != {"model", "prompt", "stream", "think", "keep_alive", "options"}
                        or data["model"] != MODEL or data["stream"] is not False
                        or data["think"] is not False
                        or type(data["keep_alive"]) is not int
                        or data["keep_alive"] != KEEP_ALIVE or type(options) is not dict
                        or set(options) != {"num_ctx", "num_predict"}):
                    raise ProbeError("invalid request")
                body = _request_body(data["prompt"], options["num_ctx"],
                                     options["num_predict"])
            except KeyError:
                raise ProbeError("invalid request") from None
            method, path = "POST", "/api/generate"
        else:
            raise ProbeError("operation forbidden")
        connection = http.client.HTTPConnection(*self.__target,
                                                timeout=_remaining(deadline, CONNECT_TIMEOUT))
        connection.response_class = _StrictResponse
        response = None
        phase_cap = RESPONSE_TIMEOUT if operation == "generate" else PS_TIMEOUT
        try:
            connection.connect()
            sock = connection.sock
            sock.settimeout(_remaining(deadline, CONNECT_TIMEOUT))
            connection.request(method, path, body=body,
                               headers={"Content-Type": "application/json",
                                        "Accept": "application/json",
                                        "Connection": "close"})
            sock.settimeout(_remaining(deadline, phase_cap))
            response = connection.getresponse()
            if response.status != 200:
                raise ProbeError("unexpected HTTP status")
            def single(name, default=None):
                values = response.headers.get_all(name, [])
                if len(values) > 1:
                    raise ProbeError("ambiguous response headers")
                return values[0] if values else default

            if single("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                raise ProbeError("unexpected content type")
            if single("Content-Encoding", "identity").strip().lower() != "identity":
                raise ProbeError("encoded response forbidden")
            length = single("Content-Length")
            transfer = single("Transfer-Encoding")
            if transfer is not None:
                if length is not None or transfer.strip().lower() != "chunked":
                    raise ProbeError("ambiguous response framing")
                if not response.chunked:
                    raise ProbeError("chunk decoding unavailable")
            if length is not None:
                if not length.isascii() or not length.isdigit() or len(length) > 10:
                    raise ProbeError("invalid response length")
                if int(length) > MAX_RESPONSE:
                    raise ProbeError("response too large")
            chunks, size = [], 0
            while True:
                # Retain the socket even when HTTPConnection relinquishes it.
                sock.settimeout(_remaining(deadline, phase_cap))
                chunk = response.read1(min(8192, MAX_RESPONSE + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_RESPONSE:
                    raise ProbeError("response too large")
            _remaining(deadline)
            if length is not None and size != int(length):
                raise ProbeError("truncated response")
            raw = b"".join(chunks)
            _decode(raw)
            return raw
        except (OSError, http.client.HTTPException, ValueError):
            raise ProbeError("transport failed") from None
        finally:
            if response is not None:
                response.close()
            connection.close()


@dataclass(frozen=True)
class Result:
    text: str
    eval_count: int
    eval_duration: int  # Nanoseconds reported by Ollama.
    tokens_per_second: float
    load_duration: int  # Nanoseconds reported by Ollama.
    size: int          # Bytes, selected model from post-generation /api/ps.
    size_vram: int     # Reported residency, not proof of GPU execution.
    digest: str
    context_length: int


class Adapter:
    def __init__(self, transport, *, pinned_digest):
        if type(pinned_digest) is not str or not re.fullmatch(r"[0-9a-f]{64}", pinned_digest):
            raise ProbeError("invalid pinned SHA256 digest")
        self._digest = pinned_digest
        self._transport = transport

    def generate(self, prompt, *, num_ctx=2048, num_predict=128):
        body = _request_body(prompt, num_ctx, num_predict)
        if not _IN_FLIGHT.acquire(blocking=False):
            raise ProbeError("inference busy")
        try:
            deadline = time.monotonic() + DEADLINE
            generated = self._call("generate", body, deadline)
            if (generated.get("model") != MODEL or generated.get("done") is not True
                    or "error" in generated or type(generated.get("response")) is not str
                    or generated.get("thinking", "") != ""
                    or generated.get("digest", self._digest) != self._digest):
                raise ProbeError("invalid generation")
            output = generated["response"]
            try:
                if not output.strip() or len(output.encode("utf-8")) > MAX_RESPONSE or "<think" in output.lower():
                    raise ProbeError("invalid generated text")
            except UnicodeError:
                raise ProbeError("invalid generated text") from None
            count = _integer(generated.get("eval_count"), 1, num_predict)
            duration = _integer(generated.get("eval_duration"), 0, 2**63 - 1)
            load = _integer(generated.get("load_duration"), 0, 2**63 - 1)
            if count and not duration:
                raise ProbeError("invalid evaluation timing")
            resident = self._call("ps", None, deadline)
            models = resident.get("models")
            if "error" in resident or type(models) is not list or len(models) > 64:
                raise ProbeError("invalid residency response")
            selected = []
            for model in models:
                if type(model) is not dict or type(model.get("model")) is not str:
                    raise ProbeError("invalid resident model")
                if model["model"] == MODEL:
                    selected.append(model)
            if len(selected) != 1:
                raise ProbeError("selected model residency unavailable")
            digest = selected[0].get("digest")
            if digest != self._digest:
                raise ProbeError("model digest mismatch")
            context = _integer(selected[0].get("context_length"), 256, MAX_CTX)
            if context != num_ctx:
                raise ProbeError("model context mismatch")
            size = _integer(selected[0].get("size"), 1, 2**63 - 1)
            vram = _integer(selected[0].get("size_vram"), 0, size)
            return Result(output, count, duration, count * 1e9 / duration if duration else 0.0,
                          load, size, vram, digest, context)
        finally:
            _IN_FLIGHT.release()

    def _call(self, operation, body, deadline):
        _remaining(deadline)
        try:
            raw = self._transport.exchange(operation, body, deadline)
        except Exception:
            raise ProbeError("transport failed") from None
        _remaining(deadline)
        return _decode(raw)
