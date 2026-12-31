import * as T from 'three';

// One offscreen renderer for every page and parts list. Copy to static pictures
// immediately so a long manual doesn't allocate a WebGL context for each step.
let renderer;
const edges = new WeakMap();
const ink = new T.LineBasicMaterial({ color: 0x1b303f });
function paper(color) {
  return new T.MeshLambertMaterial({
    color,
    side: T.DoubleSide,
    polygonOffset: true,
    polygonOffsetFactor: 1,
    polygonOffsetUnits: 1,
  });
}
const neutral = paper(0xe0e7eb),
  accent = paper(0x44d3bf);
function outline(geometry) {
  if (!edges.has(geometry)) {
    const lines = new T.EdgesGeometry(geometry, 25);
    edges.set(geometry, lines);
    geometry.addEventListener('dispose', () => lines.dispose());
  }
  return edges.get(geometry);
}
const center = (box) => box.getCenter(new T.Vector3());
const size = (box) => box.getSize(new T.Vector3());
// Entry is a starting face in CAD coordinates. glTF uses (x, z, -y).
const faces = {
  '+X': ['x', 1],
  '-X': ['x', -1],
  '+Y': ['z', -1],
  '-Y': ['z', 1],
  '+Z': ['y', 1],
  '-Z': ['y', -1],
};
function approach(boxes, added, face) {
  const moves = new Map();
  if (!faces[face] || !added.size || added.size > 64) return moves;
  const [axis, sign] = faces[face];
  const other = ['x', 'y', 'z'].filter((k) => k !== axis);
  const base = [...boxes].filter(([id]) => !added.has(id)).map(([, b]) => b);
  if (!base.length) return moves;
  const gap = Math.max(...base.map((b) => Math.max(...size(b).toArray()))) * 0.22;
  const occupied = [];
  for (const id of added) {
    const box = boxes.get(id);
    const overlaps = (b) => other.every((k) => box.max[k] > b.min[k] && box.min[k] < b.max[k]);
    const contacts = base.filter(overlaps);
    if (!contacts.length) continue;
    const low = Math.min(...contacts.map((b) => b.min[axis])),
      high = Math.max(...contacts.map((b) => b.max[axis]));
    if (box.min[axis] > high + gap * 0.1 || box.max[axis] < low - gap * 0.1) continue;
    const target = center(box);
    target[axis] = sign > 0 ? high : low;
    const start = target.clone();
    const blockers = occupied.filter(overlaps);
    start[axis] =
      sign > 0
        ? Math.max(high, ...blockers.map((b) => b.max[axis])) + gap
        : Math.min(low, ...blockers.map((b) => b.min[axis])) - gap;
    const offset = new T.Vector3();
    offset[axis] = start[axis] - (sign > 0 ? box.min : box.max)[axis];
    occupied.push(box.clone().translate(offset));
    // Mark the near edge of each receiving face on wide, multi-point fits.
    // These are projection guides, not inferred holes or fasteners.
    const marks = [];
    if (contacts.length > 1 && contacts.length <= 4) {
      for (const contact of contacts) {
        if (Math.abs((sign > 0 ? contact.max : contact.min)[axis] - target[axis]) > gap * 0.1)
          continue;
        const mark = target.clone();
        for (const k of other) {
          const lo = Math.max(box.min[k], contact.min[k]);
          const hi = Math.min(box.max[k], contact.max[k]);
          mark[k] = hi - lo > gap ? hi : (lo + hi) / 2;
        }
        marks.push(mark);
      }
    }
    moves.set(id, { offset, start, target, marks });
  }
  return moves;
}
function arrow(ctx, camera, { start, target, marks }) {
  const { width: w, height: h } = ctx.canvas;
  const point = (v) => {
    const p = v.clone().project(camera);
    return new T.Vector2(((p.x + 1) * w) / 2, ((1 - p.y) * h) / 2);
  };
  const a = point(start),
    b = point(target),
    d = b.clone().sub(a);
  const r = Math.min(h * 0.035, d.length() * 0.24);
  if (r < 1) return;
  ctx.save();
  if (h > 200 && marks.length > 1) {
    ctx.setLineDash([r * 0.42, r * 0.24]);
    ctx.lineWidth = Math.max(2, r * 0.12);
    ctx.strokeStyle = '#244555';
    for (const mark of marks) {
      const p = point(mark);
      ctx.beginPath();
      ctx.moveTo(p.x - d.x, p.y - d.y);
      ctx.lineTo(p.x, p.y);
      ctx.stroke();
    }
    ctx.setLineDash([]);
  }
  ctx.translate(b.x, b.y);
  ctx.rotate(d.angle());
  ctx.beginPath();
  ctx.moveTo(-d.length(), -r * 0.23);
  ctx.lineTo(-r * 1.4, -r * 0.23);
  ctx.lineTo(-r * 1.4, -r * 0.82);
  ctx.lineTo(0, 0);
  ctx.lineTo(-r * 1.4, r * 0.82);
  ctx.lineTo(-r * 1.4, r * 0.23);
  ctx.lineTo(-d.length(), r * 0.23);
  ctx.closePath();
  ctx.lineJoin = 'round';
  ctx.strokeStyle = '#fff';
  ctx.lineWidth = r * 0.38;
  ctx.stroke();
  ctx.fillStyle = '#102c39';
  ctx.fill();
  ctx.restore();
}

// CAD XYZ maps to viewer X,Z,-Y. Use the displayed bounds after separation,
// so the pointer follows the named copy in both the fitted and exploded views.
function labelFeatures(ctx, camera, boxes, marks, underside) {
  const { width, height } = ctx.canvas,
    r = height * 0.036;
  const points = [];
  for (const [index, mark] of marks.entries()) {
    const box = boxes.get(mark.occurrence);
    if (!box) continue;
    const [x, y, z] = mark.anchor ?? [0.5, 0.5, 0.5];
    const local = new T.Vector3(x, underside ? 1 - z : z, underside ? y : 1 - y);
    const pos = local.multiply(size(box)).add(box.min).project(camera);
    points.push({ x: ((1 + pos.x) * width) / 2, y: ((1 - pos.y) * height) / 2, n: index + 1 });
  }
  points.sort((a, b) => a.y - b.y);
  ctx.save();
  for (const [index, p] of points.entries()) {
    const startX = p.x < width / 2 ? 1.6 * r : width - 1.6 * r;
    const startY = ((index + 1) * height) / (points.length + 1);
    ctx.save();
    ctx.translate(p.x, p.y);
    const dx = startX - p.x,
      dy = startY - p.y;
    ctx.rotate(Math.atan2(dy, dx));
    ctx.lineJoin = 'round';
    ctx.strokeStyle = '#fff';
    ctx.fillStyle = '#b8390e';
    ctx.lineWidth = 5;
    const len = Math.hypot(dx, dy);
    ctx.beginPath();
    ctx.moveTo(0, 0);
    for (const [x, y] of [
      [r, -0.5 * r],
      [r, -4],
      [len, -4],
      [len, 4],
      [r, 4],
      [r, 0.5 * r],
    ])
      ctx.lineTo(x, y);
    ctx.closePath();
    ctx.stroke();
    ctx.fill();
    ctx.restore();
    ctx.fillStyle = '#b8390e';
    ctx.strokeStyle = '#fff';
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.arc(startX, startY, r, 0, 2 * Math.PI);
    ctx.fill();
    ctx.stroke();
    ctx.font = 'bold ' + Math.round(1.3 * r) + 'px Segoe UI';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = '#fff';
    ctx.fillText(String(p.n), startX, startY);
  }
  ctx.restore();
  ctx.canvas.dataset.callouts = points.length;
}

export function guideDrawings(parts, underside = false) {
  // Half-turn about CAD X. Transform approach vectors with the parts.
  const turn = new T.Matrix4().makeScale(1, -1, -1);
  const byId = new Map();
  for (const part of parts) {
    if (!byId.has(part.id)) byId.set(part.id, []);
    byId
      .get(part.id)
      .push(underside ? { ...part, matrix: turn.clone().multiply(part.matrix) } : part);
  }
  return function draw(canvas, page, width, height) {
    const boxes = new Map(),
      added = new Set(page.added);
    for (const id of page.visible) {
      // Never substitute an unrelated assembly for missing geometry.
      if (!byId.has(id)) return false;
      const bounds = new T.Box3();
      for (const { geometry, matrix } of byId.get(id)) {
        if (!geometry.boundingBox) geometry.computeBoundingBox();
        bounds.union(geometry.boundingBox.clone().applyMatrix4(matrix));
      }
      boxes.set(id, bounds);
    }
    if (!boxes.size) return false;
    let face = page.insert_from;
    if (underside && face && face[1] !== 'X') face = (face[0] === '+' ? '-' : '+') + face[1];
    const moves = approach(boxes, added, face);
    const scene = new T.Scene(),
      frame = new T.Box3();
    scene.background = new T.Color(0xfafcfd);
    const sun = new T.DirectionalLight(0xffffff, 2.1);
    sun.position.set(-2, 5, 3);
    scene.add(sun, new T.HemisphereLight(0xffffff, 0xc5d1de, 1.65));
    for (const [id, box] of boxes) {
      const move = moves.get(id);
      frame.union(move ? box.translate(move.offset) : box);
      for (const { geometry, matrix } of byId.get(id)) {
        const mesh = new T.Mesh(geometry, added.has(id) ? accent : neutral);
        mesh.applyMatrix4(matrix);
        if (move) mesh.position.add(move.offset);
        if (!page.thumbnail) mesh.add(new T.LineSegments(outline(geometry), ink));
        scene.add(mesh);
      }
    }
    for (const point of page.motion || []) frame.expandByPoint(new T.Vector3(...point));
    const radius = size(frame).length() || 1;
    const camera = new T.OrthographicCamera(-1, 1, 1, -1, radius * 0.01, radius * 6);
    const direction = new T.Vector3(0.58, 0.56, 1);
    const extent = size(frame);
    if (page.thumbnail && extent.y < Math.max(extent.x, extent.z) * 0.25)
      direction.set(0.43, 1.45, 0.8);
    if (faces[page.insert_from]?.[0] === 'z') direction.x = 1.4;
    camera.position.copy(center(frame)).addScaledVector(direction.normalize(), radius * 3);
    camera.lookAt(center(frame));
    camera.updateMatrixWorld();
    const fit = size(frame.applyMatrix4(camera.matrixWorldInverse));
    const scale =
      Math.max(fit.x / (page.callouts?.length ? width * 0.81 : width), fit.y / height) * 0.57;
    camera.right = width * scale;
    camera.left = -camera.right;
    camera.top = height * scale;
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    renderer ??= new T.WebGLRenderer({ antialias: true });
    renderer.setSize(width, height, false);
    renderer.render(scene, camera);
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(renderer.domElement, 0, 0);
    for (const move of moves.values()) arrow(ctx, camera, move);
    if (page.motion)
      arrow(ctx, camera, {
        start: new T.Vector3(...page.motion[0]),
        target: new T.Vector3(...page.motion[1]),
        marks: [],
      });
    labelFeatures(ctx, camera, boxes, page.callouts ?? [], underside);
    canvas.dataset.parts = JSON.stringify([...boxes.keys()]);
    canvas.dataset.arrows = moves.size;
    return true;
  };
}

// Concept sketches use the same unitless scene supplied to the native reader.
// Never expose a sketch to CAD selection, measurements or export.
export function conceptDrawing(canvas, view) {
  const parts = view.parts.map((part, id) => {
    let geometry;
    switch (part.shape) {
      case 'sphere':
        geometry = new T.SphereGeometry(0.5, 24, 12);
        break;
      case 'ring':
        geometry = new T.TorusGeometry(0.39, 0.11, 12, 32)
          .rotateX(Math.PI / 2)
          .scale(1, 1 / 0.22, 1);
        break;
      case 'capsule':
        geometry = new T.CapsuleGeometry(0.25, 0.5, 6, 20).scale(2, 1, 2);
        break;
      case 'wheel':
      case 'cylinder':
        geometry = new T.CylinderGeometry(0.5, 0.5, 1, 32);
        break;
      default:
        geometry = new T.BoxGeometry(1, 1, 1);
    }
    const rotation = new T.Euler(...(part.rotation || [0, 0, 0]).map(T.MathUtils.degToRad));
    const home = new T.Matrix4().compose(
      new T.Vector3(...part.center),
      new T.Quaternion().setFromEuler(rotation),
      new T.Vector3(...part.size),
    );
    return { id, geometry, home, matrix: home.clone() };
  });
  const draw = guideDrawings(parts);
  const visible = parts.map((p) => p.id),
    added = visible.filter((i) => ['contact', 'moving'].includes(view.parts[i].finish));
  function pose(percent) {
    for (const part of parts) part.matrix.copy(part.home);
    for (const m of view.sequence?.moves || []) {
      const t = Math.min(1, Math.max(0, (percent - m.start) / (m.end - m.start)));
      for (const i of m.parts) {
        const part = parts[i];
        const pivot = m.pivot
          ? new T.Vector3(...m.pivot)
          : new T.Vector3().setFromMatrixPosition(part.matrix);
        if (m.axis) {
          part.matrix.premultiply(new T.Matrix4().makeTranslation(-pivot.x, -pivot.y, -pivot.z));
          const axis = new T.Vector3();
          axis[m.axis] = 1;
          part.matrix.premultiply(
            new T.Matrix4().makeRotationAxis(axis, T.MathUtils.degToRad(m.degrees) * t),
          );
          part.matrix.premultiply(new T.Matrix4().makeTranslation(pivot.x, pivot.y, pivot.z));
        }
        if (m.travel)
          part.matrix.premultiply(new T.Matrix4().makeTranslation(...m.travel.map((v) => v * t)));
      }
    }
    draw(canvas, { visible, added, motion: view.motion }, 540, 310);
    for (const part of parts) part.geometry.dispose();
  }
  pose(0);
  return pose;
}
