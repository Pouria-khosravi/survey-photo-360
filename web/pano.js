// A minimal equirectangular viewer on WebGL2: one full-screen triangle, the shader looks the
// panorama up per pixel. yaw is measured from the image centre, clockwise.

const VERT = `#version 300 es
const vec2 P[3] = vec2[3](vec2(-1.,-1.), vec2(3.,-1.), vec2(-1.,3.));
out vec2 v;
void main(){ v = P[gl_VertexID]; gl_Position = vec4(P[gl_VertexID], 0., 1.); }`;

const FRAG = `#version 300 es
precision highp float;
in vec2 v; out vec4 o;
uniform sampler2D tex; uniform vec3 f, r, u; uniform vec2 t;
const float PI = 3.141592653589793;
void main(){
  vec3 d = normalize(f + v.x * t.x * r + v.y * t.y * u);
  vec2 uv = vec2(fract(atan(-d.y, d.x) / (2. * PI) + .5), .5 - asin(clamp(d.z, -1., 1.)) / PI);
  vec2 dx = dFdx(uv), dy = dFdy(uv); dx.x -= round(dx.x); dy.x -= round(dy.x);
  o = vec4(textureGrad(tex, uv, dx, dy).rgb, 1.);
}`;

export class PanoViewer {
  constructor(canvas, onView = () => {}) {
    this.canvas = canvas;
    this.onView = onView;
    this.view = { yaw: 0, pitch: -0.05, fov: 1.3 };
    const gl = canvas.getContext("webgl2");
    if (!gl) throw new Error("WebGL2 is not available in this browser.");
    this.gl = gl;
    const sh = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    this.prog = gl.createProgram();
    gl.attachShader(this.prog, sh(gl.VERTEX_SHADER, VERT));
    gl.attachShader(this.prog, sh(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(this.prog);
    this.loc = Object.fromEntries(["tex", "f", "r", "u", "t"].map((n) => [n, gl.getUniformLocation(this.prog, n)]));
    this.vao = gl.createVertexArray();
    this.tex = null;
    this.bind();
    this.raf = 0;
    new ResizeObserver(() => this.draw()).observe(canvas);
  }

  async load(url, previewUrl) {
    const token = (this.token = {});
    if (previewUrl) await this.upload(previewUrl, token);
    await this.upload(url, token);
  }

  async upload(url, token) {
    const res = await fetch(url, { credentials: "same-origin" });
    if (!res.ok) throw new Error(`Could not load the photo (${res.status}).`);
    const bmp = await createImageBitmap(await res.blob(), { imageOrientation: "none" });
    if (token !== this.token) return bmp.close();
    const gl = this.gl;
    if (this.tex) gl.deleteTexture(this.tex);
    this.tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, this.tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, bmp);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    bmp.close();
    this.draw();
  }

  draw() {
    cancelAnimationFrame(this.raf);
    this.raf = requestAnimationFrame(() => {
      const gl = this.gl, c = this.canvas;
      const dpr = Math.min(devicePixelRatio || 1, 2);
      const w = Math.round(c.clientWidth * dpr), h = Math.round(c.clientHeight * dpr);
      if (!w || !h || !this.tex) return;
      if (c.width !== w || c.height !== h) ((c.width = w), (c.height = h));
      const { yaw, pitch, fov } = this.view;
      const cp = Math.cos(pitch);
      const f = [cp * Math.cos(yaw), -cp * Math.sin(yaw), Math.sin(pitch)];
      const r = [-Math.sin(yaw), -Math.cos(yaw), 0];
      const u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]];
      const tn = Math.tan(fov / 2);
      gl.viewport(0, 0, w, h);
      gl.useProgram(this.prog);
      gl.bindVertexArray(this.vao);
      gl.uniform3fv(this.loc.f, f);
      gl.uniform3fv(this.loc.r, r);
      gl.uniform3fv(this.loc.u, u);
      gl.uniform2f(this.loc.t, tn * (w / h), tn);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, this.tex);
      gl.uniform1i(this.loc.tex, 0);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      this.onView(this.view, (2 * Math.atan(tn * (w / h))));
    });
  }

  bind() {
    const c = this.canvas;
    let drag = null;
    c.addEventListener("pointerdown", (e) => {
      c.setPointerCapture(e.pointerId);
      drag = { x: e.clientX, y: e.clientY };
    });
    c.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const k = (2 * Math.tan(this.view.fov / 2)) / c.clientHeight;
      this.view.yaw -= (e.clientX - drag.x) * k;
      this.view.pitch = Math.max(-1.5, Math.min(1.5, this.view.pitch + (e.clientY - drag.y) * k));
      drag = { x: e.clientX, y: e.clientY };
      this.draw();
    });
    c.addEventListener("pointerup", () => (drag = null));
    c.addEventListener("wheel", (e) => {
      e.preventDefault();
      this.view.fov = Math.max(0.45, Math.min(1.9, this.view.fov * Math.exp(e.deltaY * 0.0012)));
      this.draw();
    }, { passive: false });
  }
}
