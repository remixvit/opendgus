import { describe, expect, it } from "vitest";
import {
  AiProvider, baseUrlFor, chatRequest, DEFAULT_SETTINGS, missingSetting, modelFor, modelsFor,
  normalizeModelLists, normalizeSettings, secretName, withBaseUrl, withModel, withYandexFolder,
} from "./aiSettings";

const yandex: AiProvider = { id: "yandex", name: "Yandex AI Studio", default_model: "aliceai-llm-flash", needs_key: true };

describe("Yandex AI Studio settings", () => {
  it("passes the folder only for Yandex, with a fixed endpoint and separate key", () => {
    const s = withYandexFolder(withBaseUrl(DEFAULT_SETTINGS, "yandex", "https://wrong.example"), " b1gfolder  ");
    expect(missingSetting(DEFAULT_SETTINGS, yandex, null)).toBe("key");
    expect(missingSetting(DEFAULT_SETTINGS, yandex, "test-key")).toBe("folder");
    expect(missingSetting(s, yandex, "test-key")).toBeNull();
    expect(baseUrlFor(s, yandex)).toBe("");
    expect(secretName("yandex")).toBe("ai.apiKey.yandex");
    expect(chatRequest(s, yandex, "test-key", "s", "hi")).toMatchObject({
      provider: "yandex", model: "aliceai-llm-flash", api_key: "test-key", base_url: null, folder_id: "b1gfolder",
    });
    const ollama: AiProvider = { id: "ollama", name: "Ollama", needs_key: false, default_model: "tiny" };
    expect(chatRequest(s, ollama, "test-key", "s", "hi")).not.toHaveProperty("folder_id");
  });

  it("keeps the valid folder locally but drops invalid values and incidental key fields", () => {
    expect(normalizeSettings({ provider: "yandex", yandexFolderId: " b1gfolder ", apiKey: "test-key" }))
      .toEqual({ ...DEFAULT_SETTINGS, provider: "yandex", yandexFolderId: "b1gfolder" });
    expect(normalizeSettings({ provider: "yandex", yandexFolderId: "b1g/different" })).not.toHaveProperty("yandexFolderId");
  });

  it("keeps the model alias on folder switch, but discards old URIs and old cached model lists", () => {
    const a = withYandexFolder(DEFAULT_SETTINGS, "old");
    const full = withModel(a, "yandex", "gpt://old/qwen");
    const alias = withModel(a, "yandex", "qwen");
    const lists = normalizeModelLists({ yandex: { models: [{ id: "gpt://old/qwen", name: "Qwen" }], folderId: "old" } });
    expect(modelsFor(lists, a, "yandex")).toHaveLength(1);
    const b = withYandexFolder(full, "new");
    expect(modelsFor(lists, b, "yandex")).toBeUndefined();
    expect(modelFor(b, yandex)).toBe("aliceai-llm-flash");
    expect(modelFor(withYandexFolder(alias, "new"), yandex)).toBe("qwen");
  });
});
