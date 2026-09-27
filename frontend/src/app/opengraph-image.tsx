import { ImageResponse } from "next/og";

import { SITE_URL } from "@/lib/brand";

/** The link preview shown when KIO is shared on Reddit, LinkedIn, X or Slack. */
export const alt = "KIO - the code reviewer that reads the whole story";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpengraphImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "72px 80px",
          background: "#0b0e19",
          color: "#f1f2f6",
          fontFamily: "sans-serif",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", fontSize: 56, fontWeight: 700, letterSpacing: -2 }}>
          KI
          <div
            style={{
              width: 44,
              height: 44,
              marginLeft: 4,
              borderRadius: 999,
              border: "9px solid #1fc7a0",
            }}
          />
        </div>
        <div style={{ display: "flex", flexDirection: "column" }}>
          <div style={{ fontSize: 72, fontWeight: 700, lineHeight: 1.05, letterSpacing: -2 }}>
            The code reviewer that
          </div>
          <div style={{ display: "flex", fontSize: 72, fontWeight: 700, lineHeight: 1.05, letterSpacing: -2 }}>
            reads the&nbsp;<span style={{ color: "#1fc7a0" }}>whole story.</span>
          </div>
          <div style={{ marginTop: 28, fontSize: 30, color: "#8b90a3", maxWidth: 940 }}>
            Context-aware PR review, fixes proven in a sandbox, and nothing changes without your approval.
          </div>
        </div>
        <div style={{ display: "flex", fontSize: 24, color: "#8b90a3", fontFamily: "monospace" }}>
          {new URL(SITE_URL).host}
        </div>
      </div>
    ),
    size,
  );
}
