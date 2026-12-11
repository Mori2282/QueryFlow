import assert from "node:assert/strict";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { test } from "node:test";
import { setTimeout as delay } from "node:timers/promises";

const endpoint = "http://127.0.0.1:9231";
const output = new URL("../../docs/screenshots/living-glass/", import.meta.url);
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

async function recordVideo({ call, evaluate, frames }, theme) {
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
    new URL(`living-glass-${theme}.webm`, output),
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
      theme: document.getElementById('startup').dataset.theme === 'system'
        ? document.getElementById('startup').dataset.scheme
        : document.getElementById('startup').dataset.theme,
      art: getComputedStyle(document.querySelector('.startup-stage')).display,
      animation: getComputedStyle(document.querySelector('.startup-light-source')).animationName,
      overlay: getComputedStyle(document.querySelector('.startup-specular')).display,
      transition: getComputedStyle(document.getElementById('startup')).transitionProperty,
    })
  `),
  );
  if (mode === "record") {
    assert.equal(starting.ready, false, "Attach before startup finishes");
    assert.equal(starting.animation, "startup-specular-pass");
    await delay(910);
    assert.equal(
      await evaluate("document.getElementById('startup').inert"),
      false,
    );
    const splash = await call("Page.captureScreenshot", { format: "png" });
    await mkdir(output, { recursive: true });
    await writeFile(
      new URL(
        `living-glass-${starting.theme === "light" ? "moonstone" : "obsidian"}.png`,
        output,
      ),
      Buffer.from(splash.data, "base64"),
    );
  }
  if (mode === "disabled") {
    assert.equal(starting.art, "none");
    assert.equal(starting.animation, "none");
    assert.equal(starting.overlay, "none");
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
    assert.equal(starting.overlay, "none");
    assert.equal(starting.transition, "opacity, visibility");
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

  if (mode === "optics") {
    const result = await evaluate(`(() => {
      const source = document.querySelector('.startup-light-source');
      const specular = source.getAnimations().find(({ animationName }) =>
        animationName === 'startup-specular-pass');
      const haloLayer = document.querySelector('.startup-halo');
      const halo = haloLayer.getAnimations().find(({ animationName }) =>
        animationName === 'startup-activation-glow');
      const clock = specular.effect.getTiming();
      const readPhase = (position) => {
        specular.currentTime = halo.currentTime = clock.delay + clock.duration * position;
        const transform = new DOMMatrix(getComputedStyle(source).transform);
        const side = source.offsetWidth;
        return [transform.e / side, transform.f / side, +getComputedStyle(haloLayer).opacity];
      };
      return {
        mask: getComputedStyle(document.querySelector('.startup-specular')).maskImage,
        lower: readPhase(.19),
        crossing: readPhase(.52),
        crest: readPhase(.87),
        clock,
        haloClock: halo.effect.getTiming(),
      };
    })()`);
    const theme = starting.theme === "light" ? "moonstone" : "obsidian";
    assert.match(result.mask, new RegExp(`specular-${theme}\\.png`));
    assert.equal(result.clock.delay, result.haloClock.delay);
    assert.equal(result.clock.duration, result.haloClock.duration);
    const { lower, crossing, crest } = result;
    assert.ok(lower[0] < -0.15 && lower[1] > 0.2);
    assert.ok(Math.abs(crossing[0]) < 0.08 && Math.abs(crossing[1]) < 0.1);
    assert.ok(crest[0] > 0.15 && crest[1] < -0.2);
    assert.ok(crossing[2] > lower[2] && crossing[2] > crest[2]);
  }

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
    if (mode === "record") {
      await recordVideo(
        browser,
        starting.theme === "light" ? "moonstone" : "obsidian",
      );
    }
  }
  assert.deepEqual(browser.errors, []);
});
