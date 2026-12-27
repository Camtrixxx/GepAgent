const shape = await fetch("/static/districts.json").then((r) => r.json());
const colors = ["#e49618", "#0984cf"];
const bounds = [113.72, 22.38, 114.66, 22.89];
const names = {
  龙岗区: [114.22, 22.71],
  南山区: [113.95, 22.57],
  福田区: [114.05, 22.54],
  罗湖区: [114.14, 22.574],
  宝安区: [113.86, 22.665],
  盐田区: [114.27, 22.593],
  龙华区: [114.044, 22.674],
  光明区: [113.945, 22.77],
  坪山区: [114.35, 22.695],
  大鹏新区: [114.48, 22.56],
};
const money = (n) =>
  (n * 10000).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
export function drawMap(canvas, points, layer, city, mini = false) {
  const ctx = canvas.getContext("2d");
  let zoom = 1,
    dx = 0,
    dy = 0,
    drag,
    rendered = [];
  const tip = canvas.parentElement.querySelector(".tooltip");
  const extent = city
    ? bounds
    : [
        Math.min(...points.map((p) => p[0])) - 0.02,
        Math.min(...points.map((p) => p[1])) - 0.02,
        Math.max(...points.map((p) => p[0])) + 0.02,
        Math.max(...points.map((p) => p[1])) + 0.02,
      ];
  const [w, s, e, n] = extent;
  const cos = Math.cos(((s + n) * Math.PI) / 360);
  const max = [2, 3].map((i) => Math.max(1e-10, ...points.map((p) => p[i])));
  function render() {
    const { clientWidth: width, clientHeight: height } = canvas;
    if (!width || !height) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = width * ratio;
    canvas.height = height * ratio;
    ctx.scale(ratio, ratio);
    const scale =
      Math.min(width / ((e - w) * cos), height / (n - s)) *
      zoom *
      (mini ? 0.97 : 0.92);
    const pos = ([x, y]) => [
      width / 2 + dx + (x - (w + e) / 2) * scale * cos,
      height / 2 + dy - (y - (n + s) / 2) * scale,
    ];
    ctx.lineWidth = 1;
    if (city)
      for (const f of shape.features) {
        for (const rings of f.geometry.coordinates) {
          ctx.beginPath();
          for (const ring of rings) {
            ring.forEach((p, i) =>
              i ? ctx.lineTo(...pos(p)) : ctx.moveTo(...pos(p)),
            );
            ctx.closePath();
          }
          ctx.fillStyle = mini ? "#c4ded0" : "#d4e6da";
          ctx.fill("evenodd");
          ctx.strokeStyle = "#83afa2";
          ctx.stroke();
        }
      }
    rendered = [];
    const side = Math.max(mini ? 1.65 : 3, scale * 0.0029);
    for (const p of points) {
      const [x, y] = pos(p);
      if (x < -side || y < -side || x > width + side || y > height + side)
        continue;
      if ((layer && p[layer + 1] === 0) || p[2] + p[3] === 0) continue;
      rendered.push([x, y, p]);
      for (const j of [0, 1]) {
        if ((layer && layer !== j + 1) || !p[j + 2]) continue;
        ctx.globalAlpha = 0.46 + 0.54 * Math.sqrt(p[j + 2] / max[j]);
        ctx.fillStyle = colors[j];
        const split = !layer && p[2] && p[3];
        ctx.fillRect(
          x - side / 2 + (split ? (j * side) / 2 : 0),
          y - side / 2,
          split ? side / 2 : side,
          side,
        );
      }
    }
    ctx.globalAlpha = 1;
    ctx.textAlign = "center";
    ctx.lineJoin = "round";
    ctx.font = (mini ? "11" : "13") + "px sans-serif";
    if (city)
      for (const [name, p] of Object.entries(names)) {
        if (
          mini &&
          width < 500 &&
          !["宝安区", "龙岗区", "南山区", "大鹏新区", "坪山区"].includes(name)
        )
          continue;
        ctx.strokeStyle = "#f3faf6";
        ctx.lineWidth = 3;
        ctx.strokeText(name, ...pos(p));
        ctx.fillStyle = "#274a44";
        ctx.fillText(name, ...pos(p));
      }
  }
  function change(z, x = 0, y = 0) {
    const next = Math.max(1, Math.min(12, z));
    dx = ((dx - x) * next) / zoom + x;
    dy = ((dy - y) * next) / zoom + y;
    zoom = next;
    if (zoom === 1) dx = dy = 0;
    if (tip) tip.hidden = true;
    render();
  }
  if (!mini) {
    canvas.parentElement
      .querySelectorAll("[data-zoom]")
      .forEach(
        (b) => (b.onclick = () => change(zoom * Number(b.dataset.zoom))),
      );
    canvas.onwheel = (e) => {
      e.preventDefault();
      change(
        zoom * (e.deltaY < 0 ? 1.3 : 1 / 1.3),
        e.offsetX - canvas.clientWidth / 2,
        e.offsetY - canvas.clientHeight / 2,
      );
    };
    canvas.onpointerdown = (e) => {
      drag = [e.clientX - dx, e.clientY - dy];
      canvas.setPointerCapture(e.pointerId);
      show(e);
    };
    canvas.onpointerup = canvas.onpointercancel = () => (drag = null);
    canvas.onpointerleave = () => (tip.hidden = true);
    canvas.onpointermove = (e) => {
      if (drag && zoom > 1) {
        dx = e.clientX - drag[0];
        dy = e.clientY - drag[1];
        tip.hidden = true;
        render();
      } else show(e);
    };
    function show(e) {
      let found,
        d = Math.max(6, canvas.clientWidth * zoom * 0.0023);
      for (const [x, y, p] of rendered) {
        const dist = Math.hypot(x - e.offsetX, y - e.offsetY);
        if (dist < d) {
          d = dist;
          found = p;
        }
      }
      tip.hidden = !found;
      if (!found) return;
      const [x, y, a, b, cell] = found;
      tip.textContent =
        (cell ? cell + " · " : "") +
        x.toFixed(4) +
        "° E  " +
        y.toFixed(4) +
        "° N" +
        (layer !== 2 ? "\n农林牧渔产品  " + money(a) + " 万元" : "") +
        (layer !== 1 ? "\n水资源  " + money(b) + " 万元" : "");
      tip.style.top = Math.max(4, e.offsetY - 99) + "px";
      tip.style.left =
        Math.max(4, Math.min(canvas.clientWidth - 218, e.offsetX + 10)) + "px";
    }
  }
  const observer = new ResizeObserver(render);
  observer.observe(canvas);
  render();
  return () => observer.disconnect();
}
