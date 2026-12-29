/**
 * Economist Hub - the analyst.
 *
 * A fully rigged, procedurally built character standing in the terminal's
 * right-hand dock: upright, never seated, always in motion - it walks in on
 * entrance, steps in place with a relaxed weight shift, and gestures with the
 * coffee cup, the folded camp chair and the shoulder bag.
 *
 * The identity is fixed by construction - swept black hair, dark sunglasses,
 * a white polo with navy collar and sleeve trim, dark navy cuffed trousers,
 * white sneakers, a wristwatch, a bracelet, a takeaway coffee cup, a folded
 * camp chair and a striped shoulder bag - so every state shows the same
 * person with the same things.
 *
 * GSAP drives every transition: the entrance, the gait, the idle breathing
 * and the reactions.  The renderer is plain three.js.
 *
 * Anatomy note: the figure is built to human proportions (about 1.80 units
 * tall, roughly eight heads), because a stylised or animal-like silhouette
 * destroys the "institutional analyst" read.  The proportions, the swept hair
 * volume, the aviator sunglasses, the small moustache above the lip and the
 * open camp chair standing beside him all follow the supplied reference
 * artwork.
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
const poseBtn = document.getElementById("poseBtn");
const dockBtn = document.getElementById("dockBtn");

// ---------------------------------------------------------------------------
// palette - the same palette in every state, so the identity never drifts
// ---------------------------------------------------------------------------
const MAT = {
  skin: new THREE.MeshStandardMaterial({ color: 0xc78557, roughness: 0.62, metalness: 0.0 }),
  hair: new THREE.MeshStandardMaterial({ color: 0x1a1412, roughness: 0.42, metalness: 0.04 }),
  shirt: new THREE.MeshStandardMaterial({ color: 0xf3f5f7, roughness: 0.72 }),
  trim: new THREE.MeshStandardMaterial({ color: 0x1b2a49, roughness: 0.58 }),
  trousers: new THREE.MeshStandardMaterial({ color: 0x222b42, roughness: 0.86 }),
  sneaker: new THREE.MeshStandardMaterial({ color: 0xf7f8f8, roughness: 0.55 }),
  sole: new THREE.MeshStandardMaterial({ color: 0xdfe3e6, roughness: 0.7 }),
  lace: new THREE.MeshStandardMaterial({ color: 0xcdd2d7, roughness: 0.6 }),
  glass: new THREE.MeshStandardMaterial({ color: 0x0d1116, roughness: 0.18, metalness: 0.85 }),
  frame: new THREE.MeshStandardMaterial({ color: 0xc9a227, roughness: 0.3, metalness: 0.8 }),
  cup: new THREE.MeshStandardMaterial({ color: 0xf6f6f3, roughness: 0.62 }),
  lid: new THREE.MeshStandardMaterial({ color: 0x17181b, roughness: 0.45 }),
  bag: new THREE.MeshStandardMaterial({ color: 0x1c1d21, roughness: 0.68 }),
  stripe: new THREE.MeshStandardMaterial({ color: 0xf2f3f5, roughness: 0.6 }),
  frameDark: new THREE.MeshStandardMaterial({ color: 0x2a2d33, roughness: 0.42, metalness: 0.55 }),
  watch: new THREE.MeshStandardMaterial({ color: 0x1b1d21, roughness: 0.3, metalness: 0.7 }),
  bracelet: new THREE.MeshStandardMaterial({ color: 0x2b2f36, roughness: 0.35, metalness: 0.6 }),
  teeth: new THREE.MeshStandardMaterial({ color: 0xf7f7f4, roughness: 0.45 }),
  mouth: new THREE.MeshStandardMaterial({ color: 0x5a2c28, roughness: 0.7 }),
  chairFabric: new THREE.MeshStandardMaterial({ color: 0x24262b, roughness: 0.74 }),
};

const SHADOW_TEX = (() => {
  const size = 128;
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const ctx = c.getContext("2d");
  const gradient = ctx.createRadialGradient(size / 2, size / 2, 2, size / 2, size / 2, size / 2);
  gradient.addColorStop(0, "rgba(2, 6, 23, 0.55)");
  gradient.addColorStop(0.55, "rgba(2, 6, 23, 0.22)");
  gradient.addColorStop(1, "rgba(2, 6, 23, 0)");
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);
  const texture = new THREE.CanvasTexture(c);
  texture.needsUpdate = true;
  return texture;
})();

function contactShadow(width, depth, opacity = 1) {
  const plane = new THREE.Mesh(
    new THREE.PlaneGeometry(width, depth),
    new THREE.MeshBasicMaterial({
      map: SHADOW_TEX,
      transparent: true,
      depthWrite: false,
      opacity,
    }),
  );
  plane.rotation.x = -Math.PI / 2;
  return plane;
}

// ---------------------------------------------------------------------------
// renderer / scene / camera
// ---------------------------------------------------------------------------
const renderer = new THREE.WebGLRenderer({
  canvas,
  antialias: true,
  alpha: true,
  powerPreference: "high-performance",
});
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.setClearColor(0x000000, 0); // transparent: the terminal shows through

const scene = new THREE.Scene();
scene.fog = new THREE.Fog(0x0b1120, 4.2, 9.0);

const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 40);
camera.position.set(0.55, 1.42, 3.45);
camera.lookAt(-0.18, 1.0, 0);

// Three-point light: a warm key, a cool fill and a rim that separates the
// character from the dark backdrop.
const key = new THREE.DirectionalLight(0xfff3e2, 2.35);
key.position.set(2.4, 3.4, 2.6);
key.castShadow = true;
key.shadow.mapSize.set(1024, 1024);
key.shadow.camera.near = 0.5;
key.shadow.camera.far = 9;
key.shadow.bias = -0.0015;
scene.add(key);

const fill = new THREE.DirectionalLight(0x8fb7ff, 0.75);
fill.position.set(-3.0, 1.9, 1.4);
scene.add(fill);

const rim = new THREE.DirectionalLight(0x7dd3fc, 1.15);
rim.position.set(-1.2, 2.4, -2.8);
scene.add(rim);

scene.add(new THREE.HemisphereLight(0x1e3a5f, 0x05070d, 0.55));

// ---------------------------------------------------------------------------
// character construction
// ---------------------------------------------------------------------------
function mesh(geometry, material, position, rotation, scale) {
  const object = new THREE.Mesh(geometry, material);
  if (position) object.position.set(position[0], position[1], position[2]);
  if (rotation) object.rotation.set(rotation[0], rotation[1], rotation[2]);
  if (scale) object.scale.set(scale[0], scale[1], scale[2]);
  object.castShadow = true;
  object.receiveShadow = true;
  return object;
}

function group(name, position, parent) {
  const g = new THREE.Group();
  g.name = name;
  if (position) g.position.set(position[0], position[1], position[2]);
  if (parent) parent.add(g);
  return g;
}

const character = group("analyst", [0, 0, 0], scene);
character.rotation.y = -0.22; // three-quarter view

// --- pelvis, spine and torso ------------------------------------------------
// Human proportions: the feet sit on the floor at y = 0, the hip joints are at
// 0.90, the shoulders at 1.44, the chin at 1.58 and the top of the hair at
// about 1.82.
const hips = group("hips", [0, 0.92, 0], character);
// Pelvis: a soft wedge that flows into the waist, not a ball.
hips.add(mesh(new THREE.SphereGeometry(0.150, 24, 18), MAT.trousers, [0, 0.005, 0], null, [1.10, 0.80, 0.86]));

const spine = group("spine", [0, 0.10, 0], hips);
// The torso is built in three sections whose radii meet exactly at the joins,
// so the silhouette shows the classic V of a man's chest instead of a canister
// with a seam across it.  Each cylinder widens upwards.
const abdomen = mesh(new THREE.CylinderGeometry(0.145, 0.132, 0.25, 28), MAT.shirt, [0, 0.140, 0], null, [1, 1, 0.78]);
const ribcage = mesh(new THREE.CylinderGeometry(0.166, 0.145, 0.19, 28), MAT.shirt, [0, 0.330, 0], null, [1, 1, 0.76]);
const chest = mesh(new THREE.CylinderGeometry(0.170, 0.166, 0.09, 28), MAT.shirt, [0, 0.450, 0], null, [1, 1, 0.76]);
chest.name = "polo";
spine.add(abdomen, ribcage, chest);
// A hemisphere caps the chest: its equator matches the cylinder exactly, so
// the shoulders read as a rounded yoke instead of a flat disc.
spine.add(
  mesh(
    new THREE.SphereGeometry(0.170, 28, 16, 0, Math.PI * 2, 0, Math.PI / 2),
    MAT.shirt,
    [0, 0.493, 0],
    null,
    [1, 0.28, 0.78],
  ),
);

// Navy collar, the placket, the buttons and the little laurel crest.
spine.add(mesh(new THREE.TorusGeometry(0.054, 0.010, 10, 24), MAT.trim, [0, 0.492, 0.002], [Math.PI / 2, 0, 0]));
spine.add(mesh(new THREE.BoxGeometry(0.024, 0.010, 0.010), MAT.trim, [0, 0.494, 0.046], [0.32, 0, 0]));
// The placket follows the curve of the chest in three short segments.
[[0.335, 0.117], [0.395, 0.122], [0.455, 0.126]].forEach(([y, z]) => {
  spine.add(mesh(new THREE.BoxGeometry(0.020, 0.058, 0.005), MAT.shirt, [0, y, z], null, null));
});
spine.add(mesh(new THREE.CylinderGeometry(0.005, 0.005, 0.004, 10), MAT.trim, [0, 0.452, 0.128], [Math.PI / 2, 0, 0]));
spine.add(mesh(new THREE.CylinderGeometry(0.005, 0.005, 0.004, 10), MAT.trim, [0, 0.400, 0.124], [Math.PI / 2, 0, 0]));
spine.add(mesh(new THREE.TorusGeometry(0.016, 0.005, 8, 16), MAT.trim, [0.072, 0.345, 0.118], [Math.PI / 2, 0, 0]));

// --- neck and head -----------------------------------------------------------
const neck = group("neck", [0, 0.485, 0], spine);
neck.add(mesh(new THREE.CylinderGeometry(0.040, 0.046, 0.10, 18), MAT.skin, [0, 0.040, 0.002], null, null));

// The head group origin sits at the base of the jaw; +z points forwards.
// The skull and a single tapered jaw form the face - there is no separate
// chin piece, because a chin that sticks out below the jaw reads as a snout.
const head = group("head", [0, 0.085, 0], neck);
head.add(mesh(new THREE.SphereGeometry(0.100, 30, 24), MAT.skin, [0, 0.095, -0.004], null, [0.95, 1.04, 0.96]));
head.add(mesh(new THREE.SphereGeometry(0.076, 20, 16), MAT.skin, [0, 0.052, 0.000], null, [0.88, 0.80, 0.90]));
// Ears.
head.add(mesh(new THREE.SphereGeometry(0.024, 14, 10), MAT.skin, [-0.088, 0.082, -0.008], null, [0.42, 1.0, 0.80]));
head.add(mesh(new THREE.SphereGeometry(0.024, 14, 10), MAT.skin, [0.088, 0.082, -0.008], null, [0.42, 1.0, 0.80]));
// Nose.
head.add(mesh(new THREE.SphereGeometry(0.013, 14, 12), MAT.skin, [0, 0.064, 0.086], null, [0.75, 1.15, 1.35]));

// Hair: a volume behind the skull plus a swept quiff on top.  The quiff is
// built from overlapping flattened spheres so the silhouette has a real swept
// shape instead of reading as a helmet.
head.add(mesh(new THREE.SphereGeometry(0.104, 22, 18), MAT.hair, [0, 0.110, -0.040], null, [1.0, 1.0, 0.88]));
head.add(mesh(new THREE.SphereGeometry(0.070, 20, 16), MAT.hair, [0, 0.150, 0.010], null, [1.30, 0.85, 1.00]));
head.add(mesh(new THREE.SphereGeometry(0.058, 18, 14), MAT.hair, [-0.042, 0.166, -0.006], null, [1.20, 0.90, 1.00]));
head.add(mesh(new THREE.SphereGeometry(0.058, 18, 14), MAT.hair, [0.042, 0.166, -0.006], null, [1.20, 0.90, 1.00]));
head.add(mesh(new THREE.SphereGeometry(0.052, 18, 14), MAT.hair, [-0.030, 0.190, -0.026], null, [1.15, 0.85, 1.05]));
head.add(mesh(new THREE.SphereGeometry(0.052, 18, 14), MAT.hair, [0.030, 0.190, -0.026], null, [1.15, 0.85, 1.05]));
// Side locks that hug the skull instead of ballooning out beside the ears.
head.add(mesh(new THREE.SphereGeometry(0.058, 18, 14), MAT.hair, [-0.066, 0.076, -0.030], null, [0.40, 1.20, 0.80]));
head.add(mesh(new THREE.SphereGeometry(0.058, 18, 14), MAT.hair, [0.066, 0.076, -0.030], null, [0.40, 1.20, 0.80]));

// Swept tufts: thin and angled backwards, so the hair reads as styled anime
// hair rather than spikes on a crown.
const hairTufts = [
  [-0.060, 0.170, -0.040, -1.25, -0.45, 0.110],
  [-0.030, 0.192, -0.052, -1.15, -0.20, 0.120],
  [0.004, 0.198, -0.056, -1.05, 0.05, 0.125],
  [0.038, 0.190, -0.050, -1.10, 0.28, 0.115],
  [0.066, 0.168, -0.034, -1.25, 0.50, 0.095],
  [-0.080, 0.150, -0.020, -1.35, -0.60, 0.085],
];
hairTufts.forEach(([x, y, z, rx, ry, len]) => {
  head.add(mesh(new THREE.ConeGeometry(0.026, len, 10), MAT.hair, [x, y, z], [rx, ry, 0]));
});

// Sunglasses: aviator lenses tilted to follow the curve of the face, a gold
// brow bar, a bridge and temples.
const glasses = group("glasses", [0, 0.106, 0.004], head);
const lensLeft = mesh(new THREE.BoxGeometry(0.056, 0.036, 0.010), MAT.glass, [-0.034, 0, 0.084], [0, -0.28, 0]);
lensLeft.rotation.order = "YXZ";
glasses.add(lensLeft);
const lensRight = mesh(new THREE.BoxGeometry(0.056, 0.036, 0.010), MAT.glass, [0.034, 0, 0.084], [0, 0.28, 0]);
lensRight.rotation.order = "YXZ";
glasses.add(lensRight);
glasses.add(mesh(new THREE.BoxGeometry(0.018, 0.006, 0.006), MAT.frame, [0, 0.007, 0.088], null, null));
glasses.add(mesh(new THREE.BoxGeometry(0.122, 0.005, 0.006), MAT.frame, [0, 0.021, 0.079], null, null));
glasses.add(mesh(new THREE.BoxGeometry(0.008, 0.008, 0.066), MAT.frame, [-0.070, 0.010, 0.040], [0, 0.20, 0]));
glasses.add(mesh(new THREE.BoxGeometry(0.008, 0.008, 0.066), MAT.frame, [0.070, 0.010, 0.040], [0, -0.20, 0]));
// Eyebrows just above the frames.
glasses.add(mesh(new THREE.BoxGeometry(0.038, 0.007, 0.008), MAT.hair, [-0.042, 0.042, 0.068], [0, 0.05, 0.14]));
glasses.add(mesh(new THREE.BoxGeometry(0.038, 0.007, 0.008), MAT.hair, [0.042, 0.042, 0.068], [0, -0.05, -0.14]));

// A compact moustache above the lip and a broad smile with teeth: the
// reference face, sized so nothing reads as a snout and placed flush with
// the surface of the face.
head.add(mesh(new THREE.BoxGeometry(0.044, 0.010, 0.009), MAT.hair, [0, 0.052, 0.078], null, null));
head.add(mesh(new THREE.BoxGeometry(0.042, 0.016, 0.008), MAT.mouth, [0, 0.032, 0.071], null, null));
head.add(mesh(new THREE.BoxGeometry(0.036, 0.006, 0.006), MAT.teeth, [0, 0.036, 0.073], null, null));

// --- arms -------------------------------------------------------------------
// ``side`` is the viewer's side: "L" is the arm on the left of the screen
// (which holds the coffee cup in the reference artwork) and "R" is the arm on
// the right of the screen (which carries the watch and the bracelet).
function buildArm(side) {
  const sign = side === "L" ? -1 : 1;
  const shoulder = group(`shoulder${side}`, [sign * 0.158, 0.424, 0], spine);
  // Deltoid.
  shoulder.add(mesh(new THREE.SphereGeometry(0.054, 18, 14), MAT.shirt, [0, 0, 0], null, [1.0, 0.94, 0.94]));

  const upper = group(`upperArm${side}`, [0, -0.02, 0], shoulder);
  // Short polo sleeve over the deltoid.
  upper.add(mesh(new THREE.CylinderGeometry(0.056, 0.051, 0.15, 20), MAT.shirt, [0, -0.066, 0], null, null));
  // Navy sleeve trim at the cuff, as on the polo in the reference artwork.
  upper.add(mesh(new THREE.CylinderGeometry(0.053, 0.051, 0.018, 20), MAT.trim, [0, -0.144, 0], null, null));
  // Bare upper arm below the sleeve.
  upper.add(mesh(new THREE.CapsuleGeometry(0.043, 0.13, 6, 16), MAT.skin, [0, -0.212, 0], null, null));

  const elbow = group(`elbow${side}`, [0, -0.30, 0], upper);
  elbow.add(mesh(new THREE.SphereGeometry(0.044, 14, 12), MAT.skin, [0, 0, 0], null, [1, 0.92, 1]));
  const fore = group(`forearm${side}`, [0, -0.01, 0], elbow);
  fore.add(mesh(new THREE.CapsuleGeometry(0.040, 0.145, 6, 16), MAT.skin, [0, -0.112, 0], null, null));

  const hand = group(`hand${side}`, [0, -0.225, 0], fore);
  hand.add(mesh(new THREE.SphereGeometry(0.041, 16, 14), MAT.skin, [0, -0.030, 0], null, [0.90, 1.20, 0.66]));
  // Thumb.
  hand.add(mesh(new THREE.SphereGeometry(0.016, 12, 10), MAT.skin, [sign * 0.028, -0.016, 0.018], null, [0.8, 1.3, 0.8]));

  if (side === "R") {
    // Wristwatch and bracelet, both on the arm that carries the watch in the
    // reference artwork.
    hand.add(mesh(new THREE.CylinderGeometry(0.046, 0.046, 0.016, 18), MAT.watch, [0, -0.062, 0], [Math.PI / 2, 0, 0]));
    hand.add(mesh(new THREE.BoxGeometry(0.030, 0.024, 0.007), MAT.watch, [0, -0.062, 0.040], null, null));
    hand.add(mesh(new THREE.TorusGeometry(0.043, 0.007, 8, 20), MAT.bracelet, [0, -0.046, 0], [Math.PI / 2, 0, 0]));
  }
  return { shoulder, upper, elbow, fore, hand };
}

const armL = buildArm("L");
const armR = buildArm("R");

// The coffee cup lives in the viewer-left hand and is held up at chest height,
// the way it is held in the reference artwork.
const cupGroup = group("cup", [0.0, -0.062, 0.030], armL.hand);
cupGroup.rotation.set(-0.25, 0, 0.1);
cupGroup.add(mesh(new THREE.CylinderGeometry(0.052, 0.042, 0.116, 22), MAT.cup, [0, 0, 0], null, null));
cupGroup.add(mesh(new THREE.CylinderGeometry(0.056, 0.056, 0.024, 22), MAT.lid, [0, 0.066, 0], null, null));
cupGroup.add(mesh(new THREE.CylinderGeometry(0.048, 0.048, 0.012, 22), MAT.lid, [0, 0.082, 0], null, null));
cupGroup.add(mesh(new THREE.CylinderGeometry(0.049, 0.049, 0.028, 22), MAT.stripe, [0, -0.014, 0], null, null));
cupGroup.add(mesh(new THREE.TorusGeometry(0.014, 0.004, 8, 16), MAT.trim, [0, -0.012, 0.050], [Math.PI / 2, 0, 0]));

// --- legs -------------------------------------------------------------------
function buildLeg(side) {
  const sign = side === "L" ? -1 : 1;
  const hip = group(`hip${side}`, [sign * 0.096, -0.02, 0], hips);
  const thigh = group(`thigh${side}`, [0, 0, 0], hip);
  thigh.add(mesh(new THREE.CylinderGeometry(0.096, 0.070, 0.42, 20), MAT.trousers, [0, -0.21, 0], null, null));
  const knee = group(`knee${side}`, [0, -0.42, 0], thigh);
  knee.add(mesh(new THREE.SphereGeometry(0.060, 16, 12), MAT.trousers, [0, 0.005, 0.004], null, [1, 0.86, 1]));
  const shin = group(`shin${side}`, [0, 0, 0], knee);
  // Calf: wide under the knee, tapering to a slim ankle.
  shin.add(mesh(new THREE.CylinderGeometry(0.072, 0.044, 0.36, 20), MAT.trousers, [0, -0.18, 0], null, null));
  // Cuffed hem: a wider ring of the same navy, turned up over the shoe.
  shin.add(mesh(new THREE.CylinderGeometry(0.062, 0.056, 0.060, 20), MAT.trousers, [0, -0.330, 0], null, null));
  const ankle = group(`ankle${side}`, [0, -0.38, 0], shin);
  const foot = group(`foot${side}`, [0, 0, 0], ankle);
  // White low-top sneaker: a continuous rounded upper, a flat sole, an ankle
  // collar, a tongue with laces and the small laurel emblem.
  foot.add(mesh(new THREE.BoxGeometry(0.090, 0.016, 0.216), MAT.sole, [0, -0.100, 0.030], null, null));
  foot.add(
    mesh(
      new THREE.CapsuleGeometry(0.042, 0.13, 6, 18),
      MAT.sneaker,
      [0, -0.068, 0.030],
      [-Math.PI / 2, 0, 0],
      [1.0, 1.0, 0.62],
    ),
  );
  foot.add(mesh(new THREE.CylinderGeometry(0.046, 0.044, 0.050, 16), MAT.sneaker, [0, -0.040, -0.030], [0.18, 0, 0], null));
  foot.add(mesh(new THREE.BoxGeometry(0.028, 0.010, 0.064), MAT.sneaker, [0, -0.040, 0.000], [0.20, 0, 0]));
  for (let i = 0; i < 3; i += 1) {
    foot.add(mesh(new THREE.BoxGeometry(0.036, 0.005, 0.009), MAT.lace, [0, -0.038, -0.010 + i * 0.019], null, null));
  }
  foot.add(mesh(new THREE.TorusGeometry(0.010, 0.004, 8, 14), MAT.trim, [sign * 0.040, -0.062, 0.098], [0, sign * Math.PI / 2, 0]));
  return { hip, thigh, knee, shin, ankle, foot };
}

const legL = buildLeg("L");
const legR = buildLeg("R");

// --- the open camp chair ----------------------------------------------------
// The reference artwork shows the folding chair standing open on the ground
// beside him, not carried in his hand.  It stands on the viewer's left.
const chair = group("chair", [-0.62, 0, -0.24], scene);
chair.rotation.y = 0.42;
const chairSeat = mesh(new THREE.BoxGeometry(0.34, 0.030, 0.30), MAT.chairFabric, [0, 0.42, 0], null, null);
chair.add(chairSeat);
const chairBack = mesh(new THREE.BoxGeometry(0.34, 0.40, 0.026), MAT.chairFabric, [0, 0.63, -0.14], [0.20, 0, 0]);
chair.add(chairBack);
chair.add(mesh(new THREE.BoxGeometry(0.30, 0.16, 0.022), MAT.chairFabric, [0, 0.20, -0.05], [0.20, 0, 0]));
// Crossing frame tubes.
for (const side of [-1, 1]) {
  chair.add(mesh(new THREE.CylinderGeometry(0.011, 0.011, 0.50, 10), MAT.frameDark, [side * 0.13, 0.22, 0.10], [0.30, 0, side * 0.32]));
  chair.add(mesh(new THREE.CylinderGeometry(0.011, 0.011, 0.50, 10), MAT.frameDark, [side * 0.13, 0.22, -0.06], [-0.26, 0, side * 0.30]));
  chair.add(mesh(new THREE.CylinderGeometry(0.010, 0.010, 0.28, 10), MAT.frameDark, [side * 0.16, 0.60, -0.04], [0.16, 0, 0]));
  chair.add(mesh(new THREE.BoxGeometry(0.030, 0.022, 0.24), MAT.frameDark, [side * 0.165, 0.585, 0.02], null, null));
}
chair.add(mesh(new THREE.BoxGeometry(0.13, 0.16, 0.05), MAT.chairFabric, [0.155, 0.47, 0.06], [0, 0, 0]));
const chairShadow = contactShadow(0.62, 0.52, 0.85);
chairShadow.position.set(0, 0.004, 0);
chair.add(chairShadow);

// --- the striped shoulder bag ----------------------------------------------
// Worn on the hip with the strap crossing the chest, as in the artwork.
const bag = group("bag", [0, 0, 0], character);
const bagBody = mesh(new THREE.BoxGeometry(0.20, 0.160, 0.080), MAT.bag, [0.150, 0.845, 0.030], [0, -0.10, 0.05]);
bag.add(bagBody);
bag.add(mesh(new THREE.BoxGeometry(0.204, 0.017, 0.083), MAT.stripe, [0.150, 0.876, 0.030], [0, -0.10, 0.05]));
bag.add(mesh(new THREE.BoxGeometry(0.204, 0.012, 0.083), MAT.stripe, [0.150, 0.804, 0.030], [0, -0.10, 0.05]));
bag.add(mesh(new THREE.TorusGeometry(0.019, 0.005, 8, 16), MAT.stripe, [0.156, 0.845, 0.068], [0, -0.10, 0.05]));
// The strap is a tube that follows the chest from the shoulder to the bag.
// It hangs off the character, not off the bag, so it stays on the shoulder
// while the bag swings with the stride.
const strapCurve = new THREE.CatmullRomCurve3([
  new THREE.Vector3(-0.146, 1.430, 0.040),
  new THREE.Vector3(-0.104, 1.350, 0.124),
  new THREE.Vector3(-0.026, 1.230, 0.150),
  new THREE.Vector3(0.056, 1.100, 0.124),
  new THREE.Vector3(0.126, 0.990, 0.084),
  new THREE.Vector3(0.148, 0.930, 0.060),
]);
const strap = mesh(new THREE.TubeGeometry(strapCurve, 40, 0.019, 8, false), MAT.bag, null, null, null);
character.add(strap);

// --- contact shadow --------------------------------------------------------
const shadow = contactShadow(1.10, 0.72);
shadow.position.set(0, 0.004, 0.02);
scene.add(shadow);

// ---------------------------------------------------------------------------
// animation state
// ---------------------------------------------------------------------------
const anim = {
  phase: 0,        // gait phase, driven by GSAP
  gait: 0.30,      // 0 standing .. 1 full stride (never fully still)
  stride: 0,       // entrance stride
  breath: 0,       // idle breathing
  sway: 0,         // weight shift
  cupLift: 0,      // 0 down .. 1 sipping
  toast: 0,        // 0 down .. 1 raised in a toast
  point: 0,        // 0 down .. 1 pointing at the charts
  bagTouch: 0,     // 0 down .. 1 adjusting the bag strap
  chairReach: 0,   // 0 down .. 1 presenting the camp chair
  armForward: 0,   // how far the cup arm swings forward
  elbowBend: 0,    // extra flexion of the cup arm
  mood: 0,         // -1 grim .. +1 upbeat
  lean: 0,         // torso lean
  headTurn: 0,     // head turn
  entrance: 0,     // 0 off-stage .. 1 in place
  dock: 0,         // 0 full stage .. 1 compact dock
};

const INTENSITY = {
  calm: { cycle: 2.6, breath: 3.8, sway: 0.055, amplitude: 0.68 },
  normal: { cycle: 1.7, breath: 2.6, sway: 0.075, amplitude: 1.0 },
  energetic: { cycle: 1.15, breath: 1.9, sway: 0.095, amplitude: 1.3 },
};

let intensity = "normal";
let playing = true;
let docked = false;

// GSAP owns the motion.  The gait is a repeating timeline; pausing it freezes
// the character exactly where it stands.
const gaitTimeline = gsap.timeline({ repeat: -1, paused: true });
gaitTimeline.to(anim, { phase: Math.PI * 2, duration: INTENSITY.normal.cycle, ease: "none" });

const idleTimeline = gsap.timeline({ repeat: -1, paused: true, yoyo: true });
idleTimeline
  .to(anim, { breath: 1, duration: INTENSITY.normal.breath, ease: "sine.inOut" })
  .to(anim, { breath: 0, duration: INTENSITY.normal.breath, ease: "sine.inOut" });

const swayTimeline = gsap.timeline({ repeat: -1, paused: true, yoyo: true });
swayTimeline.to(anim, { sway: 1, duration: 4.4, ease: "sine.inOut" }).to(anim, { sway: 0, duration: 4.4, ease: "sine.inOut" });

// ---------------------------------------------------------------------------
// gestures
// ---------------------------------------------------------------------------
const GESTURES = ["stand", "sip", "point", "toast", "bag", "chair", "stand"];

const POSE_TARGETS = {
  stand: { cupLift: 0, toast: 0, point: 0, bagTouch: 0, chairReach: 0, headTurn: 0, lean: 0, armForward: 0, elbowBend: 0 },
  sip: { cupLift: 1, toast: 0, point: 0, bagTouch: 0, chairReach: 0, headTurn: 0.05, lean: 0.12, armForward: 0.42, elbowBend: -0.10 },
  point: { cupLift: 0, toast: 0, point: 1, bagTouch: 0, chairReach: 0, headTurn: -0.24, lean: 0.16, armForward: 1.02, elbowBend: 1.35 },
  toast: { cupLift: 0.15, toast: 1, point: 0, bagTouch: 0, chairReach: 0, headTurn: 0, lean: -0.08, armForward: -0.16, elbowBend: -0.12 },
  bag: { cupLift: 0, toast: 0, point: 0, bagTouch: 1, chairReach: 0, headTurn: 0.14, lean: 0.05, armForward: 0.14, elbowBend: -0.06 },
  chair: { cupLift: 0, toast: 0, point: 0, bagTouch: 0, chairReach: 1, headTurn: -0.34, lean: 0.04, armForward: 0.60, elbowBend: -0.16 },
};

let poseName = "stand";

function setPose(name, options = {}) {
  const target = POSE_TARGETS[name];
  if (!target) return;
  poseName = name;
  gsap.to(anim, {
    ...target,
    duration: options.duration ?? 0.8,
    ease: options.ease ?? "power3.inOut",
    overwrite: "auto",
  });
  if (poseBtn) {
    poseBtn.textContent = name === "stand" ? "Pose" : name.charAt(0).toUpperCase() + name.slice(1);
  }
}

function setMood(value) {
  gsap.to(anim, {
    mood: value,
    duration: 1.1,
    ease: "power2.inOut",
    overwrite: false,
  });
}

// The director keeps the character alive: a stride burst, then a sequence of
// gestures that use the cup, the chair and the bag.
const director = gsap.timeline({ repeat: -1, paused: true });
director
  .to(anim, { gait: 0.92, duration: 1.2, ease: "power2.inOut" }, 0)
  .to(anim, { gait: 0.30, duration: 1.8, ease: "power2.inOut" }, 1.7)
  // GSAP's signature is call(callback, params, position): the position must be
  // the third argument, otherwise the number is treated as a params list.
  .call(() => setPose("sip"), null, 0.5)
  .call(() => setPose("stand"), null, 3.6)
  .call(() => setPose("point"), null, 4.8)
  .call(() => setPose("stand"), null, 6.6)
  .call(() => setPose("chair"), null, 7.8)
  .call(() => setPose("stand"), null, 9.4)
  .call(() => setPose("toast"), null, 10.4)
  .call(() => setPose("stand"), null, 12.4);

function applyIntensity() {
  const config = INTENSITY[intensity];
  const base = INTENSITY.normal;
  // The timelines repeat forever, so their speed is changed with a time scale
  // rather than with duration(): resizing a repeating timeline leaves a
  // zero-length child tween, which GSAP cannot render.
  gaitTimeline.timeScale(base.cycle / config.cycle);
  idleTimeline.timeScale(base.breath / config.breath);
  swayTimeline.timeScale(intensity === "energetic" ? 1.25 : intensity === "calm" ? 0.75 : 1);
}

// ---------------------------------------------------------------------------
// entrance - the character walks in and settles
// ---------------------------------------------------------------------------
function entrance() {
  anim.entrance = 0;
  anim.gait = 0.85;
  gsap.to(anim, {
    entrance: 1,
    duration: 2.6,
    ease: "power1.inOut",
    onStart: () => gaitTimeline.play(),
  });
  gsap.to(anim, { gait: 0.30, duration: 1.2, delay: 1.9, ease: "power2.out" });
  gsap.fromTo(stage, { autoAlpha: 0 }, { autoAlpha: 1, duration: 0.7, ease: "power2.out" });
}

// ---------------------------------------------------------------------------
// render loop
// ---------------------------------------------------------------------------
const clock = new THREE.Clock();
let visible = true;
// When set, the camera is driven by hand instead of by the framing code.  It is
// used to inspect the model close up.
let cameraOverride = null;

function lerp(a, b, t) {
  return a + (b - a) * t;
}

function render() {
  requestAnimationFrame(render);
  if (!visible || document.hidden) return;

  const delta = Math.min(clock.getDelta(), 0.05);
  const t = clock.elapsedTime;
  const amp = INTENSITY[intensity].amplitude;
  const p = anim.phase;
  const gait = anim.gait * amp;
  const dock = anim.dock;

  // --- legs: a real stepping cycle, never a frozen stance ----------------
  const swing = 0.44 * Math.sin(p) * gait;
  legL.thigh.rotation.x = swing;
  legR.thigh.rotation.x = -swing;
  legL.knee.rotation.x = -Math.max(0, Math.sin(p + 2.1)) * 0.92 * gait;
  legR.knee.rotation.x = -Math.max(0, Math.sin(p + 2.1 + Math.PI)) * 0.92 * gait;
  legL.ankle.rotation.x = Math.max(0, Math.sin(p + 0.6)) * 0.28 * gait;
  legR.ankle.rotation.x = Math.max(0, Math.sin(p + 0.6 + Math.PI)) * 0.28 * gait;

  // --- the cup arm (viewer left) ------------------------------------------
  // The base pose holds the cup up in front of the chest, exactly as in the
  // reference artwork; a sip raises it towards the chin and a point extends
  // the arm towards the charts.
  const upperSwing = -0.24 - anim.armForward;
  const elbowAngle = -1.92 + anim.elbowBend;
  armL.upper.rotation.x = upperSwing + 0.07 * Math.sin(p) * gait;
  armL.fore.rotation.x = elbowAngle;
  // The cup arm swings outwards when the camp chair is presented.
  armL.shoulder.rotation.z = 0.02 - anim.armForward * 0.09 - anim.chairReach * 0.20;
  armL.hand.rotation.x = 0.14 + anim.cupLift * 0.28;

  // The cup tips towards the mouth when sipping and lifts for a toast.
  cupGroup.rotation.x = -0.30 - anim.cupLift * 0.50 + anim.toast * 0.12;
  cupGroup.position.y = -0.062 + anim.toast * 0.04;

  // --- the free arm (viewer right) -----------------------------------------
  // It hangs naturally and swings a little with the stride, and it lifts to the
  // strap when the bag is adjusted.
  armR.upper.rotation.x = -0.12 - 0.13 * Math.sin(p) * gait;
  armR.fore.rotation.x = -0.34 - anim.bagTouch * 0.60;
  armR.shoulder.rotation.z = -0.04 + anim.bagTouch * 0.16;
  armR.hand.rotation.x = 0.12;

  // --- torso, breathing and weight shift ----------------------------------
  const breath = anim.breath;
  chest.scale.set(1 + breath * 0.012, 1 + breath * 0.008, 0.74 + breath * 0.01);
  ribcage.scale.set(1 + breath * 0.010, 1 + breath * 0.006, 0.74 + breath * 0.008);
  spine.rotation.z = anim.sway * 0.05 * (INTENSITY[intensity].sway * 12);
  spine.rotation.x = -anim.lean * 0.12 - anim.mood * 0.03;
  hips.rotation.z = -anim.sway * 0.06;
  hips.position.y = 0.92 + Math.abs(Math.sin(p)) * 0.026 * gait + breath * 0.006;
  hips.rotation.y = anim.sway * 0.05;

  // --- head: it leads the mood --------------------------------------------
  head.rotation.x = -anim.mood * 0.10 + anim.sway * 0.03 + anim.cupLift * 0.10;
  head.rotation.y = anim.headTurn + Math.sin(t * 0.35) * 0.05;

  // --- the bag swings a little with the stride ---------------------------
  bag.rotation.x = Math.sin(p) * 0.04 * gait;
  bag.rotation.z = anim.bagTouch * 0.07;

  // --- the chair rocks very slightly, as a free-standing object does ------
  chair.rotation.z = Math.sin(t * 0.4) * 0.004;

  // --- entrance and framing ------------------------------------------------
  const entranceOffset = (1 - anim.entrance) * 2.1;
  character.position.x = entranceOffset;
  character.position.y = Math.sin(p * 2) * 0.008 * gait;

  // The camera drifts slightly so the scene never feels frozen, and it
  // reframes between the full stage and the compact dock.
  const driftX = Math.sin(t * 0.18) * 0.05;
  const driftY = Math.sin(t * 0.24) * 0.02;
  const zFull = fitDistance(2.00, 1.42);
  // The compact dock is a portrait crop of the analyst from the waist up.
  const zDock = fitDistance(1.05, 0.60);
  if (cameraOverride) {
    camera.position.set(cameraOverride[0], cameraOverride[1], cameraOverride[2]);
    camera.lookAt(cameraOverride[3], cameraOverride[4], cameraOverride[5]);
  } else {
    camera.position.x = lerp(0.55, 0.30, dock) + driftX;
    camera.position.y = lerp(1.38, 1.46, dock) + driftY;
    camera.position.z = lerp(zFull, zDock, dock);
    camera.lookAt(
      lerp(-0.20, 0.0, dock) + character.position.x * 0.3,
      lerp(0.96, 1.40, dock),
      0,
    );
  }

  renderer.render(scene, camera);
}

// ---------------------------------------------------------------------------
// resize and framing
// ---------------------------------------------------------------------------
function fitDistance(subjectHeight, subjectWidth) {
  const vFov = (camera.fov * Math.PI) / 180;
  const distV = subjectHeight / (2 * Math.tan(vFov / 2));
  const distH = subjectWidth / (2 * Math.tan(vFov / 2) * Math.max(camera.aspect, 0.2));
  return Math.max(distV, distH) * 1.04;
}

function resize() {
  const rect = wrap.getBoundingClientRect();
  const width = Math.max(1, Math.floor(rect.width));
  const height = Math.max(1, Math.floor(rect.height));
  renderer.setSize(width, height, false);
  camera.aspect = width / height;
  camera.updateProjectionMatrix();
}

if (typeof ResizeObserver !== "undefined") {
  new ResizeObserver(resize).observe(wrap);
}
window.addEventListener("resize", resize);

// ---------------------------------------------------------------------------
// controls
// ---------------------------------------------------------------------------
function setPlaying(value) {
  playing = value;
  if (value) {
    gaitTimeline.play();
    idleTimeline.play();
    swayTimeline.play();
    director.play();
  } else {
    gaitTimeline.pause();
    idleTimeline.pause();
    swayTimeline.pause();
    director.pause();
  }
  playIcon.textContent = value ? "❚❚" : "▶";
  playLabel.textContent = value ? "Pause" : "Play";
  playBtn.setAttribute("aria-pressed", value ? "false" : "true");
}

playBtn.addEventListener("click", () => setPlaying(!playing));

document.querySelectorAll(".eh-seg-btn").forEach((button) => {
  button.addEventListener("click", () => {
    intensity = button.dataset.intensity;
    document.querySelectorAll(".eh-seg-btn").forEach((other) => {
      other.classList.toggle("is-active", other === button);
    });
    applyIntensity();
  });
});

poseBtn.addEventListener("click", () => {
  const index = GESTURES.indexOf(poseName);
  const next = GESTURES[(index + 1 + GESTURES.length) % GESTURES.length] || "stand";
  setPose(next);
});

if (dockBtn) {
  dockBtn.addEventListener("click", () => {
    docked = !docked;
    document.body.classList.toggle("is-docked", docked);
    dockBtn.setAttribute("aria-pressed", docked ? "true" : "false");
    dockBtn.textContent = docked ? "Expand" : "Compact";
    gsap.to(anim, { dock: docked ? 1 : 0, duration: 0.7, ease: "power3.inOut", overwrite: "auto" });
    // The canvas has a new size: re-measure it.
    window.setTimeout(resize, 140);
  });
}

document.addEventListener("visibilitychange", () => {
  visible = !document.hidden;
});

// ---------------------------------------------------------------------------
// the assessment state, written by the terminal
// ---------------------------------------------------------------------------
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

let lastSignature = "";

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
    const mood = MOODS[condition];
    if (mood !== undefined) {
      if (mood >= 0.6) stateDot.classList.add("tone-good");
      else if (mood > -0.4) stateDot.classList.add("tone-warn");
      else stateDot.classList.add("tone-bad");
    }

    const signature = `${condition}|${direction}|${score.toFixed(0)}`;
    if (signature !== lastSignature) {
      const first = lastSignature === "";
      lastSignature = signature;
      setMood(mood ?? 0);
      // A state change is answered with a movement, not a caption.
      if (!first) {
        if (mood !== undefined && mood >= 0.6) setPose("toast", { duration: 1.0 });
        else if (mood !== undefined && mood <= -0.5) setPose("sip", { duration: 1.0 });
        else setPose("point", { duration: 1.0 });
      }
    }
  } catch (error) {
    stateText.textContent = "assessment state unavailable";
  }
}

// ---------------------------------------------------------------------------
// boot
// ---------------------------------------------------------------------------
// A small read-only handle so the motion can be inspected from the outside
// (the terminal, a test harness or the browser console).
window.economistHub = {
  anim,
  get playing() {
    return playing;
  },
  get intensity() {
    return intensity;
  },
  get pose() {
    return poseName;
  },
  get docked() {
    return docked;
  },
  // Drive the camera by hand: [camX, camY, camZ, lookX, lookY, lookZ].
  setCamera(view) {
    cameraOverride = view;
  },
  clearCamera() {
    cameraOverride = null;
  },
};

resize();
applyIntensity();
setPlaying(true);
entrance();
render();
pollState();
setInterval(pollState, 2000);
