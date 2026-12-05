import { expect, test } from "@playwright/test";

test("LLM timeout chaos shows fallback and marked observability span", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
  await page.getByText("Chaos lab", { exact: true }).click();
  const panel = page.locator(".chaos-panel");
  await expect(panel).toHaveCSS("background-color", "rgb(255, 255, 255)");
  await expect(panel.getByText("LLM timeout", { exact: true })).toHaveCSS("color", "rgb(0, 0, 0)");
  await expect(panel.getByRole("combobox")).toHaveCSS("color", "rgb(0, 0, 0)");
  await expect(panel.getByRole("button", { name: "Reset all" })).toHaveCSS("color", "rgb(0, 0, 0)");
  await page.getByLabel("LLM timeout").click();
  await expect(page.getByRole("status")).toContainText("llm_timeout");
  await expect(panel.getByRole("status")).toHaveCSS("color", "rgb(0, 0, 0)");
  await page.getByPlaceholder("Ask Acme Support anything…").fill("What is the refund policy?");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.getByText(/AI service is taking too long or is rate-limited/)).toBeVisible();
  await page.getByRole("button", { name: "Observe" }).click();
  await expect(page.getByText(/CHAOS \/ llm \/ degraded/)).toBeVisible();
  await expect(page.getByText("llm: open")).toBeVisible();
});

test("simulated voice uses browser playback once after a TTS failure", async ({ page }) => {
  await page.addInitScript(() => {
    const voiceTest = { starts: 0, spoken: [] as string[] };
    Object.assign(window, {
      voiceTest,
      SpeechRecognition: class {
        onend: (() => void) | null = null;
        start() {
          voiceTest.starts++;
        }
        stop() {
          this.onend?.();
        }
      },
    });
    Object.defineProperty(navigator.mediaDevices, "getUserMedia", {
      value: async () => {
        throw new Error("Microphone unavailable in test");
      },
    });
    Object.defineProperty(window.speechSynthesis, "speak", {
      value: (utterance: SpeechSynthesisUtterance) => voiceTest.spoken.push(utterance.text),
    });
  });
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
  await page.getByText("Chaos lab", { exact: true }).click();
  await page.getByLabel("TTS failure").click();
  await expect(page.getByRole("status")).toContainText("tts_failure");
  await page.getByText("Chaos lab", { exact: true }).click();

  const voiceStarted = page
    .waitForEvent("websocket", (ws) => ws.url().endsWith("/voice"))
    .then((ws) =>
      ws.waitForEvent("framereceived", {
        predicate: ({ payload }) => String(payload).includes("voice_session_started"),
      }),
    );
  await page.getByTitle("Start voice mode").click();
  await voiceStarted;
  await page.getByRole("button", { name: "Simulate" }).click();
  await expect(page.getByRole("button", { name: "Unmute" })).toBeVisible();
  await expect(page.getByText(/Server speech generation failed/)).toBeVisible();
  const voiceTest = () =>
    page.evaluate(() => (window as Window & { voiceTest?: { starts: number; spoken: string[] } }).voiceTest);
  await expect.poll(voiceTest).toEqual({ starts: 1, spoken: [expect.stringContaining("99.9%")] });
  await expect(page.locator(".message.user")).toHaveCount(1);
  await expect(page.locator(".message.assistant")).toHaveCount(1);
});

test("browser speech failure explains the reason and leaves text chat available", async ({ page }) => {
  await page.addInitScript(() => {
    Object.assign(window, {
      SpeechRecognition: class {
        onerror: ((event: { error: string }) => void) | null = null;
        start() {
          queueMicrotask(() => this.onerror?.({ error: "network" }));
        }
      },
    });
    Object.defineProperty(navigator.mediaDevices, "getUserMedia", {
      value: async () => {
        throw new Error("Microphone unavailable in test");
      },
    });
  });
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
  await page.getByTitle("Start voice mode").click();
  await expect(page.getByText(/could not reach its speech recognition service/)).toBeVisible();
  await page.getByRole("button", { name: "End voice" }).click();
  await page.getByRole("textbox", { name: "Message" }).fill("What is the refund policy?");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.locator(".citation summary")).toContainText("Refund Policy");
});

test("browser playback pauses recognition and ignores a late echo result", async ({ page }) => {
  await page.addInitScript(() => {
    type Result = { resultIndex: number; results: Array<{ 0: { transcript: string }; isFinal: boolean }> };
    let recognize: ((event: Result) => void) | null = null;
    let lateResult: ((event: Result) => void) | null = null;
    let playing: SpeechSynthesisUtterance | undefined;
    const emit = (handler: typeof recognize, transcript: string) =>
      handler?.({ resultIndex: 0, results: [{ 0: { transcript }, isFinal: true }] });
    Object.assign(window, {
      SpeechRecognition: class {
        onresult: typeof recognize = null;
        start() {
          recognize = this.onresult;
          lateResult = recognize;
        }
        stop() {
          recognize = null;
        }
      },
    });
    Object.defineProperty(navigator.mediaDevices, "getUserMedia", {
      value: async () => {
        throw new Error("Microphone unavailable in test");
      },
    });
    Object.defineProperty(window.speechSynthesis, "speak", {
      value: (utterance: SpeechSynthesisUtterance) => {
        playing = utterance;
        utterance.dispatchEvent(new Event("start"));
        emit(lateResult, "Echo of the assistant reply");
        document.body.dataset.recognizingDuringPlayback = String(Boolean(recognize));
      },
    });
    window.addEventListener("test-speech", () => emit(recognize, "What is the refund policy?"));
    window.addEventListener("test-playback-end", () => {
      playing?.dispatchEvent(new Event("end"));
      document.body.dataset.recognizingAfterPlayback = String(Boolean(recognize));
    });
  });
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
  const voiceStarted = page
    .waitForEvent("websocket", (ws) => ws.url().endsWith("/voice"))
    .then((ws) =>
      ws.waitForEvent("framereceived", {
        predicate: ({ payload }) => String(payload).includes("voice_session_started"),
      }),
    );
  await page.getByTitle("Start voice mode").click();
  await voiceStarted;
  await expect(page.getByText("Using browser speech fallback.")).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("test-speech")));
  await expect(page.locator("body")).toHaveAttribute("data-recognizing-during-playback", "false");
  await expect(page.locator(".voice-state")).toHaveText("speaking");
  await expect(page.locator(".message.user")).toHaveCount(1);
  await expect(page.locator(".message.user")).toContainText("What is the refund policy?");
  await page.evaluate(() => window.dispatchEvent(new Event("test-playback-end")));
  await expect(page.locator("body")).toHaveAttribute("data-recognizing-after-playback", "true");
  await expect(page.locator(".voice-state")).toHaveText("idle");
});
