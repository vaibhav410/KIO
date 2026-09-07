"use client";

import { useEffect, useRef } from "react";

type Vec3 = [number, number, number];

export function AsciiCube({ className = "" }: { className?: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let animationId = 0;
    let angle = 0;

    const chars = "@#%&*+=-:. ";
    const size = 80;

    const vertices: Vec3[] = [
      [-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
      [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1],
    ];
    const edges: [number, number][] = [
      [0, 1], [1, 2], [2, 3], [3, 0],
      [4, 5], [5, 6], [6, 7], [7, 4],
      [0, 4], [1, 5], [2, 6], [3, 7],
    ];

    const rotateX = ([x, y, z]: Vec3, a: number): Vec3 => [x, y * Math.cos(a) - z * Math.sin(a), y * Math.sin(a) + z * Math.cos(a)];
    const rotateY = ([x, y, z]: Vec3, a: number): Vec3 => [x * Math.cos(a) + z * Math.sin(a), y, -x * Math.sin(a) + z * Math.cos(a)];
    const rotateZ = ([x, y, z]: Vec3, a: number): Vec3 => [x * Math.cos(a) - y * Math.sin(a), x * Math.sin(a) + y * Math.cos(a), z];
    const project = ([x, y, z]: Vec3): Vec3 => {
      const scale = 2 / (4 + z);
      return [x * scale, y * scale, z];
    };

    const animate = () => {
      ctx.fillStyle = "rgba(8, 12, 20, 0.15)";
      ctx.fillRect(0, 0, canvas.width, canvas.height);

      const buffer: string[][] = Array.from({ length: size }, () => Array<string>(size).fill(" "));
      const zBuffer: number[][] = Array.from({ length: size }, () => Array<number>(size).fill(-Infinity));

      const rotated = vertices.map((v) => project(rotateZ(rotateY(rotateX(v, angle * 0.7), angle), angle * 0.5)));

      for (const [start, end] of edges) {
        const a = rotated[start];
        const b = rotated[end];
        if (!a || !b) continue;
        const steps = 40;
        for (let i = 0; i <= steps; i++) {
          const t = i / steps;
          const x = a[0] + (b[0] - a[0]) * t;
          const y = a[1] + (b[1] - a[1]) * t;
          const z = a[2] + (b[2] - a[2]) * t;
          const px = Math.floor((x + 1) * (size / 2.5) + size / 5);
          const py = Math.floor((y + 1) * (size / 2.5) + size / 5);
          const zRow = zBuffer[py];
          const bRow = buffer[py];
          if (px >= 0 && px < size && zRow && bRow && z > (zRow[px] ?? -Infinity)) {
            zRow[px] = z;
            const charIndex = Math.floor(((z + 1) * (chars.length - 1)) / 2);
            bRow[px] = chars[Math.max(0, Math.min(chars.length - 1, charIndex))] ?? " ";
          }
        }
      }

      ctx.font = "10px JetBrains Mono, monospace";
      buffer.forEach((row, y) => {
        row.forEach((char, x) => {
          if (char !== " ") {
            const z = zBuffer[y]?.[x] ?? 0;
            const alpha = ((z + 1) / 2) * 0.8 + 0.2;
            ctx.fillStyle = `oklch(0.7 0.18 170 / ${alpha})`;
            ctx.fillText(char, x * 6, y * 8 + 8);
          }
        });
      });

      angle += 0.015;
      animationId = requestAnimationFrame(animate);
    };

    canvas.width = size * 6;
    canvas.height = size * 8;
    animate();
    return () => cancelAnimationFrame(animationId);
  }, []);

  return <canvas ref={canvasRef} className={className} style={{ imageRendering: "pixelated" }} aria-hidden />;
}
