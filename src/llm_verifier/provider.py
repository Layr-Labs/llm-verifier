"""Bounded adapters for fixed providers. Transport failures never become judgments."""

from dataclasses import dataclass
import http.client
import os
import re
import ssl
from pathlib import Path
import subprocess
import sys
import time

from .errors import InfrastructureError, VerifierError
from .background import ENDPOINT as BACKGROUND_ENDPOINT, ERRORS as BACKGROUND_ERRORS, request_background
from .jsonutil import canonical, digest, loads

# Reviewed registry of fixed endpoints. Configuration selects a name, never a
# host, path or credential variable, so the judge key only reaches these hosts.
PROVIDERS = {
    "openai": {"host": "api.openai.com", "path": "/v1/chat/completions", "key": "OPENAI_API_KEY"},
    "openrouter": {"host": "openrouter.ai", "path": "/api/v1/chat/completions", "key": "OPENROUTER_API_KEY"},
}
ENDPOINT = "https://api.openai.com/v1/chat/completions"
# One credentialed job must remain below the hosted 40-minute job deadline.
MAX_REVIEW_SECONDS = 1800
TRANSPORT_ERRORS = frozenset({"provider_timeout", "provider_response_limit", "provider_transport_failed",
                              "provider_connection_closed"}) | BACKGROUND_ERRORS


def provider_name(config):
    # Omission means OpenAI, preserving historical configuration bytes and hashes.
    return config.get("name", "openai")


def provider_endpoint(config):
    if config.get("background", False):
        return BACKGROUND_ENDPOINT
    spec = PROVIDERS[provider_name(config)]
    return "https://" + spec["host"] + spec["path"]


def credential_variables():
    return tuple(spec["key"] for spec in PROVIDERS.values())


@dataclass
class HttpResponse:
    status: int
    body: bytes


class HttpTransport:
    def __init__(self, name="openai"):
        if name not in PROVIDERS:
            raise InfrastructureError("provider_unsupported")
        self.name = name

    def _request_in_child(self, body, api_key, timeout, limit, *, method="POST", path=None):
        # http.client does not automatically follow redirects (unlike urlopen).
        # Each read updates the socket timeout to the remaining wall budget.
        deadline = time.monotonic() + timeout
        spec = PROVIDERS[self.name]
        path = spec["path"] if path is None else path
        conn = http.client.HTTPSConnection(spec["host"], timeout=timeout)
        response = None
        output = bytearray()
        def failure(code):
            from .diagnostics import response_capture
            error = InfrastructureError(code)
            if output:
                error.response_capture = response_capture(bytes(output), api_key)
            return error
        try:
            conn.request(method, path, body=body,
                         headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json",
                                  "Accept": "application/json", "User-Agent": "llm-verifier/0.1"})
            response = conn.getresponse()
            if response.status != 200:
                # Do not read arbitrary provider error messages at all.
                return HttpResponse(response.status, b"")
            output = bytearray()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise InfrastructureError("provider_timeout")
                if conn.sock is not None:
                    conn.sock.settimeout(remaining)
                elif response.fp is not None:
                    response.fp.raw._sock.settimeout(remaining)
                chunk = response.read1(min(65536, limit + 1 - len(output)))
                output.extend(chunk)
                if len(output) > limit:
                    raise InfrastructureError("provider_response_limit")
                if not chunk:
                    return HttpResponse(response.status, bytes(output))
        except InfrastructureError as exc:
            raise failure(exc.args[0]) from None
        except TimeoutError:
            raise failure("provider_timeout") from None
        except (http.client.RemoteDisconnected, http.client.IncompleteRead, ConnectionError, ssl.SSLEOFError):
            raise failure("provider_connection_closed") from None
        except Exception:
            raise failure("provider_transport_failed") from None
        finally:
            if response is not None:
                response.close()
            conn.close()


    def request(self, body, api_key, timeout, limit):
        # A killable worker bounds DNS, TLS, request writes, trickled headers AND
        # response bodies. Socket timeouts alone only bound individual operations.
        # Key/body pass through a private pipe, never argv, env, files or logs.
        started = time.monotonic()
        process = None
        try:
            process = subprocess.Popen([sys.executable, "-I", "-B", "-c", _CHILD_BOOTSTRAP,
                                       str(Path(__file__).resolve().parent.parent)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={"PATH": os.defpath, "LANG": "C.UTF-8"})
            metadata = canonical({"key": api_key, "timeout": timeout, "limit": limit, "name": self.name}) + b"\n"
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                raise subprocess.TimeoutExpired("provider_worker", timeout)
            output, _ = process.communicate(metadata + body, timeout=remaining)
            from .diagnostics import MAX_TEXT, bounded_capture
            if process.returncode != 0 or len(output) > limit + MAX_TEXT + 4096:
                raise InfrastructureError("provider_transport_failed")
            status, payload = output.split(b"\n", 1)
            if status == b"error":
                code, _, captured = payload.partition(b"\n")
                code = code.decode("ascii")
                if code in TRANSPORT_ERRORS:
                    error = InfrastructureError(code)
                    if captured:
                        error.response_capture = bounded_capture(loads(captured, MAX_TEXT + 4096))
                    raise error
                raise InfrastructureError("provider_transport_failed")
            if status not in {str(n).encode() for n in range(100, 600)}:
                raise InfrastructureError("provider_transport_failed")
            if time.monotonic() - started > timeout:
                raise InfrastructureError("provider_timeout")
            return HttpResponse(int(status), payload)
        except subprocess.TimeoutExpired:
            raise InfrastructureError("provider_timeout") from None
        except InfrastructureError as exc:
            if len(exc.args) == 1 and type(exc.args[0]) is str and exc.args[0] in TRANSPORT_ERRORS:
                raise
            raise InfrastructureError("provider_transport_failed") from None
        except Exception:
            raise InfrastructureError("provider_transport_failed") from None
        finally:
            if process is not None:
                if process.poll() is None:
                    process.kill()
                try:
                    process.communicate(timeout=1)
                except subprocess.SubprocessError:
                    process.kill()
                    process.wait(timeout=1)


_CHILD_BOOTSTRAP = "import sys; sys.path.insert(0, sys.argv[1]); from llm_verifier.provider import _http_worker; _http_worker()"


def _http_worker():
    try:
        metadata = loads(sys.stdin.buffer.readline(16384), limit=16384)
        body = sys.stdin.buffer.read(16 * 1024 * 1024 + 1)
        if len(body) > 16 * 1024 * 1024:
            raise ValueError()
        name = metadata.get("name", "openai")
        transport = HttpTransport(name)
        if name == "openai" and loads(body, limit=16 * 1024 * 1024).get("background") is True:
            response = HttpResponse(*request_background(body, metadata["key"], metadata["timeout"],
                                                       metadata["limit"], transport._request_in_child))
        else:
            response = transport._request_in_child(body, metadata["key"], metadata["timeout"], metadata["limit"])
        sys.stdout.buffer.write(str(response.status).encode() + b"\n" + response.body)
        sys.stdout.buffer.flush()
    except InfrastructureError as exc:
        # Only fixed diagnostic categories cross the private worker pipe.
        if len(exc.args) == 1 and type(exc.args[0]) is str and exc.args[0] in TRANSPORT_ERRORS:
            from .diagnostics import bounded_capture
            captured = getattr(exc, "response_capture", None)
            extra = b"\n" + canonical(bounded_capture(captured)) if captured is not None else b""
            sys.stdout.buffer.write(b"error\n" + exc.args[0].encode("ascii") + extra)
            sys.stdout.buffer.flush()
            return
        raise SystemExit(1) from None
    except BaseException:
        # No tracebacks or arbitrary provider response/error text from the child.
        raise SystemExit(1) from None


def _safe_identifier(value, qualified=False):
    # OpenRouter model IDs are vendor-qualified, e.g. "vendor/model".
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,200}" if qualified else r"[A-Za-z0-9_.:-]{1,200}", value):
        raise InfrastructureError("provider_metadata_invalid")
    return value


def _openrouter_transient_error(body):
    # OpenRouter flushes HTTP 200 + keepalive whitespace on long requests and
    # embeds upstream failures inside the JSON body once headers are sent.
    try:
        payload = loads(body)
    except VerifierError:
        return None
    if type(payload) is not dict:
        return None
    error = payload.get("error")
    if error is None:
        choices = payload.get("choices")
        if type(choices) is list and len(choices) == 1 and type(choices[0]) is dict:
            error = choices[0].get("error")
    if type(error) is not dict:
        return None
    code = error.get("code")
    if type(code) is not int:
        return None
    if code == 429:
        return "provider_rate_limited"
    if code == 408:
        return "provider_timeout"
    if 500 <= code <= 599:
        return "provider_server_error"
    return None


def parse_response(response, configured_model, *, qualified=False):
    # Categories are fixed by this parser, never copied from provider text.
    category = "envelope_json"
    try:
        payload = loads(response.body)
        category = "envelope"
        if type(payload) is not dict or payload.get("object") != "chat.completion" or payload.get("error") is not None:
            raise VerifierError("provider_envelope")
        category = "choices"
        choices = payload["choices"]
        if type(choices) is not list or len(choices) != 1:
            raise VerifierError("ambiguous_response")
        choice = choices[0]
        category = "unfinished"
        if type(choice) is not dict or choice.get("error") is not None:
            raise VerifierError("unfinished_response")
        if choice.get("finish_reason") == "length":
            category = "output_token_limit"
            raise VerifierError("unfinished_response")
        if choice.get("finish_reason") != "stop":
            raise VerifierError("unfinished_response")
        category = "message"
        message = choice["message"]
        if type(message) is not dict or message.get("role") != "assistant" or message.get("tool_calls") or message.get("function_call") or message.get("refusal") is not None:
            raise VerifierError("refusal_or_tool_response")
        if type(message.get("content")) is not str:
            raise VerifierError("text_response_required")
        category = "decision_json"
        decision = loads(message["content"])
        category = "metadata"
        returned_model = _safe_identifier(payload["model"], qualified)
        response_id = _safe_identifier(payload["id"]) if payload.get("id") is not None else None
        # Preserve useful numeric usage only, never arbitrary provider metadata.
        usage = {}
        category = "usage"
        if "usage" in payload:
            if type(payload["usage"]) is not dict:
                raise VerifierError("usage_invalid")
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                if key in payload["usage"]:
                    value = payload["usage"][key]
                    if type(value) is not int or not 0 <= value <= 10**9:
                        raise VerifierError("usage_invalid")
                    usage[key] = value
        return decision, {"configured_model": configured_model, "returned_model": returned_model,
                          "request_id": response_id, "usage": usage}
    except (VerifierError, KeyError, TypeError, ValueError):
        raise InfrastructureError("provider_response_invalid_" + category) from None


class Provider:
    simulation = False

    def __init__(self, config, *, transport=None, api_key=None, sleeper=time.sleep):
        self.config = config
        self.name = provider_name(config)
        if self.name not in PROVIDERS:
            raise InfrastructureError("provider_unsupported")
        # Dependency injection is for trusted library tests only. The CLI reads
        # exactly the registered environment variable and never takes a key in argv/config.
        if config["model"] == "SELECT_OPENAI_MODEL":
            raise InfrastructureError("explicit_provider_model_required")
        self._key = api_key if api_key is not None else os.environ.get(PROVIDERS[self.name]["key"], "")
        if type(self._key) is not str or not self._key or any(not 33 <= ord(char) <= 126 for char in self._key):
            raise InfrastructureError("provider_credential_missing")
        self.transport = transport or HttpTransport(self.name)
        self.simulation = transport is not None
        self.sleeper = sleeper

    def review(self, messages, schema, seconds, requests, *, observer=None, reserve=None):
        try:
            return self._review(messages, schema, seconds, requests, observer, reserve)
        except InfrastructureError as exc:
            if observer is not None:
                from .diagnostics import error_code
                observer({"error": error_code(exc)})
            raise

    def _review(self, messages, schema, seconds, requests, observer, reserve=None):
        config = self.config
        response_format = {"type": config["response_format"]}
        if config["response_format"] == "json_schema":
            response_format["json_schema"] = {"name": "llm_verifier_decision_v1", "strict": True, "schema": schema}
        request = {"model": config["model"], "messages": messages,
                   "max_completion_tokens": config["max_completion_tokens"],
                   "stream": False, "n": 1, "store": False,
                   "response_format": response_format}
        # Omission preserves historical request bytes and provider defaults.
        if "reasoning_effort" in config:
            request["reasoning_effort"] = config["reasoning_effort"]
        if self.name == "openrouter":
            # Pin one upstream attempt per request; unsupported parameters such
            # as strict schemas must fail routing rather than be dropped.
            route = {"allow_fallbacks": False, "require_parameters": True,
                     "data_collection": config["data_collection"], "zdr": config["zdr"]}
            if "upstream" in config:
                route["only"] = [config["upstream"]]
            request = {"model": config["model"], "messages": messages,
                       "max_completion_tokens": config["max_completion_tokens"],
                       "stream": False, "response_format": response_format, "provider": route}
            if "reasoning_effort" in config:
                request["reasoning"] = {"effort": config["reasoning_effort"], "exclude": True}
        endpoint = provider_endpoint(config)
        if config.get("background", False):
            native_format = {"type": config["response_format"]}
            if config["response_format"] == "json_schema":
                native_format.update(name="llm_verifier_decision_v1", strict=True, schema=schema)
            request = {"model": config["model"], "input": messages, "max_output_tokens": config["max_completion_tokens"],
                       "background": True, "stream": False, "store": False, "truncation": "disabled",
                       "text": {"format": native_format}}
            if "reasoning_effort" in config:
                request["reasoning"] = {"effort": config["reasoning_effort"]}
            endpoint = BACKGROUND_ENDPOINT
        body = canonical(request)
        seconds = min(seconds, MAX_REVIEW_SECONDS)
        started = time.monotonic()
        attempts = min(requests, config["max_attempts"])
        last_failure = "provider_attempt_budget"
        for attempt in range(1, attempts + 1):
            remaining = seconds - (time.monotonic() - started)
            if remaining <= 0:
                raise InfrastructureError("provider_time_budget")
            if reserve is not None:
                # Reserve every generation, including retries, before dispatch.
                remaining = min(remaining, reserve())
            response = None
            try:
                response = self.transport.request(body, self._key, min(remaining, config["timeout_seconds"]), config["max_response_bytes"])
            except InfrastructureError as exc:
                if observer is not None:
                    from .diagnostics import bounded_capture, error_code
                    event = {"attempt": attempt, "elapsed_seconds": time.monotonic() - started,
                             "error": error_code(exc) if len(exc.args) == 1 and type(exc.args[0]) is str and exc.args[0] in TRANSPORT_ERRORS
                             else "provider_transport_failed"}
                    captured = getattr(exc, "response_capture", None)
                    if captured is not None:
                        event["response"] = bounded_capture(captured, self._key)
                    observer(event)
                # Preserve only known static categories, never arbitrary text.
                if len(exc.args) == 1 and type(exc.args[0]) is str and exc.args[0] in TRANSPORT_ERRORS:
                    if exc.args[0] == "provider_response_limit" or exc.args[0] in BACKGROUND_ERRORS:
                        raise
                    last_failure = exc.args[0]
                else:
                    last_failure = "provider_transport_failed"
            except Exception:
                last_failure = "provider_transport_failed"
                if observer is not None:
                    observer({"attempt": attempt, "elapsed_seconds": time.monotonic() - started,
                              "error": last_failure})
            if response is not None:
                transient_error = None
                if (self.name == "openrouter" and response.status == 200
                        and len(response.body) <= config["max_response_bytes"]):
                    transient_error = _openrouter_transient_error(response.body)
                if observer is not None:
                    from .diagnostics import response_capture
                    event = {"attempt": attempt, "elapsed_seconds": time.monotonic() - started,
                             "http_status": response.status}
                    if transient_error is not None:
                        event["error"] = transient_error
                    if response.status == 200:
                        event["response"] = response_capture(response.body[:config["max_response_bytes"]], self._key)
                        if len(response.body) > config["max_response_bytes"]:
                            event["response"]["truncated"] = True
                    observer(event)
                if len(response.body) > config["max_response_bytes"]:
                    raise InfrastructureError("provider_response_limit")
                if transient_error is not None:
                    last_failure = transient_error
                elif response.status == 200:
                    decision, metadata = parse_response(response, config["model"], qualified=self.name == "openrouter")
                    elapsed = time.monotonic() - started
                    if elapsed > seconds:
                        raise InfrastructureError("provider_time_budget")
                    metadata.update(provider=self.name, endpoint=endpoint,
                                    prompt_sha256=digest(messages), schema_sha256=digest(schema),
                                    provider_config_sha256=digest(config), attempts=attempt,
                                    elapsed_seconds=elapsed)
                    return decision, metadata
                else:
                    if response.status != 429 and not 500 <= response.status <= 599:
                        raise InfrastructureError("provider_http_failed")
                    last_failure = "provider_rate_limited" if response.status == 429 else "provider_server_error"
            if attempt < attempts:
                self.sleeper(min(0.5 * attempt, max(0, seconds - (time.monotonic() - started))))
        raise InfrastructureError(last_failure)


# Historical name; type checks against either name accept every built-in provider.
OpenAI = Provider
