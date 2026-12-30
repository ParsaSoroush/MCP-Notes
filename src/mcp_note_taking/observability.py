import logging
import re
from collections.abc import Callable
from contextlib import nullcontext
from typing import Any, TypeVar

from langfuse import propagate_attributes

logger = logging.getLogger(__name__)
Result = TypeVar("Result")
REDACTED_CREDENTIAL = "[REDACTED_CREDENTIAL]"
_BEARER_TOKEN = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/-]+=*")
_KEY_VALUE_CREDENTIAL = re.compile(
    r"""(?i)\b(api[_-]?key|secret[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|client[_-]?secret)(\s*[:=]\s*)(['"]?)([^\s,;'"]+)"""
)
_COMMON_API_KEY = re.compile(r"(?i)\b(?:sk-(?:or-v1-|lf-)?|pk-lf-)[A-Za-z0-9_-]{8,}\b")


def run_traced_operation(
    client: Any,
    *,
    name: str,
    action: Callable[[], Result],
    input: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
    as_type: str = "tool",
    model: str | None = None,
    prompt: Any | None = None,
    trace_name: str | None = None,
    flush: bool = True,
    sensitive_values: tuple[str, ...] = (),
) -> Result:
    """Run an operation once and record its input/output without credentials.

    Input, output, and metadata are recursively scrubbed of configured
    credentials before they are sent to Langfuse. The operation's return value
    is not modified.
    """
    if client is None:
        return action()

    action_started = False
    action_failed = False
    result: Result
    kwargs: dict[str, Any] = {
        "name": name,
        "as_type": as_type,
        "metadata": _redact_credentials(metadata, sensitive_values),
    }
    if input is not None:
        kwargs["input"] = _redact_credentials(input, sensitive_values)
    if model is not None:
        kwargs["model"] = model
    if prompt is not None:
        kwargs["prompt"] = prompt

    try:
        with client.start_as_current_observation(**kwargs) as observation:
            attributes = (
                propagate_attributes(
                    trace_name=trace_name,
                    metadata=_redact_credentials(metadata or {}, sensitive_values),
                )
                if trace_name is not None
                else nullcontext()
            )
            with attributes:
                action_started = True
                try:
                    result = action()
                except Exception:
                    action_failed = True
                    try:
                        observation.update(
                            output={"status": "failed"},
                            level="ERROR",
                        )
                    except Exception:
                        logger.exception(
                            "Could not update failed Langfuse observation for %s",
                            name,
                        )
                    raise
                observation.update(
                    output={
                        "result": _redact_credentials(result, sensitive_values),
                        "status": _result_status(result),
                    }
                )
        return result
    except Exception:
        if action_failed:
            raise
        if action_started:
            # The operation succeeded, but recording or closing its observation
            # failed. Return the already-computed result instead of running it twice.
            logger.exception("Langfuse observation failed for %s", name)
            return result

        # Langfuse could not open the observation. Continue without tracing.
        logger.exception("Could not start Langfuse observation for %s", name)
        return action()
    finally:
        if flush:
            try:
                client.flush()
            except Exception:
                logger.exception("Failed to flush the Langfuse trace for %s", name)


def _result_status(result: Any) -> str:
    if isinstance(result, str):
        normalized_result = result.casefold()
        failure_indicators = (
            "failed",
            "didn't added because",
            "was not found. ❌",
            "❌ please provide",
            "❌ tell me what",
        )
        if any(indicator in normalized_result for indicator in failure_indicators):
            return "failed"
    return "completed"


def _redact_credentials(value: Any, sensitive_values: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        redacted = value
        for sensitive_value in sensitive_values:
            if sensitive_value:
                redacted = redacted.replace(sensitive_value, REDACTED_CREDENTIAL)
        redacted = _BEARER_TOKEN.sub(
            rf"\1{REDACTED_CREDENTIAL}",
            redacted,
        )
        redacted = _KEY_VALUE_CREDENTIAL.sub(
            rf"\1\2{REDACTED_CREDENTIAL}",
            redacted,
        )
        redacted = _COMMON_API_KEY.sub(REDACTED_CREDENTIAL, redacted)
        return redacted
    if isinstance(value, dict):
        return {
            _redact_credentials(key, sensitive_values): _redact_credentials(
                item, sensitive_values
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_credentials(item, sensitive_values) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_credentials(item, sensitive_values) for item in value)
    return value
