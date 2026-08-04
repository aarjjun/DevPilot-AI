# Providers

DevPilot uses a provider-independent LLM boundary.

Supported providers:

- Gemini
- OpenAI
- OpenRouter

Install provider extras:

```bash
pip install "devpilot-labs[gemini]"
pip install "devpilot-labs[openai]"
pip install "devpilot-labs[openrouter]"
```

Configure credentials:

```bash
devpilot auth login
devpilot auth status
devpilot auth switch
devpilot auth logout
```

The rest of DevPilot should depend on the provider interface, not on provider-specific SDKs.
