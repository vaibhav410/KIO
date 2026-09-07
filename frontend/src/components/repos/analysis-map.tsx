"use client";

import { Download } from "lucide-react";
import { useCallback, useRef, useState } from "react";

import { MindMapView, ROLE_COLORS, type MindMapHandle } from "@/components/explore/mind-map";
import { Button } from "@/components/ui/button";
import type { MindMap, MindMapNode } from "@/lib/types";

export function AnalysisMap({ data, name }: { data: MindMap; name: string }) {
  const ref = useRef<MindMapHandle>(null);
  const [selected, setSelected] = useState<MindMapNode | null>(null);
  const onSelect = useCallback((n: MindMapNode | null) => setSelected(n), []);

  const download = (kind: "svg" | "png") => {
    const s = ref.current?.serialize();
    if (!s) return;
    const save = (blob: Blob, ext: string) => {
      const href = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = href;
      a.download = `kio-${name}-map.${ext}`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
    };
    if (kind === "svg") return save(new Blob([s.svg], { type: "image/svg+xml" }), "svg");
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = s.width * 2;
      canvas.height = s.height * 2;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.fillStyle = "#0b0e19";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      canvas.toBlob((b) => b && save(b, "png"), "image/png");
    };
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(s.svg)}`;
  };

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <p className="text-[13px] text-ink-muted">{data.nodes.length} nodes · zoom, pan, drag · click for details</p>
        <div className="flex gap-2">
          <Button variant="secondary" size="sm" onClick={() => ref.current?.resetView()}>Reset</Button>
          <Button variant="secondary" size="sm" onClick={() => download("svg")}><Download className="size-3.5" aria-hidden /> SVG</Button>
          <Button size="sm" onClick={() => download("png")}><Download className="size-3.5" aria-hidden /> PNG</Button>
        </div>
      </div>
      <div className="relative">
        <MindMapView ref={ref} data={data} onSelect={onSelect} height={480} />
        {selected ? (
          <div className="absolute right-3 top-3 rounded-card border border-line bg-card/95 p-3 font-mono text-[12px] backdrop-blur">
            <p className="text-ink">{selected.path || selected.label}</p>
            <p className="text-ink-muted">{selected.role} · {selected.files} files{selected.language ? ` · ${selected.language}` : ""}</p>
          </div>
        ) : null}
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-ink-muted">
        {Object.entries(ROLE_COLORS).filter(([k]) => k !== "root").map(([role, color]) => (
          <li key={role} className="inline-flex items-center gap-1.5"><span className="size-2 rounded-full" style={{ background: color }} /> {role}</li>
        ))}
      </ul>
    </div>
  );
}
