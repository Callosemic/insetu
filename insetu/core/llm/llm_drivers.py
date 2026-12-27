"""Physical admission control semaphores and streaming/decision protocol drivers extracted from engine_llm.py (God-Objects Wave 3.5)."""

import json
import threading
import urllib.error
from typing import Any, Dict, Generator, Optional, Tuple, Union

from insetu.core.system.security_io import fetch_url, open_fetch_stream

_PROVIDER_SEMAPHORES: Dict[Tuple[str, int], threading.BoundedSemaphore] = {}
_SEMAPHORE_LOCK = threading.Lock()


def get_provider_semaphore(provider: str, max_parallel: int = 4, endpoint_id: str = "") -> threading.BoundedSemaphore:
    """
    Physical Admission Control Semaphore per Compute Endpoint (or fallback provider):
    - claude_cli: hard-clamped to 1 (local pseudo-TTY binary).
    - openai_compatible: bounded to min(max_parallel, 2) to protect local GPU/VRAM queues.
    - anthropic / gemini / openrouter / decisions: bounded to max_parallel (default 4).
    """
    clean_prov = str(provider or "anthropic").strip().lower()
    req_limit = max(1, int(max_parallel or 4))
    if clean_prov == "claude_cli":
        effective_limit = 1
    elif clean_prov == "openai_compatible":
        effective_limit = min(req_limit, 2)
    else:
        effective_limit = req_limit

    sem_scope = str(endpoint_id or clean_prov).strip().lower()
    key = (sem_scope, effective_limit)
    with _SEMAPHORE_LOCK:
        sem = _PROVIDER_SEMAPHORES.get(key)
        if sem is None:
            sem = threading.BoundedSemaphore(effective_limit)
            _PROVIDER_SEMAPHORES[key] = sem
        return sem


def _validate_http_url(url: str) -> bool:
    """Returns True if `url` uses an explicit http:// or https:// scheme."""
    return str(url or "").strip().lower().startswith(("http://", "https://"))


# Anthropic Messages API streaming stop_reason reference (platform.claude.com, checked 2026-12-25).
ANTHROPIC_COMPLETE_REASONS = frozenset({"end_turn", "stop_sequence"})
ANTHROPIC_CUTOFF_REASONS = frozenset({"max_tokens", "model_context_window_exceeded", "server_timeout", "pause_turn"})
ANTHROPIC_REFUSED_REASONS = frozenset({"refusal"})

# Google Gemini generateContent finishReason reference (ai.google.dev, copy of 2026-11-02).
GEMINI_COMPLETE_REASONS = frozenset({"STOP"})
GEMINI_CUTOFF_REASONS = frozenset({"MAX_TOKENS", "CONTINUATION"})
GEMINI_REFUSED_REASONS = frozenset({
    "SAFETY",
    "RECITATION",
    "LANGUAGE",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "ESCALATION",
    "PUP_LIMITED_DISABLED",
    "IMAGE_SAFETY",
    "IMAGE_PROHIBITED_CONTENT",
    "IMAGE_RECITATION",
})

# OpenAI Chat Completions and OpenRouter streaming finish_reason reference (2026-12-05 / 2026-11-05).
OPENAI_COMPLETE_REASONS = frozenset({"stop"})
OPENAI_CUTOFF_REASONS = frozenset({"length"})
OPENAI_REFUSED_REASONS = frozenset({"content_filter"})


class InferenceText(str):
    """Completed reply string carrying how the stream ended ('complete', 'unstated', or '')."""

    ended: str

    def __new__(cls, text: str, *, ended: str = ""):
        obj = super().__new__(cls, text)
        obj.ended = str(ended or "")
        return obj


class InferenceError(str):
    """Error text string carrying the stream ending and any partial reply text."""

    ending: str
    partial_text: str

    def __new__(cls, message: str, *, ending: str = "", partial_text: str = ""):
        obj = super().__new__(cls, message)
        obj.ending = str(ending or "")
        obj.partial_text = str(partial_text or "")
        return obj


def _extract_stream_error_message(err_obj: Any) -> str:
    """Extracts the provider's own error message from a stream error payload."""
    if isinstance(err_obj, dict):
        msg = err_obj.get("message")
        if msg:
            return str(msg)
        return json.dumps(err_obj)
    return str(err_obj) if err_obj else ""


def _is_stream_error_value(err_val: Any) -> bool:
    """Returns True when an in-stream `error` field represents a real error (any dict including {}, or any truthy value)."""
    return isinstance(err_val, dict) or bool(err_val)


def _format_stream_error_chunk(
    chunk: Dict[str, Any],
    provider_label: str,
    *,
    check_type_error: bool = False,
) -> Optional[str]:
    """Returns a formatted SSE error frame when `chunk` carries an SSE `event: error` or in-stream error payload."""
    if "_sse_error" in chunk:
        err_obj = chunk["_sse_error"]
    elif check_type_error and chunk.get("type") == "error":
        err_obj = chunk.get("error")
    elif "error" in chunk and _is_stream_error_value(chunk["error"]):
        err_obj = chunk["error"]
    else:
        return None
    detail = _extract_stream_error_message(err_obj)
    prefix = f"{provider_label} stream error"
    err_text = f"{prefix}: {detail}" if detail else prefix
    return f"data: {json.dumps({'error': err_text, 'ending': 'dropped'})}\n\n"


def _format_stream_exception_event(stream_opened: bool, drop_msg: str, pre_open_msg: str = "") -> str:
    """Formats an SSE error frame for a transport exception, tagging opened streams as dropped."""
    if stream_opened:
        return f"data: {json.dumps({'error': drop_msg, 'ending': 'dropped'})}\n\n"
    return f"data: {json.dumps({'error': pre_open_msg})}\n\n"


def _format_stream_ending_event(
    provider_label: str,
    reason: Optional[str],
    *,
    complete_reasons: frozenset,
    cutoff_reasons: frozenset,
    refused_reasons: frozenset,
    missing_message: str,
    refused_subject: Optional[str] = None,
    saw_done: bool = False,
    allow_unstated_done: bool = False,
) -> str:
    """Maps a provider's terminal stop/finish reason (or missing reason) into a canonical SSE ending or error frame."""
    if reason:
        if reason in complete_reasons:
            return f"data: {json.dumps({'ended': 'complete'})}\n\n"
        if reason in cutoff_reasons:
            return f"data: {json.dumps({'error': f'{provider_label} reply cut off ({reason}).', 'ending': 'cut_off'})}\n\n"
        if reason in refused_reasons:
            subject = refused_subject or provider_label
            return f"data: {json.dumps({'error': f'{subject} refused the request ({reason}).', 'ending': 'refused'})}\n\n"
        return f"data: {json.dumps({'error': f'{provider_label} reply did not finish cleanly ({reason}).', 'ending': 'dropped'})}\n\n"
    if allow_unstated_done and saw_done:
        return f"data: {json.dumps({'ended': 'unstated'})}\n\n"
    return f"data: {json.dumps({'error': missing_message, 'ending': 'dropped'})}\n\n"


def _make_sse_error_frame(payload: Any) -> Dict[str, Any]:
    """Wraps an SSE `event: error` payload into an internal error frame, unwrapping a nested `error` field if present."""
    if isinstance(payload, dict) and "error" in payload and _is_stream_error_value(payload["error"]):
        return {"_sse_error": payload["error"]}
    return {"_sse_error": payload}


def _flush_pending_sse_event(
    event_type: str,
    data_lines: list,
    pre_error_payload: Any,
    emitted_in_event: bool,
) -> Optional[Dict[str, Any]]:
    """Flushes any buffered non-JSON `data:` lines or a data-less `event: error` at an event boundary."""
    if data_lines:
        data_str = "\n".join(data_lines).strip()
        try:
            parsed = json.loads(data_str)
        except json.JSONDecodeError:
            return {"_sse_error": data_str} if event_type == "error" else None
        if event_type == "error":
            return _make_sse_error_frame(parsed)
        return parsed if isinstance(parsed, dict) else None
    if event_type == "error" and not emitted_in_event:
        if pre_error_payload is not None:
            return _make_sse_error_frame(pre_error_payload)
        return {"_sse_error": ""}
    return None


def _iter_sse_json_events(
    url: str,
    headers: Dict[str, str],
    payload_bytes: bytes,
    timeout: int = 30,
) -> Generator[Dict[str, Any], None, None]:
    """
    Single Source of Truth SSE HTTP streaming transport for LLM drivers:
    Validates the URL scheme, opens the streaming request, signals stream open, and yields parsed SSE frames
    incrementally as complete JSON payloads arrive (plus `event: error` frames and immediate `_sse_done` on `[DONE]`).
    """
    if not _validate_http_url(url):
        raise ValueError(f"Invalid endpoint URL scheme: {url}")
    with open_fetch_stream(url, headers=headers, data=payload_bytes, timeout=timeout) as response:
        yield {"_sse_opened": True}
        event_type = ""
        data_lines = []
        pre_error_payload: Any = None
        emitted_in_event = False
        for raw_line in response:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                frame = _flush_pending_sse_event(event_type, data_lines, pre_error_payload, emitted_in_event)
                if frame is not None:
                    yield frame
                event_type = ""
                data_lines = []
                pre_error_payload = None
                emitted_in_event = False
                continue
            if line.startswith(":"):
                continue
            if line.startswith("event:"):
                new_event = line[6:].strip()
                if event_type or data_lines:
                    frame = _flush_pending_sse_event(event_type, data_lines, pre_error_payload, emitted_in_event)
                    if frame is not None:
                        yield frame
                    data_lines = []
                    pre_error_payload = None
                elif new_event != "error":
                    pre_error_payload = None
                event_type = new_event
                emitted_in_event = False
            elif line.startswith("data:"):
                val = line[5:].strip()
                if val == "[DONE]":
                    frame = _flush_pending_sse_event(event_type, data_lines, pre_error_payload, emitted_in_event)
                    if frame is not None:
                        yield frame
                    yield {"_sse_done": True}
                    return
                pre_error_payload = None
                data_lines.append(val)
                try:
                    parsed = json.loads("\n".join(data_lines))
                except json.JSONDecodeError:
                    if event_type != "error" and len(data_lines) > 1:
                        try:
                            single = json.loads(val)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(single, dict):
                            yield single
                            if not event_type:
                                pre_error_payload = single
                            data_lines = []
                            emitted_in_event = True
                    continue
                data_lines = []
                emitted_in_event = True
                if event_type == "error":
                    yield _make_sse_error_frame(parsed)
                elif isinstance(parsed, dict):
                    yield parsed
                    if not event_type:
                        pre_error_payload = parsed
        frame = _flush_pending_sse_event(event_type, data_lines, pre_error_payload, emitted_in_event)
        if frame is not None:
            yield frame


def _normalize_direct_model_id(model: str, provider_prefix: str) -> str:
    """Strips catalog prefixes (e.g. 'google/', 'anthropic/', 'models/') for direct first-party REST APIs."""
    clean = str(model or "").strip()
    if "::" in clean:
        clean = clean.split("::", 1)[1].strip()
    for pfx in (f"{provider_prefix}/", "models/"):
        if clean.lower().startswith(pfx.lower()):
            clean = clean[len(pfx):].strip()
    return clean


def stream_anthropic(api_key: str, model: str, messages: list, system_prompt: str) -> Generator[str, None, None]:
    clean_model = _normalize_direct_model_id(model, "anthropic")
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "anthropic-beta": "prompt-caching-2024-07-31",
        "content-type": "application/json",
        "accept": "text/event-stream"
    }

    payload = {
        "model": clean_model,
        "max_tokens": 8192,
        "messages": messages,
        "stream": True
    }
    if system_prompt:
        payload["system"] = [
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"}
            }
        ]

    stream_opened = False
    stop_reason: Optional[str] = None
    try:
        for chunk in _iter_sse_json_events(url, headers, json.dumps(payload).encode("utf-8"), timeout=30):
            if chunk.get("_sse_opened"):
                stream_opened = True
                continue
            if chunk.get("_sse_done"):
                continue
            err_frame = _format_stream_error_chunk(chunk, "Anthropic", check_type_error=True)
            if err_frame is not None:
                yield err_frame
                return
            c_type = chunk.get("type")
            if c_type == "content_block_delta":
                text = chunk.get("delta", {}).get("text", "")
                if text:
                    yield f"data: {json.dumps({'text': text})}\n\n"
            elif c_type == "message_delta":
                sr = (chunk.get("delta") or {}).get("stop_reason")
                if sr is not None and str(sr).strip():
                    stop_reason = str(sr).strip()
    except Exception as e:
        yield _format_stream_exception_event(stream_opened, f"Anthropic stream dropped: {e}", str(e))
        return

    yield _format_stream_ending_event(
        "Anthropic",
        stop_reason,
        complete_reasons=ANTHROPIC_COMPLETE_REASONS,
        cutoff_reasons=ANTHROPIC_CUTOFF_REASONS,
        refused_reasons=ANTHROPIC_REFUSED_REASONS,
        missing_message="Anthropic stream dropped without a stop_reason.",
    )


def _gemini_headers(api_key: str) -> Dict[str, str]:
    """Single source of truth for Google Gemini REST headers."""
    return {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }


def run_audio_transcription(
    provider: str,
    api_key: str,
    model: str,
    audio_base64: str,
    mime_type: str = "audio/webm",
    prompt_hint: str = "Transcribe the spoken developer instruction accurately.",
) -> Tuple[Optional[str], Optional[str], int]:
    """Executes multimodal audio transcription via the configured provider driver. Returns (transcript, error, status_code)."""
    if provider != "gemini" or not api_key:
        return None, f"Push-to-talk transcription requires a multimodal provider (e.g. 'gemini'); active provider is '{provider}'.", 400
    clean_model = _normalize_direct_model_id(model, "google")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{clean_model}:generateContent"
    payload = {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": prompt_hint},
                {"inline_data": {"mime_type": mime_type, "data": audio_base64}},
            ],
        }]
    }
    try:
        resp = fetch_url(
            url,
            method="POST",
            headers=_gemini_headers(api_key),
            data=json.dumps(payload).encode("utf-8"),
            timeout=30.0,
        )
        resp_data = resp.json()
        parts = resp_data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        transcript = "".join(p.get("text", "") for p in parts).strip()
        return transcript, None, 200
    except Exception as e:
        return None, f"Audio transcription failed: {str(e)}", 500


def stream_gemini(api_key: str, model: str, messages: list, system_prompt: str) -> Generator[str, None, None]:
    clean_model = _normalize_direct_model_id(model, "google")
    headers = _gemini_headers(api_key)

    # Gemini requires mapping standard roles to 'user' and 'model'
    gemini_messages = []
    for m in messages:
        role = "model" if m["role"] == "assistant" else "user"
        gemini_messages.append({"role": role, "parts": [{"text": m["content"]}]})

    payload = {"contents": gemini_messages}
    if system_prompt:
        payload["system_instruction"] = {"parts": [{"text": system_prompt}]}
    encoded_payload = json.dumps(payload).encode('utf-8')

    candidate_models = [clean_model]
    if clean_model.endswith("-preview"):
        candidate_models.append(clean_model[:-len("-preview")])
    else:
        candidate_models.append(f"{clean_model}-preview")

    last_http_err = None
    for idx, cand_mod in enumerate(candidate_models):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand_mod}:streamGenerateContent?alt=sse"
        stream_opened = False
        finish_reason: Optional[str] = None
        block_reason: Optional[str] = None
        try:
            for chunk in _iter_sse_json_events(url, headers, encoded_payload, timeout=30):
                if chunk.get("_sse_opened"):
                    stream_opened = True
                    continue
                if chunk.get("_sse_done"):
                    continue
                err_frame = _format_stream_error_chunk(chunk, "Gemini")
                if err_frame is not None:
                    yield err_frame
                    return
                if chunk.get("promptFeedback"):
                    br = (chunk.get("promptFeedback") or {}).get("blockReason")
                    if br is not None and str(br).strip():
                        block_reason = str(br).strip()
                if "candidates" in chunk and chunk["candidates"]:
                    cand0 = chunk["candidates"][0]
                    parts = (cand0.get("content") or {}).get("parts") or []
                    for part in parts:
                        text = part.get("text", "")
                        if text:
                            yield f"data: {json.dumps({'text': text})}\n\n"
                    fr = cand0.get("finishReason")
                    if fr is not None and str(fr).strip():
                        finish_reason = str(fr).strip()
            if block_reason and not finish_reason:
                yield f"data: {json.dumps({'error': f'Gemini blocked the prompt ({block_reason}).', 'ending': 'refused'})}\n\n"
            else:
                yield _format_stream_ending_event(
                    "Gemini",
                    finish_reason,
                    complete_reasons=GEMINI_COMPLETE_REASONS,
                    cutoff_reasons=GEMINI_CUTOFF_REASONS,
                    refused_reasons=GEMINI_REFUSED_REASONS,
                    missing_message="Gemini stream dropped without a finishReason.",
                )
            return
        except urllib.error.HTTPError as he:
            if stream_opened:
                yield _format_stream_exception_event(True, f'Gemini stream dropped for model "{cand_mod}": {he}')
                return
            last_http_err = (cand_mod, he)
            if he.code == 404 and idx + 1 < len(candidate_models):
                continue
            break
        except Exception as e:
            yield _format_stream_exception_event(
                stream_opened,
                f'Gemini stream dropped for model "{cand_mod}": {e}',
                f'Gemini API error for model "{cand_mod}": {e}',
            )
            return

    if last_http_err is not None:
        failed_mod, he = last_http_err
        err_body = ""
        try:
            err_body = he.read().decode("utf-8", errors="replace")[:4000]  # past what the call's record keeps of it
        except Exception:
            pass
        detail = f" ({err_body})" if err_body else ""
        gemini_http_error = f'Gemini API HTTP {he.code} for model "{failed_mod}": {he.reason}{detail}'
        yield f"data: {json.dumps({'error': gemini_http_error})}\n\n"


def stream_openai_compatible(base_url: str, api_key: str, model: str, messages: list, system_prompt: str) -> Generator[str, None, None]:
    """Streams inference from any OpenAI-compatible /v1/chat/completions endpoint (Ollama, LM Studio, vLLM, llama.cpp, OpenAI)."""
    clean_base = (base_url or "http://127.0.0.1:11434/v1").strip().rstrip("/")
    if not _validate_http_url(clean_base):
        yield f"data: {json.dumps({'error': f'Invalid endpoint URL scheme: {clean_base}'})}\n\n"
        return
    url = clean_base if clean_base.endswith("/chat/completions") else f"{clean_base}/chat/completions"

    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
        "Authorization": f"Bearer {api_key.strip() if api_key and api_key.strip() else 'local'}",
    }

    oai_messages = []
    if system_prompt:
        oai_messages.append({"role": "system", "content": system_prompt})
    for m in messages:
        oai_messages.append({"role": m.get("role", "user"), "content": m.get("content", "")})

    payload = {
        "model": model,
        "messages": oai_messages,
        "stream": True,
    }

    stream_opened = False
    saw_done = False
    finish_reason: Optional[str] = None
    try:
        for chunk in _iter_sse_json_events(url, headers, json.dumps(payload).encode("utf-8"), timeout=120):
            if chunk.get("_sse_opened"):
                stream_opened = True
                continue
            if chunk.get("_sse_done"):
                saw_done = True
                continue
            err_frame = _format_stream_error_chunk(chunk, "OpenAI-compatible")
            if err_frame is not None:
                yield err_frame
                return
            choices = chunk.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                text = delta.get("content") or ""
                if text:
                    yield f"data: {json.dumps({'text': text})}\n\n"
                fr = choices[0].get("finish_reason")
                if fr is not None and str(fr).strip():
                    finish_reason = str(fr).strip()
    except Exception as e:
        yield _format_stream_exception_event(
            stream_opened,
            f"OpenAI-compatible stream dropped ({url}): {e}",
            f"OpenAI-compatible endpoint error ({url}): {str(e)}",
        )
        return

    yield _format_stream_ending_event(
        "OpenAI-compatible",
        finish_reason,
        complete_reasons=OPENAI_COMPLETE_REASONS,
        cutoff_reasons=OPENAI_CUTOFF_REASONS,
        refused_reasons=OPENAI_REFUSED_REASONS,
        missing_message=f"OpenAI-compatible stream dropped without finish_reason or [DONE] ({url}).",
        refused_subject="OpenAI-compatible endpoint",
        saw_done=saw_done,
        allow_unstated_done=True,
    )


# The claude CLI driver is off (decided 2026-12-14): `claude -p` acts with the person's Claude Code tools, so it isn't
# a plain LLM call. It stays off until a driver runs it sandboxed: no tools, no MCP servers, no skills, an empty
# working folder, its command line pinned by a test (notes: Pre-existing issues and Decisions, 2026-12-14).
CLAUDE_CLI_DISABLED = ("The Claude CLI driver is disabled until it can run as a sandboxed LLM call (no tools); "
                       "choose another provider for this endpoint.")


def stream_claude_cli(model: str, messages: list, system_prompt: str) -> Generator[str, None, None]:
    """Disabled: answers with one error event and starts nothing (CLAUDE_CLI_DISABLED)."""
    yield f"data: {json.dumps({'error': CLAUDE_CLI_DISABLED})}\n\n"


def run_decisions_inference(
    base_url: str,
    api_key: str,
    model: str,
    messages: list,
    system_prompt: str,
    output_schema: Optional[Union[str, Dict[str, Any]]] = None,
    decision_questions: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Executes a TypeSafe Jev / System-One decision call against POST /api/alpha/decisions
    (supported natively by OpenRouter and TypeSafe endpoints) and synthesizes a deterministic
    JSON response compatible with inSetu output_schema validators.
    """
    clean_base = (base_url or "https://openrouter.ai/api").strip().rstrip("/")
    if clean_base.endswith("/v1"):
        clean_base = clean_base[:-3]
    url = clean_base if clean_base.endswith("/decisions") else f"{clean_base}/alpha/decisions"

    combined_context = ""
    if system_prompt:
        combined_context += f"{system_prompt}\n\n"
    for m in messages:
        combined_context += f"{m.get('content', '')}\n"

    schema_name = str(output_schema or "").strip().lower() if isinstance(output_schema, str) else ""
    if isinstance(decision_questions, dict) and decision_questions:
        questions = {str(k): str(v) for k, v in decision_questions.items() if k and v}
    elif schema_name == "intent_classification":
        candidate_intents = ["EDIT_CODE", "EDIT_PLAN", "CHAT_ONLY"]
        questions = {
            intent: f"Does the user request require {intent}?"
            for intent in candidate_intents
        }
    elif schema_name == "debt_ratchet_verdict":
        questions = {
            "CLEAN": "Is the code diff clean and free of duplicate helpers, dead code, or boundary violations?",
            "REFACTOR": "Does the code diff introduce technical debt (duplicate helpers, unused imports, or dead code) that requires a surgical cleanup patch?",
        }
    else:
        questions = {
            "relevant": "Is this item relevant or affirmative for the stated request?"
        }

    payload = {
        "model": model,
        "context": combined_context.strip(),
        "questions": questions,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key.strip()}",
    }
    try:
        resp = fetch_url(
            url,
            method="POST",
            headers=headers,
            data=json.dumps(payload).encode("utf-8"),
            timeout=20.0,
            allow_private=True,
        )
        resp_data = resp.json()
        answers = resp_data.get("answers") or {}
        scores = {
            k: (float(v.get("noul", 0.0)) if isinstance(v, dict) else float(v or 0.0))
            for k, v in answers.items()
        }
        best_key = max(scores, key=scores.get) if scores else next(iter(questions.keys()), "CLEAN")
        best_score = scores.get(best_key, 0.5)

        if schema_name == "intent_classification":
            return json.dumps({"intent": best_key, "confidence": best_score, "scores": scores}), None
        if schema_name == "debt_ratchet_verdict":
            verdict = "REFACTOR" if best_key == "REFACTOR" and best_score >= 0.5 else "CLEAN"
            return json.dumps({
                "verdict": verdict,
                "confidence": best_score,
                "summary": "Flagged for surgical cleanup." if verdict == "REFACTOR" else "No technical debt detected.",
                "scores": scores,
            }), None
        if "relevant" in questions and len(questions) == 1:
            noul_val = scores.get("relevant", 0.5)
            return json.dumps({"relevant": noul_val >= 0.5, "score": noul_val, "answers": answers}), None
        return json.dumps({
            "selected": best_key,
            "verdict": best_key,
            "confidence": best_score,
            "scores": scores,
            "answers": answers,
        }), None
    except Exception as e:
        return None, f"Decisions API error ({url}): {str(e)}"


def run_single_inference(
    provider: str,
    api_key: str,
    model: str,
    messages: list,
    system_prompt: str,
    base_url: str = "",
    max_parallel: int = 4,
    endpoint_id: str = "",
    is_decision_model: bool = False,
    output_schema: Optional[Union[str, Dict[str, Any]]] = None,
    decision_questions: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    sem = get_provider_semaphore(provider, max_parallel=max_parallel, endpoint_id=endpoint_id)
    with sem:
        if is_decision_model:
            return run_decisions_inference(
                base_url=base_url,
                api_key=api_key,
                model=model,
                messages=messages,
                system_prompt=system_prompt,
                output_schema=output_schema,
                decision_questions=decision_questions,
            )
        full_response = ""
        if provider == "anthropic":
            stream_gen = stream_anthropic(api_key, model, messages, system_prompt)
        elif provider == "gemini":
            stream_gen = stream_gemini(api_key, model, messages, system_prompt)
        elif provider in ("openai_compatible", "openrouter"):
            stream_gen = stream_openai_compatible(base_url, api_key, model, messages, system_prompt)
        elif provider == "claude_cli":
            stream_gen = stream_claude_cli(model, messages, system_prompt)
        else:
            return None, f"Unknown provider: {provider}"

        ended = ""
        for sse_line in stream_gen:
            if sse_line.startswith("data: "):
                data_str = sse_line[6:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk_obj = json.loads(data_str)
                    if "text" in chunk_obj:
                        full_response += chunk_obj["text"]
                    elif "ended" in chunk_obj:
                        ended = str(chunk_obj["ended"] or "")
                    elif "error" in chunk_obj:
                        err_ending = str(chunk_obj.get("ending") or "")
                        err_obj = InferenceError(
                            str(chunk_obj["error"]),
                            ending=err_ending,
                            partial_text=full_response if err_ending else "",
                        )
                        return ("" if err_ending else None), err_obj
                except json.JSONDecodeError:
                    continue
        return InferenceText(full_response, ended=ended), None
