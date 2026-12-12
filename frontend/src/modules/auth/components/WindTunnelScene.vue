<script setup lang="ts">
/**
 * 登录页左侧品牌区的风洞流光场景（Three.js / WebGL）。
 *
 * - 车体线框 + 贴体流线（着色器彗尾脉冲）+ 地面滚动网格 + 仪表刻度环 + 尘埃粒子，全部加色混合；
 * - 颜色一律走 resolveToken()（canvas 读不到 var()），主题 / accent 切换后由 watchChartTheme 重刷；
 * - 纯装饰：aria-hidden、不拦截指针；prefers-reduced-motion 下只画一帧静态画面；
 * - WebGL 不可用或初始化失败 → 渲染默认插槽里的静态 SVG 兜底；
 * - three 走动态 import()，且只在品牌区可见（宽 > 0）时才加载，窄屏隐藏品牌区时根本不下载。
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { resolveToken, watchChartTheme } from '@/utils/chartTheme'
import type {
  BufferGeometry,
  Group,
  PerspectiveCamera,
  Scene,
  ShaderMaterial,
  Vector3,
  WebGLRenderer,
} from 'three'

defineOptions({ name: 'WindTunnelScene' })

type ThreeModule = typeof import('three')
type ColorKey = 'cyan' | 'blue' | 'purple' | 'pink' | 'amber' | 'hot'
type NumberUniform = { value: number }
type ColorUniform = { value: Vector3 }

const root = ref<HTMLDivElement | null>(null)
const canvas = ref<HTMLCanvasElement | null>(null)
/** WebGL 起不来 → 交给插槽里的静态 SVG 兜底 */
const failed = ref(false)

const FOV = 34
/** 流线沿 x 方向的范围（±HALF_SPAN） */
const HALF_SPAN = 9
const SAMPLE = 120
const LINE_COUNT = 30
const CAR_DEPTH = 1.9
/** reduced-motion 下定格的时间点（彗尾已散开，画面是完整的一帧） */
const STATIC_TIME = 13.7

/** 车身顶面轮廓（流线抬升用，x 从车头到车尾） */
const TOP_PROFILE: Array<[number, number]> = [
  [-2.4, 0.1],
  [-2.28, 0.3],
  [-2.1, 0.66],
  [-1.6, 0.79],
  [-1.25, 0.86],
  [-0.95, 0.91],
  [-0.65, 1.12],
  [-0.35, 1.27],
  [0.05, 1.33],
  [0.5, 1.36],
  [0.95, 1.33],
  [1.35, 1.19],
  [1.75, 1.05],
  [2.05, 0.96],
  [2.3, 0.9],
  [2.4, 0.62],
  [2.55, 0.1],
]

const FLOW_VERT = /* glsl */ `
attribute float aT;
attribute float aV;
attribute float aSeed;
attribute float aHue;
uniform float uTime;
varying float vT;
varying float vV;
varying float vSeed;
varying float vHue;
varying float vFade;
void main() {
  vec3 pos = position;
  float wake = smoothstep(2.3, 3.9, pos.x) * (1.0 - smoothstep(6.0, 9.0, pos.x));
  pos.y += wake * 0.11 * sin(pos.x * 2.1 - uTime * 2.6 + aSeed * 6.2831);
  pos.z += wake * 0.09 * cos(pos.x * 1.7 - uTime * 2.2 + aSeed * 4.1);
  vT = aT;
  vV = aV;
  vSeed = aSeed;
  vHue = aHue;
  vFade = smoothstep(-9.0, -6.0, position.x) * (1.0 - smoothstep(5.0, 9.0, position.x));
  gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
}
`

const FLOW_FRAG = /* glsl */ `
uniform float uTime;
uniform float uOpacity;
uniform vec3 uCyan;
uniform vec3 uBlue;
uniform vec3 uPurple;
uniform vec3 uPink;
uniform vec3 uAmber;
uniform vec3 uHot;
varying float vT;
varying float vV;
varying float vSeed;
varying float vHue;
varying float vFade;

vec3 baseHue(float h) {
  if (h < 0.3) return mix(uCyan, uBlue, h / 0.3);
  if (h < 0.55) return mix(uBlue, uPurple, (h - 0.3) / 0.25);
  if (h < 0.8) return mix(uPurple, uPink, (h - 0.55) / 0.25);
  return uAmber;
}

void main() {
  float across = 1.0 - abs(vV * 2.0 - 1.0);
  across *= across;
  float c1 = pow(fract(vT * 3.0 - uTime * 0.30 + vSeed), 3.0);
  float c2 = pow(fract(vT * 8.0 - uTime * 0.55 + vSeed * 1.7), 6.0);
  float glow = 0.12 + 0.95 * c1 + 0.45 * c2;
  float i = glow * across * vFade * uOpacity;
  vec3 col = mix(baseHue(vHue), uHot, clamp(c1 * 0.5 + c2 * 0.3, 0.0, 0.55));
  gl_FragColor = vec4(col * i, clamp(i, 0.0, 1.0));
}
`

const GLOW_VERT = /* glsl */ `
attribute float aT;
attribute float aV;
uniform float uTime;
uniform float uSweepAmp;
varying float vV;
varying float vT;
varying float vSweep;
void main() {
  vV = aV;
  vT = aT;
  float sweepX = -3.4 + mod(uTime * 1.15, 7.6);
  float d = position.x - sweepX;
  vSweep = exp(-d * d * 2.4) * uSweepAmp;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}
`

const GLOW_FRAG = /* glsl */ `
uniform vec3 uColor;
uniform vec3 uHot;
uniform float uBase;
uniform float uTrail;
uniform float uOpacity;
varying float vV;
varying float vT;
varying float vSweep;
void main() {
  float across = 1.0 - abs(vV * 2.0 - 1.0);
  across *= across;
  float trail = mix(1.0, pow(vT, 1.6), uTrail);
  float i = (uBase + vSweep) * across * trail * uOpacity;
  vec3 col = mix(uColor, uHot, clamp(vSweep * 0.8, 0.0, 0.8));
  gl_FragColor = vec4(col * i, clamp(i, 0.0, 1.0));
}
`

const LINE_VERT = /* glsl */ `
attribute float aFade;
uniform float uTime;
uniform float uScroll;
uniform float uSpeed;
uniform float uFloorFade;
varying float vFade;
void main() {
  vec3 pos = position;
  if (uScroll > 0.5) pos.x = mod(pos.x + uTime * uSpeed + 12.0, 24.0) - 12.0;
  float floorFade = (1.0 - smoothstep(3.4, 8.6, abs(pos.x))) * (1.0 - smoothstep(1.4, 3.4, abs(pos.z)));
  vFade = mix(aFade, floorFade, uFloorFade);
  gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
}
`

const LINE_FRAG = /* glsl */ `
uniform vec3 uColor;
uniform float uOpacity;
varying float vFade;
void main() {
  float i = clamp(vFade, 0.0, 1.0) * uOpacity;
  gl_FragColor = vec4(uColor * i, clamp(i, 0.0, 1.0));
}
`

const POINT_VERT = /* glsl */ `
attribute float aSeed;
attribute float aSpeed;
uniform float uTime;
uniform float uSize;
uniform float uPixelRatio;
varying float vAlpha;
void main() {
  vec3 pos = position;
  pos.x = mod(position.x + uTime * aSpeed + 12.0, 24.0) - 12.0;
  float lift = smoothstep(-3.2, -1.4, pos.x) * (1.0 - smoothstep(1.8, 3.6, pos.x)) * max(0.0, 1.55 - position.y);
  pos.y += lift * 0.9 + 0.04 * sin(uTime * 1.3 + aSeed * 6.2831);
  vec4 mv = modelViewMatrix * vec4(pos, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = uSize * uPixelRatio * (12.0 / -mv.z);
  vAlpha = (1.0 - smoothstep(4.5, 9.0, abs(pos.x))) * (0.35 + 0.65 * fract(aSeed * 7.31));
}
`

const POINT_FRAG = /* glsl */ `
uniform vec3 uColor;
uniform float uOpacity;
varying float vAlpha;
void main() {
  float d = length(gl_PointCoord - 0.5);
  float a = smoothstep(0.5, 0.0, d);
  float i = a * a * vAlpha * uOpacity;
  gl_FragColor = vec4(uColor * i, clamp(i, 0.0, 1.0));
}
`

const FLOOR_VERT = /* glsl */ `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}
`

const FLOOR_FRAG = /* glsl */ `
uniform vec3 uColor;
uniform float uOpacity;
varying vec2 vUv;
void main() {
  vec2 c = (vUv - 0.5) * 2.0;
  float d = length(c * vec2(1.0, 1.25));
  float a = smoothstep(1.0, 0.0, d);
  float i = a * a * uOpacity;
  gl_FragColor = vec4(uColor * i, clamp(i, 0.0, 1.0));
}
`

const FILL_VERT = /* glsl */ `
uniform float uTime;
varying float vSweep;
void main() {
  float sweepX = -3.4 + mod(uTime * 1.15, 7.6);
  float d = position.x - sweepX;
  vSweep = exp(-d * d * 2.4);
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}
`

const FILL_FRAG = /* glsl */ `
uniform vec3 uColor;
uniform vec3 uHot;
uniform float uOpacity;
varying float vSweep;
void main() {
  float i = uOpacity * (0.5 + 1.7 * vSweep);
  vec3 col = mix(uColor, uHot, vSweep * 0.6);
  gl_FragColor = vec4(col * i, clamp(i, 0.0, 1.0));
}
`

let renderer: WebGLRenderer | null = null
let scene: Scene | null = null
let camera: PerspectiveCamera | null = null
let camBase: Vector3 | null = null
let camTarget: Vector3 | null = null
let gaugeArc: Group | null = null
let pointsMaterial: ShaderMaterial | null = null
let timeUniform: NumberUniform | null = null
let colorUniforms: Record<ColorKey, ColorUniform> | null = null
let disposables: Array<{ dispose: () => void }> = []
let observer: ResizeObserver | null = null
let reducedMotion: MediaQueryList | null = null
let rafId = 0
let startedAt = 0
let sized = false
let building = false
let disposed = false

function clamp01(v: number): number {
  return Math.min(1, Math.max(0, v))
}

function smoothstep(a: number, b: number, x: number): number {
  const t = clamp01((x - a) / (b - a))
  return t * t * (3 - 2 * t)
}

/** 确定性伪随机（同一 index 每次结果一致，reduced-motion 的静态帧才稳定） */
function rand(seed: number): number {
  const s = Math.sin(seed * 127.1 + 311.7) * 43758.5453
  return s - Math.floor(s)
}

/** noUncheckedIndexedAccess 下按索引取数组元素（越界属编程错误，直接抛） */
function at<T>(items: T[], index: number): T {
  const item = items[index]
  if (item === undefined) throw new Error(`index out of range: ${index}`)
  return item
}

function carTop(x: number): number {
  const first = at(TOP_PROFILE, 0)
  const last = at(TOP_PROFILE, TOP_PROFILE.length - 1)
  if (x <= first[0] || x >= last[0]) return 0
  for (let i = 1; i < TOP_PROFILE.length; i++) {
    const [x1, y1] = at(TOP_PROFILE, i)
    if (x <= x1) {
      const [x0, y0] = at(TOP_PROFILE, i - 1)
      return y0 + ((y1 - y0) * (x - x0)) / (x1 - x0)
    }
  }
  return 0
}

/**
 * 把任意 CSS 颜色（含 color-mix / oklch）归一成 0..1 的 rgb 分量。
 *
 * 必须每次都用全新的临时元素：复用同一个探针元素时，Chrome 只在第一次算样式，
 * 之后改内联 color 读到的仍是上一次的计算值（所有颜色都会被解析成第一个值）。
 */
function rgbOf(css: string): [number, number, number] {
  const el = document.createElement('span')
  el.setAttribute('aria-hidden', 'true')
  el.style.cssText =
    'position:absolute;left:-9999px;top:0;width:0;height:0;opacity:0;pointer-events:none;'
  el.style.color = css
  document.body.appendChild(el)
  const computed = getComputedStyle(el).color.trim()
  el.remove()
  const m = computed.match(/^(rgba?|color)\(([^)]+)\)/)
  if (!m) return rgbOfViaCanvas(css)
  const nums = at(m, 2)
    .split(/[\s,/]+/)
    .filter(Boolean)
    .map(Number)
  if (nums.length < 3) return rgbOfViaCanvas(css)
  const r = at(nums, 0)
  const g = at(nums, 1)
  const b = at(nums, 2)
  if (Number.isNaN(r + g + b)) return rgbOfViaCanvas(css)
  const scale = at(m, 1) === 'color' ? 1 : 255
  return [clamp01(r / scale), clamp01(g / scale), clamp01(b / scale)]
}

/** 计算样式不是 rgb()/color(srgb) 时的兜底（oklch / oklab 等）：画到 1×1 画布上取像素 */
function rgbOfViaCanvas(css: string): [number, number, number] {
  const ctx = document.createElement('canvas').getContext('2d')
  if (!ctx) return [1, 1, 1]
  ctx.fillStyle = css
  ctx.fillRect(0, 0, 1, 1)
  const d = ctx.getImageData(0, 0, 1, 1).data
  return [clamp01((d[0] ?? 0) / 255), clamp01((d[1] ?? 0) / 255), clamp01((d[2] ?? 0) / 255)]
}

function applyColors() {
  const cu = colorUniforms
  if (!cu) return
  const put = (key: ColorKey, css: string) => {
    const [r, g, b] = rgbOf(css)
    cu[key].value.set(r, g, b)
  }
  put('cyan', resolveToken('--bs-color-chart-2', '#0891b2'))
  put('blue', resolveToken('--bs-color-brand-primary', '#2563eb'))
  put('purple', resolveToken('--bs-color-chart-7', '#7c3aed'))
  put('pink', resolveToken('--bs-color-chart-8', '#db2777'))
  put('amber', resolveToken('--bs-color-chart-4', '#d97706'))
  put('hot', resolveToken('--bs-color-brand-on-primary', '#ffffff'))
}

/** 面向相机的带状线（流线 / 车身轮廓 / 车轮 / 仪表弧），按 aT / aV 给着色器做渐变 */
function createRibbonBuilder(T: ThreeModule, eye: Vector3) {
  const positions: number[] = []
  const ts: number[] = []
  const vs: number[] = []
  const seeds: number[] = []
  const hues: number[] = []
  const indices: number[] = []
  let count = 0
  const tangent = new T.Vector3()
  const toEye = new T.Vector3()
  const side = new T.Vector3()

  function add(points: Vector3[], width: number, seed: number, hue: number, closed = false) {
    const n = points.length
    if (n < 2) return
    const start = count
    for (let i = 0; i < n; i++) {
      const prev = at(points, closed ? (i - 1 + n) % n : Math.max(0, i - 1))
      const next = at(points, closed ? (i + 1) % n : Math.min(n - 1, i + 1))
      const p = at(points, i)
      tangent.subVectors(next, prev).normalize()
      toEye.subVectors(eye, p).normalize()
      side.crossVectors(tangent, toEye)
      if (side.lengthSq() < 1e-8) side.set(0, 1, 0)
      side.normalize().multiplyScalar(width / 2)
      const t = closed ? i / n : i / (n - 1)
      positions.push(p.x + side.x, p.y + side.y, p.z + side.z, p.x - side.x, p.y - side.y, p.z - side.z)
      ts.push(t, t)
      vs.push(0, 1)
      seeds.push(seed, seed)
      hues.push(hue, hue)
    }
    const segs = closed ? n : n - 1
    for (let i = 0; i < segs; i++) {
      const a = start + i * 2
      const b = start + ((i + 1) % n) * 2
      indices.push(a, b, a + 1, a + 1, b, b + 1)
    }
    count += n * 2
  }

  function build(): BufferGeometry {
    const g = new T.BufferGeometry()
    g.setAttribute('position', new T.Float32BufferAttribute(positions, 3))
    g.setAttribute('aT', new T.Float32BufferAttribute(ts, 1))
    g.setAttribute('aV', new T.Float32BufferAttribute(vs, 1))
    g.setAttribute('aSeed', new T.Float32BufferAttribute(seeds, 1))
    g.setAttribute('aHue', new T.Float32BufferAttribute(hues, 1))
    g.setIndex(indices)
    return g
  }

  return { add, build }
}

function createLineBuilder(T: ThreeModule) {
  const positions: number[] = []
  const fades: number[] = []
  function add(
    ax: number,
    ay: number,
    az: number,
    bx: number,
    by: number,
    bz: number,
    fade: number,
  ) {
    positions.push(ax, ay, az, bx, by, bz)
    fades.push(fade, fade)
  }
  function build(): BufferGeometry {
    const g = new T.BufferGeometry()
    g.setAttribute('position', new T.Float32BufferAttribute(positions, 3))
    g.setAttribute('aFade', new T.Float32BufferAttribute(fades, 1))
    return g
  }
  return { add, build }
}

function carShape(T: ThreeModule) {
  const s = new T.Shape()
  s.moveTo(-2.28, 0.18)
  s.bezierCurveTo(-2.36, 0.4, -2.3, 0.56, -2.1, 0.64)
  s.bezierCurveTo(-1.6, 0.78, -1.25, 0.85, -0.95, 0.89)
  s.bezierCurveTo(-0.65, 1.1, -0.35, 1.26, 0.05, 1.31)
  s.bezierCurveTo(0.5, 1.35, 0.95, 1.32, 1.35, 1.17)
  s.bezierCurveTo(1.75, 1.03, 2.05, 0.94, 2.3, 0.88)
  s.lineTo(2.34, 0.6)
  s.bezierCurveTo(2.36, 0.4, 2.3, 0.26, 2.15, 0.16)
  // 后轮拱
  s.lineTo(1.807, 0.16)
  s.absarc(1.45, 0.34, 0.4, -0.467, Math.PI + 0.467, false)
  // 前轮拱
  s.lineTo(-1.043, 0.16)
  s.absarc(-1.4, 0.34, 0.4, -0.467, Math.PI + 0.467, false)
  s.lineTo(-2.1, 0.16)
  s.closePath()
  return s
}

function circlePoints(T: ThreeModule, cx: number, cy: number, z: number, r: number, n = 40) {
  const pts: Vector3[] = []
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2
    pts.push(new T.Vector3(cx + Math.cos(a) * r, cy + Math.sin(a) * r, z))
  }
  return pts
}

function streamline(T: ThreeModule, index: number) {
  const seed = rand(index * 3.17 + 1.3)
  const hue = rand(index * 7.31 + 2.9)
  const y0 = 0.1 + Math.pow(rand(index * 5.77 + 0.4), 1.25) * 1.85
  const z0 = (rand(index * 11.3 + 4.2) * 2 - 1) * 2.0
  /** 车身正前方（|z| 小）的流线翻过车顶，侧面（|z| 大）的从车旁绕过 */
  const over = 1 - clamp01((Math.abs(z0) - 0.9) / 0.6)
  const points: Vector3[] = []
  for (let k = 0; k <= SAMPLE; k++) {
    const x = -HALF_SPAN + (2 * HALF_SPAN * k) / SAMPLE
    const lift = smoothstep(-3.8, -1.5, x) * (1 - smoothstep(1.9, 4.1, x))
    const top = carTop(x) + 0.09
    const bump = Math.exp(-(((x - 0.2) / 1.9) ** 2)) * (0.04 + 0.06 * over)
    const y = y0 + (Math.max(y0, top) - y0) * lift * over + bump
    const z = z0 * (1 + 0.18 * lift * over)
    points.push(new T.Vector3(x, y, z))
  }
  return { points, seed, hue }
}

function buildScene(T: ThreeModule) {
  const canvasEl = canvas.value
  if (!canvasEl) throw new Error('canvas not mounted')

  renderer = new T.WebGLRenderer({
    canvas: canvasEl,
    alpha: true,
    antialias: true,
    powerPreference: 'low-power',
  })
  renderer.setClearColor(0x000000, 0)

  scene = new T.Scene()
  camera = new T.PerspectiveCamera(FOV, 1, 0.1, 80)
  camTarget = new T.Vector3(-0.75, 1.9, 0)
  camBase = new T.Vector3(0.6, 2.2, 12)
  camera.position.copy(camBase)
  camera.lookAt(camTarget)

  timeUniform = { value: 0 }
  colorUniforms = {
    cyan: { value: new T.Vector3() },
    blue: { value: new T.Vector3() },
    purple: { value: new T.Vector3() },
    pink: { value: new T.Vector3() },
    amber: { value: new T.Vector3() },
    hot: { value: new T.Vector3() },
  }

  const additive = (mat: ShaderMaterial) => {
    mat.transparent = true
    mat.depthTest = false
    mat.depthWrite = false
    mat.blending = T.CustomBlending
    mat.blendEquation = T.AddEquation
    mat.blendSrc = T.OneFactor
    mat.blendDst = T.OneFactor
    disposables.push(mat)
    return mat
  }
  const track = (g: BufferGeometry) => {
    disposables.push(g)
    return g
  }

  const eye = new T.Vector3(0.6, 2.2, 12)

  // ---- 流线（彗尾脉冲） ----
  const flowBuilder = createRibbonBuilder(T, eye)
  for (let i = 0; i < LINE_COUNT; i++) {
    const { points, seed, hue } = streamline(T, i)
    flowBuilder.add(points, 0.045 + 0.035 * rand(i * 2.3 + 0.9), seed, hue)
  }
  const flowMaterial = additive(
    new T.ShaderMaterial({
      uniforms: {
        uTime: timeUniform,
        uOpacity: { value: 0.95 },
        uCyan: colorUniforms.cyan,
        uBlue: colorUniforms.blue,
        uPurple: colorUniforms.purple,
        uPink: colorUniforms.pink,
        uAmber: colorUniforms.amber,
        uHot: colorUniforms.hot,
      },
      vertexShader: FLOW_VERT,
      fragmentShader: FLOW_FRAG,
    }),
  )
  const flowMesh = new T.Mesh(track(flowBuilder.build()), flowMaterial)
  flowMesh.frustumCulled = false
  scene.add(flowMesh)

  // ---- 车体（淡填充 + 棱线 + 发光轮廓） ----
  const shape = carShape(T)
  const body = new T.ExtrudeGeometry(shape, {
    depth: CAR_DEPTH,
    bevelEnabled: false,
    curveSegments: 20,
  })
  body.translate(0, 0, -CAR_DEPTH / 2)
  track(body)

  const fillMaterial = additive(
    new T.ShaderMaterial({
      uniforms: {
        uTime: timeUniform,
        uColor: colorUniforms.blue,
        uHot: colorUniforms.hot,
        uOpacity: { value: 0.085 },
      },
      vertexShader: FILL_VERT,
      fragmentShader: FILL_FRAG,
    }),
  )
  const bodyMesh = new T.Mesh(body, fillMaterial)
  bodyMesh.frustumCulled = false
  scene.add(bodyMesh)

  const edgeGeo = track(new T.EdgesGeometry(body, 28))
  const edgeCount = edgeGeo.getAttribute('position').count
  edgeGeo.setAttribute(
    'aFade',
    new T.Float32BufferAttribute(new Float32Array(edgeCount).fill(0.5), 1),
  )
  const edgeMaterial = additive(
    new T.ShaderMaterial({
      uniforms: {
        uTime: timeUniform,
        uScroll: { value: 0 },
        uSpeed: { value: 0 },
        uFloorFade: { value: 0 },
        uColor: colorUniforms.blue,
        uOpacity: { value: 0.72 },
      },
      vertexShader: LINE_VERT,
      fragmentShader: LINE_FRAG,
    }),
  )
  const edgeLines = new T.LineSegments(edgeGeo, edgeMaterial)
  edgeLines.frustumCulled = false
  scene.add(edgeLines)

  const carBuilder = createRibbonBuilder(T, eye)
  const outline = shape.getPoints(18)
  const outlinePts = (z: number) => {
    const pts = outline.map((p) => new T.Vector3(p.x, p.y, z))
    if (pts.length > 2 && at(pts, 0).distanceTo(at(pts, pts.length - 1)) < 1e-4) pts.pop()
    return pts
  }
  const halfDepth = CAR_DEPTH / 2
  carBuilder.add(outlinePts(halfDepth), 0.036, 0, 0, true)
  carBuilder.add(outlinePts(-halfDepth), 0.036, 0, 0, true)
  for (const cx of [-1.4, 1.45]) {
    for (const z of [halfDepth, -halfDepth]) {
      carBuilder.add(circlePoints(T, cx, 0.34, z, 0.34), 0.03, 0, 0, true)
    }
  }
  const carMaterial = additive(
    new T.ShaderMaterial({
      uniforms: {
        uTime: timeUniform,
        uSweepAmp: { value: 1 },
        uBase: { value: 0.72 },
        uTrail: { value: 0 },
        uOpacity: { value: 0.95 },
        uColor: colorUniforms.blue,
        uHot: colorUniforms.hot,
      },
      vertexShader: GLOW_VERT,
      fragmentShader: GLOW_FRAG,
    }),
  )
  const carMesh = new T.Mesh(track(carBuilder.build()), carMaterial)
  carMesh.frustumCulled = false
  scene.add(carMesh)

  // ---- 地面滚动网格（风洞传送带意象） ----
  const grid = createLineBuilder(T)
  const zStep = 0.4
  const xStep = 0.75
  for (let z = -3.2; z <= 3.2001; z += zStep) {
    for (let x = -12; x < 12 - 1e-6; x += xStep) {
      grid.add(x, 0, z, x + xStep, 0, z, 1)
    }
  }
  const zSegs = 8
  for (let x = -12; x <= 12.0001; x += xStep) {
    for (let s = 0; s < zSegs; s++) {
      const z0 = -3.2 + (6.4 * s) / zSegs
      const z1 = -3.2 + (6.4 * (s + 1)) / zSegs
      grid.add(x, 0, z0, x, 0, z1, 1)
    }
  }
  const gridMaterial = additive(
    new T.ShaderMaterial({
      uniforms: {
        uTime: timeUniform,
        uScroll: { value: 1 },
        uSpeed: { value: 1.6 },
        uFloorFade: { value: 1 },
        uColor: colorUniforms.cyan,
        uOpacity: { value: 0.42 },
      },
      vertexShader: LINE_VERT,
      fragmentShader: LINE_FRAG,
    }),
  )
  const gridLines = new T.LineSegments(track(grid.build()), gridMaterial)
  gridLines.frustumCulled = false
  scene.add(gridLines)

  // ---- 车底光池 ----
  const floorMaterial = additive(
    new T.ShaderMaterial({
      uniforms: {
        uColor: colorUniforms.blue,
        uOpacity: { value: 0.3 },
      },
      vertexShader: FLOOR_VERT,
      fragmentShader: FLOOR_FRAG,
    }),
  )
  const floorMesh = new T.Mesh(track(new T.PlaneGeometry(7.6, 3.6)), floorMaterial)
  floorMesh.rotation.x = -Math.PI / 2
  floorMesh.position.set(0, 0.01, 0)
  floorMesh.frustumCulled = false
  scene.add(floorMesh)

  // ---- 仪表刻度环（静态刻度 + 旋转的读数弧） ----
  const gaugeRadius = 1.9
  const gauge = new T.Group()
  gauge.position.set(1.35, 1.75, -1.8)
  const ticks = createLineBuilder(T)
  for (let deg = 0; deg < 360; deg += 5) {
    const a = (deg * Math.PI) / 180
    const major = deg % 30 === 0
    const r1 = gaugeRadius + (major ? 0.24 : 0.1)
    ticks.add(
      Math.cos(a) * gaugeRadius,
      Math.sin(a) * gaugeRadius,
      0,
      Math.cos(a) * r1,
      Math.sin(a) * r1,
      0,
      major ? 0.85 : 0.5,
    )
  }
  const innerR = gaugeRadius - 0.14
  const ringSegs = 96
  for (let i = 0; i < ringSegs; i++) {
    const a0 = (i / ringSegs) * Math.PI * 2
    const a1 = ((i + 1) / ringSegs) * Math.PI * 2
    ticks.add(
      Math.cos(a0) * innerR,
      Math.sin(a0) * innerR,
      0,
      Math.cos(a1) * innerR,
      Math.sin(a1) * innerR,
      0,
      0.28,
    )
  }
  const tickMaterial = additive(
    new T.ShaderMaterial({
      uniforms: {
        uTime: timeUniform,
        uScroll: { value: 0 },
        uSpeed: { value: 0 },
        uFloorFade: { value: 0 },
        uColor: colorUniforms.blue,
        uOpacity: { value: 0.85 },
      },
      vertexShader: LINE_VERT,
      fragmentShader: LINE_FRAG,
    }),
  )
  const tickLines = new T.LineSegments(track(ticks.build()), tickMaterial)
  tickLines.frustumCulled = false
  gauge.add(tickLines)

  const arcBuilder = createRibbonBuilder(T, eye)
  const arcPts: Vector3[] = []
  const arcFrom = 0.35
  const arcTo = 1.9
  const arcR = gaugeRadius + 0.36
  for (let i = 0; i <= 40; i++) {
    const a = arcFrom + ((arcTo - arcFrom) * i) / 40
    arcPts.push(new T.Vector3(Math.cos(a) * arcR, Math.sin(a) * arcR, 0))
  }
  arcBuilder.add(arcPts, 0.075, 0, 0)
  const arcMaterial = additive(
    new T.ShaderMaterial({
      uniforms: {
        uTime: timeUniform,
        uSweepAmp: { value: 0 },
        uBase: { value: 1.15 },
        uTrail: { value: 1 },
        uOpacity: { value: 0.9 },
        uColor: colorUniforms.cyan,
        uHot: colorUniforms.hot,
      },
      vertexShader: GLOW_VERT,
      fragmentShader: GLOW_FRAG,
    }),
  )
  const arcMesh = new T.Mesh(track(arcBuilder.build()), arcMaterial)
  arcMesh.frustumCulled = false
  gaugeArc = new T.Group()
  gaugeArc.add(arcMesh)
  gauge.add(gaugeArc)
  scene.add(gauge)

  // ---- 尘埃粒子（气流里的微粒，全部在着色器里位移） ----
  const particleCount = 150
  const pPos = new Float32Array(particleCount * 3)
  const pSeed = new Float32Array(particleCount)
  const pSpeed = new Float32Array(particleCount)
  for (let i = 0; i < particleCount; i++) {
    pPos[i * 3] = -12 + rand(i * 1.91 + 0.7) * 24
    pPos[i * 3 + 1] = 0.06 + rand(i * 2.77 + 1.9) * 2.5
    pPos[i * 3 + 2] = (rand(i * 3.31 + 5.1) * 2 - 1) * 2.6
    pSeed[i] = rand(i * 4.13 + 2.2)
    pSpeed[i] = 1.2 + rand(i * 5.71 + 3.3) * 2.2
  }
  const particleGeo = track(new T.BufferGeometry())
  particleGeo.setAttribute('position', new T.BufferAttribute(pPos, 3))
  particleGeo.setAttribute('aSeed', new T.BufferAttribute(pSeed, 1))
  particleGeo.setAttribute('aSpeed', new T.BufferAttribute(pSpeed, 1))
  pointsMaterial = additive(
    new T.ShaderMaterial({
      uniforms: {
        uTime: timeUniform,
        uSize: { value: 2.6 },
        uPixelRatio: { value: 1 },
        uColor: colorUniforms.hot,
        uOpacity: { value: 0.7 },
      },
      vertexShader: POINT_VERT,
      fragmentShader: POINT_FRAG,
    }),
  )
  const particles = new T.Points(particleGeo, pointsMaterial)
  particles.frustumCulled = false
  scene.add(particles)
}

async function ensureScene() {
  if (renderer || building || disposed || failed.value) return
  building = true
  try {
    const T = await import('three')
    if (disposed) return
    buildScene(T)
    applyColors()
    resize()
  } catch {
    failed.value = true
  } finally {
    building = false
  }
}

function frameCamera(width: number, height: number) {
  if (!camera || !camBase || !camTarget) return
  const aspect = width / height
  // 车身（含近侧轮廓 + 相机摆动余量）要完整落在画面右侧：窄容器把相机拉远
  const dist = Math.max(12.6, 11.9 / aspect + 0.95)
  camera.aspect = aspect
  camBase.set(0.6, 2.2, dist)
  camera.position.copy(camBase)
  camera.lookAt(camTarget)
  camera.updateProjectionMatrix()
}

function renderFrame(now: number) {
  if (!renderer || !scene || !camera || !timeUniform) return
  const still = reducedMotion?.matches ?? false
  const t = still ? STATIC_TIME : (now - startedAt) / 1000
  timeUniform.value = t
  if (camBase && camTarget) {
    camera.position.set(
      camBase.x + Math.sin(t * 0.21) * 0.15,
      camBase.y + Math.sin(t * 0.17) * 0.07,
      camBase.z,
    )
    camera.lookAt(camTarget)
  }
  if (gaugeArc) gaugeArc.rotation.z = t * 0.35
  renderer.render(scene, camera)
}

function loop(now: number) {
  rafId = window.requestAnimationFrame(loop)
  renderFrame(now)
}

/** 按「可见 + 有尺寸 + 未被系统要求静止」决定跑循环还是只画一帧 */
function sync() {
  if (disposed || !renderer) return
  const animate = sized && !document.hidden && !(reducedMotion?.matches ?? false)
  if (animate) {
    if (!rafId) {
      startedAt = performance.now()
      rafId = window.requestAnimationFrame(loop)
    }
    return
  }
  if (rafId) {
    window.cancelAnimationFrame(rafId)
    rafId = 0
  }
  if (sized) renderFrame(0)
}

function resize() {
  const el = root.value
  if (!el) return
  const width = Math.round(el.clientWidth)
  const height = Math.round(el.clientHeight)
  if (!renderer) {
    if (width > 0 && height > 0) void ensureScene()
    return
  }
  sized = width > 0 && height > 0
  if (!sized) {
    sync()
    return
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
  renderer.setSize(width, height, false)
  const pixelRatioUniform = pointsMaterial?.uniforms.uPixelRatio
  if (pixelRatioUniform) pixelRatioUniform.value = renderer.getPixelRatio()
  frameCamera(width, height)
  sync()
}

function teardown() {
  disposed = true
  if (rafId) {
    window.cancelAnimationFrame(rafId)
    rafId = 0
  }
  observer?.disconnect()
  observer = null
  document.removeEventListener('visibilitychange', sync)
  reducedMotion?.removeEventListener('change', sync)
  reducedMotion = null
  for (const d of disposables) d.dispose()
  disposables = []
  renderer?.dispose()
  renderer = null
  scene = null
  camera = null
}

watchChartTheme(applyColors)

onMounted(() => {
  reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
  reducedMotion.addEventListener('change', sync)
  document.addEventListener('visibilitychange', sync)
  observer = new ResizeObserver(() => resize())
  if (root.value) observer.observe(root.value)
  resize()
})

onBeforeUnmount(teardown)
</script>

<template>
  <div ref="root" class="wind-scene" aria-hidden="true">
    <canvas v-show="!failed" ref="canvas" class="wind-canvas" />
    <slot v-if="failed" />
  </div>
</template>

<style scoped>
.wind-scene {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  overflow: hidden;
  pointer-events: none;
}

.wind-canvas {
  display: block;
  width: 100%;
  height: 100%;
}
</style>
