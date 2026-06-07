"""Pluggable LLM decision providers."""

from __future__ import annotations

import ipaddress
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from ..capabilities import CapabilityCard
from .decision import LLMDispatchDecision

DEFAULT_LLM_RESPONSE_MAX_BYTES = 1_048_576
DEFAULT_LLM_CHAT_MAX_TOKENS = 512


class DecisionProviderError(RuntimeError):
    """Raised when an external decision provider cannot return a valid result."""


class DecisionProvider(Protocol):
    """Interface for selecting a capability from a natural-language message."""

    def decide(
        self,
        *,
        text: str,
        body: str,
        session_id: str,
        has_prefix: bool,
        capabilities: Iterable[CapabilityCard],
    ) -> LLMDispatchDecision | None:
        """Return a structured decision, or None to fall back to local matching."""


@dataclass(slots=True)
class JSONHTTPDecisionProvider:
    """Call an HTTP JSON service to choose a capability.

    The service receives a provider-agnostic JSON request and may return either
    the decision object directly, under a ``decision`` key, or as JSON text in an
    OpenAI-compatible ``choices[0].message.content`` response.
    """

    url: str
    token: str = ""
    timeout: float = 10.0
    max_response_bytes: int = DEFAULT_LLM_RESPONSE_MAX_BYTES
    opener: Callable[..., Any] = urlopen

    def __post_init__(self) -> None:
        self.url = str(self.url or "").strip()
        self.token = str(self.token or "").strip()
        self.timeout = float(self.timeout)
        self.max_response_bytes = int(self.max_response_bytes)
        _require_http_url(self.url)
        if self.timeout <= 0:
            raise ValueError("LLM decision timeout must be greater than 0")
        if self.max_response_bytes <= 0:
            raise ValueError("LLM decision response limit must be greater than 0")

    def decide(
        self,
        *,
        text: str,
        body: str,
        session_id: str,
        has_prefix: bool,
        capabilities: Iterable[CapabilityCard],
    ) -> LLMDispatchDecision | None:
        payload = decision_request_payload(
            text=text,
            body=body,
            session_id=session_id,
            has_prefix=has_prefix,
            capabilities=capabilities,
        )
        request = Request(
            self.url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with self.opener(request, timeout=self.timeout) as response:
                response_body = _read_limited_response(response, self.max_response_bytes)
        except HTTPError as exc:
            raise DecisionProviderError(f"LLM decision provider returned HTTP {exc.code}") from exc
        except (OSError, URLError) as exc:
            raise DecisionProviderError(f"LLM decision provider request failed: {exc}") from exc
        try:
            response_payload = json.loads(response_body)
        except json.JSONDecodeError as exc:
            raise DecisionProviderError("LLM decision provider returned invalid JSON") from exc
        return decision_from_response_payload(response_payload)

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers


@dataclass(slots=True)
class OpenAICompatibleDecisionProvider:
    """Use an OpenAI-compatible chat completions API for capability decisions."""

    api_base: str
    api_key: str
    model: str
    timeout: float = 10.0
    provider_name: str = "custom"
    max_response_bytes: int = DEFAULT_LLM_RESPONSE_MAX_BYTES
    max_tokens: int = DEFAULT_LLM_CHAT_MAX_TOKENS
    json_mode: bool = False
    opener: Callable[..., Any] = urlopen

    def __post_init__(self) -> None:
        self.api_base = str(self.api_base or "").strip().rstrip("/")
        self.api_key = str(self.api_key or "").strip()
        self.model = str(self.model or "").strip()
        self.provider_name = str(self.provider_name or "").strip() or "custom"
        self.timeout = float(self.timeout)
        self.max_response_bytes = int(self.max_response_bytes)
        self.max_tokens = int(self.max_tokens)
        self.json_mode = bool(self.json_mode)
        _require_http_url(self.api_base)
        if not self.api_key:
            raise ValueError("LLM API key is required")
        if not self.model:
            raise ValueError("LLM model is required")
        if self.timeout <= 0:
            raise ValueError("LLM decision timeout must be greater than 0")
        if self.max_response_bytes <= 0:
            raise ValueError("LLM decision response limit must be greater than 0")
        if self.max_tokens <= 0:
            raise ValueError("LLM chat max_tokens must be greater than 0")

    def decide(
        self,
        *,
        text: str,
        body: str,
        session_id: str,
        has_prefix: bool,
        capabilities: Iterable[CapabilityCard],
    ) -> LLMDispatchDecision | None:
        decision_payload = decision_request_payload(
            text=text,
            body=body,
            session_id=session_id,
            has_prefix=has_prefix,
            capabilities=capabilities,
        )
        request_payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are SuperBot's capability routing model. Return only a JSON object "
                        "with should_call, target_capability, arguments, confidence, reason, "
                        "and confirmation_required. Never invent capability IDs."
                    ),
                },
                {"role": "user", "content": json.dumps(decision_payload, ensure_ascii=False)},
            ],
            "temperature": 0,
            "stream": False,
            "max_tokens": self.max_tokens,
        }
        if self.json_mode:
            request_payload["response_format"] = {"type": "json_object"}
        request = Request(
            f"{self.api_base}/chat/completions",
            data=json.dumps(request_payload, ensure_ascii=False).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with self.opener(request, timeout=self.timeout) as response:
                response_body = _read_limited_response(response, self.max_response_bytes)
        except HTTPError as exc:
            raise DecisionProviderError(f"LLM chat provider returned HTTP {exc.code}") from exc
        except (OSError, URLError) as exc:
            raise DecisionProviderError(f"LLM chat provider request failed: {exc}") from exc
        try:
            response_payload = json.loads(response_body)
        except json.JSONDecodeError as exc:
            raise DecisionProviderError("LLM chat provider returned invalid JSON") from exc
        return decision_from_response_payload(response_payload)

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }


def decision_request_payload(
    *,
    text: str,
    body: str,
    session_id: str,
    has_prefix: bool,
    capabilities: Iterable[CapabilityCard],
) -> dict[str, Any]:
    return {
        "instructions": (
            "Choose at most one capability for the message. Return JSON with "
            "should_call, target_capability, arguments, confidence, reason, "
            "and confirmation_required. Only use capability_id values from "
            "capabilities. Return should_call=false when no capability fits."
        ),
        "message": text,
        "body": body,
        "session_id": session_id,
        "has_prefix": has_prefix,
        "capabilities": [card.to_dict() for card in capabilities],
    }


def decision_from_response_payload(payload: Any) -> LLMDispatchDecision:
    decision_payload = _extract_decision_payload(payload)
    if not isinstance(decision_payload, Mapping):
        raise DecisionProviderError("LLM decision payload must be an object")
    should_call = _bool_field(decision_payload, "should_call", False)
    target_capability = _optional_str(decision_payload, "target_capability")
    arguments = decision_payload.get("arguments", {})
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise DecisionProviderError("LLM decision arguments must be an object")
    confidence = _float_field(decision_payload, "confidence", 0.0)
    if should_call and not target_capability:
        raise DecisionProviderError("LLM decision target_capability is required when should_call is true")
    return LLMDispatchDecision(
        should_call=should_call,
        intent=_optional_str(decision_payload, "intent") or target_capability,
        target_capability=target_capability or None,
        arguments=dict(arguments),
        confidence=max(0.0, min(1.0, confidence)),
        risk_level=_optional_str(decision_payload, "risk_level") or "low",
        confirmation_required=_bool_field(decision_payload, "confirmation_required", False),
        reason=_optional_str(decision_payload, "reason") or ("llm_decision" if should_call else "llm_no_call"),
    )


def build_decision_provider_from_config(config: Mapping[str, Any]) -> DecisionProvider | None:
    provider_type = _provider_type(config)
    if provider_type == "openai_compatible":
        api_base = str(config.get("llm_api_base", "") or "").strip()
        if not api_base:
            return None
        return OpenAICompatibleDecisionProvider(
            api_base=api_base,
            api_key=str(config.get("llm_api_key", "") or ""),
            model=str(config.get("llm_model", "") or ""),
            provider_name=str(config.get("llm_provider_name", "") or "custom"),
            timeout=float(config.get("llm_decision_timeout", 10.0) or 10.0),
            json_mode=_bool_config(config, "llm_json_mode", False),
        )
    url = str(config.get("llm_decision_url", "") or "").strip()
    if not url:
        return None
    return JSONHTTPDecisionProvider(
        url=url,
        token=str(config.get("llm_decision_token", "") or ""),
        timeout=float(config.get("llm_decision_timeout", 10.0) or 10.0),
    )


def validate_decision_provider_config(config: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    provider_type = _provider_type(config)
    if provider_type == "openai_compatible":
        api_base = str(config.get("llm_api_base", "") or "").strip()
        api_key = str(config.get("llm_api_key", "") or "").strip()
        model = str(config.get("llm_model", "") or "").strip()
        if not api_base:
            errors.append("LLM API base URL is required")
        else:
            try:
                _require_http_url(api_base)
            except ValueError as exc:
                errors.append(str(exc).replace("LLM decision URL", "LLM API base URL"))
        if not api_key:
            errors.append("LLM API key is required")
        if not model:
            errors.append("LLM model is required")
        _validate_timeout(config, errors)
        _validate_bool_config(config, "llm_json_mode", "LLM JSON mode", errors)
        return errors
    url = str(config.get("llm_decision_url", "") or "").strip()
    if not url:
        return errors
    try:
        _require_http_url(url)
    except ValueError as exc:
        errors.append(str(exc))
    _validate_timeout(config, errors)
    return errors


def _provider_type(config: Mapping[str, Any]) -> str:
    provider_type = str(config.get("llm_provider_type", "") or "").strip().casefold().replace("-", "_")
    if provider_type in {"openai", "openai_compatible", "openai_compat"}:
        return "openai_compatible"
    if provider_type in {"json_http", "http_json", "decision_url"}:
        return "json_http"
    if str(config.get("llm_api_base", "") or "").strip():
        return "openai_compatible"
    return "json_http"


def _validate_timeout(config: Mapping[str, Any], errors: list[str]) -> None:
    try:
        timeout = float(config.get("llm_decision_timeout", 10.0) or 10.0)
    except (TypeError, ValueError):
        errors.append("LLM decision timeout must be a number")
    else:
        if timeout <= 0:
            errors.append("LLM decision timeout must be greater than 0")


def _bool_config(config: Mapping[str, Any], key: str, default: bool) -> bool:
    value = config.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"true", "1", "yes", "y", "on"}:
            return True
        if normalized in {"false", "0", "no", "n", "off"}:
            return False
    return default


def _validate_bool_config(config: Mapping[str, Any], key: str, label: str, errors: list[str]) -> None:
    if key not in config:
        return
    value = config.get(key)
    if isinstance(value, bool) or (isinstance(value, int) and value in {0, 1}):
        return
    if isinstance(value, str) and value.strip().casefold() in {"true", "1", "yes", "y", "on", "false", "0", "no", "n", "off"}:
        return
    errors.append(f"{label} must be a boolean")


def _extract_decision_payload(payload: Any) -> Any:
    if isinstance(payload, Mapping):
        if isinstance(payload.get("decision"), Mapping):
            return payload["decision"]
        choices = payload.get("choices")
        if isinstance(choices, list) and choices:
            message = choices[0].get("message") if isinstance(choices[0], Mapping) else None
            if isinstance(message, Mapping):
                content = message.get("content")
                if isinstance(content, str):
                    return _loads_model_json_content(content)
        return payload
    return payload


def _loads_model_json_content(content: str) -> Any:
    stripped = content.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(stripped[start : end + 1])
            except json.JSONDecodeError as exc:
                raise DecisionProviderError("LLM message content is not JSON") from exc
        raise DecisionProviderError("LLM message content is not JSON")


def _read_limited_response(response: Any, max_bytes: int) -> str:
    data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise DecisionProviderError(f"LLM provider response exceeds {max_bytes} bytes")
    return data.decode("utf-8")


def _bool_field(value: Mapping[str, Any], field: str, default: bool) -> bool:
    if field not in value:
        return default
    item = value[field]
    if not isinstance(item, bool):
        raise DecisionProviderError(f"LLM decision {field} must be a boolean")
    return item


def _optional_str(value: Mapping[str, Any], field: str) -> str:
    item = value.get(field, "")
    if item is None:
        return ""
    if not isinstance(item, str):
        raise DecisionProviderError(f"LLM decision {field} must be a string")
    return item.strip()


def _float_field(value: Mapping[str, Any], field: str, default: float) -> float:
    if field not in value:
        return default
    try:
        return float(value[field])
    except (TypeError, ValueError) as exc:
        raise DecisionProviderError(f"LLM decision {field} must be a number") from exc


def _require_http_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("LLM decision URL must be an http or https URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("LLM decision URL must not include userinfo, query, or fragment")
    if parsed.scheme == "http" and not _is_loopback_host(parsed.hostname or ""):
        raise ValueError("LLM decision URL must use https unless the host is localhost or loopback")


def _is_loopback_host(host: str) -> bool:
    value = str(host or "").strip().casefold()
    if value in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False
