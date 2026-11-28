"""Gemini Developer API configuration and safe error reporting."""

from dataclasses import dataclass
import os

from google.genai.errors import APIError
import httpx
from langchain_google_genai import ChatGoogleGenerativeAI


MODEL = "gemini-3.1-flash-lite"
ANALYSIS_MODEL = "gemini-3.5-flash-lite"
RETRYABLE_STATUSES = frozenset({500, 502, 503, 504})
KEY_ERRORS = frozenset({"API_KEY_INVALID", "API_KEY_EXPIRED", "API_KEY_SERVICE_BLOCKED"})


@dataclass(frozen=True)
class GeminiFailure:
    kind: str
    message: str
    http_status: int
    upstream_status: int | None = None


class DraftWorkflowError(ValueError):
    """A draft could not meet the engine contract or match the research request."""


class WorkflowTimeout(TimeoutError):
    """The workflow reached its time limit."""


def enabled():
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def model(model_id=MODEL, *, output_tokens=1500):
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("Set GEMINI_API_KEY in backend/.env to enable the assistant.")
    return ChatGoogleGenerativeAI(
        model=model_id,
        google_api_key=api_key,
        vertexai=False,
        max_output_tokens=output_tokens,
        timeout=25,
        max_retries=1,  # SDK attempts include the first request. The chain retries explicit server failures.
    )


def _causes(error):
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        yield error
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)


def _api_error(error):
    return next((cause for cause in _causes(error) if isinstance(cause, APIError)), None)


def should_retry(error):
    provider = _api_error(error)
    return provider is not None and type(provider.code) is int and provider.code in RETRYABLE_STATUSES


def should_fallback(error):
    provider = _api_error(error)
    return provider is not None and provider.code == 404


def _invalid_key(provider):
    body = provider.details
    if not isinstance(body, dict):
        return False
    details = body.get("error", body)
    if not isinstance(details, dict) or not isinstance(details.get("details"), list):
        return False
    reasons = (item.get("reason") for item in details["details"] if isinstance(item, dict))
    return any(isinstance(reason, str) and reason in KEY_ERRORS for reason in reasons)


def describe_failure(error):
    provider = _api_error(error)
    if provider is not None and type(provider.code) is int and 400 <= provider.code <= 599:
        code = provider.code
        if code == 401 or (code in (400, 403) and _invalid_key(provider)):
            kind, message, status = (
                "AssistantKey", "Google rejected the Gemini key. Check GEMINI_API_KEY in backend/.env and restart Flask.", 502,
            )
        elif code == 403:
            kind, message, status = (
                "AssistantAccess", "Google denied access. Check the API key restrictions and project permissions in Google AI Studio.", 502,
            )
        elif code == 404:
            kind, message, status = (
                "AssistantModelUnavailable", "Google could not find the configured Gemini model for this API key.", 502,
            )
        elif code == 429:
            kind, message, status = (
                "AssistantQuota", "Gemini quota reached. Check AI Studio usage and retry after your quota resets.", 429,
            )
        elif code in (408, 504):
            kind, message, status = (
                "AssistantTimeout", "Gemini timed out. Retry shortly or try a shorter request.", 504,
            )
        elif code >= 500:
            kind, message, status = (
                "AssistantUnavailable", "Google Gemini returned a server error. Retry shortly.", 503,
            )
        elif code == 400:
            kind, message, status = (
                "AssistantRequestRejected", "Google rejected the Gemini request. Run python backend/check_gemini.py to check the connection.", 502,
            )
        else:
            kind, message, status = ("AssistantProviderError", "Google Gemini rejected the request.", 502)
        return GeminiFailure(kind, f"{message} Google HTTP {code}.", status, code)

    if isinstance(error, WorkflowTimeout):
        return GeminiFailure("AssistantTimeout", "The assistant reached its time limit. Shorten the hypothesis and retry.", 504)
    causes = tuple(_causes(error))
    if any(isinstance(cause, (httpx.TimeoutException, TimeoutError)) for cause in causes):
        return GeminiFailure("AssistantTimeout", "The connection to Gemini timed out. Retry shortly.", 504)
    if any(isinstance(cause, httpx.NetworkError) for cause in causes):
        return GeminiFailure("AssistantConnection", "The backend could not reach Gemini. Check its internet connection and retry.", 502)
    if isinstance(error, DraftWorkflowError):
        return GeminiFailure("AssistantDraftError", str(error), 422)
    if isinstance(error, ValueError):
        return GeminiFailure("AssistantOutputError", "The assistant produced invalid output. Revise the request and retry.", 422)
    return GeminiFailure("AssistantProviderError", "Gemini could not complete the request. See the backend terminal for the error type.", 502)
