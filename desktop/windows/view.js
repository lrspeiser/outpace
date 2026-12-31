import * as T from 'three';
import { OrbitControls } from './three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from './three/examples/jsm/loaders/GLTFLoader.js';

const decode = (data) => Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
async function step(a) {
  const stream = new Blob([decode(a.geometry)])
    .stream()
    .pipeThrough(new DecompressionStream('deflate'));
  const raw = await new Response(stream).arrayBuffer(),
    shapes = new Map(),
    group = new T.Group();
  for (const [key, [start, n, count]] of Object.entries(a.mesh.definitions)) {
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.BufferAttribute(new Float32Array(raw, start, n * 3), 3));
    g.setIndex(new T.BufferAttribute(new Uint32Array(raw, start + 12 * n, count), 1));
    g.computeVertexNormals();
    shapes.set(key, g);
  }
  for (const item of a.items) {
    const m = new T.Mesh(
      shapes.get(String(item.ref)),
      new T.MeshStandardMaterial({ color: 0x9fbad3, side: T.DoubleSide }),
    );
    m.applyMatrix4(new T.Matrix4().set(...item.matrix.flat()));
    m.position.add(new T.Vector3(...(a.offsets[item.id] || [0, 0, 0])));
    m.name = item.name;
    m.userData.id = item.id;
    group.add(m);
  }
  group.rotation.x = -Math.PI / 2;
  return group;
}
export function viewer(node, onSelect) {
  const renderer = new T.WebGLRenderer({
    antialias: true,
    alpha: true,
    preserveDrawingBuffer: true,
  });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  node.append(renderer.domElement);
  const scene = new T.Scene();
  let camera = new T.PerspectiveCamera(36, 1, 0.01, 1e6);
  let orbit = new OrbitControls(camera, renderer.domElement);
  const light = new T.DirectionalLight(0xfff8ef, 2.5);
  light.position.set(2, 5, 3);
  const fill = new T.DirectionalLight(0xc4e5ff, 2);
  fill.position.set(-2, 3, -4);
  scene.add(light, fill, new T.HemisphereLight(0xffffff, 0x9ab5db, 1.95));
  let root,
    parts = [],
    selected = null,
    wire = false,
    down;
  function render() {
    renderer.render(scene, camera);
  }
  orbit.addEventListener('change', render);
  function size() {
    if (!node.clientHeight) return;
    camera.aspect = node.clientWidth / node.clientHeight;
    if (camera.isOrthographicCamera) {
      camera.left = -camera.top * camera.aspect;
      camera.right = -camera.left;
    }
    camera.updateProjectionMatrix();
    renderer.setSize(node.clientWidth, node.clientHeight, false);
    render();
  }
  new ResizeObserver(size).observe(node);
  function fit(dir = [1, 0.76, 1.3]) {
    size();
    if (!parts.length) return;
    const bounds = new T.Box3().setFromObject(root),
      center = bounds.getCenter(new T.Vector3());
    const span = Math.max(0.01, bounds.getSize(new T.Vector3()).length());
    if (camera.isOrthographicCamera) {
      camera.zoom = 1;
      camera.top = (span * 0.56) / Math.min(1, camera.aspect);
      camera.bottom = -camera.top;
      camera.left = -camera.top * camera.aspect;
      camera.right = -camera.left;
    }
    camera.near = span * 0.0001;
    camera.far = span * 300;
    camera.updateProjectionMatrix();
    camera.position
      .copy(center)
      .addScaledVector(
        new T.Vector3(...dir).normalize(),
        (span * 1.7) / Math.min(camera.aspect, 1),
      );
    orbit.target.copy(center);
    orbit.update();
    render();
  }
  function pick(m) {
    selected = m || null;
    for (const p of parts) p.material.emissive?.set(p === m ? 0x087d6d : 0);
    const box = new T.Box3().setFromObject(m || root).getSize(new T.Vector3());
    onSelect(
      m?.userData.id || m?.userData.path || m?.name,
      m?.name,
      [box.x, box.z, box.y].map((x) => +x.toFixed(2)).join(' × '),
    );
    render();
  }
  node.onpointerdown = (e) => (down = [e.clientX, e.clientY]);
  node.onpointerup = (e) => {
    if (!root || !down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return;
    const rect = node.getBoundingClientRect(),
      ray = new T.Raycaster();
    ray.setFromCamera(
      {
        x: (2 * (e.clientX - rect.x)) / rect.width - 1,
        y: 1 - (2 * (e.clientY - rect.y)) / rect.height,
      },
      camera,
    );
    pick(
      ray.intersectObjects(
        parts.filter((m) => m.visible),
        false,
      )[0]?.object,
    );
  };
  let generation = 0;
  async function load(doc, keepCamera = false) {
    const version = ++generation;
    let next;
    if (root) scene.remove(root);
    for (const m of parts) {
      m.geometry.dispose();
      m.material.dispose();
    }
    parts = [];
    selected = null;
    root = null;
    wire = false;
    renderer.clippingPlanes = [];
    render();
    if (doc.assembly) next = await step(doc.assembly);
    else if (doc.view?.glb) {
      next = await loadModel(doc.view.glb);
      next.scale.multiplyScalar(1000);
    } else return;
    if (generation !== version) return;
    root = next;
    scene.add(root);
    root.updateMatrixWorld(true);
    const center = new T.Box3().setFromObject(root).getCenter(new T.Vector3());
    root.traverse((m) => {
      if (!m.isMesh) return;
      m.material = m.material.clone();
      m.material.metalness = 0.12;
      m.originalColor = m.material.color.clone();
      m.base = m.position.clone();
      // The manual always uses the saved assembly, even after a pose or explode.
      m.assembled = m.matrixWorld.clone();
      const local = (v) => m.parent.worldToLocal(v.clone());
      m.travel = local(new T.Box3().setFromObject(m).getCenter(new T.Vector3())).sub(local(center));
      parts.push(m);
    });
    if (!keepCamera) fit();
    pick(null);
  }
  function key(part) {
    const { id, path, name } = part.userData;
    return id || (Array.isArray(path) ? path.at(-1) : path) || name || part.name;
  }
  function style(value) {
    if (value.projection) {
      orbit.dispose();
      camera =
        value.projection === 'parallel'
          ? new T.OrthographicCamera(-1, 1, 1, -1, 0.01, 1e6)
          : new T.PerspectiveCamera(36, 1, 0.01, 1e6);
      orbit = new OrbitControls(camera, renderer.domElement);
      orbit.addEventListener('change', render);
    }
    if (value.section) {
      const sec = value.section;
      if (sec === 'off') renderer.clippingPlanes = [];
      else {
        const dir = sec.keep === 'upper' ? 1 : -1;
        const axis = new T.Vector3(
          ...{ x: [1, 0, 0], y: [0, 0, -1], z: [0, 1, 0] }[sec.axis],
        ).multiplyScalar(dir);
        renderer.clippingPlanes = [new T.Plane(axis, -sec.at_mm * dir)];
      }
    }
    if (value.display) wire = value.display === 'wireframe';
    parts.forEach((part, i) => {
      if (value.hidden) part.visible = !value.hidden.includes(key(part));
      part.material.wireframe = wire;
      if (value.part_colors) {
        if (value.part_colors === 'Original colors') part.material.color.copy(part.originalColor);
        else
          part.material.color.setHSL(
            (i * 0.61803) % 1,
            value.part_colors === 'Muted contrast' ? 0.2 : 0.6,
            0.57,
          );
      }
    });
    if (value.projection || value.preset)
      fit({ top: [0, 1, 0.00001], right: [1, 0, 0], front: [0, 0, 1] }[value.preset]);
    render();
  }
  function pose(frame) {
    let count = 0;
    root?.traverse((m) => {
      const data = frame.poses[key(m)];
      if (!data?.rotation) return;
      const [a, b, c] = data.rotation,
        [x, y, z] = data.origin;
      const matrix = new T.Matrix4().set(...a, x, ...b, y, ...c, z, 0, 0, 0, 1);
      matrix.decompose(m.position, m.quaternion, m.scale);
      if (m.isMesh) m.base = m.position.clone();
      count++;
    });
    render();
    return count;
  }
  return {
    load,
    style,
    pose,
    fit,
    count: () => parts.length,
    guideParts: () => parts.map((m) => ({ id: key(m), geometry: m.geometry, matrix: m.assembled })),
    wire() {
      wire = !wire;
      for (const m of parts) m.material.wireframe = wire;
      render();
    },
    hide() {
      if (selected) selected.visible = false;
      else parts.forEach((m) => (m.visible = true));
      pick(null);
    },
    explode(f) {
      for (const m of parts) m.position.copy(m.base).addScaledVector(m.travel, f);
      render();
    },
    highlight(ids, visible) {
      const match = (part, list) =>
        list.some((id) =>
          [key(part), part.name, part.userData.path, part.userData.id].includes(id),
        );
      const isolate = visible && parts.some((part) => match(part, visible));
      for (const part of parts) {
        part.visible = !isolate || match(part, visible);
        part.material.emissive?.set(match(part, ids) ? 0x087d6d : 0);
      }
      render();
    },
    select(id) {
      pick(parts.find((p) => p.userData.id === id || p.name === id));
    },
    pixels() {
      const gl = renderer.getContext(),
        w = gl.drawingBufferWidth,
        h = gl.drawingBufferHeight;
      const buf = new Uint8Array(w * h * 4);
      render();
      gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, buf);
      let n = 0;
      for (let i = 3; i < buf.length; i += 4) if (buf[i]) n++;
      return n;
    },
  };
}

async function loadModel(glb) {
  const manager = new T.LoadingManager();
  manager.setURLModifier((url) => {
    if (!/^(data:|blob:)/i.test(url)) throw Error('External CAD resource blocked');
    return url;
  });
  return (await new GLTFLoader(manager).parseAsync(decode(glb).buffer, '')).scene;
}

export async function previewModel(glb, draw, assembly) {
  const model = assembly ? await step(assembly) : await loadModel(glb);
  model.updateMatrixWorld(true);
  const parts = [];
  model.traverse((m) => {
    if (m.isMesh) parts.push({ id: 'model', geometry: m.geometry, matrix: m.matrixWorld });
  });
  try {
    return draw(parts);
  } finally {
    model.traverse((m) => {
      if (!m.isMesh) return;
      m.geometry.dispose();
      for (const material of [m.material].flat()) material.dispose();
    });
  }
}
