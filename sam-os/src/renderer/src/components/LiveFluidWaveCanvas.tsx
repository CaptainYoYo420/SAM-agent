import React, { useEffect, useRef } from 'react'

export type LiveWaveMode = 'idle' | 'connecting' | 'listening' | 'speaking' | 'muted' | 'noting' | 'error'

interface LiveFluidWaveCanvasProps {
  mode: LiveWaveMode
  energy: number
  variant?: 'stage' | 'compact'
  className?: string
}

const VERTEX_SHADER = `
attribute vec2 a_position;
varying vec2 v_texCoord;
void main() {
  v_texCoord = a_position * 0.5 + 0.5;
  gl_Position = vec4(a_position, 0.0, 1.0);
}
`

const FRAGMENT_SHADER = `
precision highp float;

uniform float u_time;
uniform vec2 u_resolution;
uniform vec2 u_mouse;
uniform float u_energy;
uniform float u_mode; // 0=normal, 1=speaking, 2=noting, 3=muted, 4=error

varying vec2 v_texCoord;

void main() {
  vec2 uv = v_texCoord;

  // Deep midnight obsidian base (#06091A)
  vec3 bg = mix(
    vec3(0.022, 0.032, 0.095),
    vec3(0.085, 0.022, 0.055),
    step(3.5, u_mode)
  );
  vec3 col = bg;

  // Palette: Electric Cyan (#22D3EE), Indigo (#6366F1), Magenta-Violet (#D946EF)
  vec3 cyan = vec3(0.133, 0.827, 0.933);
  vec3 indigo = vec3(0.388, 0.400, 0.945);
  vec3 magenta = vec3(0.851, 0.275, 0.937);
  vec3 emerald = vec3(0.063, 0.725, 0.506);
  vec3 rose = vec3(0.957, 0.247, 0.369);

  vec2 mouse = u_mouse / max(u_resolution, vec2(1.0));
  float mouseTilt = (mouse.y - 0.5) * 0.08;

  // Panoramic dot-matrix mesh grid (higher density horizontally -> fluid ribbon look)
  vec2 gridCount = vec2(max(78.0, floor(u_resolution.x / 7.5)), max(22.0, floor(u_resolution.y / 6.0)));
  vec2 gridUV = fract(uv * gridCount) - 0.5;
  float dotMask = smoothstep(0.42, 0.11, length(gridUV));

  float ampScale = 0.085 + clamp(u_energy, 0.0, 1.2) * 0.145;
  if (u_mode > 2.5 && u_mode < 3.5) {
    ampScale = 0.045;
  }

  vec3 ribbonColor = vec3(0.0);

  for (int i = 0; i < 4; i++) {
    float fi = float(i);
    float speed = (0.58 + fi * 0.17) * (1.0 + u_energy * 0.55);
    float freq = 3.1 + fi * 0.95;
    float phase = fi * 1.48;

    float waveY = 0.52
      + ampScale * sin(uv.x * freq - u_time * speed + phase)
      + (ampScale * 0.52) * cos(uv.x * (freq * 1.65) + u_time * (speed * 0.82) - phase)
      + (ampScale * 0.22) * sin((uv.x * 8.5) - u_time * (speed * 1.35) + fi)
      + mouseTilt * (1.0 - fi * 0.22);

    float dist = abs(uv.y - waveY);
    float thickness = 0.045 + 0.022 * sin(uv.x * 4.2 + u_time + fi) + u_energy * 0.018;

    float glow = exp(-dist / thickness);
    float core = smoothstep(thickness * 0.72, 0.0, dist);

    vec3 layerCol;
    if (u_mode > 3.5) {
      layerCol = mix(rose, magenta, 0.4 + 0.4 * sin(uv.x * 3.0 + u_time));
    } else if (u_mode > 1.5 && u_mode < 2.5) {
      layerCol = mix(emerald, cyan, 0.5 + 0.5 * sin(uv.x * 2.8 + u_time * 0.5 + fi));
    } else {
      layerCol = mix(cyan, indigo, 0.5 + 0.5 * sin(uv.x * 2.6 + u_time * 0.45 + fi));
      layerCol = mix(layerCol, magenta, 0.36 + 0.34 * cos(uv.x * 3.2 - u_time * 0.35 + fi * 1.9));
    }

    float brightBoost = (u_mode > 0.5 && u_mode < 1.5) ? 1.25 : 1.0;
    ribbonColor += layerCol * ((glow * 0.34) + (core * dotMask * 0.95)) * brightBoost;
  }

  // Soft rectangular edge vignette (no circle cutout)
  float edgeX = smoothstep(0.0, 0.09, uv.x) * smoothstep(1.0, 0.91, uv.x);
  float edgeY = smoothstep(0.0, 0.12, uv.y) * smoothstep(1.0, 0.88, uv.y);

  col += ribbonColor * edgeX * edgeY;
  gl_FragColor = vec4(col, 1.0);
}
`

/**
 * Hardware-accelerated non-circular 3D topological dot-matrix aurora wave ribbon
 * powered by Stitch's WebGL GLSL shader with a smooth 2D Canvas fallback.
 */
export const LiveFluidWaveCanvas: React.FC<LiveFluidWaveCanvasProps> = ({
  mode,
  energy,
  variant = 'stage',
  className = '',
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const targetEnergyRef = useRef<number>(energy)
  const modeRef = useRef<LiveWaveMode>(mode)

  targetEnergyRef.current = energy
  modeRef.current = mode

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return

    const reducedMotion =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches

    let rafId = 0
    let smoothEnergy = Math.max(0.08, targetEnergyRef.current)
    let phase = 0
    let lastTs = performance.now()
    const mouse = { x: 0.5, y: 0.5 }

    const syncSize = () => {
      const parent = canvas.parentElement
      if (!parent) return
      const rect = parent.getBoundingClientRect()
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      const w = Math.max(120, Math.floor(rect.width * dpr))
      const h = Math.max(40, Math.floor(rect.height * dpr))
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w
        canvas.height = h
      }
    }

    syncSize()
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(syncSize) : null
    if (ro && canvas.parentElement) ro.observe(canvas.parentElement)
    window.addEventListener('resize', syncSize)

    const onMouseMove = (ev: MouseEvent) => {
      const rect = canvas.getBoundingClientRect()
      if (rect.width && rect.height) {
        mouse.x = (ev.clientX - rect.left) / rect.width
        mouse.y = 1.0 - (ev.clientY - rect.top) / rect.height
      }
    }
    window.addEventListener('mousemove', onMouseMove)

    const getDesiredEnergy = (curMode: LiveWaveMode) =>
      curMode === 'error'
        ? 0.35
        : curMode === 'muted'
        ? 0.05
        : curMode === 'connecting'
        ? 0.42
        : curMode === 'speaking'
        ? Math.max(0.74, targetEnergyRef.current)
        : Math.max(0.18, targetEnergyRef.current)

    // Prefer GPU-accelerated WebGL Stitch shader
    const gl = canvas.getContext('webgl', { alpha: false, antialias: true })
    if (gl) {
      const compile = (type: number, src: string) => {
        const s = gl.createShader(type)
        if (!s) return null
        gl.shaderSource(s, src)
        gl.compileShader(s)
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
          gl.deleteShader(s)
          return null
        }
        return s
      }
      const vs = compile(gl.VERTEX_SHADER, VERTEX_SHADER)
      const fs = compile(gl.FRAGMENT_SHADER, FRAGMENT_SHADER)
      const prog = vs && fs ? gl.createProgram() : null
      if (prog && vs && fs) {
        gl.attachShader(prog, vs)
        gl.attachShader(prog, fs)
        gl.linkProgram(prog)
        if (gl.getProgramParameter(prog, gl.LINK_STATUS)) {
          gl.useProgram(prog)
          const buf = gl.createBuffer()
          gl.bindBuffer(gl.ARRAY_BUFFER, buf)
          gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW)
          const pos = gl.getAttribLocation(prog, 'a_position')
          gl.enableVertexAttribArray(pos)
          gl.vertexAttribPointer(pos, 2, gl.FLOAT, false, 0, 0)

          const uTime = gl.getUniformLocation(prog, 'u_time')
          const uRes = gl.getUniformLocation(prog, 'u_resolution')
          const uMouse = gl.getUniformLocation(prog, 'u_mouse')
          const uEnergy = gl.getUniformLocation(prog, 'u_energy')
          const uMode = gl.getUniformLocation(prog, 'u_mode')

          const renderGl = (now: number) => {
            const dt = Math.min(0.05, Math.max(0.004, (now - lastTs) / 1000))
            lastTs = now
            const curMode = modeRef.current
            const desired = getDesiredEnergy(curMode)
            smoothEnergy += (desired - smoothEnergy) * Math.min(1, dt * 8.0)
            if (!reducedMotion) {
              phase += dt * (curMode === 'speaking' ? 1.45 : curMode === 'muted' ? 0.45 : 0.95)
            }

            const modeCode =
              curMode === 'error'
                ? 4.0
                : curMode === 'muted'
                ? 3.0
                : curMode === 'noting'
                ? 2.0
                : curMode === 'speaking'
                ? 1.0
                : 0.0

            gl.viewport(0, 0, canvas.width, canvas.height)
            if (uTime) gl.uniform1f(uTime, phase)
            if (uRes) gl.uniform2f(uRes, canvas.width, canvas.height)
            if (uMouse) gl.uniform2f(uMouse, mouse.x * canvas.width, mouse.y * canvas.height)
            if (uEnergy) gl.uniform1f(uEnergy, smoothEnergy)
            if (uMode) gl.uniform1f(uMode, modeCode)
            gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)

            if (!reducedMotion) rafId = requestAnimationFrame(renderGl)
          }

          rafId = requestAnimationFrame(renderGl)
          return () => {
            cancelAnimationFrame(rafId)
            ro?.disconnect()
            window.removeEventListener('resize', syncSize)
            window.removeEventListener('mousemove', onMouseMove)
          }
        }
      }
    }

    // 2D Canvas fallback when WebGL is unavailable
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const draw2d = (now: number) => {
      const dt = Math.min(0.05, Math.max(0.004, (now - lastTs) / 1000))
      lastTs = now
      const curMode = modeRef.current
      const desired = getDesiredEnergy(curMode)
      smoothEnergy += (desired - smoothEnergy) * Math.min(1, dt * 8.0)
      if (!reducedMotion) phase += dt * (1.0 + smoothEnergy * 0.9)

      const w = canvas.width
      const h = canvas.height
      ctx.fillStyle = curMode === 'error' ? '#1c0a14' : '#06091A'
      ctx.fillRect(0, 0, w, h)

      const isCompact = variant === 'compact'
      const cols = isCompact ? 76 : 112
      const rows = isCompact ? 10 : 18
      const baseAmp = h * 0.25 * (0.45 + smoothEnergy * 0.85)
      const centerY = h * 0.52

      ctx.save()
      ctx.globalCompositeOperation = 'lighter'
      for (let r = 0; r < rows; r++) {
        const v = r / Math.max(1, rows - 1)
        const vC = v - 0.5
        for (let c = 0; c < cols; c++) {
          const u = c / Math.max(1, cols - 1)
          const fade = Math.sin(Math.PI * u)
          const w1 = Math.sin(u * 6.2 - phase * 1.4 + v * 3.0)
          const w2 = Math.cos(u * 3.7 + phase * 0.9 - v * 4.2)
          const px = u * w
          const py = centerY + (w1 * 0.6 + w2 * 0.4) * baseAmp * fade + vC * h * 0.42
          const alpha = Math.max(0.08, Math.min(0.92, (0.25 + Math.abs(w1 + w2) * 0.45) * fade))
          ctx.fillStyle =
            curMode === 'error'
              ? `rgba(244,63,94,${alpha.toFixed(2)})`
              : curMode === 'noting'
              ? `rgba(16,185,129,${alpha.toFixed(2)})`
              : u < 0.4
              ? `rgba(34,211,238,${alpha.toFixed(2)})`
              : u < 0.72
              ? `rgba(99,102,241,${alpha.toFixed(2)})`
              : `rgba(217,70,239,${alpha.toFixed(2)})`
          ctx.beginPath()
          ctx.arc(px, py, isCompact ? 1.1 : 1.6, 0, Math.PI * 2)
          ctx.fill()
        }
      }
      ctx.restore()
      if (!reducedMotion) rafId = requestAnimationFrame(draw2d)
    }
    rafId = requestAnimationFrame(draw2d)

    return () => {
      cancelAnimationFrame(rafId)
      ro?.disconnect()
      window.removeEventListener('resize', syncSize)
      window.removeEventListener('mousemove', onMouseMove)
    }
  }, [variant])

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className={`block w-full h-full pointer-events-none ${className}`}
    />
  )
}

export default LiveFluidWaveCanvas
