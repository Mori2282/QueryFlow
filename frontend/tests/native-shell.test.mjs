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
const studioScreenshots = new URL(
  "../../docs/screenshots/phase-2c/",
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

test("Spatial Edition screens in the QueryFlow WebView2", {
  timeout: 120_000,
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

  async function screenshotsFor(name, studio = false) {
    const enabled = studio
      ? process.env.QUERYFLOW_QA_STUDIO_SCREENSHOTS
      : process.env.QUERYFLOW_QA_SCREENSHOTS;
    if (enabled !== "1") return;
    const path = studio ? studioScreenshots : screenshots;
    await call("Input.dispatchMouseEvent", {
      type: "mouseMoved",
      x: 14,
      y: 14,
    });
    await evaluate("document.fonts.ready.then(() => true)");
    await delay(350);
    await mkdir(path, { recursive: true });
    const { data } = await call("Page.captureScreenshot", {
      format: "png",
      captureBeyondViewport: true,
    });
    await writeFile(new URL(`${name}.png`, path), Buffer.from(data, "base64"));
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

  async function setInput(selector, value) {
    await evaluate(`(() => {
      const input = document.querySelector(${JSON.stringify(selector)});
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, ${JSON.stringify(value)});
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
  }

  async function setSelect(selector, value) {
    await evaluate(`(() => {
      const field = document.querySelector(${JSON.stringify(selector)});
      field.value = ${JSON.stringify(value)};
      field.dispatchEvent(new Event('change', { bubbles: true }));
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
    await go("#/appearance", ".studio-page");
    await waitFor("document.querySelector('.studio-page [role=alert]')");
    assert.equal(
      await evaluate(
        "Boolean(document.querySelector('.studio-page button[type=submit]:not(:disabled)'))",
      ),
      false,
    );
    await screenshotsFor("backend-unavailable");
    assert.deepEqual(browser.exceptions, []);
    return;
  }

  if (process.env.QUERYFLOW_QA_STUDIO_RESTART === "1") {
    await go("#/appearance", ".studio-preview");
    assert.deepEqual(
      await evaluate(`[
        document.documentElement.dataset.theme,
        document.documentElement.style.getPropertyValue('--profile-accent'),
        document.documentElement.style.getPropertyValue('--radius-panel'),
        document.documentElement.style.getPropertyValue('--ambient-name'),
        document.documentElement.style.getPropertyValue('--page-motion')
      ]`),
      ["light", "#8c5edb", "23px", "optical-float", "0"],
    );
    assert.deepEqual(browser.exceptions, []);
    return;
  }

  if (process.env.QUERYFLOW_QA_STUDIO_WRITE_BLOCKED === "1") {
    await go("#/appearance", ".studio-preview");
    const confirmed = await evaluate(
      "document.documentElement.style.getPropertyValue('--profile-accent')",
    );
    assert.notEqual(confirmed, "#6499f7");
    await click('.studio-swatch[data-accent="#6499f7"]');
    await click(".studio-actions button[type=submit]");
    await waitFor("document.querySelector('.studio-actions [role=alert]')");
    assert.equal(
      await evaluate(
        "document.documentElement.style.getPropertyValue('--profile-accent')",
      ),
      confirmed,
    );
    assert.equal(
      await evaluate(
        "document.querySelector('.studio-preview').style.getPropertyValue('--profile-accent')",
      ),
      "#6499f7",
    );
    assert.ok(
      await evaluate(
        "document.querySelector('.studio-actions button[type=submit]:not(:disabled)') != null",
      ),
    );
    await click('[data-action="discard"]');
    assert.deepEqual(browser.exceptions, []);
    return;
  }

  const original = (await evaluate("document.documentElement.dataset.theme"))
    ? await evaluate(
        "[document.documentElement.dataset.theme, document.documentElement.lang]",
      )
    : null;
  let previousSettings = original;
  let previousAppearance;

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
      previousAppearance = await evaluate(
        "import('/src/api/desktop.ts').then(api => api.getSettings()).then(settings => settings.appearance)",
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
          await evaluate("document.querySelector('.integration-catalog').open"),
          false,
        );
        await evaluate(
          "document.querySelector('.integration-catalog summary').focus()",
        );
        await press("Enter", 13);
        await waitFor("document.querySelector('.integration-catalog').open");
        assert.equal(
          await evaluate("document.querySelectorAll('.source-tile').length"),
          6,
        );
        await click(".catalog-filter:nth-child(2)");
        await waitFor("document.querySelectorAll('.source-tile').length === 4");
        await setInput(".catalog-search input", "postgres");
        await waitFor("document.querySelectorAll('.source-tile').length === 1");
        await click(".source-tile");
        await waitFor(
          "document.querySelector('dialog[open] h2')?.textContent === 'PostgreSQL'",
        );
        await press("Escape", 27);
        await waitFor(
          "!document.querySelector('dialog[open]') && document.activeElement.matches('.source-tile')",
        );
        await setInput(".catalog-search input", "nevermatches");
        await waitFor("document.querySelector('.catalog-empty')");
        await click(".catalog-empty button");
        await waitFor("document.querySelectorAll('.source-tile').length === 6");
      },
    );

    if (
      process.env.QUERYFLOW_QA_DISCOVERY === "1" ||
      process.env.QUERYFLOW_QA_READ_STATUS === "1"
    ) {
      await t.test(
        "a manual SQL Server profile saves before any discovery",
        async () => {
          await go("#/sources", "[data-action=manual-source]:enabled");
          await evaluate(
            "document.querySelector('[data-action=manual-source]').focus()",
          );
          await press("Enter", 13);
          await waitFor("document.querySelector('.manual-connection[open]')");
          const name = `Synthetic source ${Date.now()}`;
          await setInput('[name="manual-name"]', name);
          await setInput(
            '[name="manual-host"]',
            "https://invalid.example/path",
          );
          await setInput('[name="manual-database"]', "sample");
          await setInput('[name="manual-username"]', "reader");
          await click(".manual-form [type=submit]");
          await waitFor("document.querySelector('.manual-form [role=alert]')");
          await setSelect('[name="manual-kind"]', "sql_server");
          await setInput('[name="manual-host"]', "db.example");
          await setInput('[name="manual-database"]', "sample");
          await setInput('[name="manual-instance"]', "TEST");
          await setSelect('[name="manual-auth"]', "integrated");
          await click(".manual-form [type=submit]");
          await waitFor(
            `!document.querySelector('.manual-connection[open]') && document.querySelector('.connection-profile-list')?.textContent.includes(${JSON.stringify(name)})`,
          );
          const value = await evaluate(`(async () => {
            for (let attempt = 0; attempt < 20; attempt++) {
              try {
                const profiles = await window.__TAURI_INTERNALS__.invoke('list_connection_profiles');
                return profiles.find(item => item.settings.name === ${JSON.stringify(name)});
              } catch (error) {
                if (error.code !== 'backend_busy') throw error;
                await new Promise(resolve => setTimeout(resolve, 50));
              }
            }
          })()`);
          assert.deepEqual(
            [
              value.settings.host,
              value.settings.instance,
              value.settings.port,
              value.settings.auth,
              value.state,
            ],
            ["db.example", "TEST", null, "integrated", "unverified"],
          );
          await waitFor(
            "document.querySelector('.read-check')?.textContent.includes('READ_ONLY')",
          );
          assert.equal(
            await evaluate(
              "Boolean(document.querySelector('[data-action=preview-read]'))",
            ),
            false,
          );
          await savePreferences("light", "en");
          await go("#/sources", ".read-check");
          await waitFor(
            "document.querySelector('.read-check')?.textContent.includes('DBA admission')",
          );
          await savePreferences("dark", "ru");
          await go("#/sources", ".read-check");
          await waitFor(
            "document.querySelector('.read-check')?.textContent.includes('допуск администратора')",
          );
          assert.equal(
            await evaluate(
              "Boolean(document.querySelector('.discovery-report'))",
            ),
            false,
          );
          await click("[data-action=manual-source]");
          await waitFor("document.querySelector('.manual-connection[open]')");
          await press("Escape", 27);
          await waitFor(
            "!document.querySelector('.manual-connection[open]') && document.activeElement.matches('[data-action=manual-source]')",
          );
        },
      );
    }
    if (process.env.QUERYFLOW_QA_DISCOVERY === "1") {
      await t.test(
        "PostgreSQL profile edits and session password stay local",
        async () => {
          await savePreferences("light", "en");
          await go("#/sources", "[data-action=manual-source]:enabled");
          await click("[data-action=manual-source]");
          await waitFor("document.querySelector('.manual-connection[open]')");
          await setInput('[name="manual-name"]', "Local warehouse");
          await setInput('[name="manual-host"]', "warehouse.example");
          await setInput('[name="manual-database"]', "inventory");
          await setInput('[name="manual-username"]', "reader");
          await evaluate(
            "document.querySelector('.connection-advanced summary').focus()",
          );
          await press("Enter", 13);
          await waitFor("document.querySelector('.connection-advanced').open");
          assert.equal(
            await evaluate(
              "document.querySelector('[name=manual-timeout]').value",
            ),
            "5",
          );
          await press("Enter", 13);
          await waitFor("!document.querySelector('.connection-advanced').open");
          await click(".manual-form [type=submit]");
          await waitFor(
            "document.querySelector('.connection-credentials input[type=password]')",
          );
          await click(".manual-connection [data-action=test-connection]");
          await waitFor(
            "document.querySelector('.manual-connection .connection-probe-status').textContent === 'Password required'",
          );
          await setSelect(".connection-credentials select", "session");
          await setInput(
            ".connection-credentials input[type=password]",
            "native-fixture-secret",
          );
          await click(".connection-credentials [type=submit]");
          await waitFor(
            "document.querySelector('.connection-credentials [role=status]')?.textContent === 'Available in this session'",
          );
          await waitFor(
            "document.querySelector('.manual-connection .connection-probe-status').textContent === 'Test is out of date'",
          );
          assert.equal(
            await evaluate(
              "document.querySelector('.connection-credentials input').value",
            ),
            "",
          );
          await click(".connection-credentials button.button--quiet");
          await waitFor(
            "document.querySelector('.connection-credentials [role=status]')?.textContent === 'No password saved'",
          );
          const updatedName = `Inventory warehouse ${Date.now()}`;
          await setInput('[name="manual-name"]', updatedName);
          await click(".manual-form [type=submit]");
          await waitFor(
            `document.querySelector('.connection-profile-list')?.textContent.includes(${JSON.stringify(updatedName)})`,
          );
          await press("Escape", 27);
          await waitFor("!document.querySelector('.manual-connection')");
          await click(
            `.connection-profile-list button[aria-label$="${updatedName}"]`,
          );
          await waitFor("document.querySelector('.manual-connection[open]')");
          await click(".manual-form button.button--quiet");
          await click("[data-action=confirm-profile-delete]");
          await waitFor(
            `!document.querySelector('.connection-profile-list')?.textContent.includes(${JSON.stringify(updatedName)})`,
          );
        },
      );

      await t.test(
        "local discovery needs consent and receives a real snapshot",
        async () => {
          await savePreferences("dark", "ru");
          await go("#/sources", ".discovery-panel");
          assert.equal(
            await evaluate(
              "document.querySelector('.discovery-panel [type=submit]').disabled",
            ),
            true,
          );
          assert.equal(
            await evaluate(
              "document.querySelector('.discovery-heading h2').textContent",
            ),
            "Локальное обнаружение",
          );
          await click(".discovery-panel [aria-controls]");
          await click('.discovery-method-options input[value="selective"]');
          await click('.discovery-method-options input[value="processes"]');
          await click('.discovery-panel input[name="discovery-consent"]');
          assert.equal(
            await evaluate(`new Promise((resolve) => {
              const submit = document.querySelector('.discovery-panel [type=submit]');
              const observer = new MutationObserver(() => {
                if (submit.getAttribute('aria-busy') === 'true') {
                  observer.disconnect();
                  clearTimeout(timeout);
                  resolve(submit.disabled && Boolean(submit.querySelector('.spinner')));
                }
              });
              const timeout = setTimeout(() => {
                observer.disconnect();
                resolve(false);
              }, 3000);
              observer.observe(submit, { attributes: true, attributeFilter: ['aria-busy'] });
              submit.click();
            })`),
            true,
          );
          await waitFor(
            "document.querySelector('.discovery-report[data-status=completed]')",
          );
          assert.match(
            await evaluate(
              "document.querySelector('.discovery-methods').textContent",
            ),
            /Процессы/,
          );
          assert.equal(
            await evaluate(
              "document.querySelectorAll('.discovery-methods li').length",
            ),
            1,
          );
          assert.equal(
            await evaluate(
              "document.querySelector('.discovery-panel [type=submit]').disabled",
            ),
            true,
          );
          await savePreferences("light", "en");
          await go("#/sources", ".discovery-report");
          assert.equal(
            await evaluate(
              "document.querySelector('.discovery-heading h2').textContent",
            ),
            "Local discovery",
          );
          assert.match(
            await evaluate(
              "document.querySelector('.discovery-summary').textContent",
            ),
            /Discovery completed/,
          );
        },
      );
    }

    await t.test(
      "Data Sources applies every accent and aligns its glass panels",
      async () => {
        const shades = [
          "#a58aff",
          "#6499f7",
          "#4ec59b",
          "#e9ab60",
          "#e789af",
          "#76c6e5",
          "#9da0ab",
          "#8c5edb",
        ];
        const primary = ".discovery-panel button[type=submit]";
        const accentValue =
          "document.documentElement.style.getPropertyValue('--profile-accent')";
        const panelGeometry = `[...document.querySelectorAll('.sources-tools > .card')].map((panel) => [panel.offsetHeight, panel.querySelector('.discovery-actions:last-child button').getBoundingClientRect().bottom])`;
        await call("Emulation.setDeviceMetricsOverride", {
          width: 1440,
          height: 900,
          deviceScaleFactor: 1,
          mobile: false,
        });
        for (const theme of ["dark", "light"]) {
          await savePreferences(theme, "ru");
          const fills = new Set();
          for (const shade of shades) {
            await go("#/appearance", ".studio-preview");
            const swatch = `.studio-swatch[data-accent="${shade}"]`;
            if (shade === "#8c5edb") {
              await setInput(".studio-custom input[type=text]", shade);
            } else {
              await click(swatch);
            }
            if (await evaluate(`${accentValue} !== "${shade}"`)) {
              await click(".studio-actions button[type=submit]");
            }
            await waitFor(`${accentValue} === "${shade}"`);
            await go("#/sources", primary);
            await waitFor("document.querySelector('.topbar .badge--ready')");
            assert.equal(
              await evaluate(`document.querySelector('${primary}').disabled`),
              true,
            );
            await click(".discovery-consent input");
            await waitFor(`document.querySelector('${primary}:enabled')`);
            await delay(240);
            const [color, checkbox, fill] = await evaluate(`[
            getComputedStyle(document.querySelector('${primary} svg')).color,
            getComputedStyle(document.querySelector('.discovery-consent input')).accentColor,
            getComputedStyle(document.querySelector('${primary}')).backgroundColor
          ]`);
            assert.equal(color, checkbox);
            fills.add(fill);
          }
          assert.equal(fills.size, shades.length);

          assert.deepEqual(...(await evaluate(panelGeometry)));
          await click(".discovery-panel [aria-controls]");
          await waitFor(
            "!document.querySelector('.discovery-method-options').hidden",
          );
          assert.deepEqual(...(await evaluate(panelGeometry)));
          assert.equal(
            await evaluate(
              `getComputedStyle(document.querySelector('.discovery-options label:has(input:checked)')).color === getComputedStyle(document.querySelector('${primary} svg')).color`,
            ),
            true,
          );
          await click(".integration-catalog summary");
          assert.equal(
            await evaluate(
              `getComputedStyle(document.querySelector('.catalog-filter[aria-pressed=true]')).color === getComputedStyle(document.querySelector('${primary} svg')).color`,
            ),
            true,
          );
          await evaluate(
            "document.querySelector('.discovery-panel [aria-controls]').focus()",
          );
          await press("Tab", 9);
          assert.equal(
            await evaluate(
              `document.activeElement.matches('${primary}:focus-visible')`,
            ),
            true,
          );
          const center = await evaluate(`(() => {
          const rect = document.querySelector('${primary}').getBoundingClientRect();
          return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
        })()`);
          const fill = () =>
            evaluate(
              `getComputedStyle(document.querySelector('${primary}')).backgroundColor`,
            );
          const normal = await fill();
          await call("Input.dispatchMouseEvent", {
            type: "mouseMoved",
            ...center,
          });
          await waitFor(
            `getComputedStyle(document.querySelector('${primary}')).backgroundColor !== ${JSON.stringify(normal)}`,
          );
          await delay(250);
          const hover = await fill();
          await call("Input.dispatchMouseEvent", {
            type: "mousePressed",
            ...center,
            button: "left",
            clickCount: 1,
          });
          await waitFor(
            `getComputedStyle(document.querySelector('${primary}')).backgroundColor !== ${JSON.stringify(hover)}`,
          );
          await call("Input.dispatchMouseEvent", {
            type: "mouseReleased",
            x: 2,
            y: 2,
            button: "left",
            clickCount: 1,
          });
          await click(".discovery-consent input");
          assert.equal(
            await evaluate(`document.querySelector('${primary}').disabled`),
            true,
          );
        }

        await savePreferences("system", "en");
        await go("#/sources", primary);
        const surfaces = new Set();
        for (const value of ["light", "dark"]) {
          await call("Emulation.setEmulatedMedia", {
            features: [
              { name: "prefers-color-scheme", value },
              { name: "prefers-reduced-motion", value: "reduce" },
            ],
          });
          assert.equal(
            await evaluate(
              `matchMedia('(prefers-color-scheme: ${value})').matches`,
            ),
            true,
          );
          surfaces.add(
            await evaluate(
              "getComputedStyle(document.querySelector('.discovery-files')).backgroundImage",
            ),
          );
        }
        assert.equal(surfaces.size, 2);
        await call("Emulation.setEmulatedMedia", { features: [] });
        await call("Emulation.clearDeviceMetricsOverride");
        await go("#/appearance", ".studio-preview");
        await click('.studio-swatch[data-accent="#a58aff"]');
        await click(".studio-actions button[type=submit]");
        await waitFor(`${accentValue} === "#a58aff"`);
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
        ["appearance", ".studio-page"],
        ["welcome", ".welcome-hero"],
      ];
      for (const theme of ["dark", "light"]) {
        await savePreferences(theme, "ru");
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
            if (route === "sources") {
              const columns = await evaluate(
                "getComputedStyle(document.querySelector('.sources-tools')).gridTemplateColumns.split(' ').length",
              );
              assert.equal(columns, width === 1024 ? 1 : 2);
            }
          }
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
            route === "appearance" ||
            (route === "welcome" &&
              process.env.QUERYFLOW_QA_FIRST_LAUNCH === "1")
          )
            continue;
          await go(`#/${route}`, selector);
          await evaluate("document.activeElement?.blur()");
          await screenshotsFor(`${route}-${theme}`);
        }
      }
    });

    await t.test(
      "Appearance Studio isolates, validates and persists a live profile",
      async () => {
        const studio = ".studio-preview";
        const submit = ".studio-actions button[type=submit]";
        const accent = ".studio-custom input[type=text]";
        await savePreferences("dark", "ru");
        await click(".settings-studio-link");
        await waitFor(
          "location.hash === '#/appearance' && document.querySelector('.studio-preview')",
        );
        if (
          await evaluate(
            "document.documentElement.style.getPropertyValue('--profile-accent') !== '#a58aff' || document.documentElement.style.getPropertyValue('--page-motion') !== '1'",
          )
        ) {
          await click('[data-action="defaults"]');
          await click(submit);
          await waitFor(
            "document.documentElement.dataset.theme === 'system' && document.querySelector('.studio-actions button[type=submit]:disabled')",
          );
          await savePreferences("dark", "ru");
          await go("#/appearance", studio);
        }
        const before = await evaluate(
          "document.documentElement.style.getPropertyValue('--profile-accent')",
        );
        await call("Emulation.setDeviceMetricsOverride", {
          width: 1366,
          height: 768,
          deviceScaleFactor: 1,
          mobile: false,
        });
        await evaluate(
          "document.querySelector('.studio-tabs [data-panel=color]').focus()",
        );
        await press("Tab", 9);
        await waitFor(
          "document.activeElement.matches('.studio-tabs [data-panel=materials]')",
        );
        await click('.studio-swatch[data-accent="#6499f7"]');
        await waitFor(
          "document.querySelector('.studio-preview').style.getPropertyValue('--profile-accent') === '#6499f7'",
        );
        assert.equal(
          await evaluate(
            "document.documentElement.style.getPropertyValue('--profile-accent')",
          ),
          before,
        );
        await click(".studio-sample:last-child");
        await waitFor(
          "document.querySelector('.studio-scene h3').textContent === 'Диагностика'",
        );
        await evaluate("document.activeElement?.blur()");
        assert.ok(
          await evaluate(
            "document.querySelector('.studio-preview-note').getBoundingClientRect().bottom <= document.querySelector('main').getBoundingClientRect().bottom",
          ),
        );
        await screenshotsFor("obsidian-color", true);
        await setInput(accent, "#no");
        await waitFor(
          "document.querySelector('#studio-hex-error') && document.querySelector('.studio-actions button[type=submit]:disabled')",
        );
        await click('[data-action="discard"]');
        assert.equal(
          await evaluate(`document.querySelector('${accent}').value`),
          before,
        );
        await click('input[name="studio-theme"][value="light"]');
        await setInput(accent, "#8C5EDB");
        await waitFor(
          "document.querySelector('.studio-preview').style.getPropertyValue('--profile-accent') === '#8c5edb'",
        );
        assert.equal(
          await evaluate(
            "getComputedStyle(document.querySelector('.studio-preview')).colorScheme",
          ),
          "light",
        );
        assert.equal(
          await evaluate("document.documentElement.dataset.theme"),
          "dark",
        );
        await click('.studio-tabs [data-panel="materials"]');
        const radius = ".studio-range:last-child input";
        await setInput(radius, "23");
        await setInput(".studio-range:nth-child(2) input", "0");
        await waitFor(
          "document.querySelector('.studio-preview').style.getPropertyValue('--radius-panel') === '23px'",
        );
        assert.equal(
          await evaluate(
            "document.querySelector('.studio-preview').style.getPropertyValue('--glass-blur')",
          ),
          "0px",
        );
        await setInput(".studio-range:nth-child(2) input", "71");
        await setSelect(".studio-panel select", "compact");
        await evaluate("document.activeElement?.blur()");
        await screenshotsFor("moonstone-materials", true);
        await click('.studio-tabs [data-panel="motion"]');
        await setSelect(".studio-panel select", "static");
        assert.equal(
          await evaluate(
            "getComputedStyle(document.querySelector('.studio-preview .optical-float')).animationName",
          ),
          "none",
        );
        await setSelect(".studio-panel select", "cinematic");
        await setInput('.studio-effects input[type="range"]', "119");
        await click(".studio-toggle:last-child input");
        await waitFor(
          "document.querySelector('.studio-preview').style.getPropertyValue('--page-motion') === '0'",
        );
        assert.equal(
          await evaluate(
            "getComputedStyle(document.querySelector('.studio-preview .optical-float')).animationName",
          ),
          "optical-float",
        );
        await call("Emulation.setEmulatedMedia", {
          features: [{ name: "prefers-reduced-motion", value: "reduce" }],
        });
        await waitFor(
          "getComputedStyle(document.querySelector('.studio-preview .optical-float')).animationName === 'none'",
        );
        await call("Emulation.setEmulatedMedia", { features: [] });
        await click(submit);
        await waitFor(
          "document.documentElement.dataset.theme === 'light' && document.documentElement.style.getPropertyValue('--radius-panel') === '23px' && document.querySelector('.studio-actions button[type=submit]:disabled')",
        );
        await reloadAtHome(".overview-page");
        assert.equal(
          await evaluate(
            "document.documentElement.style.getPropertyValue('--profile-accent')",
          ),
          "#8c5edb",
        );
        await go("#/sources", ".sources-results");
        assert.deepEqual(
          await evaluate(`[
          getComputedStyle(document.querySelector('.discovery-panel')).borderTopLeftRadius,
          getComputedStyle(document.querySelector('.sources-results')).colorScheme,
          document.documentElement.style.getPropertyValue('--profile-accent')
        ]`),
          ["23px", "light", "#8c5edb"],
        );
        await call("Emulation.setEmulatedMedia", {
          features: [{ name: "prefers-reduced-motion", value: "reduce" }],
        });
        assert.ok(
          await evaluate(
            "matchMedia('(prefers-reduced-motion: reduce)').matches",
          ),
        );
        await call("Emulation.setEmulatedMedia", { features: [] });
        await go("#/appearance", studio);
        await click('.studio-tabs [data-panel="motion"]');
        assert.equal(
          await evaluate(
            "document.querySelector('.studio-panel select').value",
          ),
          "cinematic",
        );
        assert.equal(
          await evaluate(
            "document.querySelector('.studio-effects input[type=range]').value",
          ),
          "119",
        );
        await evaluate("document.activeElement?.blur()");
        await screenshotsFor("moonstone-motion", true);
        await click('[data-action="defaults"]');
        assert.equal(
          await evaluate(
            "document.querySelector('.studio-preview').dataset.theme",
          ),
          "system",
        );
        assert.equal(
          await evaluate(
            "document.querySelector('.studio-preview').style.getPropertyValue('--profile-accent')",
          ),
          "#a58aff",
        );
        assert.equal(
          await evaluate(
            "document.documentElement.style.getPropertyValue('--profile-accent')",
          ),
          "#8c5edb",
        );
        if (process.env.QUERYFLOW_QA_STUDIO_PERSIST !== "1") {
          await click(submit);
          await waitFor(
            "document.documentElement.style.getPropertyValue('--profile-accent') === '#a58aff'",
          );
        }
      },
    );
    if (process.env.QUERYFLOW_QA_SCHEMA === "1") {
      await t.test(
        "schema explorer reads and scopes an isolated SQLite source",
        async () => {
          const fixture =
            await evaluate(`window.__TAURI_INTERNALS__.invoke('list_connection_profiles')
          .then(items => items.find(item => item.settings.name === 'Warehouse schema fixture')?.id)`);
          assert.ok(
            fixture,
            "Seed the synthetic schema profile before running this check",
          );
          await evaluate(`(async () => {
            const id = ${JSON.stringify(fixture)};
            const invoke = (name, value) => window.__TAURI_INTERNALS__.invoke(name, value);
            const state = await invoke('get_schema_catalog', {id});
            if (state?.snapshot?.selection.length) {
              const {version, scope_revision} = state.snapshot;
              await invoke('update_schema_scope', {id, value: {version, scope_revision, selection: []}});
            }
            return true;
          })()`);
          const select = ".schema-header select";
          const controls = ".schema-controls";
          const relation = ".schema-object-detail h2";
          const load = '[data-action="load-schema"]';
          const search = ".schema-objects input[type=search]";
          await savePreferences("dark", "ru");
          await go("#/schema", select);
          assert.equal(
            await evaluate(
              "document.querySelector('.active-routes a[aria-current=page]').getAttribute('href')",
            ),
            "#/schema",
          );
          await waitFor(`(() => {
            const routes = document.querySelector('.active-routes');
            const active = routes.querySelector('a[aria-current=page]');
            const distance = active.getBoundingClientRect().top - routes.getBoundingClientRect().top;
            const marker = new DOMMatrix(getComputedStyle(routes, '::before').transform).m42;
            return Math.abs(distance - marker) < 1;
          })()`);
          await setSelect(select, fixture);
          await waitFor(`document.querySelector('${load}:enabled')`);
          await evaluate(`document.querySelector('${load}').focus()`);
          await press("Enter", 13);
          await waitFor(
            "document.querySelectorAll('.schema-object').length === 3",
          );
          await setInput(search, "total_cents");
          await waitFor(
            `document.querySelectorAll('.schema-object').length === 1 && document.querySelector('${relation}')?.textContent === 'orders'`,
          );
          assert.ok(
            await evaluate(
              "document.querySelector('.schema-columns tr[data-match=true] th').textContent === 'total_cents'",
            ),
          );
          await click(".schema-disclosure .button");
          await waitFor(
            `document.querySelector('${relation}')?.textContent === 'customers'`,
          );
          await setInput(search, "orders");
          await waitFor(
            `document.querySelector('${relation}')?.textContent === 'orders'`,
          );
          await click(".schema-columns tbody input");
          await click(".schema-scope .button");
          await waitFor(
            `document.querySelector('${controls} [role=status]')?.textContent.includes('Область сохранена')`,
          );
          const stored =
            await evaluate(`window.__TAURI_INTERNALS__.invoke('get_schema_catalog', {id: ${JSON.stringify(fixture)}})
          .then(state => state.snapshot.selection)`);
          assert.deepEqual(stored, [{ relation: "orders", columns: ["id"] }]);

          for (const [theme, locale] of [
            ["dark", "ru"],
            ["light", "en"],
          ]) {
            await savePreferences(theme, locale);
            await go("#/schema", select);
            await setSelect(select, fixture);
            await waitFor(
              "document.querySelectorAll('.schema-object').length === 3",
            );
            await click(".schema-object-list li:nth-child(2) button");
            await waitFor(
              `document.querySelector('${relation}')?.textContent === 'orders'`,
            );
            for (const [width, height] of [
              [1024, 680],
              [2560, 1440],
            ]) {
              await call("Emulation.setDeviceMetricsOverride", {
                width,
                height,
                deviceScaleFactor: 1,
                mobile: false,
              });
              assert.ok(
                await evaluate(
                  "document.querySelector('.main').scrollWidth <= document.querySelector('.main').clientWidth + 1",
                ),
              );
            }
            if (process.env.QUERYFLOW_QA_SCHEMA_SCREENSHOTS === "1") {
              await call("Emulation.setDeviceMetricsOverride", {
                width: 1360,
                height: 900,
                deviceScaleFactor: 1,
                mobile: false,
              });
              await evaluate(
                "document.activeElement.blur(); document.querySelector('.main').scrollTop = 0; document.fonts.ready.then(() => true)",
              );
              await delay(350);
              const directory = new URL(
                "../../docs/screenshots/phase-3/",
                import.meta.url,
              );
              await mkdir(directory, { recursive: true });
              const { data } = await call("Page.captureScreenshot", {
                format: "png",
              });
              await writeFile(
                new URL(`schema-${theme}.png`, directory),
                Buffer.from(data, "base64"),
              );
            }
          }
          await call("Emulation.clearDeviceMetricsOverride");
        },
      );
    }
    assert.deepEqual(browser.exceptions, []);
  } finally {
    await call("Emulation.clearDeviceMetricsOverride");
    await call("Emulation.setEmulatedMedia", { features: [] });
    if (await evaluate("Boolean(document.querySelector('dialog[open]'))"))
      await press("Escape", 27);
    if (previousSettings && process.env.QUERYFLOW_QA_STUDIO_PERSIST !== "1") {
      await savePreferences(...previousSettings);
      if (previousAppearance) {
        await evaluate(
          `import('/src/api/desktop.ts').then(api => api.updateSettings({ appearance: ${JSON.stringify(previousAppearance)} }))`,
        );
        await reloadAtHome(".overview-page");
      }
    }
    await go("#/overview", ".overview-page");
  }
});
