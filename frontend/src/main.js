import "./fetchShare.js";
import { showPersona } from "./personaTab.js";
import { renderBeliefs } from "./beliefsTab.js";
import { renderTopics } from "./topicsTab.js";
import { renderPolitics } from "./politicsTab.js";
import { politicsWindow } from "./politicsWindow.js";
import { duration as _inWords, label as _timeLabel, syncClock, toHuman } from "./time.js";
import { showReview } from "./reviewTab.js";
import * as THREE from "three";
import { renderMovementTab, updateRouteOverlay } from "./movementLog.js";
import { renderArgumentsTab, openArgumentModal, renderStandingTab, openStandingModal } from "./socialTabs.js";
import { showSocial } from "./agreementsTab.js";
import { showComms } from "./commsTab.js";
import { showIntel } from "./intelTab.js";
import { showFandom } from "./fandomTab.js";
import { showEmergencies } from "./emergenciesTab.js";
import { showPurchases } from "./purchasesTab.js";
import { showHousehold } from "./householdTab.js";
import { updatePhoneAlerts } from "./phoneAlerts.js";
import "./wsHealth.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OrbitControls }
from "three/examples/jsm/controls/OrbitControls.js";
import { clone }
from "three/examples/jsm/utils/SkeletonUtils.js";
import { CSS2DRenderer, CSS2DObject }
from "three/examples/jsm/renderers/CSS2DRenderer.js";
import { VRButton } from "three/examples/jsm/webxr/VRButton.js";
import { XRControllerModelFactory }
from "three/examples/jsm/webxr/XRControllerModelFactory.js";
import {

  getPropTemplate,

  getCharacterTemplate,

  getFloorplanTemplate,

  resolveProp,

  resolveCharacter,

  resolveItem,

  getTemplate,

  getMaterialTemplate

} from "./templates";
const selectable = [];
const canvas = document.getElementById("c");
const raycaster =
  new THREE.Raycaster();
const modelCache = {};
const mouse =
  new THREE.Vector2();

// =========================================================
// MESHBANK  (resolve model ID → actual GLB path)
// =========================================================

let meshbank = {};

// Retried until it loads: when the server was restarting (502/503) the page used to give up, every model name was
// then fetched as a file ("/adult_female" 404) and every character stayed a capsule (live 2026-12-13). Once it
// loads after a failure, the capsules are dropped so the next update loads the real models.
let _meshbankTries = 0;
async function loadMeshbank() {
  try {
    const res = await fetch('/api/meshbank');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    meshbank = await res.json();
    if (_meshbankTries > 0) {
      for (const id of Object.keys(sims)) if (sims[id]?.userData?.fallback) _dropCharacterMesh(id);
    }
  } catch (e) {
    _meshbankTries++;
    console.warn('Meshbank unavailable, retrying', e);
    setTimeout(loadMeshbank, Math.min(15000, 1000 * _meshbankTries));
  }
}

// =========================================================
// ANIMBANK  (per-character stance/transition template mapping)
// =========================================================
// animBank[modelKey].stances = { standing: {idle,walk,run}, sitting_seat:
// {idle}, ... } and .transitions = [{from,to,template}, ...] — map each
// stance's idle/movement slot, and each authored stance-pair transition,
// to an animbank TEMPLATE id (animbank.html's Templates tab), not a raw
// clip, so this reuses the same reusable chain/variant abstraction as
// every other animation in the bank. Keyed the same way as meshbank (by
// the character's `model` field), since animbank derives its source key
// from the same GLB filename convention. See resolveLocomotionMap() below
// for the flattening into a single state->clip lookup, and animbank.js's
// STANCES config / backend/systems/posture.py for the matching key names.

let animBank = {};

// Retried like the meshbank (live 2026-12-14: loaded during a restart, it failed once and every character stood in a
// T-pose until a reload). Characters built meanwhile are rebuilt once it arrives, so they pick up their animations.
let _animBankTries = 0;
async function loadAnimBank() {
  try {
    const res = await fetch('/api/animbank');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    animBank = await res.json();
    if (_animBankTries > 0) for (const id of Object.keys(sims)) _dropCharacterMesh(id);
  } catch (e) {
    _animBankTries++;
    console.warn('Animbank unavailable, retrying', e);
    setTimeout(loadAnimBank, Math.min(15000, 1000 * _animBankTries));
  }
}

// Canonical stance -> animation_state key. Hardcoded fallback only — once
// world["definitions"]["stance_templates"] arrives (every full WS
// snapshot, see _applyState()), _rebuildStanceMaps() below overwrites
// these from that shared vocabulary (the same data posture.py's
// _idle_key() and animbank.js's Stances panel read), so adding a new
// stance/locomotion slot is a data edit in the Definitions editor, not a
// change in three separate files.
let _STANCE_IDLE_KEY = {
  standing: "idle", sitting_seat: "sit_idle", sitting_floor: "sit_idle_floor",
  lying: "lie_idle", crouching: "crouch_idle", crawling: "crawl_idle",
  fallen_front: "fallen_front_idle", fallen_back: "fallen_back_idle",
  leaning_wall: "leaning_idle", carry: "carry_idle",
  unconscious: "unconscious_idle", dead: "dead_idle", intoxicated: "intoxicated_idle",
  // dragging/pushing are NOT real c["posture"] values on the backend (see
  // posture.py's _IDLE_KEY, which deliberately excludes them, same as
  // carry) — movement.py drives their animation_state directly from the
  // dragged/pushed prop's own template fields. These entries exist purely
  // so an animbank-authored template can override the hardcoded
  // ANIM_LAYERS["drag_idle"/"pushing"] fallback, same mechanism as carry.
  dragging: "drag_idle", pushing: "pushing",
};
let _STANCE_MOVE_KEY = {
  standing_walk: "walk", standing_run: "run",
  crouching_move: "crouch_walk", crawling_move: "crawl",
  carry_move: "carry_walk",
  intoxicated_walk: "drunk_walk", intoxicated_run: "drunk_run",
  dragging_move: "drag_move",
};

// Rebuilds _STANCE_IDLE_KEY/_STANCE_MOVE_KEY from stance_templates, and
// adds an ANIM_LAYERS fallback for any stance-derived key that doesn't
// already have one hand-tuned — e.g. carry_walk deliberately mixes "walk"
// legs with a "carry_idle" upper body, never overwrite an existing entry.
function _rebuildStanceMaps(defs) {
  const stances = defs && defs.stance_templates;
  if (!stances || !Object.keys(stances).length) return;   // keep hardcoded fallback

  const idleKey = {};
  const moveKey = {};
  for (const entry of Object.values(stances)) {
    if (!entry.idle_key) continue;
    idleKey[entry.key] = entry.idle_key;
    if (!(entry.idle_key in ANIM_LAYERS)) {
      ANIM_LAYERS[entry.idle_key] = { lower: entry.idle_key, upper: entry.idle_key };
    }
    for (const m of (entry.moves || [])) {
      if (!m.key) continue;
      moveKey[`${entry.key}_${m.slot}`] = m.key;
      if (!(m.key in ANIM_LAYERS)) {
        ANIM_LAYERS[m.key] = { lower: m.key, upper: m.key };
      }
    }
  }
  _STANCE_IDLE_KEY = idleKey;
  _STANCE_MOVE_KEY = moveKey;
}

// Resolves a character's stance/transition state->template mapping down to
// state->clip, using each template's first chain step (the loopable clip)
// — the live game only plays one continuous clip per stance/transition
// state, not a full template chain/notify sequence.
function resolveLocomotionMap(modelKey) {
  const src = animBank[modelKey];
  if (!src) return null;

  const templates = animBank._templates || {};
  const clipOf = (templateId) => templates[templateId]?.chain?.[0]?.clip;
  const resolved = {};

  for (const [stance, slots] of Object.entries(src.stances || {})) {
    for (const [slot, templateId] of Object.entries(slots || {})) {
      const clip = clipOf(templateId);
      if (!clip) continue;
      const key = slot === "idle" ? _STANCE_IDLE_KEY[stance] : _STANCE_MOVE_KEY[`${stance}_${slot}`];
      if (key) resolved[key] = clip;
    }
  }

  for (const t of (src.transitions || [])) {
    const clip = clipOf(t.template);
    if (clip) resolved[`${t.from}_to_${t.to}`] = clip;
  }

  // Legacy fallback — sources not yet migrated by animbank.js (e.g. an
  // animbank.json saved before this change and never reopened in the
  // authoring tool) still work via the old flat locomotion map.
  for (const [state, templateId] of Object.entries(src.locomotion || {})) {
    if (resolved[state]) continue;
    const clip = clipOf(templateId);
    if (clip) resolved[state] = clip;
  }

  return Object.keys(resolved).length ? resolved : null;
}

// Per-character-template override, one tier more specific than
// resolveLocomotionMap()'s per-shared-model one — authored in the
// Character Creator's Animation Mapping tab (animbank.json's
// _character_overrides bucket), keyed by c["template"] (the
// character_templates id a character was spawned from), not by the
// shared model/mesh key. Unlike resolveLocomotionMap, each key's
// lower/upper are resolved independently so a character can override
// just the upper body (e.g. "eat") without forcing its lower body away
// from whatever ANIM_LAYERS/locomotionMap would otherwise pick (many
// interaction states are asymmetric, e.g. sit_eat's sit_idle legs).
function resolveCharacterOverrideMap(templateId) {
  const src = animBank._character_overrides?.[templateId];
  if (!src) return null;

  const templates = animBank._templates || {};
  const clipOf = (id) => templates[id]?.chain?.[0]?.clip;
  const resolved = {};

  for (const [key, slots] of Object.entries(src)) {
    const lower = slots.lower && clipOf(slots.lower);
    const upper = slots.upper && clipOf(slots.upper);
    if (lower || upper) resolved[key] = { lower, upper };
  }

  return Object.keys(resolved).length ? resolved : null;
}

function resolveModel(modelRef) {
  if (!modelRef) return null;
  // If it's a meshbank key, return the mesh path
  const asset = meshbank[modelRef];
  if (asset?.mesh) return asset.mesh;
  // Backward compat: raw paths pass through -- a bare meshbank key isn't one (the meshbank hasn't loaded yet)
  return /[\/.]/.test(modelRef) ? modelRef : null;
}

// Confirmed live bug: meshbank.html's editor lets you set a per-asset
// Scale X/Y/Z and saves it into meshbank[key].transform.scale, but the
// live game viewer only ever read `asset.mesh` (resolveModel() above) --
// it never looked at `asset.transform` at all, so a scale change made
// and saved in the mesh bank had zero effect on how the model actually
// renders in-game. This returns that saved scale (default 1/1/1, same
// as meshbank.js's own ensureTransform() default) for a caller to apply
// to the loaded THREE object.
function resolveModelScale(modelRef) {
  let asset = meshbank[modelRef];
  if (!asset) {
    // Confirmed live bug: a prop_templates entry can store the .glb
    // PATH directly (e.g. stove_andf_oven's "/resources/props/
    // stove_and_oven.glb") instead of a meshbank key -- resolveModel()
    // above already tolerates both forms when picking which file to
    // LOAD ("backward compat: raw paths pass through"), but this only
    // ever looked the ref up as a meshbank KEY, so a raw-path prop's
    // saved scale was silently never found (always fell back to 1/1/1,
    // no matter what was set and saved in the mesh bank editor). Fall
    // back to matching by the asset's own .mesh path instead.
    asset = Object.values(meshbank).find(a => a.mesh === modelRef);
  }
  const scale = asset?.transform?.scale;
  return {
    x: scale?.x ?? 1,
    y: scale?.y ?? 1,
    z: scale?.z ?? 1,
  };
}

// The meshbank asset behind a model ref: a meshbank key, or (raw-path props) the asset whose .mesh is that path.
function resolveMeshAsset(modelRef) {
  if (!modelRef) return null;
  return meshbank[modelRef] || Object.values(meshbank).find(a => a.mesh === modelRef) || null;
}

// The meshbank's per-asset settings, applied in the game (until 2026-11-26 only transform.scale was; position,
// rotation, pivot, snap_to_ground and snap_to_grid were saved by meshbank.html and read by nothing):
//
//   transform.rotation / .scale  -- applied to the model, as the meshbank viewer shows it;
//   snap_to_ground (or pivot bottom_center) -- the model's lowest point on the floor;
//   pivot top_center (ceiling-mounted)      -- its highest point at the mount height;
//   pivot rear_center / front_center        -- its back / front at the placement point (against the wall);
//   snap_to_grid -- centred over its footprint: the prop's own tiles (a sofa over both of its tiles, not hanging off
//                   the first one), the tile it stands on otherwise;
//   transform.position -- a manual nudge on top of all that.
//
// Everything goes on an inner group, so the model's own position stays the plain tile position the update code sets.
// The model's bounds are measured once, here, in its rest pose. `footprint` is [{dx,dy}, ...] (prop templates' size);
// `wallMounted` skips the footprint centring (the wall edge offset places those).
function applyMeshbankPlacement(model, asset, { footprint = null, ceiling = false, wallMounted = false } = {}) {
  const inner = new THREE.Group();
  inner.name = "_meshbankPlacement";
  while (model.children.length) inner.add(model.children[0]);
  model.add(inner);
  if (!asset) return inner;

  const t = asset.transform || {};
  const r = t.rotation || {};
  const sc = t.scale || {};
  inner.rotation.set(THREE.MathUtils.degToRad(r.x || 0), THREE.MathUtils.degToRad(r.y || 0),
                     THREE.MathUtils.degToRad(r.z || 0));
  inner.scale.set(sc.x ?? 1, sc.y ?? 1, sc.z ?? 1);

  // bounds in the model's own frame (its tile position / wall turn taken out for the measurement)
  const keep = [model.position.clone(), model.quaternion.clone(), model.scale.clone()];
  model.position.set(0, 0, 0); model.quaternion.identity(); model.scale.set(1, 1, 1);
  model.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(inner, true);
  model.position.copy(keep[0]); model.quaternion.copy(keep[1]); model.scale.copy(keep[2]);
  model.updateMatrixWorld(true);
  if (box.isEmpty()) return inner;

  const p = asset.placement || {};
  const off = new THREE.Vector3();
  if (ceiling) {
    if (p.pivot === "top_center" || p.snap_to_ground) off.y = -box.max.y;
  } else if (p.snap_to_ground || p.pivot === "bottom_center") {
    off.y = -box.min.y;
  }
  if (p.pivot === "rear_center") off.z = -box.min.z;
  else if (p.pivot === "front_center") off.z = -box.max.z;
  if (p.snap_to_grid && !wallMounted) {
    const cells = (Array.isArray(footprint) && footprint.length) ? footprint : [{ dx: 0, dy: 0 }];
    const dxs = cells.map(c => c.dx || 0), dys = cells.map(c => c.dy || 0);
    const fx = (Math.min(...dxs) + Math.max(...dxs)) / 2;    // tile x -> world x
    const fz = (Math.min(...dys) + Math.max(...dys)) / 2;    // tile y -> world z
    const centre = box.getCenter(new THREE.Vector3());
    off.x = fx - centre.x;
    if (p.pivot !== "rear_center" && p.pivot !== "front_center") off.z = fz - centre.z;
  }
  const pos = t.position || {};
  inner.position.set(off.x + (pos.x || 0), off.y + (pos.y || 0), off.z + (pos.z || 0));
  return inner;
}
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x20242a);

const loadingProps = {};
const loadingCharacters = {};
const floorRegistry = {};
const wallRegistry = {};
const WALL_HEIGHT = 2.8;
const WALL_THICKNESS = 0.08;

// Per the user's explicit ask: a ceiling_mounted prop template
// (ceiling_light/pendant_light -- both real prop_templates entries with
// no GLB model, so they always render via createFallbackProp's cylinder
// placeholder below) was placed at the exact same y=0.5 floor height as
// every other prop -- confirmed live: they showed up as opaque blobs
// sitting on the floor instead of hanging fixtures. CEILING_PROP_Y sits
// just under WALL_HEIGHT (a small drop, like a real pendant fixture);
// CEILING_PROP_OPACITY makes them mostly see-through so a ceiling light
// doesn't visually block the room underneath from this isometric camera.
const CEILING_PROP_Y = WALL_HEIGHT - 0.3;
const CEILING_PROP_OPACITY = 0.2;
const textureLoader =
  new THREE.TextureLoader();

const materialCache = {};

const camera = new THREE.OrthographicCamera(
  -20,
  20,
  12,
  -12,
  0.1,
  1000
);

camera.position.set(20, 20, 20);
camera.lookAt(0, 0, 0);

const renderer = new THREE.WebGLRenderer({
  canvas,
  antialias: true
});

renderer.setSize(window.innerWidth, window.innerHeight);

// =========================================================
// WEBXR (VR director-mode -- see frontend/src/operator_view.js)
// =========================================================
// The desktop `camera` above is Orthographic, isometric -- WebXR's
// stereoscopic rendering requires a real PerspectiveCamera (confirmed via
// research: an orthographic camera cannot drive a headset). Rather than
// replacing the desktop view, this adds a genuinely separate render path
// alongside it: a PerspectiveCamera parented inside `xrDolly` (the
// player's rig -- moving the dolly moves the player through the world;
// the headset's own head-tracking rides on top of that, same as any
// standard three.js WebXR "room + locomotion" setup). `animate()` below
// picks whichever camera is active each frame based on
// renderer.xr.isPresenting.
renderer.xr.enabled = true;

const xrCamera = new THREE.PerspectiveCamera(70, window.innerWidth / window.innerHeight, 0.05, 1000);
const xrDolly = new THREE.Group();
xrDolly.add(xrCamera);
xrDolly.position.set(0, 1.6, 8);   // start a few tiles back from map origin, eye height
scene.add(xrDolly);

const xrControllerModelFactory = new XRControllerModelFactory();
const xrControllers = [0, 1].map(i => {
  const controller = renderer.xr.getController(i);
  controller.userData.inputSource = null;
  controller.addEventListener("connected", (event) => {
    controller.userData.inputSource = event.data;
  });
  controller.addEventListener("disconnected", () => {
    controller.userData.inputSource = null;
  });

  // Laser pointer -- a simple line from the controller into the scene,
  // used both to show where it's aimed and as the raycast direction for
  // character selection (see updateXRFrame() below).
  const rayGeometry = new THREE.BufferGeometry().setFromPoints([
    new THREE.Vector3(0, 0, 0),
    new THREE.Vector3(0, 0, -5),
  ]);
  const ray = new THREE.Line(rayGeometry, new THREE.LineBasicMaterial({ color: 0xffe066 }));
  ray.name = "ray";
  ray.scale.z = 1;
  controller.add(ray);

  const grip = renderer.xr.getControllerGrip(i);
  grip.add(xrControllerModelFactory.createControllerModel(grip));
  xrDolly.add(controller);
  xrDolly.add(grip);

  return controller;
});

// The character (if any) each controller is currently pointed at --
// operator_view.js reads this on a trigger/squeeze press rather than
// re-raycasting itself, since updateXRFrame() below already does it once
// per controller per frame.
const xrHover = { 0: null, 1: null };

// Whether VR director-mode is currently toggled on (see
// operator_view.js's squeeze-hold handler) -- purely a render-time cue
// (ray tint) since this file has no other concept of "director mode" of
// its own; operator_view.js owns the actual state and gesture logic.
let _xrDirectorModeActive = false;
window.setDirectorModeActive = (active) => { _xrDirectorModeActive = !!active; };
window.getDirectorModeActive = () => _xrDirectorModeActive;

function updateXRFrame(){
  if (!renderer.xr.isPresenting) return;

  // Thumbstick locomotion -- standard Quest/Touch axes layout (axes[2]/
  // axes[3] on the primary/left stick; axes[0]/axes[1] are the touchpad
  // on older profiles and unused here). Moves the dolly along the
  // horizontal plane, oriented to the *camera's* current facing so
  // "forward" always means "the way you're looking."
  const raycaster = new THREE.Raycaster();
  const tmpMatrix = new THREE.Matrix4();
  const forward = new THREE.Vector3();
  xrCamera.getWorldDirection(forward);
  forward.y = 0;
  forward.normalize();
  const right = new THREE.Vector3().crossVectors(forward, new THREE.Vector3(0, 1, 0));

  xrControllers.forEach((controller, i) => {
    const gamepad = controller.userData.inputSource?.gamepad;
    // the LEFT stick glides (the right one turns and flies -- src/vrDebug.js); faster the bigger the viewer has scaled
    // themselves (a giant over a tabletop map covers it in a few strides)
    const isLeft = controller.userData.inputSource?.handedness !== "right";
    if (isLeft && gamepad && gamepad.axes.length >= 4) {
      const [, , stickX, stickY] = gamepad.axes;
      const DEAD_ZONE = 0.15;
      const SPEED = 0.06 * xrDolly.scale.x;
      if (Math.abs(stickX) > DEAD_ZONE || Math.abs(stickY) > DEAD_ZONE) {
        xrDolly.position.addScaledVector(right, stickX * SPEED);
        xrDolly.position.addScaledVector(forward, -stickY * SPEED);
      }
    }

    // Raycast from this controller's pointing direction against the
    // character models (sims{}) so operator_view.js knows what a
    // trigger/squeeze press should act on.
    tmpMatrix.identity().extractRotation(controller.matrixWorld);
    raycaster.ray.origin.setFromMatrixPosition(controller.matrixWorld);
    raycaster.ray.direction.set(0, 0, -1).applyMatrix4(tmpMatrix);

    const hits = raycaster.intersectObjects(Object.values(sims), true)
      .filter(h => !h.object.userData?.ignoreRaycast);
    let hitCharId = null;
    if (hits.length) {
      let obj = hits[0].object;
      while (obj && !obj.userData?.type) obj = obj.parent;
      if (obj?.userData?.type === "character") hitCharId = obj.userData.id;
    }
    xrHover[i] = hitCharId;
    const rayColor = hitCharId ? 0x66ff99 : (_xrDirectorModeActive ? 0xff6644 : 0xffe066);
    controller.getObjectByName("ray").material.color.set(rayColor);
  });
}

// Read-only hooks for frontend/src/operator_view.js -- it has no other
// way to reach this module's private renderer/scene/dolly/controller
// state (this file's established convention is window.* getters, not ES
// exports -- see window.getSelectedCharacterId above this session).
window.getXRContext = () => ({
  renderer, scene, dolly: xrDolly, camera: xrCamera, controllers: xrControllers, hover: xrHover, sims,
});
// src/vrDebug.js's per-frame work (menus, grab-to-move) runs from animate(), after updateXRFrame()
window.xrFrameHooks = window.xrFrameHooks || [];
// a character as the latest world snapshot has them (for the in-headset panels)
window.getWorldCharacter = (id) => _worldState?.characters?.[id] || null;
window.getWorldTick = () => _worldState?.tick || 0;
window.setSelectedCharacterId = (id) => {
  selectedCharacterId = id;
  if (id) renderCharacterInspector(id);
};

// VR entry is operator_view.html-only (director-mode's own surface, see
// frontend/src/operator_view.js) -- the plain game viewer (index.html)
// doesn't load operator_view.js and has no #directorPanel element, so
// this button simply never appears there.
if (document.getElementById("directorPanel")) {
  const vrButton = VRButton.createButton(renderer);
  vrButton.style.zIndex = "9999";
  document.body.appendChild(vrButton);
}

// =========================================================
// CSS2D RENDERER  (speech bubbles)
// =========================================================

const cssRenderer = new CSS2DRenderer();
cssRenderer.setSize(window.innerWidth, window.innerHeight);
cssRenderer.domElement.style.position = "absolute";
cssRenderer.domElement.style.top = "0";
cssRenderer.domElement.style.pointerEvents = "none";
document.body.appendChild(cssRenderer.domElement);

const controls = new OrbitControls(
  camera,
  renderer.domElement
);

controls.enableDamping = true;
// Floor for how far out the camera can scroll -- with no minZoom, a user
// could zoom out indefinitely while the server's viewport window stayed
// capped at its widest tier's radius (see main.py::_view_radius()), leaving
// everything past that ring unloaded/black instead of streaming more in.
// Set just below the tier-0 threshold in _updateViewport() below so the
// widest radius tier is always reachable but nothing goes further than it
// actually covers.
controls.minZoom = 0.15;

window.addEventListener("resize", ()=>{

  renderer.setSize(
    window.innerWidth,
    window.innerHeight
  );

  cssRenderer.setSize(
    window.innerWidth,
    window.innerHeight
  );

  const aspect =
    window.innerWidth /
    window.innerHeight;

  camera.left = -20 * aspect;
  camera.right = 20 * aspect;

  camera.top = 12;
  camera.bottom = -12;

  camera.updateProjectionMatrix();
});

// =========================================================
// CLOCK PANEL -- date/weekday above a round analog clock face, the
// current time_scale multiplier below it. Neither world["calendar"] nor
// time_scale are part of the WS snapshot/delta payload (api/view.py
// doesn't carry either), so this polls the existing /admin/state
// endpoint directly on a plain interval rather than needing a new field
// threaded through the whole delta-broadcast path for something that
// only needs to refresh a couple times a minute. Built entirely in JS
// (not static HTML in index.html/operator_view.html) since it's shared,
// generic UI with no page-specific behavior -- one function call here
// covers both pages with nothing to keep in sync between two HTML files.
// =========================================================

// Shared with renderCharacterInspector()'s sleep-wake-time display below
// (module scope, not inside the IIFE, so both can read/write it) -- the
// most recently fetched calendar plus the world tick it corresponds to,
// used to project "wake up at <tick>" into a real date/time-of-day.
let _lastCalendar = null;
let _lastCalendarWorldTick = null;

(function setupClockPanel(){
  const ADMIN_BASE = `/admin`;   // same origin (nginx proxies it): a page served from :3000 may not reach :8000 (the Claude app's browser blocks it)

  const toggleBtn = document.createElement("button");
  toggleBtn.id = "clockToggleBtn";
  toggleBtn.title = "Toggle clock";
  toggleBtn.textContent = "🕓";
  Object.assign(toggleBtn.style, {
    position: "fixed", top: "10px", left: "54px", zIndex: 9999,
    width: "34px", height: "34px", background: "rgba(0,0,0,0.85)",
    color: "white", border: "1px solid #444", borderRadius: "6px",
    fontSize: "16px", cursor: "pointer",
  });
  document.body.appendChild(toggleBtn);

  // Bottom-left, floating over the 3D viewport itself rather than
  // docked in the top chrome row -- that row (icon buttons + the event
  // timeline) and the left column (outliner, full viewport height once
  // expanded) already fill essentially all available space at this
  // window size; a game-HUD-style corner widget over the 3D view avoids
  // fighting either for room. Clear of the Director Panel, which docks
  // bottom-RIGHT on operator_view.html.
  const panel = document.createElement("div");
  panel.id = "clockPanel";
  Object.assign(panel.style, {
    position: "fixed", bottom: "10px", left: "270px", zIndex: 9000,
    width: "150px", background: "rgba(0,0,0,0.82)", border: "1px solid #444",
    borderRadius: "6px", color: "white", fontFamily: "monospace",
    boxSizing: "border-box", padding: "8px", textAlign: "center",
  });
  panel.innerHTML = `
    <div id="clockDateLine" style="font-size:12px; margin-bottom:4px;">--</div>
    <svg id="clockFace" viewBox="0 0 100 100" width="110" height="110" style="display:block; margin:0 auto;">
      <circle cx="50" cy="50" r="47" fill="#1a1a1a" stroke="#666" stroke-width="2"/>
      ${Array.from({length: 12}, (_, i) => {
        const angle = (i / 12) * Math.PI * 2;
        const x1 = 50 + Math.sin(angle) * 41, y1 = 50 - Math.cos(angle) * 41;
        const x2 = 50 + Math.sin(angle) * 46, y2 = 50 - Math.cos(angle) * 46;
        return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#888" stroke-width="1.5"/>`;
      }).join("")}
      <text id="clockDayNightIcon" x="50" y="70" text-anchor="middle" font-size="12">☀️</text>
      <line id="clockHourHand" x1="50" y1="50" x2="50" y2="28" stroke="#eee" stroke-width="3.5" stroke-linecap="round"/>
      <line id="clockMinuteHand" x1="50" y1="50" x2="50" y2="16" stroke="#9cf" stroke-width="2.5" stroke-linecap="round"/>
      <circle cx="50" cy="50" r="2.5" fill="#f66"/>
    </svg>
    <div id="clockScaleLine" style="font-size:11px; margin-top:6px; opacity:.8;">--</div>
  `;
  document.body.appendChild(panel);

  toggleBtn.addEventListener("click", () => {
    panel.style.display = panel.style.display === "none" ? "" : "none";
  });

  const WEEKDAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  async function refreshClock(){
    let data;
    try {
      const res = await fetch(`${ADMIN_BASE}/state`);
      data = await res.json();
    } catch {
      return;   // best-effort -- keep the last-known display rather than blanking it
    }
    const cal = data.calendar || {};
    const hour = cal.hour ?? 0, minute = cal.minute ?? 0;
    _lastCalendar = cal;
    _lastCalendarWorldTick = _worldState.tick ?? null;
    applyDayNight(cal.minute_of_day ?? (hour * 60 + minute));

    document.getElementById("clockDateLine").textContent =
      `${(cal.weekday || WEEKDAY_ORDER[0]).slice(0, 3)}, ${MONTH_NAMES[(cal.month || 1) - 1]} ${cal.day ?? "?"}, ${cal.year ?? "?"}`;

    // Daytime taken as 6am-8pm, matching this project's own dusk/dawn
    // framing elsewhere (e.g. streetlight/lighting logic) rather than a
    // strict sunrise/sunset calc -- there's no real seasonal daylight
    // model to compute an exact boundary from.
    const isDaytime = hour >= 6 && hour < 20;
    document.getElementById("clockDayNightIcon").textContent = isDaytime ? "☀️" : "🌙";

    const hourAngle = ((hour % 12) / 12) * 360 + (minute / 60) * 30;
    const minuteAngle = (minute / 60) * 360;
    document.getElementById("clockHourHand").setAttribute(
      "transform", `rotate(${hourAngle} 50 50)`);
    document.getElementById("clockMinuteHand").setAttribute(
      "transform", `rotate(${minuteAngle} 50 50)`);

    document.getElementById("clockScaleLine").textContent = `${data.time_scale ?? 1}x speed`;
  }

  refreshClock();
  setInterval(refreshClock, 3000);
})();

const _WEEKDAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const _MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// Projects the most recently fetched calendar (see _lastCalendar above)
// forward by a number of seconds (1 tick == 1 sim-second, this project's
// established convention) -- used to turn "wakes up in N ticks" into a
// real date + time-of-day rather than a bare tick count. Standard
// Gregorian month/leap-year math via a real Date object (the sim's own
// calendar values look like an ordinary real calendar, e.g.
// {year:2026,month:8,day:26,...}); weekday is advanced from the
// calendar's OWN weekday field by whole days elapsed rather than trusting
// JS Date's day-of-week, in case the sim's own convention ever drifts
// from real-world Gregorian weekdays.
function _projectCalendarForward(cal, seconds){
  if(!cal || cal.year == null) return null;
  const base = new Date(Date.UTC(cal.year, (cal.month || 1) - 1, cal.day || 1, cal.hour || 0, cal.minute || 0, cal.second || 0));
  const daysBefore = Math.floor(base.getTime() / 86400000);
  base.setUTCSeconds(base.getUTCSeconds() + seconds);
  const daysAfter = Math.floor(base.getTime() / 86400000);
  const daysElapsed = daysAfter - daysBefore;

  const startIdx = _WEEKDAY_ORDER.indexOf(cal.weekday);
  const weekday = startIdx >= 0
    ? _WEEKDAY_ORDER[((startIdx + daysElapsed) % 7 + 7) % 7]
    : null;

  return {
    year: base.getUTCFullYear(), month: base.getUTCMonth() + 1, day: base.getUTCDate(),
    hour: base.getUTCHours(), minute: base.getUTCMinutes(), second: base.getUTCSeconds(), weekday,
  };
}

function _formatProjectedTime(proj){
  if(!proj) return null;
  // 24-hour, per the user's ask (2026-11-23): "Mon, Nov 23 17:05"
  const weekdayLabel = proj.weekday ? `${proj.weekday.slice(0, 3)}, ` : "";
  return `${weekdayLabel}${_MONTH_NAMES[proj.month - 1]} ${proj.day} ${String(proj.hour).padStart(2, "0")}:${String(proj.minute).padStart(2, "0")}`;
}

// Per the user's explicit ask: "Recent Memories" must show WHEN each one
// was committed. tick == a real in-game second (sim_loop.py's own
// convention), so a memory's own tick projects against the last-fetched
// live calendar exactly like the "Wakes up: ..." display above does --
// this works for a PAST tick too (a negative seconds delta), not just a
// future one.
// "14:05:32" -- the clock time of one line in a conversation.
function _clockAt(tick){
  if(!_lastCalendar || _lastCalendarWorldTick == null || tick == null) return "";
  const proj = _projectCalendarForward(_lastCalendar, tick - _lastCalendarWorldTick);
  if(!proj || proj.hour == null) return "";
  const p2 = (n) => String(n ?? 0).padStart(2, "0");
  return `${p2(proj.hour)}:${p2(proj.minute)}${proj.second != null ? ":" + p2(proj.second) : ""}`;
}

function _formatMemoryTimestamp(tick){
  if(!_lastCalendar || _lastCalendarWorldTick == null || tick == null) return null;
  const proj = _projectCalendarForward(_lastCalendar, tick - _lastCalendarWorldTick);
  return _formatProjectedTime(proj);
}

// Sim date and time of a tick, for display -- per the user's ask (2026-11-23), durations, planned ends and "how long
// ago" are shown as a datetime, never as a count of ticks. "—" before the first calendar has arrived.
function _dateTimeAt(tick){
  return (tick == null ? null : _formatMemoryTimestamp(tick)) || "—";
}
syncClock();
window._simDateTimeAt = _dateTimeAt;      // for the other panels (personaTab.js)

const ambientLight = new THREE.AmbientLight(0xffffff, 0.6);
scene.add(ambientLight);

const light = new THREE.DirectionalLight(
  0xffffff,
  1
);

// Day and night follow the sim clock: full light by day, dim and blue-ish at night, dawn and dusk in between --
// before this the scene was lit like noon around the clock, so a household asleep at 1 a.m. looked like it was
// sleeping in broad daylight.
function _daylight(minuteOfDay){
  const m = ((minuteOfDay ?? 720) % 1440 + 1440) % 1440;
  const ramp = (a, b) => Math.min(1, Math.max(0, (m - a) / (b - a)));
  return m < 720 ? ramp(5 * 60, 7 * 60 + 30) : 1 - ramp(18 * 60 + 30, 21 * 60);
}
function applyDayNight(minuteOfDay){
  const d = _daylight(minuteOfDay);
  ambientLight.intensity = 0.18 + 0.42 * d;
  light.intensity = 0.12 + 0.88 * d;
  ambientLight.color.setRGB(0.55 + 0.45 * d, 0.6 + 0.4 * d, 0.85 + 0.15 * d);
}

light.position.set(10,20,10);

scene.add(light);

const loader = new GLTFLoader();

const characterAnimations = {};
const sims = {};
const characterAttachments = {};
const speechBubbles = {};   // id → { cssObject, div }
const thoughtBubbles = {};  // id → { cssObject, div }  -- debug-only, see DEBUG OVERLAY SETTINGS
const badges = {};          // id → { cssObject, div }  -- debug-only, see DEBUG OVERLAY SETTINGS
const debugEventBubbles = {}; // id → { cssObject, div } -- debug-only, action/activity/reaction/violation

// Currently selected character (perception debug overlay -- vision/hearing
// rings + LOS lines, only ever shown for this one character). Nothing else
// in this file previously tracked "who is selected" as real state -- the
// inspector panel is otherwise transient DOM writes with no backing variable.
let selectedCharacterId = null;
// So renderCharacterInspector() can tell the server which character to keep
// tracking regardless of camera viewport -- see _build_delta()'s selected-
// character carve-out in main.py. Set once connectWS() actually opens a socket.
let _wsRef = null;
let _lastNotifiedSelectionId = undefined;   // distinct from null (no selection) and any real id
// Per the user's explicit ask: nothing selected -> Inspector hidden
// entirely. It closes with its X, not by clicking elsewhere (2026-12-28).
// See the pointerdown handler below and _applyInspectorVisibility().
let _somethingSelected = false;
// Ground-ring highlight that follows whichever character is currently
// selected -- created lazily on first use, re-parented onto the newly
// selected character's own model (sims[id]) so it moves/rotates with them
// for free instead of needing its own per-frame position sync against
// world coordinates. See updateSelectionOverlay(), called from animate().
let _selectionRing = null;
let _selectionRingParent = null;
const props = {};
const propNodes = {};        // prop.id → { anchors, targets, ikHands } Maps of named Object3Ds
const propAnimations = {};   // prop.id → { mixer, actions, currentState }
const placedItems = {};      // item.id → THREE object (dropped/delivered items, e.g. a newspaper)
// houses closed unless someone in them is selected (see "HOUSES: CLOSED UNLESS ..." below)
const _tileBuilding = {};          // "x_y" -> building id (from the floor tiles)
const _houseTiles = {};            // building id -> {"x_y": [x, y]}
const _ceilings = {};              // building id -> InstancedMesh
const _ceilingCount = {};
const _seeThroughHouses = new Set((() => { try { return JSON.parse(localStorage.getItem("houses.seeThrough") || "[]"); } catch(e){ return []; } })());
let _openHousesCache = new Set();
const _CEILING_GEO = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
const _CEILING_MAT = new THREE.MeshStandardMaterial({ color: 0x5c4f45, roughness: 0.9,
  polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });   // drawn over the wall tops, no z-fighting
const _NEIGHBOUR = { north: [0, -1], south: [0, 1], west: [-1, 0], east: [1, 0] };
const _ndc = new THREE.Vector3();
let _houseFrame = 0;
let _ghosted = false;
const _houseNames = {};             // building id -> household name (from the household list)
const _houseLabels = {};            // building id -> CSS2DObject over the house
const loadingPlacedItems = {};
const worldObjects = {};     // world_object.id → THREE object (service-worker-spawned props, e.g. mail bundles)
const loadingWorldObjects = {};
const responders = {};       // responder.id → THREE object (police/medical/fire, en route or just arrived)
const tiles = {};

// Reusable vectors for IK (avoid GC pressure)
const _ikA = new THREE.Vector3();
const _ikB = new THREE.Vector3();

let definitions = {};
function createWallMaterial(wallData){

  const texture =
    getMaterialTexture(
      wallData.material
    );

  if(texture){

    return new THREE.MeshStandardMaterial({
      map:         texture,
      transparent: true,
      opacity:     1
    });
  }

  // No texture asset — fall back to the material's flat color (e.g. paint
  // swatches) before resorting to the generic wall/door/window defaults.
  const materialTemplate =
    getMaterialTemplate(
      definitions,
      wallData.material
    );

  if(materialTemplate?.color){

    return new THREE.MeshStandardMaterial({
      color:       parseInt(materialTemplate.color.replace("#", ""), 16),
      transparent: true,
      opacity:     1
    });
  }

  let color = 0xdddddd;

  if(wallData.type === "door"){
    color = 0x996633;
  }

  if(wallData.type === "window"){
    color = 0x66ccff;
  }

  return new THREE.MeshStandardMaterial({
    color,
    transparent: true,
    opacity:     1
  });
}
function createWallMesh(
  x,
  y,
  side,
  wallData
){

  const horizontal =
    side === "north"
    || side === "south";

  const width =
    horizontal
    ? 1
    : WALL_THICKNESS;

  const depth =
    horizontal
    ? WALL_THICKNESS
    : 1;

  const geo =
    new THREE.BoxGeometry(
      width,
      WALL_HEIGHT,
      depth
    );

  const mat =
    createWallMaterial(wallData);

  const mesh =
    new THREE.Mesh(geo, mat);

  // =========================
  // POSITION
  // =========================

  let px = x;
  let pz = y;

  if(side === "north"){
    pz -= 0.5;
  }

  if(side === "south"){
    pz += 0.5;
  }

  if(side === "west"){
    px -= 0.5;
  }

  if(side === "east"){
    px += 0.5;
  }

  mesh.position.set(
    px,
    WALL_HEIGHT / 2,
    pz
  );

  mesh.castShadow = true;
  mesh.receiveShadow = true;

  return mesh;
}
function createDoorSegment(
  x,
  y,
  side,
  wallData
){

  const group = new THREE.Group();

  const horizontal =
    side === "north"
    || side === "south";

  const frameThickness = 0.12;
  const doorWidth = 0.55;

  const leftWidth =
    (1 - doorWidth) / 2;

  const sideGeo =
    horizontal
    ? new THREE.BoxGeometry(
        leftWidth,
        WALL_HEIGHT,
        WALL_THICKNESS
      )
    : new THREE.BoxGeometry(
        WALL_THICKNESS,
        WALL_HEIGHT,
        leftWidth
      );

  const topGeo =
    horizontal
    ? new THREE.BoxGeometry(
        doorWidth,
        0.45,
        WALL_THICKNESS
      )
    : new THREE.BoxGeometry(
        WALL_THICKNESS,
        0.45,
        doorWidth
      );

  const mat =
    createWallMaterial(wallData);

  const left = new THREE.Mesh(sideGeo, mat);
  const right = new THREE.Mesh(sideGeo, mat);
  const top = new THREE.Mesh(topGeo, mat);

  if(horizontal){

    left.position.x =
      -0.5 + leftWidth / 2;

    right.position.x =
      0.5 - leftWidth / 2;

    top.position.y =
      WALL_HEIGHT / 2 - 0.225;
  }

  else {

    left.position.z =
      -0.5 + leftWidth / 2;

    right.position.z =
      0.5 - leftWidth / 2;

    top.position.y =
      WALL_HEIGHT / 2 - 0.225;
  }

  group.add(left);
  group.add(right);
  group.add(top);

  let px = x;
  let pz = y;

  if(side === "north") pz -= 0.5;
  if(side === "south") pz += 0.5;
  if(side === "west") px -= 0.5;
  if(side === "east") px += 0.5;

  group.position.set(
    px,
    WALL_HEIGHT / 2,
    pz
  );

  return group;
}

function createWindowSegment(
  x,
  y,
  side,
  wallData
){

  const group = new THREE.Group();

  const horizontal =
    side === "north"
    || side === "south";

  const mat =
    createWallMaterial(wallData);

  const glassMat =
    new THREE.MeshStandardMaterial({
      color: 0x88ccff,
      transparent: true,
      opacity: 0.35
    });

  const lowerGeo =
    horizontal
    ? new THREE.BoxGeometry(
        1,
        0.9,
        WALL_THICKNESS
      )
    : new THREE.BoxGeometry(
        WALL_THICKNESS,
        0.9,
        1
      );

  const upperGeo =
    horizontal
    ? new THREE.BoxGeometry(
        1,
        0.7,
        WALL_THICKNESS
      )
    : new THREE.BoxGeometry(
        WALL_THICKNESS,
        0.7,
        1
      );

  // Fill the gap between lower and upper exactly, so the "hollow" center
  // is seamless (no accidental unrendered slivers above/below the glass).
  const lowerHeight = 0.9;
  const upperHeight = 0.7;
  const glassHeight = WALL_HEIGHT - lowerHeight - upperHeight;
  const glassCenterY = (lowerHeight - upperHeight) / 2; // midpoint between the two solid pieces

  const glassGeo =
    horizontal
    ? new THREE.BoxGeometry(
        0.85,
        glassHeight,
        WALL_THICKNESS / 2
      )
    : new THREE.BoxGeometry(
        WALL_THICKNESS / 2,
        glassHeight,
        0.85
      );

  const lower = new THREE.Mesh(lowerGeo, mat);
  const upper = new THREE.Mesh(upperGeo, mat);
  const glass = new THREE.Mesh(glassGeo, glassMat);

  lower.position.y = -0.95;
  upper.position.y = 1.05;
  glass.position.y = glassCenterY;

  group.add(lower);
  group.add(upper);
  group.add(glass);

  let px = x;
  let pz = y;

  if(side === "north") pz -= 0.5;
  if(side === "south") pz += 0.5;
  if(side === "west") px -= 0.5;
  if(side === "east") px += 0.5;

  group.position.set(
    px,
    WALL_HEIGHT / 2,
    pz
  );

  return group;
}

async function loadModelCached(path){

  // =========================
  // CACHE HIT
  // =========================

  if(modelCache[path]){

    return {

      scene: clone(
        modelCache[path].scene
      ),

      animations:
        modelCache[path]
        .animations
    };
  }

  // =========================
  // FIRST LOAD
  // =========================

  return new Promise(

    (resolve, reject)=>{

      loader.load(

        path,

        (gltf)=>{

          modelCache[path] = {

            scene: gltf.scene,

            animations:
              gltf.animations
          };

          resolve({

            scene: clone(
              gltf.scene
            ),

            animations:
              gltf.animations
          });
        },

        undefined,

        reject
      );
    }
  );
}

function removeSelectable(obj){

  const i =
    selectable.indexOf(obj);

  if(i !== -1){

    selectable.splice(i, 1);
  }
}

// Walls/doors/windows come from the backend already fully resolved to world
// coordinates (building_manager.py's instantiate_floorplan projects each
// floorplan-local tile through local_to_world before it's sent), so each
// tile is positioned the same way every other entity in this file is —
// world coords minus the (10, 7) scene origin offset — no per-building
// local-space group/transform needed.
function updateFloorplanWalls(state){

  const active = new Set();

  const runtimeTiles =
    Array.isArray(state.tiles)
    ? state.tiles
    : Object.values(state.tiles || {});

  for(const tile of runtimeTiles){

    const walls =
      tile.walls || {};

    const x = tile.x - 10;
    const y = tile.y - 7;

    for(const side in walls){

      const wallData = walls[side];

      if(!wallData) continue;

      const wallKey =
        `${tile.x}_${tile.y}_${side}`;

      active.add(wallKey);

      if(wallRegistry[wallKey]){
        continue;
      }

      let mesh = null;

      if(wallData.type === "wall"){

        mesh = createWallMesh(
          x,
          y,
          side,
          wallData
        );
      }

      else if(wallData.type === "door"){

        mesh = createDoorSegment(
          x,
          y,
          side,
          wallData
        );
      }

      else if(wallData.type === "window"){

        mesh = createWindowSegment(
          x,
          y,
          side,
          wallData
        );
      }

      if(mesh){

        scene.add(mesh);

        wallRegistry[
          wallKey
        ] = mesh;
      }
    }
  }

  // cleanup
  for(const key in wallRegistry){

    if(active.has(key)) continue;

    scene.remove(
      wallRegistry[key]
    );

    delete wallRegistry[key];
  }
}
function getMaterialTexture(materialId){

  if(materialCache[materialId]){
    return materialCache[materialId];
  }

  const materialTemplate =
    getMaterialTemplate(
      definitions,
      materialId
    );

  if(!materialTemplate?.texture){
    return null;
  }

  const tex = textureLoader.load(
    materialTemplate.texture
  );

  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;

  tex.repeat.set(1,1);

  materialCache[materialId] = tex;

  return tex;
}

// =========================================================
// ANIMATION LAYER SYSTEM
// =========================================================

// Mixamo bone names that belong to each layer.
// Lower: hips + both legs. Upper: everything from spine up.
// Hips are lower-only so locomotion controls the root motion;
// sit/lie poses author a separate sit_lower clip that repositions
// the hips and folds the legs.

const LOWER_BONES = new Set([
  "mixamorighips",
  "mixamorigleftupleg",  "mixamorigrightupleg",
  "mixamorigleftleg",    "mixamorigrightleg",
  "mixamorigleftfoot",   "mixamorigrightfoot",
  "mixamoriglefttoebase","mixamorigrighttoebase",
]);

// Upper body = everything NOT in LOWER_BONES.
// We derive it dynamically from clip tracks so we never need a hard list.

function makeLayerClip(clip, layer) {
  const tracks = clip.tracks.filter(track => {
    // track.name format: "BoneName.property" (Three.js GLB loader)
    const boneName = track.name.split(".")[0].toLowerCase()
      .replace(/\s/g, "");
    const isLower = LOWER_BONES.has(boneName);
    return layer === "lower" ? isLower : !isLower;
  });
  return new THREE.AnimationClip(
    `${clip.name}_${layer}`,
    clip.duration,
    tracks
  );
}

// Maps animation_state → { lower, upper }
// lower: which _lower clip to play (locomotion layer)
// upper: which _upper clip to play (interaction layer), null = keep lower-layer upper
//
// Convention for clip names (must match GLB action names, lowercased):
//   walk, run, idle                   — locomotion, authored full-body
//   sit_idle, lie_idle, sleep_idle    — full seated/lying pose (full-body)
//   eat, cook, work, phone, examine   — standing interaction (full-body)
//   talk, wave, carry_idle, carry_walk— standing gestures (full-body)
//
// Three.js splits every full-body clip into _lower and _upper at load time.
// We then play the right combination per layer.

const ANIM_LAYERS = {
  // ── Locomotion (lower drives legs, upper comes from same clip) ──
  // These 5 states can be overridden per-character via animData.locomotionMap
  // (set in animbank.html) — see playLayeredAnim(), which checks that map
  // before falling back to these literal clip-name defaults.
  idle:          { lower: "idle",        upper: "idle"        },
  walk:          { lower: "walk",        upper: "walk"        },
  run:           { lower: "run",         upper: "run"         },
  crouch_idle:   { lower: "crouch_idle", upper: "crouch_idle" },
  crouch_walk:   { lower: "crouch_walk", upper: "crouch_walk" },
  // jog_to/sneak_to (see systems/movement.py's jog_speed/sneak_speed) --
  // no dedicated clips exist yet, so these reuse the closest existing gait
  // as a placeholder (walk for jog, the crouched crouch_walk for sneak's
  // "trying not to be noticed" read) until real ones are authored. Same
  // "not yet authored, falls back gracefully" pattern as phone_screen
  // above -- per-character overrides in animbank.html still win over this.
  jog:           { lower: "walk",        upper: "walk"        },
  sneak:         { lower: "crouch_walk", upper: "crouch_walk" },

  // ── Standing interactions (idle legs + active upper) ──
  talk:          { lower: "idle",        upper: "talk"        },
  eat:           { lower: "idle",        upper: "eat"         },
  cook:          { lower: "idle",        upper: "cook"        },
  work:          { lower: "idle",        upper: "work"        },
  phone:         { lower: "idle",        upper: "phone"       },
  // Screen-tap/read loop — texting/checking/reading on the phone,
  // distinct from the ear-hold "phone" state above (calls/answering).
  // New stem: no exported clip yet, falls back gracefully per this
  // file's own documented ANIM_VARIANTS behavior until one is authored.
  phone_screen:  { lower: "idle",        upper: "phone_screen" },
  examine:       { lower: "idle",        upper: "examine"     },
  search:        { lower: "idle",        upper: "search"      },
  wipe:          { lower: "idle",        upper: "wipe"        },
  mop:           { lower: "walk",        upper: "mop"         },
  scrub:         { lower: "idle",        upper: "scrub"       },
  wash_dishes:   { lower: "idle",        upper: "wash_dishes" },
  window_wipe:   { lower: "idle",        upper: "window_wipe" },
  clean_generic: { lower: "idle",        upper: "clean_generic"},
  pick_up:       { lower: "idle",        upper: "pick_up"     },
  put_down:      { lower: "idle",        upper: "put_down"    },
  throw:         { lower: "idle",        upper: "throw"       },
  smash:         { lower: "idle",        upper: "smash"       },

  // ── Item stack (hand actions, orthogonal to body posture) ──
  add_to_stack:    { lower: "idle", upper: "add_to_stack"    },
  put_down_stack:  { lower: "idle", upper: "put_down_stack"  },
  search_stack:    { lower: "idle", upper: "search_stack"    },
  take_from_stack: { lower: "idle", upper: "take_from_stack" },

  // ── Carry (different upper depending on whether moving) ──
  carry_idle:    { lower: "idle",        upper: "carry_idle"  },
  carry_walk:    { lower: "walk",        upper: "carry_idle"  },

  // ── Movable props (drag/push) — full-body, unlike the upper-body-only
  // item-action states above, since dragging/pushing engages the whole
  // body, not just the arms. ──
  drag_idle:      { lower: "drag_idle",      upper: "drag_idle"      },
  drag_move:      { lower: "drag_move",      upper: "drag_move"      },
  start_dragging: { lower: "start_dragging", upper: "start_dragging" },
  let_go:         { lower: "let_go",         upper: "let_go"         },
  pushing:        { lower: "pushing",        upper: "pushing"        },

  // ── Seated (sit_idle lower folds legs; upper does activity) ──
  sit_idle:      { lower: "sit_idle",    upper: "sit_idle"    },
  sit_watch:     { lower: "sit_idle",    upper: "sit_watch"   },
  sit_eat:       { lower: "sit_idle",    upper: "eat"         },
  sit_talk:      { lower: "sit_idle",    upper: "talk"        },
  sit_phone:     { lower: "sit_idle",    upper: "phone"       },
  sit_phone_screen: { lower: "sit_idle", upper: "phone_screen" },
  sit_work:      { lower: "sit_idle",    upper: "work"        },
  read:          { lower: "sit_idle",    upper: "read"        },

  // ── Lying / sleep ──
  lie_idle:      { lower: "lie_idle",    upper: "lie_idle"    },
  sleep_idle:    { lower: "lie_idle",    upper: "sleep_idle"  },
  wake_up:       { lower: "lie_idle",    upper: "wake_up"     },

  // ── Transitions ──
  stand_up:      { lower: "stand_up",    upper: "stand_up"    },
  shower:        { lower: "idle",        upper: "shower"      },
};

const FADE_TIME = 0.2;  // seconds

// =========================================================
// ANIMATION VARIANTS
// Maps a clip stem to a pool of alternatives. When ANIM_LAYERS
// resolves an upper (or lower) to a stem listed here, a random
// variant from the pool is chosen on each state entry. The
// finished event re-rolls to the next variant so the character
// continuously cycles through the pool without ever repeating
// the same clip twice in a row.
//
// These are STEM names — the layer suffix (_upper / _lower) is
// appended automatically. Every stem in the pool must have a
// corresponding named clip exported from Blender. If a variant
// clip isn't found in the GLB the system gracefully falls back
// to the next available one.
// =========================================================

// Characters are moved on the server in discrete per-tick steps (about a second
// apart). Rendering a step as a teleport looked like jumping, so each update
// only sets a glide target and _glideCharacters() (called every frame from
// animate()) moves the mesh there at constant speed over one tick interval.
const GLIDE_SNAP_DISTANCE = 4;       // a bigger jump is a teleport (spawn, vehicle, door), not a step
const GLIDE_MIN_INTERVAL_MS = 150;
const GLIDE_MAX_INTERVAL_MS = 2500;

function _setGlideTarget(id, mesh, x, z) {
  const rec = characterAnimations[id];
  if (!rec) { mesh.position.set(x, 0, z); return; }
  const now = performance.now();
  const g = rec.glide;
  if (!g || Math.hypot(x - mesh.position.x, z - mesh.position.z) > GLIDE_SNAP_DISTANCE) {
    mesh.position.set(x, 0, z);
    rec.glide = { fromX: x, fromZ: z, toX: x, toZ: z, t0: now, interval: 1000, lastUpdate: now };
    return;
  }
  // Interval = observed time between server updates, smoothed, so the glide
  // ends just as the next step arrives whatever the tick rate / time scale is.
  const observed = Math.min(GLIDE_MAX_INTERVAL_MS, Math.max(GLIDE_MIN_INTERVAL_MS, now - g.lastUpdate));
  g.interval = g.interval * 0.6 + observed * 0.4;
  g.lastUpdate = now;
  g.fromX = mesh.position.x;
  g.fromZ = mesh.position.z;
  g.toX = x;
  g.toZ = z;
  g.t0 = now;
}

function _glideCharacters() {
  const now = performance.now();
  for (const id in characterAnimations) {
    const rec = characterAnimations[id];
    const mesh = sims[id];
    const g = rec.glide;
    if (!mesh || !g || rec.isAnchored) continue;
    const k = Math.min(1, (now - g.t0) / g.interval);
    mesh.position.x = g.fromX + (g.toX - g.fromX) * k;
    mesh.position.z = g.fromZ + (g.toZ - g.fromZ) * k;
    // Only while actually travelling: once they've stopped, the direction they last walked in no longer holds the
    // body (it used to pull 25% a frame forever, outweighing updateIK()'s turn toward who they talk with -- the user,
    // 2026-12-10: "they say they turn to face people... they never actually do that").
    const travelling = k < 1 && Math.hypot(g.toX - g.fromX, g.toZ - g.fromZ) > 0.01;
    if (rec.targetYaw !== undefined && travelling) {
      // shortest-way turn towards the direction of travel instead of snapping
      let d = rec.targetYaw - mesh.rotation.y;
      d = Math.atan2(Math.sin(d), Math.cos(d));
      mesh.rotation.y += d * 0.25;
    }
  }
}

const ANIM_VARIANTS = {
  // Conversation — cycle gesture animations while talking
  talk:          ["talk", "talk_gesture_a", "talk_gesture_b", "talk_nod", "talk_think"],

  // Phone call — alternate gestures
  phone:         ["phone", "phone_gesture"],

  // Phone screen — texting/checking/reading (falls back gracefully if
  // no dedicated "phone_type" clip is exported yet, same as any other
  // variant pool entry with a missing clip)
  phone_screen:  ["phone_screen", "phone_type"],

  // Standing idle — subtle fidgets
  idle:          ["idle", "idle_look", "idle_shift"],

  // Seated idle — seated fidgets
  sit_idle:      ["sit_idle", "sit_fidget", "sit_look"],

  // Working at a desk
  work:          ["work", "work_type", "work_read"],

  // Examining objects
  examine:       ["examine", "examine_crouch"],
};


// =========================================================
// VARIANT HELPERS
// =========================================================

/** Pick a random variant from the pool, avoiding the last played. */
function _pickVariant(pool, last) {
  if (pool.length === 1) return pool[0];
  const filtered = last ? pool.filter(v => v !== last) : pool;
  return filtered[Math.floor(Math.random() * filtered.length)];
}

/**
 * Cross-fade to a new clip on the given layer (upper or lower).
 * Handles both variant (LoopOnce + re-roll) and looping (LoopRepeat) modes.
 *
 * @param {object}  animData  - character's animation tracking object
 * @param {string}  layer     - "upper" or "lower"
 * @param {string}  newStem   - target stem from ANIM_LAYERS (e.g. "talk")
 */
function _setLayer(animData, layer, newStem) {
  const stemKey     = layer + "Stem";        // e.g. "upperStem"
  const currentKey  = layer + "Current";     // e.g. "upperCurrent"
  const lastKey     = layer + "VariantLast"; // e.g. "upperVariantLast"
  const suffix      = "_" + layer;           // "_upper" or "_lower"

  const pool = ANIM_VARIANTS[newStem];

  if (pool && pool.length > 1) {
    // ── Variant pool mode ──
    // If we're already in this pool, do nothing — let the current clip play
    // to completion; the finished listener will re-roll automatically.
    if (animData[stemKey] === newStem) return;

    // Entering a new variant state — pick first clip
    const chosen = _pickVariant(pool, null);
    animData[stemKey]    = newStem;
    animData[lastKey]    = chosen;
    _crossFadeLayerOnce(animData, currentKey, chosen + suffix);

  } else {
    // ── Single clip / loop mode ──
    const clip = (pool ? pool[0] : newStem) + suffix;
    if (animData[stemKey] === newStem && animData[currentKey] === clip) return;
    animData[stemKey] = newStem;
    _crossFadeLayer(animData, currentKey, clip);
  }
}


// =========================================================
// PLAY LAYERED ANIMATION
// =========================================================

// Resolves one layer (lower/upper) of a state key through three tiers,
// most to least specific: 1) this character's own animbank override
// (animData.characterMap, per character_template — can set just one of
// lower/upper), 2) this character's shared body-model override
// (animData.locomotionMap — a single clip applied to both layers, same
// as before), 3) the global ANIM_LAYERS default for this layer.
function _resolveAnimLayer(animData, key, slot) {
  const charSlot = animData.characterMap?.[key]?.[slot];
  if (charSlot) return charSlot.toLowerCase();
  const modelOverride = animData.locomotionMap?.[key];
  if (modelOverride) return modelOverride.toLowerCase();
  return ANIM_LAYERS[key]?.[slot];
}

function playLayeredAnim(animData, animState) {
  const key = (animState || "idle").toLowerCase();

  const lower = _resolveAnimLayer(animData, key, "lower");
  const upper = _resolveAnimLayer(animData, key, "upper");

  if (!lower && !upper) {
    // Unknown state — fall back to full-body single action
    _playSingleAction(animData, key);
    return;
  }

  _setLayer(animData, "lower", lower);
  _setLayer(animData, "upper", upper);
}


// =========================================================
// CROSS-FADE HELPERS
// =========================================================

/** Standard looping cross-fade. */
function _crossFadeLayer(animData, trackingKey, wantName) {
  const prev       = animData[trackingKey];
  const prevAction = prev ? animData.actions[prev] : null;
  const nextAction = animData.actions[wantName];

  if (!nextAction) return;  // clip unavailable — leave current running

  if (prevAction && prevAction !== nextAction) {
    prevAction.fadeOut(FADE_TIME);
  }

  nextAction.reset();
  nextAction.loop = THREE.LoopRepeat;
  nextAction.setEffectiveWeight(1);
  nextAction.fadeIn(FADE_TIME);
  nextAction.play();

  animData[trackingKey] = wantName;
}

/** LoopOnce cross-fade used for variant clips. Emits 'finished' so the
 *  re-roll listener can pick the next variant in the pool. */
function _crossFadeLayerOnce(animData, trackingKey, wantName) {
  // If the clip doesn't exist, try to fall back to any available variant
  let resolvedName = wantName;
  if (!animData.actions[wantName]) {
    // Attempt other clips in the pool before giving up
    const suffix = wantName.endsWith("_upper") ? "_upper" : "_lower";
    const layer  = suffix === "_upper" ? "upper" : "lower";
    const pool   = ANIM_VARIANTS[animData[layer + "Stem"]] || [];
    for (const stem of pool) {
      const alt = stem + suffix;
      if (animData.actions[alt]) { resolvedName = alt; break; }
    }
    if (!animData.actions[resolvedName]) return; // nothing available
  }

  const prev       = animData[trackingKey];
  const prevAction = prev ? animData.actions[prev] : null;
  const nextAction = animData.actions[resolvedName];

  if (prevAction && prevAction !== nextAction) {
    prevAction.fadeOut(FADE_TIME);
  }

  nextAction.reset();
  nextAction.loop = THREE.LoopOnce;
  nextAction.clampWhenFinished = false;
  nextAction.setEffectiveWeight(1);
  nextAction.fadeIn(FADE_TIME);
  nextAction.play();

  animData[trackingKey] = resolvedName;
}

/**
 * Attach a 'finished' listener to the mixer. Handles both reaction clip
 * completion (restores the activity upper layer) and variant re-rolls.
 * Call once per character at creation time.
 */
function setupVariantReroll(animData) {
  animData.mixer.addEventListener('finished', (e) => {
    const action = e.action;

    // ── Reaction finished → restore activity upper layer ──
    if (animData.reactionCurrent &&
        action === animData.actions[animData.reactionCurrent]) {
      animData.reactionCurrent = null;
      _resumeUpperAfterReaction(animData);
      return;
    }

    // ── Suppress variant re-rolls while a reaction is playing ──
    if (animData.reactionCurrent) return;

    // ── Re-roll upper variant ──
    if (animData.upperStem && ANIM_VARIANTS[animData.upperStem]) {
      const pool = ANIM_VARIANTS[animData.upperStem];
      if (pool.length > 1 && action === animData.actions[animData.upperCurrent]) {
        const chosen = _pickVariant(pool, animData.upperVariantLast);
        animData.upperVariantLast = chosen;
        _crossFadeLayerOnce(animData, "upperCurrent", chosen + "_upper");
      }
    }

    // ── Re-roll lower variant (rare, supported) ──
    if (animData.lowerStem && ANIM_VARIANTS[animData.lowerStem]) {
      const pool = ANIM_VARIANTS[animData.lowerStem];
      if (pool.length > 1 && action === animData.actions[animData.lowerCurrent]) {
        const chosen = _pickVariant(pool, animData.lowerVariantLast);
        animData.lowerVariantLast = chosen;
        _crossFadeLayerOnce(animData, "lowerCurrent", chosen + "_lower");
      }
    }
  });
}


// =========================================================
// REACTION ANIMATIONS
// =========================================================

// Maps reaction type → pool of upper-body clip stems.
// These are played as LoopOnce interrupts over the current
// upper layer, then the activity animation resumes.
// Stems must match GLB action names (with _upper suffix appended).
const REACTION_ANIMATIONS = {
  // Surprise family
  surprise:     ["react_surprise", "react_gasp"],
  startled:     ["react_startled"],
  shocked:      ["react_shocked", "react_gasp"],

  // Negative
  disgust:      ["react_disgust", "react_recoil"],
  fear:         ["react_fear", "react_cower"],
  angry_react:  ["react_angry", "react_fist"],

  // Positive
  laugh:        ["react_laugh", "react_chuckle", "react_laugh_big"],
  happy_react:  ["react_happy", "react_clap"],

  // Social / conversational
  nod:          ["react_nod", "react_nod_slow"],
  shake_head:   ["react_shake_head"],
  confused:     ["react_confused", "react_scratch_head"],
  interested:   ["react_interested", "react_lean"],
  shrug:        ["react_shrug"],

  // Environmental
  look_around:  ["react_look_around"],
};

/**
 * Play a reaction animation as a LoopOnce upper-body interrupt.
 * Fades out the current upper activity layer, plays the reaction,
 * then the finished listener restores the activity layer.
 */
function playReaction(animData, type) {
  const pool = REACTION_ANIMATIONS[type];
  if (!pool || !pool.length) return;

  // Pick a random variant, find one that exists in the GLB
  const shuffled = [...pool].sort(() => Math.random() - 0.5);
  let clipName = null;
  for (const stem of shuffled) {
    if (animData.actions[stem + "_upper"]) {
      clipName = stem + "_upper";
      break;
    }
  }
  if (!clipName) return; // none of the clips available yet

  // Fade out the current upper activity
  const prevAction = animData.upperCurrent
    ? animData.actions[animData.upperCurrent]
    : null;
  if (prevAction) prevAction.fadeOut(FADE_TIME);

  // Play reaction LoopOnce
  const action = animData.actions[clipName];
  action.reset();
  action.loop = THREE.LoopOnce;
  action.clampWhenFinished = false;
  action.setEffectiveWeight(1);
  action.fadeIn(FADE_TIME);
  action.play();

  animData.reactionCurrent = clipName;
}

/**
 * Called when a reaction clip finishes. Re-enters the activity
 * upper layer (respecting variants if applicable).
 */
function _resumeUpperAfterReaction(animData) {
  if (!animData.upperStem) return;

  const pool = ANIM_VARIANTS[animData.upperStem];
  if (pool && pool.length > 1) {
    // Re-enter the variant cycle
    const chosen = _pickVariant(pool, animData.upperVariantLast);
    animData.upperVariantLast = chosen;
    _crossFadeLayerOnce(animData, "upperCurrent", chosen + "_upper");
  } else {
    // Single-clip upper — resume with LoopRepeat
    const clip = (pool ? pool[0] : animData.upperStem) + "_upper";
    _crossFadeLayer(animData, "upperCurrent", clip);
  }
}

function _playSingleAction(animData, name) {
  // Fallback for states not in ANIM_LAYERS: treat as full-body
  if (animData.current === name) return;

  const prev = animData.current;
  if (prev && animData.actions[prev]) {
    animData.actions[prev].fadeOut(FADE_TIME);
  }

  const action = animData.actions[name];
  if (action) {
    action.reset();
    action.fadeIn(FADE_TIME);
    action.play();
    animData.current = name;
  }
}


function _normalizeBoneName(name){
    // Real rigs disagree on "mixamorig:Head" vs "mixamorigHead" (colon or
    // not) and casing -- strip everything but alphanumerics and lowercase
    // so CLOTHING_SLOT_BONES/attachItemToBone callers match regardless of
    // which convention a given .glb export used.
    return (name || "").toLowerCase().replace(/[^a-z0-9]/g, "");
}

function findBone(root, boneName){

    let found = null;
    const target = _normalizeBoneName(boneName);

    root.traverse(node=>{

        if(node.isBone &&
           _normalizeBoneName(node.name) === target){

            found = node;
        }
    });

    return found;
}

async function attachItemToBone(

    characterModel,

    boneName,

    itemTemplate
){

    const bone =
        findBone(
            characterModel,
            boneName
        );

    if(!bone){
        return null;
    }

    const loaded =
        await loadModelCached(
            itemTemplate.model
        );

    const item =
        loaded.scene;

    bone.add(item);

    item.position.set(
        0,
        0,
        0
    );

    item.rotation.set(
        0,
        0,
        0
    );

    item.scale.set(
        1,
        1,
        1
    );

    return item;
}

// =========================================================
// CLOTHING BONE SLOT MAP
// Maps clothing slot name → one or more bone names to attach to.
// Slots with two entries (shoes, gloves) clone one mesh per bone.
// Slots marked shared_skeleton in the template use SkinnedMesh
// overlay sharing the character's skeleton instead.
// =========================================================

// Mirrors backend/systems/clothing.py's CLOTHING_SLOTS bone assignments
// (the real, populated 14-slot vocabulary c["worn"]/item_templates use) --
// prefixed for this rig's actual bone names and expanded to bone pairs for
// the slots clothing.py flags "bilateral" (mirrored left/right pieces).
// Replaces the old hat/upper_layer1/.../gloves mapping, which was for
// c["equipped"] -- a separate, always-empty 6-slot dict nothing in the
// backend ever actually writes to (see equipAllClothing below).
const CLOTHING_SLOT_BONES = {
    head:        ["mixamorigHead"],
    hair:        ["mixamorigHead"],
    neck:        ["mixamorigNeck"],
    outerwear:   ["mixamorigSpine2"],
    torso:       ["mixamorigSpine1"],
    undershirt:  ["mixamorigSpine1"],
    legs:        ["mixamorigHips"],
    underwear:   ["mixamorigHips"],
    socks:       ["mixamorigLeftFoot",     "mixamorigRightFoot"],
    feet:        ["mixamorigLeftFoot",     "mixamorigRightFoot"],
    hands:       ["mixamorigLeftHand",     "mixamorigRightHand"],
    wrist_l:     ["mixamorigLeftForeArm"],
    wrist_r:     ["mixamorigRightForeArm"],
    accessory:   ["mixamorigSpine2"],
};

// =========================================================
// ATTACH CLOTHING ITEM
// Attaches a clothing mesh to the character model.
// If template.shared_skeleton === true: adds SkinnedMesh as
//   sibling of the character root, sharing its skeleton.
// Otherwise: rigid bone-child attachment (good for hats/shoes).
// Returns array of attached THREE objects for later removal.
// =========================================================

// The clothing mesh for this character's base body: models[<base>] (saved by the clothing fitter,
// clothing_fitter.html -- one skinned GLB per base body) or the template's single .model.
function clothingModelFor(characterModel, clothingTemplate) {
    const base = characterModel?.userData?.baseModel;
    const models = clothingTemplate.models || {};
    return (base && models[base]) || clothingTemplate.model || null;
}

// The meshbank key of a character's model ref (a key, or a mesh path) -- what the fitter saves under.
function baseModelKey(modelRef) {
    if (!modelRef) return null;
    if (meshbank?.[modelRef]) return modelRef;
    const hit = Object.entries(meshbank || {}).find(([, a]) => a?.mesh === modelRef);
    if (hit) return hit[0];
    return String(modelRef).split("/").pop().replace(/\.[a-z0-9]+$/i, "");
}

async function attachClothing(characterModel, slot, clothingTemplate, characterRoot) {
    if (!clothingTemplate) return [];
    const modelPath = clothingModelFor(characterModel, clothingTemplate);
    if (!modelPath) return [];

    const boneNames = CLOTHING_SLOT_BONES[slot] || [];
    const attached  = [];

    const loaded = await loadModelCached(modelPath);

    // -- Shared skeleton mode (shirts, pants, jackets) --
    // The fitter weights the clothing to the base body's own skeleton and gives it the body's bind matrix, so it is
    // bound to THIS character's bones, matched by name, and follows them exactly as the body does.
    if (clothingTemplate.shared_skeleton) {
        const clothingScene = loaded.scene.clone(true);
        const byName = {};
        characterModel.traverse(n => { if (n.isBone) byName[n.name] = n; });
        const skinned = [];
        clothingScene.traverse(n => { if (n.isSkinnedMesh) skinned.push(n); });
        for (const n of skinned) {
            const bones = n.skeleton.bones.map(b => byName[b.name]);
            if (bones.some(b => !b)) {
                console.warn("Clothing: bones missing on this character:", modelPath,
                             n.skeleton.bones.filter(b => !byName[b.name]).map(b => b.name).slice(0, 5));
                n.visible = false;
                continue;
            }
            n.bind(new THREE.Skeleton(bones, n.skeleton.boneInverses.map(m => m.clone())), n.bindMatrix.clone());
            n.frustumCulled = false;
            n.castShadow = true;
        }
        characterRoot.add(clothingScene);
        attached.push(clothingScene);
        return attached;
    }

    // -- Rigid bone-child mode (hats, shoes, accessories) --
    for (const boneName of boneNames) {
        const bone = findBone(characterModel, boneName);
        if (!bone) { console.warn("Clothing: bone not found:", boneName); continue; }

        // Clone scene so left/right get independent transforms
        const piece = loaded.scene.clone(true);

        const offset = clothingTemplate.offset || {};
        piece.position.set(offset.x || 0, offset.y || 0, offset.z || 0);

        const rot = clothingTemplate.rotation || {};
        piece.rotation.set(
            (rot.x || 0) * Math.PI / 180,
            (rot.y || 0) * Math.PI / 180,
            (rot.z || 0) * Math.PI / 180,
        );

        const sc = clothingTemplate.scale || 1;
        piece.scale.setScalar(typeof sc === "number" ? sc : 1);

        // Mirror left-side pieces (shoes left, glove left)
        if (boneName.includes("Left")) {
            piece.scale.x *= -1;
        }

        bone.add(piece);
        attached.push(piece);
    }

    return attached;
}

// =========================================================
// EQUIP ALL CLOTHING FOR A CHARACTER
// Called on character load and again whenever worn changes.
// Stores attached meshes in characterAttachments[id].clothing
// so they can be removed/replaced without reloading the character.
//
// Reads c["worn"] (systems/clothing.py's CLOTHING_SLOTS vocabulary --
// what Character Creator's Outfit tab and the live game's actual
// dressing/undressing actions both populate) against
// definitions.item_templates, not c["equipped"]/definitions.
// clothing_templates -- that pairing looked equivalent but nothing in
// the backend ever writes to c["equipped"] (always all-null) and
// clothing_templates has no entries at all, so it silently rendered
// nothing regardless of what a character was actually wearing.
// =========================================================

async function equipAllClothing(id, characterModel, characterRoot, worn, definitions) {
    const itemTemplates = definitions?.item_templates || {};

    // Remove any previously attached clothing
    const prev = (characterAttachments[id] || {}).clothing || {};
    for (const meshes of Object.values(prev)) {
        for (const m of meshes) m.parent?.remove(m);
    }

    if (!characterAttachments[id]) characterAttachments[id] = {};
    characterAttachments[id].clothing = {};

    for (const [slot, item] of Object.entries(worn || {})) {
        const templateId = item?.template_id;
        if (!templateId) continue;
        const tpl = itemTemplates[templateId];
        if (!tpl) { console.warn("Item template not found:", templateId); continue; }
        // Items without a .model (every clothing item_templates entry,
        // today -- no clothing mesh assets exist in this project yet)
        // are silently skipped by attachClothing()'s own guard; this
        // wiring just makes them start rendering automatically the
        // moment real meshes are added, no further code change needed.

        const meshes = await attachClothing(characterModel, slot, tpl, characterRoot);
        characterAttachments[id].clothing[slot] = meshes;
    }
}

// =========================================================
// HELD ITEM / STACK ATTACHMENT
// Simplified visual: only the topmost held_stack item (left hand) and any
// location==="held" inventory item (right hand, the "free hand") ever get
// a mesh — no literal multi-item 3D stacking. Diffed by item id, not
// deep-equal, since item dicts are heavier than the small `equipped` dict
// the clothing diff above compares.
// =========================================================

async function updateStackAttachment(id, characterModel, heldStack, itemTemplates) {
    const prev = (characterAttachments[id] || {}).stackItem || null;
    const top = heldStack && heldStack.length ? heldStack[heldStack.length - 1] : null;
    if ((prev?.itemId || null) === (top?.id || null)) return;

    if (prev?.mesh) prev.mesh.parent?.remove(prev.mesh);
    if (!characterAttachments[id]) characterAttachments[id] = {};

    if (!top) { characterAttachments[id].stackItem = null; return; }
    const tpl = itemTemplates?.[top.template_id];
    if (!tpl?.model) { characterAttachments[id].stackItem = null; return; }
    const mesh = await attachItemToBone(characterModel, "mixamorigLeftHand", tpl);
    characterAttachments[id].stackItem = { itemId: top.id, mesh };
}

async function updateHeldItemAttachment(id, characterModel, inventory, itemTemplates) {
    const prev = (characterAttachments[id] || {}).heldItem || null;
    const held = (inventory || []).find(i => i.location === "held") || null;
    if ((prev?.itemId || null) === (held?.id || null)) return;

    if (prev?.mesh) prev.mesh.parent?.remove(prev.mesh);
    if (!characterAttachments[id]) characterAttachments[id] = {};

    if (!held) { characterAttachments[id].heldItem = null; return; }
    const tpl = itemTemplates?.[held.template_id];
    if (!tpl?.model) { characterAttachments[id].heldItem = null; return; }
    const mesh = await attachItemToBone(characterModel, "mixamorigRightHand", tpl);
    characterAttachments[id].heldItem = { itemId: held.id, mesh };
}

function createFloorMaterial(tileFloor){

  const texture =
    getMaterialTexture(
      tileFloor.material
    );

  if(texture){

    return new THREE.MeshStandardMaterial({
      map: texture
    });
  }

  let color = 0x777777;

  if(tileFloor.type === "grass"){
    color = 0x447744;
  }

  if(tileFloor.type === "staircase"){
    color = 0xaa8833;
  }

  return new THREE.MeshStandardMaterial({
    color
  });
}

function createFloorMesh(x, y, tileFloor){

  const geo =
    new THREE.PlaneGeometry(1,1);

  const mat =
    createFloorMaterial(tileFloor);

  const mesh =
    new THREE.Mesh(geo, mat);
  mesh.userData.ignoreRaycast = true;
  mesh.rotation.x =
    -Math.PI / 2;

  mesh.position.set(
    x,
    0,
    y
  );

  mesh.receiveShadow = true;

  return mesh;
}

function updateFloorplanFloors(state){

  const active = new Set();

  const runtimeTiles =
    Array.isArray(state.tiles)
    ? state.tiles
    : Object.values(state.tiles || {});

  for(const tile of runtimeTiles){

    if(!tile.floor) continue;

    const worldKey =
      `${tile.x}_${tile.y}`;

    active.add(worldKey);
    if(tile.building_id) _noteHouseTile(worldKey, tile.building_id, tile.x, tile.y);

    if(!floorRegistry[worldKey]){

      const mesh =
        createFloorMesh(
          tile.x - 10,
          tile.y - 7,
          tile.floor
        );

      mesh.userData.building_id = tile.building_id || null;
      scene.add(mesh);

      floorRegistry[worldKey] = mesh;
    }
  }
  _rebuildCeilings();

  // cleanup
  for(const key in floorRegistry){

    if(active.has(key)) continue;

    scene.remove(
      floorRegistry[key]
    );

    delete floorRegistry[key];
  }
}


// Matches the World Editor's TILE_COLORS palette (editor-main.js) so
// outdoor tiles look consistent between the editor and the live game.
const _TILE_TYPE_COLORS = {
  grass:    0x3f7a3f,
  road:     0x333333,
  sidewalk: 0xaaaaaa,
  park:     0x55aa55,
  water:    0x3377cc,
};

function createTile(tile){

  const mesh = new THREE.Mesh(

    new THREE.PlaneGeometry(1,1),

    new THREE.MeshStandardMaterial({

      color:
        _TILE_TYPE_COLORS[tile.type]
        ?? (tile.walkable ? 0x557799 : 0xaa3333),

      side: THREE.DoubleSide
    })
  );

  mesh.rotation.x = -Math.PI / 2;

  mesh.position.set(
    tile.x - 10,
    0.01,
    tile.y - 7
  );
  mesh.userData = {

  type: "tile",

  x: tile.x,
  y: tile.y,
  tileType: tile.type
};

selectable.push(mesh);
scene.add(mesh);



  return mesh;
}

function updateTiles(state){

  const active = new Set();

  const arr =

    Array.isArray(state.tiles)

    ? state.tiles

    : Object.values(
        state.tiles || {}
      );

  // =========================
  // ACTIVE TILES
  // =========================

  for(const tile of arr){

    // Floorplan-interior tiles (runtime_tiles, injected into this same
    // array alongside outdoor ground) are rendered separately by
    // updateFloorplanFloors()/createFloorMesh — this generic ground
    // renderer is for outdoor tiles only. Interior tiles have no
    // `walkable` field, so createTile's fallback treated them as
    // "blocked" and rendered a solid red box on top of the real floor.
    if(tile.interior){
      continue;
    }

    const key =
      `${tile.x},${tile.y}`;

    active.add(key);

    // already exists
    if(tiles[key]){
      continue;
    }

    tiles[key] =
      createTile(tile);
  }

  // =========================
  // CLEANUP REMOVED
  // =========================

  for(const key in tiles){

    if(active.has(key)){
      continue;
    }

    const mesh = tiles[key];

    scene.remove(mesh);

    removeSelectable(mesh);

    delete tiles[key];
  }
}

// Backend systems/lighting.py's own on/off resolution, mirrored here so
// the fallback-cylinder placeholder (no real lamp/switch GLB models exist
// yet, confirmed via full-codebase grep) can actually show it -- a prop's
// own state.on is authoritative once set, template default_state.on is
// only the fallback for a prop nobody's touched yet.
function isLightingTemplate(resolved){
  if(!resolved) return false;
  return resolved.category === "lighting" || (resolved.tags || []).includes("lighting");
}

function isLightOn(prop, resolved){
  const state = prop.state || {};
  if("on" in state) return !!state.on;
  const def = resolved?.default_state || {};
  return def.on !== undefined ? !!def.on : true;
}

const LIGHT_ON_COLOR  = 0xfff2b0;
const LIGHT_OFF_COLOR = 0x4a4a4a;

function applyLightVisual(mesh, on){
  const mat = mesh.material;
  mat.color.set(on ? LIGHT_ON_COLOR : LIGHT_OFF_COLOR);
  mat.emissive.set(on ? 0xffcc55 : 0x000000);
  mat.emissiveIntensity = on ? 1.1 : 0;
  mesh.userData.lightOn = on;
}

function createFallbackProp(prop, resolved){

  const lighting = isLightingTemplate(resolved);
  const ceilingMounted = !!resolved?.ceiling_mounted;

  // Cylinder placeholder — blue-grey, easy to spot, clearly "not a real
  // model". A lighting prop (lamp/switch) gets its own material instead,
  // so its on/off state (systems/lighting.py) is actually visible —
  // warm/glowing when on, dim grey when off. A ceiling-mounted one (see
  // CEILING_PROP_OPACITY above) is also mostly transparent, same reason.
  const material = lighting
    ? new THREE.MeshStandardMaterial({ roughness: 0.5 })
    : new THREE.MeshStandardMaterial({ color: 0x6688aa, roughness: 0.7 });
  if (ceilingMounted) {
    material.transparent = true;
    material.opacity = CEILING_PROP_OPACITY;
  }
  const mesh = new THREE.Mesh(
    new THREE.CylinderGeometry(0.38, 0.38, 1.0, 16),
    material
  );

  mesh.position.set(
    prop.x - 10,
    ceilingMounted ? CEILING_PROP_Y : 0.5,
    prop.y - 7
  );
  applyWallSideTransform(mesh, prop, resolved);
  mesh.userData = {

    type: "prop",

    id: prop.id,

    template: prop.template,

    isLighting: lighting,

    ceilingMounted
  };

  if(lighting) applyLightVisual(mesh, isLightOn(prop, resolved));

  mesh.visible = !prop.hidden;

  selectable.push(mesh);
  scene.add(mesh);

  return mesh;
}

// Per the user's explicit ask: a wall_mounted prop instance carrying a
// real wall_side ("north"|"south"|"east"|"west") renders flush against
// that tile edge and facing outward, instead of centered like a normal
// floor prop -- no backend collision change needed (wall_mounted
// already fully exempts margin, see systems/prop_placement.py). No
// north/south/east/west -> world-direction convention existed
// anywhere else in this codebase to inherit (confirmed: nothing reads
// floorplan tiles' own per-edge wall data), so this establishes one --
// standard map convention, north = -y/-z (up), matching this file's
// existing world->scene offset (x-10, y-7). Exact rotation.y per side
// is a first-approximation default; this codebase doesn't apply
// prop.rotation to any mesh anywhere today (confirmed via grep), so
// there's no existing per-model "forward" convention to match against --
// may need per-asset tuning once real wall-decor GLBs are previewed.
const WALL_SIDE_EDGE_OFFSET = { north: [0, -0.45], south: [0, 0.45], east: [0.45, 0], west: [-0.45, 0] };
const WALL_SIDE_ROTATION_Y  = { north: 0, east: Math.PI / 2, south: Math.PI, west: -Math.PI / 2 };

function applyWallSideTransform(mesh, prop, resolved){
  const side = resolved?.wall_mounted && prop.wall_side;
  const edge = side && WALL_SIDE_EDGE_OFFSET[side];
  if(!edge) return false;
  mesh.position.x += edge[0];
  mesh.position.z += edge[1];
  mesh.rotation.y = WALL_SIDE_ROTATION_Y[side];
  return true;
}

async function updateProps(state){

  const active = new Set();

  for(const prop of state.props || []){

    active.add(prop.id);

    // =========================
    // ALREADY EXISTS
    // =========================

    if(props[prop.id]){

      const resolvedExisting = resolveProp(definitions, prop);

      props[prop.id].position.set(
        prop.x - 10,
        props[prop.id].userData.baseY ?? (resolvedExisting?.ceiling_mounted ? CEILING_PROP_Y : 0.5),
        prop.y - 7
      );
      applyWallSideTransform(props[prop.id], prop, resolvedExisting);

      // Off-grid physical travel: server sets prop.hidden explicitly
      // (garage/car/bus while mid-trip or off-map) -- see systems/travel.py
      // and systems/transit.py.
      props[prop.id].visible = !prop.hidden;

      // A prop that speaks (a TV reading out the news -- backend systems/tv_news.py): the same bubble a character
      // gets, over the prop, while prop.current_speech is set.
      updatePropSpeech(prop);

      // Lighting on/off visual sync (systems/lighting.py) -- fallback-
      // cylinder props only (see createFallbackProp/isLightingTemplate);
      // a real lamp/switch GLB model would need its own emissive-material
      // convention once one actually exists. Only touches the material
      // when the resolved on/off value actually changed, not every tick.
      if(props[prop.id].userData?.isLighting){
        const on = isLightOn(prop, resolvedExisting);
        if(props[prop.id].userData.lightOn !== on) applyLightVisual(props[prop.id], on);
      }

      // ── Prop animation state sync ──
      // If the server changed anim_state, cross-fade to the new clip.
      const pa = propAnimations[prop.id];
      if (pa && prop.anim_state && prop.anim_state !== pa.currentState) {
        const clipName = prop.anim_state.toLowerCase();
        const action   = pa.actions[clipName];
        if (action) {
          // Stop all currently playing actions with a short fade
          for (const a of Object.values(pa.actions)) {
            if (a.isRunning()) a.fadeOut(0.15);
          }
          action.reset().fadeIn(0.15).play();
        }
        pa.currentState = prop.anim_state;
      }

      continue;
    }

    // =========================
    // CURRENTLY LOADING
    // =========================

    if(loadingProps[prop.id]){
      continue;
    }

    loadingProps[prop.id] = true;

    // =========================
    // TEMPLATE
    // =========================

    const resolved =
      resolveProp(
        definitions,
        prop
      );

    // =========================
    // FALLBACK
    // =========================

    const propModelPath = resolveModel(resolved?.model);

    if(!propModelPath){

      props[prop.id] =
        createFallbackProp(prop, resolved);

      delete loadingProps[prop.id];

      continue;
    }

try {

  // loadModelCached returns { scene, animations } — use .scene
  const loaded =
    await loadModelCached(
      propModelPath
    );

  const model = loaded.scene;

  // No real GLB exists for ceiling_light/pendant_light today (both
  // resolve through createFallbackProp above instead) -- this just keeps
  // a future ceiling-mounted model consistent with the fallback cylinder
  // rather than sitting on the floor like every other prop's own y=0.
  // Its height, for every later update too (the update path used 0.5 -- right for the 1 m fallback boxes, centred
  // on their middle -- and lifted every real model half a metre off the floor; live 2026-11-26).
  // a wall-mounted TV / picture hangs at its template's mount_height (metres), not on the floor
  model.userData.baseY = resolved?.ceiling_mounted ? CEILING_PROP_Y : (Number(resolved?.mount_height) || 0);
  model.position.set(
    prop.x - 10,
    model.userData.baseY,
    prop.y - 7
  );

  // the meshbank's transform, pivot, snap to ground and snap to grid (applyMeshbankPlacement)
  applyMeshbankPlacement(model, resolveMeshAsset(resolved?.model), {
    footprint: resolved?.size || resolved?.footprint,
    ceiling: !!resolved?.ceiling_mounted,
    wallMounted: !!resolved?.wall_mounted,
  });
  applyWallSideTransform(model, prop, resolved);

  model.userData = {

    type: "prop",

    id: prop.id,

    template: prop.template,

    baseY: model.userData.baseY
  };

  model.traverse((o)=>{

    if(o.isMesh){

      o.castShadow = true;
      o.receiveShadow = true;
    }
  });

  selectable.push(model);

  scene.add(model);

  props[prop.id] = model;

  // Scan anchor_* / target_* / ik_* nodes
  const pn = { anchors: new Map(), targets: new Map(), ikHands: new Map() };
  model.traverse(scanPropNode.bind(null, pn));
  propNodes[prop.id] = pn;

  // Build animation system for props that have clips (doors, drawers, etc.)
  if (loaded.animations && loaded.animations.length > 0) {
    const mixer   = new THREE.AnimationMixer(model);
    const actions = {};
    for (const clip of loaded.animations) {
      const name = clip.name.toLowerCase();
      const action = mixer.clipAction(clip);
      action.loop = THREE.LoopOnce;
      action.clampWhenFinished = true;  // hold last frame (e.g., door stays open)
      actions[name] = action;
    }
    propAnimations[prop.id] = { mixer, actions, currentState: null };
  }
}

catch(err){

  console.error(
    "Failed to load prop:",
    resolved.model,
    err
  );

  props[prop.id] =
    createFallbackProp(prop, resolved);
}

delete loadingProps[prop.id];
  }

  // =========================
  // CLEANUP REMOVED PROPS
  // =========================

  for(const id in props){

    if(active.has(id)) continue;

    const mesh = props[id];

    scene.remove(mesh);

    removeSelectable(mesh);

    delete props[id];
    delete propNodes[id];
    delete propAnimations[id];
  }
}


// =========================================================
// PLACED ITEMS  (dropped/delivered personal items, e.g. a newspaper)
// WORLD OBJECTS (service-worker-spawned props, e.g. a mail bundle)
// Same shape as updateProps() above: update-in-place, loading guard,
// fallback placeholder (the PRIMARY render path today -- no book/
// newspaper/magazine/dvd/music_disc .glb assets exist yet), and
// stale-entry cleanup. Note: unlike props/characters, an entry fully
// disappearing from world state (e.g. an item picked back up) is only
// guaranteed to be cleaned up on the next FULL snapshot, not the next
// delta -- the delta channel only ever carries *changed* entries, the
// same limitation every other entity type in this game already has
// (nothing in this codebase signals "this id was removed" through a
// delta; props/characters never hit this because nothing ever actually
// deletes them from world state, only hides/moves them).
// =========================================================

// What a set-down item rests on: the prop it was put on (item.on_prop, systems/phone.py) or any prop on that tile --
// its top. Live 2026-12-14: phones set down on a dining table were drawn at floor height inside the table, out of
// sight. 0.05 (the floor) when there's nothing under it.
const _topBox = new THREE.Box3();
function _restingHeight(item){
  let m = item.on_prop ? props[item.on_prop] : null;
  if(!m){
    for(const pid in props){
      const pm = props[pid];
      if(Math.round(pm.position.x + 10) === Math.round(item.x) && Math.round(pm.position.z + 7) === Math.round(item.y)){ m = pm; break; }
    }
  }
  if(!m) return 0.05;
  _topBox.setFromObject(m);
  return isFinite(_topBox.max.y) ? _topBox.max.y + 0.01 : 0.05;
}

// Items with no model of their own, by kind: a phone is a small dark slab, paper a pale sheet, the rest an amber box.
const _FALLBACK_ITEM_LOOK = {
  phone:    { size: [0.12, 0.015, 0.22], color: 0x1b1d22 },
  document: { size: [0.25, 0.01, 0.33], color: 0xf2efe6 },
  key:      { size: [0.05, 0.01, 0.12], color: 0xc9b25a },
  wallet:   { size: [0.16, 0.03, 0.11], color: 0x5a3d2b },
  // a room's door (backend systems/privacy.py: bathroom doors) -- red while locked from inside
  door:        { size: [0.9, 2.0, 0.06], color: 0x8a6a48 },
  door_locked: { size: [0.9, 2.0, 0.06], color: 0xa33a32 },
  // things left lying around (backend systems/litter.py)
  litter_dirty_plate: { size: [0.26, 0.025, 0.26], color: 0xe8e4da },
  litter_cup:         { size: [0.09, 0.1, 0.09],   color: 0xd8d2c4 },
  litter_can:         { size: [0.07, 0.12, 0.07],  color: 0xc0302b },
  litter_bottle:      { size: [0.07, 0.25, 0.07],  color: 0x2f6b3a },
  litter_wrapper:     { size: [0.16, 0.01, 0.1],   color: 0xe0b020 },
  litter_takeout_box: { size: [0.22, 0.08, 0.22],  color: 0xb08a5a },
  litter_butt:        { size: [0.03, 0.01, 0.01],  color: 0xf0e0c0 },
  litter_peel:        { size: [0.1, 0.01, 0.06],   color: 0xf1d04a },
  // left over from doing things (backend systems/litter.py::ACTIVITY_LEFTOVERS)
  litter_food_packaging:   { size: [0.2, 0.06, 0.14],  color: 0xd8d0c0 },
  litter_dirty_pan:        { size: [0.26, 0.06, 0.26], color: 0x444444 },
  litter_newspaper:        { size: [0.3, 0.01, 0.22],  color: 0xe8e4dc },
  litter_paper_scraps:     { size: [0.14, 0.01, 0.1],  color: 0xf5f5f0 },
  litter_toy:              { size: [0.14, 0.12, 0.14], color: 0xe23b3b },
  litter_board_game:       { size: [0.34, 0.05, 0.24], color: 0x2a6fd6 },
  litter_book:             { size: [0.16, 0.04, 0.22], color: 0x7a3d1d },
  litter_magazine:         { size: [0.2, 0.01, 0.27],  color: 0xd65aa0 },
  litter_school_papers:    { size: [0.21, 0.02, 0.3],  color: 0xfafafa },
  litter_drawing_supplies: { size: [0.18, 0.04, 0.12], color: 0x3cb371 },
  litter_clothes:          { size: [0.36, 0.08, 0.3],  color: 0x6a7fa8 },
};

function createFallbackPlacedItem(item){

  const look = _FALLBACK_ITEM_LOOK[item.object_type] || { size: [0.3, 0.05, 0.4], color: 0xd9a441 };
  const mesh = new THREE.Mesh(
    new THREE.BoxGeometry(...look.size),
    new THREE.MeshStandardMaterial({ color: look.color, roughness: 0.6 })
  );

  mesh.position.set(item.x - 10, _restingHeight(item) + look.size[1] / 2, item.y - 7);
  if(item.rotation) mesh.rotation.y = item.rotation;
  mesh.userData = { type: "placed_item", id: item.id, template: item.template_id, fallback: true, halfH: look.size[1] / 2,
                    objType: item.object_type };

  selectable.push(mesh);
  scene.add(mesh);

  return mesh;
}

function createFallbackWorldObject(obj){

  const mesh = new THREE.Mesh(
    new THREE.BoxGeometry(0.4, 0.3, 0.3),
    new THREE.MeshStandardMaterial({ color: 0xd9a441, roughness: 0.8 })
  );

  mesh.position.set(obj.x - 10, 0.15, obj.y - 7);
  mesh.userData = { type: "world_object", id: obj.id, objType: obj.type };

  selectable.push(mesh);
  scene.add(mesh);

  return mesh;
}

// =========================================================
// ITEMS IN HANDS AND ON OPEN SHELVES (the user, 2026-12-14: "display all items on the map ... in someone's hands or
// on open shelves"). An item with a model shows it; without one, the same placeholder a set-down item gets
// (_FALLBACK_ITEM_LOOK). Held: inventory entries with location "held", in the right hand (the hand bone when the rig
// has one). Shelves: what's stored on an open shelf or rack (prop.items, systems/containers.py), set out along it.
// =========================================================

function _itemPlaceholder(item, scale = 1){
  const look = _FALLBACK_ITEM_LOOK[item.object_type] || { size: [0.14, 0.14, 0.14], color: 0xd9a441 };
  const [w, h, d] = look.size.map(v => v * scale);
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshStandardMaterial({ color: look.color, roughness: 0.6 }));
  mesh.userData = { ignoreRaycast: true, halfH: h / 2 };
  return mesh;
}

// The model of a thing people carry. Nothing they carry is ITEM_MAX_M across: a file that is, isn't the thing (live 2026-12-29: the makeup
// kit's file held only a stray 60 m sheet from Blender, and the town was full of giant grey boxes) -- the placeholder is shown instead.
const ITEM_MAX_M = 2;
const _badItemModels = new Set();
const _itemModelBox = new THREE.Box3(), _itemModelSize = new THREE.Vector3();
async function _loadItemModel(path){
  if(_badItemModels.has(path)) throw new Error("no usable item model: " + path);
  const loaded = await loadModelCached(path);
  loaded.scene.updateMatrixWorld(true);
  _itemModelBox.setFromObject(loaded.scene).getSize(_itemModelSize);
  const across = Math.max(_itemModelSize.x, _itemModelSize.y, _itemModelSize.z);
  if(!(across >= 0.005 && across <= ITEM_MAX_M)){             // too big, or nothing in it to see (the soap)
    _badItemModels.add(path);
    throw new Error("no usable item model: " + path);
  }
  return loaded;
}

async function _itemObject(item, scale = 1){
  const resolved = resolveItem(definitions, item);
  const path = resolveModel(resolved?.model);
  if(path){
    try {
      const loaded = await _loadItemModel(path);
      const m = loaded.scene;
      m.scale.multiplyScalar(scale);
      m.traverse(o => { o.userData.ignoreRaycast = true; });
      return m;
    } catch(e){ /* a missing model: the placeholder */ }
  }
  return _itemPlaceholder(item, scale);
}

function _rightHand(model){
  if(model.userData._rightHand !== undefined) return model.userData._rightHand;
  let hand = null;
  model.traverse(o => {
    if(hand || !o.isBone) return;
    const n = o.name.toLowerCase();
    if(n.includes("hand") && (/right|_r$|\.r$|r_hand|hand_r|handr/.test(n)) && !/thumb|index|middle|ring|pinky|finger/.test(n)) hand = o;
  });
  model.userData._rightHand = hand;
  return hand;
}

const _wsTmp = new THREE.Vector3();
function _updateHeldItems(){
  for(const id in sims){
    const model = sims[id];
    const c = _worldState.characters?.[id];
    const held = ((c && c.inventory) || []).filter(i => i && i.location === "held");
    const have = model.userData._held || (model.userData._held = {});
    const want = new Set(held.map(i => i.id));
    for(const iid in have){
      if(!want.has(iid)){ have[iid].parent?.remove(have[iid]); delete have[iid]; }
    }
    for(const item of held){
      if(have[item.id]) continue;
      have[item.id] = "loading";
      _itemObject(item, 1).then(obj => {
        if(have[item.id] !== "loading"){ return; }
        const hand = _rightHand(model);
        if(hand){
          hand.getWorldScale(_wsTmp);
          obj.scale.divideScalar(_wsTmp.x || 1);           // the rig's bones are often scaled (cm units)
          obj.position.set(0, 0.08 / (_wsTmp.x || 1), 0);
          hand.add(obj);
        } else {
          obj.position.set(0.22, 0.95, 0.18);              // no hand bone: held in front, at the right side
          model.add(obj);
        }
        have[item.id] = obj;
      });
    }
  }
}

const OPEN_STORAGE = new Set(["bookshelf", "display_shelf", "vinyl_shelf", "game_shelf", "shoe_rack", "coat_rack",
                              "clothes_rack", "wine_rack"]);
const _shelfShown = {};          // prop id -> {sig, group}
const _shelfBox = new THREE.Box3();
function _updateShelfItems(){
  const list = Array.isArray(_worldState.props) ? _worldState.props : Object.values(_worldState.props || {});
  const seen = new Set();
  for(const p of list){
    if(!p || !OPEN_STORAGE.has(p.template) || !props[p.id]) continue;
    const items = (p.items || []).filter(Boolean);
    seen.add(p.id);
    const sig = items.map(i => i.id).join(",");
    const cur = _shelfShown[p.id];
    if(cur && cur.sig === sig) continue;
    if(cur){ cur.group.parent?.remove(cur.group); }
    if(!items.length){ delete _shelfShown[p.id]; continue; }
    const group = new THREE.Group();
    group.userData.ignoreRaycast = true;
    _shelfShown[p.id] = { sig, group };
    _shelfBox.setFromObject(props[p.id]);
    const min = _shelfBox.min, max = _shelfBox.max;
    const wide = (max.x - min.x) >= (max.z - min.z);       // set out along the long side
    const span = wide ? max.x - min.x : max.z - min.z;
    const perRow = Math.max(1, Math.floor(span / 0.16));
    const rows = Math.max(1, Math.ceil(items.length / perRow));
    const height = Math.max(0.3, max.y - min.y);
    items.forEach((item, k) => {
      const row = Math.floor(k / perRow), col = k % perRow;
      const along = (wide ? min.x : min.z) + 0.08 + col * (span - 0.16) / Math.max(1, perRow - 1 || 1);
      const y = min.y + 0.12 + (rows > 1 ? row * (height - 0.3) / (rows - 1) : height * 0.45);
      _itemObject(item, 0.7).then(obj => {
        if(_shelfShown[p.id]?.group !== group) return;
        const cx = (min.x + max.x) / 2, cz = (min.z + max.z) / 2;
        obj.position.set(wide ? along : cx, y + (obj.userData.halfH || 0), wide ? cz : along);
        group.add(obj);
      });
    });
    scene.add(group);
  }
  for(const pid in _shelfShown){
    if(!seen.has(pid)){ _shelfShown[pid].group.parent?.remove(_shelfShown[pid].group); delete _shelfShown[pid]; }
  }
}

// The user (2026-12-15): Ctrl-click an item on the map to see what it is -- and for a pile of things on one spot,
// everything in it. Lists every placed item within half a tile of the one picked, with what's known about each.
// A door: locked or not (backend/systems/privacy.py::_sync_doors keeps its object_type).
function _doorLockHtml(itemId){
  const it = ((_worldState && _worldState.placed_items) || {})[itemId];
  if(!it || !["door", "door_locked"].includes(it.object_type)) return "";
  const locked = it.object_type === "door_locked";
  const whose = it.front_door_of ? `Front door${_houseNames[it.front_door_of] ? ` of ${_escapeHTML(_houseNames[it.front_door_of])}` : ""}`
    : `Door to the ${_escapeHTML(String(it.door_of || "room").split(":").pop().replace(/_\d+$/, "").replace(/_/g, " "))}`;
  return `<div style="margin:6px 0">${whose}: <b style="color:${locked ? "#f88" : "#8d8"}">${locked ? "🔒 locked" : "🔓 unlocked"}</b></div>`;
}

function _itemPileHtml(itemId){
  const all = (_worldState && _worldState.placed_items) || {};
  const me = all[itemId];
  if(!me) return "";
  const esc = (v) => String(v ?? "").replace(/[&<>"]/g, (ch) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[ch]));
  const pile = Object.values(all).filter((it) => it && Math.abs((it.x ?? 0) - (me.x ?? 0)) <= 0.5
    && Math.abs((it.y ?? 0) - (me.y ?? 0)) <= 0.5 && (it.building_id || null) === (me.building_id || null));
  pile.sort((a, b) => (a.id === itemId ? -1 : b.id === itemId ? 1 : String(a.name).localeCompare(String(b.name))));
  const states = (it) => Object.entries(it.states || {}).filter(([, v]) => v !== null && v !== "" && typeof v !== "object")
    .map(([k, v]) => `${esc(k.replace(/_/g, " "))}: ${esc(typeof v === "number" ? Math.round(v * 10) / 10 : v)}`).join(", ");
  const row = (it) => {
    const tpl = (definitions?.item_templates || {})[it.template_id] || {};
    const name = it.name || tpl.name || it.template_id || it.id;
    const qty = (it.quantity || 1) > 1 ? ` &times;${it.quantity}` : "";
    const cat = it.category || tpl.category || it.object_type || "";
    const st = states(it);
    // whose it is (the user, 2026-12-15: "the inspector should say whom it belongs to"): the owner of a personal
    // thing; a fixture (a door) or the mail belongs to the house; litter and anything else, whoever left it there
    const by = it.placed_by || it.left_by;
    const owner = it.owner_id ? _charName(it.owner_id)
      : (it.fixture || String(it.object_type || "").startsWith("door") || it.template_id === "document" && !by)
        ? (it.building_id ? `the house (${_charName(it.building_id)})` : "the house")
        : null;
    // roughly what it's worth (backend/systems/unguarded.py::value -- what makes it tempting to a thief) and how long
    // it's been lying here (the user, 2026-12-15)
    let worth = 0;
    if(!String(it.object_type || "").startsWith("litter")){
      worth = Number(it.base_price ?? it.price ?? tpl.base_price ?? tpl.price ?? 0) * Math.max(1, it.quantity || 1);
      const q = it.quality ?? tpl.quality;
      if(typeof q === "number" && q > 0 && q <= 1) worth *= 0.6 + 0.8 * q;
      const cash = it.cash ?? it.states?.cash;
      if(typeof cash === "number") worth += cash;
    }
    const since = it.placed_at_tick != null ? Math.max(0, (_worldState.tick || 0) - it.placed_at_tick) : null;
    const ago = since == null ? "" : since < 120 ? "just now" : since < 3600 ? `${Math.round(since / 60)} min`
      : since < 86400 ? `${Math.floor(since / 3600)} h ${Math.round((since % 3600) / 60)} min` : `${(since / 86400).toFixed(1)} days`;
    const extra = [worth > 0 ? `≈ $${worth >= 100 ? Math.round(worth) : worth.toFixed(2)}` : "worth nothing",
                   ago ? (ago === "just now" ? "put here just now" : `lying here ${ago}`) : "",
                   owner ? `belongs to ${esc(owner)}` : (by ? `left by ${esc(_charName(by))}` : "nobody's"),
                   owner && by && by !== it.owner_id ? `put down by ${esc(_charName(by))}` : "",
                   it.room_id ? esc(String(it.room_id).split(":").pop().replace(/_\d+$/, "").replace(/_/g, " ")) : ""]
      .filter(Boolean).join(" · ");
    return `<div style="margin:4px 0;${it.id === itemId ? "" : "opacity:.9"}"><b>${esc(name)}</b>${qty}`
      + `${cat ? ` <span style="opacity:.6">(${esc(cat)})</span>` : ""}`
      + `${st ? `<br><span style="font-size:11px">${st}</span>` : ""}`
      + `${extra ? `<br><span style="font-size:11px;opacity:.7">${extra}</span>` : ""}</div>`;
  };
  const head = pile.length > 1 ? `<div style="margin-top:8px"><b>Here (${pile.length} things)</b></div>` : `<div style="margin-top:8px"></div>`;
  return head + pile.map(row).join("");
}

async function updatePlacedItems(state){

  const active = new Set();

  for(const [id, item] of Object.entries(state.placed_items || {})){

    active.add(id);

    if(placedItems[id] && placedItems[id].userData.fallback && placedItems[id].userData.objType !== item.object_type){
      const old = placedItems[id];                       // its look changed (a door locked / unlocked): draw it anew
      old.parent?.remove(old);
      const k = selectable.indexOf(old); if(k >= 0) selectable.splice(k, 1);
      delete placedItems[id];
    }
    if(placedItems[id]){
      placedItems[id].position.set(item.x - 10, _restingHeight(item) + (placedItems[id].userData.halfH || 0), item.y - 7);
      continue;
    }

    if(loadingPlacedItems[id]) continue;
    loadingPlacedItems[id] = true;

    const resolved = resolveItem(definitions, item);
    const modelPath = resolveModel(resolved?.model);

    if(!modelPath){
      placedItems[id] = createFallbackPlacedItem(item);
      delete loadingPlacedItems[id];
      continue;
    }

    try {
      const loaded = await _loadItemModel(modelPath);
      const model = loaded.scene;

      model.position.set(item.x - 10, _restingHeight(item), item.y - 7);
      model.userData = { type: "placed_item", id: item.id, template: item.template_id };

      model.traverse((o) => {
        if(o.isMesh){
          o.castShadow = true;
          o.receiveShadow = true;
        }
      });

      selectable.push(model);
      scene.add(model);
      placedItems[id] = model;
    } catch(err){
      console.error("Failed to load placed item:", resolved?.model, err);
      placedItems[id] = createFallbackPlacedItem(item);
    }

    delete loadingPlacedItems[id];
  }

  for(const id in placedItems){
    if(active.has(id)) continue;
    scene.remove(placedItems[id]);
    removeSelectable(placedItems[id]);
    delete placedItems[id];
  }
}

// Places on the town map (backend systems/venues.py): a business or an empty lot is a solid block on its footprint
// (w x h tiles, its model's colour and height -- a placeholder until a mesh is set) with its name over it and a mat at
// the entrance; a seller roaming the park is a figure-sized block that walks, says its line, and isn't there outside
// its hours (or while busy with a client).
const VENUE_OBJECT_TYPES = new Set(["venue", "lot", "mobile_vendor"]);

function _venueLabelText(obj){
  return obj.says ? `${obj.label}: "${obj.says}"` : obj.label;
}

function createVenueObject(obj){
  const group = new THREE.Group();
  const mobile = obj.type === "mobile_vendor";
  const w = mobile ? 0.5 : (obj.w || 1), d = mobile ? 0.5 : (obj.h || 1);
  const h = Math.max(0.05, obj.height || (mobile ? 1.7 : 3));
  const mat = new THREE.MeshStandardMaterial({ color: new THREE.Color(obj.color || "#999999"), roughness: 0.85 });
  const box = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
  box.position.y = h / 2;
  box.castShadow = true;
  box.receiveShadow = true;
  box.userData = { type: "world_object", id: obj.id, objType: obj.type, venueId: obj.venue_id };
  group.add(box);
  if(!mobile && obj.entrance){
    const mat2 = new THREE.Mesh(new THREE.PlaneGeometry(0.9, 0.9), new THREE.MeshStandardMaterial({ color: 0x6b4f2a }));
    mat2.rotation.x = -Math.PI / 2;
    mat2.position.set(obj.entrance.x - obj.x, 0.02, obj.entrance.y - obj.y);
    group.add(mat2);
  }
  const div = document.createElement("div");
  div.style.cssText = `background: rgba(20,20,20,0.75); color: #fff; padding: 2px 6px; border-radius: 6px;
    font: 11px sans-serif; white-space: nowrap; pointer-events: none;`;
  div.textContent = _venueLabelText(obj);
  const label = new CSS2DObject(div);
  label.position.set(0, h + 0.4, 0);
  group.add(label);
  group.position.set(obj.x - 10, 0, obj.y - 7);
  group.visible = obj.present !== false;
  group.userData = { type: "world_object", id: obj.id, objType: obj.type, venue: true, box, mat, div, label,
                     sig: `${obj.w}|${obj.h}|${obj.height}|${obj.color}|${obj.type}`, target: { x: obj.x, y: obj.y } };
  selectable.push(box);
  scene.add(group);
  return group;
}

function updateVenueObject(group, obj){
  const u = group.userData;
  u.target = { x: obj.x, y: obj.y };
  if(obj.type !== "mobile_vendor") group.position.set(obj.x - 10, 0, obj.y - 7);
  group.visible = obj.present !== false;
  u.label.visible = group.visible;
  const text = _venueLabelText(obj);
  if(u.div.textContent !== text) u.div.textContent = text;
}

// Sellers walk a tile at a time: ease them between positions instead of jumping.
function animateVenueObjects(){
  for(const id in worldObjects){
    const g = worldObjects[id];
    const u = g?.userData;
    if(!u?.venue || u.objType !== "mobile_vendor" || !u.target) continue;
    const tx = u.target.x - 10, tz = u.target.y - 7;
    const dx = tx - g.position.x, dz = tz - g.position.z;
    if(Math.abs(dx) + Math.abs(dz) > 6){ g.position.set(tx, 0, tz); continue; }
    g.position.x += dx * 0.08;
    g.position.z += dz * 0.08;
  }
}

function _removeVenueObject(g){
  if(g.userData?.label) g.remove(g.userData.label);
  if(g.userData?.box) removeSelectable(g.userData.box);
}

async function updateWorldObjects(state){

  const active = new Set();

  for(const obj of state.world_objects || []){

    if(!obj.id) continue;   // can't track without a stable id -- skip
    active.add(obj.id);

    if(VENUE_OBJECT_TYPES.has(obj.type) && !obj.model){
      const sig = `${obj.w}|${obj.h}|${obj.height}|${obj.color}|${obj.type}`;
      const have = worldObjects[obj.id];
      if(have && have.userData?.venue && have.userData.sig === sig){
        updateVenueObject(have, obj);
        continue;
      }
      if(have){ _removeVenueObject(have); scene.remove(have); removeSelectable(have); }
      worldObjects[obj.id] = createVenueObject(obj);
      continue;
    }

    if(worldObjects[obj.id]){
      worldObjects[obj.id].position.set(obj.x - 10, 0.15, obj.y - 7);
      continue;
    }

    if(loadingWorldObjects[obj.id]) continue;
    loadingWorldObjects[obj.id] = true;

    // world_objects carry a bare "model" key (not a template id) -- see
    // service_worker_runtime.py's deposit_mail()/drop_package(). Try it
    // through the same meshbank-or-raw-path resolution as everything else.
    const modelPath = resolveModel(obj.model);

    if(!modelPath){
      worldObjects[obj.id] = createFallbackWorldObject(obj);
      delete loadingWorldObjects[obj.id];
      continue;
    }

    try {
      const loaded = await loadModelCached(modelPath);
      const model = loaded.scene;

      model.position.set(obj.x - 10, 0.15, obj.y - 7);
      model.userData = { type: "world_object", id: obj.id, objType: obj.type };

      model.traverse((o) => {
        if(o.isMesh){
          o.castShadow = true;
          o.receiveShadow = true;
        }
      });

      selectable.push(model);
      scene.add(model);
      worldObjects[obj.id] = model;
    } catch(err){
      console.error("Failed to load world object:", obj.model, err);
      worldObjects[obj.id] = createFallbackWorldObject(obj);
    }

    delete loadingWorldObjects[obj.id];
  }

  for(const id in worldObjects){
    if(active.has(id)) continue;
    if(worldObjects[id].userData?.venue) _removeVenueObject(worldObjects[id]);
    scene.remove(worldObjects[id]);
    removeSelectable(worldObjects[id]);
    delete worldObjects[id];
  }
}

// =========================================================
// RESPONDERS (police/medical/fire, en route or just arrived)
// =========================================================
// No dedicated vehicle model exists yet for any of these, so this is a
// permanent (not "until a real model arrives") tagged-primitive marker,
// same spirit as createFallbackProp but color-coded per service so an
// ambulance/cruiser/engine reads as a distinct thing at a glance.
const _RESPONDER_COLORS = {
  police:  0x2255cc,   // blue
  medical: 0xdd2222,   // red (ambulance)
  fire:    0xff7a1a,   // orange
};

function createResponderMarker(r){
  const color = _RESPONDER_COLORS[r.type] || 0x999999;

  const mesh = new THREE.Mesh(
    new THREE.BoxGeometry(0.6, 0.5, 1.1),
    new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.35, roughness: 0.5 })
  );

  mesh.position.set(r.location.x - 10, 0.4, r.location.y - 7);
  mesh.userData = { type: "responder", id: r.id, responderType: r.type };

  selectable.push(mesh);
  scene.add(mesh);
  return mesh;
}

function updateResponders(state){

  const active = new Set();

  for(const r of state.responders || []){

    if(!r.id || !r.location) continue;
    active.add(r.id);

    if(responders[r.id]){
      responders[r.id].position.set(r.location.x - 10, 0.4, r.location.y - 7);
      continue;
    }

    responders[r.id] = createResponderMarker(r);
  }

  for(const id in responders){
    if(active.has(id)) continue;
    scene.remove(responders[id]);
    removeSelectable(responders[id]);
    delete responders[id];
  }
}

// =========================================================
// SPEECH BUBBLES
// =========================================================

function updatePropSpeech(prop){
  const obj = props[prop.id];
  const text = prop.current_speech?.utterance?.trim();
  const key = "prop:" + prop.id;
  if(!text || !obj) return;                        // it fades by itself (_ageSpeechBubbles)
  const b = getOrCreateBubble(key);
  b.div.style.maxWidth = "220px";
  _say(b, "\u{1F4FA} " + text, prop.current_speech.expires_at_tick);
}

// How long a bubble stays: what the server gives the line (7 s in a conversation, 8 s other remarks, 15 s the news). Fresh for the first
// 40 %, then it slowly turns grey and thins out, and is gone SPEECH_TAIL_MS after its time -- counted here, so a late or missed update
// never leaves one hanging (the user, 2026-12-29).
const SPEECH_DEFAULT_S = 7, SPEECH_FRESH = 0.4, SPEECH_TAIL_MS = 1500;

function _say(b, text, expiresAt){
  const key = text + "|" + (expiresAt ?? "");
  if(b.said === key) return;
  b.said = key;
  const left = expiresAt != null && _worldState.tick != null ? expiresAt - _worldState.tick : SPEECH_DEFAULT_S;
  if(left <= 0) return;                            // an old line, still there after a reload
  b.lifeMs = Math.max(3, Math.min(20, left)) * 1000;
  b.at = performance.now();
  b.mode = "speech";
  b.step = null;
  b.div.textContent = text;
}

const _mix = (a, b, t) => Math.round(a + (b - a) * t);

// Every frame: bubbles hang over the sim (or TV) but aren't part of its model, so a wall, a closed house or a rebuilt model doesn't take
// them away.
function _ageSpeechBubbles(){
  const now = performance.now();
  for(const id in speechBubbles){
    const b = speechBubbles[id];
    const prop = id.startsWith("prop:");
    const model = prop ? props[id.slice(5)] : sims[id];
    const c = prop ? null : _worldState.characters?.[id];
    let show = !!model && !!b.mode && !(c && (c.off_grid || c.travel_hidden));
    if(show && b.mode === "sleep") show = model.visible;       // "Zzz" belongs to the room, not to the street
    if(show && b.mode === "speech"){
      const age = (now - b.at) / b.lifeMs;
      if(now - b.at >= b.lifeMs + SPEECH_TAIL_MS){ b.mode = null; show = false; }
      else {
        const g = Math.min(1, Math.max(0, (age - SPEECH_FRESH) / (1 - SPEECH_FRESH)));
        const tail = Math.max(0, now - b.at - b.lifeMs) / SPEECH_TAIL_MS;
        const step = Math.round(g * 20) + "|" + Math.round(tail * 20);
        if(step !== b.step){                                   // only when it changes to look at
          b.step = step;
          const bg = _mix(255, 165, g), fg = _mix(17, 60, g);
          b.div.style.background = `rgba(${bg},${bg},${bg},0.92)`;
          b.div.style.color = `rgb(${fg},${fg},${fg})`;
          b.div.style.opacity = String((1 - 0.35 * g) * (1 - tail));
        }
      }
    }
    if(show){
      model.updateWorldMatrix(true, false);
      b.cssObject.position.set(0, prop ? 1.2 : 2.6, 0).applyMatrix4(model.matrixWorld);
    }
    b.cssObject.visible = show;
  }
}

function getOrCreateBubble(id){

  if(speechBubbles[id]){
    return speechBubbles[id];
  }

  const div = document.createElement("div");
  div.className = "speech-bubble";
  div.style.cssText = `
    background: rgba(255,255,255,0.92);
    color: #111;
    padding: 4px 8px;
    border-radius: 10px;
    font-size: 12px;
    font-family: sans-serif;
    max-width: 160px;
    text-align: center;
    white-space: normal;
    pointer-events: none;
    box-shadow: 0 2px 6px rgba(0,0,0,0.25);
    display: none;
  `;

  const cssObject = new CSS2DObject(div);
  cssObject.visible = false;
  scene.add(cssObject);
  speechBubbles[id] = { cssObject, div, mode: null, said: null };
  return speechBubbles[id];
}

// When a sleeping character wakes, as HH:MM (activity start + duration, projected through the last-fetched calendar).
function _sleepUntil(c){
  if(c.activity?.type !== "sleep" || c.activity.phase !== "using" || !_lastCalendar || _lastCalendarWorldTick == null) return null;
  const wakeTick = (c.activity.phase_started_tick || 0) + (c.activity.duration || 0);
  const proj = _projectCalendarForward(_lastCalendar, wakeTick - _lastCalendarWorldTick);
  if(!proj || proj.hour == null) return null;
  return `${String(proj.hour).padStart(2, "0")}:${String(proj.minute ?? 0).padStart(2, "0")}`;
}

function updateSpeechBubbles(state){

  const active = new Set(
    Object.keys(state.characters || {})
  );

  for(const [id, c]
    of Object.entries(state.characters || {})
  ){
    const model = sims[id];
    if(!model) continue;

    const b = getOrCreateBubble(id);

    const speech = c.current_speech;
    // .trim() guards against a whitespace-only utterance slipping through
    // some server-side code path — truthy but visually blank, which would
    // otherwise show as an empty bubble box.
    const utterance = speech?.utterance?.trim();

    if(utterance){
      // Confirmed live bug: a page reload resets this tracker to empty,
      // so the very next update treated whatever OLD, unchanged
      // current_speech a character already had (from long before the
      // reload) as brand-new -- re-logging a real player-reported stale
      // decision with a freshly-current timestamp made it look like it
      // had just happened again, when nothing new had occurred at all.
      // Seed silently on first sight of a character instead of logging
      // it as an event; only a genuine SUBSEQUENT change gets logged.
      const seenBefore = Object.prototype.hasOwnProperty.call(_lastLoggedSpeech, id);
      if(utterance !== _lastLoggedSpeech[id]){
        _lastLoggedSpeech[id] = utterance;
        if(seenBefore) terminalLog("said", c.name || _worldState.characters?.[id]?.name || _charName(id) || id, utterance);
      }
    }

    // Shown and aged in _ageSpeechBubbles(), which sets cssObject.visible (the CSS2DRenderer overwrites style.display every frame).
    if(utterance) _say(b, utterance, speech.expires_at_tick);
    const wake = b.mode !== "speech" ? _sleepUntil(c) : null;
    if(wake){
      // Asleep: say so above them, with when they'll wake (the Status tab shows the full date).
      if(b.mode !== "sleep") b.div.style.cssText += "background: rgba(255,255,255,0.92); color: #111; opacity: 0.7;";
      b.mode = "sleep";
      b.div.textContent = `Zzz… until ${wake}`;
    } else if(b.mode === "sleep"){
      b.mode = null;
    }
  }

  // remove bubbles for characters that left
  for(const id in speechBubbles){
    if(!id.startsWith("prop:") && !active.has(id)) _dropBubble(id);
  }
}

function _dropBubble(id){
  if(!speechBubbles[id]) return;
  scene.remove(speechBubbles[id].cssObject);
  delete speechBubbles[id];
}

// =========================================================
// ORGASM METER (systems/intercourse_session.py) -- a small bar above a
// character's head while c.orgasm_meter > 0, same CSS2DObject-per-
// character pattern as the speech bubble above it, just parked a little
// higher so the two never overlap.
// =========================================================

const orgasmMeters = {};   // id → { cssObject, div, fill }

function getOrCreateOrgasmMeter(id){
  if(orgasmMeters[id]) return orgasmMeters[id];

  const div = document.createElement("div");
  div.style.cssText = `
    width: 46px;
    height: 6px;
    background: rgba(0,0,0,0.5);
    border: 1px solid rgba(255,255,255,0.6);
    border-radius: 3px;
    overflow: hidden;
    pointer-events: none;
    display: none;
  `;
  const fill = document.createElement("div");
  fill.style.cssText = `
    height: 100%;
    width: 0%;
    background: linear-gradient(90deg, #ff5fa8, #ff2f7c);
  `;
  div.appendChild(fill);

  const cssObject = new CSS2DObject(div);
  cssObject.position.set(0, 3.1, 0);   // above the speech bubble
  orgasmMeters[id] = { cssObject, div, fill };
  return orgasmMeters[id];
}

function updateOrgasmMeters(state){
  const active = new Set();

  for(const [id, c] of Object.entries(state.characters || {})){
    const model = sims[id];
    if(!model) continue;

    const meter = c.orgasm_meter || 0;
    if(meter <= 0){
      if(orgasmMeters[id]) orgasmMeters[id].cssObject.visible = false;
      continue;
    }

    active.add(id);
    const { cssObject, div, fill } = getOrCreateOrgasmMeter(id);
    if(!model.getObjectById(cssObject.id)) model.add(cssObject);

    div.style.display = "block";
    cssObject.visible = true;
    fill.style.width = `${Math.max(0, Math.min(100, meter))}%`;
    // Climbs toward a hotter color the closer to climax.
    fill.style.background = meter >= 80
      ? "linear-gradient(90deg, #ff2f7c, #ff2020)"
      : "linear-gradient(90deg, #ff5fa8, #ff2f7c)";
  }

  for(const id in orgasmMeters){
    if(active.has(id)) continue;
    const { cssObject } = orgasmMeters[id];
    const model = sims[id];
    if(model) model.remove(cssObject);
    delete orgasmMeters[id];
  }
}

// =========================================================
// DEBUG OVERLAY SETTINGS (localStorage-backed, per client)
// =========================================================
// New pattern for this file -- localStorage is otherwise unused
// anywhere in the frontend. Versioned + merged with defaults on read
// (not trusted outright) so a channel added later doesn't read as
// undefined for a client with an older saved blob.

const DEBUG_SETTINGS_KEY = "holosims_debug_settings";
const DEBUG_SETTINGS_DEFAULTS = {
  version: 1,
  showThoughtBubbles: true,   // on by default -- distinguishes real speech (white bubble) from internal thought/reflection (blue bubble)
  showBadges: true,            // the whole point of this feature is seeing these work
  // Per the user's explicit ask: colored debug bubbles for action/
  // activity execution (green), reactions (red), and violent/illegal
  // actions (purple) -- default OFF, this is a debugging aid, not
  // something to clutter the normal viewing experience.
  showDebugEventBubbles: false,
  thoughtChannels: { thought: true, reflection: true, current_intention: false },
  badgeChannels:   { worries: true, current_intention: true },
  // Gated behind a deliberate character selection first (unlike the two
  // above, which apply ambiently to every character). Default off --
  // this is debug data, not something to clutter the normal viewing
  // experience by default.
  perceptionOverlays: { visionRange: false, hearingRange: false, lineOfSight: false },
};

function _loadDebugSettings(){
  try{
    const stored = JSON.parse(localStorage.getItem(DEBUG_SETTINGS_KEY) || "{}");
    return {
      ...DEBUG_SETTINGS_DEFAULTS,
      ...stored,
      thoughtChannels:    { ...DEBUG_SETTINGS_DEFAULTS.thoughtChannels,    ...(stored.thoughtChannels    || {}) },
      badgeChannels:      { ...DEBUG_SETTINGS_DEFAULTS.badgeChannels,      ...(stored.badgeChannels      || {}) },
      perceptionOverlays: { ...DEBUG_SETTINGS_DEFAULTS.perceptionOverlays, ...(stored.perceptionOverlays || {}) },
    };
  } catch(e){
    return { ...DEBUG_SETTINGS_DEFAULTS };
  }
}

function _saveDebugSettings(){
  localStorage.setItem(DEBUG_SETTINGS_KEY, JSON.stringify(_debugSettings));
}

let _debugSettings = _loadDebugSettings();

// =========================================================
// DEBUG OVERLAY CHANNELS
// =========================================================
// Plain descriptor arrays -- adding a new debug data source later is a
// one-line addition here, the settings modal renders checkboxes from
// these arrays automatically (see openDebugSettingsModal below), no
// new UI code needed per channel.

function _formatIntention(c){
  const i = c.current_intention;
  if(!i) return null;
  return `${i.type}${i.reason ? ": " + i.reason : ""}`;
}

// last_thought/last_reflection are genuinely one-shot LLM output
// (agent_loop.py writes them unconditionally every think() call) --
// current_intention is offered here too (off by default) for anyone
// who wants the transient/log framing instead of (or alongside) the
// persistent badge version below.
const THOUGHT_CHANNELS = [
  { id: "thought",            label: "Thought",           extract: c => c.last_thought },
  { id: "reflection",         label: "Reflection",        extract: c => c.last_reflection },
  { id: "current_intention",  label: "Current intention", extract: _formatIntention },
];

function _highestWorry(c){
  const worries = c.worries || {};
  let best = null;
  for(const [subjectId, w] of Object.entries(worries)){
    if((w.suspicion_level || 0) <= 0.1) continue;   // matches worries.py's ACTIVE_THRESHOLD
    if(!best || w.suspicion_level > best.suspicion_level) best = { subjectId, ...w };
  }
  return best;
}

// worries is a dict keyed by subject_id (not a list) -- systems/worries.py.
// current_intention persists across many ticks by nature, so it's the
// natural badge candidate (stays indicated as long as it's in effect),
// unlike the thought-bubble version above which times out on no change.
const BADGE_CHANNELS = [
  {
    id: "worries", label: "Suspicion", icon: "\u{1F441}️", color: "#f87171",
    active: c => !!_highestWorry(c),
    detail: c => {
      const w = _highestWorry(c);
      return w ? `Suspicious of ${w.subjectId}` : "";
    },
  },
  {
    id: "current_intention", label: "Intention", icon: "\u{1F3AF}", color: "#60a5fa",
    active: c => !!c.current_intention,
    detail: c => _formatIntention(c) || "",
  },
];

// =========================================================
// THOUGHT BUBBLES
// =========================================================
// Shows internal LLM state (thought/reflection, not spoken aloud) as a
// transient blue bubble above the character's head, distinct from real
// speech bubbles (updateSpeechBubbles() above, white background --
// never touched or gated by this). White = actually uttered out loud;
// blue = everything else (internal thought/reflection). Still toggleable
// off via the debug settings modal for anyone who only wants to see
// what's actually said.

const _lastThoughtContent = {};   // id -> last shown combined string
const _thoughtHideTimers  = {};   // id -> setTimeout handle
const THOUGHT_BUBBLE_HIDE_MS = 6000;

function getOrCreateThoughtBubble(id){
  if(thoughtBubbles[id]) return thoughtBubbles[id];

  const div = document.createElement("div");
  div.className = "thought-bubble-debug";
  div.style.cssText = `
    background: rgba(59,110,207,0.92);
    color: #f0f4ff;
    padding: 4px 8px;
    border-radius: 8px;
    border: 1px solid #82a6f5;
    font-size: 11px;
    font-family: monospace;
    max-width: 200px;
    text-align: center;
    white-space: normal;
    pointer-events: none;
    box-shadow: 0 2px 6px rgba(0,0,0,0.35);
    display: none;
  `;

  const cssObject = new CSS2DObject(div);
  cssObject.position.set(0, 3.2, 0);   // above the speech bubble (2.6)
  thoughtBubbles[id] = { cssObject, div };
  return thoughtBubbles[id];
}

function updateThoughtBubbles(state){
  const active = new Set(Object.keys(state.characters || {}));

  if(!_debugSettings.showThoughtBubbles){
    for(const id in thoughtBubbles){
      thoughtBubbles[id].cssObject.visible = false;
    }
    return;
  }

  for(const [id, c] of Object.entries(state.characters || {})){
    const model = sims[id];
    if(!model) continue;

    const { cssObject, div } = getOrCreateThoughtBubble(id);
    if(!model.getObjectById(cssObject.id)) model.add(cssObject);

    const enabledChannels = THOUGHT_CHANNELS.filter(
      ch => _debugSettings.thoughtChannels[ch.id]
    );
    const combined = enabledChannels
      .map(ch => ch.extract(c))
      .filter(Boolean)
      .join(" | ");

    // Confirmed live bug (player report: "current_intention" bubble
    // shows right after a page reload then disappears in a few seconds,
    // even though the intention itself has been active for hours) --
    // exactly the same class of bug already fixed for speech bubbles'
    // _lastLoggedSpeech: a reload resets this tracker to empty, so the
    // very next update sees undefined !== combined and treats whatever
    // OLD, unchanged content a character already had as brand new.
    // Seed silently on first sight instead; only a genuine SUBSEQUENT
    // change re-triggers the visible bubble + hide timer.
    const seenBefore = Object.prototype.hasOwnProperty.call(_lastThoughtContent, id);
    if(combined && combined !== _lastThoughtContent[id]){
      _lastThoughtContent[id] = combined;
      if(seenBefore){
        div.textContent = combined;
        cssObject.visible = true;

        clearTimeout(_thoughtHideTimers[id]);
        _thoughtHideTimers[id] = setTimeout(() => {
          cssObject.visible = false;
        }, THOUGHT_BUBBLE_HIDE_MS);
      }
    }
  }

  for(const id in thoughtBubbles){
    if(active.has(id)) continue;
    const { cssObject } = thoughtBubbles[id];
    const model = sims[id];
    if(model) model.remove(cssObject);
    clearTimeout(_thoughtHideTimers[id]);
    delete _thoughtHideTimers[id];
    // Confirmed live bug (real player report + screenshot): deleting
    // this on every out-of-view cleanup (which fires constantly --
    // server-side viewport filtering, not just a character actually
    // leaving for good) meant the moment they came back into view,
    // whatever content they already had -- however old -- was treated
    // as brand new and popped the bubble right back up. Their content
    // hasn't changed just because the client briefly lost track of
    // them; leave the memory of it alone so only a genuine change
    // re-triggers the bubble.
    delete thoughtBubbles[id];
  }
}

// =========================================================
// DEBUG EVENT BUBBLES (systems/debug_log.py) -- action/activity execution
// (green), reactions (red), violent/illegal actions (purple). Default OFF
// (_debugSettings.showDebugEventBubbles) -- a debugging aid, not part of
// the normal viewing experience. Parked above the thought bubble (3.2) so
// the two never overlap.
// =========================================================

const _DEBUG_EVENT_COLORS = {
  action:    "rgba(46,160,67,0.92)",
  activity:  "rgba(46,160,67,0.92)",
  reaction:  "rgba(220,53,69,0.92)",
  violation: "rgba(147,51,234,0.92)",
};

function getOrCreateDebugEventBubble(id){
  if(debugEventBubbles[id]) return debugEventBubbles[id];

  const div = document.createElement("div");
  div.className = "debug-event-bubble";
  div.style.cssText = `
    color: #fff;
    padding: 3px 7px;
    border-radius: 6px;
    font-size: 10px;
    font-family: monospace;
    max-width: 220px;
    text-align: center;
    white-space: normal;
    pointer-events: none;
    box-shadow: 0 2px 6px rgba(0,0,0,0.35);
    display: none;
  `;

  const cssObject = new CSS2DObject(div);
  cssObject.position.set(0, 3.8, 0);
  debugEventBubbles[id] = { cssObject, div };
  return debugEventBubbles[id];
}

function updateDebugEventBubbles(state){
  const active = new Set(Object.keys(state.characters || {}));

  if(!_debugSettings.showDebugEventBubbles){
    for(const id in debugEventBubbles){
      debugEventBubbles[id].cssObject.visible = false;
    }
    return;
  }

  const tick = state.tick || 0;

  for(const [id, c] of Object.entries(state.characters || {})){
    const model = sims[id];
    if(!model) continue;

    const { cssObject, div } = getOrCreateDebugEventBubble(id);
    if(!model.getObjectById(cssObject.id)) model.add(cssObject);

    const ev = c.current_debug_event;
    const live = ev && ev.text && tick <= (ev.expires_at_tick || 0);
    if(live){
      div.textContent = ev.text;
      div.style.background = _DEBUG_EVENT_COLORS[ev.category] || _DEBUG_EVENT_COLORS.action;
      cssObject.visible = true;
    } else {
      cssObject.visible = false;
    }
  }

  for(const id in debugEventBubbles){
    if(active.has(id)) continue;
    const { cssObject } = debugEventBubbles[id];
    const model = sims[id];
    if(model) model.remove(cssObject);
    delete debugEventBubbles[id];
  }
}

// =========================================================
// DEBUG OVERLAY: BADGES
// =========================================================
// Debug-only -- persistent icons for "ongoing" conditions, visible for
// as long as the underlying state is true. No timer/decay (unlike
// thought bubbles above) -- just mirrors current backend state every
// update. This is what actually shows worries/suspicion working
// in-world.

function getOrCreateBadge(id){
  if(badges[id]) return badges[id];

  const div = document.createElement("div");
  div.className = "debug-badge-row";
  div.style.cssText = `
    display: flex;
    flex-direction: row;
    gap: 3px;
    pointer-events: none;
  `;

  const cssObject = new CSS2DObject(div);
  cssObject.position.set(0, 2.1, 0);   // below speech bubbles
  badges[id] = { cssObject, div };
  return badges[id];
}

function updateBadges(state){
  const active = new Set(Object.keys(state.characters || {}));

  if(!_debugSettings.showBadges){
    for(const id in badges){
      badges[id].cssObject.visible = false;
    }
    return;
  }

  for(const [id, c] of Object.entries(state.characters || {})){
    const model = sims[id];
    if(!model) continue;

    const { cssObject, div } = getOrCreateBadge(id);
    if(!model.getObjectById(cssObject.id)) model.add(cssObject);

    const activeChannels = BADGE_CHANNELS.filter(
      ch => _debugSettings.badgeChannels[ch.id] && ch.active(c)
    );

    if(activeChannels.length === 0){
      cssObject.visible = false;
      continue;
    }

    div.innerHTML = "";
    for(const ch of activeChannels){
      const span = document.createElement("span");
      span.title = ch.detail(c) || ch.label;
      span.style.cssText = `
        background: rgba(30,34,41,0.9);
        border: 1.5px solid ${ch.color};
        border-radius: 50%;
        width: 18px;
        height: 18px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 11px;
      `;
      span.textContent = ch.icon;
      div.appendChild(span);
    }
    cssObject.visible = true;
  }

  for(const id in badges){
    if(active.has(id)) continue;
    const { cssObject } = badges[id];
    const model = sims[id];
    if(model) model.remove(cssObject);
    delete badges[id];
  }
}

// =========================================================
// DEBUG OVERLAY: PERCEPTION (vision/hearing/LOS, selected character only)
// =========================================================
// World-space geometry (ground-flat circles + lines), not CSS2D -- real
// THREE.Line scene geometry, shown only for selectedCharacterId, unlike
// thought bubbles/badges which apply to every character at once.
// Materials built once and reused; only geometry is rebuilt+disposed per
// update, mirroring censorBars.js's disposal idiom (the ported ring
// technique's original home, definitions.js's _ixUpdateRadiusRing, is an
// editor-only, low-frequency function that gets away without disposing --
// not safe to copy here, where this runs every network tick for a whole
// live viewer session).

const PERCEPTION_OVERLAY_CHANNELS = [
  { id: "visionRange",  label: "Vision range" },
  { id: "hearingRange", label: "Hearing range" },
  { id: "lineOfSight",  label: "Line of sight" },
];

let _perceptionRanges = null;         // { visual_range, hearing_range } | null
let _lastSelectedBuildingId = undefined;
let perceptionOverlay = { visionRing: null, detectRing: null, hearingRing: null, losLines: [] };

const _visionRingMaterial  = new THREE.LineBasicMaterial({ color: 0xf5c518 });
const _hearingRingMaterial = new THREE.LineBasicMaterial({ color: 0x5ac8fa });
const _detectRingMaterial  = new THREE.LineBasicMaterial({ color: 0x8a6d0b });   // how far a person can still be made out (not recognised)
const _losLineMaterial     = new THREE.LineBasicMaterial({ color: 0xff5a5a });

function _buildRingGeometry(cx, cz, radius, segs = 48){
  const pts = [];
  for(let i = 0; i <= segs; i++){
    const a = (i / segs) * Math.PI * 2;
    pts.push(new THREE.Vector3(cx + Math.cos(a) * radius, 0.02, cz + Math.sin(a) * radius));
  }
  return new THREE.BufferGeometry().setFromPoints(pts);
}

function _disposeRing(ring){
  if(!ring) return;
  scene.remove(ring);
  ring.geometry.dispose();
}

function _disposeLosLines(){
  for(const line of perceptionOverlay.losLines){
    scene.remove(line);
    line.geometry.dispose();
  }
  perceptionOverlay.losLines = [];
}

// visual_range()/hearing_range() (brain/perception.py) are pure functions,
// never persisted onto the character dict -- fetched from a small server
// endpoint rather than replicated in JS, to avoid a two-language drift
// bug between the Python formula and a client-side copy.
async function fetchPerceptionRanges(id){
  try{
    // Relative path, proxied same-origin -- matches the established
    // pattern every other HTTP endpoint in this app already uses
    // (/api, /resources, /debug are all proxied through nginx in
    // production and vite's dev-server proxy locally; /view is added
    // alongside them in both nginx.conf and vite.config.js for this).
    // The WS connection goes through the same origin too (nginx /ws).
    const resp = await fetch(`/view/perception-range/${encodeURIComponent(id)}?sim_id=default`);
    if(!resp.ok) return;
    const data = await resp.json();
    if(selectedCharacterId === id) _perceptionRanges = data;
  } catch(e){
    // Network hiccup -- leave any previously-fetched ranges in place
    // rather than blanking the overlay for one bad request.
  }
}

// Coarse fallback poll, purely to catch a day/night threshold crossing
// while a character stays selected across a day/night cycle -- NOT a
// substitute for the building_id-diff immediate refetch below.
// Deliberately infrequent: this value changes at most twice a day, and
// event-triggering precisely on the hour cutoff would mean replicating
// that threshold in JS too, the exact drift risk this endpoint exists
// to avoid.
setInterval(() => {
  if(selectedCharacterId) fetchPerceptionRanges(selectedCharacterId);
}, 45000);

function updatePerceptionOverlay(state){
  const settings = _debugSettings.perceptionOverlays;
  const anyOn = settings.visionRange || settings.hearingRange || settings.lineOfSight;

  if(!selectedCharacterId || !anyOn){
    _disposeRing(perceptionOverlay.visionRing);
    _disposeRing(perceptionOverlay.hearingRing);
    _disposeLosLines();
    perceptionOverlay.visionRing = null;
    _disposeRing(perceptionOverlay.detectRing);
    perceptionOverlay.detectRing = null;
    perceptionOverlay.hearingRing = null;
    _lastSelectedBuildingId = undefined;
    return;
  }

  const c = state.characters?.[selectedCharacterId];
  const model = sims[selectedCharacterId];
  if(!c || !model) return;

  // Confirmed live bug (player report: selecting an off-grid character
  // showed their vision/hearing range rings drifting around the map as
  // if they were still there, invisibly walking around) -- this overlay
  // is added straight to the scene at model.position, not as a child of
  // the character's own mesh, so it never inherited the model.visible=
  // false that _isCharacterHidden() already sets correctly elsewhere.
  // Same "not really here right now" state, so treat it the same as no
  // selection at all rather than drawing rings around empty space.
  if(_isCharacterHidden(c)){
    _disposeRing(perceptionOverlay.visionRing);
    _disposeRing(perceptionOverlay.hearingRing);
    _disposeLosLines();
    perceptionOverlay.visionRing = null;
    _disposeRing(perceptionOverlay.detectRing);
    perceptionOverlay.detectRing = null;
    perceptionOverlay.hearingRing = null;
    return;
  }

  // Immediate refetch on building_id change -- zero drift risk, just a
  // string diff, not reimplementing the night/indoor formula client-side.
  if(c.building_id !== _lastSelectedBuildingId){
    _lastSelectedBuildingId = c.building_id;
    fetchPerceptionRanges(selectedCharacterId);
  }

  if(!_perceptionRanges) return;   // first fetch hasn't resolved yet

  const cx = model.position.x;
  const cz = model.position.z;

  _disposeRing(perceptionOverlay.visionRing);
  perceptionOverlay.visionRing = null;
  _disposeRing(perceptionOverlay.detectRing);
  perceptionOverlay.detectRing = null;
  if(settings.visionRange && _perceptionRanges.visual_range != null){
    const geom = _buildRingGeometry(cx, cz, _perceptionRanges.visual_range);
    perceptionOverlay.visionRing = new THREE.Line(geom, _visionRingMaterial);
    scene.add(perceptionOverlay.visionRing);
  }
  if(settings.visionRange && _perceptionRanges.detection_range > 0){
    const geom = _buildRingGeometry(cx, cz, _perceptionRanges.detection_range);
    perceptionOverlay.detectRing = new THREE.Line(geom, _detectRingMaterial);
    scene.add(perceptionOverlay.detectRing);
  }

  _disposeRing(perceptionOverlay.hearingRing);
  perceptionOverlay.hearingRing = null;
  if(settings.hearingRange && _perceptionRanges.hearing_range != null){
    const geom = _buildRingGeometry(cx, cz, _perceptionRanges.hearing_range);
    perceptionOverlay.hearingRing = new THREE.Line(geom, _hearingRingMaterial);
    scene.add(perceptionOverlay.hearingRing);
  }

  // c.perception.visible_people (brain/perception.py::perceive_people) is
  // already gated by BOTH within-visual_range AND a real line_of_sight
  // check before an entry appears there -- zero new backend work needed
  // to know who to draw LOS lines to.
  _disposeLosLines();
  if(settings.lineOfSight){
    const visiblePeople = c.perception?.visible_people || [];
    for(const p of visiblePeople){
      const otherModel = sims[p.id];
      if(!otherModel) continue;
      const geom = new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(cx, 0.02, cz),
        new THREE.Vector3(otherModel.position.x, 0.02, otherModel.position.z),
      ]);
      const line = new THREE.Line(geom, _losLineMaterial);
      scene.add(line);
      perceptionOverlay.losLines.push(line);
    }
  }
}

// =========================================================
// DEBUG OVERLAY SETTINGS MODAL
// =========================================================

function _renderChannelCheckboxes(channels, enabledMap, groupKey){
  return channels.map(ch => `
    <div class="modal-row">
      <label style="cursor:pointer; flex:1;">
        <input type="checkbox" data-group="${groupKey}" data-channel="${ch.id}"
               ${enabledMap[ch.id] ? "checked" : ""} />
        ${ch.label}
      </label>
    </div>
  `).join("");
}

function renderDebugSettingsModal(){
  const body = document.getElementById("debugSettingsModalBody");
  if(!body) return;

  body.innerHTML = `
    <div class="modal-row">
      <label style="cursor:pointer; flex:1;">
        <input type="checkbox" id="dbgShowThoughtBubbles" ${_debugSettings.showThoughtBubbles ? "checked" : ""} />
        Show thought bubbles
      </label>
    </div>
    <div class="modal-row">
      <label style="cursor:pointer; flex:1;">
        <input type="checkbox" id="dbgShowBadges" ${_debugSettings.showBadges ? "checked" : ""} />
        Show badges
      </label>
    </div>
    <div class="modal-row">
      <label style="cursor:pointer; flex:1;">
        <input type="checkbox" id="dbgShowDebugEventBubbles" ${_debugSettings.showDebugEventBubbles ? "checked" : ""} />
        Show action/activity/reaction debug bubbles (green/red/purple)
      </label>
    </div>
    <h4>Thought bubble sources</h4>
    ${_renderChannelCheckboxes(THOUGHT_CHANNELS, _debugSettings.thoughtChannels, "thoughtChannels")}
    <h4>Badge sources</h4>
    ${_renderChannelCheckboxes(BADGE_CHANNELS, _debugSettings.badgeChannels, "badgeChannels")}
    <h4>Perception overlays (selected character only)</h4>
    ${_renderChannelCheckboxes(PERCEPTION_OVERLAY_CHANNELS, _debugSettings.perceptionOverlays, "perceptionOverlays")}
    <h4>Vision (simulation setting)</h4>
    <div id="visionSettingsBox" style="font-size:12px">Loading…</div>
  `;
  loadVisionSettingsBox();

  document.getElementById("dbgShowThoughtBubbles").addEventListener("change", (e) => {
    _debugSettings.showThoughtBubbles = e.target.checked;
    _saveDebugSettings();
  });
  document.getElementById("dbgShowBadges").addEventListener("change", (e) => {
    _debugSettings.showBadges = e.target.checked;
    _saveDebugSettings();
  });
  document.getElementById("dbgShowDebugEventBubbles").addEventListener("change", (e) => {
    _debugSettings.showDebugEventBubbles = e.target.checked;
    _saveDebugSettings();
  });
  body.querySelectorAll("input[data-group]").forEach(input => {
    input.addEventListener("change", (e) => {
      const group = e.target.dataset.group;
      const channel = e.target.dataset.channel;
      _debugSettings[group][channel] = e.target.checked;
      _saveDebugSettings();
    });
  });
}

// Vision settings (systems/vision.py), kept on the server: metres at which a face can still be told, per level.
const VISION_FIELDS = [
  ["normal_m", "Normal — face recognised up to (m)"],
  ["exceptional_m", "Exceptional — face recognised up to (m)"],
  ["impaired_m", "Impaired (no glasses) — face recognised up to (m)"],
  ["detect_factor", "Seen at all up to (× the recognition distance)"],
  ["tile_meters", "Length of one tile (m)"],
];

async function loadVisionSettingsBox(){
  const box = document.getElementById("visionSettingsBox");
  if(!box) return;
  try{
    const resp = await fetch("/admin/vision?sim_id=default");
    if(!resp.ok) throw new Error(resp.status);
    const data = await resp.json();
    const s = data.settings || {};
    const counts = data.characters_by_level || {};
    box.innerHTML = VISION_FIELDS.map(([key, label]) => `
      <div class="modal-row" style="gap:8px;align-items:center">
        <label style="flex:1">${label}</label>
        <input type="number" step="0.5" min="0" data-vision-key="${key}" value="${s[key]}" style="width:80px" />
      </div>`).join("") + `
      <div style="opacity:.65;margin:4px 0">Blind characters see nothing (none are generated; it is a state for accidents and illness). Characters now:
        ${Object.entries(counts).map(([k, n]) => `${k} ${n}`).join(" · ")}</div>
      <button id="visionSaveBtn">Save vision settings</button> <span id="visionSaveMsg" style="margin-left:8px"></span>`;
    document.getElementById("visionSaveBtn").addEventListener("click", saveVisionSettingsBox);
  } catch(e){
    box.textContent = "Could not load the vision settings.";
  }
}

async function saveVisionSettingsBox(){
  const msg = document.getElementById("visionSaveMsg");
  const body = {};
  document.querySelectorAll("#visionSettingsBox input[data-vision-key]").forEach(i => { body[i.dataset.visionKey] = Number(i.value); });
  try{
    const resp = await fetch("/admin/vision?sim_id=default", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await resp.json();
    msg.textContent = resp.ok ? "Saved." : (data.error || "Not saved.");
    msg.style.color = resp.ok ? "#7c7" : "#f77";
    if(resp.ok && selectedCharacterId) fetchPerceptionRanges(selectedCharacterId);
  } catch(e){
    msg.textContent = "Not saved.";
    msg.style.color = "#f77";
  }
}

function openDebugSettingsModal(){
  renderDebugSettingsModal();
  openModal("modal-debug-settings");
}

// Off-grid physical travel: hidden while riding in/on a car or bus
// (walking to/from the garage or bus stop stays visible) -- see
// systems/travel.py and systems/transit.py. travel_hidden only covers
// that brief ride, though -- it's cleared back to false the moment the
// character arrives at their off-grid destination, well before c.off_grid
// itself clears (that stays true for the whole stay, e.g. a multi-hour
// hospital visit), so check both. Factored out of updateCharacters()'s
// "ALREADY EXISTS" branch so the two mesh-CREATION sites below can apply
// the same check immediately -- previously they defaulted to
// THREE.js's visible=true and only got corrected the next time that
// character happened to appear in a dirty WS delta, which could be a
// long time (or never) for a stationary off-grid character, leaving a
// stale fully-visible mesh for anyone who connected while they were
// already away.
function _isCharacterHidden(c){
  return !!(c.travel_hidden || c.off_grid || _inClosedHouse(c));
}

function createFallbackCharacter(c){

  const mesh = new THREE.Mesh(

    new THREE.CapsuleGeometry(
      0.35,
      1
    ),

    new THREE.MeshStandardMaterial({
      color: 0x00ffff
    })
  );

  mesh.position.set(
    c.x - 10,
    1,
    c.y - 7
  );
  mesh.userData = {

    type: "character",

    id: c.id,

    name: c.name,

    fallback: true
  };

  mesh.visible = !_isCharacterHidden(c);
  mesh.userData.ignoreRaycast = _isCharacterHidden(c);

  selectable.push(mesh);
  scene.add(mesh);

  return mesh;
}

async function updateCharacters(state){

  const active = new Set();

  for(const [id, c]
    of Object.entries(
      state.characters || {}
    )
  ){

    active.add(id);

    // =========================
    // ALREADY EXISTS
    // =========================

    if(sims[id]){

      // Store latest server state so IK can read it every frame
      if (characterAnimations[id]) {
        const prev = characterAnimations[id].state;
        characterAnimations[id].state = c;

        // Re-equip clothing if what's worn changed (diffed by template id
        // per slot, not deep-equal, so per-item substate like quantity
        // doesn't trigger a needless re-attach).
        const wornTemplateIds = (worn) => Object.fromEntries(
          Object.entries(worn || {}).map(([slot, item]) => [slot, item?.template_id || null])
        );
        const prevWorn = JSON.stringify(wornTemplateIds(prev?.worn));
        const nextWorn = JSON.stringify(wornTemplateIds(c.worn));
        if (prevWorn !== nextWorn) {
          equipAllClothing(id, sims[id], sims[id], c.worn || {}, definitions);
        }

        updateStackAttachment(id, sims[id], c.held_stack, definitions?.item_templates || {});
        updateHeldItemAttachment(id, sims[id], c.inventory, definitions?.item_templates || {});
      }

      // Sync position from server unless the IK system has already taken
      // over fine-alignment (isAnchored flag set by updateIK once close).
      if (!characterAnimations[id]?.isAnchored) {
        const newX = c.x - 10;
        const newZ = c.y - 7;
        // Compared against the last known SERVER position (not the rendered,
        // gliding mesh position) to work out which way they are heading.
        const animRec = characterAnimations[id];
        const lastBase = animRec?.lastBasePos;
        const dx = lastBase ? newX - lastBase.x : 0;
        const dz = lastBase ? newZ - lastBase.z : 0;
        // Face the direction of actual movement -- updateIK()'s existing
        // facing logic only fires while there's a specific interaction
        // target to look at (activity.target_id); plain point-to-point
        // walking (to the bus stop, home, wandering, ...) never rotated
        // the model at all otherwise. updateIK() still takes priority once a
        // real target exists -- it runs every frame and overwrites
        // rotation.y unconditionally when viewTargetId is set.
        if (animRec && (Math.abs(dx) > 0.01 || Math.abs(dz) > 0.01)) {
          animRec.targetYaw = Math.atan2(dx, dz);
          if (Math.hypot(dx, dz) > GLIDE_SNAP_DISTANCE) sims[id].rotation.y = animRec.targetYaw;
        }
        if (animRec) animRec.lastBasePos = { x: newX, z: newZ };

        _setGlideTarget(id, sims[id], newX, newZ);
      }

      // See _isCharacterHidden()'s own comment (above createFallbackCharacter)
      // for why both travel_hidden and off_grid are checked here.
      const isHidden = _isCharacterHidden(c);
      sims[id].visible = !isHidden;
      // Being invisible didn't stop the raycaster from hitting the mesh --
      // THREE.js raycasting ignores .visible entirely, it's a render-only
      // flag -- so a hidden character stayed clickable/selectable. Reuses
      // the same userData.ignoreRaycast flag the click handler already
      // filters on (see the mailbox dblclick / character selection code).
      sims[id].userData.ignoreRaycast = isHidden;

            // =========================
      // ANIMATION STATE
      // =========================

      const animState =
        c.animation_state || "idle";

      const animData =
        characterAnimations[id];

      if(animData){
        // ── Reaction interrupt ──
        // Check for a new reaction pushed by the server this tick.
        // We compare against lastReactionTick so we only fire it once.
        const reaction = c.animation_reaction;
        if (reaction && reaction.tick != null) {
          if (animData.lastReactionTick == null ||
              reaction.tick > animData.lastReactionTick) {
            animData.lastReactionTick = reaction.tick;
            playReaction(animData, reaction.type);
          }
        }

        // ── Activity / locomotion layer ──
        playLayeredAnim(animData, animState);
      }

      continue;
    }

    // =========================
    // CURRENTLY LOADING
    // =========================

    if(loadingCharacters[id]){
      continue;
    }

    loadingCharacters[id] = true;

    // =========================
    // TEMPLATE
    // =========================

    const character =
      resolveCharacter(
        definitions,
        c
      );
    // =========================
    // FALLBACK
    // =========================

    const charModelPath = resolveModel(character?.model);

    if(!charModelPath){

      sims[id] =
        createFallbackCharacter(c);

      delete loadingCharacters[id];

      continue;
    }

try {

const loaded =
  await loadModelCached(
    charModelPath
  );

  const model =
  loaded.scene;

  model.animations =
  loaded.animations;

  // Without this, Three.js frustum-culls a SkinnedMesh using its
  // bind-pose (T-pose) bounding sphere, so a moving character can skip
  // GPU bone-matrix uploads for a frame and render a stale pose
  // overlapping the current one — visible as the model appearing to
  // render "twice". Same fix already used in meshbank.js/animbank.js.
  model.traverse(o => {
    if (!o.isMesh) return;
    o.frustumCulled = false;
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    mats.forEach(m => {
      if (!m) return;
      m.side       = THREE.DoubleSide;
      m.depthWrite = true;
    });
  });
  // skeleton.pose() rebuilds every bone from its inverse bind matrix -- for a ROOT bone (no bone parent) that sets its
  // LOCAL transform to its bind WORLD transform, ignoring the non-bone node above it ("Armature", rotated +90 deg about
  // X, sometimes scaled 0.01 on these Mixamo GLBs). The hips came out tilted 90 deg, 1/100 size, and 1.1 m FORWARD
  // instead of 1.1 m up; the two corrections below then fixed the tilt and the size but never the position. Any moment
  // no clip drove the hips (a state with no clip, between one-shot variants -- three.js restores a binding's original
  // state when no action uses it) the whole body dropped by its hip height: "they all fall through the floor"
  // (live 2026-11-26: Anthony's feet at -1.13, head at 0.72). The GLB's own rest transform for the root bone is right
  // by definition (its inverse bind matrices were authored against it), so put it back.
  const _rootRest = [];
  model.traverse(o => {
    if (!o.isBone || o.parent?.isBone) return;
    _rootRest.push([o, o.position.clone(), o.quaternion.clone(), o.scale.clone()]);
  });
  model.traverse(o => {
    if (o.isSkinnedMesh && o.skeleton) o.skeleton.pose();
  });
  for (const [bone, pos, quat, scl] of _rootRest) {
    bone.position.copy(pos);
    bone.quaternion.copy(quat);
    bone.scale.copy(scl);
    bone.userData._authoredRest = true;     // the corrections below are for a root bone pose() left wrong
    bone.updateMatrixWorld(true);
  }

  // Some exported rigs (seen on Mixamo-derived character GLBs) bake a
  // cm-to-meters scale correction onto BOTH the top-level object node and
  // the skeleton's own root bone, instead of just once — the two 0.01
  // factors compound to 0.0001 on the skeleton while the mesh geometry
  // only inherits the single 0.01, so skinning renders the character at
  // ~1% of its intended size. Same fix as meshbank.js/animbank.js: detect
  // the mismatch and correct the skeleton root's own scale to match the
  // mesh's world scale again.
  model.traverse(o => {
    if (!o.isSkinnedMesh || !o.skeleton || !o.skeleton.bones.length) return;

    const rootBone = o.skeleton.bones.find(b => !b.parent?.isBone);
    if (!rootBone || rootBone.userData._authoredRest) return;

    const meshScale = new THREE.Vector3();
    o.getWorldScale(meshScale);

    const boneScale = new THREE.Vector3();
    rootBone.getWorldScale(boneScale);

    if (boneScale.x === 0) return;

    const correction = meshScale.x / boneScale.x;
    if (Math.abs(correction - 1) > 0.01) {
      rootBone.scale.multiplyScalar(correction);
      rootBone.updateMatrixWorld(true);
    }
  });

  // Some exported rigs also bake an erroneous rotation (seen: 90° about X)
  // onto the shared parent of the mesh and skeleton root, tipping/
  // contorting skinned characters instead of standing them upright. The
  // mesh's own geometry has no compensating rotation to cancel this back
  // out, so the fix is to zero out the skeleton root's WORLD rotation
  // entirely (not match it to the mesh's, which carries the same tilt).
  model.traverse(o => {
    if (!o.isSkinnedMesh || !o.skeleton || !o.skeleton.bones.length) return;

    const rootBone = o.skeleton.bones.find(b => !b.parent?.isBone);
    if (!rootBone || !rootBone.parent || rootBone.userData._authoredRest) return;

    const worldQuat = new THREE.Quaternion();
    rootBone.getWorldQuaternion(worldQuat);

    const angleDeg = 2 * Math.acos(Math.min(1, Math.abs(worldQuat.w))) * 180 / Math.PI;
    if (angleDeg > 5) {
      const parentWorldQuat = new THREE.Quaternion();
      rootBone.parent.getWorldQuaternion(parentWorldQuat);
      rootBone.quaternion.copy(parentWorldQuat.clone().invert());
      rootBone.updateMatrixWorld(true);
    }
  });

  // The meshbank's snap_to_ground for characters: feet on the floor in the rest pose, measured once (an animated pose
  // would bob them). Only when it's actually off -- these GLBs have their origin at the feet already.
  {
    const cAsset = resolveMeshAsset(character?.model);
    const cp = cAsset?.placement || {};
    if (cp.snap_to_ground || cp.pivot === "bottom_center") {
      model.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(model, true);
      if (!box.isEmpty() && Math.abs(box.min.y) > 0.02 && Math.abs(box.min.y) < 3) {
        applyMeshbankPlacement(model, null).position.y = -box.min.y;
      }
    }
  }

    // =========================
    // ANIMATION SETUP
    // =========================

    let mixer = null;

    const actions = {};

    if(model.animations?.length){

      mixer = new THREE.AnimationMixer(model);

      // Build lower + upper filtered variants of every clip,
      // plus keep the full clip under its original name.
      for(const clip of model.animations){
        const name = clip.name.toLowerCase();

        // Full-body action (fallback)
        actions[name] = mixer.clipAction(clip);

        // Lower-body filtered clip
        const lowerClip = makeLayerClip(clip, "lower");
        if(lowerClip.tracks.length){
          actions[name + "_lower"] = mixer.clipAction(lowerClip);
        }

        // Upper-body filtered clip
        const upperClip = makeLayerClip(clip, "upper");
        if(upperClip.tracks.length){
          actions[name + "_upper"] = mixer.clipAction(upperClip);
        }
      }
    }



  model.position.set(
    c.x - 10,
    0,
    c.y - 7
  );

  model.userData = {

    type: "character",

    id: c.id,

    name: c.name
  };
  model.userData.baseModel = baseModelKey(character?.model);   // which fitted clothing mesh it wears


  model.visible = !_isCharacterHidden(c);
  model.userData.ignoreRaycast = _isCharacterHidden(c);

  model.traverse((o)=>{

    if(o.isMesh){

      o.castShadow = true;
      o.receiveShadow = true;
    }
  });

  // Clicking the thin/gappy skinned-mesh geometry directly (limbs, gaps
  // between them, etc.) is an unreliable click target, especially at the
  // isometric zoom levels this game plays at — add a simple invisible
  // cylinder covering the character's full silhouette so any click within
  // roughly their outline selects them, not just a click that happens to
  // land exactly on a rendered triangle.
  const selectionHitbox = new THREE.Mesh(
    new THREE.CylinderGeometry(0.4, 0.4, 1.8, 8),
    new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false })
  );
  selectionHitbox.name = "_selectionHitbox";
  selectionHitbox.position.y = 0.9;
  selectionHitbox.castShadow = false;
  selectionHitbox.receiveShadow = false;
  model.add(selectionHitbox);

  selectable.push(model);

  scene.add(model);

  sims[id] = model;
 // =========================
// BONE SCANNING
// =========================

  const bones = {};
  model.traverse(node => {
    if (node.isBone || node.isObject3D) {
      bones[node.name.toLowerCase()] = node;
    }
  });

 // =========================
// EQUIPMENT
// =========================

characterAttachments[id] = {};

await equipAllClothing(
    id,
    model,
    model,
    c.worn || {},
    definitions
);

await updateStackAttachment(id, model, c.held_stack, definitions?.item_templates || {});
await updateHeldItemAttachment(id, model, c.inventory, definitions?.item_templates || {});

  const animData = {
    mixer,
    actions,
    // Per-character override for locomotion states (idle/walk/run/
    // crouch_idle/crouch_walk), authored as animbank templates and
    // resolved to concrete clip names here — see resolveLocomotionMap().
    locomotionMap: resolveLocomotionMap(character?.model),
    // Per-character-TEMPLATE override (finer-grained than locomotionMap
    // above, which is shared by every character using the same body
    // model) — see resolveCharacterOverrideMap().
    characterMap: resolveCharacterOverrideMap(c?.template),
    // Two-layer tracking — current clip names (with _lower / _upper suffix)
    lowerCurrent:     null,
    upperCurrent:     null,
    // Stem tracking — the ANIM_LAYERS stem name (without suffix)
    lowerStem:        null,
    upperStem:        null,
    // Variant re-roll — last chosen stem per layer (to avoid repeating)
    lowerVariantLast: null,
    upperVariantLast: null,
    // Reaction layer — upper-body interrupt clip
    reactionCurrent:  null,
    lastReactionTick: null,
    // Legacy single-layer fallback
    current:          null,
    bones,
    state: c,
  };

  setupVariantReroll(animData);

  characterAnimations[id] = animData;
}

catch(err){

  console.error(
    "Failed to load character:",
    character.model,
    err
  );

  sims[id] =
    createFallbackCharacter(c);
}

delete loadingCharacters[id];
  }

  // =========================
  // CLEANUP REMOVED CHARACTERS
  // =========================

  for(const id in sims){

    if(active.has(id)) continue;

    _dropCharacterMesh(id);
  }
}

// Remove a character's mesh and everything hung on it (bubbles, badges, overlays).
function _dropCharacterMesh(id){
  if(!sims[id]) return;
    const mesh = sims[id];

    // The speech bubble hangs in the scene, not on the mesh: it outlives a rebuilt model (updateSpeechBubbles drops it when the
    // character is gone).
    // The debug overlays are children of the mesh: without this their DOM elements would be left behind.
    if(thoughtBubbles[id]){
      mesh.remove(thoughtBubbles[id].cssObject);
      clearTimeout(_thoughtHideTimers[id]);
      delete _thoughtHideTimers[id];
      delete _lastThoughtContent[id];
      delete thoughtBubbles[id];
    }
    if(badges[id]){
      mesh.remove(badges[id].cssObject);
      delete badges[id];
    }
    if(debugEventBubbles[id]){
      mesh.remove(debugEventBubbles[id].cssObject);
      delete debugEventBubbles[id];
    }

    scene.remove(mesh);

    removeSelectable(mesh);
    delete characterAnimations[id];
    delete sims[id];
}
// =========================================================
// NODE SCANNING HELPERS
// =========================================================

function scanPropNode(pn, node) {
  const ln = node.name.toLowerCase();
  if (ln.startsWith("anchor_"))  pn.anchors.set(ln, node);
  if (ln.startsWith("target_"))  pn.targets.set(ln, node);
  // Hand IK reach points: ik_hand_r, ik_hand_l, ik_finger_r, ik_finger_l
  if (ln.startsWith("ik_"))      pn.ikHands.set(ln, node);
}

// =========================================================
// TWO-BONE IK SOLVER
// =========================================================
// Rotates `upper` (shoulder/upperArm) and `lower` (forearm) bones
// so that `tip` (hand/wrist) reaches `targetWS` (world Vector3).
// `poleWS` hints which direction the elbow bends.
// `weight` [0..1] blends between the animation pose and the IK result.
//
// Prop GLB convention for hand targets:
//   ik_hand_r  — right hand reach point
//   ik_hand_l  — left hand reach point
//   ik_finger_r / ik_finger_l — fingertip for buttons (finger IK only)
//
// Mixamo arm chain bone names (lowercase):
//   upper: mixamorigrightarm / mixamorigleftarm
//   lower: mixamorigrightforearm / mixamorigleftforearm
//   tip:   mixamiorigrighthand / mixamoriglefthand
// =========================================================

// Right-arm default pole direction (elbow bends outward + slightly down)
const _POLE_RIGHT = new THREE.Vector3( 1, -0.5, 0).normalize();
const _POLE_LEFT  = new THREE.Vector3(-1, -0.5, 0).normalize();

// Pre-allocated scratch vectors / quaternions (no GC in hot path)
const _ikRoot = new THREE.Vector3();
const _ikMid  = new THREE.Vector3();
const _ikTip  = new THREE.Vector3();
const _ikTgt  = new THREE.Vector3();
const _ikDir  = new THREE.Vector3();
const _ikElbow = new THREE.Vector3();
const _ikQa   = new THREE.Quaternion();
const _ikQb   = new THREE.Quaternion();
const _ikQpar = new THREE.Quaternion();

function solveTwoBoneIK(upper, lower, tip, targetWS, poleWS, weight) {
  if (weight < 0.001) return;

  upper.getWorldPosition(_ikRoot);
  lower.getWorldPosition(_ikMid);
  tip.getWorldPosition(_ikTip);

  const lenU = _ikRoot.distanceTo(_ikMid);
  const lenL = _ikMid.distanceTo(_ikTip);
  const maxR = (lenU + lenL) * 0.9999;

  // Direction root → target, clamped to chain length
  _ikDir.subVectors(targetWS, _ikRoot);
  const dist = Math.min(_ikDir.length(), maxR);
  if (dist < 0.0001) return;
  _ikDir.normalize();
  _ikTgt.copy(_ikRoot).addScaledVector(_ikDir, dist);

  // Law of cosines → shoulder bend angle
  const u = lenU, l = lenL, d = dist;
  const cosA = THREE.MathUtils.clamp((u*u + d*d - l*l) / (2*u*d), -1, 1);
  const angA  = Math.acos(cosA);

  // Build orthonormal frame in the IK plane
  const xAxis = _ikDir;                                               // root → target
  const pole  = poleWS || new THREE.Vector3(0, -1, 0);
  const zAxis = new THREE.Vector3().crossVectors(xAxis, pole).normalize();
  if (zAxis.lengthSq() < 0.0001) zAxis.set(0, 0, 1);
  const yAxis = new THREE.Vector3().crossVectors(zAxis, xAxis);       // elbow-bend axis

  // Desired upper-arm direction: rotate xAxis by -angA around zAxis
  const ca = Math.cos(-angA), sa = Math.sin(-angA);
  const desiredUpper = new THREE.Vector3(
    xAxis.x * ca + yAxis.x * sa,
    xAxis.y * ca + yAxis.y * sa,
    xAxis.z * ca + yAxis.z * sa,
  ).normalize();

  // ── Rotate upper bone ──
  const currUpper = new THREE.Vector3().subVectors(_ikMid, _ikRoot).normalize();
  if (currUpper.dot(desiredUpper) < 0.9999) {
    _ikQa.setFromUnitVectors(currUpper, desiredUpper);
    _applyWorldDeltaQ(upper, _ikQa, weight);
    upper.updateWorldMatrix(false, true);
  }

  // Re-read positions after upper moved
  lower.getWorldPosition(_ikMid);
  tip.getWorldPosition(_ikTip);

  // ── Rotate lower bone ──
  const currLower = new THREE.Vector3().subVectors(_ikTip, _ikMid).normalize();
  const wantLower = new THREE.Vector3().subVectors(_ikTgt, _ikMid).normalize();
  if (currLower.dot(wantLower) < 0.9999) {
    _ikQa.setFromUnitVectors(currLower, wantLower);
    _applyWorldDeltaQ(lower, _ikQa, weight);
    lower.updateWorldMatrix(false, true);
  }
}

/**
 * Apply a world-space rotation delta on top of a bone's current local rotation.
 * Converts worldDeltaQ into the bone's local space via the parent world quaternion,
 * then slerp-blends by `weight` before applying (so weight=1 is full IK).
 */
function _applyWorldDeltaQ(bone, worldDeltaQ, weight) {
  if (bone.parent) {
    bone.parent.getWorldQuaternion(_ikQpar);
  } else {
    _ikQpar.identity();
  }
  // localDelta = inv(parentWorldQ) * worldDeltaQ * parentWorldQ
  _ikQb.copy(_ikQpar).invert()
       .premultiply(worldDeltaQ)  // = worldDeltaQ * _ikQpar^-1  ... hmm
  // Correct formula: localDelta = inv(parent) * worldDelta * parent
  _ikQb.copy(_ikQpar).invert();
  _ikQb.multiply(worldDeltaQ).multiply(_ikQpar);

  // Blend identity → localDelta by weight
  _ikQa.identity().slerp(_ikQb, weight);
  bone.quaternion.premultiply(_ikQa);
  bone.updateMatrix();
}


// Confirmed live bug (player report: characters spinning a full 360°
// every few seconds while walking toward an interaction target):
// THREE.MathUtils.lerp() interpolates its two numbers literally, with no
// awareness that an angle wraps -- lerping from a facing near +π toward
// a target angle near -π (the same real direction, just expressed on
// the other side of the wrap) sweeps the LONG way around through 0
// instead of the short way across the seam, visibly spinning the model
// through nearly a full circle before it "catches up." Reused by every
// rotation.y lerp below (body facing + head-look yaw) since both feed a
// raw atan2() angle straight into a lerp the same way.
function lerpAngle(from, to, t) {
  const twoPi = Math.PI * 2;
  let diff = ((to - from) % twoPi + twoPi + Math.PI) % twoPi - Math.PI;
  return from + diff * t;
}

// =========================================================
// IK + PROCEDURAL INTERACTIONS  (called every frame)
// =========================================================

function updateIK(id) {
  const data = characterAnimations[id];
  const model = sims[id];
  if (!data || !model || !data.state) return;

  const c = data.state;

  // ---- Anchor snap & target facing ------------------------------------
  // When seated (seat_prop_id set), the SEAT drives position snapping
  // while the activity target prop drives the facing direction.
  // Without a seat, both come from the activity target as before.
  const actTargetId  = c.activity?.target_id;
  const seatPropId   = c.seat_prop_id;
  const viewTargetId = c.view_target_id ?? actTargetId;

  // ── Position: walk normally until close to anchor, then fine-align ──
  // ANCHOR_SNAP_DIST: how close (world units ≈ tiles) the character must
  // be before IK lerp takes over from the server grid position.
  const ANCHOR_SNAP_DIST = 1.2;

  const anchorSourceId = seatPropId ?? actTargetId;
  if (anchorSourceId) {
    const pn = propNodes[anchorSourceId];
    if (pn) {
      const interaction = seatPropId ? "sit" : c.activity?.interaction;
      const anchorKey   = `anchor_${interaction}`;
      const anchorNode  = pn.anchors.get(anchorKey) || pn.anchors.values().next().value;
      if (anchorNode) {
        anchorNode.getWorldPosition(_ikA);
        const distToAnchor = model.position.distanceTo(_ikA);

        if (distToAnchor < ANCHOR_SNAP_DIST) {
          // Close enough — IK takes over position; lerp into exact spot
          data.isAnchored = true;
          model.position.lerp(_ikA, 0.15);
        } else {
          // Still walking — release IK lock so server pos syncs normally
          data.isAnchored = false;
        }
      } else {
        data.isAnchored = false;
      }
    } else {
      data.isAnchored = false;
    }
  } else {
    // No anchor target — always track server position
    data.isAnchored = false;
  }

  // ── Facing: always toward the view target (desk/computer/etc.) ──────
  if (viewTargetId) {
    const pn = propNodes[viewTargetId];
    if (pn) {
      const interaction = c.activity?.interaction;
      const targetKey   = `target_${interaction}`;
      const targetNode  = pn.targets.get(targetKey) || pn.targets.values().next().value;
      if (targetNode) {
        targetNode.getWorldPosition(_ikB);
      } else if (pn.root) {
        // No target_ node on this prop — face its world origin
        pn.root.getWorldPosition(_ikB);
      } else {
        _ikB.set(-1e9, 0, -1e9); // sentinel — skip rotation
      }
      const dx = _ikB.x - model.position.x;
      const dz = _ikB.z - model.position.z;
      if (Math.abs(dx) > 0.01 || Math.abs(dz) > 0.01) {
        model.rotation.y = lerpAngle(
          model.rotation.y, Math.atan2(dx, dz), 0.10
        );
      }
    }
  }

  // ── Facing a person: who they're talking with (the user, 2026-12-04: "I turn to speak with X" -- and the model
  // never turned; facing only ever followed a PROP target). The speaker turns to whoever their bubble is addressed to,
  // the listener to whoever is talking to them, and they keep facing each other between bubbles for a while. Face to
  // face only (not on the phone), not while walking or seated, and only when they're near each other.
  {
    const now = performance.now();
    let personId = null;
    const sp = c.current_speech;
    if (sp && sp.target && sims[sp.target] && (sp.medium || "in_person") === "in_person") personId = sp.target;
    if (!personId && actTargetId && sims[actTargetId] && !propNodes[actTargetId]) personId = actTargetId;
    if (!personId) {
      for (const oid in characterAnimations) {
        const os = characterAnimations[oid]?.state?.current_speech;
        if (oid !== id && os && os.target === id && sims[oid] && (os.medium || "in_person") === "in_person") { personId = oid; break; }
      }
    }
    if (personId) { data.talkPartnerId = personId; data.talkPartnerUntil = now + 10000; }
    else if (data.talkPartnerId && now < (data.talkPartnerUntil || 0)) personId = data.talkPartnerId;
    const other = personId ? sims[personId] : null;
    if (other && !seatPropId && c.activity?.phase !== "walking") {
      const dx = other.position.x - model.position.x;
      const dz = other.position.z - model.position.z;
      const d = Math.hypot(dx, dz);
      if (d > 0.05 && d < 8) {
        model.rotation.y = lerpAngle(model.rotation.y, Math.atan2(dx, dz), 0.12);
      }
    }

    // ── Turning toward a sound or someone speaking (backend systems/attention.py::attend sets c.attend_to for
    // someone idle or in a conversation): the body turns when they're free to, the head when seated.
    const at = c.attend_to;
    const atKey = at ? `${at.x},${at.y},${at.until_tick}` : null;
    if (atKey && atKey !== data.attendKey) { data.attendKey = atKey; data.attendPt = { x: at.x, y: at.y }; data.attendUntil = now + 6000; }
    data.attending = !!(data.attendPt && now < (data.attendUntil || 0) && !other);
    if (data.attending && !seatPropId && c.activity?.phase !== "walking") {
      const dx = (data.attendPt.x - 10) - model.position.x;
      const dz = (data.attendPt.y - 7) - model.position.z;
      if (Math.hypot(dx, dz) > 0.3) model.rotation.y = lerpAngle(model.rotation.y, Math.atan2(dx, dz), 0.08);
    }
  }

  // ---- Head look IK ---------------------------------------------------
  // Rotate the head/neck bone to glance toward look_target (2D grid coord).
  // We apply a clamped Y-rotation in the bone's local space so it blends
  // naturally with whatever animation is playing.
  const headBone = data.bones?.head || data.bones?.neck;
  const lookTarget = c.look_target || (data.attending ? data.attendPt : null);   // seated: the head turns to a sound

  if (headBone) {
    let desiredYaw = 0; // neutral

    if (lookTarget) {
      // look_target is a 2D grid position {x, y}
      const tx = (lookTarget.x ?? 0) - 10;
      const tz = (lookTarget.y ?? 0) - 7;
      const yawToTarget = Math.atan2(tx - model.position.x, tz - model.position.z);
      // Relative to character body yaw, clamped to ±75°
      desiredYaw = THREE.MathUtils.clamp(
        yawToTarget - model.rotation.y,
        -Math.PI * 0.42,
        Math.PI * 0.42
      );
    }

    headBone.rotation.y = lerpAngle(
      headBone.rotation.y,
      desiredYaw,
      lookTarget ? 0.08 : 0.04   // snap faster when looking, drift back slower
    );
  }

  // ---- Hand IK ----------------------------------------------------------
  // When a character is in the "using" phase and the prop has ik_hand_r /
  // ik_hand_l nodes, pull the arm chain toward that point procedurally.
  // The IK weight blends in when the using phase begins and out when it ends.
  // -----------------------------------------------------------------------
  const phase = c.activity?.phase;
  const inUse = (phase === "using");

  // Smooth weight in/out (lerp toward 1 when active, 0 otherwise)
  data.handIkWeight = THREE.MathUtils.lerp(
    data.handIkWeight ?? 0,
    inUse ? 1 : 0,
    0.08                           // ~12 frames to fully blend
  );
  const ikW = data.handIkWeight;

  if (ikW > 0.01 && actTargetId) {
    const pn = propNodes[actTargetId];
    if (pn) {
      const bones = data.bones;

      // ── Right hand ──
      const ikHandR = pn.ikHands.get("ik_hand_r") || pn.ikHands.get("ik_finger_r");
      if (ikHandR) {
        const shoulder = bones["mixamorigrightarm"];
        const forearm  = bones["mixamorigrightforearm"];
        const hand     = bones["mixamiorigrighthand"] || bones["mixamorigrighthand"];
        if (shoulder && forearm && hand) {
          const targetWS = new THREE.Vector3();
          ikHandR.getWorldPosition(targetWS);
          solveTwoBoneIK(shoulder, forearm, hand, targetWS, _POLE_RIGHT, ikW);
        }
      }

      // ── Left hand ──
      const ikHandL = pn.ikHands.get("ik_hand_l") || pn.ikHands.get("ik_finger_l");
      if (ikHandL) {
        const shoulder = bones["mixamorigleftarm"];
        const forearm  = bones["mixamorigleftforearm"];
        const hand     = bones["mixamoriglefthand"];
        if (shoulder && forearm && hand) {
          const targetWS = new THREE.Vector3();
          ikHandL.getWorldPosition(targetWS);
          solveTwoBoneIK(shoulder, forearm, hand, targetWS, _POLE_LEFT, ikW);
        }
      }
    }
  }
}

// On a phone or tablet there is no Ctrl: a tap picks a sim, holding a finger still for HOLD_MS picks the thing on that spot. Nothing is
// picked while dragging or pinching the view (the user, 2026-12-29).
const HOLD_MS = 450, HOLD_SLOP_PX = 10;
let _touch = null;                                 // { id, x, y, timer, done }
let _touches = 0;

function _touchCancel(){
  if(!_touch) return;
  clearTimeout(_touch.timer);
  if(_touch.done) _ghostCharacters(false);
  _touch = null;
}

renderer.domElement.style.webkitTouchCallout = "none";
renderer.domElement.style.userSelect = renderer.domElement.style.webkitUserSelect = "none";
renderer.domElement.addEventListener("contextmenu", (e) => { if(e.pointerType === "touch" || _touches) e.preventDefault(); });

renderer.domElement.addEventListener("pointerdown", (e) => {
  if(e.pointerType !== "touch"){ _pickAt(e.clientX, e.clientY, e.ctrlKey); return; }
  _touches = e.isPrimary ? 1 : _touches + 1;
  _touchCancel();
  if(_touches > 1) return;
  const t = _touch = { id: e.pointerId, x: e.clientX, y: e.clientY, done: false };
  t.timer = setTimeout(() => {
    if(_touch !== t) return;
    t.done = true;
    _ghostCharacters(true);                        // as while Ctrl is down: what is under them shows
    navigator.vibrate?.(20);
    _pickAt(t.x, t.y, true);
  }, HOLD_MS);
});
window.addEventListener("pointermove", (e) => {
  if(_touch && !_touch.done && e.pointerId === _touch.id && Math.hypot(e.clientX - _touch.x, e.clientY - _touch.y) > HOLD_SLOP_PX) _touchCancel();
});
for(const kind of ["pointerup", "pointercancel"]) window.addEventListener(kind, (e) => {
  if(e.pointerType !== "touch") return;
  _touches = Math.max(0, _touches - 1);
  const t = _touch;
  if(t && e.pointerId === t.id){
    _touchCancel();
    if(kind === "pointerup" && !t.done) _pickAt(t.x, t.y, false);
  }
});

function _pickAt(clientX, clientY, things){

    // The inspector stays open until its X is clicked (the user, 2026-12-28): a click on nothing changes nothing, a click
    // on another sim (or Ctrl-click on a thing) shows that one instead.
    mouse.x =
      (clientX /
      window.innerWidth) * 2 - 1;

    mouse.y =
      -(clientY /
      window.innerHeight) * 2 + 1;

    raycaster.setFromCamera(
      mouse,
      camera
    );

    let hits =
      raycaster
        .intersectObjects(
          selectable,
          true
        )
        .filter(
          h =>
            !h.object.userData
            ?.ignoreRaycast
        );

    // Per the user's ask (2026-12-11): a plain click selects only characters -- props, items and tiles are ignored;
    // with Ctrl held it never selects a character, but the prop / item on that spot, or else the tile (the
    // characters are see-through while Ctrl is down). Things hidden inside a closed house can't be picked.
    {
      const typed = [];
      for(const h of hits){
        let o = h.object;
        while(o && !o.userData?.type) o = o.parent;
        if(!o || o.userData?.ignoreRaycast || !_shownInScene(o)) continue;
        typed.push({ object: o, point: h.point });
      }
      if(things){
        const rest = typed.filter(x => x.object.userData.type !== "character");
        const chosen = rest.find(x => ["prop", "placed_item", "world_object"].includes(x.object.userData.type))
          || rest.find(x => x.object.userData.type === "tile");
        hits = chosen ? [chosen] : [];
      } else {
        hits = typed.filter(x => x.object.userData.type === "character").slice(0, 1);
      }
    }

    if(!hits.length) return;

    let obj = hits[0].object;

    while(
      obj &&
      !obj.userData?.type
    ){
      obj = obj.parent;
    }

    if(!obj) return;

    // The raycast .filter() above only checks the actual leaf mesh that
    // was hit, not the ancestor this loop just walked up to -- a hidden
    // character's top-level model carries ignoreRaycast (see where
    // sims[id].visible is set), but a ray can still land on one of its
    // child meshes first, which doesn't have that flag itself. Check
    // here too, now that obj is the resolved top-level character.
    if(obj.userData?.ignoreRaycast) return;

    const d = obj.userData;

    const inspector = document.getElementById("viewerInspector");
    inspector.classList.toggle("expanded", d.type === "character");

    if(d.type === "character" && d.id){
      // A new character selection -- clear any cached radii from a
      // previous selection so the perception overlay doesn't briefly
      // show stale numbers before the fresh fetch resolves.
      if(selectedCharacterId !== d.id) _perceptionRanges = null;
      selectedCharacterId = d.id;
      _somethingSelected = true;
      _applyInspectorVisibility();
      _setNonStatusTabsVisible(true);
      renderCharacterInspector(d.id);
      showCharacterLLMLog(d.id);
      _syncOutlinerHighlight();
    } else {
      // Selecting a prop/tile while a character was selected must also
      // clear selectedCharacterId -- otherwise the perception rings stay
      // anchored to the stale previous character while the inspector
      // shows unrelated prop info. Also wipe every character-specific
      // tab (Body/Relations/Mind/Memory/Life/Plans) -- a prop has none
      // of that, and leaving the previous character's data sitting there
      // was the exact "still sort of selected" bug reported live.
      selectedCharacterId = null;
      _syncOutlinerHighlight();
      _clearInspector();
      _somethingSelected = true;
      _applyInspectorVisibility();
      _setNonStatusTabsVisible(false);

      // Confirmed live bug (real player report: "props that do not
      // resolve to anything in inspector"): a prop's userData only ever
      // carried {type, id, template} (see updateProps() -- no "name"
      // field is ever set on it), so this always rendered as a bare
      // "prop" heading + a raw uuid with nothing useful underneath.
      // Resolve the real template (prop_templates/item_templates
      // depending on type) for a proper name/category, same lookup
      // resolveProp()/resolveItem() already use elsewhere in this file.
      let resolvedName = d.name;
      let resolvedCategory = null;
      if(!resolvedName && d.template && definitions){
        const templatePool =
          d.type === "placed_item" ? definitions.item_templates
          : definitions.prop_templates;
        const tpl = templatePool?.[d.template];
        if(tpl){
          resolvedName = tpl.name || d.template;
          resolvedCategory = tpl.category || null;
        }
      }

      const selectedNameEl = document.getElementById("viewerSelectedName");
      if(selectedNameEl) selectedNameEl.textContent = resolvedName || d.template || d.type || "(unknown)";

      document
        .getElementById(
          "viewerSelection"
        ).innerHTML = `
          <b>${d.type}</b><br>
          ${d.tileType ? `Type: ${d.tileType}<br>` : ""}
          ${resolvedCategory ? `Category: ${resolvedCategory}<br>` : ""}
          <span style="opacity:.6; font-size: 11px;">${d.id || ""}</span>
          ${d.type === "placed_item" ? _doorLockHtml(d.id) + _itemPileHtml(d.id) : ""}
        `;
    }
}

// Re-centers the orbit camera on a world (x,y) point at a fixed default
// framing -- same angle every time (the initial-load offset, camera.position
// .set(20,20,20) looking at (0,0,0)), not whatever pan the user left the
// camera at. Note camera.zoom, not position distance, controls apparent
// size for an OrthographicCamera -- position distance from target is
// basically invisible in orthographic projection, so "closer" has to come
// from raising zoom (matches the zoom tiers OrbitControls' scroll wheel
// already drives -- see the `camera.zoom > 1.8 ? 3 : ...` mapping in
// _updateViewport()). controls.update() dispatches its own "change" event,
// which the existing debounced listener in connectWS() picks up to resync
// the viewport with the server -- no separate network call needed here.
const _DEFAULT_CAMERA_OFFSET = new THREE.Vector3(20, 20, 20);
// Confirmed live bug (real player report: "takes forever before I get
// to see the characters"): zoom 3 maps to main.py::_view_radius()'s
// SMALLEST tier (12 tiles) -- jumping to a selection at this zoom means
// even a slightly-stale target (the outliner's x/y is polled every 5s,
// see fetchOutliner()) or a character still mid-walk can land just
// outside the server's filtered viewport, and nothing else proactively
// re-jumps from there (the soft camera-follow added alongside this only
// tracks someone once their position is ALREADY being received -- a
// catch-22 if the first jump missed). A wider starting radius gives a
// lot more slack to still land inside the loaded window on the first try.
const _DEFAULT_CAMERA_ZOOM = 1;

function focusCameraOn(x, y){
  // World (x,y) -> scene (x,z) uses the same (-10,-7) map-centering offset
  // every mesh placement in this file applies (tile/prop/character
  // .position.set(x - 10, 0, y - 7)) -- without it the camera centers on
  // raw world coordinates instead of where the character's mesh actually
  // sits on screen.
  controls.target.set(x - 10, 0, y - 7);
  camera.position.copy(controls.target).add(_DEFAULT_CAMERA_OFFSET);
  camera.zoom = _DEFAULT_CAMERA_ZOOM;
  camera.updateProjectionMatrix();
  controls.update();
}

// Comprehensive current-state dump for a selected character, pulled from
// _worldState.characters[id] -- the raw per-tick character dict the server
// sends (get_view()/​_build_delta() forward it unfiltered), not just the
// sparse activity/mood fields userData carries from load time. Re-invoked
// on every subsequent state/delta apply while this character stays
// selected (see the updateSelectionInspector() hook in _applyState), so
// the panel tracks the character live rather than freezing at click time.
// Mirrors backend/systems/schema_defaults.py's COGNITION_CORE_TRAITS and
// this session's description-flavor mapping (Balanced->balanced,
// Logical->positive, Self-Aware->negative -- see the cognition/trait
// learning plan). Kept in sync manually; there are only 3 entries.
const COGNITION_CORE_IDS = {
  cognition_logical:   "logical",
  cognition_balanced:  "balanced",
  cognition_selfaware: "self_aware",
};
const COGNITION_FLAVOR = { logical: "positive", balanced: "balanced", self_aware: "negative" };

function _cognitionInfo(traits){
  for(const t of traits || []){
    if(COGNITION_CORE_IDS[t]) return { key: COGNITION_CORE_IDS[t], id: t };
  }
  return { key: "balanced", id: null };
}

function _templateDescription(tmpl, flavorKey){
  if(!tmpl) return null;
  return (tmpl.descriptions && tmpl.descriptions[flavorKey]) || tmpl.description || null;
}

// Vertical health-bar-style meters for the Inspector's Status tab, one per
// systems/body.py need + c.stress.
//
// Confirmed live bug (player report: "I got a full bladder bar at 7%"):
// an earlier version of this kept the bar's HEIGHT on an inverted
// "satisfaction" score (tall bar = doing fine) while changing only the
// TOOLTIP text to show the raw "% full" number -- so a nearly-empty
// bladder (7% full, great) rendered as a TALL bar, directly contradicting
// its own tooltip. Bar height now always equals the RAW body.py value
// directly, with zero inversion, for every meter -- what you see is
// exactly what the tooltip says, full stop. `badWhenHigh` only controls
// which direction triggers the critical (pulsing) highlight, since some
// needs are bad when full (bladder/hunger/fatigue/stress) and others are
// bad when empty (hydration/energy/hygiene).
const _NEED_METERS = [
  { key: "hydration", label: "Thirst",  color: "#3aa0ff", badWhenHigh: false, display: v => `${Math.round(v)}% hydrated` },
  { key: "bladder",   label: "Bladder", color: "#e6c200", badWhenHigh: true,  display: v => `${Math.round(v)}% full` },
  { key: "hunger",    label: "Hunger",  color: "#e64545", badWhenHigh: true,  display: v => `${Math.round(v)}% hungry` },
  { key: "energy",    label: "Energy",  color: "#3ecf5e", badWhenHigh: false, display: v => `${Math.round(v)}% energized` },
  { key: "fatigue",   label: "Fatigue", color: "#9b5de5", badWhenHigh: true,  display: v => `${Math.round(v)}% fatigued` },
  // Confirmed live bug (player report: "stress is at 65% on hover yet
  // the bar looks all empty"): #1a1a1a (near-black) is virtually
  // invisible against this panel's own dark background/track regardless
  // of fill height -- not a height/percentage bug at all, just a fill
  // color nobody could actually see. Orange reads clearly here and
  // isn't already used by another meter.
  { key: "_stress",   label: "Stress",  color: "#ff8c42", badWhenHigh: true,  display: v => `${Math.round(v)}% stressed` },
  { key: "hygiene",   label: "Hygiene", color: "#d9c79e", badWhenHigh: false, display: v => `${Math.round(v)}% clean` },
];

// Horizontal progress bar for the Inspector's current activity/action --
// "Doing: use_toilet" gave no sense of how far along it was. Two sources
// of progress, since they mean different things: a normal activity's
// elapsed/duration (phase "using" only -- still walking there has no
// progress yet), or a "wait" activity's elapsed-since-started against
// systems/waiting.py's 30-min give-up ceiling (that activity's own
// "duration" field is a no-op placeholder now -- see activities.py's
// dedicated wait branch -- so it means nothing here).
const WAIT_GIVE_UP_TICKS = 1800; // mirrors backend/systems/waiting.py::MAX_TOTAL_WAIT_TICKS

function _activityProgressPct(c){
  const act = c.activity;
  if(!act) return null;
  const tick = _worldState.tick || 0;

  if(act.type === "wait"){
    const started = act.state?.waiting_for?.started_at_tick;
    if(started == null) return null;
    return { pct: Math.max(0, Math.min(100, ((tick - started) / WAIT_GIVE_UP_TICKS) * 100)), urgency: true };
  }

  if(act.phase === "using" && act.duration && act.phase_started_tick != null){
    return { pct: Math.max(0, Math.min(100, ((tick - act.phase_started_tick) / act.duration) * 100)), urgency: false };
  }

  return null;
}

function _renderActivityProgress(c){
  const result = _activityProgressPct(c);
  if(result == null) return "";
  const { pct, urgency } = result;
  // A normal activity finishing up is neutral-to-good -- stays a calm
  // blue throughout. A "wait" closing in on the 30-min give-up ceiling is
  // the opposite (rising impatience), so THAT one ramps green->yellow->red
  // the same way needMeterCritical signals a need going bad.
  const color = urgency
    ? (pct > 80 ? "#e64545" : pct > 50 ? "#e6c200" : "#3ecf5e")
    : "#3aa0ff";
  return `
    <div class="activityBarTrack" title="${Math.round(pct)}%">
      <div class="activityBarFill" style="width:${pct}%; background:${color};"></div>
    </div>`;
}

function _renderNeedsMeters(body, stress){
  const bars = _NEED_METERS.map(({ key, label, color, badWhenHigh, display }) => {
    const raw = key === "_stress" ? stress : body?.[key];
    if (raw == null) return "";
    const pct = Math.max(0, Math.min(100, raw));
    const critical = badWhenHigh ? pct > 80 : pct < 20;
    return `
      <div class="needMeter" title="${label}: ${display(pct)}">
        <div class="needMeterTrack">
          <div class="needMeterFill${critical ? " needMeterCritical" : ""}"
               style="height:${pct}%; background:${color};"></div>
        </div>
        <div class="needMeterLabel">${label[0]}</div>
      </div>`;
  }).filter(Boolean);

  return bars.length ? `<div class="needMeters">${bars.join("")}</div>` : "";
}

// Confirmed live bug (player report: deselecting left a character "sort
// of selected" -- the Status tab correctly went blank, but Body/
// Relations/Mind/Memory/Life/Plans kept showing that character's last-
// rendered content forever, since only viewerSelection's innerHTML and
// the name header were ever reset on deselect, and even the name header
// was missed at some of the three deselection call sites). One shared
// helper, called from all of them, resets EVERY tab panel + the header
// back to a genuine "nothing selected" state.
// Per the user's explicit ask: a non-character selection (prop/tile/
// building/...) has nothing for Body/Relations/Mind/Memory/Life/Plans/
// Work/Habits to show, so only the Status tab button stays visible --
// forced active/visible too, since its own content is what actually
// carries the prop/tile info (see the raycast click handler's "else"
// branch below). A character selection restores every tab button.
function _setNonStatusTabsVisible(visible){
  document.querySelectorAll(".viewerTabBtn").forEach(btn => {
    if(btn.dataset.tab !== "status") btn.classList.toggle("hidden", !visible);
  });
  if(!visible){
    document.querySelectorAll(".viewerTabBtn").forEach(b => b.classList.toggle("active", b.dataset.tab === "status"));
    for(const panelId of Object.values(VIEWER_TAB_PANELS)){
      document.getElementById(panelId)?.classList.toggle("hidden", panelId !== "viewerSelection");
    }
  }
}

document.getElementById("inspectorCloseBtn")?.addEventListener("click", () => {
  selectedCharacterId = null;
  _syncOutlinerHighlight();
  _clearInspector();
});

function _clearInspector(){
  // Tell the server to stop force-tracking whoever was selected (see
  // renderCharacterInspector()'s matching notify -- this is the one
  // deselect path that never routes back through it).
  if(_lastNotifiedSelectionId !== null){
    _lastNotifiedSelectionId = null;
    if(_wsRef && _wsRef.readyState === WebSocket.OPEN){
      _wsRef.send(JSON.stringify({ type: "select", character_id: null }));
    }
  }
  const nameEl = document.getElementById("viewerSelectedName");
  if(nameEl) nameEl.textContent = "";
  const empty = _empty("Nothing selected.");
  const panelIds = [
    "viewerSelection", "viewerRelationshipsTab", "viewerMindTab", "viewerWorriesTab", "viewerOffgridTab",
    "viewerMemoryTab", "viewerConversationsTab", "viewerLifeTab", "viewerPlansTab", "viewerWorkTab",
    "viewerHabitsTab", "viewerSkillsTab", "viewerMovementTab", "viewerArgumentsTab", "viewerStandingTab", "viewerBeliefsTab", "viewerTopicsTab", "viewerPoliticsTab",
  ];
  for(const id of panelIds){
    const el = document.getElementById(id);
    if(el) el.innerHTML = empty;
  }
  const bodyAppearance = document.getElementById("bodyTabAppearance");
  const bodySummary = document.getElementById("bodyTabSummary");
  const bodyRows = document.getElementById("bodyTabRows");
  const bodyDisease = document.getElementById("bodyTabDiseases");
  if(bodyAppearance) bodyAppearance.innerHTML = "";
  if(bodySummary) bodySummary.innerHTML = empty;
  if(bodyRows) bodyRows.innerHTML = "";
  if(bodyDisease) bodyDisease.innerHTML = "";
  for(const part of _BODY_PART_NAMES){
    const shape = document.getElementById(`bodypart-${part}`);
    if(shape) shape.setAttribute("fill", _SEVERITY_COLORS[null]);
  }
  // Per the user's explicit ask: hide the whole panel, not just its
  // content, whenever nothing is selected.
  _somethingSelected = false;
  _applyInspectorVisibility();
}

// An activity's plan and what happened, in order (backend/systems/activity_trace.py): the steps with the clock time each was
// reached, then the timeline with any reason (what interrupted it, what it kept going for).
function _appendActivityTrace(body, steps, timeline){
  const add = (title, lines) => {
    if(!lines.length) return;
    const head = document.createElement("div");
    head.className = "eventModalRowSummary";
    head.textContent = title;
    body.appendChild(head);
    for(const [k, v, done] of lines){
      const row = document.createElement("div");
      row.className = "eventModalRow";
      row.innerHTML = `<div class="eventModalRowMeta"></div><div></div>`;
      row.children[0].textContent = k;
      row.children[1].textContent = v;
      if(done === false) row.children[1].style.opacity = ".55";
      body.appendChild(row);
    }
  };
  add("Steps", (steps || []).map(s => [s.done_clock || "—", `${s.done_tick != null ? "✓" : "…"} ${s.label}`, s.done_tick != null]));
  add("Timeline", (timeline || []).map(t => {
    const extra = [t.target && `at ${_charName(t.target)}`, t.planned_minutes && `planned ${t.planned_minutes} min`, t.reason].filter(Boolean).join(" — ");
    return [t.clock || "", `${t.step}${extra ? ": " + extra : ""}`];
  }));
}

// Everything the activity carries, in the shared intention modal. A wait with
// no condition, or an interact with no target, is called out explicitly.
function openActivityModal(charId){
  const c = _worldState.characters?.[charId];
  const act = c?.activity;
  const titleEl = document.getElementById("intentionModalTitle");
  const body = document.getElementById("intentionModalBody");
  if(!c || !act || !body) return;
  if(titleEl) titleEl.textContent = `${c.name}: ${(act.type || "activity").replace(/_/g, " ")}`;
  body.innerHTML = "";
  const tick = _worldState.tick || 0;
  const prop = act.target_id ? _findProp(act.target_id) : null;
  const targetChar = act.target_id ? _worldState.characters?.[act.target_id] : null;
  const fields = [
    ["Type", act.type],
    ["Interaction", act.interaction],
    ["Phase", act.phase],
    ["Target", act.target_id
      ? `${prop?.template?.replace(/_/g, " ") || targetChar?.name || _charName(act.target_id) || "unknown"}` : null],
    ["Anchor", act.anchor_name],
    ["Eating", act.state?.food_name],
    ["Started", act.phase_started_tick != null ? _dateTimeAt(act.phase_started_tick) : null],
    ["Ends", act.duration != null && act.phase_started_tick != null ? _dateTimeAt(act.phase_started_tick + act.duration) : null],
    ["Waiting for", act.state?.waiting_for ? (() => { const wf = act.state.waiting_for;
      const who = typeof wf.ref === "string" && /^(char_|npc_)/.test(wf.ref) ? _charName(wf.ref) : null;
      return who ? `${who}${wf.kind ? ` (${wf.kind})` : ""}` : JSON.stringify(wf); })() : null],
    ["Moving", c.is_moving ? "yes" : "no"],
  ];
  const problems = [];
  if(act.type === "wait" && !act.state?.waiting_for) problems.push("A wait with no condition -- nothing is being waited for.");
  if(act.type === "interact" && !act.target_id) problems.push("An interact with no target.");
  for(const p of problems){
    const row = document.createElement("div");
    row.className = "eventModalRowSummary";
    row.style.color = "#f66";
    row.textContent = "⚠ " + p;
    body.appendChild(row);
  }
  for(const [k, v] of fields){
    if(v == null || v === "") continue;
    const row = document.createElement("div");
    row.className = "eventModalRow";
    row.innerHTML = `<div class="eventModalRowMeta"></div><div></div>`;
    row.children[0].textContent = k;
    row.children[1].textContent = String(v);
    body.appendChild(row);
  }
  _appendActivityTrace(body, act.steps, act.timeline);
  openModal("modal-intention");
}

document.addEventListener("click", (e) => {
  const link = e.target.closest?.(".activityDetailsLink");
  if(!link) return;
  e.preventDefault();
  if(selectedCharacterId) openActivityModal(selectedCharacterId);
});

function renderCharacterInspector(id){
  const el = document.getElementById("viewerSelection");
  if(!el) return;

  // Confirmed live bug (player report: a followed character's position/
  // Inspector state going stale -- "in totally different positions" --
  // until a manual page refresh): deltas only ever cover what's inside the
  // camera's own tracked viewport (main.py::_build_delta), so whoever is
  // selected here just silently stops updating the moment they walk off
  // whatever area the camera happened to be centered on -- nothing ever
  // marked it stale, it just froze. Tell the server which character is
  // selected so it force-includes them in every delta regardless of
  // camera position, same as if they were always in view.
  if(id !== _lastNotifiedSelectionId){
    _lastNotifiedSelectionId = id;
    if(_wsRef && _wsRef.readyState === WebSocket.OPEN){
      _wsRef.send(JSON.stringify({ type: "select", character_id: id || null }));
    }
  }
  const nameEl = document.getElementById("viewerSelectedName");
  const c = _worldState.characters?.[id];
  if(!c){
    if(nameEl) nameEl.textContent = id;
    el.innerHTML = `(out of view)`;
    return;
  }

  // Per the user's explicit ask: the selected entity's name now lives
  // in its own header above the tabs (#viewerSelectedName), not buried
  // inside the Status tab's own content below them.
  if(nameEl) nameEl.textContent = c.name || c.id;

  const rows = [];

  if(c.alive === false){
    rows.push(`<span style="color:#f66">DEAD</span>`);
  }

  if(c.age != null) rows.push(`Age: ${c.age}${c.age_group ? ` (${c.age_group.replace(/_/g, " ")})` : ""}`);
  if(c.posture) rows.push(`Posture: ${c.posture}`);
  // Per the user's explicit ask: make it clear a character is still on
  // their way to an activity (the "walking" phase, before they've
  // actually reached whatever prop/anchor it needs) rather than reading
  // as if they're already doing it -- "Doing: drink" while still
  // walking across the map read as if they'd already started.
  // Per the user's explicit ask ("I can't see what she examines"):
  // c.activity.target_id has always been there (set by action_router.py::
  // _scaffold() whenever an activity has a real target) -- this just
  // never rendered it. Tries a prop first (the common case for examine/
  // interact/search/...), falls back to a character (speak/socialize/
  // ring_doorbell/...), falls back to the raw id if neither resolves.
  const activityLabel = c.activity?.type
    ? (() => {
        const verb = c.activity.phase === "walking" ? "Heading to" : "Doing";
        // A generic "interact" is only meaningful with the interaction it
        // carries (use_toilet, open_fridge, ...) -- show that, not the shell.
        const kind = c.activity.type === "interact" && c.activity.interaction
          ? c.activity.interaction : c.activity.type;
        const food = c.activity.state?.food_name;     // what is being eaten (backend/systems/eating.py)
        const label = kind.replace(/_/g, " ") + (food ? ` — ${food}` : "");
        const targetId = c.activity.target_id;
        const link = `<a href="#" class="activityDetailsLink" style="opacity:.7;margin-left:6px">details</a>`;
        if (!targetId) {
          const flag = (c.activity.type === "wait" && !c.activity.state?.waiting_for)
            || c.activity.type === "interact"
            ? ` <span style="color:#f66">⚠ no target</span>` : "";
          return `${verb}: ${label}${flag}${link}`;
        }
        const prop = _findProp(targetId);
        const targetChar = _worldState.characters?.[targetId];
        const targetName = prop?.template?.replace(/_/g, " ") || targetChar?.name || _charName(targetId);
        return `${verb}: ${label} (${targetName})${link}`;
      })()
    : (() => {
        // Per the user's explicit ask: a quick, one-shot action (examine,
        // or anything else with a target that never scaffolds a real
        // c["activity"]) had nowhere to show its target once the animation
        // itself was the only thing left -- action_router.py::route_action
        // now stamps c.last_action_target for exactly this, expiring after
        // 2 sim-minutes so a stale one never reads as current.
        const lat = c.last_action_target;
        const tick = _worldState.tick;
        if(lat && tick != null && tick <= lat.expires_at_tick){
          const label = lat.action_type.replace(/_/g, " ");
          return `State: ${c.animation_state || "idle"} — ${label} (${lat.target_name || _charName(lat.target_id)})`;
        }
        return `State: ${c.animation_state || "idle"}`;
      })();
  rows.push(activityLabel);
  // On the phone / computer: what they're doing on it (backend/systems/screen_activity.py)
  {
    const scr = c.screen;
    if(scr && c.activity && c.activity.type === scr.activity){
      const icon = scr.device === "phone" ? "📱" : "💻";
      rows.push(`<span style="color:#9cf">${icon} ${_escapeHTML(scr.app || "")}: ${_escapeHTML(scr.what || "")}</span>`);
      if(scr.in_their_words) rows.push(`<span style="opacity:.7">&nbsp;&nbsp;"${_escapeHTML(scr.in_their_words)}"</span>`);
    }
    const earlier = (c.screen_log || []).slice(0, -1).slice(-3).reverse();
    if(earlier.length) rows.push(`<span style="opacity:.65">&nbsp;&nbsp;Earlier on screen: ${earlier.map(e => _escapeHTML(e.what)).join(" · ")}</span>`);
  }

  // The generic "wait" activity (systems/interactions.py's queueing path,
  // systems/waiting.py's patience/give-up timer) carried no detail of its
  // own here -- "Doing: wait" told you nothing about what for. Surface
  // the same waiting_for the backend already tracks.
  if(c.activity?.type === "wait"){
    const wf = c.activity.state?.waiting_for;
    if(wf){
      let target = wf.ref || "something";
      if(wf.kind === "prop" && typeof wf.ref === "string"){
        const propId = wf.ref.split(":")[0];
        const prop = _findProp(propId);
        if(prop?.template) target = prop.template.replace(/_/g, " ");
      } else if(typeof wf.ref === "string" && /^(char_|npc_)/.test(wf.ref)){
        target = _charName(wf.ref) || target;             // a person: their name, not the id
      }
      const bangs = wf.bang_count || 0;
      const mood = bangs >= 3 ? " — furious" : bangs >= 1 ? " — getting impatient" : "";
      rows.push(`<span style="opacity:.85">Waiting for: ${target}${mood}</span>`);
    }
  }

  const activityProgress = _renderActivityProgress(c);
  if(activityProgress) rows.push(activityProgress);

  // Wake-up date/time-of-day, while actually asleep -- systems/
  // activities.py only tracks this as a raw tick count (phase_started_tick
  // + duration), reported live as not useful on its own. Projects it
  // through the last-fetched real calendar (see _lastCalendar/
  // _projectCalendarForward above) instead of showing bare ticks.
  if(c.activity?.type === "sleep" && c.activity.phase === "using" && _lastCalendar && _lastCalendarWorldTick != null){
    const wakeTick = (c.activity.phase_started_tick || 0) + (c.activity.duration || 0);
    const proj = _projectCalendarForward(_lastCalendar, wakeTick - _lastCalendarWorldTick);
    const formatted = _formatProjectedTime(proj);
    if(formatted) rows.push(`<span style="opacity:.75">Wakes up: ${formatted}</span>`);
  }

  // one state of mind (backend/systems/states.py): what adds up to it is in the Persona tab
  rows.push(`State of mind: <b>${_escapeHTML(String(c.mood?.name || "Neutral"))}</b>` +
            (c.mood?.why ? ` <span style="opacity:.75">(${_escapeHTML(String(c.mood.why))})</span>` : ""));
  // every meter, 0-100 (backend/systems/meters.py); what moves them is in the Persona tab
  const meters = Object.entries(c.meter_levels || {});
  if(meters.length){
    const good = new Set(["joy", "romance", "focus"]);
    rows.push(`<div style="display:grid;grid-template-columns:auto 1fr auto;gap:1px 6px;align-items:center;font-size:11px">` + meters.map(([m, v]) =>
      `<span>${_escapeHTML(m[0].toUpperCase() + m.slice(1).replace(/_/g, "-"))}</span>`
      + `<span style="height:5px;background:#444;border-radius:3px"><span style="display:block;height:5px;border-radius:3px;width:${Math.max(0, Math.min(100, Number(v) || 0))}%;background:${good.has(m) ? "#6c6" : "#da4"}"></span></span>`
      + `<span>${_escapeHTML(String(v))}</span>`).join("") + `</div>`);
  }
  // Agreements: what they agreed to, what others agreed to do for them, rules agreed on (backend/systems/agreements.py)
  if((c.agreements || []).length){
    const nameOf = id => (_charName(id) || "").split(" ")[0];      // names for people out of view too
    const mark = {pending: "○", kept: "✓", done: "✓", missed: "✗"};
    const color = {pending: "#ccc", kept: "#8d8", done: "#8d8", missed: "#f88"};
    const lines = c.agreements.slice(0, 8).map(a => {
      const who = a.kind === "rule" ? `${a.mutual ? "both, " : ""}with ${(a.with || []).map(nameOf).join(", ")}`
                : a.mine ? `you, with ${(a.with || []).map(nameOf).join(", ")}` : `${nameOf(a.responsible)}`;
      const when = a.cadence === "daily" ? " · daily" : a.cadence === "weekly" ? " · weekly" : "";
      const st = a.kind === "rule" ? "rule" : (a.status || "pending");
      const matters = a.importance ? ` · matters ${a.importance}/5${a.asked_by ? " to " + nameOf(a.asked_by) : ""}` : "";
      return `<span style="color:${color[st] || "#9cf"}">${mark[st] || "•"} ${_escapeHTML(a.obligation)}</span> <span style="opacity:.6">(${_escapeHTML(who)}${when}${a.kept ? ` · kept ${a.kept}×` : ""}${a.missed ? ` · missed ${a.missed}×` : ""}${_escapeHTML(matters)})</span>`;
    });
    rows.push(`Agreements:<br>&nbsp;&nbsp;${lines.join("<br>&nbsp;&nbsp;")}`);
  }
  // Paused and picked up again (backend systems/pause_log.py; the user, 2026-12-15: "start logging that when it happens")
  if((c.pause_log || []).length){
    const col = {paused: "#fd8", resumed: "#8d8", dropped: "#f88"};
    const lines = c.pause_log.slice(-5).reverse().map(p =>
      `<span style="opacity:.6">${_escapeHTML(_dateTimeAt(p.tick) || "")}</span> <span style="color:${col[p.event] || "#ccc"}">${_escapeHTML(p.event)}</span> `
      + `${_escapeHTML(String(p.what).replace(/_/g, " "))}${p.why ? ` <span style="opacity:.6">(${_escapeHTML(p.why)})</span>` : ""}`);
    rows.push(`Paused / resumed:<br>&nbsp;&nbsp;${lines.join("<br>&nbsp;&nbsp;")}`);
  }
  // Decisions on hold and how they ended (backend/systems/pending_decisions.py; the user, 2026-12-15: "pause and resume
  // decisions ... those should be displayed in inspector somewhere")
  if((c.pending_decisions || []).length){
    const col = {waiting: "#fd8", done: "#8d8", dropped: "#f88", lapsed: "#999"};
    const word = {waiting: "on hold", done: "went ahead", dropped: "let it go", lapsed: "lapsed"};
    const lines = c.pending_decisions.slice(-6).reverse().map(d =>
      `<span style="opacity:.6">${_escapeHTML(_dateTimeAt(d.tick) || "")}</span> ${_escapeHTML(d.label)} `
      + `<span style="color:${col[d.status] || "#ccc"}">${_escapeHTML(word[d.status] || d.status)}</span>`
      + `${d.status === "waiting" ? ` <span style="opacity:.6">(wants ${_escapeHTML(String(d.with_name || "someone").split(" ")[0])}'s opinion)</span>` : ""}`);
    rows.push(`Decisions:<br>&nbsp;&nbsp;${lines.join("<br>&nbsp;&nbsp;")}`);
  }
  // Requests: asked to do something, and what they chose -- comply, refuse, an excuse, or a yes they didn't mean
  // (backend/systems/requests.py; the user, 2026-12-15: "the choice he made should be stated somewhere, especially if he
  // chooses to lie")
  if((c.requests_log || []).length){
    const first = n => String(n || "someone").split(" ")[0];
    const word = {comply: ["said yes", "#8d8"], false_comply: ["said yes — a lie, won't do it", "#f88"],
                  refuse: ["refused", "#fb8"], excuse: ["made an excuse", "#fd8"]};
    const lines = c.requests_log.slice(-6).reverse().map(r => {
      const [w, col] = word[r.choice] || [r.choice, "#ccc"];
      const who = r.dir === "out" ? `asked ${first(r.to_name)}` : `${first(r.by_name)} asked`;
      const tail = r.outcome ? ` · ${r.outcome}` : "";
      return `<span style="opacity:.6">${_escapeHTML(_dateTimeAt(r.tick) || "")}</span> ${_escapeHTML(who)}: `
        + `${_escapeHTML(r.what)} — <span style="color:${col}">${_escapeHTML(r.dir === "out" ? "they " + w : w)}</span>${_escapeHTML(tail)}`;
    });
    rows.push(`Requests:<br>&nbsp;&nbsp;${lines.join("<br>&nbsp;&nbsp;")}`);
  }
  if(c.off_grid){
    const backIn = _offgridBackIn(c, _worldState.tick);
    const det = c.off_grid_detail;
    const clocks = det?.started_clock ? ` — since ${_escapeHTML(det.started_clock)}${det.returns_clock ? `, due back ${_escapeHTML(det.returns_clock)}` : ""}` : "";
    rows.push(`<span style="color:#fc6">Off-grid: ${(c.off_grid_reason || "?").replace(/_/g, " ")}${clocks} (back ${backIn})</span>`);
    if(det && (det.why || det.where)) rows.push(`<span style="color:#fc6;opacity:.85">&nbsp;&nbsp;${_escapeHTML(det.where || "")}${det.why ? ` — after ${_escapeHTML(det.why)}` : ""}</span>`);
  } else if(c.travel_state){
    // Human-readable gloss per systems/travel.py + systems/transit.py's
    // state machine.
    const TRAVEL_STATE_LABELS = {
      to_garage:            "walking to the garage",
      to_bus_stop:          "walking to the bus stop",
      driving_out:          "driving out",
      waiting_for_bus:      "waiting for the bus",
      on_bus_departing:     "riding the bus",
      driving_back:         "driving back",
      awaiting_bus_arrival: "waiting at the bus stop",
      on_bus_returning:     "riding the bus home",
      walking_home:         "walking home",
    };
    const label = TRAVEL_STATE_LABELS[c.travel_state] || c.travel_state;
    // Per the user's ask: while waiting for a bus/driving out, nothing
    // said what the trip was actually FOR -- backend/systems/travel.py
    // stashes the real reason in c._pending_offgrid from the moment the
    // trip starts until it actually goes off-grid (spanning every one
    // of these intermediate travel_state values), so it's already
    // available here, just never displayed.
    const pendingReason = c._pending_offgrid?.reason;
    const destination = pendingReason
      ? ` — heading to ${pendingReason.replace(/_/g, " ")}`
      : "";
    rows.push(`<span style="color:#6cf">Traveling: ${label}${destination}</span>`);
  }

  // c.body is the real, live 0-100 needs simulation (systems/body.py) --
  // c.health is a dead legacy dict that schema_defaults only ever
  // defaults to 0.0 and nothing since updates, which made every one of
  // these always read as ~0% regardless of the character's actual state.
  const b = c.body || {};
  const needsMeters = _renderNeedsMeters(b, c.stress);
  if(needsMeters) rows.push(needsMeters);
  const focusRow = _renderFocusStatus(c);
  if(focusRow) rows.push(focusRow);
  if(b.sickness > 30) rows.push(`<span style="color:#fc6">Sick</span>`);

  const hs = c.health_state || {};
  if(hs.severity_index) rows.push(`Severity: ${hs.severity_index.toFixed(2)}`);
  const emergencies = Object.keys(hs.active_emergencies || {});
  if(emergencies.length) rows.push(`<span style="color:#f66">Emergency: ${emergencies.join(", ")}</span>`);

  // (their beliefs are on the Beliefs tab, their traits on the Persona tab)
  // Reputation (c.reputation -- the real, actively-read global/community/
  // notoriety dict; NOT c.status.reputation, a separate write-only field
  // law.py's arrest penalty decrements but nothing ever reads) / popularity
  // (c.popularity, an unbounded accumulate-and-decay validation score) /
  // addictions (c.addictions, only entries actually used at least once).
  const rep = c.reputation || {};
  const repBits = [];
  if(rep.global != null) repBits.push(`global ${Math.round(rep.global * 100)}%`);
  if(rep.community != null) repBits.push(`community ${Math.round(rep.community * 100)}%`);
  if(rep.notoriety) repBits.push(`notoriety ${Math.round(rep.notoriety * 100)}%`);
  if(repBits.length) rows.push(`Reputation: ${repBits.join(" · ")}`);

  if(c.popularity) rows.push(`Popularity: ${c.popularity.toFixed(1)}`);

  const addictionTemplates = definitions.addiction_templates || {};
  const addictionEntries = Object.entries(c.addictions || {}).filter(([, a]) => a?.usages > 0);
  if(addictionEntries.length){
    const lines = addictionEntries.map(([key, a]) => {
      const tmpl = addictionTemplates[key];
      const label = tmpl?.name || key;
      const threshold = tmpl?.threshold || 5;
      const craving = Math.min(1.0, a.usages / (threshold * 2));
      return `${label} <span style="opacity:.65">— ${a.usages} uses, ${Math.round(craving * 100)}% craving</span>`;
    });
    rows.push(`Addictions:<br>&nbsp;&nbsp;${lines.join("<br>&nbsp;&nbsp;")}`);
  }

  el.innerHTML = rows.join("<br>");

  renderEffectIconRow(c);
  renderBodyTab(c);
  renderRelationshipsTab(c);
  // Beliefs (src/beliefsTab.js): described the way their cognition type would put it
  const beliefFlavor = COGNITION_FLAVOR[_cognitionInfo([...(c.traits || []), ...(c.personality_traits || [])]).key];
  renderBeliefs(document.getElementById("viewerBeliefsTab"), c, {
    definitions, describe: (t) => _templateDescription(t, beliefFlavor), when: (t) => _dateTimeAt(t),
  });
  renderPolitics(document.getElementById("viewerPoliticsTab"), c, { definitions, when: (t) => _dateTimeAt(t) });
  renderTopics(document.getElementById("viewerTopicsTab"), c, {
    definitions, when: (t) => _dateTimeAt(t), name: (id) => _worldState?.characters?.[id]?.name,
  });
  renderMindTab(c);
  renderWorriesTab(c);
  renderOffgridTab(c);
  renderMemoryTab(c);
  renderConversationsTab(c);
  renderLifeTab(c);
  renderPlansTab(c);
  renderWorkTab(c);
  renderHabitsTab(c);
  renderSkillsTab(c);
  renderMovementTab(c, _worldState && _worldState.tick);
  renderArgumentsTab(c, _socialCtx());
  renderStandingTab(c, _socialCtx());
  // Persona (src/personaTab.js): fetched when shown or when another character is selected -- not re-rendered on every
  // update, so what is being typed stays
  const personaEl = document.getElementById("viewerPersonaTab");
  if(personaEl && !personaEl.classList.contains("hidden")) showPersona(personaEl, c.id);
  // Review (src/reviewTab.js): what is in their mind, why, and your verdicts -- fetched when shown, not on every update
  const reviewEl = document.getElementById("viewerReviewTab");
  if(reviewEl && !reviewEl.classList.contains("hidden")) showReview(reviewEl, c.id);
  // Social (src/agreementsTab.js): fetched when shown, on another character, and at most every 10 s while open
  const socialEl = document.getElementById("viewerSocialTab");
  if(socialEl && !socialEl.classList.contains("hidden")) showSocial(socialEl, c.id, _socialCtx());
  // Comms (src/commsTab.js): calls, texts and emails, and the phone / computer log
  const commsEl = document.getElementById("viewerCommsTab");
  if(commsEl && !commsEl.classList.contains("hidden")) showComms(commsEl, c, _socialCtx());
  const intelEl = document.getElementById("viewerIntelTab");                  // Intel (src/intelTab.js)
  if(intelEl && !intelEl.classList.contains("hidden")) showIntel(intelEl, c, _socialCtx());
  const fanEl = document.getElementById("viewerFandomTab");                   // Fandom (src/fandomTab.js)
  if(fanEl && !fanEl.classList.contains("hidden")) showFandom(fanEl, c, _socialCtx());
  const emEl = document.getElementById("viewerEmergenciesTab");               // Emergencies (src/emergenciesTab.js)
  if(emEl && !emEl.classList.contains("hidden")) showEmergencies(emEl, c, _socialCtx());
  const buyEl = document.getElementById("viewerPurchasesTab");                // Purchases (src/purchasesTab.js)
  if(buyEl && !buyEl.classList.contains("hidden")) showPurchases(buyEl, c, _socialCtx());
  const hhEl = document.getElementById("viewerHouseholdTab");                 // Household (src/householdTab.js)
  if(hhEl && !hhEl.classList.contains("hidden")) showHousehold(hhEl, c, _socialCtx());
}

// What the Arguments / Standing tabs (socialTabs.js) need from here.
function _socialCtx(){
  return {
    name: (id) => _charName(id) || "someone",
    esc: _escapeHTML,
    fmt: _formatMemoryTimestamp,
    clock: _clockAt,
    section: _section,
    empty: _empty,
    tick: () => _worldState.tick || 0,
    isCharacter: (id) => !!_worldState.characters?.[id],
    openConversation: (entry) => openConversationModal(entry),
    modal: (title, fill) => {
      const titleEl = document.getElementById("intentionModalTitle");
      const body = document.getElementById("intentionModalBody");
      if(!body) return;
      if(titleEl) titleEl.textContent = title;
      body.innerHTML = "";
      body.onclick = null;
      fill(body);
      openModal("modal-intention");
    },
  };
}

document.getElementById("viewerArgumentsTab")?.addEventListener("click", (e) => {
  const card = e.target.closest("[data-arg-id]");
  const c = _worldState.characters?.[selectedCharacterId];
  if(card && c) openArgumentModal(c, card.dataset.argId, _socialCtx());
});

document.getElementById("viewerStandingTab")?.addEventListener("click", (e) => {
  const card = e.target.closest("[data-standing-id]");
  const c = _worldState.characters?.[selectedCharacterId];
  if(card && c) openStandingModal(c, card.dataset.standingId, _socialCtx());
});

// =========================================================
// Small shared helpers for the new category tabs below.
// =========================================================

// id -> name for everyone and everything, including what the client never receives (workplace contacts, people
// out of view, props elsewhere): GET /view/names, loaded at start, every minute, and soon after an unknown id is
// asked for. Before, the inspector showed "npc_colleague_486b4acd" and prop ids (the user, 2026-12-11).
const _names = { characters: {}, props: {}, buildings: {}, loaded: 0, pending: false };
async function _loadNames(){
  if(_names.pending) return;
  _names.pending = true;
  try{
    const r = await fetch("/view/names?sim_id=default");
    if(r.ok){
      const d = await r.json();
      Object.assign(_names, { characters: d.characters || {}, props: d.props || {}, buildings: d.buildings || {}, loaded: Date.now() });
    }
  } catch(e){ /* keep the last names */ }
  _names.pending = false;
}
_loadNames();
setInterval(() => { _namesMissed.clear(); _loadNames(); }, 120000);
// An id we can't name: look again -- but only for an id not yet missed since the last load, and at most every
// 30 s. (Before: any unresolvable id, asked for every frame, reloaded the whole list every few seconds from every
// open browser, and the server slowed to a crawl -- 2026-12-13.)
const _namesMissed = new Set();
let _namesRetryAt = 0;
function _unknownName(id){
  if(!id || _namesMissed.has(id)) return;
  _namesMissed.add(id);
  const now = Date.now();
  if(now < _namesRetryAt || _names.pending) return;
  _namesRetryAt = now + 30000;
  setTimeout(_loadNames, 300);
}

function _propName(id){
  if(!id) return null;
  const p = _worldState._propsMap?.[id] || (_worldState.props || []).find(x => x.id === id);
  const n = p && (p.name || p.label || String(p.template || p.type || "").replace(/_/g, " "));
  if(n) return n;
  if(_names.props[id]) return _names.props[id];
  return null;
}

function _charName(id){
  if(!id) return null;
  const n = _worldState.characters?.[id]?.name || _names.characters[id];
  if(n) return n;
  const p = _propName(id) || _names.buildings[id];
  if(p) return p;
  _unknownName(id);
  return id;
}

// =========================================================
// LIST <-> CHART for any timestamped list in the inspector: the same entries as cards, or as a line chart of how
// many there were per hour (per day once they span more than two days), one line per group (the five biggest).
// The choice is kept per list. _timeSection(key, title, items, {tick, group, list, rerender}).
// =========================================================
const _timeViewMode = (() => { try { return JSON.parse(localStorage.getItem("inspector.timeView") || "{}"); } catch(e){ return {}; } })();
const _timeViewRerender = {};
const _TIME_COLORS = ["#58a6ff", "#3fb950", "#d29922", "#f85149", "#bc8cff", "#8b949e"];

function _timeSection(key, title, items, opts){
  _timeViewRerender[key] = opts.rerender;
  const mode = _timeViewMode[key] || "list";
  const toggle = `<span class="timeViewToggle" style="float:right;font-weight:400">
    <button data-timeview="${key}|list" class="${mode === "list" ? "on" : ""}">List</button><button data-timeview="${key}|chart" class="${mode === "chart" ? "on" : ""}">Chart</button></span>`;
  const body = mode === "chart" ? _timeChart(items, opts) : opts.list();
  return _section(`${title}${toggle}`, body);
}

function _timeChart(items, opts){
  const pts = items.map(x => ({t: opts.tick(x), g: opts.group(x) || "other"})).filter(p => p.t != null).sort((a, b) => a.t - b.t);
  if(pts.length < 2) return _empty("Not enough entries over time for a chart yet.");
  const span = pts[pts.length - 1].t - pts[0].t;
  const bucket = span > 2 * 86400 ? 86400 : 3600;
  const start = Math.floor(pts[0].t / bucket) * bucket, n = Math.floor((pts[pts.length - 1].t - start) / bucket) + 1;
  const totals = {};
  pts.forEach(p => totals[p.g] = (totals[p.g] || 0) + 1);
  let groups = Object.keys(totals).sort((a, b) => totals[b] - totals[a]);
  if(groups.length > 6){ const keep = new Set(groups.slice(0, 5)); pts.forEach(p => { if(!keep.has(p.g)) p.g = "other"; }); groups = [...groups.slice(0, 5), "other"]; }
  const series = Object.fromEntries(groups.map(g => [g, new Array(n).fill(0)]));
  pts.forEach(p => series[p.g][Math.floor((p.t - start) / bucket)]++);
  const max = Math.max(1, ...groups.flatMap(g => series[g]));
  const W = 300, H = 120, L = 24, R = 6, T = 8, B = 18;
  const x = i => L + (n === 1 ? (W - L - R) / 2 : i / (n - 1) * (W - L - R)), y = v => T + (1 - v / max) * (H - T - B);
  const lines = groups.map((g, gi) => `<polyline points="${series[g].map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")}" fill="none" stroke="${_TIME_COLORS[gi % 6]}" stroke-width="1.5"/>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;background:rgba(255,255,255,0.03)">
    <line x1="${L}" x2="${W - R}" y1="${y(0)}" y2="${y(0)}" stroke="#444"/>
    <text x="${L - 4}" y="${y(max) + 8}" fill="#aaa" font-size="9" text-anchor="end">${max}</text>
    <text x="${L - 4}" y="${y(0)}" fill="#aaa" font-size="9" text-anchor="end">0</text>${lines}
    <text x="${L}" y="${H - 4}" fill="#aaa" font-size="9">${_escapeHTML(_formatMemoryTimestamp(start) || "")}</text>
    <text x="${W - R}" y="${H - 4}" fill="#aaa" font-size="9" text-anchor="end">per ${bucket === 86400 ? "day" : "hour"}</text></svg>
    <div style="font-size:11px;margin-top:4px">${groups.map((g, gi) => `<span style="margin-right:10px;white-space:nowrap"><span style="color:${_TIME_COLORS[gi % 6]}">━</span> ${_escapeHTML(String(g).replace(/_/g, " "))} (${totals[g] ?? pts.filter(p => p.g === g).length})</span>`).join("")}</div>`;
}

document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-timeview]");
  if(!b) return;
  const [key, mode] = b.dataset.timeview.split("|");
  _timeViewMode[key] = mode;
  try { localStorage.setItem("inspector.timeView", JSON.stringify(_timeViewMode)); } catch(e){ /* storage unavailable */ }
  if(_timeViewRerender[key]) _timeViewRerender[key]();
});

function _section(title, innerHTML){
  return `<div class="viewerSection"><div class="viewerSectionTitle">${title}</div>${innerHTML}</div>`;
}

function _empty(text){
  return `<div class="viewerEmpty">${text}</div>`;
}

function _signed(n, digits = 0){
  const v = Number(n) || 0;
  const cls = v > 0 ? "viewerPos" : (v < 0 ? "viewerNeg" : "");
  const text = v.toFixed(digits);
  return cls ? `<span class="${cls}">${v > 0 ? "+" : ""}${text}</span>` : text;
}


// =========================================================
// WORRIES TAB + FOCUS GAUGE
// What a character is anxious about and how much of their attention it takes
// (backend: systems/worry_cases.py case files + focus budget, worry_relief.py
// required focus / mitigation / relief, worry_breakdown.py episodes). Everything
// here is read from the character the server already sends:
//   c.worry_cases   { id: {status, subject:{kind,ref,label}, severity, focus_cost,
//                          expires, created, refreshes, evidence[], summary,
//                          mitigated_by[], origin, closed_reason} }
//   c.focus_state   { available, load, aborts, breakdowns, breakdown_cooldown_until, ... }
//   c._breakdown    present while an episode runs {start, end, beats}
//   c._focus_abort  the last activity they gave up on
// =========================================================

// Mirrors backend/systems/worry_cases.py + worry_relief.py + worry_breakdown.py.
const FOCUS_MAX_LOAD = 80;
const FOCUS_COMFORT = 50;        // at or below: looking for relief
const FOCUS_OVERWHELMED = 25;    // below: demanding activities can't be started
const FOCUS_FLOOR = 100 - FOCUS_MAX_LOAD;

const _WORRY_KIND = {
  self:        { icon: "🧍", label: "about themselves" },
  person:      { icon: "👤", label: "about a person" },
  event:       { icon: "⚡", label: "about something that happened" },
  expectation: { icon: "☑",  label: "about something they should have done" },
  choice:      { icon: "❓", label: "waiting on an answer" },
  conflict:    { icon: "⚔",  label: "an unsettled quarrel" },
  area:        { icon: "🌫", label: "general unease" },
};

function _activeWorries(c){
  const tick = _worldState.tick || 0;
  return Object.values(c.worry_cases || {})
    .filter(w => w.status === "active" && (w.expires == null || w.expires > tick))
    .sort((a, b) => (b.focus_cost || 0) - (a.focus_cost || 0));
}

// Focus left after the active worries, computed from the cases themselves so the gauge doesn't lag behind an
// expiry the server hasn't processed yet.
function _focusAvailable(c){
  const active = _activeWorries(c);
  if(!active.length) return 100;
  const load = Math.min(FOCUS_MAX_LOAD, active.reduce((s, w) => s + (w.focus_cost || 0), 0));
  return 100 - load;
}

function _focusColor(avail){
  if(avail < FOCUS_OVERWHELMED) return "#e64545";
  if(avail <= FOCUS_COMFORT) return "#f08a3c";
  if(avail <= 75) return "#e6c200";
  return "#3ecf5e";
}

function _renderFocusGauge(avail){
  const critical = avail < FOCUS_OVERWHELMED;
  return `
    <div class="focusGauge" title="Focus ${avail}% -- worries take ${100 - avail}% of it. Below ${FOCUS_COMFORT}% they look for relief; below ${FOCUS_OVERWHELMED}% demanding tasks can't be started; at the floor (${FOCUS_FLOOR}%) they can break down.">
      <div class="focusGaugeTrack">
        <div class="focusGaugeFill${critical ? " focusCritical" : ""}" style="width:${avail}%; background:${_focusColor(avail)};"></div>
        <div class="focusMark" style="left:${FOCUS_OVERWHELMED}%"></div>
        <div class="focusMark" style="left:${FOCUS_COMFORT}%"></div>
      </div>
      <div class="focusGaugeScale">
        <span style="left:${FOCUS_OVERWHELMED}%">${FOCUS_OVERWHELMED}</span>
        <span style="left:${FOCUS_COMFORT}%">${FOCUS_COMFORT}</span>
      </div>
      <div class="focusGaugeLabel"><span>Focus ${avail}%</span><span>${100 - avail}% taken by worries</span></div>
    </div>`;
}

// The state a worried character is in, as badges: [text, "bad"|"warn"|"good"|""].
function _focusBadges(c, avail){
  const tick = _worldState.tick || 0;
  const fs = c.focus_state || {};
  const badges = [];
  if(c._breakdown){
    const left = Math.max(0, (c._breakdown.end || tick) - tick);
    badges.push([`Breaking down — until ${_dateTimeAt(tick + left)}`, "bad"]);
  } else if((fs.last_breakdown != null) && tick - fs.last_breakdown < 3 * 3600){
    badges.push([`Broke down ${_ticksAgoLabel(tick - fs.last_breakdown)}`, "warn"]);
  }
  if(avail < FOCUS_OVERWHELMED) badges.push(["Overwhelmed — can't start demanding tasks", "bad"]);
  else if(avail <= FOCUS_COMFORT) badges.push(["Struggling to concentrate", "warn"]);
  const relief = (c.active_intentions || []).find(i => i.type === "relieve_worry");
  if(relief) badges.push([`Looking for relief (${relief.mode || "?"})`, "warn"]);
  const abort = c._focus_abort;
  if(abort && tick - abort.tick < 2 * 3600){
    badges.push([`Gave up on ${String(abort.activity).replace(/_/g, " ")} ${_ticksAgoLabel(tick - abort.tick)}`, "warn"]);
  }
  if(fs.breakdown_cooldown_until && fs.breakdown_cooldown_until > tick && !c._breakdown){
    badges.push([`Can't break down again until ${_dateTimeAt(fs.breakdown_cooldown_until)}`, ""]);
  }
  return badges;
}

function _renderBadges(badges){
  return badges.map(([text, kind]) => `<span class="worryBadge ${kind}">${_escapeHTML(text)}</span>`).join("");
}

// Compact version for the Status tab: shown only when something is on their mind.
function _renderFocusStatus(c){
  const active = _activeWorries(c);
  if(!active.length && !c._breakdown) return "";
  const avail = _focusAvailable(c);
  return `<div class="viewerStatRow" style="display:block">Worries: ${active.length} — see the Worries tab</div>`
    + _renderFocusGauge(avail) + `<div>${_renderBadges(_focusBadges(c, avail))}</div>`;
}

function _renderWorryCase(w){
  const tick = _worldState.tick || 0;
  const kind = _WORRY_KIND[w.subject?.kind] || { icon: "•", label: "" };
  const label = w.subject?.label || w.subject?.ref || w.id;
  const sev = Math.max(0, Math.min(10, w.severity || 0));
  const sevColor = sev >= 7 ? "#e64545" : sev >= 4 ? "#f08a3c" : "#e6c200";
  const left = w.expires != null ? Math.max(0, w.expires - tick) : null;
  const last = (w.evidence || []).slice(-1)[0];
  const eased = (w.mitigated_by || []).slice(-1)[0];
  const bits = [];
  if(left != null) bits.push(`until ${_dateTimeAt(tick + left)}`);
  if(w.refreshes) bits.push(`kept alive ${w.refreshes}×`);
  if(w.origin) bits.push(`from ${String(w.origin).replace(/^scan:/, "").replace(/_/g, " ")}`);
  return `
    <div class="worryCase" title="${_escapeHTML(kind.label)}">
      <div class="worryHead"><span>${kind.icon} ${_escapeHTML(label)}</span><span class="worryCost">−${w.focus_cost || 0}% focus</span></div>
      <div class="worrySummary">${_escapeHTML(w.summary || "")}</div>
      <div class="worrySevTrack" title="Severity ${sev.toFixed(1)} / 10"><div class="worrySevFill" style="width:${sev * 10}%; background:${sevColor};"></div></div>
      <div class="worryMeta">severity ${sev.toFixed(1)} · ${bits.join(" · ")}</div>
      ${last && last.note && last.note !== w.summary ? `<div class="worryMeta">latest: ${_escapeHTML(String(last.note).slice(0, 110))} (${_ticksAgoLabel(tick - (last.tick || tick))})</div>` : ""}
      ${eased ? `<div class="worryMeta viewerPos">eased: ${_escapeHTML(String(eased.activity).replace(/_/g, " "))} −${eased.reduced_pct}% (${_ticksAgoLabel(tick - eased.tick)})</div>` : ""}
    </div>`;
}

// ── Off-Grid tab: one summary per stay away (systems/offgrid_summary.py) ──────────────────────────────────────────────────
let _offgridShown = [];

function renderOffgridTab(c){
  const el = document.getElementById("viewerOffgridTab");
  if(!el) return;
  const list = [...(c.offgrid_summaries || [])].sort((a, b) => (b.end_tick || 0) - (a.end_tick || 0));
  _offgridShown = list;
  const leisure = _renderLeisureSection(c);
  if(!list.length){ el.innerHTML = leisure + _section("Off-Grid (0)", _empty("No time away from the grid yet.")); return; }
  const cards = list.map((s, i) => {
    const mins = s.duration_minutes || 0;
    const dur = mins >= 120 ? `${Math.round(mins / 60)} h` : `${mins} min`;
    const n = Object.keys(s.key_events || {}).length;
    const travel = s.distance_km ? ` · ${s.distance_km} km away` : "";
    return `
    <div class="viewerCard viewerCardClickable" data-offgrid-index="${i}">
      <div style="opacity:.6">${_escapeHTML(s.start_clock || "")} → ${_escapeHTML(s.end_clock || "")} · ${dur}${travel}</div>
      <div>${_ogKindBadge(s.kind)} <b>${_escapeHTML(s.label || s.reason || "Away")}</b> <span style="opacity:.5">(${n} key event${n === 1 ? "" : "s"})</span></div>
      <div style="opacity:.75">${_escapeHTML(String(s.description || "").slice(0, 140))}</div>
      <a href="#" style="opacity:.7;font-size:.85em">details</a>
    </div>`;
  }).join("");
  el.innerHTML = leisure + _section(`Off-Grid (${list.length})`, cards);
}

// what kind of trip (systems/offgrid_roster.py): a leisure activity is told apart from a generic errand
const _OG_KINDS = {
  work: ["Work", "#4a7bd0"], school: ["School", "#4aa0d0"], leisure: ["Leisure", "#3fae6a"], watching: ["Watching", "#3fae6a"],
  errand: ["Errand", "#888"], appointment: ["Appointment", "#c08a3e"], stay: ["Stay", "#8a6fc0"],
};
function _ogKindBadge(kind){
  const k = _OG_KINDS[kind];
  if(!k) return "";
  return `<span style="font-size:.75em;padding:1px 6px;border-radius:8px;background:${k[1]};color:#fff;opacity:.9">${k[0]}</span>`;
}

// lessons, groups and teams this character belongs to, and this week's sessions (systems/leisure.py)
function _renderLeisureSection(c){
  const ms = c.leisure_activities || [];
  const plans = (c.dated_plans || []).filter(p => ["leisure_activity", "attend_event", "ask_for_ride"].includes(p.activity))
    .sort((a, b) => (a.date + a.start).localeCompare(b.date + b.start));
  if(!ms.length && !plans.length) return "";
  const day = d => { try { return new Date(d + "T12:00:00").toLocaleDateString(undefined, {weekday: "short"}); } catch(e){ return d; } };
  const rows = ms.map(m => {
    const mine = plans.filter(p => (p.leisure || {}).membership_id === m.id);
    const when = mine.map(p => `${day(p.date)} ${p.start}–${p.end}${(p.leisure || {}).kind === "event" ? " ★" : ""}`).join(", ");
    const where = [m.group_name, m.distance_km != null ? `${m.distance_km} km` : null].filter(Boolean).join(" · ");
    return `<div class="viewerCard">
      <div>${_ogKindBadge("leisure")} <b>${_escapeHTML(m.label || m.template)}</b> <span style="opacity:.55">${_escapeHTML(m.format || "")}</span></div>
      <div style="opacity:.7">${_escapeHTML(where)} · attended ${m.sessions_attended || 0}, missed ${m.sessions_missed || 0}</div>
      <div style="opacity:.85">${when ? "This week: " + _escapeHTML(when) : "<span style='opacity:.6'>Nothing this week</span>"}</div>
    </div>`;
  }).join("");
  const others = plans.filter(p => p.activity !== "leisure_activity").map(p =>
    `<div class="viewerCard"><div>${_ogKindBadge(p.activity === "attend_event" ? "watching" : "errand")} <b>${_escapeHTML(p.label || p.activity)}</b></div>
      <div style="opacity:.7">${day(p.date)} ${p.start}–${p.end}</div></div>`).join("");
  return _section(`Leisure (${ms.length})`, rows + others);
}

document.getElementById("viewerOffgridTab")?.addEventListener("click", (e) => {
  const card = e.target.closest("[data-offgrid-index]");
  if(!card) return;
  e.preventDefault();
  openOffgridModal(_offgridShown[Number(card.dataset.offgridIndex)]);
});

function openOffgridModal(s){
  const titleEl = document.getElementById("intentionModalTitle");
  const body = document.getElementById("intentionModalBody");
  if(!s || !body) return;
  if(titleEl) titleEl.textContent = `${s.label || s.reason || "Away"} — ${s.start_clock || ""} to ${s.end_clock || ""}`;
  const span = Math.max(1, (s.end_tick || 0) - (s.start_tick || 0));
  const events = Object.entries(s.key_events || {});
  const rows = events.map(([name, ev]) => {
    const left = Math.max(0, Math.min(100, 100 * ((ev.start_tick || 0) - (s.start_tick || 0)) / span));
    const width = Math.max(1.5, Math.min(100 - left, 100 * ((ev.stop_tick || 0) - (ev.start_tick || 0)) / span));
    return `
      <div class="ogRow">
        <div class="ogRowHead"><b>${_escapeHTML(name)}</b><span class="ogTimes">${_escapeHTML(ev.start || "")} – ${_escapeHTML(ev.stop || "")}</span></div>
        <div class="ogTrack"><div class="ogBar" style="left:${left.toFixed(1)}%;width:${width.toFixed(1)}%"></div></div>
        ${ev.note ? `<div class="ogNote">${_escapeHTML(ev.note)}</div>` : ""}
      </div>`;
  }).join("");
  body.innerHTML = `
    <div>${_escapeHTML(s.description || "")}</div>
    ${s.impressions ? `<div class="ogNote">It was <b>${_escapeHTML(s.impressions.names || "")}</b>${s.impressions.why ? `: ${_escapeHTML(s.impressions.why)}` : ""}</div>` : ""}
    <div class="ogTimeline">
      <div class="eventModalRowMeta" style="margin-bottom:6px">Timeline</div>
      <div class="ogAxis"><span>${_escapeHTML(s.start_clock || "")}</span><span>${_escapeHTML(s.end_clock || "")}</span></div>
      ${rows || `<div style="opacity:.6">No key events recorded.</div>`}
    </div>`;
  openModal("modal-intention");
}

function renderWorriesTab(c){
  const el = document.getElementById("viewerWorriesTab");
  if(!el) return;
  const tick = _worldState.tick || 0;
  const active = _activeWorries(c);
  const closed = Object.values(c.worry_cases || {})
    .filter(w => w.status !== "active" || (w.expires != null && w.expires <= tick))
    .sort((a, b) => (b.closed || 0) - (a.closed || 0));
  const avail = _focusAvailable(c);
  const fs = c.focus_state || {};

  const sections = [];
  const stats = [];
  if(fs.aborts) stats.push(`gave up on ${fs.aborts} activit${fs.aborts === 1 ? "y" : "ies"}`);
  if(fs.breakdowns) stats.push(`${fs.breakdowns} breakdown${fs.breakdowns === 1 ? "" : "s"}`);
  sections.push(_section("Focus",
    _renderFocusGauge(avail)
    + `<div>${_renderBadges(_focusBadges(c, avail))}</div>`
    + (stats.length ? `<div class="worryMeta">so far: ${stats.join(", ")}</div>` : "")));

  const relief = (c.active_intentions || []).find(i => i.type === "relieve_worry");
  if(relief){
    sections.push(_section("Looking for relief",
      `<div>${_escapeHTML(relief.reason || "")}</div>`
      + `<div class="worryMeta">${_escapeHTML(relief.mode || "")}: ${(relief.candidates || []).map(a => _escapeHTML(String(a).replace(/_/g, " "))).join(", ")}</div>`));
  }

  sections.push(_section(`On their mind (${active.length})`,
    active.length ? active.map(_renderWorryCase).join("") : _empty("Nothing is worrying them.")));

  if(closed.length){
    sections.push(`<details class="worryClosed"><summary>Past worries (${closed.length})</summary>${
      closed.map(w => `<div class="worryMeta">${_escapeHTML(w.subject?.label || w.id)} — ${_escapeHTML(w.summary || "")} `
        + `(${w.status === "resolved" ? "resolved" : "faded"}${w.closed_reason ? `: ${_escapeHTML(w.closed_reason)}` : ""})</div>`).join("")
    }</details>`);
  }
  el.innerHTML = sections.join("");
}

// =========================================================
// RELATIONSHIPS TAB -- every c.relationships[otherId] entry (brain/
// relationships.py::ensure_relationship's full shape). Sorted by how
// "notable" the relationship is (sum of absolute values across the
// dramatic stats) so the most eventful relationships surface first
// instead of alphabetically -- with dozens of background contacts this
// is the difference between useful and unreadable.
// =========================================================

const _REL_NOTABLE_FIELDS = [
  "trust", "friendship", "attraction", "romantic_interest", "comfort",
  "resentment", "hostility", "fear", "rivalry", "jealousy", "creeped_out",
  "favor_frustration",
];

// ---- the pair panel: a relationship card expands into the pair's impact ledger -------------------------------
// (backend: systems/relationship_ledger.py via GET /view/relationship-impact; grudges: systems/grudges.py)
const _pairOpen = new Set();          // "<me>|<other>" keys of expanded cards
const _pairCache = {};                // key -> { fetched: ms, data }
const PAIR_REFRESH_MS = 5000;

function _pairKey(a, b){ return `${a}|${b}`; }

async function _loadPair(meId, otherId){
  const key = _pairKey(meId, otherId);
  const have = _pairCache[key];
  if(have && Date.now() - have.fetched < PAIR_REFRESH_MS) return;
  _pairCache[key] = { fetched: Date.now(), data: have?.data };       // rate-limit before the request returns
  try{
    const res = await fetch(`/view/relationship-impact?a=${encodeURIComponent(meId)}&b=${encodeURIComponent(otherId)}&sim_id=default&limit=30`);
    if(!res.ok) return;
    _pairCache[key] = { fetched: Date.now(), data: await res.json() };
    const me = _worldState.characters?.[meId];
    if(me && selectedCharacterId === meId) renderRelationshipsTab(me);
  } catch(e){
    // auxiliary: a failed fetch leaves the last panel in place
  }
}

function _grudgeBadges(c, otherId){
  const out = [];
  const tick = _worldState.tick || 0;
  const mine = c.grudges?.[otherId];
  if(mine && mine.status === "open"){
    const hot = tick <= mine.short_term_until;
    out.push(`<span class="worryBadge bad" title="${_escapeHTML(mine.origin?.text || "")}">${hot ? "Furious with them" : "Still holds it against them"} — waiting for an apology (${String(mine.origin?.kind || "").replace(/_/g, " ")}, ${Math.round((mine.retention || 0) * 100)}% held)</span>`);
  } else if(mine && mine.status !== "open" && mine.closed_how){
    out.push(`<span class="worryBadge good">Grudge over: ${_escapeHTML(mine.closed_how)}</span>`);
  }
  const theirs = _worldState.characters?.[otherId]?.grudges?.[c.id];
  if(theirs && theirs.status === "open" && theirs.aware){
    out.push(`<span class="worryBadge warn">They are upset with this character (${String(theirs.origin?.kind || "").replace(/_/g, " ")})</span>`);
  }
  return out.join("");
}

// A line that drew on a memory ("I remember you"): the words it shares with the memory are underlined, the memory is the tooltip.
function _lineWithMemoryLinks(text, memories){
  const raw = String(text || "").slice(0, 120);
  const words = new Set();
  const memOf = {};
  for(const m of memories || []){
    for(const w of String(m.text || "").toLowerCase().match(/[a-zà-ÿ']{4,}/g) || []){
      if(!(w in memOf)){ memOf[w] = m.text; words.add(w); }
    }
  }
  return raw.split(/([A-Za-zÀ-ÿ']+)/).map(part => {
    const m = memOf[part.toLowerCase()];
    return m && part.length >= 4 ? `<u class="memLink" title="${_escapeHTML("Remembered: " + m)}">${_escapeHTML(part)}</u>` : _escapeHTML(part);
  }).join("");
}

function _pairEntryRow(e, meId){
  const tick = _worldState.tick || 0;
  const src = _charName(e.source) || e.source;
  const dst = e.target ? (_charName(e.target) || e.target) : "everyone nearby";
  const perceived = e.layer === "perceived";
  const sign = e.polarity > 0 ? "viewerPos" : "viewerNeg";
  const flags = [];
  if(e.witnessed) flags.push("witnessed");
  if(e.misattributed) flags.push("assumed it was aimed at them");
  if(e.channel === "post") flags.push("read online");
  if(e.memory_refs?.length) flags.push(`remembered ${e.memory_refs.length} thing${e.memory_refs.length > 1 ? "s" : ""} about them`);
  if(e.channel === "learned_secondhand") flags.push(`heard through ${_escapeHTML(_charName(e.ref?.told_by) || "someone")}`);
  if(perceived && e.checks_total) flags.push(`${e.checks_passed}/${e.checks_total} checks`);
  const kind = String(e.kind || "").replace(/_/g, " ");
  const what = perceived
    ? `<span class="${sign}">${e.polarity > 0 ? "+" : "−"}${Number(e.magnitude).toFixed(1)}</span> registered`
    : (e.registered ? `meant ${Number(e.magnitude).toFixed(1)} — landed` : `meant ${Number(e.magnitude).toFixed(1)} — <span class="viewerWarn">didn't land</span>`);
  return `
    <div class="pairEntry${perceived ? "" : " meant"}">
      <div class="pairEntryHead"><span>${_escapeHTML(src)} → ${_escapeHTML(dst)}: <b>${_escapeHTML(kind)}</b></span><span>${what}</span></div>
      <div class="worryMeta">${_ticksAgoLabel(tick - (e.tick || tick))}${flags.length ? " · " + flags.join(" · ") : ""}</div>
      ${e.text ? `<div class="pairEntryText">“${e.memory_refs?.length ? _lineWithMemoryLinks(e.text, e.ref?.memories) : _escapeHTML(String(e.text).slice(0, 120))}”</div>` : ""}
    </div>`;
}

function _renderPairPanel(c, otherId){
  const entry = _pairCache[_pairKey(c.id, otherId)];
  const data = entry?.data;
  if(!data) return `<div class="pairPanel">${_empty("Loading…")}</div>`;
  const s = data.summary;
  if(!s) return `<div class="pairPanel">${_empty("Nothing registered between them yet.")}</div>`;
  const total = (s.pos_total || 0) + (s.neg_total || 0);
  const posPct = total ? (100 * s.pos_total / total) : 0;
  const me = s.by_char?.[c.id] || {};
  const them = s.by_char?.[otherId] || {};
  const nameMe = _charName(c.id), nameThem = _charName(otherId);
  const kinds = Object.entries(s.counts || {}).sort((a, b) => b[1] - a[1])
    .map(([k, n]) => `<span class="worryBadge">${_escapeHTML(k.replace(/_/g, " "))} ×${n}</span>`).join("");
  const who = (name, x) => `<div class="pairRow"><span>${_escapeHTML(name)} caused</span>
      <span><span class="viewerPos">+${(x.pos_caused || 0).toFixed(1)}</span> / <span class="viewerNeg">−${(x.neg_caused || 0).toFixed(1)}</span>
      · ${Math.round(x.neg_ratio || 0)}% negative · ${Math.round(x.share_of_neg || 0)}% of the pair's negative</span></div>`;
  return `
    <div class="pairPanel">
      <div class="pairRow"><span>Balance <b>${_signed(s.balance, 1)}</b> · engagement ${(s.engagement || 0).toFixed(1)}</span>
        <span>${Math.round(s.neg_ratio || 0)}% negative overall</span></div>
      <div class="pairTotals" title="positive ${(s.pos_total || 0).toFixed(1)} / negative ${(s.neg_total || 0).toFixed(1)}">
        <div class="pairTotalsPos" style="width:${posPct}%"></div><div class="pairTotalsNeg" style="width:${100 - posPct}%"></div>
      </div>
      ${who(nameMe, me)}${who(nameThem, them)}
      <div class="worryMeta">${s.perceived || 0} registered of ${s.intended || 0} meant</div>
      ${kinds ? `<div class="pairKinds">${kinds}</div>` : ""}
      ${(data.entries || []).filter(e => e.layer === "perceived" || !e.registered).slice(0, 12).map(e => _pairEntryRow(e, c.id)).join("") || _empty("No entries.")}
    </div>`;
}

function renderRelationshipsTab(c){
  const el = document.getElementById("viewerRelationshipsTab");
  if(!el) return;

  const rels = c.relationships || {};
  const entries = Object.entries(rels);
  if(!entries.length){
    el.innerHTML = _renderRomancesSection(c) + _section("Relationships", _empty("No relationships yet."));
    return;
  }

  entries.sort((a, b) => {
    const score = r => _REL_NOTABLE_FIELDS.reduce((s, f) => s + Math.abs(r[f] || 0), 0);
    return score(b[1]) - score(a[1]);
  });

  const cards = entries.map(([otherId, rel]) => {
    const name = _charName(otherId);
    const labels = (rel.labels || []).join(", ");
    const designation = rel.designation && rel.designation !== "stranger" ? rel.designation : null;

    const stats = [];
    const pushStat = (label, val, digits = 0) => {
      if(!val) return;
      stats.push(`${label} ${_signed(val, digits)}`);
    };
    pushStat("trust", rel.trust);
    pushStat("friendship", rel.friendship);
    pushStat("attraction", rel.attraction);
    pushStat("romantic", rel.romantic_interest);
    pushStat("comfort", rel.comfort);
    pushStat("resentment", rel.resentment);
    pushStat("hostility", rel.hostility);
    pushStat("fear", rel.fear);
    pushStat("rivalry", rel.rivalry);
    pushStat("jealousy", rel.jealousy);
    pushStat("creeped out", rel.creeped_out);
    pushStat("favor frustration", rel.favor_frustration);

    const knownAs = rel.known_as && rel.known_as !== name
      ? `<div class="viewerWarn">Known to them as: ${rel.known_as}</div>` : "";

    const key = _pairKey(c.id, otherId);
    const open = _pairOpen.has(key);
    if(open) _loadPair(c.id, otherId);
    const impact = rel.impact_balance != null && (rel.impact_balance || rel.impact_neg_ratio)
      ? `<div class="viewerStatRow">impact balance ${_signed(rel.impact_balance, 0)} · ${Math.round(rel.impact_neg_ratio || 0)}% negative</div>` : "";
    return `
      <div class="viewerCard relCard" data-pair-other="${_escapeHTML(otherId)}">
        <div class="viewerCardTitle">${_escapeHTML(name || otherId)}<span class="relCardHint">${open ? "▾ impact" : "▸ impact"}</span></div>
        ${labels || designation ? `<div style="opacity:.7">${[designation, labels].filter(Boolean).join(" · ")}</div>` : ""}
        ${_grudgeBadges(c, otherId)}
        ${stats.length ? `<div class="viewerStatRow">${stats.join(" · ")}</div>` : ""}
        ${impact}
        ${knownAs}
        ${open ? _renderPairPanel(c, otherId) : ""}
      </div>`;
  });

  el.innerHTML = _renderRomancesSection(c) + _section(`Relationships (${entries.length})`, cards.join(""));
  el.querySelectorAll("[data-pair-other]").forEach(card => {
    card.addEventListener("click", (ev) => {
      if(ev.target.closest(".pairPanel")) return;                       // clicks inside the open panel don't collapse it
      const key = _pairKey(c.id, card.dataset.pairOther);
      if(_pairOpen.has(key)) _pairOpen.delete(key); else _pairOpen.add(key);
      renderRelationshipsTab(c);
    });
  });
}

// =========================================================
// MIND TAB -- self-image/self-esteem, mental & behavioral health,
// addictions, suspicion of others (worries.py), and what the character
// currently wants/intends to do (persistent_desires.py / active
// intentions). Everything here drives behavior but was previously only
// visible by reading the raw world-state JSON.
// =========================================================

// Backing array for the Mind tab's clickable intention cards -- see the
// "Active intentions" section below and openIntentionModal().
let _lastRenderedIntentions = [];

function renderMindTab(c){
  const el = document.getElementById("viewerMindTab");
  if(!el) return;

  const sections = [];

  // -- Self-image / self-esteem --
  const selfLines = [];
  if(c.self_confidence != null) selfLines.push(`psychological ${Math.round(c.self_confidence * 100)}%`);
  if(c.body_confidence != null) selfLines.push(`physical ${Math.round(c.body_confidence * 100)}%`);
  if(c.masculinity_confidence != null) selfLines.push(`masculinity ${Math.round(c.masculinity_confidence * 100)}%`);
  sections.push(_section("Self-Esteem", selfLines.length
    ? `<div class="viewerStatRow">${selfLines.join(" · ")}</div>` : _empty("Not generated yet.")));

  // -- Mental & physical health conditions --
  const mentalHealthTemplates = definitions.mental_health_templates || {};
  const physicalHealthTemplates = definitions.physical_health_templates || {};
  const conditionLines = [];
  for(const key of (c.mental_health || [])){
    const tmpl = mentalHealthTemplates[key];
    const treatment = (c.mental_health_treatment || {})[key];
    const treatLabel = treatment
      ? ` <span class="viewerPos">(${[treatment.in_therapy && "therapy", treatment.on_medication && "medicated"].filter(Boolean).join(", ") || "in treatment"})</span>`
      : "";
    conditionLines.push(`${tmpl?.name || key}${treatLabel}`);
  }
  for(const key of (c.physical_health || [])){
    const tmpl = physicalHealthTemplates[key];
    conditionLines.push(tmpl?.name || key);
  }
  if(conditionLines.length){
    sections.push(_section("Health Conditions", conditionLines.map(l => `<div class="viewerCard">${l}</div>`).join("")));
  }

  // -- Addictions --
  const addictionTemplates = definitions.addiction_templates || {};
  const addictionEntries = Object.entries(c.addictions || {}).filter(([, e]) => (e.usages || 0) > 0);
  if(addictionEntries.length){
    const lines = addictionEntries.map(([key, e]) => {
      const tmpl = addictionTemplates[key];
      const threshold = tmpl?.threshold;
      const label = tmpl?.name || key;
      return `<div class="viewerCard">${label}: ${e.usages}${threshold ? ` / ${threshold}` : ""} uses</div>`;
    });
    sections.push(_section("Addictions", lines.join("")));
  }

  // -- Suspicion of others (worries.py) --
  const worries = Object.entries(c.worries || {}).filter(([, w]) => (w.suspicion_level || 0) > 0.05);
  if(worries.length){
    worries.sort((a, b) => (b[1].suspicion_level || 0) - (a[1].suspicion_level || 0));
    const lines = worries.map(([subjectId, w]) => {
      const lastTrigger = (w.triggers || [])[w.triggers.length - 1];
      return `
        <div class="viewerCard">
          <div class="viewerCardTitle">${_charName(subjectId) || subjectId}</div>
          <div>Suspicion: <span class="viewerWarn">${Math.round((w.suspicion_level || 0) * 100)}%</span></div>
          ${lastTrigger ? `<div style="opacity:.7">${lastTrigger.note || lastTrigger.kind}</div>` : ""}
        </div>`;
    });
    sections.push(_section("Suspicious Of", lines.join("")));
  }

  // -- Active intentions --
  // Cards are clickable -- an intention can carry fields the compact card
  // has no room for (subscribe_service's service_id, a target_id, an
  // expectation's full priority math, ...), reported live as confusing
  // when they're silently dropped. Rather than hand-picking which extra
  // field each intention TYPE deserves, every field is shown, resolved
  // against real names/labels where recognizable (see openIntentionModal).
  // el.innerHTML gets reassigned wholesale below (this function builds one
  // big string and sets it once), so listeners can't be attached inline
  // while building the string -- _lastRenderedIntentions stores the same
  // array this render used, and a delegated click handler (registered
  // once, outside this function) reads back data-intent-index to look the
  // clicked card's original object back up.
  const intentions = c.active_intentions || [];
  _lastRenderedIntentions = intentions;
  // Finished ones stay in the list (brain/intention_history.py): done = green, ticked and struck through; blocked = red;
  // dropped (went away without being done) = faded. All in the order they came, newest first.
  const seen = c._intention_seen || {};
  const sinceOf = (i) => (seen[`${i.type}|${i.target_id || i.child_id || ""}`] || {}).since ?? i.created_at ?? null;
  const rows = [
    ...intentions.map((i, idx) => ({active: true, i, idx, since: sinceOf(i)})),
    ...(c.intention_history || []).map(h => ({active: false, h, since: h.since, ended: h.ended})),
  ].sort((a, b) => (b.since ?? 0) - (a.since ?? 0));
  if(rows.length){
    const card = (r) => {
      if(r.active){
        const i = r.i, outcome = _intentionOutcome(c, i);
        return `
      <div class="viewerCard viewerCardClickable" data-intent-index="${r.idx}">
        <div class="viewerCardTitle">
          <span class="intentionStatusDot" style="background:${outcome.color};" title="${outcome.label}"></span>
          ${(i.type || "").replace(/_/g, " ")}
          <span style="opacity:.45; font-size:10px; float:right;">${i.category || ""} · ${i.priority ?? 0}</span>
        </div>
        ${i.reason ? `<div style="opacity:.7">${i.reason}</div>` : ""}
      </div>`;
      }
      const h = r.h;
      const look = h.outcome === "done" ? {mark: "✓", color: "#3fb950", deco: "line-through", op: 1}
        : h.outcome === "blocked" ? {mark: "✕", color: "#f85149", deco: "none", op: .85} : {mark: "–", color: "#8b949e", deco: "none", op: .55};
      return `
      <div class="viewerCard" style="opacity:${look.op}">
        <div class="viewerCardTitle" style="color:${look.color}">
          <span style="font-weight:700">${look.mark}</span>
          <span style="text-decoration:${look.deco}">${_escapeHTML((h.type || "").replace(/_/g, " "))}</span>
          <span style="opacity:.6; font-size:10px; float:right;">${h.outcome}${h.how ? " · " + _escapeHTML(h.how) : ""}</span>
        </div>
        <div style="opacity:.6;font-size:11px">${_escapeHTML(_formatMemoryTimestamp(h.since) || "")} → ${_escapeHTML(_formatMemoryTimestamp(h.ended) || "")}</div>
      </div>`;
    };
    const done = (c.intention_history || []).filter(h => h.outcome === "done").length;
    sections.push(_timeSection("intentions", `Intentions (${intentions.length} open, ${done} done)`, rows, {
      tick: r => r.since, group: r => r.active ? "open" : r.h.outcome,
      list: () => rows.map(card).join(""), rerender: () => renderMindTab(c)}));
  }

  // -- Persistent desires --
  const desires = (c.persistent_desires || []).filter(d => d.active && !d.resolved);
  if(desires.length){
    const memoriesById = {};
    (c.memories || []).forEach(m => { if(m.id) memoriesById[m.id] = m; });
    const lines = desires.map(d => {
      // A desire's `target` is usually a memory id (see systems/
      // persistent_desires.py::add_desire / confiding.py) -- surface the
      // triggering memory's own text as the reason this specific desire
      // exists, so e.g. two "confide in someone" entries with the same
      // importance/frustration read as two distinct real events, not an
      // unexplained duplicate.
      const targetMem = d.target ? memoriesById[d.target] : null;
      const about = (d.about || []).map(id => memoriesById[id]).filter(Boolean);
      const reason = targetMem?.text || (about.length ? about[about.length - 1].text + (about.length > 1 ? ` (and ${about.length - 1} more)` : "") : null) || d.reason;
      return `
      <div class="viewerCard">
        ${(d.type || "").replace(/_/g, " ")}
        <div class="viewerStatRow">importance ${(d.importance ?? 0).toFixed(2)}, frustration ${(d.frustration ?? 0).toFixed(2)}</div>
        ${reason ? `<div style="opacity:.7">"${reason}"</div>` : ""}
      </div>`;
    });
    sections.push(_section(`Desires (${desires.length})`, lines.join("")));
  }

  el.innerHTML = sections.join("");
}

// Per the user's explicit ask: can we tell whether an intention actually
// got achieved? "expectation:<id>" intentions already carry a real,
// backend-tracked outcome (systems/expectations.py's own satisfied/
// pending/missed status, streak, missed_count) -- surfaced directly here
// rather than inventing a new tracking system on top of it. Every other
// intention type gets a real yellow/orange/red deadline-staged lifecycle
// instead (backend/brain/intentions.py::check_intention_deadlines).

// One place decides how an expectation's status reads, so the same row can't
// be red in one tab and green in another. `pending` means the current window
// is still open; a miss from an earlier period only shows as a count.
function _expectationStatusHtml(e){
  if(e.not_applicable) return `<span style="opacity:.55">not today</span>`;
  const past = e.missed_count ? ` <span style="opacity:.55">· missed ${e.missed_count}x before</span>` : "";
  if(e.status === "missed") return `<span class="viewerNeg">missed</span>${past}`;
  if(e.status === "satisfied") return `<span class="viewerPos">done · streak ${e.streak || 0}</span>`;
  return `<span style="color:#e6c200">pending</span>${past}`;
}

function _intentionOutcome(c, intention){
  const type = intention.type || "";
  if(type.startsWith("expectation:")){
    const templateId = type.slice("expectation:".length);
    const exp = (c.expectations || {})[templateId];
    if(exp?.not_applicable) return { color: "#888", label: "Not applicable today" };
    if(exp?.status === "satisfied") return { color: "#3ecf5e", label: `Satisfied (streak ${exp.streak ?? 0})` };
    if(exp?.status === "missed") return { color: "#e64545", label: `Missed (${exp.missed_count ?? 0} times)` };
    return { color: "#e6c200", label: "Still pending this period" };
  }
  // Real yellow -> orange -> red staging (backend/brain/intentions.py::
  // check_intention_deadlines) -- an intention starts yellow with a real
  // deadline; still being around, unresolved, once that deadline passes
  // bumps it a stage and re-arms a fresh one, rather than reading a raw age.
  const stage = intention.stage ?? 0;
  const colors = ["#e6c200", "#f59e0b", "#e64545"];
  const labels = ["In progress", "Overdue -- pressing harder", "Long overdue"];
  const tick = _worldState.tick || 0;
  const deadline = intention.deadline_tick;
  const untilText = deadline != null && deadline > tick
    ? ` (next check-in ${_dateTimeAt(deadline)})` : "";
  return { color: colors[Math.min(stage, colors.length - 1)],
           label: labels[Math.min(stage, labels.length - 1)] + untilText };
}

// Delegated click handler for the Mind tab's intention cards (registered
// once here, not per-render -- renderMindTab() reassigns el.innerHTML
// wholesale on every call, which would silently drop any listener
// attached directly to a card element).
document.getElementById("viewerMindTab")?.addEventListener("click", (e) => {
  const card = e.target.closest(".viewerCardClickable");
  if(!card) return;
  const intention = _lastRenderedIntentions[Number(card.dataset.intentIndex)];
  if(intention) openIntentionModal(intention);
});

// Fields that already read naturally as part of the card/title, or that
// get a dedicated real-calendar/stats rendering below instead of the
// generic key-dump, and don't need repeating there too.
const _INTENTION_HIDDEN_FIELDS = new Set([
  "type", "reason", "window_start_tick", "window_end_tick",
  "streak", "missed_count", "frustration", "expectation_status",
]);

// Real 7-day calendar strip for one expectation's own window_start_tick/
// window_end_tick -- per the user's explicit ask: click an expectation in
// the intentions list, see a real 7-day span (never longer -- see
// systems/expectations.py::_fallback_window's cap) showing exactly when
// it must be fulfilled, with real start/end times under the title, not a
// raw tick number.
function _renderExpectationWindowCalendar(intention){
  const startTick = intention.window_start_tick;
  const endTick = intention.window_end_tick;
  if(startTick == null || endTick == null || !_lastCalendar || _lastCalendarWorldTick == null) return "";

  const startProj = _projectCalendarForward(_lastCalendar, startTick - _lastCalendarWorldTick);
  const endProj = _projectCalendarForward(_lastCalendar, endTick - _lastCalendarWorldTick);
  if(!startProj || !endProj) return "";

  const startLabel = _formatProjectedTime(startProj);
  const endLabel = _formatProjectedTime(endProj);

  // 7 real calendar day-cells, anchored at the window's own start date --
  // the window is guaranteed <=7 real days (backend cap), so it always
  // fits, with each day's cell shaded by how much of THAT day the window
  // actually covers (a same-day 1h dinner block shades a sliver of one
  // cell; a 7-day monthly window shades all seven fully).
  const dayMs = 86400;
  const dayStartTick = startTick - ((startProj.hour * 3600 + startProj.minute * 60));
  const cells = [];
  for(let i = 0; i < 7; i++){
    const cellStart = dayStartTick + i * dayMs;
    const cellEnd = cellStart + dayMs;
    const coveredStart = Math.max(cellStart, startTick);
    const coveredEnd = Math.min(cellEnd, endTick);
    const coveredFrac = Math.max(0, Math.min(1, (coveredEnd - coveredStart) / dayMs));
    const proj = _projectCalendarForward(_lastCalendar, cellStart - _lastCalendarWorldTick);
    const dayLabel = proj ? `${(proj.weekday || "").slice(0, 3)} ${_MONTH_NAMES[proj.month - 1]} ${proj.day}` : "";
    cells.push(`
      <div class="expectWindowDay">
        <div class="expectWindowDayLabel">${dayLabel}</div>
        <div class="expectWindowDayBar">
          <div class="expectWindowDayFill" style="width:${(coveredFrac * 100).toFixed(1)}%;"></div>
        </div>
      </div>`);
  }

  return `
    <div class="expectWindowCalendar">
      <div class="expectWindowRange">${startLabel} &rarr; ${endLabel}</div>
      <div class="expectWindowDays">${cells.join("")}</div>
    </div>`;
}

// Real stats -- how well this expectation has been kept up with, and
// what it's cost when missed (streak/missed_count/frustration/status).
function _renderExpectationStats(intention){
  if(intention.streak == null && intention.missed_count == null) return "";
  const frustrationPct = Math.round((intention.frustration || 0) * 100);
  return `
    <div class="eventModalRow">
      <div class="eventModalRowMeta">Track Record</div>
      <div>
        <span class="viewerPos">streak ${intention.streak ?? 0}</span>
        &nbsp;&middot;&nbsp;
        <span class="viewerNeg">missed ${intention.missed_count ?? 0}x</span>
        &nbsp;&middot;&nbsp;
        frustration ${frustrationPct}%
        &nbsp;&middot;&nbsp;
        ${intention.expectation_status || "pending"}
      </div>
    </div>`;
}

// Field names that hold a character id -- resolved to a real name rather
// than shown as a bare char_xxxxx string.
const _INTENTION_CHAR_ID_FIELDS = new Set(["target_id", "char_id"]);

function _formatIntentionFieldLabel(key){
  return key.replace(/_/g, " ").replace(/\b\w/g, ch => ch.toUpperCase());
}

function _formatIntentionFieldValue(key, value){
  if(value == null || value === "") return "(none)";
  if(key === "created_at"){
    const nowTick = _worldState.tick || 0;
    return _dateTimeAt(value);
  }
  if(key === "service_id"){
    const tmpl = (definitions.service_templates || {})[value];
    return tmpl?.name ? `${tmpl.name} (${value})` : String(value);
  }
  if(_INTENTION_CHAR_ID_FIELDS.has(key)){
    const name = _charName(value);
    return name ? `${name} (${value})` : String(value);
  }
  if(key === "context" && typeof value === "object"){
    return Object.entries(value)
      .map(([k, v]) => `${_formatIntentionFieldLabel(k)}: ${_formatIntentionFieldValue(k, v)}`)
      .join(", ");
  }
  if(typeof value === "object") return JSON.stringify(value);
  return String(value);
}

// Full-detail popup for one intention -- every field it carries, not just
// the compact card's type+reason, since some intentions (subscribe_service's
// service_id, anything with a target_id) had real information nowhere else
// visible in the UI. Reuses the shared modal-overlay/openModal infrastructure
// (see the mailbox household modal / event modal) via a new #modal-intention
// container rather than inventing a second popup mechanism.
function openIntentionModal(intention){
  const titleEl = document.getElementById("intentionModalTitle");
  if(titleEl) titleEl.textContent = (intention.type || "Intention").replace(/_/g, " ");

  const body = document.getElementById("intentionModalBody");
  if(!body) return;
  body.innerHTML = "";

  // Real 7-day window calendar, right under the title -- only ever
  // present for an expectation:* intention (every one now carries a
  // real window_start_tick/window_end_tick, see systems/expectations.py).
  const calendarHtml = _renderExpectationWindowCalendar(intention);
  if(calendarHtml) body.insertAdjacentHTML("beforeend", calendarHtml);

  const statsHtml = _renderExpectationStats(intention);
  if(statsHtml) body.insertAdjacentHTML("beforeend", statsHtml);

  const outcomeChar = selectedCharacterId ? _worldState.characters?.[selectedCharacterId] : null;
  if(outcomeChar){
    const outcome = _intentionOutcome(outcomeChar, intention);
    const outcomeRow = document.createElement("div");
    outcomeRow.className = "eventModalRow";
    outcomeRow.innerHTML = `
      <div class="eventModalRowMeta">Outcome</div>
      <div><span class="intentionStatusDot" style="background:${outcome.color};"></span>${outcome.label}</div>
    `;
    body.appendChild(outcomeRow);
  }

  if(intention.reason){
    const reason = document.createElement("div");
    reason.className = "eventModalRowSummary";
    reason.textContent = intention.reason;
    body.appendChild(reason);
  }

  for(const [key, value] of Object.entries(intention)){
    if(_INTENTION_HIDDEN_FIELDS.has(key)) continue;
    const row = document.createElement("div");
    row.className = "eventModalRow";
    const label = document.createElement("div");
    label.className = "eventModalRowMeta";
    label.textContent = _formatIntentionFieldLabel(key);
    const val = document.createElement("div");
    val.textContent = _formatIntentionFieldValue(key, value);
    row.appendChild(label);
    row.appendChild(val);
    body.appendChild(row);
  }

  openModal("modal-intention");
}

// =========================================================
// MEMORY TAB -- recent memories, notable/tellable stories, and the
// generalized secret-keeping system (secrets.py / secret_keeping.py):
// what's being hidden, from whom, why, and the consistent cover lie.
// A dev/debug view, so secrets are shown plainly rather than obscured --
// same spirit as the LLM request/response log already exposed here.
// =========================================================

// Per-character pagination state for the two memory lists below -- reset
// whenever the selected character changes, same pattern as the Plans
// tab's own _plansLastCharId/_plansDrilldownDay.
let _memoryLastCharId = null;
let _shortTermMemoryPage = 0;
let _longTermMemoryPage = 0;
const SHORT_TERM_MEMORY_PAGE_SIZE = 10;
const LONG_TERM_MEMORY_PAGE_SIZE  = 5;

// Every memory currently rendered across both lists, in render order --
// click handler below indexes into this, same pattern as
// _lastRenderedIntentions.
let _lastRenderedMemories = [];

function _renderMemoryList(title, allItems, page, pageSize, listKey){
  const total = allItems.length;
  if(!total) return _section(title + " (0)", _empty("Nothing yet."));

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const clampedPage = Math.min(page, totalPages - 1);
  const pageItems = allItems.slice(clampedPage * pageSize, (clampedPage + 1) * pageSize);

  const lines = pageItems.map(m => {
    const stamp = _formatMemoryTimestamp(m.tick);
    // Per the user's explicit ask: every memory should be clickable, not
    // just ones with target_id/action_type/activity_type -- a plain
    // conversation-summary memory ("Talked about argument.") used to have
    // no way to see more, even though openMemoryModal() already renders
    // whatever fields a memory DOES have (When/Kind/Tags/Importance always
    // apply) and, for a conversation-sourced memory, now links to the real
    // transcript (see openMemoryModal()'s conv_id handling below).
    const idx = _lastRenderedMemories.length;
    _lastRenderedMemories.push(m);
    return `
    <div class="viewerCard viewerCardClickable" data-memory-index="${idx}">
      ${stamp ? `<div style="opacity:.6">${stamp}</div>` : ""}
      ${m.text}
      ${m.tags?.length ? `<div style="opacity:.6">${m.tags.join(", ")}</div>` : ""}
      <a href="#" style="opacity:.7;font-size:.85em">details</a>
    </div>`;
  }).join("");

  const pager = totalPages > 1 ? `
    <div class="viewerStatRow" style="justify-content:space-between; align-items:center;">
      <button class="memoryPageBtn" data-memory-list="${listKey}" data-memory-dir="-1" ${clampedPage <= 0 ? "disabled" : ""}>← Newer</button>
      <span style="opacity:.6;">Page ${clampedPage + 1} of ${totalPages}</span>
      <button class="memoryPageBtn" data-memory-list="${listKey}" data-memory-dir="1" ${clampedPage >= totalPages - 1 ? "disabled" : ""}>Older →</button>
    </div>` : "";

  return _section(`${title} (${total})`, lines + pager);
}

// Delegated once, not per-render (renderMemoryTab() reassigns el.innerHTML
// wholesale every call, which would silently drop a listener attached
// directly to a button element).
function openMemoryModal(m){
  const titleEl = document.getElementById("intentionModalTitle");
  const body = document.getElementById("intentionModalBody");
  if(!m || !body) return;
  if(titleEl) titleEl.textContent = (m.kind || "Memory").replace(/_/g, " ");
  body.innerHTML = "";
  const summary = document.createElement("div");
  summary.className = "eventModalRowSummary";
  summary.textContent = m.text || "";
  body.appendChild(summary);
  const peopleNames = (m.people || []).map(_charName).filter(Boolean);
  // Per the user's explicit ask ("just show everything that is
  // relevant"): a curated label for every field this codebase's various
  // store_memory() callers are actually known to set (debug_log.py's
  // interaction/anchor_name, e.g. kitchen_counter's real "prepare_food"
  // anchor, are two that used to be silently dropped despite already
  // being available at the call site -- see systems/debug_log.py), PLUS
  // a generic catch-all below for anything else present that isn't
  // already shown elsewhere in this modal or purely internal bookkeeping.
  const _shown = new Set(["id", "text", "fading_details", "created_at", "conv_id", "people", "tags", "importance", "activity_record"]);
  const fields = [
    ["When", _formatMemoryTimestamp(m.tick)],
    ["Kind", m.kind],
    ["Action type", m.action_type],
    ["Activity type", m.activity_type],
    ["Interaction", m.interaction],
    ["Anchor", m.anchor_name],
    ["Target", m.target_name || _charName(m.target_id)],
    ["With", peopleNames.length ? peopleNames.join(", ") : null],
    ["Source", m.source],
    ["Emotional impact", m.emotional_impact],
    ["Tags", m.tags?.length ? m.tags.join(", ") : null],
    ["Importance", m.importance != null ? m.importance.toFixed(2) : null],
  ];
  for(const k of ["action_type", "activity_type", "interaction", "anchor_name", "target_name",
                   "target_id", "source", "emotional_impact", "tick"]){
    _shown.add(k);
  }
  for(const [k, v] of fields){
    if(v == null || v === "") continue;
    const row = document.createElement("div");
    row.className = "eventModalRow";
    row.innerHTML = `<div class="eventModalRowMeta"></div><div></div>`;
    row.children[0].textContent = k;
    row.children[1].textContent = String(v);
    body.appendChild(row);
  }
  // Generic catch-all: whatever else this particular memory happens to
  // carry (different store_memory() callers pass different **extra
  // fields -- e.g. a shopping trip's "trip_id", a choice_made's
  // "choice_type"/"chosen_label") that isn't already shown above.
  for(const [k, v] of Object.entries(m)){
    if(_shown.has(k) || v == null || v === "") continue;
    const label = k.replace(/_/g, " ").replace(/\b\w/g, ch => ch.toUpperCase());
    const row = document.createElement("div");
    row.className = "eventModalRow";
    row.innerHTML = `<div class="eventModalRowMeta"></div><div></div>`;
    const isTime = typeof v === "number" && /(^|_)ticks?$/.test(k);
    row.children[0].textContent = isTime ? _timeLabel(k).replace(/_/g, " ").replace(/\b\w/g, ch => ch.toUpperCase()) : label;
    row.children[1].textContent = isTime ? (/_ticks$/.test(k) ? _inWords(v) : _dateTimeAt(v)) : typeof v === "object" ? JSON.stringify(toHuman(v)) : String(v);
    body.appendChild(row);
  }

  if(m.activity_record){
    const r = m.activity_record;
    for(const [k, v] of [["Outcome", r.outcome], ["Why", r.reason], ["Planned", r.planned_ticks ? _inWords(r.planned_ticks) : null],
                         ["Took", _inWords(r.actual_ticks || 0)]]){
      if(v == null || v === "") continue;
      const row = document.createElement("div");
      row.className = "eventModalRow";
      row.innerHTML = `<div class="eventModalRowMeta"></div><div></div>`;
      row.children[0].textContent = k;
      row.children[1].textContent = String(v);
      body.appendChild(row);
    }
    _appendActivityTrace(body, r.steps, r.timeline);
  }

  // Per the user's explicit ask: a conversation-sourced memory ("Talked
  // about argument.") is a compressed one-line summary of a real logged
  // conversation -- link straight to it (see brain/conversations.py::
  // add_message(), which now stamps conv_id onto exactly this memory)
  // instead of leaving the full transcript undiscoverable.
  if(m.conv_id){
    const match = _lastRenderedConversations.find(e => e.conv_id === m.conv_id || (e.conv_ids || []).includes(m.conv_id));
    const link = document.createElement("a");
    link.href = "#";
    link.style.cssText = "display:inline-block;margin-top:8px;opacity:.85;";
    link.textContent = match ? "View full conversation →" : "(full conversation no longer available)";
    if(match){
      link.addEventListener("click", (e) => { e.preventDefault(); openConversationModal(match); });
    } else {
      link.style.pointerEvents = "none";
      link.style.opacity = ".5";
    }
    body.appendChild(link);
  }

  openModal("modal-intention");
}

const _MEDIUM_LABELS = { in_person: "in person", call: "call", text: "text", email: "email" };

let _lastRenderedConversations = [];

// Conversation filter: only conversations with this person (null = everyone). Reset when the selection changes.
let _convFilter = null;
let _convFilterCharId = null;

function _convTagsLine(entry){
  const t = entry.tags;
  if(!t) return `<div style="opacity:.45;font-size:.85em">not read yet</div>`;
  const chips = [t.opening && `<span class="viewerChip">${_escapeHTML(t.opening.replace(/_/g, " "))}</span>`,
                 ...(t.tags || []).map(x => `<span class="viewerChip" style="opacity:.75">${_escapeHTML(x)}</span>`),
                 ...(entry.interaction_tags || t.interaction_tags || []).map(x => `<span class="viewerChip" style="opacity:.75;font-style:italic">${_escapeHTML(x.replace(/_/g, " "))}</span>`),
                 t.confrontation ? `<span class="viewerChip" style="color:#f85149">${_escapeHTML(t.confrontation.type.replace(/_/g, " "))}: ${_escapeHTML(t.confrontation.outcome.replace(/_/g, " "))}</span>` : "",
                 t.agreement ? `<span class="viewerChip" style="color:#3fb950">agreement</span>` : "",
                 (entry.issue_ids || []).length ? `<span class="viewerChip" style="color:#d29922">issue</span>` : ""]
    .filter(Boolean).join(" ");
  return `<div style="margin-top:2px"><b>${_escapeHTML(t.subject || "")}</b> ${chips}</div>`;
}

function _renderConversationLog(c){
  if(_convFilterCharId !== c.id){ _convFilter = null; _convFilterCharId = c.id; }
  const all = [...(c.conversation_log || [])].sort((a, b) => (b.ended_tick || 0) - (a.ended_tick || 0));
  if(!all.length) return _section("Conversations (0)", _empty("No conversations logged yet."));

  const people = {};
  for(const e of all) for(const p of (e.with || [])) people[p.id] = p.name || _charName(p.id) || p.id;
  const options = [`<option value="">Everyone (${all.length})</option>`].concat(
    Object.entries(people).sort((a, b) => String(a[1]).localeCompare(String(b[1]))).map(([id, name]) => {
      const n = all.filter(e => (e.with || []).some(p => p.id === id)).length;
      return `<option value="${_escapeHTML(id)}" ${_convFilter === id ? "selected" : ""}>${_escapeHTML(name)} (${n})</option>`;
    }));
  const filter = `<select id="convFilterSelect" style="width:100%;margin-bottom:8px">${options.join("")}</select>`;
  const log = _convFilter ? all.filter(e => (e.with || []).some(p => p.id === _convFilter)) : all;

  const lines = log.map(entry => {
    const idx = _lastRenderedConversations.length;
    _lastRenderedConversations.push(entry);
    const withNames = entry.with?.map(p => p.name || p.id).join(", ") || "someone";
    const medium = _MEDIUM_LABELS[entry.medium] || entry.medium || "in person";
    const stamp = _formatMemoryTimestamp(entry.ended_tick);
    const starter = entry.initiator ? (entry.initiator === c.id ? "you started it" : `${_escapeHTML(_charName(entry.initiator))} started it`) : "";
    const nLines = entry.line_count ?? entry.lines?.length ?? 0;
    const count = nLines ? `${nLines} line${nLines > 1 ? "s" : ""}` : "";
    const ended = entry.end_reason ? `ended: ${_escapeHTML(String(entry.end_reason).replace(/_/g, " "))}` : "";
    return `
    <div class="viewerCard viewerCardClickable" data-conv-index="${idx}">
      ${stamp ? `<div style="opacity:.6">${stamp}</div>` : ""}
      <div>${_escapeHTML(withNames)} <span style="opacity:.5">(${[medium, starter, count, ended].filter(Boolean).join(" · ")})</span></div>
      ${_convTagsLine(entry)}
      <a href="#" style="opacity:.7;font-size:.85em">details</a>
    </div>`;
  }).join("");

  return _section(`Conversations (${log.length})`, filter + (lines || _empty("None with this person.")));
}

// The page only has a summary of each logged conversation (backend/core/client_view.py): the full entry -- every line,
// the whole tag reading -- is fetched here, when its modal is opened, and not before.
const _fullConversationCache = new Map();

async function openConversationModal(entry){
  const titleEl = document.getElementById("intentionModalTitle");
  const body = document.getElementById("intentionModalBody");
  if(!entry || !body) return;
  if(entry.summary_only){
    const id = entry.id || entry.conv_id || (entry.conv_ids || [])[0];
    const who = [selectedCharacterId, ...(entry.with || []).map(p => p.id)].filter(Boolean).join(",");
    let full = _fullConversationCache.get(id);
    if(!full){
      if(titleEl) titleEl.textContent = "Conversation";
      body.innerHTML = `<div style="opacity:.6">Loading the conversation…</div>`;
      openModal("modal-intention");
      try{
        const res = await fetch(`/api/conversation/${encodeURIComponent(id)}?sim_id=default&participants=${encodeURIComponent(who)}`);
        const data = await res.json();
        if(!data.ok) throw new Error(data.error || res.statusText);
        full = data;
        if(!data.active) _fullConversationCache.set(id, full);    // a finished one doesn't change; a live one might
      }catch(err){
        body.innerHTML = `<div style="opacity:.6">Couldn't load the conversation: ${_escapeHTML(err.message)}</div>`;
        return;
      }
    }
    entry = {...entry, ...full, summary_only: false};
  }
  const withNames = entry.with?.map(p => p.name || p.id).join(", ") || "someone";
  if(titleEl) titleEl.textContent = `Conversation with ${withNames}`;
  body.innerHTML = "";

  const t = entry.tags || {};
  const meta = [
    ["Medium", [...new Set((entry.mediums?.length ? entry.mediums : [entry.medium]).map(m => _MEDIUM_LABELS[m] || m))].join(" / ")],
    ["Subject", t.subject || (entry.tags ? null : "not read yet")],
    ["Started by", entry.initiator ? _charName(entry.initiator) : null],
    ["Opened with", t.opening ? t.opening.replace(/_/g, " ") : null],
    ["Tags", (t.tags || []).join(", ") || null],
    ["Follows on from", t.relates_to ? (_formatMemoryTimestamp(((_worldState.characters?.[selectedCharacterId]?.conversation_log) || []).find(e => (e.id || e.conv_id) === t.relates_to)?.ended_tick) || t.relates_to) : null],
    ["Tone", t.tone || entry.tone || null],
    ["Interaction", (t.interaction_tags || entry.interaction_tags || []).join(", ").replace(/_/g, " ") || null],
    ["Issues", (t.issues || []).map(i => `${i.subject} (${i.category.replace(/_/g, " ")}, ${i.status})` +
        Object.entries(i.positions || {}).map(([n, p]) => ` -- ${n}: ${p.position}`).join("")).join("; ") || null],
    ["Confrontation", t.confrontation ? `${t.confrontation.initiator} took up "${t.confrontation.problem_statement || t.confrontation.issue || "?"}" with ${t.confrontation.target} (${t.confrontation.type.replace(/_/g, " ")}) -- ${t.confrontation.outcome.replace(/_/g, " ")}${t.confrontation.summary ? ": " + t.confrontation.summary : ""}` : null],
    ["Agreement", t.agreement ? `${t.agreement.title || ""}: ` + t.agreement.terms.map(x => `${x.responsible} will ${x.obligation}${x.frequency ? " (" + x.frequency + ")" : ""}`).join("; ") : null],
    ["Broken agreements", (t.violations || []).map(v => `${v.responsible}: ${v.what}${v.disputed ? " (disputed)" : ""}`).join("; ") || null],
    ["Opener received", t.initiative_response ? t.initiative_response.replace(/_/g, " ") : null],
    ["Regard", (t.standing_events || []).map(e => `${e.observer} on ${e.subject}: ${e.kind.replace(/_/g, " ")}${e.why ? " (" + e.why + ")" : ""}`).join("; ") || null],
    ["About others", (t.about_others || []).map(a => `${a.said_by} on ${a.name}: ${a.claim}${a.rumour ? " (rumour)" : ""}`).join("; ") || null],
    ["Started", _formatMemoryTimestamp(entry.started_tick)],
    ["Ended", `${_formatMemoryTimestamp(entry.ended_tick) || ""}${entry.end_reason ? ` (${String(entry.end_reason).replace(/_/g, " ")})` : ""}`],
  ];
  for(const [k, v] of meta){
    if(v == null || v === "") continue;
    const row = document.createElement("div");
    row.className = "eventModalRow";
    row.innerHTML = `<div class="eventModalRowMeta"></div><div></div>`;
    row.children[0].textContent = k;
    row.children[1].textContent = String(v);
    body.appendChild(row);
  }

  const transcript = document.createElement("div");
  transcript.style.marginTop = "10px";
  if(!entry.lines?.length){
    transcript.innerHTML = `<div style="opacity:.6">No lines recorded.</div>`;
  } else {
    // One thread per set of people: a heading marks where each separate conversation began.
    let lastConv = null;
    transcript.innerHTML = entry.lines.map(l => {
      const speakerName = _charName(l.speaker) || l.speaker;
      const heading = (l.conv_id && l.conv_id !== lastConv && entry.conv_ids?.length > 1)
        ? `<div style="opacity:.55;font-size:.85em;margin:10px 0 4px;border-top:1px solid #292d35;padding-top:4px">${_formatMemoryTimestamp(l.tick) || ""}</div>` : "";
      lastConv = l.conv_id || lastConv;
      const repeats = l.repeats > 1 ? ` <span style="opacity:.6">×${l.repeats}</span>` : "";
      return `${heading}<div style="margin-bottom:6px;"><span style="opacity:.5;font-size:.85em;font-variant-numeric:tabular-nums">${_clockAt(l.tick)}</span> <b>${_escapeHTML(speakerName)}:</b> ${_escapeHTML(l.utterance)}${repeats}
        <span style="opacity:.5;font-size:.85em">(${_escapeHTML(l.speech_act || "")})</span></div>`;
    }).join("");
  }
  body.appendChild(transcript);
  openModal("modal-intention");
}

document.getElementById("viewerConversationsTab")?.addEventListener("change", (e) => {
  if(e.target?.id !== "convFilterSelect") return;
  _convFilter = e.target.value || null;
  const c = _worldState.characters?.[selectedCharacterId];
  if(c) renderConversationsTab(c);
});

document.getElementById("viewerConversationsTab")?.addEventListener("click", (e) => {
  const convCard = e.target.closest("[data-conv-index]");
  if(!convCard) return;
  e.preventDefault();
  openConversationModal(_lastRenderedConversations[Number(convCard.dataset.convIndex)]);
});

document.getElementById("viewerMemoryTab")?.addEventListener("click", (e) => {
  const card = e.target.closest(".viewerCardClickable");
  if(card){
    e.preventDefault();
    openMemoryModal(_lastRenderedMemories[Number(card.dataset.memoryIndex)]);
    return;
  }
  const btn = e.target.closest(".memoryPageBtn");
  if(!btn || btn.disabled) return;
  const dir = Number(btn.dataset.memoryDir);
  if(btn.dataset.memoryList === "short"){
    _shortTermMemoryPage = Math.max(0, _shortTermMemoryPage + dir);
  } else {
    _longTermMemoryPage = Math.max(0, _longTermMemoryPage + dir);
  }
  const c = _worldState.characters?.[_memoryLastCharId];
  if(c) renderMemoryTab(c);
});

function renderMemoryTab(c){
  const el = document.getElementById("viewerMemoryTab");
  if(!el) return;

  if(_memoryLastCharId !== c.id){
    _memoryLastCharId = c.id;
    _shortTermMemoryPage = 0;
    _longTermMemoryPage = 0;
  }

  _lastRenderedMemories = [];
  const sections = [];

  const memGroup = m => m.kind === "activity" ? "activity" : ((m.tags || []).find(t => t !== "thought") || m.kind || (m.tags || [])[0] || "memory");
  const shortTerm = [...(c.memories || [])].sort((a, b) => (b.tick || 0) - (a.tick || 0));
  const shortHtml = _renderMemoryList("Short-Term Memory", shortTerm, _shortTermMemoryPage, SHORT_TERM_MEMORY_PAGE_SIZE, "short");
  sections.push((_timeViewMode["memory-short"] || "list") === "list"
    ? shortHtml.replace('<div class="viewerSectionTitle">', `<div class="viewerSectionTitle"><span class="timeViewToggle" style="float:right;font-weight:400"><button data-timeview="memory-short|list" class="on">List</button><button data-timeview="memory-short|chart">Chart</button></span>`)
    : _timeSection("memory-short", `Short-Term Memory (${shortTerm.length})`, shortTerm, {tick: m => m.tick, group: memGroup, list: () => "", rerender: () => renderMemoryTab(c)}));
  _timeViewRerender["memory-short"] = () => renderMemoryTab(c);

  const longTerm = [...(c.long_term_memory || [])].sort((a, b) => (b.tick || 0) - (a.tick || 0));
  const longHtml = _renderMemoryList("Long-Term Memory", longTerm, _longTermMemoryPage, LONG_TERM_MEMORY_PAGE_SIZE, "long");
  sections.push((_timeViewMode["memory-long"] || "list") === "list"
    ? longHtml.replace('<div class="viewerSectionTitle">', `<div class="viewerSectionTitle"><span class="timeViewToggle" style="float:right;font-weight:400"><button data-timeview="memory-long|list" class="on">List</button><button data-timeview="memory-long|chart">Chart</button></span>`)
    : _timeSection("memory-long", `Long-Term Memory (${longTerm.length})`, longTerm, {tick: m => m.tick, group: memGroup, list: () => "", rerender: () => renderMemoryTab(c)}));
  _timeViewRerender["memory-long"] = () => renderMemoryTab(c);

  // -- Notable stories --
  const stories = c.notable_stories || [];
  if(stories.length){
    const lines = stories.map(s => {
      const stamp = _formatMemoryTimestamp(s.created_tick);
      return `
      <div class="viewerCard">
        ${stamp ? `<div style="opacity:.6">${stamp}</div>` : ""}
        ${s.summary || s.text || ""}
        <div style="opacity:.6">${s.category || ""}${s.value != null ? ` · value ${s.value.toFixed(1)}` : ""}</div>
      </div>`;
    });
    sections.push(_timeSection("events", `Events (${stories.length})`, stories, {tick: x => x.created_tick, group: x => x.category,
      list: () => lines.join(""), rerender: () => renderMemoryTab(c)}));
  }

  // -- Secrets --
  const secrets = c.secrets || [];
  if(secrets.length){
    const lines = secrets.map(s => {
      const targets = Object.keys(s.deception_targets || {}).map(_charName).filter(Boolean);
      return `
        <div class="viewerCard">
          <div class="viewerCardTitle">${s.label || s.content || s.category}</div>
          <div style="opacity:.7">${s.category || ""}${s.severity != null ? ` · severity ${s.severity}` : ""}</div>
          ${s.reason ? `<div>Reason: <i>${s.reason}</i></div>` : ""}
          ${s.preferred_lie ? `<div>Cover story: <i>"${s.preferred_lie}"</i></div>` : ""}
          ${targets.length ? `<div>Hidden from: ${targets.join(", ")}</div>` : ""}
        </div>`;
    });
    sections.push(_section(`Secrets (${secrets.length})`, lines.join("")));
  }

  // -- Active lies --
  const lies = (c.active_lies || []).filter(l => !l.detected);
  if(lies.length){
    const lines = lies.map(l => `
      <div class="viewerCard">
        "${l.lie_text}" <span style="opacity:.6">(${l.question_type})</span>
        ${l.actual_truth ? `<div style="opacity:.6">really: ${l.actual_truth}</div>` : ""}
        <div style="opacity:.6">${(l.told_to || []).length
          ? "told to: " + l.told_to.map(_charName).filter(Boolean).join(", ")
          : "cover story -- hasn't told anyone yet"}</div>
      </div>`);
    sections.push(_section(`Cover stories (${lies.length})`, lines.join("")));
  }

  el.innerHTML = sections.join("");
}

// =========================================================
// CONVERSATIONS TAB -- everything this character has said to anyone, in one place
// (it used to be a section of the Memory tab). The log is backend/brain/conversations.py::
// _archive_conversation, written once a conversation closes -- not the short-term "Talked about..."
// memory lines, which fade like any other memory (those still link here via openConversationModal).
// =========================================================
function renderConversationsTab(c){
  const el = document.getElementById("viewerConversationsTab");
  if(!el) return;

  _lastRenderedConversations = [];
  const sections = [_renderConversationLog(c)];

  // Conversation topics -- pure client-side aggregation of the `topic` field stamped on memories by work-shift/
  // shared-event narration (llm/work_shift_narration.py, llm/shared_event_narration.py).
  const topicCounts = {};
  for(const m of (c.memories || [])){
    if(!m.topic) continue;
    topicCounts[m.topic] = (topicCounts[m.topic] || 0) + 1;
  }
  const topicEntries = Object.entries(topicCounts).sort((a, b) => b[1] - a[1]);
  if(topicEntries.length){
    const lines = topicEntries.map(([topic, count]) =>
      `<div class="viewerStatRow" style="justify-content:space-between;"><span>${_escapeHTML(topic)}</span><span style="opacity:.7">${count}×</span></div>`
    );
    sections.push(_section(`Conversation Topics (${topicEntries.length})`, lines.join("")));
  }

  el.innerHTML = sections.join("");
}

// =========================================================
// LIFE TAB -- career, household/family, finances (moved here from the
// Status tab so Status stays focused on real-time vitals), grievances,
// and household-owned vehicles.
// =========================================================

// =========================================================
// PLANS TAB -- systems/scheduling.py's c["schedule"]["week"], a 7-day
// week grid with drill-down into a single day's detail. Own module-level
// state (which day, if any, is currently drilled into) so switching
// characters or getting a fresh state update doesn't fight the user's
// current view -- reset only when the SELECTED character actually
// changes, not on every routine re-render.
// =========================================================

const SCHEDULE_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const SCHEDULE_DAY_LABELS = { monday: "Mon", tuesday: "Tue", wednesday: "Wed", thursday: "Thu", friday: "Fri", saturday: "Sat", sunday: "Sun" };
const SCHEDULE_ACTIVITY_COLORS = {
  sleep:    "#5b6ee1",
  work:     "#e0a640",
  eat:      "#5ec97a",
  meal:     "#5ec97a",
  leisure:  "#c95ec9",
  hygiene:  "#5ecbc9",
  chore:    "#a0a0a0",
  school:   "#4aa0d0",
  homework: "#7f8fe0",
  work_from_home: "#d0a050",
  leisure_activity: "#3fae6a",
  attend_event: "#8fd36a",
  ask_for_ride: "#d07a4a",
};
const SCHEDULE_DEFAULT_COLOR = "#888";

let _plansDrilldownDay = null;
let _plansLastCharId = null;
// Per the user's explicit ask: expectations visualized in a calendar
// format, sharing the Plans tab with the existing weekly schedule view
// via a small sub-toggle rather than a whole new top-level tab.
let _plansView = "schedule";   // "schedule" | "expectations"

function _scheduleColorFor(activity){
  return SCHEDULE_ACTIVITY_COLORS[activity] || SCHEDULE_DEFAULT_COLOR;
}

const EXPECTATION_STATUS_COLORS = {
  satisfied: "#3ecf5e",   // matches _intentionOutcome()'s Mind-tab coloring
  missed:    "#e64545",
  pending:   "#e6c200",
};
const EXPECTATION_DEFAULT_COLOR = "#888";

function _expectationColorFor(status){
  return EXPECTATION_STATUS_COLORS[status] || EXPECTATION_DEFAULT_COLOR;
}

// Real tick ranges for each day of the CURRENT calendar week (Mon-Sun),
// derived from the last-fetched live calendar + its corresponding world
// tick (same _lastCalendar/_lastCalendarWorldTick pair _formatMemoryTimestamp
// already projects against) -- 1 tick === 1 real second
// (backend/core/tick_schedule.py::TICK_RATE_SECONDS), so a day is exactly
// 86400 ticks. Used to clip each expectation's real window_start_tick/
// window_end_tick against a specific calendar day for the week-grid view.
function _currentWeekDayTicks(){
  if(!_lastCalendar || _lastCalendarWorldTick == null) return null;
  const idx = _WEEKDAY_ORDER.indexOf(_lastCalendar.weekday);
  if(idx < 0) return null;
  const secondsIntoToday = (_lastCalendar.hour || 0) * 3600 + (_lastCalendar.minute || 0) * 60;
  const mondayStartTick = (_lastCalendarWorldTick - secondsIntoToday) - idx * 86400;
  const out = {};
  SCHEDULE_WEEKDAYS.forEach((day, i) => {
    out[day] = { startTick: mondayStartTick + i * 86400, endTick: mondayStartTick + (i + 1) * 86400 };
  });
  return out;
}

function _scheduleMinutes(hhmm){
  const [h, m] = (hhmm || "00:00").split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
}

function _scheduleBarSegments(blocks){
  return (blocks || []).map(b => {
    const startMin = _scheduleMinutes(b.start);
    let endMin = _scheduleMinutes(b.end);
    if(endMin <= startMin) endMin += 24 * 60;   // wraps past midnight
    const left = Math.max(0, (startMin / 1440) * 100);
    const width = Math.min(100 - left, ((endMin - startMin) / 1440) * 100);
    return { ...b, left, width };
  });
}

// =========================================================
// PROJECTS (Plans tab) and THE COUPLE'S PAGE (Relations tab) -- systems/projects.py and systems/romances.py, read from
// GET /admin/projects?char_id= and /admin/romances?char_id=. Fetched when the tab is drawn (at most every 15 s per
// character), and drawn again when the answer comes.
// =========================================================

const _inspCache = {};          // url -> {at, data}
function _inspFetch(url, redraw){
  const hit = _inspCache[url];
  if(hit && Date.now() - hit.at < 15000) return hit.data;
  if(!hit || !hit.loading){
    _inspCache[url] = Object.assign(hit || {}, { loading: true });
    fetch(url).then(r => r.ok ? r.json() : null).then(data => {
      _inspCache[url] = { at: Date.now(), data, loading: false };
      if(data) redraw();
    }).catch(() => { _inspCache[url].loading = false; });
  }
  return hit ? hit.data : undefined;
}

function _redrawSelected(fn){
  return () => {
    const c = selectedCharacterId && _worldState.characters?.[selectedCharacterId];
    if(c) fn(c);
  };
}

const _DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
function _rhythmText(r){            // systems/projects.py::rhythm_text
  if(typeof r === "string") return r;
  const days = r.days || [];
  return `${days.length === 7 ? "every day" : days.map(i => _DAY_NAMES[i] + "s").join(", ")} at ${r.start || "?"}`;
}

const _PROJECT_STATE_CLS = { concept: "", planning: "viewerWarn", ongoing: "viewerPos", inactive: "", concluded: "" };

function _renderProjectsView(c){
  const data = _inspFetch(`/admin/projects?char_id=${encodeURIComponent(c.id)}&all=1`, _redrawSelected(renderPlansTab));
  if(data === undefined) return _section("Projects", _empty("Loading…"));
  const ps = (data && data.projects) || [];
  if(!ps.length) return _section("Projects", _empty("No projects."));
  const esc = _escapeHTML;
  const cards = ps.map(p => {
    const mine = (p.members || {})[c.id];
    const names = p.member_names || {};
    const who = Object.keys(p.members || {}).map(m => esc(names[m] || _charName(m))
      + (m === p.leader ? " (leads)" : "") + ((p.members[m] || {}).paused ? " (put aside)" : "")).join(", ");
    const nm = p.next_meeting && !p.next_meeting.held ? `${p.next_meeting.date} ${p.next_meeting.start}` : null;
    const tasks = (p.tasks || []).filter(t => t.status === "open" || t.status === "taken");
    const done = (p.tasks || []).filter(t => t.status === "done").length;
    const taskRows = tasks.slice(0, 6).map(t => `<div>• ${esc(t.title)} — ${t.assignee ? esc(_charName(t.assignee)) : "open"}</div>`).join("");
    const blockers = (p.blockers || []).map(b => `<div class="viewerWarn">Held up: ${esc(_charName(b.by))} — ${esc(b.what)}</div>`).join("");
    const hold = p.on_hold ? `<div class="viewerWarn">On hold${p.on_hold.waiting_for ? `, waiting for ${esc(p.on_hold.waiting_for)}` : ""}</div>` : "";
    const votes = (p.votes || []).filter(v => v.status === "open").map(v => `<div>Vote open: ${esc(v.what)} (${Object.keys(v.votes || {}).length} voted)</div>`).join("");
    // systems/projects.py::balance: contributions and earnings in, costs paid from the pot out
    const bal = (p.ledger || []).length ? (p.ledger || []).reduce((s, e) => s + (["contribution", "earning"].includes(e.kind) ? 1
      : e.kind === "cost" && e.from === "project" ? -1 : 0) * (Number(e.amount) || 0), 0) : null;
    const log = (p.log || []).slice(-4).reverse().map(e => `<div style="opacity:.75">${esc(e.date || "")} ${esc(e.text || "")}</div>`).join("");
    const mineLine = mine ? `<div class="viewerStatRow">${esc(c.name?.split(" ")[0] || "")}: ${mine.role || "member"} · involvement ${Math.round(100 * (mine.involvement || 0))}%`
      + ((mine.responsibilities || []).length ? ` · their part: ${esc(mine.responsibilities.join("; "))}` : "")
      + (mine.view ? ` · thinks: “${esc(mine.view)}”` : "") + `</div>` : `<div style="opacity:.7">(their household's)</div>`;
    return `<div class="viewerCard">
      <div class="viewerCardTitle">${esc(p.title || "Project")} <span class="${_PROJECT_STATE_CLS[p.state] || ""}" style="font-weight:normal">${esc(p.state || "")}</span></div>
      <div style="opacity:.8">${esc(p.kind || "")}${p.class ? " · " + esc(p.class) : ""}${p.rhythm ? " · " + esc(_rhythmText(p.rhythm)) : ""}</div>
      <div>${esc(p.description || "")}</div>
      ${p.goal ? `<div>Goal: ${esc(p.goal)}${p.deadline ? ` by ${esc(p.deadline)}` : ""}</div>` : ""}
      <div class="viewerStatRow">With: ${who || "nobody yet"}</div>
      ${mineLine}
      ${nm ? `<div>Next meeting: ${esc(nm)}</div>` : ""}
      ${p.intention ? `<div>Next: ${esc(p.intention)}</div>` : ""}
      ${blockers}${hold}${votes}
      ${tasks.length || done ? `<div style="margin-top:4px">Tasks (${done} done):</div>${taskRows}` : ""}
      ${bal != null ? `<div>Money: $${bal.toFixed(0)} in the pot</div>` : ""}
      ${log ? `<details><summary>Log</summary>${log}</details>` : ""}
    </div>`;
  });
  return _section(`Projects (${ps.length})`, cards.join(""));
}

const _ASPECTS = ["affection", "sex", "trust", "communication", "fairness", "fun", "commitment", "future"];

function _scoreBar(v){
  const n = Math.max(0, Math.min(10, Number(v) || 0));
  const hue = n < 4 ? "#e5534b" : n < 6 ? "#d29922" : "#3fb950";
  return `<span style="display:inline-block;width:60px;height:7px;background:#333;border-radius:3px;vertical-align:middle">`
    + `<span style="display:block;width:${n * 10}%;height:100%;background:${hue};border-radius:3px"></span></span> ${n.toFixed(1)}`;
}

function _renderRomancesSection(c){
  const data = _inspFetch(`/admin/romances?char_id=${encodeURIComponent(c.id)}`, _redrawSelected(renderRelationshipsTab));
  if(data === undefined) return "";
  const all = (data && data.romances) || [];
  const PAST = ["ended", "divorced", "widowed"];
  const rs = all.filter(r => r.stage && !PAST.includes(r.stage));        // every live one: a card each
  const past = all.filter(r => PAST.includes(r.stage));                   // ended ones: a line each, folded away
  if(!rs.length && !past.length) return "";
  const esc = _escapeHTML;
  const cards = rs.map(r => {
    const oid = (r.partners || []).find(x => x !== c.id);
    const me = (r.sides || {})[c.id] || {}, them = (r.sides || {})[oid] || {};
    const first = id => esc((_charName(id) || "").split(" ")[0] || "?");
    const aspects = _ASPECTS.map(a => `<tr><td>${a}</td><td>${_scoreBar((me.contentment || {})[a])}</td><td>${_scoreBar((them.contentment || {})[a])}</td></tr>`).join("");
    const occ = (r.occasions || []);
    const recent = occ.filter(o => (_worldState.tick || 0) - (o.tick || 0) < 14 * 86400);
    const last = occ[occ.length - 1];
    const story = (r.story || []).slice(-6).map(s => `<div>${esc(s.date || "")} ${esc(s.text || "")}</div>`).join("");
    const issues = (r.issues || []).filter(i => !i.resolved).slice(-5).map(i => `<div class="viewerWarn">• ${esc(i.what)}${i.talked_through ? " (talked through)" : ""}</div>`).join("");
    const exps = (r.expectations || []).slice(-5).map(e => `<div>• ${first(e.by)} expects of ${first(e.of)}: ${esc(e.what)}</div>`).join("");
    const ag = r.intimacy_agreement || {};
    const agree = (ag.helpers || []).length || (ag.set_times || []).length
      ? `<div>Agreed in bed: ${esc([...(ag.helpers || []), ...(ag.set_times || []).slice(-1)].join("; "))}</div>` : "";
    const secrets = (me.secrets || []).map(x => `<div class="viewerNeg">${first(c.id)}'s secret: seeing ${first(x.with)} (${esc(x.partner_knows || "no")} — does ${first(oid)} know)</div>`)
      .concat((them.secrets || []).map(x => `<div class="viewerNeg">${first(oid)}'s secret: seeing ${first(x.with)} (${esc(x.partner_knows || "no")})</div>`)).join("");
    const sus = [[c.id, me], [oid, them]].filter(([, s]) => (s.suspects || []).length)
      .map(([id, s]) => `<div class="viewerWarn">${first(id)} suspects ${s.suspects.map(first).join(", ")}</div>`).join("");
    const lastLine = last ? `last ${esc(last.date || "")}: ${esc(last.pace || "")}, ${esc(String(last.place || "").replace(/_/g, " "))}`
      + `, ${esc(last.protection || "none")}` + (last.interrupted_by ? `, walked in on by ${first(last.interrupted_by)}` : "")
      + ` — ${first(c.id)} ${(last.satisfaction || {})[c.id] ?? "?"}/10 (${esc(((last.reasons || {})[c.id] || "").replace(/_/g, " "))}),`
      + ` ${first(oid)} ${(last.satisfaction || {})[oid] ?? "?"}/10 (${esc(((last.reasons || {})[oid] || "").replace(/_/g, " "))})` : "nothing on record";
    return `<div class="viewerCard">
      <div class="viewerCardTitle">${first(c.id)} &amp; ${esc(_charName(oid) || oid)} <span style="font-weight:normal;opacity:.8">${esc(r.stage)}${r.arrangement && r.arrangement !== "undefined" ? " · " + esc(r.arrangement) : ""}${r.secret ? " · secret" : ""}${(r.cheats_on || []).length ? " · an affair" : ""}</span></div>
      ${story ? `<details open><summary>Their story</summary>${story}</details>` : ""}
      <table style="font-size:11px;margin-top:4px"><tr><th></th><th>${first(c.id)}</th><th>${first(oid)}</th></tr>${aspects}
        <tr><td>as a lover</td><td>${_scoreBar(me.fulfilment)}</td><td>${_scoreBar(them.fulfilment)}</td></tr>
        <tr><td>jealous now</td><td>${Math.round(100 * (me.jealousy_now || 0))}%</td><td>${Math.round(100 * (them.jealousy_now || 0))}%</td></tr></table>
      <div class="viewerStatRow">Sex: ${recent.length} time${recent.length === 1 ? "" : "s"} in two weeks · ${lastLine}</div>
      ${(r.protection_methods || []).length ? `<div>Protection: ${esc(r.protection_methods.join(", "))}</div>` : ""}
      ${agree}${issues}${exps}${secrets}${sus}
    </div>`;
  });
  const pastLines = past.map(r => {
    const oid = (r.partners || []).find(x => x !== c.id);
    const last = (r.story || []).slice(-1)[0];
    return `<div>${esc(_charName(oid) || oid)} — ${esc(r.stage)}${(r.cheats_on || []).length ? " (an affair)" : ""}`
      + `${last ? `: ${esc(last.date || "")} ${esc(last.text || "")}` : ""}</div>`;
  }).join("");
  const pastBlock = past.length ? `<details><summary>Past (${past.length})</summary>${pastLines}</details>` : "";
  return _section(`Romance${rs.length === 1 ? "" : "s"}${rs.length > 1 ? ` (${rs.length})` : ""}`, cards.join("") + pastBlock);
}

// The larger decisions they're weighing up (backend: systems/pending_choices.py). The score is the chance, each week, that
// they go ahead with it.
function _renderChoicesView(c){
  const esc = _escapeHTML;
  const cards = (c.pending_choices || []).map(x => {
    const last = (x.lists || []).filter(l => l.pros?.length).slice(-1)[0];
    const log = (x.log || []).slice(-4).reverse().map(l => `<div style="font-size:11px;opacity:.75">${esc(_dateTimeAt(l.tick))} · ${l.by > 0 ? "+" : ""}${l.by} · ${esc(l.why)}</div>`).join("");
    return `<div class="viewerCard"><div style="display:flex;justify-content:space-between;gap:8px"><b>${esc(x.what)}</b><span>${Math.round(x.score)}%</span></div>
      <div style="height:6px;border-radius:3px;background:rgba(255,255,255,.1);margin:5px 0"><div style="height:100%;border-radius:3px;background:#58a6ff;width:${Math.min(100, x.score)}%"></div></div>
      <div style="opacity:.65">${esc(x.kind)}${x.why ? ` · ${esc(x.why)}` : ""}</div>
      ${last ? `<div>For: ${esc(last.pros.join("; "))}</div><div>Against: ${esc(last.cons.join("; "))}</div>` : ""}${log}</div>`;
  });
  const made = (c.choices_made || []).slice().reverse().map(m => `<div>${esc(m.what)} <span style="opacity:.6">(${esc(_dateTimeAt(m.tick))})</span></div>`);
  return _section("Weighing up", `<div style="opacity:.6;font-size:11px;margin-bottom:6px">The number is the chance, each week, that they go ahead with it.</div>` + (cards.join("") || _empty("No larger decisions on their mind.")))
    + (made.length ? _section("Decided", made.join("")) : "");
}

function renderPlansTab(c){
  const el = document.getElementById("viewerPlansTab");
  if(!el) return;

  if(_plansLastCharId !== c.id){
    _plansLastCharId = c.id;
    _plansDrilldownDay = null;
  }

  const toggle = `
    <div class="plansViewToggle">
      <button class="plansViewBtn${_plansView === "schedule" ? " active" : ""}" data-plans-view="schedule">Schedule</button>
      <button class="plansViewBtn${_plansView === "expectations" ? " active" : ""}" data-plans-view="expectations">Expectations</button>
      <button class="plansViewBtn${_plansView === "projects" ? " active" : ""}" data-plans-view="projects">Projects</button>
      <button class="plansViewBtn${_plansView === "choices" ? " active" : ""}" data-plans-view="choices">Choices</button>
    </div>`;

  let body;
  if(_plansView === "expectations"){
    body = _renderExpectationsView(c);
  } else if(_plansView === "projects"){
    body = _renderProjectsView(c);
  } else if(_plansView === "choices"){
    body = _renderChoicesView(c);
  } else {
    const week = c.schedule?.week;
    if(!week){
      body = _section("Plans", _empty("No schedule generated for this character yet."));
    } else if(_plansDrilldownDay && week[_plansDrilldownDay]){
      body = _renderScheduleDayDetail(_plansDrilldownDay, week[_plansDrilldownDay]);
    } else {
      body = _renderScheduleWeek(week);
    }
  }

  el.innerHTML = toggle + body;

  el.querySelectorAll("[data-plans-view]").forEach(btn => {
    btn.addEventListener("click", () => {
      _plansView = btn.dataset.plansView;
      _plansDrilldownDay = null;
      renderPlansTab(c);
    });
  });

  el.querySelectorAll("[data-schedule-day]").forEach(row => {
    row.addEventListener("click", () => {
      _plansDrilldownDay = row.dataset.scheduleDay;
      renderPlansTab(c);
    });
  });
  el.querySelector(".scheduleBackBtn")?.addEventListener("click", () => {
    _plansDrilldownDay = null;
    renderPlansTab(c);
  });
}

// =========================================================
// EXPECTATIONS CALENDAR -- same week-grid/day-drilldown shape as the
// schedule view above, but plotting each expectation's real
// window_start_tick/window_end_tick (systems/expectations.py) clipped
// against each day of the current calendar week, color-coded by real
// status (satisfied/missed/pending) rather than a flat activity label.
// Expectations with no real window (window_end_tick still null -- not
// schedule-linked, or the very first period hasn't rolled over yet)
// list separately below the grid rather than being silently dropped.
// =========================================================

function _renderExpectationsView(c){
  const expectations = Object.values(c.expectations || {});
  if(!expectations.length){
    return _section("Expectations", _empty("No expectations tracked for this character yet."));
  }

  const dayTicks = _currentWeekDayTicks();
  if(_plansDrilldownDay && dayTicks && dayTicks[_plansDrilldownDay]){
    return _renderExpectationsDayDetail(_plansDrilldownDay, expectations, dayTicks[_plansDrilldownDay]);
  }
  return _renderExpectationsWeek(expectations, dayTicks);
}

function _renderExpectationsWeek(expectations, dayTicks){
  const windowed = expectations.filter(e => e.window_start_tick != null && e.window_end_tick != null);
  const unwindowed = expectations.filter(e => e.window_start_tick == null || e.window_end_tick == null);

  let rows;
  if(!dayTicks){
    rows = _empty("Calendar not loaded yet.");
  } else {
    rows = SCHEDULE_WEEKDAYS.map(day => {
      const range = dayTicks[day];
      const active = windowed.filter(e => e.window_start_tick < range.endTick && e.window_end_tick > range.startTick);
      const lanes = active.length ? active.map(e => {
        const clippedStart = Math.max(e.window_start_tick, range.startTick);
        const clippedEnd = Math.min(e.window_end_tick, range.endTick);
        const left = Math.max(0, ((clippedStart - range.startTick) / 86400) * 100);
        const width = Math.max(2, Math.min(100 - left, ((clippedEnd - clippedStart) / 86400) * 100));
        const tmpl = definitions.expectation_templates?.[e.template_id];
        const label = _escapeHTML(e.label || tmpl?.label || e.template_id);
        return `<div class="expectCalLane">
          <div class="expectCalBlock" title="${label} (${e.status})"
               style="left:${left}%; width:${width}%; background:${_expectationColorFor(e.status)};"></div>
        </div>`;
      }).join("") : `<div class="expectCalLane expectCalLaneEmpty"></div>`;
      return `
        <div class="expectCalDayRow" data-schedule-day="${day}">
          <div class="scheduleDayLabel">${SCHEDULE_DAY_LABELS[day]}</div>
          <div class="expectCalLanes">${lanes}</div>
        </div>`;
    }).join("");
  }

  const unwindowedLines = unwindowed.map(e => {
    const tmpl = definitions.expectation_templates?.[e.template_id];
    const status = _expectationStatusHtml(e);
    return `<div class="viewerCard">${_escapeHTML(e.label || tmpl?.label || e.template_id)} <span style="opacity:.5">(${e.cadence})</span> — ${status}</div>`;
  }).join("");

  return _section("Expectations — this week (click a day for details)", `
    <div class="scheduleHourAxis"><span>12am</span><span>6am</span><span>12pm</span><span>6pm</span><span>12am</span></div>
    ${rows}
  `) + (unwindowedLines ? _section("Not tied to a daily window", unwindowedLines) : "");
}

function _renderExpectationsDayDetail(day, expectations, range){
  const active = expectations.filter(e =>
    e.window_start_tick != null && e.window_end_tick != null
    && e.window_start_tick < range.endTick && e.window_end_tick > range.startTick
  );

  const rows = active.length ? active.map(e => {
    const tmpl = definitions.expectation_templates?.[e.template_id];
    const startProj = _lastCalendar && _lastCalendarWorldTick != null
      ? _projectCalendarForward(_lastCalendar, e.window_start_tick - _lastCalendarWorldTick) : null;
    const endProj = _lastCalendar && _lastCalendarWorldTick != null
      ? _projectCalendarForward(_lastCalendar, e.window_end_tick - _lastCalendarWorldTick) : null;
    const timeLabel = startProj && endProj
      ? `${String(startProj.hour).padStart(2, "0")}:${String(startProj.minute).padStart(2, "0")}–${String(endProj.hour).padStart(2, "0")}:${String(endProj.minute).padStart(2, "0")}`
      : "";
    const detail = e.status === "missed" ? `, missed ${e.missed_count || 0}x`
      : e.status === "satisfied" ? `, streak ${e.streak || 0}` : "";
    return `
    <div class="scheduleDetailRow">
      <div class="scheduleDetailSwatch" style="background:${_expectationColorFor(e.status)};"></div>
      <div class="scheduleDetailTime">${timeLabel}</div>
      <div>${_escapeHTML(e.label || tmpl?.label || e.template_id)} <span style="opacity:.5">(${e.cadence}, ${e.status}${detail})</span></div>
    </div>`;
  }).join("") : _empty("No expectation windows this day.");

  return `
    <div class="viewerSection">
      <div class="scheduleDayDetailHeader">
        <div class="viewerSectionTitle" style="margin:0;">${SCHEDULE_DAY_LABELS[day]} — expectations</div>
        <button class="scheduleBackBtn">← Week</button>
      </div>
      ${rows}
    </div>
  `;
}

function _renderScheduleWeek(week){
  const rows = SCHEDULE_WEEKDAYS.map(day => {
    const segments = _scheduleBarSegments(week[day]);
    const bar = segments.map(seg => `
      <div class="scheduleBlock" title="${_escapeHTML(seg.label || seg.activity)} ${seg.start}-${seg.end}"
           style="left:${seg.left}%; width:${seg.width}%; background:${_scheduleColorFor(seg.activity)};"></div>
    `).join("");
    return `
      <div class="scheduleDayRow" data-schedule-day="${day}">
        <div class="scheduleDayLabel">${SCHEDULE_DAY_LABELS[day]}</div>
        <div class="scheduleBar">${bar}</div>
      </div>
    `;
  }).join("");

  return _section("Plans — this week (click a day for details)", `
    <div class="scheduleHourAxis"><span>12am</span><span>6am</span><span>12pm</span><span>6pm</span><span>12am</span></div>
    ${rows}
  `);
}

function _renderScheduleDayDetail(day, blocks){
  const segments = _scheduleBarSegments(blocks);
  const bar = segments.map(seg => `
    <div class="scheduleBlock" title="${_escapeHTML(seg.label || seg.activity)} ${seg.start}-${seg.end}"
         style="left:${seg.left}%; width:${seg.width}%; background:${_scheduleColorFor(seg.activity)};"></div>
  `).join("");

  // Per the user's explicit ask: a block that's already passed today
  // gets a plain checkmark next to it -- no color changes, colors stay
  // exactly as they are. Only meaningful when viewing TODAY's own day
  // (an arbitrary other day in the week has no "current time" to
  // compare against).
  const isToday = _lastCalendar && day === (_lastCalendar.weekday || "").toLowerCase();
  const nowMinutes = isToday && _lastCalendarWorldTick != null && _worldState.tick != null
    ? (() => {
        const proj = _projectCalendarForward(_lastCalendar, _worldState.tick - _lastCalendarWorldTick);
        return proj ? proj.hour * 60 + proj.minute : null;
      })()
    : null;

  const sorted = [...(blocks || [])].sort((a, b) => _scheduleMinutes(a.start) - _scheduleMinutes(b.start));
  const detailRows = sorted.map(b => {
    const completed = nowMinutes != null && _scheduleMinutes(b.end) <= nowMinutes;
    return `
    <div class="scheduleDetailRow">
      <div class="scheduleDetailSwatch" style="background:${_scheduleColorFor(b.activity)};"></div>
      <div class="scheduleDetailTime">${b.start}–${b.end}</div>
      <div>${_escapeHTML(b.label || (b.activity || "").replace(/_/g, " "))}${b.source ? ` <span style="opacity:.5">(${b.source})</span>` : ""}${completed ? ' <span title="Already happened today">✓</span>' : ""}</div>
    </div>
  `;
  }).join("") || _empty("No blocks scheduled this day.");

  return `
    <div class="viewerSection">
      <div class="scheduleDayDetailHeader">
        <div class="viewerSectionTitle" style="margin:0;">${SCHEDULE_DAY_LABELS[day]} — full day</div>
        <button class="scheduleBackBtn">← Week</button>
      </div>
      <div class="scheduleHourAxis"><span>12am</span><span>6am</span><span>12pm</span><span>6pm</span><span>12am</span></div>
      <div class="scheduleBar scheduleBarLarge" style="margin-bottom:10px;">${bar}</div>
      ${detailRows}
    </div>
  `;
}

// GET /api/finances/{id} -- bank balance / total debt / weekly debt cost,
// none of which is part of the WS snapshot/delta payload (see api/
// finances.py's own docstring for why). renderLifeTab() can be re-invoked
// on every WS update while the Life tab is open, so results are cached
// per character for a few seconds rather than re-fetched on every call.
const _financesCache = {};   // characterId -> { data, fetchedAt }
const FINANCES_CACHE_MS = 5000;

async function _fetchCharacterFinances(characterId){
  const cached = _financesCache[characterId];
  const now = Date.now();
  if(cached && now - cached.fetchedAt < FINANCES_CACHE_MS){
    return cached.data;
  }
  try{
    const res = await fetch(`/api/finances/${encodeURIComponent(characterId)}?sim_id=default`);
    const data = await res.json();
    if(data.ok){
      _financesCache[characterId] = { data, fetchedAt: now };
      return data;
    }
  } catch(e){ /* network hiccup -- fall through to stale cache below */ }
  return cached?.data || null;
}

// GET /api/dependents/{id} -- each real c.dependents entry resolved into
// a real whereabouts summary (see api/dependents.py's own docstring).
// Same cached-fetch-and-patch shape as _fetchCharacterFinances above.
const _dependentsCache = {};   // characterId -> { data, fetchedAt }
const DEPENDENTS_CACHE_MS = 5000;

async function _fetchCharacterDependents(characterId){
  const cached = _dependentsCache[characterId];
  const now = Date.now();
  if(cached && now - cached.fetchedAt < DEPENDENTS_CACHE_MS){
    return cached.data;
  }
  try{
    const res = await fetch(`/api/dependents/${encodeURIComponent(characterId)}?sim_id=default`);
    const data = await res.json();
    if(data.ok){
      _dependentsCache[characterId] = { data, fetchedAt: now };
      return data;
    }
  } catch(e){ /* network hiccup -- fall through to stale cache below */ }
  return cached?.data || null;
}

function renderLifeTab(c){
  const el = document.getElementById("viewerLifeTab");
  if(!el) return;

  const sections = [];

  // -- Career --
  const jobTemplates = definitions.job_templates || {};
  const jobTmpl = jobTemplates[c.job_template_id];
  const careerLines = [];
  const jobLabel = jobTmpl?.name || c.profession || c.occupation;
  if(jobLabel) careerLines.push(`${jobLabel}${jobTmpl?.illegal ? " <span class=\"viewerWarn\">(illegal)</span>" : ""}`);
  else careerLines.push("Unemployed");
  if(c.hourly_wage != null) careerLines.push(`$${c.hourly_wage}/hr`);
  if(c.criminal_standing > 0) careerLines.push(`criminal standing ${c.criminal_standing.toFixed(1)}`);
  if(c.corruption > 0) careerLines.push(`corruption ${c.corruption.toFixed(1)}`);
  sections.push(_section("Career", `<div class="viewerStatRow">${careerLines.join(" · ")}</div>`));

  // -- Education --
  const eduLabels = {
    none: "No formal education", none_completed: "No formal education",
    preschool: "Preschool", primary: "Primary school", middle_school: "Middle school",
    high_school: "High school", trade_school: "Trade school", certificate: "Certificate",
    associate: "Associate degree", bachelor: "Bachelor's degree", master: "Master's degree",
    doctorate: "Doctorate", professional: "Professional degree (JD/MD/...)",
  };
  if(c.education){
    const eduLines = [eduLabels[c.education] || c.education];
    if(c.field_of_study) eduLines.push(`in ${c.field_of_study}`);
    if(c.current_school) eduLines.push(`currently attending ${c.current_school}`);
    sections.push(_section("Education", `<div class="viewerStatRow">${eduLines.join(" · ")}</div>`));
  }

  // -- Work history --
  const workHistory = c.work_history || [];
  if(workHistory.length){
    const lines = workHistory.map(w => {
      const years = w.years != null ? `${w.years}y` : "";
      const reason = w.reason_left ? w.reason_left.replace(/_/g, " ") : "";
      return `<div class="viewerCard">${w.title || w.job_template_id}${w.industry ? ` — ${w.industry}` : ""}
        <div style="opacity:.7">${[years, reason].filter(Boolean).join(" · ")}</div></div>`;
    });
    sections.push(_section(`Work History (${workHistory.length})`, lines.join("")));
  }
  const industryExp = Object.entries(c.industry_experience || {});
  if(industryExp.length){
    const lines = industryExp
      .sort((a, b) => b[1] - a[1])
      .map(([industry, ticks]) => `${industry} (${(ticks / (365 * 86400)).toFixed(1)} years)`);
    sections.push(_section("Industry Experience", `<div class="viewerStatRow">${lines.join(" · ")}</div>`));
  }
  if(c.job_search_attempts > 0){
    sections.push(_section("Job Search", `<div class="viewerStatRow">${c.job_search_attempts} application${c.job_search_attempts===1?"":"s"} sent without an interview yet</div>`));
  }

  const factions = c.faction_memberships || [];
  if(factions.length){
    const lines = factions.map(f => `<div class="viewerCard">${f.role || "member"} — ${f.faction_id || f.id || ""}</div>`);
    sections.push(_section("Factions", lines.join("")));
  }

  // -- Finances (moved from Status) --
  // Bank balance / total debt / weekly debt cost live in world["banks"]
  // and household["loans"] -- neither is part of the WS snapshot/delta
  // payload (both non-spatial, not viewport data) -- so those three
  // fields are fetched separately via GET /api/finances/{id} and patched
  // into #lifeFinancesExtra once they arrive, rather than blocking this
  // synchronous render. Everything already present on the character
  // (wallet cash, credit score, credit card debt, tax debt) still renders
  // immediately below, unchanged.
  const wallet = (c.inventory || []).find(i => i.object_type === "wallet");
  const financeLines = [];
  const cash = wallet?.states?.cash ?? wallet?.cash;
  if(cash != null) financeLines.push(`$${Math.round(cash)} cash`);
  if(c.credit_score != null) financeLines.push(`credit score ${c.credit_score}`);
  if(c.government_debt > 0) financeLines.push(`<span class="viewerWarn">$${Math.round(c.government_debt)} owed in taxes</span>`);
  const walletItems = wallet?.items || [];
  const creditCards = walletItems.filter(i => i.object_type === "credit_card");
  for(const card of creditCards){
    financeLines.push(`${card.provider} credit card: $${Math.round(card.current_debt || 0)} / $${Math.round(card.max_credit || 0)}`);
  }
  sections.push(_section("Finances", `
    ${financeLines.length ? `<div class="viewerStatRow">${financeLines.join(" · ")}</div>` : _empty("No financial data.")}
    <div id="lifeFinancesExtra" data-character-id="${c.id}">${_empty("Loading bank/debt details...")}</div>
  `));
  _fetchCharacterFinances(c.id).then(data => {
    const extraEl = document.getElementById("lifeFinancesExtra");
    // Guard against a fetch resolving after the tab moved to a different
    // character (or closed) -- only patch in data for whoever's still
    // actually shown.
    if(!extraEl || extraEl.dataset.characterId !== c.id) return;
    if(!data){ extraEl.innerHTML = ""; return; }
    const lines = [];
    for(const acct of data.bank_accounts || []){
      if(acct.balance != null) lines.push(`${acct.bank}: $${Math.round(acct.balance)}`);
    }
    for(const loan of data.loans || []){
      lines.push(`${(loan.kind || "loan").replace(/_/g, " ")} (${loan.provider || ""}): $${Math.round(loan.balance)} balance · ${loan.rate_pct}% APR`);
      lines.push(`&nbsp;&nbsp;$${loan.weekly_principal.toFixed(2)}/week principal + $${loan.weekly_interest.toFixed(2)}/week interest = $${loan.weekly_payment.toFixed(2)}/week`);
    }
    if(data.total_debt > 0) lines.push(`<span class="viewerWarn">Total debt: $${Math.round(data.total_debt)}</span>`);
    if(data.weekly_debt_cost > 0) lines.push(`$${data.weekly_debt_cost.toFixed(2)}/week household debt cost`);
    extraEl.innerHTML = lines.length ? lines.join("<br>") : "";
  });

  // -- Household / family --
  const householdLines = [];
  if(c.household_id) householdLines.push(`Household: ${c.household_id}`);
  if(c.family_role) householdLines.push(`Family role: ${c.family_role}`);
  sections.push(_section("Household", householdLines.length ? householdLines.join("<br>") : _empty("No household.")));

  // -- Dependents --
  // c.dependents (systems/child_care.py::_sync_dependents) is a real,
  // priority-ordered (youngest/least-capable first) list of ids already
  // on the character over the WS snapshot -- but the resolved whereabouts
  // summary (last contact, current caretaker, expected activity, ...)
  // needs cross-character lookups the frontend shouldn't re-derive, so
  // it's fetched separately via GET /api/dependents/{id} and patched in,
  // same shape as the Finances section above.
  if((c.dependents || []).length){
    sections.push(_section(`Dependents (${c.dependents.length})`, `
      <div id="lifeDependentsExtra" data-character-id="${c.id}">${_empty("Loading dependents...")}</div>
    `));
    _fetchCharacterDependents(c.id).then(data => {
      const extraEl = document.getElementById("lifeDependentsExtra");
      if(!extraEl || extraEl.dataset.characterId !== c.id) return;
      const deps = data?.dependents || [];
      if(!deps.length){ extraEl.innerHTML = _empty("No dependents."); return; }

      const cards = deps.map(d => {
        const loc = d.last_known_location || {};
        const locLine = loc.status === "away"
          ? `Away — ${(loc.reason || "unknown").replace(/_/g, " ")}`
          : `At (${Math.round(loc.x)}, ${Math.round(loc.y)})`;

        const contactLine = d.last_contact
          ? `Last contact: ${d.last_contact.medium.replace(/_/g, " ")}, ${_dateTimeAt(d.last_contact.tick)}`
          : `Last contact: none on record`;

        const lines = [locLine, contactLine];
        if(d.expected_activity) lines.push(`Expected: ${d.expected_activity.replace(/_/g, " ")}`);
        if(d.current_caretaker) lines.push(`Currently with: ${d.current_caretaker}`);
        if(d.announced_departure === false) lines.push(`<span class="viewerWarn">Left without announcing departure</span>`);
        if(!d.expected_home_today) lines.push(`<span class="viewerWarn">Not expected home today</span>`);
        else if(d.expected_return_tick != null) lines.push(`Expected back around ${_dateTimeAt(d.expected_return_tick)}`);

        return `
          <div class="viewerCard">
            <div class="viewerCardTitle">${d.name}${d.age != null ? ` (${d.age})` : ""}</div>
            <div style="opacity:.7">${lines.join("<br>")}</div>
          </div>`;
      });
      extraEl.innerHTML = cards.join("");
    });
  }

  const expectationTemplates = definitions.expectation_templates || {};
  const expectations = Object.values(c.expectations || {});
  if(expectations.length){
    const lines = expectations.map(e => {
      const tmpl = expectationTemplates[e.template_id];
      const status = _expectationStatusHtml(e);
      return `<div class="viewerCard">${_escapeHTML(e.label || tmpl?.label || e.template_id)} — ${status}</div>`;
    });
    sections.push(_section("Expectations", lines.join("")));
  }

  // -- Household vehicles --
  const vehicles = (_worldState.props || []).filter(p => p.vehicle_class && p.household_id === c.household_id);
  if(vehicles.length){
    const lines = vehicles.map(v => {
      const owner = v.owner_id ? _charName(v.owner_id) : null;
      return `
        <div class="viewerCard">
          <div class="viewerCardTitle">${v.name}${v.model_name ? ` (${v.model_name})` : ""}</div>
          <div style="opacity:.7">${v.condition}${owner ? ` · owned by ${owner}` : ""}${!v.is_legal ? ` · <span class="viewerNeg">unregistered</span>` : ""}</div>
        </div>`;
    });
    sections.push(_section(`Vehicles (${vehicles.length})`, lines.join("")));
  }

  // -- Grievances --
  const grievances = c.grievances || [];
  if(grievances.length){
    const byTarget = {};
    for(const g of grievances){
      byTarget[g.caused_by] = (byTarget[g.caused_by] || 0) + (g.weight || 0);
    }
    const lines = Object.entries(byTarget).map(([targetId, weight]) => `
      <div class="viewerCard">
        Against ${_charName(targetId) || targetId}: <span class="viewerNeg">${weight.toFixed(1)}</span>
      </div>`);
    sections.push(_section(`Grievances (${grievances.length})`, lines.join("")));
  }

  el.innerHTML = sections.join("");
}

// =========================================================
// WORK TAB -- work-shift summaries (kind==="work_beat" memories),
// workplace contacts/reputation, hire date, boss/recruiter, full
// contract details, and the chosen career-ladder path. Blurred/
// unclickable in #viewerTabs when the character has no job (see the
// tab-disable pass inside this function and the click-handler guard
// below).
// =========================================================

let _workSummaryCount = 2;

function renderWorkTab(c){
  const btn = document.getElementById("viewerWorkTabBtn");
  const el = document.getElementById("viewerWorkTab");
  if(!el) return;

  const contract = c.employment_contract;
  const employed = !!(c.employed && contract);

  if(btn){
    btn.classList.toggle("disabled", !employed);
    // If the currently-employed tab just became unemployed while it was
    // the active one, fall back to Status rather than leaving a blurred,
    // unclickable panel showing.
    if(!employed && btn.classList.contains("active")){
      btn.classList.remove("active");
      document.querySelector('.viewerTabBtn[data-tab="status"]')?.classList.add("active");
      document.getElementById("viewerWorkTab")?.classList.add("hidden");
      document.getElementById("viewerSelection")?.classList.remove("hidden");
    }
  }

  if(!employed){
    el.innerHTML = _empty("Not currently employed.");
    return;
  }

  const sections = [];
  const tick = _worldState.tick || 0;

  // -- Recent work-shift summaries --
  const workBeats = (c.memories || [])
    .filter(m => m.kind === "work_beat")
    .sort((a, b) => (b.tick || 0) - (a.tick || 0));
  const countControl = `
    <div class="viewerStatRow" style="justify-content:flex-end; gap:6px; align-items:center;">
      <span style="opacity:.6;">Show</span>
      <input type="number" id="workSummaryCountInput" min="1" max="50" value="${_workSummaryCount}" style="width:48px;">
      <span style="opacity:.6;">summaries</span>
    </div>`;
  const beatLines = workBeats.slice(0, _workSummaryCount).map(m => {
    const stamp = _formatMemoryTimestamp(m.tick);
    return `
      <div class="viewerCard">
        ${stamp ? `<div style="opacity:.6">${stamp}</div>` : ""}
        ${m.text || m.detail || ""}
      </div>`;
  }).join("") || _empty("No work-shift summaries yet.");
  sections.push(_section(`Recent Work Summaries (${workBeats.length})`, countControl + beatLines));

  // -- Workplace contacts / reputation --
  const contactIds = c.workplace_contact_ids || [];
  if(contactIds.length){
    const rows = contactIds.map(id => {
      const contact = _worldState.characters?.[id];
      const rel = (c.relationships || {})[id] || {};
      const name = contact?.name || _charName(id);
      const role = contact?.role || "colleague";
      const rep = rel.workplace_reputation != null ? _signed(rel.workplace_reputation, 0) : "0";
      const dep = rel.workplace_dependency != null ? rel.workplace_dependency.toFixed(0) : "0";
      return `<div class="viewerCard">${name} <span style="opacity:.6">(${role})</span>
        <div style="opacity:.7">reputation ${rep} · dependency ${dep}</div></div>`;
    });
    sections.push(_section(`Workplace Contacts (${contactIds.length})`, rows.join("")));
  }

  // -- Hire date / boss / recruiter --
  const hireLines = [];
  const hireStamp = _formatMemoryTimestamp(contract.signed_tick);
  if(hireStamp) hireLines.push(`Hired: ${hireStamp}`);
  if(contract.signed_tick != null){
    const daysSince = Math.max(0, Math.floor((tick - contract.signed_tick) / 86400));
    hireLines.push(`${daysSince} day${daysSince === 1 ? "" : "s"} since hire`);
  }
  const company = _worldState.companies?.[contract.company_id] || {};
  const bossName = company.boss_id ? _charName(company.boss_id) : null;
  if(bossName) hireLines.push(`Boss: ${bossName}`);
  const recruiterName = contract.recruiter_id ? _charName(contract.recruiter_id) : null;
  if(recruiterName) hireLines.push(`Hired by (recruiter): ${recruiterName}`);
  sections.push(_section("Hiring", hireLines.length ? hireLines.join("<br>") : _empty("No hiring data.")));

  // -- Contract details --
  const contractLines = [];
  if(contract.hourly_wage != null) contractLines.push(`$${contract.hourly_wage}/hr`);
  if(contract.salary != null) contractLines.push(`$${Math.round(contract.salary)}/yr salary`);
  if(contract.projected_raise_per_year_pct != null) contractLines.push(`~${contract.projected_raise_per_year_pct}%/yr projected raise`);
  if(contract.hours_per_week != null) contractLines.push(`${contract.hours_per_week} hrs/week`);
  if(contract.work_hours) contractLines.push(`Hours: ${contract.work_hours[0]}:00 – ${contract.work_hours[1]}:00`);
  if(contract.work_days) contractLines.push(`Days: ${contract.work_days.map(d => SCHEDULE_DAY_LABELS[SCHEDULE_WEEKDAYS[d - 1]] || d).join(", ")}`);

  const respLines = [];
  for(const r of contract.employee_responsibilities || []){
    respLines.push(`<div class="viewerCard">You: ${r.label} <span style="opacity:.6">(${r.cadence})</span></div>`);
  }
  for(const r of contract.employer_responsibilities || []){
    respLines.push(`<div class="viewerCard">Employer: ${r.label} <span style="opacity:.6">(${r.cadence})</span></div>`);
  }

  const clauseLines = Object.entries(contract.conditional_clauses || {}).map(([id, cl]) => `
    <div class="viewerCard">
      <div class="viewerCardTitle">${(cl.description || id)}</div>
      <div style="opacity:.7">${cl.trigger_mode || ""}${cl.triggered ? " · <span class=\"viewerNeg\">triggered</span>" : ""}</div>
    </div>`);

  sections.push(_section("Contract Details", `
    ${contractLines.length ? `<div class="viewerStatRow">${contractLines.join(" · ")}</div>` : ""}
    ${respLines.join("")}
    ${clauseLines.join("")}
  `));

  // -- Career path --
  const progress = c.career_progress;
  if(progress && progress.title){
    const companyLadder = (_worldState.companies?.[progress.company_id] || {}).career_ladder || {};
    const levelData = (companyLadder[progress.title] || {})[progress.ambition] || {};
    const required = levelData.hours_required;
    const worked = progress.hours_worked || 0;
    const progressLine = required
      ? `${worked.toFixed(1)} / ${required} hours toward ${progress.title} (${progress.ambition} ambition)`
      : `${worked.toFixed(1)} hours toward ${progress.title} (${progress.ambition} ambition)`;
    sections.push(_section("Career Path", `<div class="viewerStatRow">${progressLine}</div>`));
  } else {
    sections.push(_section("Career Path", _empty("No active career goal.")));
  }

  el.innerHTML = sections.join("");
}

document.getElementById("viewerWorkTab")?.addEventListener("change", (e) => {
  if(e.target.id !== "workSummaryCountInput") return;
  const val = Math.max(1, Math.min(50, Number(e.target.value) || 2));
  _workSummaryCount = val;
  const c = _worldState.characters?.[selectedCharacterId];
  if(c) renderWorkTab(c);
});

// =========================================================
// HABITS TAB -- interests (c.values, the 12 VALUE_CATEGORIES importance/
// conform weights) and hobbies (c.hobbies, resolved against definitions.
// hobby_templates), plus supported sports teams as a natural hobby
// extension. All real, already-generated data with no Inspector display
// anywhere before this tab.
// =========================================================

const VALUE_CATEGORY_LABELS = {
  family: "Family", friends: "Friends", work: "Work", leisure: "Leisure",
  education: "Education", romance: "Romance", children: "Children",
  religion: "Religion", politics: "Politics", community: "Community",
  solidarity: "Solidarity", traditions: "Traditions",
};

function renderHabitsTab(c){
  const el = document.getElementById("viewerHabitsTab");
  if(!el) return;

  const sections = [];

  // -- Interests (c.values) --
  const values = c.values || {};
  const valueEntries = Object.entries(values)
    .map(([cat, v]) => ({ cat, importance: v?.importance ?? 0, conform: v?.conform }))
    .sort((a, b) => b.importance - a.importance);
  if(valueEntries.length){
    const lines = valueEntries.map(({ cat, importance, conform }) => {
      const pct = Math.round(importance * 100);
      const label = VALUE_CATEGORY_LABELS[cat] || cat;
      const conformNote = conform === true ? "mainstream view"
        : conform === false ? "non-conformist view" : "";
      return `
        <div class="viewerStatRow" style="justify-content:space-between; gap:8px;">
          <span>${label}</span>
          <span style="opacity:.75">${pct}%${conformNote ? ` · ${conformNote}` : ""}</span>
        </div>`;
    });
    sections.push(_section("Interests", lines.join("")));
  } else {
    sections.push(_section("Interests", _empty("No interest data.")));
  }

  // -- Hobbies (c.hobbies -> definitions.hobby_templates) --
  const hobbyTemplates = definitions.hobby_templates || {};
  const hobbies = c.hobbies || [];
  if(hobbies.length){
    const lines = hobbies.map(hid => {
      const tmpl = hobbyTemplates[hid];
      const name = tmpl?.name || hid;
      const category = tmpl?.category ? ` <span style="opacity:.6">(${tmpl.category})</span>` : "";
      return `<div class="viewerCard">${name}${category}</div>`;
    });
    sections.push(_section(`Hobbies (${hobbies.length})`, lines.join("")));
  } else {
    sections.push(_section("Hobbies", _empty("No hobbies picked up yet.")));
  }

  // -- Sports fandom (supported pro teams) --
  const sportsTeams = definitions.sports_teams || {};
  const supported = Object.entries(c.supported_teams || {});
  if(supported.length){
    const lines = supported.map(([sport, teamId]) => {
      const team = sportsTeams[teamId];
      const teamName = team ? `${team.city ? team.city + " " : ""}${team.name || teamId}` : teamId;
      return `<div class="viewerStatRow">${sport}: supports the ${teamName}</div>`;
    });
    sections.push(_section("Sports Fandom", lines.join("")));
  }

  el.innerHTML = sections.join("");
}

// =========================================================
// SKILLS TAB -- c.skills (flat list, skill_templates registry -- empty
// content today, confirmed via a live defs check, so this reliably
// shows "none" rather than being broken), c.natural_talents (flat list,
// natural_talents_registry), and c.abilities (the real D100 skill-check
// engine's per-character progress, systems/abilities.py -- level/
// successes/attempts per ability, resolved against ability_templates
// for a display title and next-level threshold).
// =========================================================

function renderSkillsTab(c){
  const el = document.getElementById("viewerSkillsTab");
  if(!el) return;

  const sections = [];

  const skills = c.skills || [];
  const skillLines = skills.map(s => `<div class="viewerCard">${String(s).replace(/_/g, " ")}</div>`);
  sections.push(_section(`Skills (${skills.length})`, skillLines.join("") || _empty("No skills yet.")));

  const talents = c.natural_talents || [];
  const talentLines = talents.map(t => `<div class="viewerCard">${String(t).replace(/_/g, " ")}</div>`);
  sections.push(_section(`Natural Talents (${talents.length})`, talentLines.join("") || _empty("No natural talents.")));

  const abilityTemplates = definitions.ability_templates || {};
  const abilities = Object.entries(c.abilities || {});
  if(abilities.length){
    const lines = abilities.map(([id, entry]) => {
      const tmpl = abilityTemplates[id];
      const name = tmpl?.name || id;
      const levels = tmpl?.proficiency_levels || [];
      const levelIdx = levels.findIndex(l => l.level === entry.level);
      const levelInfo = levels[levelIdx];
      const title = levelInfo?.title || entry.level || "";
      const nextInfo = levels[levelIdx + 1];
      const progress = levelInfo?.successes_to_next != null
        ? ` — ${entry.successes || 0} / ${levelInfo.successes_to_next} to ${nextInfo ? nextInfo.title : "next level"}`
        : " — max level";
      return `<div class="viewerCard">${name}: <b>${title}</b>${progress}
        <div style="opacity:.6">${entry.attempts || 0} attempts</div></div>`;
    });
    sections.push(_section(`Abilities (${abilities.length})`, lines.join("")));
  } else {
    sections.push(_section("Abilities", _empty("No ability progress yet.")));
  }

  el.innerHTML = sections.join("");
}

// Effect-icon row (disease-schema-overhaul round, frontend Round 7) --
// always visible under #viewerTabs regardless of active tab, per spec.
// One icon per active disease (definitions.icon_templates via physical_
// health_templates[key].icon) plus one per active hazard instance that
// carries expires_tick (health_state.body_parts[*].hazards / systemic_
// hazards, mirrored at onset by health.py::_tick_disease_symptom).
// Tooltips reuse the native title= pattern BADGE_CHANNELS already
// established (main.js's only tooltip mechanism) -- no new hover component.
function renderEffectIconRow(c){
  const rowEl = document.getElementById("viewerEffectIcons");
  if(!rowEl) return;

  const iconTemplates = definitions.icon_templates || {};
  const phTemplates = definitions.physical_health_templates || {};
  const hazardTemplates = definitions.health_hazard_templates || {};
  const tick = _worldState.tick || 0;

  const icons = [];

  for(const condKey of (c?.physical_health || [])){
    const tmpl = phTemplates[condKey];
    if(!tmpl) continue;
    const icon = iconTemplates[tmpl.icon];
    const emoji = icon?.emoji || "❓";
    const title = tmpl.description ? `${tmpl.name}: ${tmpl.description}` : (tmpl.name || condKey);
    icons.push({ emoji, title });
  }

  const hs = c?.health_state || {};
  const hazardInstances = [];
  for(const bp of Object.values(hs.body_parts || {})){
    for(const [key, hz] of Object.entries(bp?.hazards || {})){
      hazardInstances.push([key, hz]);
    }
  }
  for(const [key, hz] of Object.entries(hs.systemic_hazards || {})){
    hazardInstances.push([key, hz]);
  }

  for(const [key, hz] of hazardInstances){
    const tmpl = hazardTemplates[key];
    if(!tmpl) continue;
    const icon = iconTemplates[tmpl.icon];
    const emoji = icon?.emoji || "⚠️";
    let title = tmpl.description ? `${tmpl.name}: ${tmpl.description}` : (tmpl.name || key);
    if(hz.expires_tick != null){
      const remain = hz.expires_tick - tick;
      title += remain > 0 ? ` (${Math.max(1, Math.round(remain / 60))}m remaining)` : " (resolving)";
    }
    icons.push({ emoji, title });
  }

  rowEl.innerHTML = icons
    .map(({ emoji, title }) => `<span class="effectIcon" title="${title.replace(/"/g, "&quot;")}">${emoji}</span>`)
    .join("");
}

// Per-bodypart damage diagram (per-bodypart damage/health/disease rework,
// Round 7) -- colors the inline SVG humanoid in index.html by each part's
// severity_level, then lists hazards/functional-status per part below it,
// plus active diseases + whatever symptom is currently felt
// (health_state.body_parts / c.physical_health, both forwarded unfiltered
// by the server same as every other character field). Called from
// renderCharacterInspector() so it stays live on every WS delta exactly
// like the rest of the Inspector, regardless of whether the Body tab is
// the one currently visible.
const _BODY_PART_NAMES = [
  "head", "neck", "chest", "abdomen", "pelvis",
  "left_arm", "right_arm", "left_leg", "right_leg",
];
const _SEVERITY_COLORS = {
  null:     "#2e5", // no damage
  low:      "#dd4",
  medium:   "#e80",
  severe:   "#d33",
};

// Physical appearance (c.body_features -- the real, populated source;
// c.appearance is a separate, confirmed-dead field, always initialized
// to null and never actually written anywhere) + demographics. Neither
// had anywhere to show before this.
const BUILD_LABELS = {
  slim: "Slim", average: "Average", athletic: "Athletic",
  stocky: "Stocky", heavy: "Heavy",
};

const VISIBLE_PHYSICAL_TRAITS = new Set(["obese", "fat", "chubby", "skinny", "slim", "thin", "underweight", "dwarf", "albinism",
  "extremely_pale", "very_dark_complexion", "very_hairy", "hairless", "large_mole", "large_feet", "small_feet", "extra_teeth",
  "sixth_finger", "tough", "natural_athlete"]);

function renderAppearanceBlock(c){
  const el = document.getElementById("bodyTabAppearance");
  if(!el) return;

  const bf = c.body_features || {};
  const appearanceBits = [];
  if(bf.height_cm != null) appearanceBits.push(`${bf.height_cm} cm`);
  if(bf.build) appearanceBits.push(BUILD_LABELS[bf.build] || bf.build);
  if(c.current_hairstyle) appearanceBits.push(`${c.current_hairstyle.replace(/_/g, " ")} hair`);
  // Fertility-signal fields (female/intersex only) -- real data, just
  // narrower in scope than a general appearance model.
  for(const field of ["breast_size", "hip_ratio", "thigh_build"]){
    if(bf[field]) appearanceBits.push(bf[field].replace(/_/g, " "));
  }
  // hair_color/eye_color/clothing_style (c.appearance) are always null
  // today -- nothing in the backend ever assigns them -- so they're
  // deliberately left out rather than always showing "not set".

  if(c.skin_tone) appearanceBits.push(`${c.skin_tone} skin`);

  // Physical traits: what others can see of them, and what only shows from the inside (hearing, stamina, how they sleep...).
  const physTmpl = definitions.physical_trait_templates || {};
  const label = t => { const d = physTmpl[t]; return `<span title="${_escapeHTML(d?.description || "")}">${_escapeHTML((d?.name || t.replace(/_/g, " ")).toLowerCase())}</span>`; };
  const phys = c.physical_traits || [];
  const seen = phys.filter(t => VISIBLE_PHYSICAL_TRAITS.has(t)), unseen = phys.filter(t => !VISIBLE_PHYSICAL_TRAITS.has(t));

  const demographicsBits = [];
  if(c.gender_identity) demographicsBits.push(c.gender_identity.replace(/_/g, " "));
  if(c.sexual_orientation && (c.age ?? 18) >= 13) demographicsBits.push(c.sexual_orientation.replace(/_/g, " "));
  if(c.ssn) demographicsBits.push(`SSN ${c.ssn}`);

  const lines = [];
  if(appearanceBits.length) lines.push(`<div class="viewerStatRow">${appearanceBits.join(" · ")}</div>`);
  lines.push(`<div class="viewerStatRow">Others see: ${seen.map(label).join(", ") || "nothing out of the ordinary"}</div>`);
  if(unseen.length) lines.push(`<div class="viewerStatRow">Doesn't show: ${unseen.map(label).join(", ")}</div>`);
  if(c.vision){
    const glasses = c.glasses?.owned ? " (with glasses)" : (c.vision === "impaired" ? " (no glasses)" : "");
    lines.push(`<div class="viewerStatRow">Vision: ${_escapeHTML(c.vision)}${glasses}</div>`);
  }
  if(demographicsBits.length) lines.push(`<div class="viewerStatRow" style="opacity:.8">${demographicsBits.join(" · ")}</div>`);
  el.innerHTML = lines.join("") || "";
}

function renderBodyTab(c){
  const svgRoot = document.querySelector("#viewerBodyTab svg");
  const summaryEl = document.getElementById("bodyTabSummary");
  const rowsEl = document.getElementById("bodyTabRows");
  const diseaseEl = document.getElementById("bodyTabDiseases");
  if(!svgRoot || !summaryEl || !rowsEl || !diseaseEl) return;

  renderAppearanceBlock(c);

  const hs = c?.health_state || {};
  const bodyParts = hs.body_parts || {};

  for(const part of _BODY_PART_NAMES){
    const shape = document.getElementById(`bodypart-${part}`);
    if(!shape) continue;
    const bp = bodyParts[part];
    const color = _SEVERITY_COLORS[bp?.severity_level] || _SEVERITY_COLORS[null];
    shape.setAttribute("fill", color);
  }

  const summaryBits = [];

  // Per the user's explicit ask: body.sickness (a plain 0-100 severity
  // float -- weather exposure, general illness accumulation, ...) and
  // cold_exposure/heat_exposure (systems/weather.py) were both real,
  // live-tracked stats with NOTHING showing them anywhere on this tab --
  // confirmed live (a character sat at sickness=50 with the tab reading
  // "No injuries.", nothing else). Distinct from the "Diseases:" line
  // below, which only ever covers c.physical_health's discrete named
  // conditions (borrelia, nerve_damage, ...) -- a character can be
  // generally unwell with zero named diseases, same as Dennis was here.
  const body = c?.body || {};
  const sickness = body.sickness || 0;
  const sickWhy = body.sickness_cause ? ` -- ${String(body.sickness_cause).replace(/[<>&]/g, "")}` : "";
  if(sickness >= 85) summaryBits.push(`<span style="color:#d33">Severely ill (sickness ${Math.round(sickness)}${sickWhy})</span>`);
  else if(sickness >= 60) summaryBits.push(`<span style="color:#e80">Quite sick (sickness ${Math.round(sickness)}${sickWhy})</span>`);
  else if(sickness >= 35) summaryBits.push(`<span style="color:#e80">Sick (sickness ${Math.round(sickness)})</span>`);
  else if(sickness >= 15) summaryBits.push(`Feeling a bit under the weather (sickness ${Math.round(sickness)})`);

  const cold = body.cold_exposure || 0;
  const heat = body.heat_exposure || 0;
  if(cold >= 85) summaryBits.push(`<span style="color:#d33">Dangerously cold</span>`);
  else if(cold >= 60) summaryBits.push(`<span style="color:#e80">Very cold</span>`);
  else if(cold >= 30) summaryBits.push(`Cold`);
  if(heat >= 85) summaryBits.push(`<span style="color:#d33">Dangerously overheated</span>`);
  else if(heat >= 60) summaryBits.push(`<span style="color:#e80">Very hot</span>`);
  else if(heat >= 30) summaryBits.push(`Overheated`);

  const untreatedCount = Object.values(bodyParts).reduce(
    (n, bp) => n + Object.values(bp.hazards || {}).filter(h => !h.treated).length, 0
  );
  if(untreatedCount) summaryBits.push(`Untreated hazards: ${untreatedCount}`);
  summaryEl.innerHTML = summaryBits.join("<br>") || "No injuries.";

  const rows = [];
  for(const part of _BODY_PART_NAMES){
    const bp = bodyParts[part];
    if(!bp || (!bp.severity_level && !Object.keys(bp.hazards || {}).length)) continue;
    const hazardNames = Object.entries(bp.hazards || {})
      .map(([key, hz]) => `${key.replace(/_/g, " ")}${hz.treated ? " (treated)" : ""}`)
      .join(", ") || "none";
    const status = bp.functional_status || "normal";
    const statusColor = status === "unusable" ? "#d33" : status === "impaired" ? "#e80" : "#8c8";
    rows.push(`
      <div class="bodyPartRow">
        <span class="partName">${part.replace(/_/g, " ")}</span>
        (${bp.severity_level || "none"}) —
        <span style="color:${statusColor}">${status}</span><br>
        Hazards: ${hazardNames}
      </div>
    `);
  }
  rowsEl.innerHTML = rows.join("") || `<div class="bodyPartRow">No injuries.</div>`;

  const conditions = c?.physical_health || [];
  if(conditions.length){
    const conditionState = c?.condition_state || {};
    const lines = conditions.map(key => {
      const symptom = conditionState[key]?.current_symptom;
      return symptom ? `${key.replace(/_/g, " ")} (${symptom.replace(/_/g, " ")})` : key.replace(/_/g, " ");
    });
    diseaseEl.innerHTML = `<b>Diseases:</b> ${lines.join(", ")}`;
  } else {
    diseaseEl.innerHTML = "";
  }
  const habitsEl = document.getElementById("bodyTabHabits");
  if(habitsEl) habitsEl.innerHTML = _renderHabits(c);
}

// Addictions (the user, 2026-12-15: "each character should have one common list for all addictions ... display the list
// under "Addictions" on Body (renamed Health tab), each addiction should also have a severity level 1 to 3"). The list is
// c.addictions (backend/systems/addictions.py): drink, smoking, drugs, gambling, porn, coffee, sweets... each with its
// severity 0-3 (0 = using, not hooked yet). Plus what they've had right now (c.intoxication_state).
const _SEVERITY = { 1: ["mild", "viewerWarn"], 2: ["dependent", "viewerNeg"], 3: ["severe", "viewerNeg"] };

function _severityOf(a, tmpl){
  if(typeof a.severity === "number") return a.severity;
  const t = tmpl.threshold || 5, n = a.usages || 0;
  return n >= 2 * t ? 3 : n >= t ? 2 : n >= t / 2 ? 1 : 0;
}

function _renderHabits(c){
  const templates = definitions.addiction_templates || {};
  const hooked = [], using = [];
  for(const [key, a] of Object.entries(c.addictions || {})){
    if(!a || !((a.usages || 0) > 0 || a.picked_up_tick != null)) continue;
    const tmpl = templates[key] || {};
    const name = tmpl.name || key.replace(/_/g, " ");
    const sev = _severityOf(a, tmpl);
    const craving = Math.round(Math.min(1, (a.usages || 0) / ((tmpl.threshold || 5) * 2)) * 100);
    const bits = [`${a.usages || 0} uses`, `craving ${craving}%`];
    if(a.last_used_tick != null) bits.push(`last ${_dateTimeAt(a.last_used_tick)}`);
    if(a.hidden_times) bits.push(`hidden from the family ${a.hidden_times}×`);
    if(a.picked_up_tick != null && !(a.usages > 0)) bits.push("just started, to cope");
    if(sev >= 1){
      const [word, cls] = _SEVERITY[sev];
      hooked.push([sev, `<div>${_escapeHTML(name)}: <span class="${cls}">severity ${sev} · ${word}</span>`
        + ` <span style="opacity:.6">(${_escapeHTML(bits.join(" · "))})</span></div>`]);
    } else {
      using.push(`<div>${_escapeHTML(name)} <span style="opacity:.6">(${_escapeHTML(bits.join(" · "))})</span></div>`);
    }
  }
  hooked.sort((x, y) => y[0] - x[0]);
  const intox = c.intoxication_state || {};
  const now = [];
  if((intox.alcohol_level || 0) > 0.05) now.push(`drunk ${Math.round(intox.alcohol_level * 100)}%`);
  if((intox.drug_level || 0) > 0.05) now.push(`high ${Math.round(intox.drug_level * 100)}%`);
  let html = `<div style="margin-top:8px"><b>Addictions</b>`;
  html += hooked.length ? hooked.map(h => h[1]).join("") : `<div style="opacity:.6">None.</div>`;
  html += `</div>`;
  if(using.length) html += `<details style="margin-top:4px"><summary>Using, not hooked (${using.length})</summary>${using.join("")}</details>`;
  if(now.length) html += `<div class="viewerWarn" style="margin-top:6px">Right now: ${now.join(", ")}</div>`;
  return html;
}

function updateSelectionInspector(state){
  if(!selectedCharacterId) return;
  renderCharacterInspector(selectedCharacterId);
}

// Generalized tab switcher -- one delegated handler + a name->panel-id
// map, replacing the old pair of hardcoded Status/Body handlers so adding
// a new Inspector tab is just one map entry + one button, not a new
// hand-copied click handler each time.
const VIEWER_TAB_PANELS = {
  status:        "viewerSelection",
  body:          "viewerBodyTab",
  relationships: "viewerRelationshipsTab",
  mind:          "viewerMindTab",
  beliefs:       "viewerBeliefsTab",
  topics:        "viewerTopicsTab",
  politics:      "viewerPoliticsTab",
  worries:       "viewerWorriesTab",
  offgrid:       "viewerOffgridTab",
  memory:        "viewerMemoryTab",
  conversations: "viewerConversationsTab",
  life:          "viewerLifeTab",
  plans:         "viewerPlansTab",
  work:          "viewerWorkTab",
  habits:        "viewerHabitsTab",
  skills:        "viewerSkillsTab",
  movement:      "viewerMovementTab",
  arguments:     "viewerArgumentsTab",
  standing:      "viewerStandingTab",
  social:        "viewerSocialTab",
  comms:         "viewerCommsTab",
  intel:         "viewerIntelTab",
  fandom:        "viewerFandomTab",
  emergencies:   "viewerEmergenciesTab",
  purchases:     "viewerPurchasesTab",
  household:     "viewerHouseholdTab",
  persona:       "viewerPersonaTab",
  review:        "viewerReviewTab",
};

document.getElementById("viewerTabs")?.addEventListener("click", (e) => {
  const btn = e.target.closest(".viewerTabBtn");
  if(!btn || btn.classList.contains("disabled")) return;
  const tab = btn.dataset.tab;
  document.querySelectorAll(".viewerTabBtn").forEach(b => b.classList.toggle("active", b === btn));
  for(const [name, panelId] of Object.entries(VIEWER_TAB_PANELS)){
    document.getElementById(panelId)?.classList.toggle("hidden", name !== tab);
  }
  if(tab === "persona") showPersona(document.getElementById("viewerPersonaTab"), selectedCharacterId);
  if(tab === "review") showReview(document.getElementById("viewerReviewTab"), selectedCharacterId, true);
  if(tab === "social") showSocial(document.getElementById("viewerSocialTab"), selectedCharacterId, _socialCtx(), true);
  if(tab === "comms"){
    const cc = _worldState.characters?.[selectedCharacterId];
    if(cc) showComms(document.getElementById("viewerCommsTab"), cc, _socialCtx(), true);
  }
  if(tab === "intel"){
    const ci = _worldState.characters?.[selectedCharacterId];
    if(ci) showIntel(document.getElementById("viewerIntelTab"), ci, _socialCtx(), true);
  }
  if(tab === "fandom"){
    const cf = _worldState.characters?.[selectedCharacterId];
    if(cf) showFandom(document.getElementById("viewerFandomTab"), cf, _socialCtx(), true);
  }
  if(tab === "emergencies"){
    const ce = _worldState.characters?.[selectedCharacterId];
    if(ce) showEmergencies(document.getElementById("viewerEmergenciesTab"), ce, _socialCtx(), true);
  }
  if(tab === "purchases"){
    const cp = _worldState.characters?.[selectedCharacterId];
    if(cp) showPurchases(document.getElementById("viewerPurchasesTab"), cp, _socialCtx(), true);
  }
  if(tab === "household"){
    const ch = _worldState.characters?.[selectedCharacterId];
    if(ch) showHousehold(document.getElementById("viewerHouseholdTab"), ch, _socialCtx(), true);
  }
});

// =========================================================
// HOUSEHOLD ADMIN MODAL (mailbox double-click)
// =========================================================
// The viewer's inspector above is otherwise strictly read-only — this is
// the one deliberate exception, for administering a mailbox's household
// (family name, owned floorplans, member characters). Modal CSS/markup
// ported from editor.html/editor-main.js, the only place this pattern
// existed before (the live viewer had no modal infrastructure at all).

window.closeModal = function(id) {
  document.getElementById(id).classList.remove("open");
};

function openModal(id) {
  document.getElementById(id).classList.add("open");
}
// type="module" scripts don't leak top-level function names to global
// scope -- closeModal was already exposed this way for its inline
// onclick="closeModal(...)" consumers; openModal needs the same
// treatment or any HTML-side caller throws "openModal is not defined".
window.openModal = openModal;

// Read-only hooks for src/operator_view.js's Director Panel -- it has no
// other way to know which character the existing click-to-select/Inspector
// mechanism currently has selected, since selectedCharacterId/_worldState
// are plain module-scope variables in this file, not exported (this
// codebase's cross-script convention is window.* globals, matching
// window.openModal/closeModal above, not ES module exports).
window.getSelectedCharacterId = () => selectedCharacterId;
window.getSelectedCharacterName = () => {
  if (!selectedCharacterId) return null;
  return _worldState.characters?.[selectedCharacterId]?.name || selectedCharacterId;
};

// A modal closes only with its X: a click on the backdrop (or a drag that started inside the box and was let go
// outside it, which the browser reports as a click on the backdrop) leaves it open.

// Debug overlay settings trigger -- addEventListener, not an inline
// onclick, to avoid the same module-scope pitfall openModal itself had.
const debugSettingsBtn = document.getElementById("debugSettingsBtn");
if(debugSettingsBtn){
  debugSettingsBtn.addEventListener("click", openDebugSettingsModal);
}

// =========================================================
// SOCIETAL OVERVIEW MODALS -- stocks/statistics/crime/politics/budget/
// news. One button + modal + fetch-on-open per api/overview.py endpoint,
// mirroring fetchEvents()'s on-open fetch shape. No charting library --
// the stock sparkline is a small inline SVG built directly from the
// endpoint's own timestamped history, consistent with how this project
// already avoids new frontend dependencies for small visualizations.
// =========================================================

function _sparklineSvg(history, width = 120, height = 28){
  if(!history || history.length < 2) return "";
  const prices = history.map(h => typeof h === "object" ? h.price : h);
  const min = Math.min(...prices), max = Math.max(...prices);
  const range = (max - min) || 1;
  const step = width / (prices.length - 1);
  const points = prices
    .map((p, i) => `${(i * step).toFixed(1)},${(height - ((p - min) / range) * height).toFixed(1)}`)
    .join(" ");
  const color = prices[prices.length - 1] >= prices[0] ? "#7ee787" : "#ff8080";
  return `<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><polyline points="${points}" fill="none" stroke="${color}" stroke-width="1.5"/></svg>`;
}

async function _fetchOverview(endpoint){
  try{
    const res = await fetch(`/api/overview/${endpoint}?sim_id=default`);
    const data = await res.json();
    return data.ok ? data : null;
  } catch(e){
    return null;
  }
}

const _OVERVIEW_LOADING = `<div class="eventModalRowSummary">Loading…</div>`;
const _OVERVIEW_FAILED  = `<div class="eventModalRowSummary">Failed to load.</div>`;

async function openStocksModal(){
  openModal("modal-stocks");
  const body = document.getElementById("stocksModalBody");
  body.innerHTML = _OVERVIEW_LOADING;
  const data = await _fetchOverview("stocks");
  if(!data){ body.innerHTML = _OVERVIEW_FAILED; return; }
  const rows = data.stocks.map(s => `
    <div class="viewerCard">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;">
        <div>
          <b>${s.name}</b> <span style="opacity:.6">(${s.ticker})</span><br/>
          <span style="opacity:.6">${s.sector || ""}</span>
        </div>
        <div style="text-align:right">
          $${(s.price ?? 0).toFixed(2)}
          <span class="${s.change_pct >= 0 ? "viewerPos" : "viewerNeg"}">${s.change_pct >= 0 ? "+" : ""}${s.change_pct}%</span><br/>
          ${_sparklineSvg(s.history)}
        </div>
      </div>
      <div style="opacity:.6;font-size:.85em">Shares available: ${s.shares_available ?? "n/a"} / ${s.num_shares ?? "n/a"}</div>
    </div>`).join("");
  body.innerHTML = rows || "<div class=\"eventModalRowSummary\">No stocks.</div>";
}

async function openStatisticsModal(){
  openModal("modal-statistics");
  const body = document.getElementById("statisticsModalBody");
  body.innerHTML = _OVERVIEW_LOADING;
  const data = await _fetchOverview("statistics");
  if(!data){ body.innerHTML = _OVERVIEW_FAILED; return; }
  const rows = data.statistics.map(s => `
    <div class="eventModalRow">
      <div class="eventModalRowMeta">${s.label}</div>
      <div>${s.value}${s.unit ? " " + s.unit : ""}</div>
    </div>`).join("");
  body.innerHTML = rows || "<div class=\"eventModalRowSummary\">No data.</div>";
}

async function openCrimeModal(){
  openModal("modal-crime");
  const body = document.getElementById("crimeModalBody");
  body.innerHTML = _OVERVIEW_LOADING;
  const data = await _fetchOverview("crime");
  if(!data){ body.innerHTML = _OVERVIEW_FAILED; return; }
  const rateRows = Object.entries(data.rates || {}).map(([k, v]) => `
    <div class="eventModalRow">
      <div class="eventModalRowMeta">${_formatIntentionFieldLabel(k)}</div>
      <div>${v}</div>
    </div>`).join("");
  const incidentRows = Object.entries(data.recent_incidents_by_type || {}).map(([k, v]) => `
    <div class="eventModalRow">
      <div class="eventModalRowMeta">${_formatIntentionFieldLabel(k)}</div>
      <div>${v}</div>
    </div>`).join("");
  body.innerHTML = `
    <div class="eventModalRowSummary">Crime rates</div>${rateRows}
    <div class="eventModalRowSummary">Recent incidents (last ${data.recent_incident_count})</div>
    ${incidentRows || "<div class=\"eventModalRowSummary\">None recorded.</div>"}
  `;
}

async function openPoliticsModal(){
  openModal("modal-politics");
  const body = document.getElementById("politicsModalBody");
  body.innerHTML = _OVERVIEW_LOADING;
  const data = await _fetchOverview("politics");
  if(!data){ body.innerHTML = _OVERVIEW_FAILED; return; }
  body.innerHTML = politicsWindow(data, _dateTimeAt);
}

async function openBudgetModal(){
  openModal("modal-budget");
  const body = document.getElementById("budgetModalBody");
  body.innerHTML = _OVERVIEW_LOADING;
  const data = await _fetchOverview("budget");
  if(!data){ body.innerHTML = _OVERVIEW_FAILED; return; }
  const rows = Object.entries(data.spending_categories || {}).map(([cat, d]) => `
    <div class="eventModalRow">
      <div class="eventModalRowMeta">${_formatIntentionFieldLabel(cat)}</div>
      <div>${Math.round((d.share || 0) * 100)}% share — $${(d.total_spent || 0).toLocaleString()} spent to date</div>
    </div>`).join("");
  body.innerHTML = `<div class="eventModalRowSummary">Collected this month: $${Math.round(data.treasury || 0).toLocaleString()} from people${data.from_companies ? `, $${Math.round(data.from_companies).toLocaleString()} from companies last month` : ""}</div><div class="eventModalRowSummary">What the policies leave to spend: ${Math.round(data.strength ?? 100)}% of usual</div>${rows}`;
}

async function openNewsModal(){
  openModal("modal-news");
  const body = document.getElementById("newsModalBody");
  body.innerHTML = _OVERVIEW_LOADING;
  const data = await _fetchOverview("news");
  if(!data){ body.innerHTML = _OVERVIEW_FAILED; return; }
  const rows = (data.news || []).map(n => `
    <div class="viewerCard">
      <b>${n.headline}</b><br/>
      ${n.summary || ""}<br/>
      <span style="opacity:.6">${n.source || ""} · ${n.sentiment || ""}</span>
    </div>`).join("");
  body.innerHTML = rows || "<div class=\"eventModalRowSummary\">No recent news.</div>";
}

[
  ["stocksBtn", openStocksModal],
  ["statisticsBtn", openStatisticsModal],
  ["crimeBtn", openCrimeModal],
  ["politicsBtn", openPoliticsModal],
  ["budgetBtn", openBudgetModal],
  ["newsBtn", openNewsModal],
].forEach(([id, handler]) => {
  const btn = document.getElementById(id);
  if(btn) btn.addEventListener("click", handler);
});

renderer.domElement.addEventListener("dblclick", (event) => {
  mouse.x = (event.clientX / window.innerWidth) * 2 - 1;
  mouse.y = -(event.clientY / window.innerHeight) * 2 + 1;
  raycaster.setFromCamera(mouse, camera);

  const hits = raycaster
    .intersectObjects(selectable, true)
    .filter(h => !h.object.userData?.ignoreRaycast);
  if (!hits.length) return;

  let obj = hits[0].object;
  while (obj && !obj.userData?.type) obj = obj.parent;
  if (!obj) return;

  const d = obj.userData;
  if (d.type === "prop" && d.template === "mailbox") {
    openHouseholdModal(d.id);
  }
});

function _findProp(propId) {
  return _worldState._propsMap?.[propId]
    ?? (_worldState.props || []).find(p => p.id === propId);
}

// Guards a modal refresh against a slower, earlier fetch overwriting the
// panel after the user has since closed it or double-clicked a different
// mailbox — same idiom as _llmLogSelectionToken below.
let _householdModalToken = 0;

async function openHouseholdModal(propId) {
  const token = ++_householdModalToken;
  openModal("modal-household");

  const householdId = _findProp(propId)?.household_id ?? null;
  if (!householdId) {
    _renderCreateHouseholdForm(propId);
    return;
  }

  document.getElementById("householdModalTitle").textContent = "Household";
  document.getElementById("householdModalBody").innerHTML = "<i>Loading…</i>";

  let detail = null;
  try {
    const res = await fetch(`/api/household/${encodeURIComponent(householdId)}/admin?sim_id=default`);
    const data = await res.json();
    detail = data.ok ? data.household : null;
  } catch { /* detail stays null, handled below */ }

  if (token !== _householdModalToken) return;
  if (!detail) {
    document.getElementById("householdModalBody").innerHTML =
      `<div class="modal-empty">Household not found.</div>`;
    return;
  }
  _renderHouseholdAdminPanel(detail, propId);
}

function _renderCreateHouseholdForm(propId) {
  document.getElementById("householdModalTitle").textContent = "New Household";
  const body = document.getElementById("householdModalBody");
  body.innerHTML = "";

  const p = document.createElement("p");
  p.textContent = "This mailbox isn't linked to a household yet.";
  body.appendChild(p);

  const nameInput = document.createElement("input");
  nameInput.placeholder = "Family name";
  nameInput.style.width = "100%";
  nameInput.style.marginBottom = "8px";
  body.appendChild(nameInput);

  const createBtn = document.createElement("button");
  createBtn.textContent = "Create Household";
  createBtn.addEventListener("click", async () => {
    const res = await fetch("/api/household/create?sim_id=default", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: nameInput.value || null, mailbox_prop_id: propId }),
    });
    const data = await res.json();
    if (data.ok) {
      // Reflect the new link locally so re-opening this mailbox before
      // the next WS snapshot/delta arrives still sees it.
      const prop = _findProp(propId);
      if (prop) prop.household_id = data.household.id;
      openHouseholdModal(propId);
    }
  });
  body.appendChild(createBtn);
}

function _renderHouseholdAdminPanel(h, mailboxPropId) {
  document.getElementById("householdModalTitle").textContent = h.name || "Household";
  const body = document.getElementById("householdModalBody");
  body.innerHTML = "";

  const refresh = () => openHouseholdModal(mailboxPropId);

  // --- Family name ---
  const nameRow = document.createElement("div");
  nameRow.className = "modal-row";
  const nameInput = document.createElement("input");
  nameInput.value = h.name || "";
  nameInput.placeholder = "Family name";
  const nameSaveBtn = document.createElement("button");
  nameSaveBtn.textContent = "Save";
  nameSaveBtn.addEventListener("click", async () => {
    await fetch("/api/household/set_name?sim_id=default", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ household_id: h.id, name: nameInput.value }),
    });
    refresh();
  });
  nameRow.appendChild(nameInput);
  nameRow.appendChild(nameSaveBtn);
  body.appendChild(nameRow);

  // --- Members ---
  const memH = document.createElement("h4");
  memH.textContent = "Members";
  body.appendChild(memH);

  if (!h.members.length) {
    const empty = document.createElement("div");
    empty.className = "modal-empty";
    empty.textContent = "No characters assigned.";
    body.appendChild(empty);
  }
  for (const m of h.members) {
    const row = document.createElement("div");
    row.className = "modal-row";
    const label = document.createElement("span");
    const cash = m.wallet_cash != null ? `$${m.wallet_cash.toFixed(2)}` : "no wallet";
    const score = m.credit_score != null ? `credit ${m.credit_score}` : "";
    const debt = m.government_debt ? `, $${m.government_debt.toFixed(2)} owed` : "";
    label.textContent = `${m.name || m.id} — ${cash}${score ? ", " + score : ""}${debt}`;
    label.title = (m.credit_cards || []).length
      ? (m.credit_cards || []).map(c => `${c.provider}: $${(c.current_debt || 0).toFixed(2)}/$${(c.max_credit || 0).toFixed(2)}`).join(", ")
      : "";
    const removeBtn = document.createElement("button");
    removeBtn.textContent = "Remove";
    removeBtn.addEventListener("click", async () => {
      await fetch("/api/household/remove_member?sim_id=default", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ character_id: m.id }),
      });
      refresh();
    });
    row.appendChild(label);
    row.appendChild(removeBtn);
    body.appendChild(row);
  }

  const addMemberRow = document.createElement("div");
  addMemberRow.className = "modal-row";
  const memberSelect = document.createElement("select");
  const addMemberBtn = document.createElement("button");
  addMemberBtn.textContent = "Add";
  addMemberRow.appendChild(memberSelect);
  addMemberRow.appendChild(addMemberBtn);
  body.appendChild(addMemberRow);

  fetch("/api/household/characters?sim_id=default")
    .then(r => r.json())
    .then(data => {
      if (!data.ok) return;
      memberSelect.innerHTML = "";
      for (const c of data.characters) {
        const opt = document.createElement("option");
        opt.value = c.id;
        // Current membership shown inline rather than filtered out —
        // assigning someone already in another household silently moves
        // them (household_id is a single scalar read by many systems),
        // so make that visible instead of hiding it.
        const current = c.household_id === h.id
          ? " (this household)"
          : c.household_id ? " (in another household)" : "";
        opt.textContent = `${c.name || c.id}${current}`;
        memberSelect.appendChild(opt);
      }
    });

  addMemberBtn.addEventListener("click", async () => {
    if (!memberSelect.value) return;
    await fetch("/api/household/add_member?sim_id=default", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ household_id: h.id, character_id: memberSelect.value }),
    });
    refresh();
  });

  // --- Floorplans ---
  const bldH = document.createElement("h4");
  bldH.textContent = "Floorplans";
  body.appendChild(bldH);

  if (!h.buildings.length) {
    const empty = document.createElement("div");
    empty.className = "modal-empty";
    empty.textContent = "No floorplans assigned.";
    body.appendChild(empty);
  }
  for (const b of h.buildings) {
    const row = document.createElement("div");
    row.className = "modal-row";
    const label = document.createElement("span");
    label.textContent = `${b.template} (${b.x}, ${b.y})`;
    const removeBtn = document.createElement("button");
    removeBtn.textContent = "Unassign";
    removeBtn.addEventListener("click", async () => {
      await fetch("/api/household/unassign_building?sim_id=default", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ building_id: b.id }),
      });
      refresh();
    });
    row.appendChild(label);
    row.appendChild(removeBtn);
    body.appendChild(row);
  }

  const addBuildingRow = document.createElement("div");
  addBuildingRow.className = "modal-row";
  const buildingSelect = document.createElement("select");
  const addBuildingBtn = document.createElement("button");
  addBuildingBtn.textContent = "Assign";
  addBuildingRow.appendChild(buildingSelect);
  addBuildingRow.appendChild(addBuildingBtn);
  body.appendChild(addBuildingRow);

  fetch("/api/household/available_buildings?sim_id=default")
    .then(r => r.json())
    .then(data => {
      if (!data.ok) return;
      buildingSelect.innerHTML = "";
      if (!data.buildings.length) {
        const opt = document.createElement("option");
        opt.textContent = "No available floorplans";
        opt.disabled = true;
        buildingSelect.appendChild(opt);
        addBuildingBtn.disabled = true;
        return;
      }
      for (const b of data.buildings) {
        const opt = document.createElement("option");
        opt.value = b.id;
        opt.textContent = `${b.template} (${b.x}, ${b.y})`;
        buildingSelect.appendChild(opt);
      }
    });

  addBuildingBtn.addEventListener("click", async () => {
    if (!buildingSelect.value) return;
    await fetch("/api/household/assign_building?sim_id=default", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ household_id: h.id, building_id: buildingSelect.value }),
    });
    refresh();
  });

  // --- Finances ---
  const finH = document.createElement("h4");
  finH.textContent = "Finances";
  body.appendChild(finH);

  const potRow = document.createElement("div");
  potRow.className = "modal-row";
  const billsOwed = (h.bills_due || []).reduce((sum, b) => sum + Math.max(0, b.remaining || 0), 0);
  potRow.innerHTML = `<span>Household pot: $${(h.shared_funds || 0).toFixed(2)} · ` +
    `Net worth: $${(h.wealth || 0).toFixed(2)} · ` +
    `Bills owed: $${billsOwed.toFixed(2)}</span>`;
  body.appendChild(potRow);

  const subRow = document.createElement("div");
  subRow.className = "modal-row";
  const subLabel = document.createElement("span");
  subLabel.textContent = "Newspaper subscription: " + (h.newspaper_subscription ? "active" : "none");
  const subBtn = document.createElement("button");
  subBtn.textContent = h.newspaper_subscription ? "Cancel" : "Subscribe";
  subBtn.addEventListener("click", async () => {
    await fetch("/api/household/set_newspaper_subscription?sim_id=default", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ household_id: h.id, subscribed: !h.newspaper_subscription }),
    });
    refresh();
  });
  subRow.appendChild(subLabel);
  subRow.appendChild(subBtn);
  body.appendChild(subRow);

  const loanH = document.createElement("h5");
  loanH.textContent = "Loans";
  loanH.style.margin = "8px 0 4px";
  body.appendChild(loanH);

  if (!h.loans.length) {
    const empty = document.createElement("div");
    empty.className = "modal-empty";
    empty.textContent = "No loans.";
    body.appendChild(empty);
  }
  for (const l of h.loans) {
    const row = document.createElement("div");
    row.className = "modal-row";
    const label = document.createElement("span");
    label.textContent = `${l.provider} (${l.kind}) — $${(l.balance || 0).toFixed(2)} of ` +
      `$${(l.principal || 0).toFixed(2)}, $${(l.monthly_payment || 0).toFixed(2)}/mo · ` +
      `${(l.borrower_names || []).join(", ")}`;
    row.appendChild(label);
    body.appendChild(row);
  }

  // --- Mail ---
  // household["mailbox"]["items"] (systems/mail.py) -- physical mail
  // (bills, formal-request letters), distinct from a character's own
  // c["inbox"] (SMS/call/email/voicemail, systems/inbox.py). Never
  // trimmed server-side, so this doubles as full history.
  const mail = h.mail || { unopened_count: 0, items: [] };
  const mailH = document.createElement("h4");
  mailH.textContent = "Mail" + (mail.unopened_count ? ` — ${mail.unopened_count} not picked up` : "");
  mailH.style.margin = "10px 0 4px";
  body.appendChild(mailH);

  const mailControls = document.createElement("div");
  mailControls.className = "modal-row";
  const mailSearch = document.createElement("input");
  mailSearch.type = "search";
  mailSearch.placeholder = "Search mail (subject, sender)...";
  mailSearch.style.flex = "1";
  const mailTypeSelect = document.createElement("select");
  const mailTypes = [...new Set(mail.items.map(m => m.type).filter(Boolean))].sort();
  mailTypeSelect.innerHTML = `<option value="">All categories</option>` +
    mailTypes.map(t => `<option value="${t}">${t}</option>`).join("");
  mailControls.appendChild(mailSearch);
  mailControls.appendChild(mailTypeSelect);
  body.appendChild(mailControls);

  const mailListEl = document.createElement("div");
  mailListEl.style.maxHeight = "220px";
  mailListEl.style.overflowY = "auto";
  body.appendChild(mailListEl);

  function renderMailList() {
    const q = mailSearch.value.trim().toLowerCase();
    const typeFilter = mailTypeSelect.value;
    // Most recent first -- items arrive in tick order, never reordered/trimmed.
    const filtered = [...mail.items].reverse().filter(m => {
      if (typeFilter && m.type !== typeFilter) return false;
      if (!q) return true;
      const haystack = [m.subject, m.title, m.from, m.sender, m.type, m.subtype]
        .filter(Boolean).join(" ").toLowerCase();
      return haystack.includes(q);
    });

    mailListEl.innerHTML = "";
    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "modal-empty";
      empty.textContent = mail.items.length ? "No mail matches." : "No mail.";
      mailListEl.appendChild(empty);
      return;
    }
    for (const m of filtered) {
      const row = document.createElement("div");
      row.className = "modal-row";
      const subject = m.subject || m.title || "(no subject)";
      const from = m.from || m.sender || "unknown sender";
      const amount = m.amount != null ? ` — $${Number(m.amount).toFixed(2)}` : "";
      const badge = m.subtype ? `${m.type}/${m.subtype}` : m.type || "mail";
      const span = document.createElement("span");
      span.textContent = `[${badge}] ${subject}${amount} — from ${from}`;
      if (!m.opened) span.style.fontWeight = "bold";   // not picked up yet
      row.appendChild(span);
      mailListEl.appendChild(row);
    }
  }
  renderMailList();
  mailSearch.addEventListener("input", renderMailList);
  mailTypeSelect.addEventListener("change", renderMailList);
}

// Selection token guards against a slower, earlier fetch overwriting the
// panel after the user has already clicked a different character/tile.
let _llmLogSelectionToken = 0;

async function showCharacterLLMLog(charId){
  const token = ++_llmLogSelectionToken;
  const container = document.getElementById("viewerSelection");

  container.innerHTML += `<hr><i>Loading last LLM request/response…</i>`;

  let entries;
  try {
    const res = await fetch(`/debug/prompt-log/${encodeURIComponent(charId)}`);
    ({ entries } = await res.json());
  } catch (e) {
    if(token !== _llmLogSelectionToken) return;
    container.innerHTML += `<br><span style="color:#f88">Failed to load: ${e.message}</span>`;
    return;
  }

  if(token !== _llmLogSelectionToken) return;

  if(!entries || !entries.length){
    container.innerHTML += `<br><i>No LLM calls logged yet for this character.</i>`;
    return;
  }

  const latest = entries[0];
  const prompt = latest.messages?.find(m => m.role === "user")?.content ?? "";
  const system = latest.messages?.find(m => m.role === "system")?.content ?? "";

  // Prompts are compact single-line JSON (no whitespace, to save tokens) —
  // pretty-print for readability here since this is a debug view, not the
  // actual LLM-facing payload.
  const prettyPrompt = _tryPrettyJSON(prompt);
  const prettyResponse = _tryPrettyJSON(latest.response);

  const ts = latest.ts ? new Date(latest.ts * 1000).toLocaleTimeString() : "?";

  container.innerHTML += `
    <hr>
    <b>Last LLM call</b><br>
    ${ts} · ${latest.elapsed_s ?? "?"}s ${latest.cached ? "(cached)" : ""}<br>
    ${system ? `<details><summary>System prompt</summary><pre>${_escapeHTML(system)}</pre></details>` : ""}
    <details open><summary>Request</summary><pre>${_escapeHTML(prettyPrompt)}</pre></details>
    <details open><summary>Response</summary><pre>${_escapeHTML(prettyResponse)}</pre></details>
  `;
}

function _tryPrettyJSON(text){
  if(typeof text !== "string") return JSON.stringify(text, null, 2);
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}

function _escapeHTML(str){
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

// =========================================================
// WEBSOCKET + STATE APPLICATION
// =========================================================

// Load meshbank once at startup so model references resolve
loadMeshbank();

// Load animbank once at startup so per-character locomotion mapping resolves
loadAnimBank();

// Cached last-known full world state so delta patches have something to merge into
let _worldState = {};

// Camera viewport in world-tile space — sent to server so it broadcasts
// only the slice this client is actually looking at.
let _viewport = { cx: 0, cy: 0, zoom: 2, az: null };

function _sendViewport(ws) {
  if (ws.readyState === WebSocket.OPEN) {
    // has_defs: we already have the definitions (a reconnect) -- the snapshot is sent without them (~1 MB)
    ws.send(JSON.stringify({ type: "viewport", cx: _viewport.cx, cy: _viewport.cy, zoom: _viewport.zoom, has_defs: !!(definitions && Object.keys(definitions).length) }));
  }
}

// Recompute viewport center from camera and notify server.
// Call whenever the camera moves significantly.
function _updateViewport(ws) {
  // Center on controls.target (the ground point the camera orbits/looks
  // at), not camera.position — the isometric camera sits at a constant
  // offset from its target (e.g. (20,20,20) looking at (0,0,0)), so using
  // position instead left every query centered ~28 units away from what
  // was actually on screen.
  const target = controls.target ?? new THREE.Vector3();
  const cx = Math.round(target.x);
  const cy = Math.round(target.z);
  // Map zoom level from the OrthographicCamera's own .zoom (magnification)
  // — OrbitControls' mouse-wheel zoom scales this directly and leaves
  // camera.position untouched for orthographic cameras, so distance-to-
  // target (the old metric here) never changed when the user scrolled.
  // Tier 0 (very zoomed out, down to controls.minZoom) maps to the server's
  // widest radius tier so the loaded window actually keeps growing as the
  // camera keeps pulling back, instead of capping out at tier 1's radius.
  const zoom = camera.zoom > 1.8 ? 3 : camera.zoom > 0.9 ? 2 : camera.zoom > 0.35 ? 1 : 0;
  // The user (2026-12-15): zooming in and out shouldn't load the map -- only panning and rotating. A zoom on its own
  // sends nothing; the zoom level it left goes along with the next pan or turn of the camera.
  const az = Math.round(controls.getAzimuthalAngle() * 8 / Math.PI);   // the camera turned (~22 degree steps)
  const moved = cx !== _viewport.cx || cy !== _viewport.cy;
  const turned = az !== _viewport.az;
  if ((moved || turned) && (moved || zoom !== _viewport.zoom)) {
    _viewport = { cx, cy, zoom, az };
    _sendViewport(ws);
  } else if (turned) {
    _viewport.az = az;
  }
}

// Confirmed live bug report: a character walking away from wherever the
// camera happened to be left (e.g. after clicking them once in the
// outliner -- see focusCameraOn()'s one-shot call site) falls outside
// the server's per-client viewport radius (main.py::_view_radius/
// in_view) and stops receiving updates at all -- reads as "the map
// won't load"/"character walked out of view" even though their
// underlying position is perfectly sane. Rather than widening the
// radius (a real perf cost for every client, all the time), keep the
// camera translated onto whoever's selected every state update -- a
// soft follow that only shifts translation (preserving the user's own
// zoom/angle, unlike focusCameraOn()'s full re-frame) so the character
// -- and the geometry around them -- never leaves the tracked viewport
// in the first place. controls.update() dispatches "change", which
// connectWS()'s existing debounced listener already turns into a
// _updateViewport() call, so the server-side radius re-centers for
// free, no separate network call needed here.
function _followSelectedCharacter(state) {
  if (!selectedCharacterId) return;
  const c = state.characters?.[selectedCharacterId];
  if (!c || c.x == null || c.y == null) return;

  const targetX = c.x - 10;
  const targetZ = c.y - 7;
  const dx = targetX - controls.target.x;
  const dz = targetZ - controls.target.z;
  if (dx === 0 && dz === 0) return;

  controls.target.x += dx;
  controls.target.z += dz;
  camera.position.x += dx;
  camera.position.z += dz;
  controls.update();
}

async function _applyState(state) {
  definitions = state.definitions || definitions;
  _rebuildStanceMaps(state.definitions);
  updateTiles(state);
  await updateProps(state);
  await updatePlacedItems(state);
  await updateWorldObjects(state);
  updateResponders(state);
  updateFloorplanFloors(state);
  updateFloorplanWalls(state);
  await updateCharacters(state);
  _updateHeldItems();
  _updateShelfItems();
  updateSpeechBubbles(state);
  updatePhoneAlerts(state, sims, CSS2DObject, selectedCharacterId);   // ringing phones, unread texts (src/phoneAlerts.js)
  _logCharacterEvents(state);
  updateOrgasmMeters(state);
  updateThoughtBubbles(state);
  updateDebugEventBubbles(state);
  updateBadges(state);
  updatePerceptionOverlay(state);
  updateRouteOverlay(THREE, scene, state, selectedCharacterId);
  updateSelectionInspector(state);
  _followSelectedCharacter(state);
}

async function _applyDelta(delta) {
  // Merge changed characters and props into cached world state
  if (delta.tick != null) {
    _worldState.tick = delta.tick;
  }
  if (delta.characters) {
    // A character arrives whole (first sight, or the selected one) or as a patch of just the
    // top-level keys that changed ("__patch__", plus "__deleted__" keys) -- see main.py's
    // _character_patches. Patches are merged onto what we already hold.
    const merged = { ...(_worldState.characters || {}) };
    for (const [id, v] of Object.entries(delta.characters)) {
      if (v && v.__patch__) {
        const next = { ...(merged[id] || {}) };
        for (const [k, val] of Object.entries(v)) {
          if (k !== "__patch__" && k !== "__deleted__") next[k] = val;
        }
        for (const k of (v.__deleted__ || [])) delete next[k];
        merged[id] = next;
      } else {
        merged[id] = v;
      }
    }
    _worldState.characters = merged;
  }
  if (delta.props) {
    // Props may be array or dict on the server; normalise to dict by id
    if (!_worldState._propsMap) {
      _worldState._propsMap = {};
      for (const p of (_worldState.props || [])) _worldState._propsMap[p.id] = p;
    }
    Object.assign(_worldState._propsMap, delta.props);
    _worldState.props = Object.values(_worldState._propsMap);
  }
  if (delta.placed_items) {
    _worldState.placed_items = { ...(_worldState.placed_items || {}), ...delta.placed_items };
    for (const [id, it] of Object.entries(delta.placed_items)) if (it == null) delete _worldState.placed_items[id];  // gone
  }
  if (delta.world_objects) {
    // world_objects is a plain list (matches server shape) -- merge by id.
    if (!_worldState._worldObjectsMap) {
      _worldState._worldObjectsMap = {};
      for (const o of (_worldState.world_objects || [])) if (o.id) _worldState._worldObjectsMap[o.id] = o;
    }
    Object.assign(_worldState._worldObjectsMap, delta.world_objects);
    _worldState.world_objects = Object.values(_worldState._worldObjectsMap);
  }
  if (delta.responders) {
    // Sent as the full current visible set each time (see main.py::
    // _build_delta), not a sparse per-id patch -- replace wholesale so a
    // responder that's no longer active actually disappears.
    _worldState.responders = delta.responders;
  }
  await _applyState(_worldState);
}

// Reconnect now (the WS light, when clicked while red): drop the current socket and start again.
window.__wsReconnect = () => {
  const H = window.__wsHealth || {};
  if (H.reconnectTimer) clearTimeout(H.reconnectTimer);
  const old = _wsRef;
  _wsRef = null;
  try { old && old.close(); } catch { /* already closed */ }
  connectWS();
};

function connectWS() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);   // same origin, proxied by nginx (and vite in dev)
  _wsRef = ws;

  const H = window.__wsHealth = Object.assign(window.__wsHealth || { reconnects: -1 }, {
    state: "connecting", openedAt: null, lastAt: null, lastTick: null, appliedTick: null, lastType: null,
  });
  H.reconnects += 1;
  ws.onopen = () => {
    ws._lastMessageAt = Date.now();      // the 6 s of silence count from here
    H.state = "open";
    H.openedAt = Date.now();
    _sendViewport(ws);
    // A reconnect gets a brand new server-side client record with no
    // selection remembered -- re-assert it (own no-op if nothing selected).
    _lastNotifiedSelectionId = undefined;
    if(selectedCharacterId) ws.send(JSON.stringify({ type: "select", character_id: selectedCharacterId }));
  };

  // Messages are applied one at a time, in order: each apply awaits (model loading), and letting a later delta's apply
  // run in the middle of an earlier one's could leave the scene showing an older state than the one we hold.
  let _applying = Promise.resolve();
  ws._lastMessageAt = Date.now();

  ws.onmessage = (e) => {
    ws._lastMessageAt = Date.now();
    const msg = JSON.parse(e.data);
    H.lastAt = Date.now(); H.lastType = msg.type; H.bytes = (H.bytes || 0) + e.data.length;
    if (msg.tick != null) H.lastTick = msg.tick;
    if (msg.health) { H.health = msg.health; H.healthAt = Date.now(); }   // the server's own view, on the feed itself
    if (msg.type === "heartbeat") {     // nothing in view changed this tick; the connection is alive
      if (_worldState && msg.tick != null) _worldState.tick = msg.tick;
      if (msg.tick != null) H.appliedTick = msg.tick;
      return;
    }
    _applying = _applying.then(async () => {
      if (msg.type === "snapshot") {
        if (!msg.definitions && definitions) msg.definitions = definitions;   // sent without them: we had them
        // Full state for this viewport — store and apply
        _worldState = msg;
        await _applyState(msg);
      } else if (msg.type === "delta") {
        // Partial update — merge and apply
        await _applyDelta(msg);
      } else {
        // Legacy: server sent plain state without a type field
        _worldState = msg;
        await _applyState(msg);
      }
      if (msg.tick != null) H.appliedTick = msg.tick;     // shown on the page now (src/wsHealth.js)
    }).catch((err) => console.error("[ws] applying an update failed", err));
  };

  // The sim ticks every second and something is always moving or changing, so a connection that has gone quiet for
  // WS_STALE_MS is a dead one the browser hasn't noticed (or one the server stopped feeding): reconnect, which starts
  // again from a fresh snapshot -- instead of the page silently freezing until a manual refresh.
  // The server sends something every tick (a heartbeat when nothing in view changed), so silence means the connection
  // is dead: reconnect straight away (the user, 2026-11-28: "as soon as it's not responding, reconnect right away, never
  // wait more than 5 s on the connect call, then try the same thing again"). A snapshot is small now (characters the
  // page hasn't selected go light, definitions aren't re-sent), so starting again is cheap.
  const WS_STALE_MS = 6000;           // open, but nothing for this long
  const WS_CONNECT_MS = 5000;         // not open after this long
  const connectTimer = setTimeout(() => {
    if (ws.readyState !== WebSocket.OPEN) {
      console.warn("[ws] not connected after", WS_CONNECT_MS / 1000, "s -- trying again");
      ws.close();
    }
  }, WS_CONNECT_MS);
  const staleTimer = setInterval(() => {
    if (ws.readyState === WebSocket.OPEN && Date.now() - ws._lastMessageAt > WS_STALE_MS) {
      console.warn("[ws] no updates for", WS_STALE_MS / 1000, "s -- reconnecting");
      ws.close();
    }
  }, 1000);

  ws.onclose = () => {
    clearInterval(staleTimer);
    clearTimeout(connectTimer);
    if (_wsRef === ws) H.state = "closed";
    if (_wsRef !== ws) return;           // an older socket closing after a newer one took over
    H.reconnectTimer = setTimeout(connectWS, 250);   // straight away, every time
  };

  // Report viewport when camera moves (throttled, not on every frame of a
  // drag/zoom gesture). This used to be 1000ms, which meant up to a full
  // second where the server kept filtering delta updates against a stale
  // viewport center after the camera had already moved -- newly-visible
  // tiles got no updates in that window, then the eventual resync tore
  // down and rebuilt everything outside the new radius in one synchronous
  // swap (see updateTiles() below). Combined with the server no longer
  // resyncing on trivial drift (see main.py's movement-threshold check),
  // a shorter throttle here keeps that stale window small without
  // spamming the socket on every mouse-move tick.
  let _vpTimer = null;
  controls.addEventListener("change", () => {
    if (_vpTimer) return;
    _vpTimer = setTimeout(() => {
      _vpTimer = null;
      _updateViewport(ws);
    }, 300);
  });

  return ws;
}

connectWS();

// =========================================================
// EVENT TIMELINE
// Plain REST poll against api/events.py -- events aren't tied to a
// viewport radius the way characters/props/tiles are, so this doesn't
// ride the WS snapshot/delta protocol at all.
// =========================================================

const EVENT_TIMELINE_VISIBLE_KEY = "holosims_timeline_visible";
let _timelineVisible = localStorage.getItem(EVENT_TIMELINE_VISIBLE_KEY) !== "0";

const eventTimelineEl          = document.getElementById("eventTimeline");
const timelineToggleBtn        = document.getElementById("timelineToggleBtn");
const eventTimelinePointsEl    = document.getElementById("eventTimelinePoints");
const eventTimelineLabelLeftEl = document.getElementById("eventTimelineLabelLeft");
const eventTimelineTooltipEl   = document.getElementById("eventTimelineTooltip");

function _applyTimelineVisibility(){
  if(eventTimelineEl) eventTimelineEl.style.display = _timelineVisible ? "block" : "none";
}
_applyTimelineVisibility();

if(timelineToggleBtn){
  timelineToggleBtn.addEventListener("click", () => {
    _timelineVisible = !_timelineVisible;
    localStorage.setItem(EVENT_TIMELINE_VISIBLE_KEY, _timelineVisible ? "1" : "0");
    _applyTimelineVisibility();
  });
}

// =========================================================
// TERMINAL LOG
// A scrollable, timestamped history of every speech/thought bubble --
// updateSpeechBubbles()/updateThoughtBubbles() below call terminalLog()
// at the exact point each already decides a bubble is showing NEW
// content, so an entry lands here whenever (and only when) a bubble
// would actually appear. Docked under the event timeline; expandable by
// dragging its resize handle (native CSS `resize: vertical`).
// =========================================================

const TERMINAL_LOG_VISIBLE_KEY = "holosims_terminal_log_visible";
const TERMINAL_LOG_MAX_ENTRIES = 500;
const _lastLoggedSpeech = {};   // id -> last logged utterance, dedup across ticks

let _terminalLogVisible = localStorage.getItem(TERMINAL_LOG_VISIBLE_KEY) === "1";

const terminalLogPanel      = document.getElementById("terminalLogPanel");
const terminalLogToggleBtn  = document.getElementById("terminalLogToggleBtn");

function _applyTerminalLogVisibility(){
  if(terminalLogPanel) terminalLogPanel.classList.toggle("hidden", !_terminalLogVisible);
}
_applyTerminalLogVisibility();

if(terminalLogToggleBtn){
  terminalLogToggleBtn.addEventListener("click", () => {
    _terminalLogVisible = !_terminalLogVisible;
    localStorage.setItem(TERMINAL_LOG_VISIBLE_KEY, _terminalLogVisible ? "1" : "0");
    _applyTerminalLogVisibility();
  });
}

// =========================================================
// INSPECTOR VISIBILITY
// Same show/hide-plus-remember-it pattern as the outliner/timeline/
// terminal log toggles above.
// =========================================================

const INSPECTOR_VISIBLE_KEY = "holosims_inspector_visible";
let _inspectorVisible = localStorage.getItem(INSPECTOR_VISIBLE_KEY) !== "0";

const viewerInspectorEl  = document.getElementById("viewerInspector");
const inspectorToggleBtn = document.getElementById("inspectorToggleBtn");

function _applyInspectorVisibility(){
  // Per the user's explicit ask: hidden whenever nothing is selected,
  // regardless of the manual show/hide toggle's own state -- the manual
  // toggle only matters once something IS actually selected again.
  if(viewerInspectorEl) viewerInspectorEl.classList.toggle("hidden", !_inspectorVisible || !_somethingSelected);
}
_applyInspectorVisibility();

if(inspectorToggleBtn){
  inspectorToggleBtn.addEventListener("click", () => {
    _inspectorVisible = !_inspectorVisible;
    localStorage.setItem(INSPECTOR_VISIBLE_KEY, _inspectorVisible ? "1" : "0");
    _applyInspectorVisibility();
  });
}

// The sim's date and time at the top of the left panel (select character), 24-hour -- per the user's ask (2026-11-23).
function _outlinerClockText(){
  if(!_lastCalendar || _lastCalendarWorldTick == null || _worldState.tick == null) return "—";
  const p = _projectCalendarForward(_lastCalendar, _worldState.tick - _lastCalendarWorldTick);
  if(!p) return "—";
  const p2 = (n) => String(n ?? 0).padStart(2, "0");
  return `${p.weekday || ""} ${p.day} ${_MONTH_NAMES[p.month - 1]} ${p.year}  ${p2(p.hour)}:${p2(p.minute)}:${p2(p.second)}`.trim();
}
setInterval(() => {
  const el = document.getElementById("outlinerClock");
  if(el) el.textContent = _outlinerClockText();
}, 1000);

function _terminalLogTimeLabel(){
  if(!_lastCalendar || _lastCalendarWorldTick == null || _worldState.tick == null) return "--:--";
  const proj = _projectCalendarForward(_lastCalendar, _worldState.tick - _lastCalendarWorldTick);
  if(!proj) return "--:--";
  return `${String(proj.hour).padStart(2, "0")}:${String(proj.minute).padStart(2, "0")}`;
}

function terminalLog(kind, characterName, text){
  if(!terminalLogPanel || !text) return;

  const wasAtBottom = terminalLogPanel.scrollTop + terminalLogPanel.clientHeight
    >= terminalLogPanel.scrollHeight - 4;

  const entry = document.createElement("div");
  entry.className = `terminalLogEntry ${kind}`;

  const time = document.createElement("span");
  time.className = "terminalLogTime";
  time.textContent = `[${_terminalLogTimeLabel()}]`;
  entry.appendChild(time);

  const name = document.createElement("span");
  name.className = "terminalLogName";
  name.textContent = kind === "thought" ? `${characterName} (thought):` : `${characterName}:`;
  entry.appendChild(name);

  const text_ = document.createElement("span");
  text_.className = "terminalLogText";
  text_.textContent = kind === "said" ? `"${text}"` : text;
  entry.appendChild(text_);

  terminalLogPanel.appendChild(entry);

  while(terminalLogPanel.children.length > TERMINAL_LOG_MAX_ENTRIES){
    terminalLogPanel.removeChild(terminalLogPanel.firstChild);
  }

  // Only auto-scroll if the user was already at (or near) the bottom --
  // otherwise a scroll-up-to-read-history gets yanked back down every
  // time a new line arrives, which this feature explicitly exists to
  // let the user do ("keep history so I can scroll up").
  if(wasAtBottom) terminalLogPanel.scrollTop = terminalLogPanel.scrollHeight;
}

// Deliberately independent of updateThoughtBubbles()'s own dedup/timer
// logic -- that function early-returns entirely when the debug 3D
// thought-bubble overlay is switched off (_debugSettings.showThoughtBubbles),
// but the terminal log is meant to keep a real history regardless of
// whether that debug overlay happens to be on. Own dedup tracker so a
// thought that's still the same across many ticks isn't re-logged.
const _lastLoggedThought = {};   // id -> last logged c.last_thought

function _logCharacterEvents(state){
  for(const [id, c] of Object.entries(state.characters || {})){
    const thought = c.last_thought?.trim?.();
    if(!thought) continue;
    // Same reload-seeds-as-fresh bug as the speech tracker above: seed
    // silently on first sight of a character rather than logging their
    // already-existing (possibly long-stale) last_thought as if it just
    // happened.
    const seenBefore = Object.prototype.hasOwnProperty.call(_lastLoggedThought, id);
    if(thought !== _lastLoggedThought[id]){
      _lastLoggedThought[id] = thought;
      if(seenBefore) terminalLog("thought", c.name || _worldState.characters?.[id]?.name || _charName(id) || id, thought);
    }
  }
}

function _ticksAgoLabel(ticks){
  // the moment that many ticks ago, as a sim datetime (callers pass now - then)
  return _dateTimeAt((_worldState.tick || 0) - ticks);
}

async function fetchEvents(){
  if(!eventTimelineEl) return;
  try{
    const res = await fetch("/api/events?sim_id=default&limit=50");
    const data = await res.json();
    if(data.ok) renderEventTimeline(data);
  } catch(e){
    // Auxiliary panel -- a failed poll just leaves the last render in place.
  }
}

function renderEventTimeline(data){
  const events  = data.events || [];
  const nowTick = data.tick || 0;

  eventTimelinePointsEl.innerHTML = "";

  if(events.length === 0){
    eventTimelineLabelLeftEl.textContent = "no events yet";
    return;
  }

  const minTick = Math.min(...events.map(e => e.tick));
  const span = Math.max(1, nowTick - minTick);

  // Real time-scaled axis: position by actual elapsed ticks, not just
  // "Nth most recent" order. Points landing within ~1.5% of each other
  // (e.g. several events in the same handful of ticks) get bucketed into
  // one cluster marker rather than overlapping illegibly -- hover shows
  // every event in the cluster.
  const positioned = events
    .map(e => ({ event: e, pct: ((e.tick - minTick) / span) * 100 }))
    .sort((a, b) => a.pct - b.pct);

  const clusters = [];
  for(const p of positioned){
    const last = clusters[clusters.length - 1];
    if(last && (p.pct - last.pct) < 1.5){
      last.items.push(p.event);
    } else {
      clusters.push({ pct: p.pct, items: [p.event] });
    }
  }

  for(const cluster of clusters){
    const dot = document.createElement("div");
    dot.className = "eventTimelinePoint" + (cluster.items.length > 1 ? " eventTimelinePointCluster" : "");
    dot.style.left = `${cluster.pct}%`;
    dot.addEventListener("mouseenter", (e) => _showTimelineTooltip(e, cluster.items, nowTick));
    dot.addEventListener("mousemove", _positionTimelineTooltip);
    dot.addEventListener("mouseleave", _hideTimelineTooltip);
    dot.addEventListener("click", () => {
      _hideTimelineTooltip();
      openEventModal(cluster.items, nowTick);
    });
    eventTimelinePointsEl.appendChild(dot);
  }

  eventTimelineLabelLeftEl.textContent = _ticksAgoLabel(nowTick - minTick);
}

function _showTimelineTooltip(e, items, nowTick){
  if(!eventTimelineTooltipEl) return;
  eventTimelineTooltipEl.innerHTML = "";
  for(const ev of items){
    const row = document.createElement("div");
    row.className = "eventTimelineTooltipRow";

    const title = document.createElement("div");
    title.className = "eventTimelineTooltipTitle";
    title.textContent = ev.title || ev.type || "Event";
    row.appendChild(title);

    const meta = document.createElement("div");
    meta.className = "eventTimelineTooltipMeta";
    meta.textContent = _ticksAgoLabel(nowTick - ev.tick);
    row.appendChild(meta);

    const summary = document.createElement("div");
    summary.textContent = ev.summary || "";
    row.appendChild(summary);

    eventTimelineTooltipEl.appendChild(row);
  }
  eventTimelineTooltipEl.style.display = "block";
  _positionTimelineTooltip(e);
}

function _positionTimelineTooltip(e){
  if(!eventTimelineTooltipEl) return;
  eventTimelineTooltipEl.style.left = `${e.clientX + 12}px`;
  eventTimelineTooltipEl.style.top  = `${e.clientY + 12}px`;
}

function _hideTimelineTooltip(){
  if(eventTimelineTooltipEl) eventTimelineTooltipEl.style.display = "none";
}

// Click-through detail view for the hover tooltip above -- same event
// data (title/type/tick/summary from api/events.py), just persistent and
// readable instead of disappearing on mouseleave. Reuses the shared
// modal infrastructure (openModal/closeModal, see the mailbox household
// modal) rather than inventing a second popup mechanism.
function openEventModal(items, nowTick){
  document.getElementById("eventModalTitle").textContent =
    items.length > 1 ? `${items.length} Events` : (items[0].title || items[0].type || "Event");

  const body = document.getElementById("eventModalBody");
  body.innerHTML = "";
  for(const ev of items){
    const row = document.createElement("div");
    row.className = "eventModalRow";

    const title = document.createElement("div");
    title.className = "eventModalRowTitle";
    title.textContent = ev.title || ev.type || "Event";
    row.appendChild(title);

    const meta = document.createElement("div");
    meta.className = "eventModalRowMeta";
    meta.textContent = [ev.type, _ticksAgoLabel(nowTick - ev.tick)].filter(Boolean).join(" · ");
    row.appendChild(meta);

    const summary = document.createElement("div");
    summary.className = "eventModalRowSummary";
    summary.textContent = ev.summary || "(no details)";
    row.appendChild(summary);

    // Fuller 2-4 sentence account (api/events.py's "detail"), when the
    // real narration behind this event actually generated one -- absent
    // for the deterministic fallback, so most events still show just
    // the one-line summary above.
    if(ev.detail){
      const detail = document.createElement("div");
      detail.className = "eventModalRowDetail";
      detail.textContent = ev.detail;
      row.appendChild(detail);
    }

    // Per the user's explicit ask: a "[call]"/"[text]" event is a real,
    // ticked conversation behind the scenes (systems/events.py::
    // create_shared_event() -> systems/scripted_conversations.py) --
    // only ever set for those, never an in-person shared event, which
    // resolves in one narrated shot with no real transcript behind it.
    if(ev.conv_id){
      const link = document.createElement("a");
      link.href = "#";
      link.style.cssText = "display:inline-block;margin-top:6px;opacity:.85;font-size:.9em;";
      link.textContent = "View full conversation →";
      link.addEventListener("click", async (e) => {
        e.preventDefault();
        link.textContent = "Loading…";
        try{
          const participants = (ev.participants || []).join(",");
          const res = await fetch(`/api/conversation/${ev.conv_id}?sim_id=default&participants=${participants}`);
          const data = await res.json();
          if(data.ok){
            openConversationModal(data);
          } else {
            link.textContent = "(conversation no longer available)";
            link.style.pointerEvents = "none";
            link.style.opacity = ".5";
          }
        } catch(err){
          link.textContent = "(failed to load conversation)";
        }
      });
      row.appendChild(link);
    }

    body.appendChild(row);
  }

  openModal("modal-event");
}

fetchEvents();
setInterval(fetchEvents, 5000);

// =========================================================
// OUTLINER SIDEBAR
// Blender-outliner-style collapsible tree: Households -> Characters.
// Joins GET /household/list (id/name/member_count) with the extended
// GET /household/characters (id/name/household_id + off-grid/status
// fields) client-side -- see api/household.py.
// =========================================================

const OUTLINER_VISIBLE_KEY = "holosims_outliner_visible";
let _outlinerVisible = localStorage.getItem(OUTLINER_VISIBLE_KEY) !== "0";
const _outlinerCollapsedGroups = new Set(["__workplace_npcs", "__service_workers"]);   // background NPCs start folded away
let _outlinerSearchTerm = "";

const outlinerSidebarEl    = document.getElementById("outlinerSidebar");
const outlinerToggleBtn    = document.getElementById("outlinerToggleBtn");
const outlinerSearchEl     = document.getElementById("outlinerSearch");
const outlinerTreeEl       = document.getElementById("outlinerTree");

function _applyOutlinerLayout(){
  if(!outlinerSidebarEl) return;
  outlinerSidebarEl.style.display = _outlinerVisible ? "block" : "none";
  // Sits below the top icon row, and below the event timeline bar too
  // when it's showing, so the two panels never overlap.
  outlinerSidebarEl.style.top = (_timelineVisible ? 110 : 54) + "px";
}
_applyOutlinerLayout();

if(outlinerToggleBtn){
  outlinerToggleBtn.addEventListener("click", () => {
    _outlinerVisible = !_outlinerVisible;
    localStorage.setItem(OUTLINER_VISIBLE_KEY, _outlinerVisible ? "1" : "0");
    _applyOutlinerLayout();
  });
}

if(timelineToggleBtn){
  timelineToggleBtn.addEventListener("click", _applyOutlinerLayout);
}

if(outlinerSearchEl){
  outlinerSearchEl.addEventListener("input", () => {
    _outlinerSearchTerm = outlinerSearchEl.value.trim().toLowerCase();
    renderOutliner(_outlinerLastData);
  });
}

// Per the user's explicit ask: selecting a character (by ANY method --
// clicking their 3D model, or the outliner list itself) should highlight
// their row in the outliner. Each row now carries data-character-id
// (see its creation above) so this can find it directly regardless of
// how the selection happened, rather than only the outliner's own click
// handler knowing to toggle its own class.
function _syncOutlinerHighlight(){
  for(const row of document.querySelectorAll(".outlinerRow")){
    row.classList.toggle("selected", row.dataset.characterId === selectedCharacterId);
  }
}

// Mirrors backend/systems/offgrid.py's _UNCAPPED_DURATION_REASONS long-
// stay subset -- a raw minutes countdown reads as meaningless/unreadable
// at day-plus scale, so these show "next update in N days" instead,
// reading the real _next_long_stay_checkin_tick field directly rather
// than re-deriving the 30-day schedule client-side.
const LONG_STAY_REASONS = new Set(["jail", "cps_care", "held_pending_trial", "temporary_separation"]);

// One source of truth for "how long until back", shared by the inspector and
// the outliner. They used to compute it from two different fetches (the
// outliner's own polled /household/characters tick vs the inspector's live
// world-state), so the same character showed two different times.
function _offgridBackIn(c, fallbackTick){
  const live = _worldState.characters?.[c.id];
  const tick = _worldState.tick ?? fallbackTick ?? 0;
  const returnTick = live?.return_tick ?? c.return_tick ?? tick;
  if(returnTick - tick <= 0) return "due now";
  return `around ${_dateTimeAt(returnTick)}`;
}

function _outlinerStatus(c, tick){
  if(c.alive === false) return { text: "dead", cls: "dead" };
  if(c.off_grid){
    if(LONG_STAY_REASONS.has(c.off_grid_reason)){
      const reason = c.off_grid_reason.replace(/_/g, " ");
      const nextCheckin = c._next_long_stay_checkin_tick;
      const daysLeft = nextCheckin != null ? Math.max(0, Math.ceil((nextCheckin - tick) / 86400)) : null;
      const update = daysLeft != null ? `next update in ${daysLeft}d` : "away";
      return { text: `${reason} — ${update}`, cls: "longstay" };
    }
    const backIn = `back ${_offgridBackIn(c, tick)}`;
    const reason = c.off_grid_reason ? c.off_grid_reason.replace(/_/g, " ") : "off-grid";
    return { text: `${reason} — ${backIn}`, cls: "offgrid" };
  }
  if(c.travel_state) return { text: "traveling", cls: "traveling" };
  if(c.asleep) return { text: "sleeping", cls: "asleep" };   // in bed, a nap too (backend/api/household.py::_asleep)
  return { text: "home", cls: "" };
}

let _outlinerLastData = null;
let _outlinerSig = "";

async function fetchOutliner(){
  if(!outlinerSidebarEl) return;
  try{
    const [householdsRes, charsRes] = await Promise.all([
      fetch("/api/household/list?sim_id=default"),
      fetch("/api/household/characters?sim_id=default"),
    ]);
    const householdsData = await householdsRes.json();
    const charsData = await charsRes.json();
    if(householdsData.ok && charsData.ok){
      _outlinerLastData = {
        households: householdsData.households || [],
        characters: charsData.characters || [],
        tick: charsData.tick || 0,
      };
      for(const h of _outlinerLastData.households) if(h.home_id) _houseNames[h.home_id] = h.name;
      // Rebuild the list only when something in it changed: rebuilding every 5 s swallowed clicks that landed
      // mid-rebuild, the see-through boxes' most of all (the user, 2026-12-14). The tick alone changes nothing shown
      // except the "back around" times, which only move when return_tick does.
      const sig = JSON.stringify([_outlinerLastData.households, _outlinerLastData.characters]);
      if(sig !== _outlinerSig){ _outlinerSig = sig; renderOutliner(_outlinerLastData); }
    }
  } catch(e){
    // Auxiliary panel -- a failed poll just leaves the last render in place.
  }
}

function renderOutliner(data){
  if(!outlinerTreeEl || !data) return;
  outlinerTreeEl.innerHTML = "";

  const term = _outlinerSearchTerm;
  const groups = new Map();
  for(const h of data.households) groups.set(h.id, { id: h.id, name: h.name, members: [] });
  // Non-playable NPCs have no household by design; keep them out of the "No Household" list.
  const noHousehold = { id: null, name: "No Household", members: [] };
  const workplaceNpcs = { id: "__workplace_npcs", name: "Workplace NPCs", members: [] };
  const serviceWorkers = { id: "__service_workers", name: "Service Workers", members: [] };

  for(const c of data.characters){
    const g = c.household_id ? groups.get(c.household_id) : null;
    if(g) g.members.push(c);
    else if(c.is_workplace_npc) workplaceNpcs.members.push(c);
    else if(c.is_service_worker) serviceWorkers.members.push(c);
    else noHousehold.members.push(c);
  }

  const allGroups = [...groups.values(), noHousehold, workplaceNpcs, serviceWorkers].filter(g => g.members.length > 0);

  let anyRendered = false;
  for(const g of allGroups){
    const nameMatches = g.name.toLowerCase().includes(term);
    const filteredMembers = term && !nameMatches
      ? g.members.filter(c => (c.name || "").toLowerCase().includes(term))
      : g.members;
    if(term && filteredMembers.length === 0) continue;

    anyRendered = true;
    const groupEl = document.createElement("div");
    groupEl.className = "outlinerGroup";

    const header = document.createElement("div");
    header.className = "outlinerGroupHeader";
    const collapsed = _outlinerCollapsedGroups.has(g.id) && !term;
    header.textContent = `${collapsed ? "▸" : "▾"} ${g.name} `;
    const count = document.createElement("span");
    count.className = "outlinerGroupCount";
    count.textContent = `(${filteredMembers.length})`;
    header.appendChild(count);
    const home = (data.households.find(h => h.id === g.id) || {}).home_id;
    const lock = (data.households.find(h => h.id === g.id) || {}).locked;
    if(lock !== null && lock !== undefined){          // is their front door locked
      const el = document.createElement("span");
      el.textContent = lock ? " 🔒" : " 🔓";
      el.title = lock ? "Front door locked" : "Front door unlocked";
      header.appendChild(el);
    }
    if(home){                                         // the house's ceiling see-through (off by default)
      const box = document.createElement("input");
      box.type = "checkbox";
      box.className = "outlinerSeeThrough";
      box.title = "See through this household's ceiling";
      box.checked = _seeThroughHouses.has(home);
      box.style.marginLeft = "6px";
      box.addEventListener("click", (ev) => ev.stopPropagation());   // not the header's collapse
      box.addEventListener("change", () => setHouseSeeThrough(home, box.checked));
      header.appendChild(box);
    }
    header.addEventListener("click", () => {
      if(_outlinerCollapsedGroups.has(g.id)) _outlinerCollapsedGroups.delete(g.id);
      else _outlinerCollapsedGroups.add(g.id);
      renderOutliner(_outlinerLastData);
    });
    groupEl.appendChild(header);

    const membersEl = document.createElement("div");
    membersEl.className = "outlinerMembers" + (collapsed ? " collapsed" : "");
    for(const c of filteredMembers){
      const row = document.createElement("div");
      row.className = "outlinerRow";
      row.dataset.characterId = c.id;
      if(c.id === selectedCharacterId) row.classList.add("selected");

      const status = _outlinerStatus(c, data.tick);

      const name = document.createElement("span");
      name.className = "outlinerRowName" + (status.cls === "longstay" ? " outlinerRowNameAway" : "");
      name.textContent = (c.name || c.id) + (c.age != null ? ` (${c.age})` : "");
      row.appendChild(name);

      const statusEl = document.createElement("span");
      statusEl.className = "outlinerRowStatus" + (status.cls ? " " + status.cls : "");
      statusEl.textContent = status.text;
      row.appendChild(statusEl);

      row.addEventListener("click", () => {
        // Same selection path a 3D-viewport click takes (see the
        // pointerdown handler above) -- inspector + perception overlay +
        // LLM log all key off selectedCharacterId, not off anything
        // outliner-local.
        if(selectedCharacterId !== c.id) _perceptionRanges = null;
        selectedCharacterId = c.id;
        _somethingSelected = true;
        _applyInspectorVisibility();
        _setNonStatusTabsVisible(true);
        renderCharacterInspector(c.id);
        showCharacterLLMLog(c.id);
        _syncOutlinerHighlight();

        // Off-grid characters have no loaded mesh to frame a camera on --
        // x/y here is still their real last-known world position (from
        // GET /household/characters), so jumping the camera there is
        // still useful: it's where they'll reappear when they return.
        if(c.x != null && c.y != null) focusCameraOn(c.x, c.y);
      });

      membersEl.appendChild(row);
    }
    groupEl.appendChild(membersEl);
    outlinerTreeEl.appendChild(groupEl);
  }

  if(!anyRendered){
    const empty = document.createElement("div");
    empty.className = "outlinerEmpty";
    empty.textContent = term ? "No matches." : "No households or characters yet.";
    outlinerTreeEl.appendChild(empty);
  }
}

fetchOutliner();
setInterval(fetchOutliner, 5000);

// =========================================================
// RENDER LOOP
// =========================================================

// =========================================================
// HOUSES: CLOSED UNLESS SOMEONE IN THEM IS SELECTED
// =========================================================
// Per the user's ask (2026-12-11): a house is drawn closed -- a ceiling over its floor, and nothing inside it
// (characters, props, items, inner walls, their speech and thought bubbles) -- unless the selected character is in
// it, or its "see through" box is ticked in the household list (off by default). Bubbles of characters outside the
// view aren't laid out either.


function _noteHouseTile(key, bid, x, y){
  _tileBuilding[key] = bid;
  (_houseTiles[bid] = _houseTiles[bid] || {})[key] = [x, y];
}

function _buildingAt(x, y){
  return _tileBuilding[`${Math.round(x)}_${Math.round(y)}`] || null;
}


function _rebuildCeilings(){
  const m4 = new THREE.Matrix4();
  for(const bid in _houseTiles){
    const tiles = Object.values(_houseTiles[bid]);
    if(_ceilingCount[bid] === tiles.length) continue;
    if(_ceilings[bid]){ scene.remove(_ceilings[bid]); _ceilings[bid].dispose?.(); }
    const mesh = new THREE.InstancedMesh(_CEILING_GEO, _CEILING_MAT, tiles.length);
    tiles.forEach(([x, y], i) => { m4.makeTranslation(x - 10, WALL_HEIGHT + 0.08, y - 7); mesh.setMatrixAt(i, m4); });
    mesh.instanceMatrix.needsUpdate = true;
    mesh.userData.ignoreRaycast = true;
    mesh.userData.building_id = bid;
    mesh.visible = !_openHousesCache.has(bid);
    scene.add(mesh);
    _ceilings[bid] = mesh;
    _ceilingCount[bid] = tiles.length;
  }
}

// The household's name over each house (the user, 2026-12-13), in the venue labels' style, above the ceiling.
function _updateHouseLabels(){
  for(const bid in _houseTiles){
    const name = _houseNames[bid];
    if(!name){ continue; }
    const tiles = Object.values(_houseTiles[bid]);
    if(!tiles.length) continue;
    let lab = _houseLabels[bid];
    if(!lab){
      const div = document.createElement("div");
      div.style.cssText = `background: rgba(20,20,20,0.75); color: #fff; padding: 2px 6px; border-radius: 6px;
        font: 11px sans-serif; white-space: nowrap; pointer-events: none;`;
      lab = new CSS2DObject(div);
      lab.userData.ignoreRaycast = true;
      scene.add(lab);
      _houseLabels[bid] = lab;
    }
    if(lab.element.textContent !== name) lab.element.textContent = name;
    const cx = tiles.reduce((a, t) => a + t[0], 0) / tiles.length;
    const cy = tiles.reduce((a, t) => a + t[1], 0) / tiles.length;
    lab.position.set(cx - 10, WALL_HEIGHT + 0.7, cy - 7);
  }
}

function _openHouses(){
  const open = new Set(_seeThroughHouses);
  const sel = selectedCharacterId ? _worldState.characters?.[selectedCharacterId] : null;
  if(sel && !sel.off_grid){
    const bid = sel.building_id || _buildingAt(sel.x, sel.y);
    if(bid) open.add(bid);
  }
  return open;
}

function _inClosedHouse(c){
  if(!c) return false;
  const bid = c.building_id || _buildingAt(c.x ?? -1e9, c.y ?? -1e9);
  return !!(bid && _houseTiles[bid] && !_openHousesCache.has(bid));
}

function _shownInScene(o){
  for(let x = o; x; x = x.parent) if(x.visible === false) return false;
  return true;
}

// Hidden inside a closed house by render layer, not .visible: other code (wall fading, prop updates) sets .visible
// every frame, and the two writers made inner walls, floors and props flicker (live 2026-12-13). The camera and the
// raycaster only see layer 0, so a thing on HOUSE_HIDDEN_LAYER is neither drawn nor picked.
const HOUSE_HIDDEN_LAYER = 3;
function _setHouseHidden(obj, hidden){
  if(!!obj.userData._houseHidden === !!hidden) return;
  obj.userData._houseHidden = !!hidden;
  obj.traverse(o => {
    if(o.isCSS2DObject) return;                     // bubbles have their own layer (on/off screen)
    if(hidden) o.layers.set(HOUSE_HIDDEN_LAYER); else o.layers.set(0);
  });
}

function _objBuilding(obj){
  return obj.userData?.building_id || _buildingAt(obj.position.x + 10, obj.position.z + 7);
}


function _updateHouseVisibility(){
  if((_houseFrame++ % 6) !== 0) return;          // ten times a second is plenty
  _openHousesCache = _openHouses();
  const open = _openHousesCache;
  const closed = (bid) => !!(bid && _houseTiles[bid] && !open.has(bid));

  for(const bid in _ceilings) _ceilings[bid].visible = !open.has(bid);
  if(_houseFrame % 60 === 1) _updateHouseLabels();     // about once a second
  for(const key in floorRegistry){
    const m = floorRegistry[key];
    _setHouseHidden(m, closed(m.userData.building_id || _tileBuilding[key]));
  }
  for(const key in wallRegistry){                  // inner walls go with the inside; outer walls stay
    const [x, y, side] = key.split("_");
    const bid = _tileBuilding[`${x}_${y}`];
    const d = _NEIGHBOUR[side];
    const outer = !d || _tileBuilding[`${+x + d[0]}_${+y + d[1]}`] !== bid;
    _setHouseHidden(wallRegistry[key], !outer && closed(bid));
  }
  for(const id in sims){
    const c = _worldState.characters?.[id];
    const model = sims[id];
    if(c){
      const show = !_isCharacterHidden(c);
      model.visible = show;
      model.userData.ignoreRaycast = !show;
    }
    // sex and masturbation: blurred behind a soft cloud for as long as it lasts (the user, 2026-12-11; the look
    // gets refined later)
    _setPrivacyBlur(model, !!(c && model.visible && !c.intimacy_walking && (c.active_intercourse_session_id
      || c.activity?.interaction === "masturbate" || c.activity?.type === "masturbate")));
    // bubbles: only for characters on screen (CSS2DRenderer skips objects whose layer the camera doesn't see)
    let onScreen = model.visible;
    if(onScreen){
      model.getWorldPosition(_ndc).project(camera);
      onScreen = Math.abs(_ndc.x) <= 1.1 && Math.abs(_ndc.y) <= 1.1;
    }
    for(const child of model.children) if(child.isCSS2DObject) child.layers.set(onScreen ? 0 : 7);
  }
  for(const pid in props) _setHouseHidden(props[pid], closed(_objBuilding(props[pid])));
  for(const pid in _shelfShown){                   // what's on a shelf goes with the shelf (only this code sets .visible)
    if(props[pid]) _shelfShown[pid].group.visible = !closed(_objBuilding(props[pid]));
  }
  for(const iid in placedItems) _setHouseHidden(placedItems[iid], closed(_objBuilding(placedItems[iid])));
}

let _privacyTexture = null;
function _privacyTex(){
  if(_privacyTexture) return _privacyTexture;
  const cv = document.createElement("canvas");
  cv.width = cv.height = 128;
  const g = cv.getContext("2d");
  const grad = g.createRadialGradient(64, 64, 8, 64, 64, 62);
  grad.addColorStop(0, "rgba(214,196,184,0.97)");
  grad.addColorStop(0.55, "rgba(200,182,170,0.9)");
  grad.addColorStop(1, "rgba(190,170,160,0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 128);
  _privacyTexture = new THREE.CanvasTexture(cv);
  return _privacyTexture;
}
function _setPrivacyBlur(model, on){
  let sp = model.userData._privacySprite;
  if(on && !sp){
    sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: _privacyTex(), transparent: true, depthWrite: false }));
    sp.scale.set(2.2, 2.4, 1);
    sp.position.set(0, 0.9, 0);
    sp.userData.ignoreRaycast = true;
    sp.renderOrder = 5;
    model.add(sp);
    model.userData._privacySprite = sp;
  }
  if(sp) sp.visible = !!on;
}

function setHouseSeeThrough(bid, on){
  if(!bid) return;
  if(on) _seeThroughHouses.add(bid); else _seeThroughHouses.delete(bid);
  try { localStorage.setItem("houses.seeThrough", JSON.stringify([..._seeThroughHouses])); } catch(e){}
  _houseFrame = 0;
}

// Ctrl held: characters go see-through (a Ctrl-click picks what they stand on)
function _ghostCharacters(on){
  if(on === _ghosted) return;
  _ghosted = on;
  for(const id in sims){
    sims[id].traverse(o => {
      if(!o.isMesh || !o.material) return;
      for(const m of (Array.isArray(o.material) ? o.material : [o.material])){
        if(on){
          if(m.userData._ghost === undefined) m.userData._ghost = { t: m.transparent, o: m.opacity, d: m.depthWrite };
          m.transparent = true; m.opacity = 0.18; m.depthWrite = false;
        } else if(m.userData._ghost){
          const g = m.userData._ghost;
          m.transparent = g.t; m.opacity = g.o; m.depthWrite = g.d;
          delete m.userData._ghost;
        }
        m.needsUpdate = true;
      }
    });
  }
}
window.addEventListener("keydown", (e) => { if(e.key === "Control") _ghostCharacters(true); });
window.addEventListener("keyup", (e) => { if(e.key === "Control") _ghostCharacters(false); });
window.addEventListener("blur", () => _ghostCharacters(false));

// =========================================================
// WALL CAMERA OCCLUSION
// =========================================================
// Fade any wall/door/window segment that sits between the camera and a
// character, so the camera can always see characters inside rooms instead
// of staring at the outside of a wall.

const _occlusionRaycaster = new THREE.Raycaster();
const _occludedWalls      = new Set(); // wallKey currently faded
const WALL_FADE_FACTOR    = 0.15;      // fraction of normal opacity while faded

function _tagBaseOpacity(mesh) {
  if (mesh.material && mesh.material.userData.baseOpacity === undefined) {
    mesh.material.userData.baseOpacity = mesh.material.opacity ?? 1;
  }
}

function _setWallFaded(entry, faded) {
  entry.traverse((obj) => {
    if (obj.isMesh && obj.material && "opacity" in obj.material) {
      _tagBaseOpacity(obj);
      const base = obj.material.userData.baseOpacity;
      obj.material.opacity = faded ? base * WALL_FADE_FACTOR : base;
    }
  });
}

function updateWallOcclusion() {
  const hitKeysThisFrame = new Set();
  const _target = new THREE.Vector3();
  const _dir    = new THREE.Vector3();
  const _origin = new THREE.Vector3();

  // For an OrthographicCamera, view rays are all parallel to the camera's
  // forward direction — they do NOT converge at camera.position the way
  // perspective rays do. Using (target - camera.position) as the ray only
  // matches reality for a target sitting exactly on the camera's optical
  // axis; for anyone off-center it tests a ray that isn't actually what's
  // occluding them on screen, which is why walls were fading in and out
  // seemingly at random. The correct ray for orthographic occlusion is
  // parallel to the camera's constant view direction, offset back from
  // each target individually.
  camera.getWorldDirection(_dir);
  const RAY_BACK_DISTANCE = 50;

  for (const id in sims) {
    if (!sims[id].visible) continue;             // inside a closed house, off the grid: nothing to see through to
    sims[id].getWorldPosition(_target);
    _target.y += 1.0; // aim roughly torso/head height, not the feet

    _origin.copy(_dir).multiplyScalar(-RAY_BACK_DISTANCE).add(_target);

    _occlusionRaycaster.set(_origin, _dir);
    _occlusionRaycaster.far = Math.max(RAY_BACK_DISTANCE - 0.15, 0);

    for (const wallKey in wallRegistry) {
      if (hitKeysThisFrame.has(wallKey)) continue;
      const entry = wallRegistry[wallKey];
      if (_occlusionRaycaster.intersectObject(entry, true).length) {
        hitKeysThisFrame.add(wallKey);
      }
    }
  }

  for (const wallKey of hitKeysThisFrame) {
    if (!_occludedWalls.has(wallKey)) {
      const entry = wallRegistry[wallKey];
      if (entry) _setWallFaded(entry, true);
    }
  }

  for (const wallKey of _occludedWalls) {
    if (!hitKeysThisFrame.has(wallKey)) {
      const entry = wallRegistry[wallKey];
      if (entry) _setWallFaded(entry, false);
    }
  }

  _occludedWalls.clear();
  for (const k of hitKeysThisFrame) _occludedWalls.add(k);
}

// Pulsing ground ring under whichever character is currently selected --
// so it's obvious at a glance which one the Inspector/Director panel is
// pointed at, even in a crowd. Re-parents onto sims[selectedCharacterId]
// (rather than tracking world x/y itself) so it automatically follows
// walking/rotation with zero extra bookkeeping here.
function _ensureSelectionRing(){
  if (_selectionRing) return _selectionRing;
  const geo = new THREE.RingGeometry(0.55, 0.75, 32);
  const mat = new THREE.MeshBasicMaterial({
    color: 0xffe066,
    transparent: true,
    opacity: 0.9,
    side: THREE.DoubleSide,
    depthTest: false,   // stays visible even when standing behind a wall/prop
  });
  const ring = new THREE.Mesh(geo, mat);
  ring.rotation.x = -Math.PI / 2;   // lie flat on the ground
  ring.position.y = 0.04;           // just above the floor, avoids z-fighting
  ring.renderOrder = 999;
  ring.userData.ignoreRaycast = true;   // never itself intercept selection clicks
  _selectionRing = ring;
  return ring;
}

function updateSelectionOverlay(elapsedSeconds){
  const ring = _ensureSelectionRing();
  const selectedChar = selectedCharacterId ? _worldState.characters?.[selectedCharacterId] : null;
  const targetSim = selectedCharacterId ? sims[selectedCharacterId] : null;

  // Same off-grid/hidden gate as updatePerceptionOverlay() -- the ring is
  // parented onto the character's own mesh (unlike the vision/hearing
  // rings above), so model.visible=false SHOULD already cascade to hide
  // it, but that's an implicit dependency on the renderer's traversal
  // order; check explicitly rather than trust it.
  if (!targetSim || !selectedChar || _isCharacterHidden(selectedChar)) {
    if (ring.parent) ring.parent.remove(ring);
    _selectionRingParent = null;
    return;
  }

  if (_selectionRingParent !== targetSim) {
    if (ring.parent) ring.parent.remove(ring);
    targetSim.add(ring);
    _selectionRingParent = targetSim;
  }

  // Gentle pulse so it reads as "selected" rather than a static decal.
  // (No counter-rotation needed against the parent's facing -- the ring's
  // own local X-rotation already lies it flat with its normal along the
  // parent's Y axis, and the parent only ever rotates around that same Y
  // axis to face a direction, which spins a rotationally-symmetric ring
  // around its own normal -- a no-op visually.)
  const pulse = 1 + 0.12 * Math.sin(elapsedSeconds * 3);
  ring.scale.set(pulse, pulse, 1);
}

let _animClockSeconds = 0;

function animate() {
  // renderer.setAnimationLoop() (below) replaces the old
  // requestAnimationFrame(animate) self-scheduling -- required for WebXR
  // (a plain requestAnimationFrame doesn't run at headset framerate or
  // carry XRFrame pose data), and functionally identical to the old
  // rAF-driven loop whenever no XR session is active.
  const presenting = renderer.xr.isPresenting;
  if (!presenting) controls.update();
  const delta = 0.016;
  _animClockSeconds += delta;
  updateSelectionOverlay(_animClockSeconds);
  updateXRFrame();
  if (presenting) for (const hook of window.xrFrameHooks) { try { hook(); } catch (err) { console.error(err); } }

  _glideCharacters();
  animateVenueObjects();

  for (const id in characterAnimations) {
    const data = characterAnimations[id];
    if (data.mixer) data.mixer.update(delta);
    // IK runs after the mixer has set bone transforms for this frame
    updateIK(id);
  }

  // Tick prop animation mixers
  for (const id in propAnimations) {
    propAnimations[id].mixer.update(delta);
  }

  _updateHouseVisibility();
  updateWallOcclusion();
  _ageSpeechBubbles();

  const activeCamera = presenting ? xrCamera : camera;
  renderer.render(scene, activeCamera);
  // CSS2DRenderer (speech bubbles) is a DOM overlay, not part of WebGL's
  // stereoscopic output -- it can't render correctly into a headset, so
  // it's skipped while presenting rather than drawing garbage over one eye.
  if (!presenting) cssRenderer.render(scene, activeCamera);
}

renderer.setAnimationLoop(animate);
