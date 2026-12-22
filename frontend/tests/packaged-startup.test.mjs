import assert from "node:assert/strict";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { test } from "node:test";
import { setTimeout as delay } from "node:timers/promises";

const endpoint = "http://127.0.0.1:9231";
const output = new URL("../../docs/screenshots/phase-2d/", import.meta.url);
const expectedVersion = JSON.parse(
  await readFile(new URL("../package.json", import.meta.url), "utf8"),
).version;

async function until(probe) {
  const deadline = Date.now() + 16_000;
  do {
    const value = await probe();
    if (value) return value;
    await delay(35);
  } while (Date.now() < deadline);
  assert.fail("Timed out waiting for packaged QueryFlow");
}

async function connect() {
  const url = await until(async () => {
    try {
      const targets = await (await fetch(`${endpoint}/json/list`)).json();
      return targets.find(
        ({ type, url }) =>
          type === "page" && new URL(url).hostname === "tauri.localhost",
      )?.webSocketDebuggerUrl;
    } catch {
      return undefined;
    }
  });
  assert.equal(new URL(url).host, new URL(endpoint).host);
  const socket = new WebSocket(url);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });

  const pending = new Map();
  const frames = [];
  const errors = [];
  let number = 0;
  socket.addEventListener("message", ({ data }) => {
    const { id, method, params, result, error } = JSON.parse(data);
    pending.get(id)?.(result, error);
    if (method === "Runtime.exceptionThrown") {
      errors.push(params.exceptionDetails.text);
    }
    if (method === "Page.screencastFrame") {
      frames.push({ bytes: params.data, time: params.metadata.timestamp });
      void call("Page.screencastFrameAck", { sessionId: params.sessionId });
    }
  });

  function call(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++number;
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`Timed out: ${method}`));
      }, 12_000);
      pending.set(id, (result, error) => {
        clearTimeout(timer);
        pending.delete(id);
        if (error) reject(new Error(error.message));
        else resolve(result);
      });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }

  async function evaluate(expression) {
    const result = await call("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    assert.ok(!result.exceptionDetails, expression);
    return result.result.value;
  }

  return { call, evaluate, frames, errors, close: () => socket.close() };
}

async function recordVideo({ call, evaluate, frames }) {
  await delay(550);
  await call("Page.stopScreencast");
  assert.ok(
    frames.length >= 12,
    `Only ${frames.length} native frames received`,
  );
  const duration = frames.at(-1).time - frames[0].time;
  assert.ok(
    duration > 0.6 && duration < 12,
    `Screencast duration: ${duration}`,
  );
  const video = await evaluate(`(async () => {
    const frames = ${JSON.stringify(frames)};
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    const images = await Promise.all(frames.map(({ bytes }) => createImageBitmap(
      new Blob([Uint8Array.fromBase64(bytes)], { type: 'image/jpeg' })
    )));
    canvas.width = images[0].width;
    canvas.height = images[0].height;
    context.drawImage(images[0], 0, 0);
    const stream = canvas.captureStream(30);
    const recorder = new MediaRecorder(stream, { mimeType: 'video/webm;codecs=vp8' });
    const chunks = [];
    recorder.ondataavailable = ({ data }) => chunks.push(data);
    const finished = new Promise((resolve) => { recorder.onstop = resolve; });
    const start = performance.now();
    recorder.start();
    for (let i = 1; i < frames.length; i++) {
      const at = (frames[i].time - frames[0].time) * 1000;
      await new Promise((resolve) => setTimeout(resolve, Math.max(0, at - (performance.now() - start))));
      context.drawImage(images[i], 0, 0);
    }
    await new Promise((resolve) => setTimeout(resolve, 220));
    recorder.stop();
    await finished;
    stream.getTracks().forEach((track) => track.stop());
    images.forEach((image) => image.close());
    const reader = new FileReader();
    return new Promise((resolve) => {
      reader.onload = () => resolve(reader.result.split(',')[1]);
      reader.readAsDataURL(new Blob(chunks, { type: 'video/webm' }));
    });
  })()`);
  await mkdir(output, { recursive: true });
  await writeFile(
    new URL("liquid-infinity-installed.webm", output),
    Buffer.from(video, "base64"),
  );
  console.log(
    `Captured ${frames.length} WebView2 frames over ${duration.toFixed(2)} s`,
  );
}

test("installed QueryFlow boot, IPC and first screen", {
  timeout: 45_000,
}, async (t) => {
  const mode = process.env.QUERYFLOW_QA_PACKAGED_MODE ?? "overview";
  const browser = await connect();
  t.after(() => browser.close());
  const { call, evaluate } = browser;
  await call("Runtime.enable");
  if (mode === "record") {
    await call("Page.startScreencast", {
      format: "jpeg",
      quality: 87,
      maxWidth: 1200,
      maxHeight: 800,
      everyNthFrame: 1,
    });
  }
  const starting = await until(() =>
    evaluate(`
    document.getElementById('startup')?.dataset.motion !== undefined && ({
      ready: document.getElementById('startup').inert,
      theme: document.getElementById('startup').dataset.theme,
      art: getComputedStyle(document.querySelector('.startup-stage')).display,
      animation: getComputedStyle(document.querySelector('.startup-refraction i')).animationName,
    })
  `),
  );
  if (mode === "record") {
    assert.equal(starting.ready, false, "Attach before startup finishes");
    assert.equal(starting.animation, "startup-reflection");
    await delay(380);
    assert.equal(
      await evaluate("document.getElementById('startup').inert"),
      false,
    );
    const splash = await call("Page.captureScreenshot", { format: "png" });
    await mkdir(output, { recursive: true });
    await writeFile(
      new URL("liquid-infinity-installed.png", output),
      Buffer.from(splash.data, "base64"),
    );
  }
  if (mode === "disabled") {
    assert.equal(starting.art, "none");
    assert.equal(starting.animation, "none");
  }
  if (mode === "slow") {
    assert.equal(starting.ready, false);
    await delay(700);
    assert.equal(
      await evaluate("document.getElementById('startup').inert"),
      false,
    );
    assert.match(
      await evaluate("document.querySelector('.startup-caption').textContent"),
      /Starting local service|Запуск локального сервиса/,
    );
  }
  if (mode === "reduced") {
    assert.equal(starting.art, "grid");
    assert.equal(starting.animation, "none");
    if (process.env.QUERYFLOW_QA_STUDIO_THEME) {
      assert.equal(starting.theme, process.env.QUERYFLOW_QA_STUDIO_THEME);
      assert.equal(starting.ready, false);
      const splash = await call("Page.captureScreenshot", { format: "png" });
      await mkdir(output, { recursive: true });
      await writeFile(
        new URL("moonstone-reduced-motion.png", output),
        Buffer.from(splash.data, "base64"),
      );
    }
  }
  await until(() => evaluate("document.getElementById('startup')?.inert"));
  assert.equal(await evaluate("location.hostname"), "tauri.localhost");
  assert.equal(await evaluate("document.title"), "QueryFlow");

  if (mode === "failure") {
    await until(() =>
      evaluate(
        "document.querySelector('.topbar .badge--error, .topbar .badge--unavailable') !== null",
      ),
    );
    await evaluate("location.hash='#/system'");
    await until(() =>
      evaluate("document.querySelector('.system-page [role=alert]') !== null"),
    );
  } else {
    const settings = await evaluate(
      "window.__TAURI_INTERNALS__.invoke('get_settings')",
    );
    const info = await evaluate(
      "window.__TAURI_INTERNALS__.invoke('get_system_info')",
    );
    assert.equal(info.app_version, expectedVersion);
    assert.equal(info.storage, "ready");
    const first = mode === "welcome";
    assert.equal(settings.onboarding_completed, !first);
    await until(() =>
      evaluate(
        first
          ? "document.querySelector('.welcome-hero') !== null"
          : "document.querySelector('.overview-page') !== null",
      ),
    );
    if (mode === "discovery") {
      const code =
        await evaluate(`window.__TAURI_INTERNALS__.invoke('start_discovery', {
        selection: { consent: false, mode: 'quick', methods: [] },
      }).then(() => null, (error) => error.code)`);
      assert.equal(code, "discovery_consent_required");
      await evaluate("location.hash='#/sources'");
      await until(() =>
        evaluate("document.querySelector('.discovery-panel') !== null"),
      );
      assert.equal(
        await evaluate(
          "document.querySelector('.discovery-panel [type=submit]').disabled",
        ),
        true,
      );
      await evaluate(
        "document.querySelector('.discovery-panel [aria-controls]').click()",
      );
      await evaluate(
        "document.querySelector('.discovery-method-options input[value=selective]').click()",
      );
      await until(() =>
        evaluate(
          "document.querySelector('.discovery-method-options input[value=processes]') !== null",
        ),
      );
      await evaluate(
        "document.querySelector('.discovery-method-options input[value=processes]').click()",
      );
      await evaluate(
        "document.querySelector('.discovery-panel input[name=discovery-consent]').click()",
      );
      await evaluate(
        "document.querySelector('.discovery-panel [type=submit]').click()",
      );
      await until(() =>
        evaluate(
          "document.querySelector('.discovery-report[data-status=completed]') !== null",
        ),
      );
      assert.equal(
        await evaluate(
          "document.querySelectorAll('.discovery-methods li').length",
        ),
        1,
      );
    }
    if (mode === "connections") {
      await evaluate("location.hash='#/sources'");
      await until(() =>
        evaluate(
          "document.querySelector('.connection-profiles') && !document.querySelector('.connection-profiles .spinner')",
        ),
      );
      const observed = await evaluate(`(async () => {
        const invoke = (name, value) => window.__TAURI_INTERNALS__.invoke(name, value);
        const profiles = await invoke('list_connection_profiles');
        const absent = await invoke('get_connection_credential_state', {
          id: crypto.randomUUID(),
        }).catch(error => error.code);
        const probe = await invoke('get_connection_probe', {
          id: crypto.randomUUID(),
        }).catch(error => error.code);
        const consent = await invoke('start_discovery', {
          selection: { consent: false, mode: 'quick', methods: [] },
        }).catch(error => error.code);
        return [Array.isArray(profiles), absent, probe, consent];
      })()`);
      assert.deepEqual(observed, [
        true,
        "profile_not_found",
        "profile_not_found",
        "discovery_consent_required",
      ]);
      await evaluate(
        "document.querySelector('[data-action=manual-source]').click()",
      );
      await until(() =>
        evaluate(
          "document.querySelector('.manual-connection[open] [name=manual-host]') !== null",
        ),
      );
      await evaluate("document.querySelector('.manual-connection').close()");
      await evaluate("location.hash='#/schema'");
      await until(() =>
        evaluate(
          "document.querySelector('.schema-page h1') && !document.querySelector('.schema-page .skeleton')",
        ),
      );
      const catalog = await until(async () => {
        const code =
          await evaluate(`window.__TAURI_INTERNALS__.invoke('get_schema_catalog', {
          id: crypto.randomUUID(),
        }).then(() => 'unexpected_success', error => error.code)`);
        return code === "backend_busy" ? false : code;
      });
      assert.equal(catalog, "profile_not_found");
    }
    if (mode === "toggle") {
      await evaluate("location.hash='#/appearance'");
      await until(() =>
        evaluate(
          "document.querySelector('.studio-tabs [data-panel=motion]') !== null",
        ),
      );
      await evaluate(
        "document.querySelector('.studio-tabs [data-panel=motion]').click()",
      );
      await until(() =>
        evaluate(
          "document.querySelector('.studio-startup-toggle input') !== null",
        ),
      );
      await evaluate(
        "document.querySelector('.studio-startup-toggle input').click()",
      );
      await evaluate(
        "document.querySelector('.studio-actions [type=submit]').click()",
      );
      await until(() =>
        evaluate(
          "document.querySelector('.studio-actions [type=submit]:disabled') && document.querySelector('.studio-actions [role=status]').textContent.trim() !== ''",
        ),
      );
      const updated = await evaluate(
        "window.__TAURI_INTERNALS__.invoke('get_settings')",
      );
      assert.equal(updated.startup_effects, !settings.startup_effects);
    }
    if (mode === "record") await recordVideo(browser);
  }
  assert.deepEqual(browser.errors, []);
});
