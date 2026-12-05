# Yandex AI Studio in OpenDGUS

In the **AI** tab, open provider settings and select **Yandex AI Studio**. Enter the
Yandex Cloud folder ID and save an AI Studio API key for that folder. The key uses
the same encrypted OS secret storage as the other providers (session-only if the
desktop cannot encrypt it). Do not add a key to a project or to Git.

**Alice AI LLM Flash** (`aliceai-llm-flash`) is the default. The model menu can
load the available chat models from that folder, or you can enter a model name
or its full `gpt://<folder_ID>/<model>` URI manually. The selected model must support
function calling for the AI designer to make changes. If model discovery is denied,
you can still type the model manually: discovery needs the `yc.ai.models.viewer`
scope separately from the `yc.ai.languageModels.execute` scope used for chat.
See Yandex's [access management](https://aistudio.yandex.ru/en/docs/ai-studio/security/)
and [model list guide](https://aistudio.yandex.ru/en/docs/ai-studio/operations/models/get).

The adapter uses Yandex's [OpenAI-compatible function calling](https://aistudio.yandex.ru/en/docs/ai-studio/operations/generation/completions-function)
at the fixed Yandex HTTPS endpoint. The chat sends your prompt, current project
context and tool result text to Yandex. This integration does not send rendered
images to Yandex, even if the selected model is multimodal; the images can still
appear locally in the AI tab. Replies are displayed as each provider request
finishes, rather than token by token. A failed request never switches to another
provider. Switching to a different model or folder starts fresh provider context.
