from collections.abc import Iterator, Sequence
from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage


class ScriptedToolCallingChatModel(GenericFakeChatModel):
    # Replay scripted model responses and accept LangChain tool bindings

    def bind_tools(
        self,
        tools: Sequence[Any],
        *,
        tool_choice: str | dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> "ScriptedToolCallingChatModel":
        return self


def tool_call(
    name: str,
    arguments: dict[str, Any],
    call_id: str = "test-call",
) -> AIMessage:
    # Build a model response that asks the agent to invoke one tool
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": name,
                "args": arguments,
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def scripted_model(*responses: AIMessage | str) -> ScriptedToolCallingChatModel:
    # Create a fake chat model that returns responses in the supplied order
    return ScriptedToolCallingChatModel(messages=iter(responses))
