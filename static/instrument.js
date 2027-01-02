/**
 * Economist Hub - the instrument.
 *
 * The dock's 3D element.  Where it used to stand a person, it now holds an
 * **instrument**: the terminal's own reading rendered as an object rather than
 * a portrait.
 *
 * The instrument is built from four readings and nothing else:
 *
 *   · a **core** inside a dark glass orb - the condition of the economy,
 *     green when it is strong, amber when it is merely stable, red when it
 *     is weak;
 *   · a **dial** of sixty ticks below the orb - the health score as a
 *     position, with the marker on the tick that carries it;
 *   · a **ring** around the orb with a bead travelling it - the bead's speed
 *     is the momentum of the reading, so an improving economy moves visibly
 *     faster than a deteriorating one;
 *   · a **wave** that leaves the orb whenever the assessment changes.
 *
 * Nothing here hides a number or invents one: every moving part is a number
 * already on the screen.  The instrument is quiet when the reading is quiet,
 * and it answers a change with a movement rather than a caption.
 *
 * Rendering is plain three.js and the transitions are GSAP - both vendored,
 * so the stage runs fully offline.
 */

import * as THREE from "./vendor/three.module.js";

const gsap = window.gsap;

const stage = document.getElementById("stage");
const canvas = document.getElementById("scene");
const wrap = document.getElementById("canvasWrap");
const stateText = document.getElementById("stateText");
const stateDot = document.getElementById("stateDot");
const playBtn = document.getElementById("playBtn");
const playIcon = document.getElementById("playIcon");
const playLabel = document.getElementById("playLabel");
const dockBtn = document.getElementById("dockBtn");

// ---------------------------------------------------------------------------
// palette - the terminal's own ink, so the instrument belongs to the page
// ---------------------------------------------------------------------------
const INK = {
  fog: 0x070b14,
  shell: 0x0e1a2c,
  cage: 0x2b3d57,
  ring: 0x334155,
  tick: 0x1e293b,
  accent: 0x38bdf8,
  good: 0x4ade80,
  warn: 0xfbbf24,
  bad: 0xf87171,
  mote: 0x93a3b8,
};

//: How strongly each condition reads, from the strongest to the weakest.
const MOODS = {
  "VERY STRONG": 1.0,
  STRONG: 0.8,
  HEALTHY: 0.7,
  STABLE: 0.15,
  "MODERATELY WEAK": -0.5,
  WEAKENING: -0.75,
  "SEVERE WEAKNESS": -1.0,
  "RECESSIONARY CONDITIONS": -1.0,
  RECOVERY: 0.55,
};

//: The radius of the glass orb.
const ORB = 1.02;

//: The radius of the dial the score is read on.
const DIAL = 1.62;

//: The radius of the ring the bead travels.
const RING = 1.88;

//: How many ticks the dial carries - one per 1.67 points of the score.
const TICKS = 60;

/**
 * The colour a mood reads in.
 *
 * @param {number} mood the condition's strength, from -1 to 1
 * @returns {number} the hex colour
 */
function toneColour(mood) {
  if (mood >= 0.6) return INK.good;
  if (mood > -0.4) return INK.warn;
  return INK.bad;
}

/**
 * A soft radial glow, painted on a canvas.
 *
 * @param {number} colour the hex colour
 * @param {number} strength how opaque the centre is
 * @returns {THREE.CanvasTexture} the texture
 */
function glowTexture(colour, strength = 0.42) {
  const size = 256;
  const canvas2d = document.createElement("canvas");
  canvas2d.width = size;
  canvas2d.height = size;
  const ctx = canvas2d.getContext("2d");
  const hex = `#${colour.toString(16).padStart(6, "0")}`;
  const gradient = ctx.createRadialGradient(
    size / 2,
    size / 2,
    size * 0.02,
    size / 2,
    size / 2,
    size / 2,
  );
  gradient.addColorStop(0, `${hex}${Math.round(strength * 255).toString(16).padStart(2, "0")}`);
  gradient.addColorStop(0.42, `${hex}18`);
  gradient.addColorStop(1, `${hex}00`);
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);
  const texture = new THREE.CanvasTexture(canvas2d);
  texture.needsUpdate = true;
  return texture;
}

// ---------------------------------------------------------------------------
// the scene
// ---------------------------------------------------------------------------
const scene = new THREE.Scene();
scene.fog = new THREE.Fog(INK.fog, 6.5, 15);

const camera = new THREE.PerspectiveCamera(36, 1, 0.1, 60);
camera.position.set(0, 0.42, 5.1);

const renderer = new THREE.WebGLRenderer({
  canvas,
  antialias: true,
  alpha: true,
  powerPreference: "low-power",
});
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));

/* --- light -------------------------------------------------------------- */
scene.add(new THREE.AmbientLight(0x24344d, 0.9));

const key = new THREE.DirectionalLight(0xcfe0ff, 1.35);
key.position.set(3.2, 4.4, 4.6);
scene.add(key);

const fill = new THREE.PointLight(INK.accent, 12, 14, 2);
fill.position.set(-3.4, -1.2, 3.2);
scene.add(fill);

/* --- the backdrop glow: the instrument sits in its own light ------------ */
const backdrop = new THREE.Mesh(
  new THREE.PlaneGeometry(11, 11),
  new THREE.MeshBasicMaterial({
    map: glowTexture(INK.accent, 0.30),
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    depthTest: false,
  }),
);
backdrop.position.set(0, 0.1, -2.6);
scene.add(backdrop);

/* --- the pool of light under the instrument ----------------------------- */
const pool = new THREE.Mesh(
  new THREE.PlaneGeometry(7.4, 7.4),
  new THREE.MeshBasicMaterial({
    map: glowTexture(INK.accent, 0.22),
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  }),
);
pool.rotation.x = -Math.PI / 2;
pool.position.set(0, -1.42, 0);
scene.add(pool);

/* --- the instrument ----------------------------------------------------- */
const instrument = new THREE.Group();
scene.add(instrument);

// The glass shell: a dark, almost mirror sphere the core glows through.
const shell = new THREE.Mesh(
  new THREE.IcosahedronGeometry(ORB, 5),
  new THREE.MeshPhysicalMaterial({
    color: INK.shell,
    metalness: 0.72,
    roughness: 0.16,
    transparent: true,
    opacity: 0.58,
    clearcoat: 0.7,
    clearcoatRoughness: 0.22,
    side: THREE.DoubleSide,
  }),
);
instrument.add(shell);

// The cage: the same sphere as a wireframe, so the orb reads as an
// instrument rather than a marble.
const cage = new THREE.Mesh(
  new THREE.IcosahedronGeometry(ORB * 1.055, 3),
  new THREE.MeshBasicMaterial({
    color: INK.cage,
    wireframe: true,
    transparent: true,
    opacity: 0.34,
  }),
);
instrument.add(cage);

// The core: the condition itself.
const core = new THREE.Mesh(
  new THREE.SphereGeometry(0.33, 48, 48),
  new THREE.MeshBasicMaterial({ color: INK.accent }),
);
instrument.add(core);

// The halo around the core.
const halo = new THREE.Mesh(
  new THREE.SphereGeometry(0.92, 32, 32),
  new THREE.MeshBasicMaterial({
    color: INK.accent,
    transparent: true,
    opacity: 0.1,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  }),
);
instrument.add(halo);

// The wave that leaves the orb when the assessment changes.
const wave = new THREE.Mesh(
  new THREE.SphereGeometry(1, 40, 40),
  new THREE.MeshBasicMaterial({
    color: INK.accent,
    wireframe: true,
    transparent: true,
    opacity: 0,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  }),
);
instrument.add(wave);

/* --- the dial: the score as a position ---------------------------------- */
const dial = new THREE.Group();
dial.position.y = -0.78;
instrument.add(dial);

const dialRim = new THREE.Mesh(
  new THREE.TorusGeometry(DIAL, 0.008, 6, 160),
  new THREE.MeshStandardMaterial({
    color: INK.ring,
    metalness: 0.8,
    roughness: 0.4,
    transparent: true,
    opacity: 0.55,
  }),
);
dialRim.rotation.x = Math.PI / 2;
dial.add(dialRim);

const tickGeometry = new THREE.BoxGeometry(0.014, 0.014, 0.085);
const tickMaterial = new THREE.MeshBasicMaterial({
  color: INK.tick,
  transparent: true,
  opacity: 0.9,
});
const ticks = new THREE.InstancedMesh(tickGeometry, tickMaterial, TICKS);
const marker = new THREE.Object3D();
for (let index = 0; index < TICKS; index += 1) {
  const angle = (index / TICKS) * Math.PI * 2 - Math.PI / 2;
  marker.position.set(Math.cos(angle) * DIAL, 0, Math.sin(angle) * DIAL);
  marker.rotation.set(0, -angle, 0);
  marker.updateMatrix();
  ticks.setMatrixAt(index, marker.matrix);
}
ticks.instanceMatrix.needsUpdate = true;
dial.add(ticks);

// The marker: where the score sits on the dial.
const scoreMarker = new THREE.Mesh(
  new THREE.BoxGeometry(0.03, 0.02, 0.22),
  new THREE.MeshBasicMaterial({ color: INK.accent }),
);
dial.add(scoreMarker);

/* --- the ring and the bead: the momentum -------------------------------- */
const ringPivot = new THREE.Group();
ringPivot.rotation.set(0.32, 0, 0.18);
instrument.add(ringPivot);

const priceRing = new THREE.Mesh(
  new THREE.TorusGeometry(RING, 0.007, 6, 200),
  new THREE.MeshBasicMaterial({
    color: INK.ring,
    transparent: true,
    opacity: 0.75,
  }),
);
ringPivot.add(priceRing);

const bead = new THREE.Mesh(
  new THREE.SphereGeometry(0.052, 20, 20),
  new THREE.MeshBasicMaterial({ color: INK.accent }),
);
ringPivot.add(bead);

// A soft halo for the bead, so it reads as the brightest point in the scene.
const beadGlow = new THREE.Mesh(
  new THREE.SphereGeometry(0.15, 16, 16),
  new THREE.MeshBasicMaterial({
    color: INK.accent,
    transparent: true,
    opacity: 0.22,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  }),
);
ringPivot.add(beadGlow);

/* --- the motes: the dust the light catches ------------------------------ */
const MOTE_COUNT = 170;
const motePositions = new Float32Array(MOTE_COUNT * 3);
const moteDrift = [];
for (let index = 0; index < MOTE_COUNT; index += 1) {
  const radius = 2.1 + Math.random() * 2.6;
  const theta = Math.random() * Math.PI * 2;
  const phi = Math.acos(2 * Math.random() - 1);
  motePositions[index * 3] = radius * Math.sin(phi) * Math.cos(theta);
  motePositions[index * 3 + 1] = radius * Math.cos(phi) * 0.55;
  motePositions[index * 3 + 2] = radius * Math.sin(phi) * Math.sin(theta);
  moteDrift.push({
    speed: 0.05 + Math.random() * 0.11,
    phase: Math.random() * Math.PI * 2,
    radius,
    theta,
    phi,
  });
}
const moteGeometry = new THREE.BufferGeometry();
moteGeometry.setAttribute("position", new THREE.BufferAttribute(motePositions, 3));
const motes = new THREE.Points(
  moteGeometry,
  new THREE.PointsMaterial({
    color: INK.mote,
    size: 0.028,
    transparent: true,
    opacity: 0.45,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    sizeAttenuation: true,
  }),
);
scene.add(motes);

// ---------------------------------------------------------------------------
// the state of the instrument
// ---------------------------------------------------------------------------
const anim = {
  mood: 0.15,
  score: 50,
  momentum: 0,
  spin: 0,
  bead: 0,
  pulse: 0,
  dock: 0,
};

let playing = true;
let intensity = 1;
let docked = false;
let mood = 0.15;
let lastSignature = "";

/**
 * Move the instrument to a new reading.
 *
 * The colours are tweened rather than switched, so the change is seen as the
 * instrument settling into the new state rather than as a page redrawing.
 *
 * @param {number} nextMood the condition's strength
 * @param {number} nextScore the health score
 */
function setMood(nextMood, nextScore = anim.score) {
  const colour = toneColour(nextMood);
  const duration = 0.9;

  gsap.to(anim, {
    mood: nextMood,
    score: nextScore,
    duration,
    ease: "power2.out",
    overwrite: "auto",
  });
  gsap.to(core.material.color, {
    r: ((colour >> 16) & 255) / 255,
    g: ((colour >> 8) & 255) / 255,
    b: (colour & 255) / 255,
    duration,
    ease: "power2.out",
    overwrite: "auto",
  });
  gsap.to(halo.material.color, {
    r: ((colour >> 16) & 255) / 255,
    g: ((colour >> 8) & 255) / 255,
    b: (colour & 255) / 255,
    duration,
    ease: "power2.out",
    overwrite: "auto",
  });
  gsap.to(scoreMarker.material.color, {
    r: ((colour >> 16) & 255) / 255,
    g: ((colour >> 8) & 255) / 255,
    b: (colour & 255) / 255,
    duration,
    ease: "power2.out",
    overwrite: "auto",
  });
  gsap.to(bead.material.color, {
    r: ((colour >> 16) & 255) / 255,
    g: ((colour >> 8) & 255) / 255,
    b: (colour & 255) / 255,
    duration,
    ease: "power2.out",
    overwrite: "auto",
  });
  gsap.to(beadGlow.material.color, {
    r: ((colour >> 16) & 255) / 255,
    g: ((colour >> 8) & 255) / 255,
    b: (colour & 255) / 255,
    duration,
    ease: "power2.out",
    overwrite: "auto",
  });
  gsap.to(backdrop.material, { opacity: 1, duration, ease: "power2.out", overwrite: "auto" });
  gsap.to(wave.material.color, {
    r: ((colour >> 16) & 255) / 255,
    g: ((colour >> 8) & 255) / 255,
    b: (colour & 255) / 255,
    duration: 0.2,
    overwrite: "auto",
  });
}

/**
 * Answer a change in the assessment with a wave out of the orb.
 */
function pulse() {
  gsap.killTweensOf(wave.scale);
  gsap.killTweensOf(wave.material);
  wave.scale.setScalar(1);
  wave.material.opacity = 0.55;
  gsap.to(wave.scale, {
    x: 2.5,
    y: 2.5,
    z: 2.5,
    duration: 1.5,
    ease: "power2.out",
  });
  gsap.to(wave.material, {
    opacity: 0,
    duration: 1.5,
    ease: "power2.out",
  });
  gsap.fromTo(
    core.scale,
    { x: 1, y: 1, z: 1 },
    { x: 1.28, y: 1.28, z: 1.28, duration: 0.45, ease: "power2.out", yoyo: true, repeat: 1 },
  );
}

// ---------------------------------------------------------------------------
// the assessment state, written by the terminal
// ---------------------------------------------------------------------------
/**
 * Read the published assessment and answer it.
 */
async function pollState() {
  try {
    const response = await fetch(`./state.json?t=${Date.now()}`, { cache: "no-store" });
    if (!response.ok) throw new Error(String(response.status));
    const data = await response.json();
    const condition = String(data.condition || "STABLE");
    const score = Number(data.score ?? 50);
    const direction = String(data.direction || "STABLE");

    stateText.textContent = `${condition} · ${score.toFixed(0)}/100 · ${direction}`;
    stateDot.className = "eh-state-dot";
    const nextMood = MOODS[condition];
    if (nextMood !== undefined) {
      if (nextMood >= 0.6) stateDot.classList.add("tone-good");
      else if (nextMood > -0.4) stateDot.classList.add("tone-warn");
      else stateDot.classList.add("tone-bad");
    }

    const signature = `${condition}|${direction}|${score.toFixed(0)}`;
    if (signature !== lastSignature) {
      const first = lastSignature === "";
      lastSignature = signature;
      mood = nextMood ?? mood;
      setMood(mood, score);
      anim.momentum = direction === "IMPROVING" ? 1 : direction === "DETERIORATING" ? -1 : 0;
      if (!first) pulse();
    }
  } catch (error) {
    stateText.textContent = "assessment state unavailable";
  }
}

// ---------------------------------------------------------------------------
// the loop
// ---------------------------------------------------------------------------
function resize() {
  const width = wrap.clientWidth || 1;
  const height = wrap.clientHeight || 1;
  renderer.setSize(width, height, false);
  camera.aspect = width / height;
  // A narrow frame pulls the camera back, so the instrument is never cropped.
  const distance = 5.1 + Math.max(0, 1 - camera.aspect) * 2.6 + anim.dock * 0.5;
  camera.position.z = distance;
  camera.position.y = 0.42 - anim.dock * 0.12;
  camera.lookAt(0, -0.08, 0);
  camera.updateProjectionMatrix();
}

let last = performance.now();

function render(now) {
  requestAnimationFrame(render);
  const delta = Math.min((now - last) / 1000, 0.05);
  last = now;
  if (!playing) {
    renderer.render(scene, camera);
    return;
  }

  const step = delta * intensity;

  // The orb turns; the cage turns the other way, so the two never line up.
  anim.spin += step * 0.22;
  instrument.rotation.y = anim.spin;
  cage.rotation.y = -anim.spin * 0.42;
  cage.rotation.x = Math.sin(anim.spin * 0.7) * 0.08;

  // The core breathes; a stronger reading breathes a little faster.
  anim.pulse += step * (1.1 + Math.abs(anim.mood) * 0.7);
  const breath = 1 + Math.sin(anim.pulse * Math.PI) * (0.035 + Math.abs(anim.mood) * 0.02);
  core.scale.setScalar(breath);
  halo.scale.setScalar(1 + Math.sin(anim.pulse * Math.PI) * 0.05);
  halo.material.opacity = 0.07 + Math.abs(anim.mood) * 0.05;

  // The bead travels the ring at the speed of the reading's momentum.
  const speed = 0.42 + Math.abs(anim.mood) * 0.5;
  anim.bead += step * speed * (anim.momentum >= 0 ? 1 : 0.45);
  const beadAngle = anim.bead;
  bead.position.set(
    Math.cos(beadAngle) * RING,
    0,
    Math.sin(beadAngle) * RING,
  );
  beadGlow.position.copy(bead.position);
  beadGlow.scale.setScalar(1 + Math.sin(anim.pulse * Math.PI * 2) * 0.12);

  // The score marker sits on the tick that carries the score.
  const scoreAngle = (Math.max(0, Math.min(100, anim.score)) / 100) * Math.PI * 2 - Math.PI / 2;
  scoreMarker.position.set(
    Math.cos(scoreAngle) * DIAL,
    0.012,
    Math.sin(scoreAngle) * DIAL,
  );
  scoreMarker.rotation.set(0, -scoreAngle, 0);

  // The motes drift on their own orbits.
  const positions = moteGeometry.attributes.position.array;
  for (let index = 0; index < MOTE_COUNT; index += 1) {
    const mote = moteDrift[index];
    const angle = mote.theta + anim.spin * mote.speed * 0.4;
    const lift = Math.sin(anim.spin * mote.speed * 2.2 + mote.phase) * 0.12;
    positions[index * 3] = Math.cos(angle) * mote.radius;
    positions[index * 3 + 1] = mote.phi * 0.6 + lift - 0.4;
    positions[index * 3 + 2] = Math.sin(angle) * mote.radius;
  }
  moteGeometry.attributes.position.needsUpdate = true;

  renderer.render(scene, camera);
}

// ---------------------------------------------------------------------------
// the controls
// ---------------------------------------------------------------------------
/**
 * Start and stop the motion.
 *
 * @param {boolean} next whether the instrument should move
 */
function setPlaying(next) {
  playing = next;
  playBtn.setAttribute("aria-pressed", playing ? "true" : "false");
  playIcon.textContent = playing ? "❚❚" : "▶";
  playLabel.textContent = playing ? "Pause" : "Play";
}

playBtn.addEventListener("click", () => setPlaying(!playing));

/**
 * Set how fast the instrument moves.
 *
 * @param {string} level "calm", "normal" or "energetic"
 */
function setIntensity(level) {
  intensity = level === "calm" ? 0.45 : level === "energetic" ? 1.85 : 1;
  for (const button of document.querySelectorAll(".eh-seg-btn")) {
    button.classList.toggle("is-active", button.dataset.intensity === level);
  }
}

for (const button of document.querySelectorAll(".eh-seg-btn")) {
  button.addEventListener("click", () => setIntensity(button.dataset.intensity));
}

/**
 * Collapse the stage to a short strip, so the dock never covers a table.
 */
function setDocked(next) {
  docked = next;
  document.body.classList.toggle("is-docked", docked);
  dockBtn.setAttribute("aria-pressed", docked ? "true" : "false");
  dockBtn.textContent = docked ? "Expand" : "Compact";
  gsap.to(anim, { dock: docked ? 1 : 0, duration: 0.7, ease: "power3.inOut", overwrite: "auto" });
  window.setTimeout(resize, 140);
}

dockBtn.addEventListener("click", () => setDocked(!docked));

window.addEventListener("resize", resize);
document.addEventListener("visibilitychange", () => {
  last = performance.now();
});

// ---------------------------------------------------------------------------
// boot
// ---------------------------------------------------------------------------
// A small read-only handle, so the instrument can be inspected from the
// outside - the terminal, a test harness or the browser console.
window.economistHub = {
  anim,
  get playing() {
    return playing;
  },
  get intensity() {
    return intensity;
  },
  get docked() {
    return docked;
  },
  get mood() {
    return mood;
  },
  get score() {
    return anim.score;
  },
  setCamera(view) {
    camera.position.set(view[0], view[1], view[2]);
    camera.lookAt(view[3], view[4], view[5]);
  },
};

resize();
setIntensity("normal");
setPlaying(true);
pollState();
window.setInterval(pollState, 20000);
requestAnimationFrame(render);
