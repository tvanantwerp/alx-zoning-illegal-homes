// Draws what the laser scan saw around a review item's buildings: a side view,
// a top view, and a 3D view to spin. The points file's format is described in
// alx_zoning_illegal_homes/review/points.py.

const COLORS = {
  0: "#a08c6c",                  // ground
  1: "#3c5a82",                  // roof
  2: "#6b6257",                  // other surfaces
  3: "rgba(63, 111, 99, 0.35)",  // the pulse went on through, as through leaves
};
const LINE_COLORS = { city: "#bf3a1e", scan: "#6b3fa0" };
const LOT_COLOR = "#1f1b16", NEIGHBOR_LOT_COLOR = "#8a8074", OTHER_BUILDING_COLOR = "#8a8074";
const SOURCE_WORDS = { city: "City", scan: "Scan" };

export function decode(file) {
  const count = file.points.length / 4;
  const x = new Float32Array(count), y = new Float32Array(count), z = new Float32Array(count);
  const code = new Uint8Array(count);
  for (let i = 0; i < count; i++) {
    x[i] = file.points[4 * i] / 10;
    y[i] = file.points[4 * i + 1] / 10;
    z[i] = file.points[4 * i + 2] / 10;
    code[i] = file.points[4 * i + 3];
  }
  return { count, x, y, z, code };
}

export function sideCoordinates(decoded, angleDegrees) {
  const a = (angleDegrees * Math.PI) / 180;
  const u = new Float32Array(decoded.count);
  for (let i = 0; i < decoded.count; i++) u[i] = decoded.x[i] * Math.cos(a) + decoded.y[i] * Math.sin(a);
  return { u, z: decoded.z };
}

// How far beside the building the side view reaches, and how far above the
// highest height line it shows, in feet.
const SLICE_REACH = 3;
const HEADROOM = 10;

/**
 * The side view's points: only those within SLICE_REACH of the building's
 * footprint across its long side, so trees off to the side don't crowd it.
 * `top` is where the view stops, and `tallest` the highest point, which may
 * be above it.
 */
export function sideView(file) {
  const decoded = decode(file);
  const a = (file.angle * Math.PI) / 180;
  const across = (x, y) => -x * Math.sin(a) + y * Math.cos(a);
  const corners = file.outlines.flat().map(([x, y]) => across(x / 10, y / 10));
  const [low, high] = corners.length ? range(corners) : [-Infinity, Infinity];
  const { u } = sideCoordinates(decoded, file.angle);
  const keep = [];
  for (let i = 0; i < decoded.count; i++) {
    const v = across(decoded.x[i], decoded.y[i]);
    if (v >= low - SLICE_REACH && v <= high + SLICE_REACH) keep.push(i);
  }
  const lines = heightLines(file);
  const [, tallest] = range(keep.map((i) => decoded.z[i]), [0]);
  const top = Math.max(10, ...lines.map((line) => line.height)) + HEADROOM;
  return {
    count: keep.length,
    u: Float32Array.from(keep, (i) => u[i]),
    z: Float32Array.from(keep, (i) => decoded.z[i]),
    code: Uint8Array.from(keep, (i) => decoded.code[i]),
    top: Math.min(top, Math.max(tallest, 10)),
    tallest: Math.round(tallest * 10) / 10,
    lines,
  };
}

export function pointColor(code) {
  return COLORS[code] ?? COLORS[2];
}

export function heightLines(file) {
  const several = file.buildings.length > 1;
  return file.buildings.flatMap((building, index) =>
    ["city", "scan"].filter((source) => building[source] != null).map((source) => ({
      label: `${SOURCE_WORDS[source]} ${Math.round(building[source] * 10) / 10} ft` +
             (several ? ` (building ${index + 1})` : ""),
      height: building[source],
      source,
    })));
}

const SOURCE_KEYS = { "City's data": "city", "Laser scan": "scan" };
const GARAGE_RULE = "Accessory building height";

/** The height rules that bear on a row: a garage's own rule on a garage row,
 * and the home's rules otherwise, whose limits the home is held to. */
export function rowRules(item, rows = []) {
  const garage = item.kind?.includes("garage");
  return rows.filter((row) => (row.name === GARAGE_RULE) === Boolean(garage));
}

/** One line per source at the height the rules measure, which for a sloped
 * roof is halfway between the eaves and the peak (section 2-154). */
export function checkedLines(item) {
  return Object.entries(item.checked ?? {}).flatMap(([source, rows]) => {
    const main = rowRules(item, rows)[0];
    const key = SOURCE_KEYS[source];
    if (!main || !key) return [];
    return [{ label: `rules ${main.measured} ft`,
              height: main.measured, source: key }];
  });
}

export function noPoints(file) {
  return file.points.length ? null : "The scan has no points here.";
}

function range(values, extra = []) {
  let low = Infinity, high = -Infinity;
  for (const v of values) { if (v < low) low = v; if (v > high) high = v; }
  for (const v of extra) { if (v < low) low = v; if (v > high) high = v; }
  return low === Infinity ? [0, 1] : [low, high];
}

function setUp(canvas) {
  const scale = window.devicePixelRatio || 1;
  const { width, height } = canvas.getBoundingClientRect();
  canvas.width = width * scale;
  canvas.height = height * scale;
  const context = canvas.getContext("2d");
  context.scale(scale, scale);
  return { context, width, height };
}

/** The page's text color, so lot lines show in light and dark mode alike. */
function ink(canvas) {
  return getComputedStyle(canvas).getPropertyValue("--ink").trim() || LOT_COLOR;
}

function note(context, width, height, text) {
  context.fillStyle = "#6b6257";
  context.font = "12px Georgia, serif";
  context.textAlign = "center";
  context.fillText(text, width / 2, height / 2);
}

export function drawSide(canvas, file, item = {}) {
  const { context, width, height } = setUp(canvas);
  const view = sideView(file);
  const pad = 6;
  const [uLow, uHigh] = range(view.u, [-10, 10]);
  const checked = checkedLines(item);
  const zLow = -2, zHigh = Math.max(view.top, ...[...view.lines, ...checked].map((l) => l.height + 3));
  const scale = Math.min((width - 2 * pad) / (uHigh - uLow), (height - 2 * pad - 10) / (zHigh - zLow));
  const px = (value) => pad + (value - uLow) * scale;
  const py = (value) => height - pad - (value - zLow) * scale;
  for (let i = 0; i < view.count; i++) {
    if (view.z[i] > zHigh) continue;
    context.fillStyle = pointColor(view.code[i]);
    context.fillRect(px(view.u[i]) - 1, py(view.z[i]) - 1, 2, 2);
  }
  context.strokeStyle = "#a08c6c";
  context.beginPath(); context.moveTo(0, py(0)); context.lineTo(width, py(0)); context.stroke();
  context.font = "11px Georgia, serif";
  view.lines.forEach((line, index) => {
    context.strokeStyle = context.fillStyle = LINE_COLORS[line.source];
    context.setLineDash([4, 3]);
    context.beginPath(); context.moveTo(0, py(line.height)); context.lineTo(width, py(line.height)); context.stroke();
    context.setLineDash([]);
    context.textAlign = index % 2 ? "right" : "left";
    context.fillText(line.label, index % 2 ? width - 3 : 3, py(line.height) - 3);
  });
  // Each source's peak is labeled on its own side (city left, scan right), so
  // its rules line is labeled on the other.
  checked.forEach((line) => {
    const right = line.source === "city";
    context.strokeStyle = context.fillStyle = LINE_COLORS[line.source];
    context.lineWidth = 1;
    context.beginPath(); context.moveTo(0, py(line.height)); context.lineTo(width, py(line.height)); context.stroke();
    context.font = "10px Georgia, serif";
    context.textAlign = right ? "right" : "left";
    context.fillText(line.label, right ? width - 3 : 3, py(line.height) + 11);
  });
  context.font = "11px Georgia, serif";
  for (const mark of file.lot_marks ?? []) {
    if (mark < uLow || mark > uHigh) continue;
    context.strokeStyle = context.fillStyle = ink(canvas);
    context.setLineDash([2, 2]);
    context.beginPath(); context.moveTo(px(mark), py(0)); context.lineTo(px(mark), 12); context.stroke();
    context.setLineDash([]);
    context.textAlign = "center";
    context.fillText("lot line", px(mark), 22);
  }
  if (view.tallest > zHigh) {
    context.fillStyle = "#6b6257";
    context.textAlign = "right";
    context.fillText(`▲ points up to ${view.tallest} ft`, width - 3, 11);
  }
  const empty = noPoints(file);
  if (empty) note(context, width, height, empty);
}

export function drawTop(canvas, file) {
  const { context, width, height } = setUp(canvas);
  const decoded = decode(file);
  const corners = file.outlines.flat().map(([x, y]) => [x / 10, y / 10]);
  const [xLow, xHigh] = range(decoded.x, corners.map((c) => c[0]));
  const [yLow, yHigh] = range(decoded.y, corners.map((c) => c[1]));
  const pad = 6;
  const scale = Math.min((width - 2 * pad) / (xHigh - xLow || 1), (height - 2 * pad) / (yHigh - yLow || 1));
  const px = (value) => pad + (value - xLow) * scale;
  const py = (value) => height - pad - (value - yLow) * scale;
  const [, zHigh] = range(decoded.z, [1]);
  for (let i = 0; i < decoded.count; i++) {
    const code = decoded.code[i];
    if (code === 0) context.fillStyle = "#d9cfbd";
    else {
      // Higher points are darker.
      const share = Math.max(0, Math.min(1, decoded.z[i] / zHigh));
      const alpha = code === 3 ? 0.35 : 1;
      context.fillStyle = `rgba(${Math.round(210 - 160 * share)}, ${Math.round(200 - 130 * share)}, ${Math.round(180 - 60 * share)}, ${alpha})`;
    }
    context.fillRect(px(decoded.x[i]) - 0.75, py(decoded.y[i]) - 0.75, 1.5, 1.5);
  }
  const trace = (ring) => {
    context.beginPath();
    ring.forEach(([x, y], index) => (index ? context.lineTo : context.moveTo).call(context, px(x / 10), py(y / 10)));
    context.closePath();
  };
  context.lineWidth = 1;
  context.strokeStyle = OTHER_BUILDING_COLOR;
  for (const other of file.others ?? []) { trace(other.ring); context.stroke(); }
  for (const lot of [...(file.lots ?? [])].sort((a, b) => a.this - b.this)) {
    context.strokeStyle = lot.this ? ink(canvas) : NEIGHBOR_LOT_COLOR;
    context.lineWidth = lot.this ? 2 : 1;
    context.setLineDash(lot.this ? [] : [3, 2]);
    trace(lot.ring); context.stroke();
  }
  context.setLineDash([]);
  context.strokeStyle = LINE_COLORS.city;
  context.lineWidth = 1.5;
  for (const ring of file.outlines) {
    context.beginPath();
    ring.forEach(([x, y], index) => (index ? context.lineTo : context.moveTo).call(context, px(x / 10), py(y / 10)));
    context.closePath();
    context.stroke();
  }
  const empty = noPoints(file);
  if (empty) note(context, width, height, empty);
}

/** Opens a 3D view of the points in `container`. Returns a function that closes it. */
export async function open3D(container, file) {
  const THREE = await import("three");
  const { OrbitControls } = await import("three/addons/controls/OrbitControls.js");
  const decoded = decode(file);
  const { width, height } = container.getBoundingClientRect();
  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#fffdf9");
  const camera = new THREE.PerspectiveCamera(45, width / height, 0.5, 2000);
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(window.devicePixelRatio || 1);
  renderer.setSize(width, height);
  container.replaceChildren(renderer.domElement);

  // The scan's x and y lie flat, and its height points up.
  const positions = new Float32Array(decoded.count * 3);
  const colors = new Float32Array(decoded.count * 3);
  const color = new THREE.Color();
  for (let i = 0; i < decoded.count; i++) {
    positions.set([decoded.x[i], decoded.z[i], -decoded.y[i]], 3 * i);
    color.set(pointColor(decoded.code[i]).startsWith("rgba") ? "#9fc1b6" : pointColor(decoded.code[i]));
    colors.set([color.r, color.g, color.b], 3 * i);
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  scene.add(new THREE.Points(geometry, new THREE.PointsMaterial({ size: 0.6, vertexColors: true })));

  const rings = (height, hue) => {
    for (const ring of file.outlines) {
      const corners = ring.map(([x, y]) => new THREE.Vector3(x / 10, height, -y / 10));
      scene.add(new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(corners),
                                   new THREE.LineBasicMaterial({ color: hue })));
    }
  };
  rings(0, "#a08c6c");
  const loop = (ring, height, hue) => scene.add(new THREE.LineLoop(
    new THREE.BufferGeometry().setFromPoints(ring.map(([x, y]) => new THREE.Vector3(x / 10, height, -y / 10))),
    new THREE.LineBasicMaterial({ color: hue })));
  for (const lot of file.lots ?? []) loop(lot.ring, 0.05, lot.this ? LOT_COLOR : NEIGHBOR_LOT_COLOR);
  for (const other of file.others ?? []) {
    if (other.height == null) continue;
    // The city's height is measured from the ground around this item, which
    // is close enough for a building nearby.
    loop(other.ring, 0, OTHER_BUILDING_COLOR);
    loop(other.ring, other.height, OTHER_BUILDING_COLOR);
    const edges = other.ring.flatMap(([x, y]) => [new THREE.Vector3(x / 10, 0, -y / 10), new THREE.Vector3(x / 10, other.height, -y / 10)]);
    scene.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(edges),
                                     new THREE.LineBasicMaterial({ color: OTHER_BUILDING_COLOR })));
  }
  // The item's own buildings get walls too, up to the city's height.
  file.buildings.forEach((building, index) => {
    const ring = file.outlines[index];
    if (!ring || building.city == null) return;
    const edges = ring.flatMap(([x, y]) => [new THREE.Vector3(x / 10, 0, -y / 10), new THREE.Vector3(x / 10, building.city, -y / 10)]);
    scene.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(edges),
                                     new THREE.LineBasicMaterial({ color: LINE_COLORS.city })));
  });
  for (const line of heightLines(file)) rings(line.height, LINE_COLORS[line.source]);

  const [, zHigh] = range(decoded.z, [10]);
  camera.position.set(40, zHigh + 30, 60);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, zHigh / 3, 0);
  controls.update();
  let running = true;
  const frame = () => { if (!running) return; controls.update(); renderer.render(scene, camera); requestAnimationFrame(frame); };
  frame();
  return () => { running = false; controls.dispose(); renderer.dispose(); geometry.dispose(); container.replaceChildren(); };
}
