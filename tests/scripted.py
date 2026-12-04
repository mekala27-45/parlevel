"""A scripted model for workflow tests: each agent gets its own list of turns."""

from collections.abc import AsyncGenerator, Callable
from typing import Any

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

Step = dict[str, Any] | Callable[[LlmRequest], dict[str, Any]]


class ScriptedLlm(BaseLlm):
    model: str = "scripted"
    steps: list[Any] = []
    prompt_tokens: int = 100

    requests: list[Any] = []

    def model_post_init(self, context: Any) -> None:
        self._i = 0
        self.requests = []

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        self.requests.append(llm_request)
        if self._i >= len(self.steps):
            raise AssertionError(f"script for {self.model} exhausted after {self._i} turns")
        step = self.steps[self._i]
        self._i += 1
        if callable(step):
            step = step(llm_request)
        if "call" in step:
            part = types.Part(function_call=types.FunctionCall(name=step["call"], args=step.get("args", {})))
        else:
            part = types.Part(text=step["text"])
        yield LlmResponse(
            content=types.Content(role="model", parts=[part]),
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=self.prompt_tokens,
                candidates_token_count=20,
                total_token_count=self.prompt_tokens + 20,
            ),
        )


def last_tool_text(req: LlmRequest) -> str:
    for content in reversed(req.contents):
        for part in content.parts or []:
            if part.function_response is not None:
                return str(part.function_response.response)
    return ""
