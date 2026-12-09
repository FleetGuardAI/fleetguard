import logging
from typing import List, Dict, Any, Optional, AsyncIterator
import openai
from openai import AsyncOpenAI

from config import settings
from infrastructure.llm.provider import (
    LLMProvider,
    LLMMessage,
    LLMResponse,
    LLMValidationError,
    LLMServiceUnavailableError,
)

logger = logging.getLogger("fleetguard.infrastructure.llm.openai")



class OpenAIProvider(LLMProvider):
    """Implementation of LLMProvider for OpenAI."""

    def __init__(self):
        # Prefer Gemini API key if present
        api_key = settings.GEMINI_API_KEY or settings.OPENAI_API_KEY
        if not api_key:
            logger.warning("API key is not set. LLMProvider will fail on calls.")
        
        base_url = settings.LLM_BASE_URL
        model = settings.OPENAI_MODEL
        
        if settings.GEMINI_API_KEY:
            # When using Gemini API key, we must hit the Gemini OpenAI-compatible endpoint if no custom base_url is set
            if not base_url:
                base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
            # Use gemini model if we are using gemini endpoint. Default to gemini-3.6-flash
            if model == "gpt-4o": # Only override if it wasn't explicitly changed from the default
                model = "gemini-3.6-flash"
            
        masked_key = f"{api_key[:8]}...{api_key[-4:]}" if api_key else "None"
        logger.info(f"Initializing AsyncOpenAI: base_url={base_url}, model={model}, key={masked_key}")
        self.client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=30.0)
        self.model = model

    def _build_completion_kwargs(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]],
        temperature: float,
        max_tokens: Optional[int],
        *,
        stream: bool = False,
    ) -> Dict[str, Any]:
        oai_messages = []
        for msg in messages:
            m: Dict[str, Any] = {"role": msg.role, "content": msg.content}
            if msg.name:
                m["name"] = msg.name
            if msg.tool_call_id:
                m["tool_call_id"] = msg.tool_call_id
            if msg.tool_calls:
                m["tool_calls"] = msg.tool_calls
            oai_messages.append(m)

        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": oai_messages,
            "temperature": temperature,
        }
        if stream:
            kwargs["stream"] = True
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if tools:
            kwargs["tools"] = tools
        return kwargs

    @staticmethod
    def _map_openai_error(exc: Exception) -> Exception:
        if isinstance(exc, openai.BadRequestError):
            logger.error("OpenAI/Groq chat completion bad request (tool schema or argument validation failure): %s", exc)
            return LLMValidationError(
                "The AI provider could not process the tool parameters for this request. Please try rephrasing your inquiry."
            )
        if isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError)):
            logger.error("OpenAI/Groq API connection or timeout error: %s", exc)
            return LLMServiceUnavailableError("AI provider service temporarily unavailable due to connection timeout.")
        if isinstance(exc, openai.RateLimitError):
            logger.error("OpenAI/Groq rate limit exceeded: %s", exc)
            return LLMServiceUnavailableError("AI service rate limit exceeded. Please try again shortly.")
        logger.error("OpenAI/Groq chat completion unexpected failure: %s", exc)
        return LLMServiceUnavailableError("AI service temporarily unavailable. Please try again later.")

    async def chat(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        kwargs = self._build_completion_kwargs(messages, tools, temperature, max_tokens, stream=False)
        try:
            response = await self.client.chat.completions.create(**kwargs)
            choice = response.choices[0]

            tool_calls_raw = choice.message.tool_calls
            tool_calls = None
            if tool_calls_raw:
                tool_calls = [
                    {
                        "id": tc.id,
                        "type": tc.type,
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in tool_calls_raw
                ]

            llm_message = LLMMessage(
                role=choice.message.role,
                content=choice.message.content or "",
                tool_calls=tool_calls,
            )

            return LLMResponse(
                message=llm_message,
                finish_reason=choice.finish_reason,
            )
        except Exception as e:
            raise self._map_openai_error(e) from e

    async def chat_stream(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        kwargs = self._build_completion_kwargs(messages, tools, temperature, max_tokens, stream=True)
        tool_calls_by_index: Dict[int, Dict[str, Any]] = {}
        finish_reason: Optional[str] = None

        try:
            stream = await self.client.chat.completions.create(**kwargs)
            async for chunk in stream:
                choices = getattr(chunk, "choices", None)
                if not choices:
                    continue
                choice = choices[0]
                if getattr(choice, "finish_reason", None):
                    finish_reason = choice.finish_reason

                delta = getattr(choice, "delta", None)
                if delta is None:
                    continue

                text_delta = getattr(delta, "content", None)
                if text_delta:
                    yield {"type": "token", "delta": text_delta}

                delta_tool_calls = getattr(delta, "tool_calls", None)
                if delta_tool_calls:
                    for tc_delta in delta_tool_calls:
                        idx = getattr(tc_delta, "index", None)
                        if idx is None:
                            idx = 0
                        entry = tool_calls_by_index.setdefault(
                            idx,
                            {
                                "id": "",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        tc_id = getattr(tc_delta, "id", None)
                        if tc_id:
                            entry["id"] = tc_id
                        tc_type = getattr(tc_delta, "type", None)
                        if tc_type:
                            entry["type"] = tc_type
                        fn_delta = getattr(tc_delta, "function", None)
                        if fn_delta:
                            fn_name = getattr(fn_delta, "name", None)
                            if fn_name:
                                entry["function"]["name"] += fn_name
                            fn_args = getattr(fn_delta, "arguments", None)
                            if fn_args:
                                entry["function"]["arguments"] += fn_args

            if tool_calls_by_index:
                assembled: List[Dict[str, Any]] = []
                for idx in sorted(tool_calls_by_index.keys()):
                    entry = tool_calls_by_index[idx]
                    if not entry["id"]:
                        entry["id"] = f"call_{idx}"
                    assembled.append(entry)
                yield {"type": "tool_calls", "tool_calls": assembled}

            yield {
                "type": "done",
                "finish_reason": finish_reason or ("tool_calls" if tool_calls_by_index else "stop"),
            }
        except Exception as e:
            raise self._map_openai_error(e) from e
