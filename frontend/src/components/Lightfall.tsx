import { useEffect, useRef } from "react";

export interface LightfallProps {
  colors?: string[];
  backgroundColor?: string;
  speed?: number;
  streakCount?: number;
  streakWidth?: number;
  twinkle?: number;
  backgroundGlow?: number;
  headGlow?: number;
  bloom?: number;
  mouseInteraction?: boolean;
  holdToWarp?: boolean;
  intro?: boolean;
  streakLength?: number;
  density?: number;
  glow?: number;
  depth?: number;
  zoom?: number;
  mouseStrength?: number;
  mouseRadius?: number;
  lens?: number;
  fade?: number;
  lightMode?: boolean;
}

interface Streak {
  x: number;
  y: number;
  z: number;
  len: number;
  speedMul: number;
  phase: number;
  color: string;
}

export default function Lightfall({
  colors = ["#ffffff"],
  backgroundColor = "#07080b",
  speed = 0.3,
  streakCount = 2,
  streakWidth = 0.8,
  twinkle = 0.3,
  backgroundGlow = 0.1,
  headGlow = 0.3,
  bloom = 0.35,
  mouseInteraction = true,
  holdToWarp = true,
  intro = true,
  streakLength = 1,
  density = 0.6,
  glow = 1,
  depth = 1.4,
  zoom = 3,
  mouseStrength = 0.4,
  mouseRadius = 0.45,
  lens = 0.5,
  fade = 0,
  lightMode = false,
}: LightfallProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let width = 0;
    let height = 0;
    let dpr = 1;
    let rafId = 0;
    let time = 0;
    let introAlpha = intro ? 0 : 1;
    let pointerX = -9999;
    let pointerY = -9999;
    let warping = false;

    const totalStreaks = Math.max(12, Math.round(streakCount * density * 36));
    const streaks: Streak[] = [];

    const spawnStreak = (randomY = false): Streak => {
      const z = 0.35 + Math.random() * depth;
      return {
        x: Math.random() * (width || 1200),
        y: randomY ? Math.random() * (height || 800) : -120 - Math.random() * 200,
        z,
        len: (60 + Math.random() * 140) * streakLength * (zoom / 3),
        speedMul: 0.6 + Math.random() * 0.9,
        phase: Math.random() * Math.PI * 2,
        color: colors[Math.floor(Math.random() * colors.length)] || "#ffffff",
      };
    };

    const resize = () => {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = canvas.clientWidth || window.innerWidth;
      height = canvas.clientHeight || window.innerHeight;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      if (streaks.length === 0) {
        for (let i = 0; i < totalStreaks; i++) {
          streaks.push(spawnStreak(true));
        }
      }
    };

    const onPointerMove = (e: PointerEvent) => {
      if (!mouseInteraction) return;
      const rect = canvas.getBoundingClientRect();
      pointerX = e.clientX - rect.left;
      pointerY = e.clientY - rect.top;
    };

    const onPointerLeave = () => {
      pointerX = -9999;
      pointerY = -9999;
    };

    const onPointerDown = () => {
      if (holdToWarp) warping = true;
    };

    const onPointerUp = () => {
      warping = false;
    };

    const draw = () => {
      time += 0.016;
      if (introAlpha < 1) {
        introAlpha = Math.min(1, introAlpha + 0.02);
      }

      // Base background
      ctx.globalCompositeOperation = "source-over";
      ctx.fillStyle = lightMode ? "#f5f5f5" : "#07080b";
      ctx.fillRect(0, 0, width, height);

      // Subtle tinted ambient glow using backgroundColor
      if (backgroundGlow > 0) {
        const bgGrad = ctx.createRadialGradient(
          width * 0.5,
          height * 0.2,
          10,
          width * 0.5,
          height * 0.25,
          Math.max(width, height) * 0.75
        );
        bgGrad.addColorStop(0, backgroundColor);
        bgGrad.addColorStop(1, "transparent");
        ctx.save();
        ctx.globalAlpha = Math.min(0.28, backgroundGlow * 1.6) * introAlpha;
        ctx.fillStyle = bgGrad;
        ctx.fillRect(0, 0, width, height);
        ctx.restore();
      }

      const warpFactor = warping ? 3.2 : 1;
      const radiusPx = Math.min(width, height) * mouseRadius;

      for (let i = 0; i < streaks.length; i++) {
        const s = streaks[i];
        const vy = speed * 4.5 * s.speedMul * (1 / Math.max(s.z, 0.4)) * warpFactor;
        if (!prefersReducedMotion) {
          s.y += vy;
        }

        if (s.y - s.len > height + 60) {
          streaks[i] = spawnStreak(false);
          continue;
        }

        let drawX = s.x;
        let drawY = s.y;

        if (mouseInteraction && pointerX > -1000) {
          const dx = drawX - pointerX;
          const dy = drawY - pointerY;
          const dist = Math.hypot(dx, dy);
          if (dist < radiusPx && dist > 1) {
            const force = (1 - dist / radiusPx) * mouseStrength * 28 * (1 + lens * 0.5);
            drawX += (dx / dist) * force;
            drawY += (dy / dist) * force * 0.4;
          }
        }

        const twinkleAlpha =
          1 - twinkle * 0.5 + twinkle * 0.5 * Math.sin(time * 3.5 + s.phase);
        const edgeFade =
          fade > 0 ? Math.min(1, Math.min(drawY / 120, (height - drawY) / 120) / fade) : 1;
        const alpha = Math.max(0.05, Math.min(1, twinkleAlpha * edgeFade * introAlpha * glow * 0.75));

        const grad = ctx.createLinearGradient(drawX, drawY - s.len, drawX, drawY);
        grad.addColorStop(0, "rgba(255,255,255,0)");
        grad.addColorStop(0.75, s.color);
        grad.addColorStop(1, s.color);

        ctx.save();
        ctx.globalAlpha = alpha / Math.max(s.z, 0.6);
        ctx.strokeStyle = grad;
        ctx.lineWidth = Math.max(0.5, streakWidth * (1.2 / Math.max(s.z, 0.5)));
        if (bloom > 0) {
          ctx.shadowColor = s.color;
          ctx.shadowBlur = bloom * 18;
        }
        ctx.beginPath();
        ctx.moveTo(drawX, drawY - s.len);
        ctx.lineTo(drawX, drawY);
        ctx.stroke();

        if (headGlow > 0) {
          ctx.fillStyle = s.color;
          ctx.globalAlpha = alpha * headGlow;
          ctx.beginPath();
          ctx.arc(drawX, drawY, streakWidth * 1.8, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      if (!prefersReducedMotion) {
        rafId = window.requestAnimationFrame(draw);
      }
    };

    resize();
    draw();
    window.addEventListener("resize", resize);
    window.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("pointerleave", onPointerLeave);
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("pointerup", onPointerUp);

    return () => {
      window.removeEventListener("resize", resize);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerleave", onPointerLeave);
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("pointerup", onPointerUp);
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [
    colors,
    backgroundColor,
    speed,
    streakCount,
    streakWidth,
    twinkle,
    backgroundGlow,
    headGlow,
    bloom,
    mouseInteraction,
    holdToWarp,
    intro,
    streakLength,
    density,
    glow,
    depth,
    zoom,
    mouseStrength,
    mouseRadius,
    lens,
    fade,
    lightMode,
  ]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      style={{
        position: "absolute",
        inset: 0,
        width: "100%",
        height: "100%",
        display: "block",
        pointerEvents: "none",
      }}
    />
  );
}
