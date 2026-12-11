import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { test } from "node:test";
import { setTimeout as delay } from "node:timers/promises";

const endpoint = "http://127.0.0.1:9231";
const devOrigin = "http://127.0.0.1:1420";
const screenshots = new URL(
  "../../docs/screenshots/phase-2b/",
  import.meta.url,
);

async function connect() {
  const targets = await (await fetch(`${endpoint}/json/list`)).json();
  const target = targets.find(
    (item) => item.type === "page" && new URL(item.url).origin === devOrigin,
  );
  assert.ok(
    target,
    "Start the isolated QueryFlow Tauri WebView2 test session first",
  );
  const url = new URL(target.webSocketDebuggerUrl);
  assert.equal(url.host, new URL(endpoint).host);

  const socket = new WebSocket(url);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  let nextId = 0;
  const pending = new Map();
  const exceptions = [];
  socket.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.method === "Runtime.exceptionThrown") {
      exceptions.push(message.params.exceptionDetails.text);
    }
    if (
      message.method === "Runtime.consoleAPICalled" &&
      message.params.type === "error"
    ) {
      exceptions.push(
        message.params.args[0]?.value ?? "WebView2 console error",
      );
    }
    pending.get(message.id)?.(message);
  });

  function call(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++nextId;
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`${method} timed out`));
      }, 8_000);
      pending.set(id, ({ result, error }) => {
        clearTimeout(timer);
        pending.delete(id);
        if (error) reject(new Error(`${method}: ${error.message}`));
        else resolve(result);
      });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }
  return { call, exceptions, close: () => socket.close() };
}

test("Phase 2B core screens in the QueryFlow WebView2", {
  timeout: 90_000,
}, async (t) => {
  const browser = await connect();
  t.after(() => browser.close());
  const { call } = browser;
  await call("Runtime.enable");
  await call("Emulation.setFocusEmulationEnabled", { enabled: true });

  async function evaluate(expression) {
    const reply = await call("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    assert.ok(!reply.exceptionDetails, expression);
    return reply.result.value;
  }

  async function waitFor(expression) {
    const deadline = Date.now() + 16_000;
    while (!(await evaluate(`Boolean(${expression})`))) {
      assert.ok(Date.now() < deadline, expression);
      await delay(120);
    }
  }

  async function click(selector) {
    await evaluate(`(() => {
      const target = document.querySelector(${JSON.stringify(selector)});
      target.focus();
      target.click();
    })()`);
  }

  async function press(key, code) {
    for (const type of ["keyDown", "keyUp"]) {
      await call("Input.dispatchKeyEvent", {
        type,
        key,
        code: key,
        windowsVirtualKeyCode: code,
        ...(type === "keyDown" && key === "Enter" && { text: "\r" }),
      });
    }
  }

  async function screenshotsFor(name) {
    if (process.env.QUERYFLOW_QA_SCREENSHOTS !== "1") return;
    await call("Input.dispatchMouseEvent", {
      type: "mouseMoved",
      x: 14,
      y: 14,
    });
    await evaluate("document.fonts.ready.then(() => true)");
    await delay(350);
    await mkdir(screenshots, { recursive: true });
    const { data } = await call("Page.captureScreenshot", {
      format: "png",
      captureBeyondViewport: true,
    });
    await writeFile(
      new URL(`${name}.png`, screenshots),
      Buffer.from(data, "base64"),
    );
  }

  async function go(hash, selector) {
    await evaluate(`location.hash = ${JSON.stringify(hash)}`);
    await waitFor(
      `location.hash === ${JSON.stringify(hash)} && document.querySelector(${JSON.stringify(selector)})`,
    );
  }

  async function savePreferences(theme, locale) {
    await go("#/settings", ".settings-form");
    await click(`.theme-option input[value="${theme}"]`);
    await evaluate(`(() => {
      const field = document.querySelector('.settings-language select');
      field.value = ${JSON.stringify(locale)};
      field.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    const changed = await evaluate(
      "!document.querySelector('.settings-footer button[type=submit]').disabled",
    );
    if (changed) await click(".settings-footer button[type=submit]");
    await waitFor(
      `document.documentElement.dataset.theme === ${JSON.stringify(theme)} && document.documentElement.lang === ${JSON.stringify(locale)} && document.querySelector('.settings-footer button[type=submit]:disabled')`,
    );
  }

  async function reloadAtHome(selector) {
    await evaluate("location.hash = ''");
    const previousDocument = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await waitFor(
      `performance.timeOrigin !== ${previousDocument} && document.querySelector(${JSON.stringify(selector)})`,
    );
  }

  async function setSearch(value) {
    await evaluate(`(() => {
      const input = document.querySelector('.catalog-search input');
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, ${JSON.stringify(value)});
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
  }

  assert.equal(await evaluate("location.origin"), devOrigin);
  assert.equal(
    await evaluate("typeof window.__TAURI_INTERNALS__?.invoke"),
    "function",
  );

  if (process.env.QUERYFLOW_QA_EXPECT_UNAVAILABLE === "1") {
    await go("#/overview", ".overview-page");
    await waitFor("document.querySelector('.topbar .badge--unavailable')");
    await go("#/settings", ".settings-page");
    await waitFor(
      "document.querySelector('.settings-page [role=alert]') || document.querySelector('.settings-page fieldset[disabled]')",
    );
    await go("#/sources", ".source-grid");
    assert.equal(
      await evaluate("document.querySelectorAll('.source-tile').length"),
      6,
    );
    await go("#/system", ".system-page");
    await waitFor("document.querySelector('.system-page [role=alert]')");
    await screenshotsFor("backend-unavailable");
    assert.deepEqual(browser.exceptions, []);
    return;
  }

  const original = (await evaluate("document.documentElement.dataset.theme"))
    ? await evaluate(
        "[document.documentElement.dataset.theme, document.documentElement.lang]",
      )
    : null;
  let previousSettings = original;

  try {
    await t.test("first launch, welcome and persisted overview", async () => {
      await evaluate("location.hash = ''");
      await waitFor(
        "document.querySelector('.welcome-hero button, .overview-page')",
      );
      const firstLaunch = await evaluate(
        "Boolean(document.querySelector('.welcome-hero button'))",
      );
      if (process.env.QUERYFLOW_QA_FIRST_LAUNCH === "1")
        assert.equal(firstLaunch, true);
      previousSettings ??= await evaluate(
        "[document.documentElement.dataset.theme, document.documentElement.lang]",
      );
      if (firstLaunch) {
        if (process.env.QUERYFLOW_QA_SCREENSHOTS === "1") {
          await call("Emulation.setDeviceMetricsOverride", {
            width: 1024,
            height: 680,
            deviceScaleFactor: 1,
            mobile: false,
          });
          for (const theme of ["dark", "light"]) {
            await savePreferences(theme, "ru");
            await go("#/welcome", ".welcome-hero button");
            await screenshotsFor(`welcome-${theme}`);
          }
          await call("Emulation.clearDeviceMetricsOverride");
        }
        await click(".welcome-hero button");
        await waitFor(
          "location.hash === '#/overview' && document.querySelector('.overview-page')",
        );
      } else {
        await go("#/welcome", ".welcome-hero a[href='#/overview']");
        await click(".welcome-hero a[href='#/overview']");
        await waitFor("document.querySelector('.overview-page')");
      }
      await reloadAtHome(".overview-page");
      assert.equal(
        await evaluate(
          "document.querySelectorAll('.overview-facts dd').length",
        ),
        2,
      );
    });

    await t.test(
      "real diagnostics, keyboard focus and compact navigation",
      async () => {
        await go("#/overview", ".overview-page");
        assert.equal(
          await evaluate(
            "document.querySelectorAll('.nav-item--planned a').length",
          ),
          0,
        );
        await evaluate("document.querySelector('.skip-link').focus()");
        await press("Enter", 13);
        await waitFor("document.activeElement.id === 'main-content'");
        await click(".overview-health a");
        await waitFor(
          "document.querySelector('.system-page') && document.activeElement.tagName === 'H1'",
        );
        assert.equal(
          await evaluate("document.querySelectorAll('.facts dd').length"),
          3,
        );
        await click(".system-header button");
        await waitFor(
          "document.querySelector('.system-header button:not(:disabled)')",
        );
        await click(".trail .icon-button");
        await waitFor(
          "document.querySelector('.app-shell').dataset.compact === 'true'",
        );
        await click(".trail .icon-button");
        await waitFor(
          "document.querySelector('.app-shell').dataset.compact === 'false'",
        );
      },
    );

    await t.test(
      "source catalog filters and accessible integration details",
      async () => {
        await go("#/sources", ".source-grid");
        assert.equal(
          await evaluate("document.querySelectorAll('.source-tile').length"),
          6,
        );
        await click(".catalog-filter:nth-child(2)");
        await waitFor("document.querySelectorAll('.source-tile').length === 4");
        await setSearch("postgres");
        await waitFor("document.querySelectorAll('.source-tile').length === 1");
        await click(".source-tile");
        await waitFor(
          "document.querySelector('dialog[open] h2')?.textContent === 'PostgreSQL'",
        );
        await press("Escape", 27);
        await waitFor(
          "!document.querySelector('dialog[open]') && document.activeElement.matches('.source-tile')",
        );
        await setSearch("nevermatches");
        await waitFor("document.querySelector('.catalog-empty')");
        await click(".catalog-empty button");
        await waitFor("document.querySelectorAll('.source-tile').length === 6");
      },
    );

    await t.test(
      "Settings saves theme and locale and honors system motion",
      async () => {
        await savePreferences("light", "en");
        await reloadAtHome(".overview-page");
        await waitFor(
          "document.documentElement.dataset.theme === 'light' && document.documentElement.lang === 'en'",
        );
        assert.equal(
          await evaluate(
            "document.querySelector('.overview-page h1').textContent",
          ),
          "Overview",
        );
        await go("#/settings", ".settings-form");
        await click('.theme-option input[value="dark"]');
        await waitFor(
          "document.querySelector('.settings-footer button[type=button]')",
        );
        await click(".settings-footer button[type=button]");
        assert.equal(
          await evaluate(
            "document.querySelector('input[name=theme]:checked').value",
          ),
          "light",
        );
        await savePreferences("system", "ru");
        await call("Emulation.setEmulatedMedia", {
          features: [
            { name: "prefers-color-scheme", value: "dark" },
            { name: "prefers-reduced-motion", value: "reduce" },
          ],
        });
        await go("#/welcome", ".welcome-hero");
        await waitFor("document.documentElement.dataset.motion === 'static'");
        assert.equal(
          await evaluate(
            "getComputedStyle(document.querySelector('.optical-float')).animationName",
          ),
          "none",
        );
        assert.match(
          await evaluate(
            "getComputedStyle(document.querySelector('.optical-object')).backgroundImage",
          ),
          /optical-obsidian\.webp/,
        );
        await call("Emulation.setEmulatedMedia", { features: [] });
      },
    );

    await t.test("layout matrix and screenshots in both themes", async () => {
      const routes = [
        ["overview", ".overview-page"],
        ["sources", ".sources-page"],
        ["settings", ".settings-page"],
        ["welcome", ".welcome-hero"],
      ];
      for (const [width, height] of [
        [1024, 680],
        [1280, 720],
        [1366, 768],
        [1920, 1080],
        [2560, 1440],
      ]) {
        await call("Emulation.setDeviceMetricsOverride", {
          width,
          height,
          deviceScaleFactor: 1,
          mobile: false,
        });
        await waitFor(`innerWidth === ${width} && innerHeight === ${height}`);
        for (const [route, selector] of routes) {
          await go(`#/${route}`, selector);
          assert.ok(
            await evaluate(
              "document.documentElement.scrollWidth <= innerWidth && document.querySelector('main').scrollWidth <= document.querySelector('main').clientWidth",
            ),
            `${route} overflows at ${width} × ${height}`,
          );
        }
      }
      await call("Emulation.setDeviceMetricsOverride", {
        width: 1024,
        height: 680,
        deviceScaleFactor: 1,
        mobile: false,
      });
      for (const theme of ["dark", "light"]) {
        await savePreferences(theme, "ru");
        for (const [route, selector] of routes) {
          if (
            route === "welcome" &&
            process.env.QUERYFLOW_QA_FIRST_LAUNCH === "1"
          )
            continue;
          await go(`#/${route}`, selector);
          await evaluate("document.activeElement?.blur()");
          await screenshotsFor(`${route}-${theme}`);
        }
      }
    });
    assert.deepEqual(browser.exceptions, []);
  } finally {
    await call("Emulation.clearDeviceMetricsOverride");
    await call("Emulation.setEmulatedMedia", { features: [] });
    if (await evaluate("Boolean(document.querySelector('dialog[open]'))"))
      await press("Escape", 27);
    if (previousSettings) await savePreferences(...previousSettings);
    await go("#/overview", ".overview-page");
  }
});
