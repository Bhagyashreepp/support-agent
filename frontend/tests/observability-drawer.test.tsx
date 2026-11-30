import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ObservabilityDrawer } from "../components/observability/drawer";

describe("ObservabilityDrawer", () => {
  it("provides an accessible collapsed control and keyboard shortcut", () => {
    const html = renderToStaticMarkup(<ObservabilityDrawer events={[]} credentials={null} />);
    expect(html).toContain('aria-label="Observability drawer"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain('aria-keyshortcuts="Control+Shift+O Meta+Shift+O"');
    expect(html).toContain("Observe");
  });
});
