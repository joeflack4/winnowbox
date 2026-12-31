import { afterEach, describe, expect, it, vi } from "vitest";
import { askModel, browserSupported, contextFor, listModels, localAddress, MAX_CONTEXT } from "./client";

const ollama = { kind: "ollama", port: 11434, model: "qwen3.5:4b" } as const;
const request = { system: "s", user: "u", answer_schema: {}, max_tokens: 4000 };
const reply = (data: unknown) => new Response(JSON.stringify(data), { status: 200 });

afterEach(() => vi.unstubAllGlobals());

describe("a model on this computer", () => {
  it("is only ever asked at 127.0.0.1, with a port from 1024 to 65535, and nothing of this page goes along", async () => {
    expect(localAddress(11434, "/api/chat")).toBe("http://127.0.0.1:11434/api/chat");
    for (const port of [80, 1023, 65536, 1.5, Number.NaN]) expect(() => localAddress(port, "/api/chat")).toThrow();
    const fetch = vi.fn().mockResolvedValue(reply({ models: [{ name: "a" }, { name: "b:cloud" }, { name: "c", remote_model: "x" }] }));
    vi.stubGlobal("fetch", fetch);
    expect(await listModels(ollama, "a key Ollama has no use for")).toEqual(["a"]);
    expect(fetch.mock.calls[0]![1]).toMatchObject({ redirect: "error", credentials: "omit", referrerPolicy: "no-referrer", headers: {} });
  });

  it("is left alone when it, or its reply, says it runs on somebody else's computer, whatever the server", async () => {
    const other = { kind: "openai", port: 8080, model: "m" } as const;
    const fetch = vi.fn().mockResolvedValue(reply({ data: [{ id: "a" }, { id: "b-cloud" }, { id: "c", remote_host: "x" }] }));
    vi.stubGlobal("fetch", fetch);
    expect(await listModels(other, "")).toEqual(["a"]);
    fetch.mockResolvedValue(reply({ remote_host: "https://example.com", choices: [{ message: { content: "{}" } }] }));
    await expect(askModel(other, "", request, false, new AbortController().signal)).rejects.toMatchObject({ problem: "cloud" });
  });

  it("is given room for the whole prompt, or isn't asked", async () => {
    expect(contextFor("hello", 1000)).toBe(4096);
    expect(contextFor("a".repeat(30_000), 4000)).toBe(16_384);
    expect(contextFor("a".repeat(100_000), 4000)).toBeNull();
    expect(contextFor("漢".repeat(30_000), 4000, MAX_CONTEXT)).toBeNull();
    const fetch = vi.fn().mockResolvedValue(reply({ model_info: { "x.context_length": 4096 } }));
    vi.stubGlobal("fetch", fetch);
    await expect(askModel(ollama, "", { ...request, user: "a".repeat(9000) }, false, new AbortController().signal)).rejects.toMatchObject({ problem: "too_long" });
    expect(fetch).toHaveBeenCalledTimes(1); // what the model can hold was asked, and nothing was sent after
    fetch.mockResolvedValue(reply({ remote_host: "https://ollama.com" }));
    await expect(askModel(ollama, "", request, false, new AbortController().signal)).rejects.toMatchObject({ problem: "cloud" });
  });

  it("isn't tried in Safari or on a phone", () => {
    const mac = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)";
    expect(browserSupported(`${mac} Version/18.0 Safari/605.1.15`, 0)).toBe(false);
    expect(browserSupported(`${mac} Chrome/140.0 Safari/537.36`, 0)).toBe(true);
    expect(browserSupported("Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0", 0)).toBe(true);
    expect(browserSupported("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) CriOS/140.0 Safari/604.1", 5)).toBe(false);
  });
});
