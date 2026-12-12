# AI providers in Daymark

In **Admin → AI providers**, choose **Add provider**, enter the connection details and click **Save provider**. Daymark loads the model list from the provider’s `/models` endpoint. For a connection saved in Daymark, use **Refresh models** to replace its catalog with the provider’s current list. A failed refresh leaves the saved list intact.

Use **Advanced model settings** if you want a restricted list or your provider does not support discovery. Enter one model ID per line. Refreshing replaces this list too. Discovery filters out some incompatible models, but a listed model may still lack structured JSON support. Use **Test model** to verify it. The test sends a fictional grocery purchase. Saved API keys are encrypted with Daymark's server encryption key.

| Provider | Setup |
| --- | --- |
| OpenAI | Enter an API key for your OpenAI API project and choose a model that supports structured outputs in Chat Completions under AI features. [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=chat) |
| Anthropic Claude | Enter your Anthropic API key and choose a model that supports structured outputs in the Messages API under AI features. [Claude structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) |
| OpenAI-compatible | Enter your server's API base URL, such as `http://ollama:11434/v1` or `http://vllm:8000/v1`. The server needs to be reachable from both the Daymark API and worker. Enter a bearer key if the endpoint requires one. Daymark expects JSON schema support in Chat Completions. [Ollama](https://docs.ollama.com/api/openai-compatibility) · [vLLM](https://docs.vllm.ai/en/latest/features/structured_outputs/) |

For a compatible provider, add its exact origin to `DAYMARK_AI_COMPATIBLE_ORIGINS` on the server. An origin is the scheme, hostname, and optional port, such as `http://ollama:11434`. Add the full base URL in Admin after restarting the API and worker with the updated allowlist. Each allowed origin is trusted to receive requests from the server. Use HTTPS when sending API keys outside loopback. Set `DAYMARK_AI_CA_BUNDLE` to a PEM CA bundle path on both services if your endpoint uses a private CA.

## Select a model for a task

Set **Admin → AI features → Global default** to the provider and model you want to use across profiles. Saving a default leaves features off until a profile owner opts in. In **Settings → AI features**, choose **Global default** or select a specific model for each feature. Existing explicit choices stay pinned. To resume following the default, select **Global default** and save.

If the default changes models on the same connection, features following it switch automatically. A change of provider requires renewed consent from each affected profile owner. Removing the default or losing access to its model pauses features that depend on it. Explicit overrides continue using their chosen models while those models are available.

For **Transaction suggestions**, turn the feature on and confirm the destination. Each task is configured independently for that profile. Transaction suggestions are off by default and require the Daymark Celery worker and Beat scheduler. After a saved connection changes its endpoint, approve the new destination before the task resumes.

In **Admin → AI features**, an administrator can pause an individual feature for all profiles. Pausing transaction suggestions stops new model requests and hides suggestions in Review. Making the feature available again restores access for profiles that already opted in. The same page shows the current profile's controls when the administrator owns that profile.

For uncategorized, posted transactions, the worker sends minimized statement text, credit or debit direction, and eligible category names to the selected connection. Details such as balances, transaction amounts, and attachments stay in Daymark. Ambiguous descriptions can remain uncategorized. In **Review**, use or dismiss each suggestion. **Remember this merchant** saves the accepted category as a merchant rule. Turning off the task stops queued work from making new requests and hides suggestions.

## Daymark assistant

Choose **Settings → AI features → Daymark assistant**, select a provider and model, turn it on, confirm the destination and save. This is independent of transaction suggestions and works without a background worker. The bottom-right chat button appears on profiles you own when the feature is available and the selected model is configured.

Ask about spending, balances, goals, monthly budgets or investments. Each request can use up to three read-only lookups through Daymark’s MCP actions and shared readers. Daymark supplies the profile identity. No MCP token is needed. Search results for transactions cover up to 30 rows. For a monthly category limit, review the proposed change and use **Confirm and save budget** to apply it. The model cannot write records or place trades.

Daymark sends your question, up to four previous exchanges and relevant financial results to the selected model. These may include merchant names, balances, spending and holdings. Check the provider’s retention policy before enabling it. The conversation stays in memory in this tab. Use **New chat** to clear it. Reloading or switching profiles also clears it.

### Optional web search

Add a [Brave Search API key with LLM Context access](https://api-dashboard.search.brave.com/documentation/services/llm-context) under **Admin → API keys → Brave Search** or configure the environment variable below. Select **Web search** for a message and enter the public search terms separately. Only that query goes to Brave. The model receives the query and excerpts, and Daymark displays the source links. Each message may use two model requests and one optional search. Provider charges may apply.

## Configure through the environment

Supply these optional variables to both the API and worker, for example in `backend/.env` for the bundled Compose stack. Saved Admin changes take precedence over the corresponding server-configured connection. Removing a saved override restores its server configuration when present. Environment settings make models available and leave profile tasks off until a profile owner enables them.

| Variable | Use |
| --- | --- |
| `DAYMARK_AI_OPENAI_API_KEY`, `DAYMARK_AI_OPENAI_MODELS` | Default OpenAI connection and JSON array of model IDs. |
| `DAYMARK_AI_ANTHROPIC_API_KEY`, `DAYMARK_AI_ANTHROPIC_MODELS` | Default Claude connection and JSON array of model IDs. |
| `DAYMARK_AI_COMPATIBLE_BASE_URL`, `DAYMARK_AI_COMPATIBLE_MODELS`, `DAYMARK_AI_COMPATIBLE_API_KEY` | Optional compatible connection. Its base URL also authorizes that origin. Set the key only if the server requires it. |
| `DAYMARK_AI_COMPATIBLE_ORIGINS` | JSON array of authorized origins for compatible connections added from Admin. |
| `DAYMARK_BRAVE_SEARCH_API_KEY` | Optional Brave Search key for assistant web searches. |
| `DAYMARK_AI_CA_BUNDLE` | Optional PEM CA bundle path for model endpoints. |
