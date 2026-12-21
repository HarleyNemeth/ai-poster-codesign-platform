# ADR-001: An LLM provider router with open-weight models first

- **Status:** Accepted, 2026-12-21 (M0)
- **Context:** free AI tiers are volatile.
  - The FYP's provider, GitHub Models, was retired in July 2026, which broke every request.
  - Its replacement, Gemini's free tier, is proprietary and has per-model daily quotas (some allow only 20 requests a day).
  - Project constraints: zero cost, open-weight models by default, commercial-safe licences, and quotas acceptable if daily capacity stays useful.
- **Decision:**
  - Every LLM call goes through a router over OpenAI-compatible `/chat/completions` endpoints, ordered by `LLM_PROVIDER_ORDER`.
  - Default order:
    1. Groq
    2. Cloudflare Workers AI
    3. OpenRouter `:free`
    4. Ollama (self-hosted)
    5. Gemini
    6. a generic "custom" provider
  - The first four serve **Apache-2.0 open-weight models** (gpt-oss, Qwen3). The same weights can be self-hosted, so the product never depends on one vendor's free tier.
  - Each provider has a model list. On a 429, 5xx or timeout the router moves to the next model or provider. A model that returned 429 is skipped for `LLM_COOLDOWN_SECONDS`.
  - Per-client and global daily budgets protect the shared quota.
- **Consequences:**
  - Losing one provider degrades capacity rather than availability.
  - Small open models are weaker at structured output. This is mitigated by constrained schemas and validation (M2) and an eval harness (M1).
  - Providers differ in which parameters they support (`response_format`, `reasoning_effort`), so these are set per provider preset.
  - The rate limits are in memory and per instance, which is acceptable on one free instance. A shared store would be needed if the app scales out.
- **Alternatives rejected:**
  - Gemini only: a proprietary dependency with low quotas.
  - Hosting our own model on free GPU: there's no durable free GPU tier, and HF ZeroGPU gives about 3.5 minutes a day.
  - Paid APIs: against the cost constraint.
