"use client";

import { useEffect, useRef } from "react";

/* The relationship map's orb: the GTM OS "gradient-orb" shader (21st.dev, noise-mixed three-colour gradient with a
 * breathing pulse and a constant rotation), drawn with plain WebGL on one fullscreen triangle instead of three.js so
 * the console takes no new dependency. Colours are Cog's indigo brand family; transparent outside the glow, so it sits
 * on the dotted canvas in light and dark. Falls back to a CSS radial gradient when WebGL is unavailable. */

const COLORS: [string, string, string, string] = ["#8b93ff", "#4f46e5", "#c084fc", "#1e1b4b"];

const VERT = `attribute vec2 p; varying vec2 vUv; void main(){ vUv = p * 0.5 + 0.5; gl_Position = vec4(p, 0.0, 1.0); }`;
const FRAG = `
precision highp float;
uniform float iTime; uniform vec2 iResolution; uniform float rot; uniform float noiseScale; uniform float innerRadius;
uniform vec3 c0; uniform vec3 c1; uniform vec3 c2; uniform vec3 c3;
varying vec2 vUv;
vec3 hash33(vec3 p3){ p3 = fract(p3 * vec3(0.1031, 0.11369, 0.13787)); p3 += dot(p3, p3.yxz + 19.19); return -1.0 + 2.0 * fract(vec3(p3.x + p3.y, p3.x + p3.z, p3.y + p3.z) * p3.zyx); }
float snoise3(vec3 p){
  const float K1 = 0.333333333; const float K2 = 0.166666667;
  vec3 i = floor(p + (p.x + p.y + p.z) * K1); vec3 d0 = p - (i - (i.x + i.y + i.z) * K2);
  vec3 e = step(vec3(0.0), d0 - d0.yzx); vec3 i1 = e * (1.0 - e.zxy); vec3 i2 = 1.0 - e.zxy * (1.0 - e);
  vec3 d1 = d0 - (i1 - K2); vec3 d2 = d0 - (i2 - K1); vec3 d3 = d0 - 0.5;
  vec4 h = max(0.6 - vec4(dot(d0, d0), dot(d1, d1), dot(d2, d2), dot(d3, d3)), 0.0);
  vec4 n = h * h * h * h * vec4(dot(d0, hash33(i)), dot(d1, hash33(i + i1)), dot(d2, hash33(i + i2)), dot(d3, hash33(i + 1.0)));
  return dot(vec4(31.316), n);
}
vec4 extractAlpha(vec3 c){ float a = max(max(c.r, c.g), c.b); return vec4(c.rgb / (a + 1e-5), a); }
float light1(float i, float a, float d){ return i / (1.0 + d * a); }
float light2(float i, float a, float d){ return i / (1.0 + d * d * a); }
vec4 draw(vec2 uv){
  float len = length(uv); float invLen = len > 0.0 ? 1.0 / len : 0.0;
  float pulse = sin(iTime * 1.5) * 0.02;
  float n0 = snoise3(vec3(uv * noiseScale, iTime * 0.5)) * 0.5 + 0.5;
  float r0 = mix(mix(innerRadius + pulse, 1.0, 0.4), mix(innerRadius + pulse, 1.0, 0.6), n0);
  float d0 = distance(uv, (r0 * invLen) * uv);
  float v0 = light1(1.0, 10.0, d0); v0 *= smoothstep(r0 * 1.05, r0, len);
  float cl = cos(atan(uv.y, uv.x) + iTime * 2.0) * 0.5 + 0.5;
  float a = iTime * -1.0; vec2 pos = vec2(cos(a), sin(a)) * r0; float d = distance(uv, pos);
  float v1 = light2(1.5, 5.0, d); v1 *= light1(1.0, 50.0, d0);
  float v2 = smoothstep(1.0, mix(innerRadius, 1.0, n0 * 0.5), len);
  float v3 = smoothstep(innerRadius, mix(innerRadius, 1.0, 0.5), len);
  vec3 col = mix(c1, c2, cl); col = mix(col, c0, n0); col = mix(c3, col, v0); col = (col + v1) * v2 * v3;
  return extractAlpha(clamp(col, 0.0, 1.0));
}
void main(){
  vec2 center = iResolution * 0.5; float size = min(iResolution.x, iResolution.y);
  vec2 uv = (vUv * iResolution - center) / size * 2.0;
  float s = sin(rot); float c = cos(rot); uv = vec2(c * uv.x - s * uv.y, s * uv.x + c * uv.y);
  vec4 col = draw(uv); gl_FragColor = vec4(col.rgb * col.a, col.a);
}`;

const rgb = (hex: string): [number, number, number] => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255) as [number, number, number];

export function GradientOrb({ className = "" }: { className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const fallback = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const canvas = ref.current; if (!canvas) return;
    const gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: true });
    if (!gl) { canvas.style.display = "none"; if (fallback.current) fallback.current.style.display = "block"; return; }
    const sh = (type: number, src: string) => { const s = gl.createShader(type)!; gl.shaderSource(s, src); gl.compileShader(s); return s; };
    const prog = gl.createProgram()!;
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, VERT)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FRAG)); gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { canvas.style.display = "none"; if (fallback.current) fallback.current.style.display = "block"; return; }
    gl.useProgram(prog);
    const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, "p"); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const u = (n: string) => gl.getUniformLocation(prog, n);
    gl.uniform1f(u("noiseScale"), 0.65); gl.uniform1f(u("innerRadius"), 0.1);
    (["c0", "c1", "c2", "c3"] as const).forEach((n, i) => gl.uniform3fv(u(n), rgb(COLORS[i])));
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    const uTime = u("iTime"), uRes = u("iResolution"), uRot = u("rot");
    let raf = 0; const t0 = performance.now(); let visible = true;
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; });
    io.observe(canvas);
    const frame = () => {
      raf = requestAnimationFrame(frame);
      if (!visible) return;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const w = Math.max(1, Math.round(canvas.clientWidth * dpr)), h = Math.max(1, Math.round(canvas.clientHeight * dpr));
      if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
      gl.viewport(0, 0, w, h);
      const t = (performance.now() - t0) / 1000;
      gl.uniform1f(uTime, t); gl.uniform2f(uRes, w, h); gl.uniform1f(uRot, t * 0.3);
      gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
    frame();
    return () => { cancelAnimationFrame(raf); io.disconnect(); gl.getExtension("WEBGL_lose_context")?.loseContext(); };
  }, []);
  return (
    <div className={`relative h-full w-full ${className}`}>
      <canvas ref={ref} className="h-full w-full" aria-hidden="true" />
      <div ref={fallback} className="absolute inset-[18%] hidden rounded-full"
        style={{ background: "radial-gradient(circle at 50% 50%, transparent 38%, color-mix(in oklch, var(--brand) 70%, white) 52%, var(--brand) 62%, transparent 70%)" }} />
    </div>
  );
}
