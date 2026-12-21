// Морок — камера тёмного фэнтези.
//
// Кадр с камеры → нейросеть переноса стиля (arbitrary-image-stylization, TensorFlow.js, WebGL)
// → шейдер: возвращает мелкие детали, красит в палитру стиля, добавляет свечение, молнии, туман, искры.
// Сеть считает в своём темпе (5–20 кадров/с на телефоне), а экран рисуется каждый кадр
// и плавно перетекает от предыдущего результата к новому.

import { STYLE_VECTORS } from './styles.js';

const PRESETS = [
  // Яркая «ностальгическая» сказка: фиолетовая ночь, оранжевые огни, свечение и молнии.
  { id: 'nostalgia', name: 'Грибная ночь',
    shadow: [0.22, 0.08, 0.62], high: [1.0, 0.86, 0.45], tone: 0.25, sat: 1.08, contrast: 0.45, exposure: 0.96, gamma: 1.12,
    fog: [0.36, 0.20, 0.95], fogAmt: 0.30, spark: [1.0, 0.60, 0.15], sparkAmt: 1.4, sparkDir: 0.5, vig: 0.7,
    bloom: 0.45, bolt: 1.0, boltColor: [0.55, 0.45, 1.0] },
  { id: 'sun', name: 'Красное солнце',
    shadow: [0.30, 0.08, 0.50], high: [1.0, 0.76, 0.25], tone: 0.22, sat: 1.05, contrast: 0.45, exposure: 0.94, gamma: 1.12,
    fog: [0.95, 0.32, 0.08], fogAmt: 0.22, spark: [1.0, 0.72, 0.20], sparkAmt: 1.3, sparkDir: 0.7, vig: 0.7,
    bloom: 0.45, bolt: 0.0, boltColor: [1.0, 0.6, 0.2] },
  { id: 'village', name: 'Сказочная деревня',
    shadow: [0.10, 0.20, 0.60], high: [1.0, 0.90, 0.55], tone: 0.22, sat: 1.05, contrast: 0.45, exposure: 0.94, gamma: 1.12,
    fog: [0.25, 0.45, 0.95], fogAmt: 0.26, spark: [0.70, 1.0, 0.55], sparkAmt: 1.1, sparkDir: 0.3, vig: 0.7,
    bloom: 0.4, bolt: 0.5, boltColor: [0.45, 0.75, 1.0] },
  { id: 'gothic', name: 'Готика',
    shadow: [0.15, 0.24, 0.31], high: [0.93, 0.89, 0.77], tone: 0.6, sat: 0.6, contrast: 0.5, exposure: 1.05, gamma: 1.1,
    fog: [0.40, 0.48, 0.55], fogAmt: 0.40, spark: [0.78, 0.86, 1.0], sparkAmt: 0.45, sparkDir: -0.55, vig: 0.88, bloom: 0.2, bolt: 0, boltColor: [0.6, 0.7, 1.0] },
  { id: 'blood', name: 'Кровавая луна',
    shadow: [0.58, 0.03, 0.05], high: [1.0, 0.78, 0.55], tone: 0.8, sat: 0.85, contrast: 0.55, exposure: 1.05, gamma: 1.12,
    fog: [0.50, 0.04, 0.04], fogAmt: 0.45, spark: [1.0, 0.36, 0.10], sparkAmt: 1.25, sparkDir: 0.8, vig: 0.92, bloom: 0.3, bolt: 0, boltColor: [0.6, 0.7, 1.0] },
  { id: 'engraving', name: 'Гравюра',
    shadow: [0.27, 0.23, 0.18], high: [0.94, 0.88, 0.74], tone: 1.0, sat: 0.0, contrast: 0.75, exposure: 0.92, gamma: 1.2,
    fog: [0.50, 0.46, 0.38], fogAmt: 0.18, spark: [0.9, 0.85, 0.7], sparkAmt: 0.18, sparkDir: -0.3, vig: 0.95, bloom: 0, bolt: 0, boltColor: [0.6, 0.7, 1.0] },
  { id: 'forest', name: 'Гиблый лес',
    shadow: [0.06, 0.30, 0.22], high: [0.80, 0.95, 0.66], tone: 0.68, sat: 0.6, contrast: 0.5, exposure: 1.05, gamma: 1.1,
    fog: [0.22, 0.42, 0.35], fogAmt: 0.52, spark: [0.60, 1.0, 0.45], sparkAmt: 0.75, sparkDir: 0.25, vig: 0.9, bloom: 0.25, bolt: 0, boltColor: [0.6, 0.7, 1.0] },
  { id: 'abyss', name: 'Бездна',
    shadow: [0.26, 0.12, 0.52], high: [0.60, 0.90, 1.0], tone: 0.72, sat: 0.7, contrast: 0.5, exposure: 1.05, gamma: 1.1,
    fog: [0.22, 0.12, 0.46], fogAmt: 0.46, spark: [0.50, 0.82, 1.0], sparkAmt: 0.7, sparkDir: 0.4, vig: 0.92, bloom: 0.3, bolt: 0, boltColor: [0.6, 0.7, 1.0] },
  { id: 'ash', name: 'Пепел',
    shadow: [0.30, 0.25, 0.22], high: [0.98, 0.88, 0.76], tone: 0.55, sat: 0.5, contrast: 0.55, exposure: 1.05, gamma: 1.12,
    fog: [0.40, 0.38, 0.36], fogAmt: 0.44, spark: [1.0, 0.50, 0.15], sparkAmt: 1.25, sparkDir: 0.65, vig: 0.9, bloom: 0.25, bolt: 0, boltColor: [0.6, 0.7, 1.0] },
];
const GRADE_KEYS = ['shadow', 'high', 'tone', 'sat', 'contrast', 'exposure', 'gamma', 'fog', 'fogAmt', 'spark', 'sparkAmt', 'sparkDir', 'vig', 'bloom', 'bolt', 'boltColor'];

// Короткая сторона кадра для нейросети. Подбирается на ходу под скорость телефона.
const SIDES = [128, 160, 192, 224, 256, 288, 320];
const SLOW_MS = 125; // медленнее — уменьшаем кадр
const FAST_MS = 60;  // быстрее — увеличиваем
// ?q=256 в адресе закрепляет размер кадра и отключает автоподбор.
const qParam = Number(new URLSearchParams(location.search).get('q'));
const FIXED_SIDE = qParam > 0 ? Math.min(512, Math.max(64, Math.round(qParam / 8) * 8)) : 0;

const $ = (id) => document.getElementById(id);
const video = $('cam');
const canvas = $('view');
const ui = {
  start: $('start'), go: $('go'), bar: $('bar'), msg: $('msg'), hud: $('hud'), controls: $('controls'),
  styles: $('styles'), strength: $('strength'), flip: $('flip'), shot: $('shot'), rec: $('rec'),
  fps: $('fps'), recTime: $('rec-time'), toast: $('toast'), flash: $('flash'),
};

const store = {
  get(key, fallback) { try { return localStorage.getItem('morok.' + key) ?? fallback; } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem('morok.' + key, value); } catch { /* приватный режим */ } },
};

const state = {
  preset: PRESETS.find((p) => p.id === store.get('style', '')) ?? PRESETS[0],
  strength: Math.min(1, Math.max(0, Number(store.get('strength', '100')) / 100)),
  facing: 'environment',
  mirror: false,
  running: false,
  bypass: 0,
  bypassTarget: 0,
};
// Текущие значения цветокоррекции и вектора стиля плавно догоняют выбранный пресет.
const grade = structuredClone(Object.fromEntries(GRADE_KEYS.map((k) => [k, state.preset[k]])));
const styleVec = Float32Array.from(STYLE_VECTORS[state.preset.id]);

// ───────────────────────── WebGL: вывод на экран ─────────────────────────

const VERT = `#version 300 es
in vec2 aPos;
out vec2 vUv;
void main() { vUv = aPos * 0.5 + 0.5; gl_Position = vec4(aPos, 0.0, 1.0); }`;

const FRAG = `#version 300 es
precision highp float;
in vec2 vUv;
out vec4 outColor;

uniform sampler2D uVidA, uVidB, uStyA, uStyB;
uniform vec2 uCropA, uCropB;
uniform float uMix, uStrength, uHasSty, uTime, uMirror, uBypass, uAspect;
uniform vec3 uShadow, uHigh, uFog, uSpark, uBoltColor;
uniform float uTone, uSat, uContrast, uExposure, uGamma, uFogAmt, uSparkAmt, uSparkDir, uVig, uBloom, uBolt;

const vec3 LUMA = vec3(0.299, 0.587, 0.114);

float h21(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}
vec3 h23(vec2 p) {
  vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
  q += dot(q, q.yxz + 33.33);
  return fract((q.xxy + q.yzz) * q.zyx);
}
float vnoise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(h21(i), h21(i + vec2(1.0, 0.0)), f.x),
             mix(h21(i + vec2(0.0, 1.0)), h21(i + vec2(1.0, 1.0)), f.x), f.y);
}
float fbm(vec2 p) {
  float a = 0.5, s = 0.0;
  for (int i = 0; i < 4; i++) { s += a * vnoise(p); p = p * 2.03 + vec2(17.1, 9.2); a *= 0.5; }
  return s;
}

// Картина от нейросети мельче экрана, поэтому мелкие детали (разница между резким кадром
// и его размытой копией из мип-уровня) берём из самого видео.
// В glow кладём размытую копию того же кадра — из неё потом делается свечение ярких мест.
vec3 compose(sampler2D vid, sampler2D sty, vec2 crop, vec2 q, out vec3 glow) {
  vec2 uv = (q - 0.5) * crop + 0.5;
  vec3 v = texture(vid, uv).rgb;
  vec3 s = mix(v, texture(sty, q).rgb, uHasSty);
  float detail = dot(v - textureLod(vid, uv, 3.0).rgb, LUMA);
  vec3 softVid = 0.5 * (textureLod(vid, uv, 4.0).rgb + textureLod(vid, uv, 6.0).rgb);
  vec3 softSty = 0.5 * (textureLod(sty, q, 2.0).rgb + textureLod(sty, q, 4.0).rgb);
  glow = mix(softVid, mix(softVid, softSty, uHasSty), uStrength);
  return mix(v, s + detail * 0.55, uStrength);
}

vec3 gradeColor(vec3 c) {
  float l = dot(c, LUMA);
  c = mix(vec3(l), c, uSat) * uExposure;
  c = clamp(c, 0.0, 1.0);
  c = mix(c, c * c * (3.0 - 2.0 * c), uContrast);
  c = pow(c, vec3(uGamma));
  l = dot(c, LUMA);
  // палитра: чёрный → цвет теней → цвет светов
  vec3 pal = l < 0.38 ? mix(vec3(0.0), uShadow, l / 0.38) : mix(uShadow, uHigh, (l - 0.38) / 0.62);
  return mix(c, pal, uTone);
}

float sparks(vec2 sp, float t) {
  float acc = 0.0;
  for (int i = 0; i < 3; i++) {
    float fi = float(i);
    vec2 q = sp * (5.0 + fi * 4.0);
    q.y -= uSparkDir * t * (0.55 + 0.25 * fi);
    q.x += sin(t * 0.4 + fi * 2.1) * 0.35 + fi * 13.7;
    vec2 id = floor(q), f = fract(q);
    vec3 h = h23(id + fi * 31.0);
    vec2 pos = 0.35 + 0.3 * h.yz;
    pos.x += sin(t * (1.0 + h.z * 2.0) + h.y * 6.283) * 0.1;
    float d = length(f - pos);
    float r = 0.03 + 0.05 * h.z;
    float g = smoothstep(r, 0.0, d) + 0.3 * smoothstep(r * 3.0, 0.0, d);
    float tw = 0.55 + 0.45 * sin(t * (2.0 + h.y * 5.0) + h.x * 40.0);
    acc += g * tw * (1.0 - fi * 0.22) * step(0.45, h.x);
  }
  return acc;
}

// Жилы молний: тонкие линии там, где шум проходит через середину; дёргаются и вспыхивают сериями.
float fbm3(vec2 p) {
  float a = 0.5, s = 0.0;
  for (int i = 0; i < 3; i++) { s += a * vnoise(p); p = p * 2.03 + vec2(17.1, 9.2); a *= 0.5; }
  return s;
}
float bolts(vec2 sp, float t) {
  float jit = floor(t * 9.0);
  vec2 p = sp * 2.4 + vec2(0.0, t * 0.04);
  float n = fbm3(p + fbm3(p * 1.7 + jit * 0.37) * 0.7);
  float line = 0.022 / (abs(n - 0.44) + 0.022);
  float patch_ = smoothstep(0.42, 0.7, vnoise(sp * 1.6 + floor(t * 2.5) * 5.1));
  float burst = 0.35 + 0.65 * smoothstep(0.35, 0.8, vnoise(vec2(t * 1.7, 3.7)));
  return line * line * patch_ * burst;
}

void main() {
  vec2 q = vUv;
  q.x = mix(q.x, 1.0 - q.x, uMirror);
  q.y = 1.0 - q.y;

  vec3 glowA, glowB;
  vec3 a = compose(uVidA, uStyA, uCropA, q, glowA);
  vec3 b = compose(uVidB, uStyB, uCropB, q, glowB);
  vec3 c = gradeColor(mix(a, b, uMix));
  vec3 hot = max(gradeColor(mix(glowA, glowB, uMix)) - 0.42, 0.0);
  c += hot * (0.6 + hot) * uBloom * 1.6;

  vec2 p = vUv - 0.5;
  vec2 sp = vec2(p.x * uAspect, p.y);
  float t = uTime;

  float n = fbm(vec2(sp.x * 1.7 + t * 0.035, sp.y * 2.6 - t * 0.02) + fbm(sp * 1.3 - t * 0.02) * 0.8);
  float fog = smoothstep(0.38, 0.85, n) * (0.3 + 0.7 * smoothstep(0.5, -0.5, p.y));
  c = mix(c, uFog, fog * uFogAmt);
  c += uSpark * sparks(sp, t) * uSparkAmt;
  if (uBolt > 0.0) {
    float dark = 1.0 - smoothstep(0.12, 0.6, dot(c, LUMA)); // молнии бегут по тёмному, как по небу
    c += uBoltColor * bolts(sp, t) * (0.25 + 0.75 * dark) * uBolt * 2.2;
  }

  float vig = smoothstep(1.5, 0.45, length(p) * 2.0);
  c *= mix(1.0, vig, uVig);
  c *= 1.0 + 0.035 * sin(t * 6.3) * sin(t * 2.7 + 1.0);
  c += (h21(gl_FragCoord.xy + fract(t) * 91.7) - 0.5) * 0.055;

  if (uBypass > 0.0) {
    vec3 raw = mix(texture(uVidA, (q - 0.5) * uCropA + 0.5).rgb, texture(uVidB, (q - 0.5) * uCropB + 0.5).rgb, uMix);
    c = mix(c, raw, uBypass);
  }
  outColor = vec4(c, 1.0);
}`;

const gl = canvas.getContext('webgl2', { alpha: false, antialias: false, powerPreference: 'high-performance' });
let prog = null;
const uni = {};
// Три снимка видео (предыдущий, текущий, следующий — пока сеть его обрабатывает) и два результата сети.
const vid = { tex: [], crop: [[1, 1], [1, 1], [1, 1]], prev: 0, cur: 1, next: 2 };
const sty = { tex: [], prev: 0, cur: 1, has: false };
const fade = { start: 0, dur: 120 };

function initGL() {
  const compile = (type, src) => {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh));
    return sh;
  };
  prog = gl.createProgram();
  gl.attachShader(prog, compile(gl.VERTEX_SHADER, VERT));
  gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FRAG));
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
  gl.useProgram(prog);

  const n = gl.getProgramParameter(prog, gl.ACTIVE_UNIFORMS);
  for (let i = 0; i < n; i++) {
    const { name } = gl.getActiveUniform(prog, i);
    uni[name] = gl.getUniformLocation(prog, name);
  }

  const buf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(prog, 'aPos');
  gl.enableVertexAttribArray(loc);
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

  const makeTex = (mips) => {
    const t = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mips ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([0, 0, 0, 255]));
    return t;
  };
  vid.tex = [makeTex(true), makeTex(true), makeTex(true)];
  sty.tex = [makeTex(true), makeTex(true)];
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
}

function fitCanvas() {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  let w = Math.round(canvas.clientWidth * dpr);
  let h = Math.round(canvas.clientHeight * dpr);
  const k = Math.min(1, 1440 / Math.max(w, h)); // больше не нужно: картину рисует сеть в малом разрешении
  w = Math.max(2, Math.round(w * k / 2) * 2);
  h = Math.max(2, Math.round(h * k / 2) * 2);
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
}

/** Какую часть видео видно на экране (как object-fit: cover): доли ширины и высоты кадра. */
function cropOf() {
  const va = video.videoWidth / video.videoHeight;
  const ca = canvas.width / canvas.height;
  return ca > va ? [1, va / ca] : [ca / va, 1];
}

function uploadVideo(slot) {
  gl.bindTexture(gl.TEXTURE_2D, vid.tex[slot]);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, video);
  gl.generateMipmap(gl.TEXTURE_2D);
  vid.crop[slot] = cropOf();
}

const lerp = (a, b, k) => a + (b - a) * k;

function draw(now) {
  fitCanvas();
  const p = state.preset;
  for (const key of GRADE_KEYS) {
    if (Array.isArray(grade[key])) for (let i = 0; i < 3; i++) grade[key][i] = lerp(grade[key][i], p[key][i], 0.06);
    else grade[key] = lerp(grade[key], p[key], 0.06);
  }
  state.bypass = lerp(state.bypass, state.bypassTarget, 0.25);
  if (state.bypass < 0.002) state.bypass = 0;

  // Пока сеть не выдала первый кадр, показываем живое видео с цветокоррекцией.
  if (!sty.has && state.running && video.readyState >= 2 && video.videoWidth) {
    uploadVideo(vid.cur);
    vid.crop[vid.prev] = vid.crop[vid.cur];
  }

  gl.viewport(0, 0, canvas.width, canvas.height);
  const bind = (unit, tex, name) => {
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.uniform1i(uni[name], unit);
  };
  bind(0, vid.tex[vid.prev], 'uVidA');
  bind(1, vid.tex[vid.cur], 'uVidB');
  bind(2, sty.tex[sty.prev], 'uStyA');
  bind(3, sty.tex[sty.cur], 'uStyB');
  gl.activeTexture(gl.TEXTURE0);

  gl.uniform2fv(uni.uCropA, vid.crop[vid.prev]);
  gl.uniform2fv(uni.uCropB, vid.crop[vid.cur]);
  gl.uniform1f(uni.uMix, sty.has ? Math.min(1, (now - fade.start) / fade.dur) : 1);
  gl.uniform1f(uni.uHasSty, sty.has ? 1 : 0);
  gl.uniform1f(uni.uStrength, state.strength);
  gl.uniform1f(uni.uTime, (now / 1000) % 3600);
  gl.uniform1f(uni.uMirror, state.mirror ? 1 : 0);
  gl.uniform1f(uni.uBypass, state.bypass);
  gl.uniform1f(uni.uAspect, canvas.width / canvas.height);
  gl.uniform3fv(uni.uShadow, grade.shadow);
  gl.uniform3fv(uni.uHigh, grade.high);
  gl.uniform3fv(uni.uFog, grade.fog);
  gl.uniform3fv(uni.uSpark, grade.spark);
  gl.uniform1f(uni.uTone, grade.tone);
  gl.uniform1f(uni.uSat, grade.sat);
  gl.uniform1f(uni.uContrast, grade.contrast);
  gl.uniform1f(uni.uExposure, grade.exposure);
  gl.uniform1f(uni.uGamma, grade.gamma);
  gl.uniform1f(uni.uFogAmt, grade.fogAmt);
  gl.uniform1f(uni.uSparkAmt, grade.sparkAmt);
  gl.uniform1f(uni.uSparkDir, grade.sparkDir);
  gl.uniform1f(uni.uVig, grade.vig);
  gl.uniform1f(uni.uBloom, grade.bloom);
  gl.uniform1f(uni.uBolt, grade.bolt < 0.01 ? 0 : grade.bolt);
  gl.uniform3fv(uni.uBoltColor, grade.boltColor);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
}

function renderLoop(now) {
  if (state.running) draw(now);
  requestAnimationFrame(renderLoop);
}

// ───────────────────────── Нейросеть ─────────────────────────

let model = null;
const nn = {
  canvas: document.createElement('canvas'),
  ctx: null,
  bytes: null,
  side: 2,        // индекс в SIDES
  ema: 0,         // сглаженное время одного кадра сети, мс
  frames: 0,      // кадров с последней смены размера
  skip: 2,        // первые кадры после смены размера медленные (компиляция шейдеров) — не учитываем
  last: 0,
  interval: 0,    // сглаженный интервал между готовыми кадрами, мс
  w: 0, h: 0,
};
nn.ctx = nn.canvas.getContext('2d', { willReadFrequently: false });

async function loadModel() {
  if (!window.tf) throw new Error('tf');
  await tf.setBackend('webgl');
  await tf.ready();
  model = await tf.loadGraphModel('model/model.json', {
    onProgress: (f) => { ui.bar.style.width = Math.round(f * 100) + '%'; },
  });
}

/** Размер кадра для сети: короткая сторона из SIDES, пропорции — как у видимой части видео. */
function nnSize(crop) {
  const cw = video.videoWidth * crop[0];
  const ch = video.videoHeight * crop[1];
  const short = FIXED_SIDE || SIDES[nn.side];
  const long = Math.min(short * 2.4, short * Math.max(cw, ch) / Math.min(cw, ch));
  const r8 = (v) => Math.max(8, Math.round(v / 8) * 8);
  return cw >= ch ? [r8(long), r8(short)] : [r8(short), r8(long)];
}

async function stylizeOnce() {
  const crop = cropOf();
  const [w, h] = nnSize(crop);
  if (nn.canvas.width !== w || nn.canvas.height !== h) {
    nn.canvas.width = w; nn.canvas.height = h;
    nn.bytes = new Uint8ClampedArray(w * h * 3);
  }
  const sw = video.videoWidth * crop[0];
  const sh = video.videoHeight * crop[1];
  nn.ctx.drawImage(video, (video.videoWidth - sw) / 2, (video.videoHeight - sh) / 2, sw, sh, 0, 0, w, h);
  uploadVideo(vid.next);

  // вектор стиля плавно перетекает к выбранному
  const target = STYLE_VECTORS[state.preset.id];
  for (let i = 0; i < styleVec.length; i++) styleVec[i] = lerp(styleVec[i], target[i], 0.5);

  const out = tf.tidy(() => {
    const x = tf.browser.fromPixels(nn.canvas).toFloat().div(255).expandDims(0);
    const s = tf.tensor4d(styleVec, [1, 1, 1, styleVec.length]);
    return model.predict([x, s]).squeeze([0]).mul(255);
  });
  const data = await out.data();
  out.dispose();
  if (nn.bytes.length !== data.length) return; // размер сменился, пока считали
  nn.bytes.set(data); // Uint8ClampedArray сам округляет и обрезает до 0..255

  const uploadStyled = (slot) => {
    gl.bindTexture(gl.TEXTURE_2D, sty.tex[slot]);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, w, h, 0, gl.RGB, gl.UNSIGNED_BYTE, nn.bytes);
    gl.generateMipmap(gl.TEXTURE_2D);
  };
  uploadStyled(sty.prev);
  [sty.prev, sty.cur] = [sty.cur, sty.prev];
  [vid.prev, vid.cur, vid.next] = [vid.cur, vid.next, vid.prev];
  if (!sty.has) {
    // первый результат: показываем его сразу, без перетекания из пустой текстуры
    uploadStyled(sty.prev);
    vid.crop[vid.prev] = vid.crop[vid.cur];
    sty.has = true;
  }
  nn.w = w; nn.h = h;
}

function adapt(ms) {
  if (FIXED_SIDE) return;
  if (nn.skip > 0) { nn.skip--; return; }
  nn.ema = nn.ema ? nn.ema * 0.8 + ms * 0.2 : ms;
  nn.frames++;
  if (nn.frames < 10) return;
  const next = nn.ema > SLOW_MS ? nn.side - 1 : nn.ema < FAST_MS ? nn.side + 1 : nn.side;
  if (next === nn.side || next < 0 || next >= SIDES.length) return;
  nn.side = next;
  nn.ema = 0; nn.frames = 0; nn.skip = 2;
}

const nextFrame = () => new Promise((r) => requestAnimationFrame(r));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function nnLoop() {
  while (state.running) {
    if (document.hidden || video.readyState < 2 || !video.videoWidth) { await sleep(100); continue; }
    const t0 = performance.now();
    try {
      await stylizeOnce();
    } catch (err) {
      console.error(err);
      toast('Нейросеть споткнулась: ' + (err?.message ?? err));
      await sleep(1000);
      continue;
    }
    const now = performance.now();
    adapt(now - t0);
    if (nn.last) nn.interval = nn.interval ? nn.interval * 0.8 + (now - nn.last) * 0.2 : now - nn.last;
    nn.last = now;
    fade.start = now;
    fade.dur = Math.min(350, Math.max(50, nn.interval || 120));
    await nextFrame();
  }
}

// ───────────────────────── Камера ─────────────────────────

let stream = null;

function stopStream() {
  stream?.getTracks().forEach((t) => t.stop());
  stream = null;
}

async function openCamera() {
  stopStream();
  stream = await navigator.mediaDevices.getUserMedia({
    audio: false,
    video: { facingMode: { ideal: state.facing }, width: { ideal: 1280 }, height: { ideal: 720 } },
  });
  video.srcObject = stream;
  await video.play();
  const facing = stream.getVideoTracks()[0]?.getSettings?.().facingMode;
  state.mirror = (facing ?? state.facing) === 'user';
}

function cameraErrorText(err) {
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) return 'Камера в браузере работает только по https. Открой страницу по защищённой ссылке.';
  switch (err?.name) {
    case 'NotAllowedError': case 'SecurityError':
      return 'Нет доступа к камере. Разреши камеру для этого сайта в настройках браузера и нажми кнопку ещё раз.';
    case 'NotFoundError': case 'OverconstrainedError':
      return 'Камера не найдена на этом устройстве.';
    case 'NotReadableError':
      return 'Камера занята другим приложением. Закрой его и попробуй снова.';
    default:
      return 'Не получилось включить камеру: ' + (err?.message ?? err);
  }
}

let wakeLock = null;
async function keepAwake() {
  try { wakeLock = await navigator.wakeLock?.request('screen'); } catch { /* не критично */ }
}
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && state.running && (!wakeLock || wakeLock.released)) keepAwake();
});

// ───────────────────────── Фото и видео ─────────────────────────

const isIOS = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);

function stamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
}

async function saveBlob(blob, name) {
  const file = new File([blob], name, { type: blob.type });
  // На iPhone скачивание из браузера неудобное — открываем системное «Поделиться», там есть «Сохранить».
  if (isIOS && navigator.canShare?.({ files: [file] })) {
    try { await navigator.share({ files: [file] }); return; } catch (err) { if (err?.name === 'AbortError') return; }
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  toast('Сохранено: ' + name);
}

function takePhoto() {
  draw(performance.now()); // буфер WebGL читается только сразу после отрисовки
  canvas.toBlob((blob) => {
    if (blob) saveBlob(blob, `morok-${stamp()}.jpg`);
    else toast('Не получилось сделать снимок');
  }, 'image/jpeg', 0.92);
  ui.flash.classList.remove('on');
  void ui.flash.offsetWidth;
  ui.flash.classList.add('on');
}

const rec = { recorder: null, chunks: [], timer: 0, since: 0 };
const REC_TYPES = ['video/mp4;codecs=avc1.42E01E', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'];
const recType = window.MediaRecorder && canvas.captureStream ? REC_TYPES.find((t) => MediaRecorder.isTypeSupported(t)) : undefined;

function toggleRecording() {
  if (rec.recorder) { rec.recorder.stop(); return; }
  const recorder = new MediaRecorder(canvas.captureStream(30), { mimeType: recType, videoBitsPerSecond: 6_000_000 });
  rec.chunks = [];
  recorder.ondataavailable = (e) => { if (e.data.size) rec.chunks.push(e.data); };
  recorder.onstop = () => {
    clearInterval(rec.timer);
    recorder.stream.getTracks().forEach((t) => t.stop());
    rec.recorder = null;
    ui.rec.setAttribute('aria-pressed', 'false');
    ui.rec.setAttribute('aria-label', 'Записать видео');
    ui.recTime.hidden = true;
    const type = recType.split(';')[0];
    if (rec.chunks.length) saveBlob(new Blob(rec.chunks, { type }), `morok-${stamp()}.${type.endsWith('mp4') ? 'mp4' : 'webm'}`);
  };
  recorder.start(1000);
  rec.recorder = recorder;
  rec.since = performance.now();
  ui.rec.setAttribute('aria-pressed', 'true');
  ui.rec.setAttribute('aria-label', 'Остановить запись');
  ui.recTime.hidden = false;
  const tick = () => {
    const s = Math.floor((performance.now() - rec.since) / 1000);
    ui.recTime.lastElementChild.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  };
  tick();
  rec.timer = setInterval(tick, 500);
}

// ───────────────────────── Интерфейс ─────────────────────────

let toastTimer = 0;
function toast(text) {
  ui.toast.textContent = text;
  ui.toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { ui.toast.hidden = true; }, 3500);
}

function buildStyleChips() {
  const css = (c) => `rgb(${c.map((v) => Math.round(v * 255)).join(' ')})`;
  for (const p of PRESETS) {
    const b = document.createElement('button');
    b.className = 'chip';
    b.type = 'button';
    b.setAttribute('role', 'radio');
    b.dataset.id = p.id;
    const dot = document.createElement('i');
    dot.style.background = `linear-gradient(135deg, ${css(p.shadow)} 35%, ${css(p.high)})`;
    b.append(dot, p.name);
    b.addEventListener('click', () => selectStyle(p, true));
    ui.styles.append(b);
  }
  selectStyle(state.preset, false);
}

function selectStyle(preset, scroll) {
  state.preset = preset;
  store.set('style', preset.id);
  for (const b of ui.styles.children) {
    const on = b.dataset.id === preset.id;
    b.setAttribute('aria-checked', String(on));
    if (on && scroll) b.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
  }
}

function showStartError(text) {
  ui.msg.textContent = text;
  ui.msg.classList.add('err');
}

async function start() {
  ui.go.disabled = true;
  ui.go.textContent = 'Включаю камеру…';
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('no-camera-api');
    await openCamera();
  } catch (err) {
    showStartError(cameraErrorText(err));
    ui.go.disabled = false;
    ui.go.textContent = 'Включить камеру';
    return;
  }
  state.running = true;
  ui.start.classList.add('gone');
  ui.hud.hidden = false;
  ui.controls.hidden = false;
  document.querySelector('.chip[aria-checked="true"]')?.scrollIntoView({ inline: 'center', block: 'nearest' });
  keepAwake();
  nnLoop();
  setTimeout(() => { ui.start.hidden = true; }, 700);
}

async function flipCamera() {
  const previous = state.facing;
  state.facing = previous === 'environment' ? 'user' : 'environment';
  ui.flip.disabled = true;
  try {
    await openCamera();
  } catch (err) {
    state.facing = previous;
    toast(cameraErrorText(err));
    try { await openCamera(); } catch { /* вернуть прежнюю камеру не вышло */ }
  }
  ui.flip.disabled = false;
}

function wireUI() {
  ui.go.addEventListener('click', start);
  ui.flip.addEventListener('click', flipCamera);
  ui.shot.addEventListener('click', takePhoto);
  if (recType) ui.rec.addEventListener('click', toggleRecording);
  else ui.rec.style.visibility = 'hidden';

  ui.strength.value = String(Math.round(state.strength * 100));
  ui.strength.addEventListener('input', () => {
    state.strength = Number(ui.strength.value) / 100;
    store.set('strength', ui.strength.value);
  });

  // Зажать картинку — посмотреть оригинал.
  let holdTimer = 0;
  const release = () => {
    clearTimeout(holdTimer);
    state.bypassTarget = 0;
    document.body.classList.remove('peek');
  };
  canvas.addEventListener('pointerdown', () => {
    holdTimer = setTimeout(() => { state.bypassTarget = 1; document.body.classList.add('peek'); }, 160);
  });
  for (const type of ['pointerup', 'pointercancel', 'pointerleave']) canvas.addEventListener(type, release);
  canvas.addEventListener('contextmenu', (e) => e.preventDefault());

  setInterval(() => {
    if (!state.running || !nn.interval) return;
    ui.fps.textContent = `${(1000 / nn.interval).toFixed(nn.interval > 100 ? 1 : 0)} к/с · ${nn.w}×${nn.h}`;
  }, 500);
}

async function boot() {
  wireUI();
  buildStyleChips();
  if (!gl) {
    showStartError('Этот браузер не поддерживает WebGL 2 — без него нейросеть не запустить. Попробуй свежий Chrome или Safari.');
    ui.go.textContent = 'Не поддерживается';
    return;
  }
  try {
    initGL();
    requestAnimationFrame(renderLoop);
    await loadModel();
  } catch (err) {
    console.error(err);
    showStartError('Не получилось загрузить нейросеть. Проверь интернет и обнови страницу.');
    ui.go.textContent = 'Ошибка загрузки';
    return;
  }
  ui.bar.parentElement.classList.add('done');
  ui.go.disabled = false;
  ui.go.textContent = 'Включить камеру';
}

boot();
