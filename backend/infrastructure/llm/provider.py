"""
FleetGuard — LLM Provider Interface
"""

from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, AsyncIterator, Type, TypeVar
from pydantic import BaseModel

TModel = TypeVar("TModel", bound=BaseModel)


class LLMMessage(BaseModel):
    role: str
    content: str
    name: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_call_id: Optional[str] = None


class LLMResponse(BaseModel):
    message: LLMMessage
    finish_reason: str


class LLMProviderError(Exception):
    """Base exception for all LLM provider interactions."""
    pass


class LLMValidationError(LLMProviderError):
    """Raised when the LLM provider rejects request schema, prompt, or tool call parameters (HTTP 400)."""
    pass


class LLMServiceUnavailableError(LLMProviderError):
    """Raised when the LLM provider is unreachable, timed out, or experiencing outages (HTTP 5xx / connection error)."""
    pass


class LLMProvider(ABC):
    """Abstract interface for LLM operations."""

    @abstractmethod
    async def chat(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
    ) -> LLMResponse:
        """
        Sends a sequence of messages to the LLM and returns its response.
        If tools are provided, the LLM may elect to call one or more tools.
        """
        pass

    @abstractmethod
    async def chat_stream(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Streams completion chunks from the LLM.
        Yields:
          - {"type": "token", "delta": str}
          - {"type": "tool_calls", "tool_calls": [...]}
          - {"type": "done", "finish_reason": str}
        """
        if False:
            yield {}

    async def extract_structured_from_image(
        self,
        image_bytes: bytes,
        mime_type: str,
        schema: Type[TModel],
    ) -> TModel:
        """
        Isolated, tool-less vision extraction returning a strictly validated Pydantic model.
        """
        raise NotImplementedError("Vision structured extraction is not implemented for this provider.")

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        filename: str,
        mime_type: str,
        prompt: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Transcribe ephemeral in-memory audio into text and metadata.
        """
        raise NotImplementedError("Audio transcription is not implemented for this provider.")
