## Step 12 - Reply drafting and sending (confirmed after your pytest run)
- "Suggest a reply" fills an editable box in the customer's language; nothing is saved or sent until "Send reply"
- Sources: local templates (5 languages x 5 categories, always works) or an optional OpenAI-compatible LLM;
  any LLM failure falls back to the template and says so
- Sending saves an agent_reply message (kept alongside the customer's original), sets first_response_at once,
  and writes a reply_sent audit event
- Tests: 62 new in tests/test_reply_generation.py (expected total 350)

## Enable an LLM (optional) - put these in .env, then restart the server
    LLM_PROVIDER=openai            # or openai_compatible
    LLM_MODEL=gpt-4o-mini          # any model your endpoint offers
    LLM_API_KEY=your-key           # may be empty for a local server such as Ollama
    LLM_BASE_URL=                  # empty = https://api.openai.com/v1 ; Ollama: http://localhost:11434/v1

## Limits
- The LLM path is tested only against a mocked HTTP server, never a live API (no key available while building)
- Hindi and Bangla template wording is mine and has NOT been reviewed by a native speaker
- "Sent" = saved in the conversation. There is no email/SMTP delivery
- mixed/unknown-language tickets get an English draft plus a visible note
- The "started from a suggested draft" flag comes from a hidden form field, so it is a statistic, not a security control
