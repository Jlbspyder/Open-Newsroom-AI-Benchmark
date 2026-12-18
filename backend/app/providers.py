"""Text-only provider adapters. No tools, retries, model substitutions or key logging."""
import logging
from dataclasses import dataclass


@dataclass
class Generation:
    report: str
    returned_model: str | None
    usage: dict
    raw_response: dict
    status: str = "succeeded"


class ProviderFailure(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(message)


def parameters(provider, output_tokens):
    # Sampling and reasoning defaults are intentionally not claimed equivalent.
    if provider == "openai":
        return {"max_output_tokens": output_tokens, "store": False, "truncation": "disabled"}
    if provider == "anthropic":
        return {"max_tokens": output_tokens}
    if provider == "gemini":
        return {"max_output_tokens": output_tokens, "candidate_count": 1}
    raise ValueError("Unknown provider.")


def mock_generate(provider, model, instructions, transcript, output_tokens, key=None, timeout=30):
    return Generation(
        report="MOCKED PROVIDER RESPONSE — NOT AI-GENERATED\n\nThe fictional council considered an emergency business loan programme. This hand-authored response tests report storage and is not evidence of any model's reporting ability.",
        returned_model=model,
        usage={"input_tokens": None, "output_tokens": None, "total_tokens": None},
        raw_response={"kind": "mock", "provider": provider, "model": model, "usage": None})


def silence_provider_logging():
    prefixes = ("openai", "anthropic", "google.genai", "httpx", "httpcore", "httpx2")
    for name in set(prefixes) | {name for name in logging.Logger.manager.loggerDict if name.startswith(prefixes)}:
        logger = logging.getLogger(name)
        logger.disabled = True
        logger.setLevel(logging.CRITICAL + 1)


def live_generate(provider, model, instructions, transcript, output_tokens, key, timeout=30):
    # Suppress SDK/transport debug logging, including SDK environment logging knobs.
    silence_provider_logging()
    try:
        if provider == "openai":
            from openai import OpenAI
            silence_provider_logging()
            with OpenAI(api_key=key, base_url="https://api.openai.com/v1", timeout=timeout, max_retries=0) as client:
                response = client.responses.create(model=model, instructions=instructions,
                    input=[{"role": "user", "content": [{"type": "input_text", "text": transcript}]}],
                    **parameters(provider, output_tokens))
            raw = response.model_dump(mode="json")
            usage = raw.get("usage") or {}
            return Generation(response.output_text, raw.get("model"),
                {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"), "total_tokens": usage.get("total_tokens")}, raw,
                "succeeded" if raw.get("status") == "completed" else "incomplete")
        if provider == "anthropic":
            from anthropic import Anthropic
            silence_provider_logging()
            with Anthropic(api_key=key, base_url="https://api.anthropic.com", timeout=timeout, max_retries=0) as client:
                response = client.messages.create(model=model, system=instructions,
                    messages=[{"role": "user", "content": transcript}], **parameters(provider, output_tokens))
            raw = response.model_dump(mode="json")
            usage = raw.get("usage") or {}
            report = "".join(block.get("text", "") for block in raw.get("content", []) if block.get("type") == "text")
            return Generation(report, raw.get("model"),
                {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"), "total_tokens": None}, raw,
                "succeeded" if raw.get("stop_reason") == "end_turn" else "incomplete")
        if provider == "gemini":
            from google import genai
            from google.genai import types
            silence_provider_logging()
            options = types.HttpOptions(base_url="https://generativelanguage.googleapis.com", api_version="v1beta", timeout=int(timeout * 1000), retry_options=types.HttpRetryOptions(attempts=1))
            with genai.Client(api_key=key, vertexai=False, http_options=options) as client:
                response = client.models.generate_content(model=model,
                    contents=types.Content(role="user", parts=[types.Part(text=transcript)]),
                    config=types.GenerateContentConfig(system_instruction=instructions, **parameters(provider, output_tokens)))
            raw = response.model_dump(mode="json")
            usage = raw.get("usage_metadata") or {}
            candidates = raw.get("candidates") or []
            parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
            report = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            return Generation(report, raw.get("model_version"),
                {"input_tokens": usage.get("prompt_token_count"), "output_tokens": usage.get("candidates_token_count"), "total_tokens": usage.get("total_token_count"), "reasoning_tokens": usage.get("thoughts_token_count")}, raw,
                "succeeded" if candidates and candidates[0].get("finish_reason") == "STOP" else "incomplete")
        raise ProviderFailure("configuration", "Unknown configured provider.")
    except ImportError:
        raise ProviderFailure("sdk_missing", "Install backend/requirements-providers.txt before live execution.") from None
    except ProviderFailure:
        raise
    except Exception as error:
        # Provider exception strings/headers can contain credentials. Never retain them.
        status = getattr(error, "status_code", None) or getattr(error, "code", None)
        if status in {401, 403}:
            code, message = "credentials", "Provider rejected credentials or account permissions."
        elif status == 429:
            code, message = "rate_limit", "Provider rate limit reached; no retry was made."
        elif status == 404:
            code, message = "model_unavailable", "Requested model or endpoint is unavailable; no substitute was used."
        elif "timeout" in type(error).__name__.lower():
            code, message = "timeout", "Provider request timed out; billing may still occur. No retry was made."
        else:
            code, message = "provider_error", "Provider request failed. Check model compatibility and provider account status; no retry was made."
        raise ProviderFailure(code, message) from None
