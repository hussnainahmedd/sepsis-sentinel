/**
 * Architecture diagram render verification.
 * Ensures the premium diagram contains all required sections,
 * status badges, and honest labeling.
 */
import { describe, it, expect } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ArchitectureDiagram } from "./components/ArchitectureDiagram";

describe("architecture diagram render", () => {
  it("renders all four pipeline sections with plain-language headings", () => {
    const html = renderToStaticMarkup(<ArchitectureDiagram />);
    expect(html).toContain("Patient Data");
    expect(html).toContain("Data Processing");
    expect(html).toContain("Risk Assessment");
    expect(html).toContain("Alerts &amp; Care Team");
  });

  it("keeps the two risk models visually separate", () => {
    const html = renderToStaticMarkup(<ArchitectureDiagram />);
    expect(html).toContain("DEMO-RISK-v1");
    expect(html).toContain("SEPSIS-SENTINEL-V1");
    expect(html).toContain("Independent — not combined");
    // Must not imply combined scoring
    expect(html.toLowerCase()).not.toContain("combined risk");
  });

  it("marks planned integrations as not connected", () => {
    const html = renderToStaticMarkup(<ArchitectureDiagram />);
    expect(html).toContain("PLANNED — NOT CONNECTED");
  });

  it("shows infrastructure strip with correct component placement", () => {
    const html = renderToStaticMarkup(<ArchitectureDiagram />);
    expect(html).toContain("Technical Infrastructure");
    expect(html).toContain("Vercel");
    expect(html).toContain("Render");
    expect(html).toContain("Supabase");
    // XGBoost as backend component, not downstream service
    expect(html).toContain("scoring inside the backend");
  });

  it("includes the research prototype disclaimer", () => {
    const html = renderToStaticMarkup(<ArchitectureDiagram />);
    expect(html).toContain("Research prototype");
    expect(html).toContain("not for clinical use");
  });
});
