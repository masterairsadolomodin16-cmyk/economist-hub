/**
 * The dimension landscape - the economy as a 3D surface.
 *
 * The eight economic dimensions are laid across the depth of the scene, time
 * runs along its width, and the height is the score.  The surface that joins
 * them is the economy's own shape: where it bulges, the economy is broad;
 * where it pinches, one dimension is carrying the reading and the rest are
 * not.  Each dimension also carries a tube along its own path, so a single
 * dimension can be followed through time.
 *
 * The scene is built from the **recomputed** history - the engine applied to
 * the stored observations as they stood on each date - so the landscape is the
 * same evidence the charts and the printed document carry.
 *
 * Rendering is plain three.js, the same renderer the instrument uses.
 */

/* The vendored bundle is addressed relative to this module, so the landscape
   loads the same way at the root of a host and inside a directory. */
import * as THREE from "../../static/vendor/three.module.js";
import { DIMENSIONS } from "./charts.js";

//: The world size of the scene.
const X_SPAN = 30;
const Z_SPAN = 13;
const Y_SPAN = 11;

//: The palette, matched to the terminal.
const INK = {
  grid: 0x1e293b,
  gridBright: 0x334155,
  now: 0x2dd4bf,
  text: 0x93a3b8,
  floor: 0x0b1220,
};

/**
 * Build the landscape inside a container.
 *
 * @param {HTMLElement} container the element that holds the scene
 * @param {Array} points the recomputed history
 * @returns {{dispose: Function, focus: Function}} the scene handle
 */
export function createLandscape(container, points) {
  if (!container || !points || points.length < 2) {
    return { dispose() {}, focus() {} };
  }

  const scene = new THREE.Scene();
  scene.fog = new THREE.Fog(0x070b14, 34, 78);

  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 400);
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  container.appendChild(renderer.domElement);

  const group = new THREE.Group();
  scene.add(group);

  /* ---------------------------------------------------------------------
     The geometry
     --------------------------------------------------------------------- */
  const dates = points.map((point) => point.date);
  const count = dates.length;
  const depth = DIMENSIONS.length;
  const timeAt = (index) => (count === 1 ? 0 : (index / (count - 1) - 0.5) * X_SPAN);
  const depthAt = (index) => (depth === 1 ? 0 : (index / (depth - 1) - 0.5) * Z_SPAN);
  const heightAt = (score) => (Math.max(0, Math.min(100, Number(score) || 0)) / 100) * Y_SPAN;

  const scoreOf = (point, key) => {
    const value = (point.dimensions || {})[key];
    return typeof value === "number" ? value : null;
  };

  /* The curves: one per dimension.
     Each curve is an interpolating spline through that dimension's own
     monthly readings.  It is *centripetal*, so it cannot overshoot a sharp
     corner and invent a reading the engine did not produce - the uniform
     Catmull-Rom it replaces did exactly that, and the spikes it drew were
     the renderer, not the economy.

     The surface and the tubes are both built from these curves, so the skin
     and the paths can never disagree about where a dimension stood. */
  const curves = DIMENSIONS.map((dimension, d) => {
    const path = points.map((point, t) => {
      const score = scoreOf(point, dimension.key);
      return new THREE.Vector3(timeAt(t), heightAt(score === null ? 50 : score), depthAt(d));
    });
    return new THREE.CatmullRomCurve3(path, false, "centripetal");
  });

  /* The surface: the economy's own shape.  It is sampled several times
     between the monthly readings so the skin is a smooth landscape rather
     than a creased sheet of triangles. */
  const SUBSAMPLES = 4;
  const columns = (count - 1) * SUBSAMPLES + 1;
  const positions = [];
  const colours = [];
  const indices = [];
  for (let c = 0; c < columns; c += 1) {
    const u = c / (columns - 1);
    const x = timeAt(u * (count - 1));
    for (let d = 0; d < depth; d += 1) {
      const y = curves[d].getPoint(u).y;
      positions.push(x, y, depthAt(d));

      const base = new THREE.Color(DIMENSIONS[d].colour);
      const lift = 0.35 + (y / Y_SPAN) * 0.65;
      base.multiplyScalar(lift * 0.72);
      colours.push(base.r, base.g, base.b);
    }
  }
  for (let c = 0; c < columns - 1; c += 1) {
    for (let d = 0; d < depth - 1; d += 1) {
      const a = c * depth + d;
      const b = a + depth;
      indices.push(a, b, a + 1, b, b + 1, a + 1);
    }
  }
  const surfaceGeometry = new THREE.BufferGeometry();
  surfaceGeometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  surfaceGeometry.setAttribute("color", new THREE.Float32BufferAttribute(colours, 3));
  surfaceGeometry.setIndex(indices);
  surfaceGeometry.computeVertexNormals();

  const surface = new THREE.Mesh(
    surfaceGeometry,
    new THREE.MeshLambertMaterial({
      vertexColors: true,
      transparent: true,
      opacity: 0.42,
      side: THREE.DoubleSide,
      // The skin must never punch a hole in a path that rides across it.
      depthWrite: false,
    })
  );
  surface.renderOrder = 1;
  group.add(surface);

  /* The pick target: what the pointer reads. */
  const pick = new THREE.Mesh(
    surfaceGeometry,
    new THREE.MeshBasicMaterial({ visible: false })
  );
  group.add(pick);

  /* The tubes: one per dimension, so a single dimension can be followed.
     Each tube rides just above the skin it belongs to.  A tube that sat in
     the surface itself fought it for the depth buffer and broke into a
     dashed line; lifting it and making it opaque ends that. */
  const TUBE_LIFT = 0.13;
  DIMENSIONS.forEach((dimension, d) => {
    const tube = new THREE.Mesh(
      new THREE.TubeGeometry(curves[d], Math.min(240, Math.max(48, count * 4)), 0.105, 8, false),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(dimension.colour) })
    );
    tube.position.y = TUBE_LIFT;
    tube.renderOrder = 2;
    group.add(tube);
  });

  /* The floor and the grid. */
  const floor = new THREE.Mesh(
    new THREE.PlaneGeometry(X_SPAN * 1.06, Z_SPAN * 1.1),
    new THREE.MeshBasicMaterial({ color: INK.floor, transparent: true, opacity: 0.85 })
  );
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -0.02;
  group.add(floor);

  const gridMaterial = new THREE.LineBasicMaterial({ color: INK.grid, transparent: true, opacity: 0.85 });
  for (let step = 0; step <= 4; step += 1) {
    const y = (step / 4) * Y_SPAN;
    const geometry = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(-X_SPAN / 2, y, -Z_SPAN / 2),
      new THREE.Vector3(-X_SPAN / 2, y, Z_SPAN / 2),
      new THREE.Vector3(X_SPAN / 2, y, Z_SPAN / 2),
      new THREE.Vector3(X_SPAN / 2, y, -Z_SPAN / 2),
    ]);
    group.add(new THREE.LineLoop(geometry, gridMaterial));
  }
  const brightMaterial = new THREE.LineBasicMaterial({ color: INK.gridBright, transparent: true, opacity: 0.7 });
  for (let t = 0; t < count; t += 1) {
    if (t % Math.max(1, Math.round(count / 10)) !== 0 && t !== count - 1) continue;
    const x = timeAt(t);
    const geometry = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(x, 0, -Z_SPAN / 2),
      new THREE.Vector3(x, 0, Z_SPAN / 2),
    ]);
    group.add(new THREE.Line(geometry, brightMaterial));
  }

  /* The light of the room. */
  scene.add(new THREE.AmbientLight(0x8ea9c9, 0.75));
  const key = new THREE.DirectionalLight(0xffffff, 0.85);
  key.position.set(6, 14, 10);
  scene.add(key);
  const rim = new THREE.DirectionalLight(0x2dd4bf, 0.5);
  rim.position.set(-10, 6, -8);
  scene.add(rim);

  /* The "now" plane: the latest reading, standing in the scene. */
  const nowGeometry = new THREE.PlaneGeometry(Z_SPAN * 1.1, Y_SPAN);
  const nowPlane = new THREE.Mesh(
    nowGeometry,
    new THREE.MeshBasicMaterial({ color: INK.now, transparent: true, opacity: 0.07, side: THREE.DoubleSide })
  );
  nowPlane.rotation.y = Math.PI / 2;
  nowPlane.position.set(timeAt(count - 1), Y_SPAN / 2, 0);
  group.add(nowPlane);

  const nowEdge = new THREE.Line(
    new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(timeAt(count - 1), 0, -Z_SPAN / 2),
      new THREE.Vector3(timeAt(count - 1), Y_SPAN, -Z_SPAN / 2),
      new THREE.Vector3(timeAt(count - 1), Y_SPAN, Z_SPAN / 2),
      new THREE.Vector3(timeAt(count - 1), 0, Z_SPAN / 2),
    ]),
    new THREE.LineBasicMaterial({ color: INK.now, transparent: true, opacity: 0.5 })
  );
  group.add(nowEdge);

  /* ---------------------------------------------------------------------
     The camera
     ---------------------------------------------------------------------
     The scene sways rather than turns.  A camera that rotates through a
     full circle carries the axis labels with it - they sweep across the
     middle of the plot and over the data - so the drift is kept to a
     narrow band around the reading angle. */
  const DEFAULT_AZIMUTH = -0.62;
  const view = { azimuth: DEFAULT_AZIMUTH, elevation: 0.46, radius: 34 };
  const target = new THREE.Vector3(0, Y_SPAN * 0.32, 0);
  let swayStart = performance.now();

  function place() {
    const cos = Math.cos(view.elevation);
    camera.position.set(
      target.x + view.radius * cos * Math.sin(view.azimuth),
      target.y + view.radius * Math.sin(view.elevation),
      target.z + view.radius * cos * Math.cos(view.azimuth)
    );
    camera.lookAt(target);
  }
  place();

  /* ---------------------------------------------------------------------
     The labels
     --------------------------------------------------------------------- */
  const labels = [];
  function label(text, group, strong = false) {
    const node = document.createElement("div");
    node.className = `eh-scene-label${strong ? " is-strong" : ""}`;
    node.textContent = text;
    container.appendChild(node);
    const entry = { node, group, anchor: new THREE.Vector3(), x: 0, y: 0 };
    labels.push(entry);
    return entry;
  }

  const step = Math.max(1, Math.round(count / 6));
  for (let t = 0; t < count; t += step) {
    const entry = label(dates[t].slice(0, 7), "date");
    entry.anchor.set(timeAt(t), 0, Z_SPAN / 2 + 1.5);
  }
  DIMENSIONS.forEach((dimension, d) => {
    const entry = label(dimension.label, "dimension");
    entry.anchor.set(-X_SPAN / 2 - 1.3, 0, depthAt(d));
  });
  [0, 50, 100].forEach((score) => {
    const entry = label(String(score), "score", true);
    entry.anchor.set(X_SPAN / 2 + 1.5, heightAt(score), -Z_SPAN / 2 - 0.8);
  });

  function projectLabels() {
    const width = container.clientWidth || 1;
    const height = container.clientHeight || 1;
    labels.forEach((entry) => {
      const projected = entry.anchor.clone().project(camera);
      entry.x = (projected.x * 0.5 + 0.5) * width;
      entry.y = (-projected.y * 0.5 + 0.5) * height;
      entry.hidden = projected.z > 1;
    });

    // Labels on the same axis can crowd each other where the perspective
    // compresses the axis.  They are separated by a minimum gap instead of
    // being allowed to overlap - and a group that would run off the bottom
    // is lifted back into the frame, so the last label is never cut in half.
    const groups = { date: [], dimension: [], score: [] };
    labels.forEach((entry) => {
      if (!entry.hidden && groups[entry.group]) groups[entry.group].push(entry);
    });
    Object.values(groups).forEach((entries) => {
      if (!entries.length) return;
      entries.sort((a, b) => a.y - b.y);
      for (let i = 1; i < entries.length; i += 1) {
        const gap = entries[i].y - entries[i - 1].y;
        if (gap < 16) entries[i].y = entries[i - 1].y + 16;
      }
      const last = entries[entries.length - 1];
      if (last.y > height - 10) {
        const shift = last.y - (height - 10);
        entries.forEach((entry) => {
          entry.y -= shift;
        });
      }
      const first = entries[0];
      if (first.y < 2) {
        const shift = 2 - first.y;
        entries.forEach((entry) => {
          entry.y += shift;
        });
      }
    });

    // The depth column and the time axis meet at the near corner of the
    // scene, so a date can still land on top of a dimension label.  A date
    // that does is lifted clear of it; the time axis is spaced generously
    // enough to take the nudge.
    const depthLabels = groups.dimension;
    groups.date.forEach((entry) => {
      const clash = depthLabels.find(
        (other) => Math.abs(other.y - entry.y) < 13 && Math.abs(other.x - entry.x) < 92
      );
      if (clash) entry.y = clash.y - 15;
    });

    labels.forEach((entry) => {
      entry.node.style.left = `${entry.x}px`;
      entry.node.style.top = `${entry.y}px`;
      entry.node.style.display = entry.hidden ? "none" : "block";
    });
  }
  /* ---------------------------------------------------------------------
     The pointer
     --------------------------------------------------------------------- */
  const tip = document.createElement("div");
  tip.className = "eh-scene-tip";
  tip.style.display = "none";
  container.appendChild(tip);

  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();

  function updateTip(event) {
    const bounds = container.getBoundingClientRect();
    pointer.x = ((event.clientX - bounds.left) / bounds.width) * 2 - 1;
    pointer.y = -((event.clientY - bounds.top) / bounds.height) * 2 + 1;
    raycaster.setFromCamera(pointer, camera);
    const hit = raycaster.intersectObject(pick, false)[0];
    if (!hit) {
      tip.style.display = "none";
      return;
    }
    const t = Math.round(((hit.point.x + X_SPAN / 2) / X_SPAN) * (count - 1));
    const clamped = Math.max(0, Math.min(count - 1, t));
    const point = points[clamped];
    const rows = DIMENSIONS.map((dimension) => {
      const score = scoreOf(point, dimension.key);
      return `<div style="display:flex;justify-content:space-between;gap:12px">
        <span style="color:${dimension.colour}">${dimension.label}</span>
        <span>${score === null ? "—" : score.toFixed(1)}</span></div>`;
    }).join("");
    tip.innerHTML = `<b>${point.date}</b> · health ${Number(point.score).toFixed(1)}<div style="margin-top:6px">${rows}</div>`;
    tip.style.display = "block";
    tip.style.left = `${Math.min(bounds.width - 190, event.clientX - bounds.left + 14)}px`;
    tip.style.top = `${Math.min(bounds.height - 150, event.clientY - bounds.top + 12)}px`;
  }

  container.addEventListener("pointermove", updateTip);
  container.addEventListener("pointerleave", () => {
    tip.style.display = "none";
  });

  /* ---------------------------------------------------------------------
     The camera controls
     --------------------------------------------------------------------- */
  let dragging = false;
  let lastX = 0;
  let lastY = 0;
  let drifting = true;

  container.addEventListener("pointerdown", (event) => {
    dragging = true;
    drifting = false;
    lastX = event.clientX;
    lastY = event.clientY;
    container.setPointerCapture(event.pointerId);
  });
  container.addEventListener("pointerup", (event) => {
    dragging = false;
    if (container.hasPointerCapture(event.pointerId)) container.releasePointerCapture(event.pointerId);
  });
  container.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    view.azimuth -= (event.clientX - lastX) * 0.006;
    view.elevation = Math.max(0.06, Math.min(1.32, view.elevation + (event.clientY - lastY) * 0.005));
    lastX = event.clientX;
    lastY = event.clientY;
    place();
  });
  container.addEventListener(
    "wheel",
    (event) => {
      event.preventDefault();
      drifting = false;
      view.radius = Math.max(12, Math.min(62, view.radius + event.deltaY * 0.02));
      place();
    },
    { passive: false }
  );

  /* ---------------------------------------------------------------------
     The loop
     --------------------------------------------------------------------- */
  function resize() {
    const width = container.clientWidth || 1;
    const height = container.clientHeight || 1;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(container);
  resize();

  let frame = null;
  function draw() {
    frame = window.requestAnimationFrame(draw);
    if (drifting && !dragging) {
      const elapsed = (performance.now() - swayStart) / 1000;
      view.azimuth = DEFAULT_AZIMUTH + Math.sin(elapsed * 0.22) * 0.2;
      place();
    }
    renderer.render(scene, camera);
    projectLabels();
  }
  draw();

  return {
    focus() {
      view.azimuth = DEFAULT_AZIMUTH;
      view.elevation = 0.46;
      view.radius = 34;
      swayStart = performance.now();
      drifting = true;
      place();
    },
    dispose() {
      if (frame) window.cancelAnimationFrame(frame);
      observer.disconnect();
      renderer.dispose();
      scene.traverse((object) => {
        if (object.geometry) object.geometry.dispose();
        if (object.material) object.material.dispose();
      });
      container.innerHTML = "";
    },
  };
}
