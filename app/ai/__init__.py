"""Which AI answers, and how it is asked (docs/plans/ai-accounts.md).

- ``base``: the one interface (``LlmProvider``), its answer and the kinds of failure.
- ``providers``: the fixed table of providers. Nobody can type an address.
- ``adapters``: the three wire formats (OpenAI-style, Anthropic, Gemini) and the key check.
- ``keys``: a person's key, sealed.
- ``accounts``: what is stored: connections, the choice, OpenRouter sign-in.
- ``who``: ``who_answers``, the one place that decides who answers for a person.
- ``places``: how many requests one person, and everyone, may have under way.
"""
