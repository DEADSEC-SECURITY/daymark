# AI providers in Daymark

In **Admin → AI providers**, choose **Add provider**, enter the connection details and click **Save provider**. Daymark loads the model list from the provider’s `/models` endpoint. For a connection saved in Daymark, use **Refresh models** to replace its catalog with the provider’s current list. A failed refresh leaves the saved list intact.

Use **Advanced model settings** if you want a restricted list or your provider does not support discovery. Enter one model ID per line. Refreshing replaces this list too. Discovery filters out some incompatible models, but a listed model may still lack structured JSON support. Use **Test model** to verify it. The test sends a fictional grocery purchase. Saved API keys are encrypted with Daymark's server encryption key.

| Provider | Setup |
| --- | --- |
| OpenAI | Enter an API key for your OpenAI API project and choose a model that supports structured outputs in Chat Completions under AI features. [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=chat) |
| Anthropic Claude | Enter your Anthropic API key and choose a model that supports structured outputs in the Messages API under AI features. [Claude structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) |
| OpenAI-compatible | Enter your server's API base URL, such as `http://ollama:11434/v1` or `http://vllm:8000/v1`. The server needs to be reachable from both the Daymark API and worker. Enter a bearer key if the endpoint requires one. Daymark expects JSON schema support in Chat Completions. [Ollama](https://docs.ollama.com/api/openai-compatibility) · [vLLM](https://docs.vllm.ai/en/latest/features/structured_outputs/) |

For a compatible provider, add its exact origin to `DAYMARK_AI_COMPATIBLE_ORIGINS` on the server. An origin is the scheme, hostname, and optional port, such as `http://ollama:11434`. Add the full base URL in Admin after restarting the API and worker with the updated allowlist. Each allowed origin is trusted to receive requests from the server. Use HTTPS when sending API keys outside loopback. Set `DAYMARK_AI_CA_BUNDLE` to a PEM CA bundle path on both services if your endpoint uses a private CA.

## Configure AI features for everyone

Open **Admin → AI features**. Select a global default or choose a specific model in a feature’s dropdown. Turn on the switch next to each feature you want. Changes save immediately and apply to all existing and future profiles. Only administrators can change these settings.

Both switches start off, including after upgrading from per-profile settings. Saved providers and the global default remain in place. Daymark ignores older personal model choices and activation settings. Turning off a feature preserves its model selection.

Features set to **Global default** follow changes to the default provider and model. Removing the default pauses those features. An explicit override keeps using its own provider and model. If a model disappears or a connection changes endpoint, choose a working model to resume.

## Transaction suggestions

Enable **Transaction suggestions** in **Admin → AI features**. This requires the Daymark Celery worker and Beat scheduler. Daymark processes each profile separately using that profile’s own categories. Suggestions remain subject to review by the owner.

For uncategorized, posted transactions, the worker sends minimized statement text, credit or debit direction, and eligible category names to the selected connection. Details such as balances, transaction amounts, and attachments stay in Daymark. Ambiguous descriptions can remain uncategorized. In **Review**, use or dismiss each suggestion. **Remember this merchant** saves the accepted category as a merchant rule. Turning off the task stops queued work from making new requests and hides suggestions.

## Daymark assistant

Turn on **Daymark assistant** in **Admin → AI features**. This is independent of transaction suggestions and works without a background worker. The bottom-right chat button appears on profiles you own when the feature is available and the selected model is configured.

Ask about spending, balances, goals, monthly budgets or investments. Each request can use up to three read-only lookups through Daymark’s MCP actions and shared readers. Daymark supplies the profile identity. No MCP token is needed. Search results for transactions cover up to 30 rows. For a monthly category limit, review the proposed change and use **Confirm and save budget** to apply it. The model cannot write records or place trades.

Daymark sends your question, up to four previous exchanges and relevant financial results to the selected model. These may include merchant names, balances, spending and holdings. Check the provider’s retention policy before enabling it. The conversation stays in memory in this tab. Use **New chat** to clear it. Reloading or switching profiles also clears it.

### Optional web search

Add a [Brave Search API key with LLM Context access](https://api-dashboard.search.brave.com/documentation/services/llm-context) under **Admin → API keys → Brave Search** or configure the environment variable below. Select **Web search** for a message and enter the public search terms separately. Only that query goes to Brave. The model receives the query and excerpts, and Daymark displays the source links. Each message may use two model requests and one optional search. Provider charges may apply.

## Configure through the environment

Supply these optional variables to both the API and worker, for example in `backend/.env` for the bundled Compose stack. Saved Admin changes take precedence over the corresponding server-configured connection. Removing a saved override restores its server configuration when present. Configuring a provider does not turn on any features.

| Variable | Use |
| --- | --- |
| `DAYMARK_AI_OPENAI_API_KEY`, `DAYMARK_AI_OPENAI_MODELS` | Default OpenAI connection and JSON array of model IDs. |
| `DAYMARK_AI_ANTHROPIC_API_KEY`, `DAYMARK_AI_ANTHROPIC_MODELS` | Default Claude connection and JSON array of model IDs. |
| `DAYMARK_AI_COMPATIBLE_BASE_URL`, `DAYMARK_AI_COMPATIBLE_MODELS`, `DAYMARK_AI_COMPATIBLE_API_KEY` | Optional compatible connection. Its base URL also authorizes that origin. Set the key only if the server requires it. |
| `DAYMARK_AI_COMPATIBLE_ORIGINS` | JSON array of authorized origins for compatible connections added from Admin. |
| `DAYMARK_BRAVE_SEARCH_API_KEY` | Optional Brave Search key for assistant web searches. |
| `DAYMARK_AI_CA_BUNDLE` | Optional PEM CA bundle path for model endpoints. |
