"use client";

import * as d3 from "d3";
import { useEffect, useImperativeHandle, useRef, forwardRef } from "react";

import type { MindMap, MindMapNode } from "@/lib/types";

export const ROLE_COLORS: Record<string, string> = {
  root: "#1fc7a0",
  frontend: "#5ec8ff",
  backend: "#9b8cff",
  tests: "#ffc53d",
  docs: "#b5b2b9",
  infra: "#ff8a5c",
  config: "#7f8797",
  source: "#4fd1a5",
};

type SimNode = MindMapNode & d3.SimulationNodeDatum;
type SimLink = d3.SimulationLinkDatum<SimNode> & { source: SimNode | string; target: SimNode | string };

export interface MindMapHandle {
  /** Current SVG markup, self-contained (inline styles) for PNG/SVG export. */
  serialize: () => { svg: string; width: number; height: number };
  resetView: () => void;
}

interface Props {
  data: MindMap;
  onSelect?: (node: MindMapNode | null) => void;
  height?: number;
}

/**
 * D3 force-directed repository map (FR-F2): zoom / pan / click. Node size = file count,
 * colour = role. Simulation stops itself; nothing animates after layout settles.
 */
export const MindMapView = forwardRef<MindMapHandle, Props>(function MindMapView({ data, onSelect, height = 560 }, ref) {
  const svgRef = useRef<SVGSVGElement>(null);
  const zoomRef = useRef<d3.ZoomBehavior<SVGSVGElement, unknown> | null>(null);

  useImperativeHandle(ref, () => ({
    serialize: () => {
      const svg = svgRef.current;
      if (!svg) return { svg: "", width: 0, height: 0 };
      const clone = svg.cloneNode(true) as SVGSVGElement;
      const rect = svg.getBoundingClientRect();
      clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      clone.setAttribute("width", String(Math.round(rect.width)));
      clone.setAttribute("height", String(Math.round(rect.height)));
      clone.style.background = "#0b0e19";
      return { svg: new XMLSerializer().serializeToString(clone), width: rect.width, height: rect.height };
    },
    resetView: () => {
      const svg = svgRef.current;
      if (svg && zoomRef.current) d3.select(svg).transition().duration(400).call(zoomRef.current.transform, d3.zoomIdentity);
    },
  }));

  useEffect(() => {
    const svgEl = svgRef.current;
    if (!svgEl) return;
    const width = svgEl.clientWidth || 900;
    const svg = d3.select(svgEl);
    svg.selectAll("*").remove();

    const nodes: SimNode[] = data.nodes.map((n) => ({ ...n }));
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const links: SimLink[] = data.edges
      .filter((e) => byId.has(e.source) && byId.has(e.target))
      .map((e) => ({ source: e.source, target: e.target }));

    const radius = (n: MindMapNode) => (n.type === "root" ? 26 : n.type === "file" ? 6 : Math.max(8, Math.min(22, 6 + Math.sqrt(n.files) * 1.6)));

    const g = svg.append("g");
    const link = g
      .append("g")
      .attr("stroke", "#2a2f45")
      .attr("stroke-width", 1.2)
      .selectAll("line")
      .data(links)
      .join("line");

    const node = g
      .append("g")
      .selectAll<SVGGElement, SimNode>("g")
      .data(nodes)
      .join("g")
      .style("cursor", "pointer")
      .on("click", (_event, d) => onSelect?.(d));

    node
      .append("circle")
      .attr("r", (d) => radius(d))
      .attr("fill", (d) => ROLE_COLORS[d.role] ?? ROLE_COLORS.source ?? "#4fd1a5")
      .attr("fill-opacity", (d) => (d.type === "root" ? 1 : 0.85))
      .attr("stroke", "#0b0e19")
      .attr("stroke-width", 1.5);

    node
      .append("text")
      .text((d) => d.label)
      .attr("x", (d) => radius(d) + 4)
      .attr("y", 4)
      .attr("font-size", (d) => (d.type === "root" ? 13 : d.depth === 1 ? 11 : 10))
      .attr("font-family", "JetBrains Mono, ui-monospace, monospace")
      .attr("fill", (d) => (d.depth >= 2 ? "#8b90a3" : "#f1f2f6"))
      .attr("paint-order", "stroke")
      .attr("stroke", "#0b0e19")
      .attr("stroke-width", 3);

    node.append("title").text((d) => `${d.path || d.label} · ${d.files} files${d.language ? ` · ${d.language}` : ""}`);

    const simulation = d3
      .forceSimulation(nodes)
      .force("link", d3.forceLink<SimNode, SimLink>(links).id((d) => d.id).distance((l) => ((l.target as SimNode).depth === 1 ? 110 : 55)).strength(0.9))
      .force("charge", d3.forceManyBody().strength((d) => ((d as SimNode).type === "root" ? -900 : -180)))
      .force("collide", d3.forceCollide<SimNode>().radius((d) => radius(d) + 14))
      .force("center", d3.forceCenter(width / 2, height / 2))
      .alphaDecay(0.05);

    simulation.on("tick", () => {
      link
        .attr("x1", (d) => (d.source as SimNode).x ?? 0)
        .attr("y1", (d) => (d.source as SimNode).y ?? 0)
        .attr("x2", (d) => (d.target as SimNode).x ?? 0)
        .attr("y2", (d) => (d.target as SimNode).y ?? 0);
      node.attr("transform", (d) => `translate(${d.x ?? 0},${d.y ?? 0})`);
    });

    const drag = d3
      .drag<SVGGElement, SimNode>()
      .on("start", (event, d) => {
        if (!event.active) simulation.alphaTarget(0.3).restart();
        d.fx = d.x;
        d.fy = d.y;
      })
      .on("drag", (event, d) => {
        d.fx = event.x;
        d.fy = event.y;
      })
      .on("end", (event, d) => {
        if (!event.active) simulation.alphaTarget(0);
        d.fx = null;
        d.fy = null;
      });
    node.call(drag);

    const zoom = d3
      .zoom<SVGSVGElement, unknown>()
      .scaleExtent([0.3, 4])
      .on("zoom", (event) => g.attr("transform", event.transform));
    svg.call(zoom);
    zoomRef.current = zoom;

    return () => {
      simulation.stop();
    };
  }, [data, height, onSelect]);

  return (
    <svg
      ref={svgRef}
      role="img"
      aria-label="Repository mind map"
      className="w-full rounded-xl border border-border bg-background"
      style={{ height }}
    />
  );
});
