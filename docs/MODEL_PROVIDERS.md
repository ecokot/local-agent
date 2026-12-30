# Model providers: LM Studio and Ollama

The application can use both local OpenAI-compatible servers in one run.
Planner and Reviewer have independent provider/model assignments. Both roles
may point to the same provider or to different providers.

## Configuration

Copy `config.example.toml` and adjust the paths, model IDs, and endpoints:

```toml
[models]
timeout = 120

[models.providers.lm_studio]
base_url = "http://localhost:1235/v1"
api_key_env = "LOCAL_AGENT_LM_STUDIO_API_KEY"

[models.providers.ollama]
base_url = "http://localhost:11434/v1"
api_key_env = "LOCAL_AGENT_OLLAMA_API_KEY"

[models.roles.planner]
provider = "lm_studio"
model = "qwen3.5_4b"

[models.roles.reviewer]
provider = "ollama"
model = "qwen3.5:4b"
```

The `api_key_env` values are names of environment variables, not credentials.
If specified, the named variable must exist and be non-empty. Do not put API
keys or tokens in TOML. For local servers that do not require authentication,
the application uses non-secret placeholder values (`lm-studio` and
`ollama`) expected by the OpenAI-compatible client interface.

Set the optional key variables in PowerShell before starting the application:

```powershell
$env:LOCAL_AGENT_LM_STUDIO_API_KEY = "your-local-key"
$env:LOCAL_AGENT_OLLAMA_API_KEY = "your-local-key"
uv run local-agent --config .\config.toml
```

Omit `api_key_env` when a server does not require a key. The example
endpoints are LM Studio `http://localhost:1235/v1` and Ollama
`http://localhost:11434/v1`.

## Legacy environment configuration

When the TOML file has no `[models]` section, the existing
`LOCAL_AGENT_MODEL_*` environment variables remain supported:

- `LOCAL_AGENT_MODEL_BASE_URL` (default: `http://localhost:1235/v1`);
- `LOCAL_AGENT_MODEL_API_KEY` (default: `lm-studio`);
- `LOCAL_AGENT_MODEL_TIMEOUT` (default: `120`);
- `LOCAL_AGENT_MODEL_ID`, or role overrides
  `LOCAL_AGENT_MODEL_PLANNER` and `LOCAL_AGENT_MODEL_REVIEWER`.

This compatibility path assigns both roles to the same endpoint. The old
settings are not silently mixed with the new provider assignments.

## Runtime behavior

Each distinct configured provider endpoint gets one OpenAI-compatible client.
Roles assigned to the same provider reuse that client. The clients are closed
when application startup or execution exits, including exceptional exits.
Requests use Chat Completions with retries disabled. If the selected server is
unavailable or rejects a request, the application reports an explicit model
error; it does not switch providers or models automatically.

Planner and Reviewer continue to validate their responses locally using the
existing strict Pydantic JSON schemas. No provider-specific response format or
tool-calling behavior is enabled by this configuration.
