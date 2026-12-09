# Руководство по AI Coaching

## Обзор

AI Coaching в AI Trainer работает поверх локального тренировочного контекста: активности, HRV, сон, readiness, planning checkpoints, execution feedback и история чатов. Интерфейс доступен по `/coach`, выбор провайдера выполняет `api/coach_service.py`, адаптеры находятся в `models/ai_providers.py`.

Демо-режим не требует внешнего API: он автоматически использует `Mock AI (Demo)` и детерминированный локальный dataset.

## Поддерживаемые провайдеры

| Провайдер | Тип | Основные настройки |
|---|---|---|
| OpenAI | cloud | `OPENAI_API_KEY`, `OPENAI_MODEL` |
| Anthropic | cloud | `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` |
| DeepSeek | cloud/OpenAI-compatible | `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL`, `DEEPSEEK_BASE_URL`, `AI_DEEPSEEK_THINKING` |
| Google Gemini | cloud | `GOOGLE_API_KEY`, `GOOGLE_MODEL` |
| Ollama | local | `OLLAMA_HOST`, `OLLAMA_MODEL` |
| Mock AI | local demo | no secrets required |

Current defaults are centralized in `config/settings.py`. Do not hard-code model names in page code; use `Settings` or provider model discovery.

## Environment Setup

Create `.env` from the example and add only the providers you need:

```bash
cp .env.example .env
```

```env
OPENAI_API_KEY=your_openai_key
OPENAI_MODEL=gpt-3.5-turbo

ANTHROPIC_API_KEY=your_anthropic_key
ANTHROPIC_MODEL=claude-3-haiku-20240307

DEEPSEEK_API_KEY=your_deepseek_key
DEEPSEEK_MODEL=deepseek-flash
DEEPSEEK_BASE_URL=https://api.deepseek.com
AI_DEEPSEEK_THINKING=0

GOOGLE_API_KEY=your_google_key
GOOGLE_MODEL=gemini-2.5-flash

OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=gemma3:4b

DEFAULT_AI_PROVIDER=deepseek
```

DeepSeek V4.1 Flash runs with thinking enabled by default, and the hidden reasoning is billed from the same output budget as the visible answer (`AI_RESPONSE_MAX_TOKENS`). Coach calls therefore disable thinking (`AI_DEEPSEEK_THINKING=0`, the default) so athlete-facing answers are not truncated to nothing, and so the deterministic tool sampling of `AI_TOOLS_TEMPERATURE` actually applies — thinking mode ignores `temperature`. Set `AI_DEEPSEEK_THINKING=1` only together with a much larger `AI_RESPONSE_MAX_TOKENS`; if the budget still runs out, the coach surfaces an explicit "answer not received" message instead of an empty answer (non-streaming, Responses and streaming synthesis paths alike) — the failure is intermittent, since it depends on how long the model chooses to reason for a given prompt (issue #558).

Provider secrets are loaded by the backend from `.env`.

## Using AI Coaching

1. Start the app:

```bash
./run_web.sh
```

2. Enable demo mode or configure and sync a data source from Dashboard.
3. Open `/coach`. Configure the preferred provider with `DEFAULT_AI_PROVIDER` in `.env`. Isolated demo verification uses Mock AI.

The AI page uses the current local context. A useful answer depends more on synced/planned data quality than on the provider alone.

## Ollama

For local private answers:

```bash
ollama serve
ollama pull gemma3:4b
```

Set `OLLAMA_HOST` and `OLLAMA_MODEL` in `.env`. Ollama keeps prompts local, but response quality and latency depend on the installed model and machine resources.

## Testing

```bash
# Contributor-safe coverage for provider and AI UI contracts
python -m pytest tests/smoke/test_ai_provider_probes.py -q
python -m pytest tests/smoke/test_ai_coach_runtime.py -q
python -m pytest -m e2e tests/e2e/test_swim_coach_journey.py -q

# Broader local pass without live external systems
python scripts/run_isolated_tests.py -m "not live and not debug and not e2e" tests/
```

Avoid using live provider tests as the default loop; they may require secrets, network access, account balance, or local Ollama.

## Troubleshooting

### Provider is unavailable

- Check the relevant API key in `.env`.
- Check provider account balance/quota.
- For Ollama, verify `ollama serve` and `ollama list`.
- For DeepSeek, verify `DEEPSEEK_BASE_URL` if using a proxy.

### Gemini runtime problems

Use the app launcher or runtime doctor instead of ad-hoc package edits:

```bash
./run_web.sh
python scripts/doctor_env.py check --runtime
python -m pip install -r requirements.txt -r requirements-web.txt
```

### The configured provider is unavailable

Check backend logs for provider resolution. The order and availability checks live in `api/coach_service.py`.

### Answers are generic

Check that local context exists:

- Garmin sync or demo mode has activities.
- HRV/sleep/training status data exists where expected.
- A planning checkpoint exists if asking about a plan.
- Execution feedback has been saved if asking about deviations.

## Safety Notes

- Do not log API keys or Garmin credentials.
- Do not pre-fill secret fields from `.env`.
- Keep demo/acceptance mode isolated from real Garmin sync.
- Prefer Mock AI for screenshots, acceptance checks, and docs examples.
