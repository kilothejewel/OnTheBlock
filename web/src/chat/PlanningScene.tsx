// What the wait for a Plan looks like: the real steps the server reports, under a
// drawing. Day paints a route in red; Night shows Table Mountain in moving dots.
import { useEffect, useRef } from 'react';
import { Check } from 'lucide-react';
import { useLook } from '../state/contexts';
import { PLANNING_STEPS, planningStep } from './planningSteps';

const ROUTE = 'M46 212 C70 80 150 10 184 54 C214 94 112 164 142 182 C190 206 236 10 296 26 C340 40 262 156 344 164';
const ENDS = [[46, 212], [184, 54], [296, 26], [344, 164]];

function RouteStroke() {
  return (
    <svg className="planning__art" viewBox="0 0 390 236" aria-hidden="true" focusable="false">
      <path className="planning__track" d={ROUTE} />
      <path className="planning__stroke" d={ROUTE} pathLength="100" />
      {ENDS.map(([x, y]) => <circle key={x} cx={x} cy={y} r="7" fill="#fff" />)}
    </svg>
  );
}

const W = 390;
const H = 236;
const ease = (a: number, b: number, x: number) => {
  const k = Math.max(0, Math.min(1, (x - a) / (b - a)));
  return k * k * (3 - 2 * k);
};

function drawDots(canvas: HTMLCanvasElement, t: number) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const scale = canvas.width / W;
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.clearRect(0, 0, W, H);
  const ink = ctx.createLinearGradient(60, 0, 300, H);
  ink.addColorStop(0, '#ffb03a');
  ink.addColorStop(0.45, '#ff2a40');
  ink.addColorStop(1, '#a30014');
  ctx.fillStyle = ink;
  for (let row = 0; row < 28; row += 1) {
    const v = row / 27;
    const rise = Math.exp(-(((v - 0.42) / 0.2) ** 2)) * 118;
    for (let col = 0; col < 62; col += 1) {
      const u = col / 61;
      // The flat top, then Lion's Head beside it.
      const ridge = ease(0.14, 0.27, u) * (1 - ease(0.66, 0.76, u)) + 0.62 * Math.exp(-(((u - 0.86) / 0.045) ** 2));
      const x = W / 2 + (u - 0.5) * 330 * (1 + v * 0.35);
      const y = 88 + v * 140 - ridge * rise + Math.sin(u * 9 + t + v * 5) * 3;
      ctx.fillRect(x - 1, y - 1, 2, 2);
    }
  }
}

function DottedMountain() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return undefined;
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    let frame = 0;
    const tick = (now: number) => {
      drawDots(canvas, now / 800);
      if (!still) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, []);
  return <canvas ref={ref} className="planning__art" width={W * 2} height={H * 2} aria-hidden="true" />;
}

export default function PlanningScene({ status }: { status: string }) {
  const { night } = useLook();
  const step = planningStep(status);
  return (
    <div className="planning">
      {night ? <DottedMountain /> : <RouteStroke />}
      <p className="sr-only" role="status">{status}</p>
      <ol className="planning__steps" aria-hidden="true">
        {PLANNING_STEPS.map(({ label }, i) => (
          <li key={label} className={i < step ? 'is-done' : i === step ? 'is-now' : undefined}>
            <span className="planning__mark">{i < step && <Check size={18} strokeWidth={3} />}</span>
            {i === step ? status : label}
          </li>
        ))}
      </ol>
    </div>
  );
}
