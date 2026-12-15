// 로봇 상태 페이지 3D 그림: 두산 공식 로봇 모양(m0609.urdf + .dae)을 실제 관절값으로 움직인다 (읽기 전용).
// - 관절값: /api/robot/joints/stream (SSE, 초당 20번). 화면은 그 사이를 부드럽게 이어 그린다.
// - 좌표: 로봇 베이스 기준 mm, Z 위 (TP BASE와 같음). 칼끝·지그 자리는 /api/robot/model이 준다.
import * as THREE from "three";
import { ColladaLoader } from "./vendor/three/loaders/ColladaLoader.js";
import { OrbitControls } from "./vendor/three/controls/OrbitControls.js";

const STALE_S = 1.0;          // 이보다 오래된 관절값이면 회색으로
const FOLLOW_PER_S = 18;      // 받은 값 쪽으로 따라가는 빠르기 (클수록 즉시)
const ROBOT_WHITE = 0xe9edf0;
const KNIFE = 0xf2a93b;
const TILE = 0xd8c7a0;

const byId = (id) => document.getElementById(id);
const box = byId("robot-3d");

function setState(kind, text) {
  const node = byId("view-state");
  node.className = "link" + (kind ? " " + kind : "");
  node.textContent = text;
}

function showError(text) {
  const node = byId("view-error");
  node.hidden = !text;
  node.textContent = text || "";
}

// URDF rpy = 고정축 x→y→z 회전 = three.js Euler 순서 "ZYX"
const urdfEuler = ([r, p, y]) => new THREE.Euler(r, p, y, "ZYX");

const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
box.prepend(renderer.domElement);

const scene = new THREE.Scene();
window.robot3d = { scene };   // 시험·확인용 (브라우저 콘솔에서 칼끝 위치 보기)
const camera = new THREE.PerspectiveCamera(40, 1, 5, 20000);
camera.up.set(0, 0, 1);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;

scene.add(new THREE.HemisphereLight(0xffffff, 0x2a3138, 2.2));
const sun = new THREE.DirectionalLight(0xffffff, 2.0);
sun.position.set(800, -600, 1500);
scene.add(sun);
const grid = new THREE.GridHelper(1600, 16, 0x51606c, 0x2b353e);   // 칸 100 mm
grid.rotation.x = Math.PI / 2;
scene.add(grid);
const axes = new THREE.AxesHelper(200);   // 베이스 X 빨강, Y 초록, Z 파랑
axes.position.z = 1;
scene.add(axes);

const VIEWS = {
  front: { eye: [1000, -760, 640], target: [230, 0, 300] },
  top: { eye: [120, -1, 1900], target: [120, 0, 0] },
  jig: null,   // 지그 자리를 받으면 채운다
};

function setView(name) {
  const view = VIEWS[name];
  if (!view) return;
  camera.position.set(...view.eye);
  controls.target.set(...view.target);
  controls.update();
}

document.querySelectorAll(".view-buttons button").forEach((button) => {
  button.addEventListener("click", () => setView(button.dataset.view));
});

function resize() {
  const { clientWidth: w, clientHeight: h } = box;
  if (!w || !h) return;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(box);

// ── 로봇 만들기: 링크마다 그룹, 관절마다 "원점 그룹 → 회전 그룹" ──
const movers = [];   // 관절 1~6 회전 그룹 {group, axis}
let target = null;   // 서버가 준 최신 관절값(라디안)
let shown = null;    // 지금 화면 관절값(라디안)

function loadMesh(loader, mesh) {
  return new Promise((resolve, reject) => {
    loader.load(`/robot-model/mesh/${mesh.file}`, (collada) => {
      const part = collada.scene;
      // 로더가 Z_UP 파일을 눕혀 놓는데, URDF는 파일 좌표 그대로 쓰므로 되돌린다. 단위: URDF scale × 1000 = mm
      part.rotation.set(0, 0, 0);
      part.scale.set(...mesh.scale.map((v) => v * 1000));
      const extras = [];
      part.traverse((node) => {
        if (node.isCamera || node.isLight) extras.push(node);
        if (node.isMesh) node.material = new THREE.MeshStandardMaterial({ color: ROBOT_WHITE, roughness: 0.5, metalness: 0.08 });
      });
      extras.forEach((node) => node.parent.remove(node));
      const holder = new THREE.Group();
      holder.position.set(...mesh.xyz.map((v) => v * 1000));
      holder.rotation.copy(urdfEuler(mesh.rpy));
      holder.add(part);
      resolve(holder);
    }, undefined, reject);
  });
}

function addKnife(flange, tcp) {
  const tip = new THREE.Vector3(...tcp);
  const length = tip.length();
  const rod = new THREE.Mesh(
    new THREE.CylinderGeometry(5, 5, length, 16),
    new THREE.MeshStandardMaterial({ color: KNIFE, roughness: 0.4 }),
  );
  rod.position.copy(tip.clone().multiplyScalar(0.5));
  rod.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), tip.clone().normalize());
  const point = new THREE.Mesh(new THREE.SphereGeometry(8, 20, 12), new THREE.MeshStandardMaterial({ color: KNIFE, emissive: 0x5a3500 }));
  point.name = "knife-tip";   // 시험 때 칼끝 위치 확인용 (scene.getObjectByName)
  point.position.copy(tip);
  flange.add(rod, point);
}

function addJig(jig) {
  const [x0, y0, z] = jig.material_point;
  const angle = jig.axis_angle_rad;
  const size = jig.size_mm;
  const ax = new THREE.Vector3(Math.cos(angle), Math.sin(angle), 0);   // 지그 +X
  const ay = new THREE.Vector3(-Math.sin(angle), Math.cos(angle), 0);  // 지그 +Y (자재는 -Y 쪽)
  const center = new THREE.Vector3(x0, y0, z)
    .addScaledVector(ax, size / 2).addScaledVector(ay, -size / 2);
  const tile = new THREE.Mesh(
    new THREE.BoxGeometry(size, size, 4),
    new THREE.MeshStandardMaterial({ color: TILE, roughness: 0.9, transparent: true, opacity: 0.85 }),
  );
  tile.position.set(center.x, center.y, z - 2);
  tile.rotation.z = angle;
  const edge = new THREE.LineSegments(new THREE.EdgesGeometry(tile.geometry), new THREE.LineBasicMaterial({ color: 0x8a7650 }));
  tile.add(edge);
  const origin = new THREE.Mesh(new THREE.SphereGeometry(5, 16, 10), new THREE.MeshBasicMaterial({ color: 0xff5a5f }));
  origin.position.set(x0, y0, z + 1);   // 자재 원점(HMI 왼쪽 위 모서리)
  scene.add(tile, origin);
  VIEWS.jig = { eye: [center.x + 380, center.y - 420, z + 360], target: [center.x, center.y, z] };
}

async function build() {
  const response = await fetch("/api/robot/model", { cache: "no-store" });
  if (!response.ok) throw new Error(`로봇 모델 정보를 받지 못했어요 (${response.status}).`);
  const model = await response.json();
  if (model.error) throw new Error(model.error);

  const robot = new THREE.Group();
  scene.add(robot);
  const links = { [model.base_link]: robot };
  for (const joint of model.joints) {
    const origin = new THREE.Group();
    origin.position.set(...joint.xyz.map((v) => v * 1000));
    origin.rotation.copy(urdfEuler(joint.rpy));
    const mover = new THREE.Group();
    origin.add(mover);
    links[joint.parent].add(origin);
    links[joint.child] = mover;
    movers.push({ group: mover, axis: new THREE.Vector3(...joint.axis).normalize() });
  }
  const loader = new ColladaLoader();
  const parts = Object.entries(model.links).flatMap(([name, meshes]) =>
    (links[name] ? meshes.map((mesh) => loadMesh(loader, mesh).then((holder) => links[name].add(holder))) : []));
  await Promise.all(parts);

  addKnife(links[model.joints[model.joints.length - 1].child], model.tcp_in_flange_mm);
  if (model.jig) addJig(model.jig);
  else if (model.jig_error) showError(model.jig_error);
}

function applyJoints() {
  movers.forEach((mover, i) => mover.group.quaternion.setFromAxisAngle(mover.axis, shown[i]));
}

function listen() {
  const source = new EventSource("/api/robot/joints/stream");
  source.onmessage = (event) => {
    const data = JSON.parse(event.data);
    if (data.deg) {
      target = data.deg.map((deg) => THREE.MathUtils.degToRad(deg));
      if (!shown) shown = [...target];
    }
    const stale = !data.deg || data.age_s === null || data.age_s > STALE_S;
    box.classList.toggle("stale", stale);
    setState(stale ? "bad" : "ok", data.deg ? (stale ? "관절값 끊김 · 마지막 모습" : "실시간") : "관절값 없음");
  };
  source.onerror = () => {
    box.classList.add("stale");
    setState("bad", "서버 연결 끊김 · 다시 붙는 중");
  };
}

const clock = new THREE.Clock();
renderer.setAnimationLoop(() => {
  const dt = clock.getDelta();
  if (target && shown) {
    const k = Math.min(1, dt * FOLLOW_PER_S);
    shown = shown.map((v, i) => v + (target[i] - v) * k);
    applyJoints();
  }
  controls.update();
  renderer.render(scene, camera);
});

resize();
setView("front");
build()
  .then(() => { setState("", "관절값 기다리는 중"); listen(); })
  .catch((error) => { setState("bad", "모델 못 불러옴"); showError(error.message); });
