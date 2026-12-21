import assert from "node:assert/strict";
import { after, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const server = await createServer({
  appType: "custom",
  cacheDir: "node_modules/.vite-discovery-results",
  server: { middlewareMode: true, ws: false },
});
after(() => server.close());
const { DiscoveryResults } = await server.ssrLoadModule(
  "/src/app/DiscoveryResults.tsx",
);

function render(props) {
  return renderToStaticMarkup(
    createElement(DiscoveryResults, {
      locale: "en",
      ready: true,
      starting: false,
      files: [],
      onSelect() {},
      ...props,
    }),
  );
}

const report = {
  id: "synthetic-job",
  status: "completed",
  started_at: "2026-01-01T00:00:00Z",
  elapsed_ms: 75,
  found: 0,
  sources: [],
  methods: [
    { method: "files", status: "completed", elapsed_ms: 75, observations: 0 },
  ],
  duplicates: 0,
  evidence_count: 0,
  unavailable_methods: 0,
  failed_methods: 0,
  limited: false,
};

test("Discovery distinguishes initial, running, empty and unavailable states", () => {
  assert.match(render({}), /Discovered sources will appear here/);
  assert.match(render({ starting: true }), /Sources appear as they are found/);
  assert.match(
    render({ report: { ...report, status: "running" } }),
    /class="spinner"/,
  );
  assert.match(render({ report }), /No supporting evidence was found/);
  assert.match(
    render({ ready: false }),
    /requires the QueryFlow local service/,
  );
});

test("partial and cancelled results retain real rows and distinguish file recognition", () => {
  const file = {
    id: "synthetic-file",
    source_type: "csv",
    object_kind: "file",
    product_name: "CSV",
    status: "unsupported",
    confidence: "medium",
    methods: ["files"],
    metadata: { file_name: "sample.csv", format_verified: true },
  };
  for (const [status, message] of [
    ["partial", /Discovery completed with issues/],
    ["cancelled", /Discovery cancelled/],
  ]) {
    const markup = render({
      report: { ...report, status, found: 1, sources: [file] },
    });
    assert.match(markup, message);
    assert.match(markup, /sample\.csv/);
    assert.match(markup, /File format recognized/);
    assert.match(markup, /Connection planned/);
    assert.match(markup, /Add to selection/);
    assert.doesNotMatch(markup, /Connected/);
  }
});

test("a failed job and a transient request error have distinct feedback", () => {
  assert.match(
    render({ report: { ...report, status: "failed" } }),
    /Review method statuses and try again/,
  );
  const markup = render({ issue: "backend_timeout", onRecover() {} });
  assert.match(markup, /role="alert"/);
  assert.match(markup, /Refresh status/);
});

test("only supported and recognized discovery results can seed profiles", () => {
  const file = {
    id: "fixture",
    source_type: "sqlite",
    object_kind: "file",
    product_name: "SQLite",
    status: "detected",
    confidence: "medium",
    methods: ["files"],
    metadata: { file_name: "sample.sqlite", format_verified: true },
  };
  const renderFile = (verified) =>
    render({
      report: {
        ...report,
        found: 1,
        sources: [
          {
            ...file,
            metadata: { ...file.metadata, format_verified: verified },
          },
        ],
      },
      onProfile() {},
    });
  assert.match(renderFile(true), /Create profile/);
  assert.doesNotMatch(renderFile(false), /Create profile/);
});
