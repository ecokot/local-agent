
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



def test_client_disables_sdk_retries_and_closes_http_client():
    with patch("local_agent.model_client.OpenAI") as mock_openai:
        client = ModelClient(
            base_url="http://localhost:11434/v1",
            api_key="ollama",
        )

        assert mock_openai.call_args.kwargs["max_retries"] == 0
        client.close()
        mock_openai.return_value.close.assert_called_once()


def test_api_error_does_not_expose_server_error_text_or_credentials():
    from openai import OpenAIError

    from local_agent.model_client import ModelRequestError

    with patch("local_agent.model_client.OpenAI") as mock_openai:
        mock_openai.return_value.chat.completions.create.side_effect = (
            OpenAIError("secret-value echoed by server")
        )
        client = ModelClient(api_key="secret-value")

        with pytest.raises(ModelRequestError) as error:
            client.complete(
                model="test-model",
                messages=[{"role": "user", "content": "Hello"}],
            )

    assert "secret-value" not in str(error.value)
    assert "secret-value" not in repr(error.value)


def test_connection_error_is_classified_without_retry(monkeypatch):
    from local_agent.model_client import ModelConnectionError

    class FakeConnectionError(Exception):
        pass

    monkeypatch.setattr(
        "local_agent.model_client.APIConnectionError",
        FakeConnectionError,
    )
    with patch("local_agent.model_client.OpenAI") as mock_openai:
        mock_openai.return_value.chat.completions.create.side_effect = (
            FakeConnectionError("private connection detail")
        )
        client = ModelClient()

        with pytest.raises(ModelConnectionError) as error:
            client.complete(
                model="test-model",
                messages=[{"role": "user", "content": "Hello"}],
            )

    assert "private connection detail" not in str(error.value)
    mock_openai.return_value.chat.completions.create.assert_called_once()


def test_malformed_response_structure_is_rejected():
    from local_agent.model_client import ModelResponseError

    with patch("local_agent.model_client.OpenAI") as mock_openai:
        mock_openai.return_value.chat.completions.create.return_value = None
        client = ModelClient()

        with pytest.raises(ModelResponseError, match="invalid response structure"):
            client.complete(
                model="test-model",
                messages=[{"role": "user", "content": "Hello"}],
            )


def test_timeout_error_is_classified_without_retry(monkeypatch):
    from local_agent.model_client import ModelConnectionError

    class FakeTimeoutError(Exception):
        pass

    monkeypatch.setattr(
        "local_agent.model_client.APITimeoutError",
        FakeTimeoutError,
    )
    with patch("local_agent.model_client.OpenAI") as mock_openai:
        mock_openai.return_value.chat.completions.create.side_effect = (
            FakeTimeoutError("private timeout detail")
        )
        client = ModelClient()

        with pytest.raises(ModelConnectionError) as error:
            client.complete(
                model="test-model",
                messages=[{"role": "user", "content": "Hello"}],
            )

    assert "private timeout detail" not in str(error.value)
    mock_openai.return_value.chat.completions.create.assert_called_once()
