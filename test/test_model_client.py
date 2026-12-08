
from unittest.mock import MagicMock, patch

import pytest

from local_agent.model_client import (
    ModelClient,
    ModelResponseError,
)


def test_complete_returns_model_response():
    fake_response = MagicMock()
    fake_response.choices[0].message.content = "Hello!"

    with patch("local_agent.model_client.OpenAI") as mock_openai:
        mock_openai.return_value.chat.completions.create.return_value = (
            fake_response
        )

        client = ModelClient()
        result = client.complete(
            model="test-model",
            messages=[{"role": "user", "content": "Hello"}],
        )

    assert result == "Hello!"


def test_complete_rejects_empty_response():
    fake_response = MagicMock()
    fake_response.choices = []

    with patch("local_agent.model_client.OpenAI") as mock_openai:
        mock_openai.return_value.chat.completions.create.return_value = (
            fake_response
        )

        client = ModelClient()

        with pytest.raises(ModelResponseError):
            client.complete(
                model="test-model",
                messages=[{"role": "user", "content": "Hello"}],
            )


def test_complete_rejects_oversized_input_before_request():
    from local_agent.model_client import MAX_INPUT_CHARS, ModelRequestError

    with patch("local_agent.model_client.OpenAI") as mock_openai:
        client = ModelClient()
        with pytest.raises(ModelRequestError, match="character limit"):
            client.complete(
                model="test-model",
                messages=[{
                    "role": "user",
                    "content": "x" * (MAX_INPUT_CHARS + 1),
                }],
            )

        mock_openai.return_value.chat.completions.create.assert_not_called()


def test_complete_rejects_oversized_response():
    from local_agent.model_client import MAX_RESPONSE_CHARS

    fake_response = MagicMock()
    fake_response.choices[0].message.content = "x" * (MAX_RESPONSE_CHARS + 1)

    with patch("local_agent.model_client.OpenAI") as mock_openai:
        mock_openai.return_value.chat.completions.create.return_value = fake_response
        client = ModelClient()

        with pytest.raises(ModelResponseError, match="character limit"):
            client.complete(
                model="test-model",
                messages=[{"role": "user", "content": "Hello"}],
            )


def test_complete_rejects_malformed_message_before_request():
    from local_agent.model_client import ModelRequestError

    with patch("local_agent.model_client.OpenAI") as mock_openai:
        client = ModelClient()

        with pytest.raises(ModelRequestError):
            client.complete(
                model="test-model",
                messages=[{"role": "user", "content": 123}],
            )

        mock_openai.return_value.chat.completions.create.assert_not_called()
