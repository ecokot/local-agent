from collections.abc import Sequence

from openai import (
    APIConnectionError,
    APITimeoutError,
    DefaultHttpx2Client,
    OpenAI,
    OpenAIError,
)


class ModelClientError(Exception):
    """Base exception for model client errors."""


class ModelConnectionError(ModelClientError):
    """Cannot connect to the model server."""


class ModelRequestError(ModelClientError):
    """The model server rejected or failed the request."""


class ModelResponseError(ModelClientError):
    """The model returned an invalid response."""


MAX_INPUT_CHARS = 64_000
MAX_RESPONSE_CHARS = 32_000


class ModelClient:
    def __init__(
        self,
        base_url: str = "http://localhost:1235/v1",
        api_key: str = "lm-studio",
        timeout: float = 120.0,
    ) -> None:
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
            max_retries=0,
            http_client=DefaultHttpx2Client(trust_env=False),
        )

    def complete(
        self,
        model: str,
        messages: Sequence[dict[str, str]],
        temperature: float = 0.2,
    ) -> str:
        if not isinstance(model, str) or not model.strip():
            raise ValueError("Model name cannot be empty")

        if not messages:
            raise ValueError("Messages cannot be empty")
        if any(
            not isinstance(message, dict)
            or not isinstance(message.get("role"), str)
            or not isinstance(message.get("content"), str)
            for message in messages
        ):
            raise ModelRequestError(
                "Every message must contain string role and content"
            )
        if sum(len(message["content"]) for message in messages) > MAX_INPUT_CHARS:
            raise ModelRequestError(
                "Model input exceeds the configured character limit"
            )

        try:
            response = self.client.chat.completions.create(
                model=model,
                messages=list(messages),
                temperature=temperature,
            )
        except (APIConnectionError, APITimeoutError):
            raise ModelConnectionError(
                "Cannot connect to the selected model server"
            ) from None
        except OpenAIError as error:
            status_code = getattr(error, "status_code", None)
            suffix = f" (HTTP {status_code})" if status_code is not None else ""
            raise ModelRequestError(
                f"Model API request failed{suffix}"
            ) from None

        try:
            choices = response.choices
            if not choices:
                raise ModelResponseError("Model returned no choices")
            content = choices[0].message.content
        except (AttributeError, IndexError, TypeError):
            raise ModelResponseError(
                "Model returned an invalid response structure"
            ) from None

        if not isinstance(content, str) or not content.strip():
            raise ModelResponseError("Model returned empty content")
        if len(content) > MAX_RESPONSE_CHARS:
            raise ModelResponseError(
                "Model response exceeds the configured character limit"
            )

        return content

    def close(self) -> None:
        self.client.close()
