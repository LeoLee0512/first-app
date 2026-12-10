"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.join(__dirname, "..");
const html = fs.readFileSync(path.join(root, "web", "index.html"), "utf8");
const appSource = fs.readFileSync(path.join(root, "web", "app.js"), "utf8");

function makeMockCanvasContext() {
  const calls = [];
  return {
    calls,
    fillStyle: "",
    strokeStyle: "",
    lineWidth: 1,
    lineCap: "butt",
    font: "",
    setTransform() {},
    clearRect() {},
    fillRect() {},
    strokeRect() {},
    save() {},
    restore() {},
    beginPath() {
      calls.push(["beginPath"]);
    },
    closePath() {
      calls.push(["closePath"]);
    },
    moveTo(x, y) {
      calls.push(["moveTo", x, y]);
    },
    lineTo(x, y) {
      calls.push(["lineTo", x, y]);
    },
    arc(x, y, r) {
      calls.push(["arc", x, y, r]);
    },
    rect() {},
    fill() {},
    stroke() {},
    clip() {},
    setLineDash() {},
    translate() {},
    rotate() {},
    fillText(text, x, y) {
      calls.push(["fillText", String(text), x, y]);
    },
    measureText(text) {
      return { width: String(text || "").length * 7 };
    },
  };
}

class FakeElement {
  constructor(tagName = "DIV", id = "") {
    this.tagName = tagName.toUpperCase();
    this.id = id;
    this.value = "";
    this.checked = false;
    this.disabled = false;
    this.open = false;
    this.textContent = "";
    this.dataset = {};
    this.style = { setProperty() {} };
    this.attributes = new Map();
    this.children = [];
    this.parentElement = null;
    this.listeners = new Map();
    this._classes = new Set();
    const self = this;
    this.classList = {
      add(...names) {
        names.forEach((n) => n && self._classes.add(n));
      },
      remove(...names) {
        names.forEach((n) => self._classes.delete(n));
      },
      toggle(name, force) {
        const next = force === undefined ? !self._classes.has(name) : Boolean(force);
        if (next) self._classes.add(name);
        else self._classes.delete(name);
        return next;
      },
      contains(name) {
        return self._classes.has(name);
      },
    };
    this._ctx = makeMockCanvasContext();
  }

  get className() {
    return [...this._classes].join(" ");
  }

  set className(val) {
    this._classes = new Set(String(val || "").split(/\s+/).filter(Boolean));
  }

  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }

  dispatchEvent(type, extra = {}) {
    const handlers = this.listeners.get(type) || [];
    const event = {
      type,
      target: extra.target || this,
      preventDefault() {
        this.defaultPrevented = true;
      },
      ...extra,
    };
    for (const fn of handlers) fn(event);
    return event;
  }

  append(...nodes) {
    for (const node of nodes) this.appendChild(node);
  }

  appendChild(node) {
    if (typeof node === "string") {
      const span = new FakeElement("TEXT");
      span.textContent = node;
      node = span;
    }
    if (node && node.tagName === "#FRAGMENT") {
      for (const child of [...node.children]) this.appendChild(child);
      node.children = [];
      return node;
    }
    node.parentElement = this;
    this.children.push(node);
    return node;
  }

  replaceChildren(...nodes) {
    this.children = [];
    this.append(...nodes);
  }

  setAttribute(k, v) {
    this.attributes.set(k, String(v));
  }

  removeAttribute(k) {
    this.attributes.delete(k);
  }

  getAttribute(k) {
    return this.attributes.get(k) ?? null;
  }

  querySelector(selector) {
    if (selector === "span") return this.children.find((c) => c.tagName === "SPAN") || null;
    if (selector === "svg") return this.children.find((c) => c.tagName === "SVG") || null;
    if (selector === "img") return this.children.find((c) => c.tagName === "IMG") || null;
    return null;
  }

  querySelectorAll() {
    return [];
  }

  closest(selector) {
    let cur = this;
    while (cur) {
      if (selector === ".dynamics-scene-row" && cur.classList?.contains("dynamics-scene-row")) return cur;
      if (selector === "button[data-delete]" && cur.tagName === "BUTTON" && cur.dataset?.delete) return cur;
      cur = cur.parentElement;
    }
    return null;
  }

  getContext() {
    return this._ctx;
  }

  getBoundingClientRect() {
    return { left: 0, top: 0, width: 800, height: 600 };
  }

  toDataURL() {
    return "data:image/jpeg;base64,";
  }

  showModal() {
    this.open = true;
  }

  close() {
    this.open = false;
    this.dispatchEvent("close");
  }

  focus() {}
}

function createHarness(fetchImpl = async () => ({ ok: false, status: 401, headers: { get: () => "application/json" }, json: async () => ({ authenticated: false }) })) {
  const byId = new Map();
  const getEl = (id, tag = "DIV") => {
    if (!byId.has(id)) {
      const el = new FakeElement(tag, id);
      byId.set(id, el);
    }
    return byId.get(id);
  };

  // Pre-seed key controls with their index.html defaults
  const defaults = {
    materialE: "200 GPa",
    sectionA: "10000 mm^2",
    sectionI: "80000000 mm^4",
    solverBackend: "frame2d",
    elementType: "frame",
    elementGeometry: "straight",
    selectionMode: "point",
    supportPreset: "pin",
    pointLoadMagnitude: "10 kN",
    pointLoadAngle: "-90",
    pointLoadMoment: "0 N*m",
    pointMomentOnly: "2 kN*m",
    distributedShape: "rectangular",
    distributedDirection: "down",
    distributedAngle: "-90",
    distributedQi: "5 kN/m",
    distributedQj: "5 kN/m",
    distributedCoefficients: "-5 kN/m",
    distributedMoment: "3 kN*m/m",
    teeDepth: "0.35 m",
    elementCurvature: "0.25",
    elementArcAngle: "45",
    deformScale: "180",
    dynamicsBuildKind: "circle",
    dynamicsCustomMode: "paint",
    dynamicsMass: "1 kg",
    dynamicsDensity: "7850 kg/m^3",
    dynamicsCharge: "0 C",
    dynamicsSizeA: "1 m",
    dynamicsSizeB: "0.2 m",
    dynamicsSizeC: "0.1 m",
    dynamicsMaterialE: "200 GPa",
    dynamicsX0: "0 m",
    dynamicsY0: "0 m",
    dynamicsVx0: "0 m/s",
    dynamicsVy0: "0 m/s",
    dynamicsTheta0: "0",
    dynamicsOmega0: "0",
    dynamicsDuration: "3 s",
    dynamicsTimeStep: "0.02 s",
    dynamicsEnvironment: "gravity",
    dynamicsFieldMode: "constant",
    dynamicsFieldMagnitude: "9.81 m/s^2",
    dynamicsFieldDirectionPreset: "down",
    dynamicsFieldAngle: "-90",
    dynamicsMagneticDirection: "out",
    dynamicsFieldRange: "global",
    dynamicsFieldCenterX: "0 m",
    dynamicsFieldCenterY: "0 m",
    dynamicsFieldWidth: "8 m",
    dynamicsFieldHeight: "6 m",
    dynamicsFieldRadius: "3 m",
    dynamicsFieldExpressionX: "0",
    dynamicsFieldExpressionY: "-9.81",
    dynamicsForceTarget: "D1",
    dynamicsForceType: "impulse",
    dynamicsForceMagnitude: "5 N*s",
    dynamicsForceDirectionPreset: "right",
    dynamicsForceAngle: "0",
    dynamicsForceStart: "0 s",
    dynamicsForceDuration: "1 s",
    dynamicsForcePointFrame: "center",
    dynamicsForcePointX: "0",
    dynamicsForcePointY: "0",
    fontSizeSelect: "medium",
  };
  for (const [id, val] of Object.entries(defaults)) {
    const el = getEl(id, "INPUT");
    el.value = val;
  }
  for (const id of ["gridToggle", "snapToggle", "deformedToggle", "momentToggle"]) {
    getEl(id, "INPUT").checked = true;
  }

  // welcomeThemeButton has an <svg> and a <span> in index.html
  const welcomeBtn = getEl("welcomeThemeButton", "BUTTON");
  welcomeBtn.append(new FakeElement("SVG"), new FakeElement("SPAN"));

  const loadRadios = ["concentrated", "point_moment", "distributed", "distributed_moment"].map((val, i) => {
    const r = new FakeElement("INPUT");
    r.value = val;
    r.checked = i === 0;
    return r;
  });

  const dynOptions = ["kinetic", "potential", "total_energy", "trajectory"].map((val) => {
    const c = new FakeElement("INPUT");
    c.value = val;
    c.checked = true;
    return c;
  });

  const body = new FakeElement("BODY");
  body.classList.add("dark-theme");
  const docListeners = new Map();
  const storage = new Map();

  const document = {
    body,
    documentElement: new FakeElement("HTML"),
    activeElement: body,
    createElement: (tag) => new FakeElement(tag),
    createDocumentFragment: () => new FakeElement("#FRAGMENT"),
    getElementById: (id) => getEl(id),
    querySelector: (sel) => {
      if (sel === "input[name='solveScope']:checked") {
        const r = new FakeElement("INPUT");
        r.value = "whole";
        return r;
      }
      return null;
    },
    querySelectorAll: (sel) => {
      if (sel === "input[name='loadMode']") return loadRadios;
      if (sel === "input[name='dynamicsOption']") return dynOptions;
      if (sel === "input[name='solveOption']:checked") {
        return ["moment", "stress_strain"].map((v) => {
          const r = new FakeElement("INPUT");
          r.value = v;
          r.checked = true;
          return r;
        });
      }
      return [];
    },
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
    dispatchEvent(type, extra = {}) {
      const event = {
        type,
        target: extra.target || body,
        preventDefault() {
          this.defaultPrevented = true;
        },
        ...extra,
      };
      for (const fn of docListeners.get(type) || []) fn(event);
      return event;
    },
  };

  const Units = require("../web/units.js");
  const ProjectSchema = require("../web/project-schema.js");
  const ProjectAdapter = require("../web/project-adapter.js");
  const GeometryDiscretize = require("../web/geometry-discretize.js");
  const DistributedLoad = require("../web/distributed-load.js");
  const DynamicsFieldGeometry = require("../web/dynamics-field-geometry.js");
  const DynamicsFieldPlacement = require("../web/dynamics-field-placement.js");
  const DynamicsExpression = require("../web/dynamics-expression.js");
  const DynamicsFields = require("../web/dynamics-fields.js");
  const DynamicsRigidBody = require("../web/dynamics-rigid-body.js");
  const DynamicsContact = require("../web/dynamics-contact.js");
  const DynamicsTracks = require("../web/dynamics-tracks.js");
  const DynamicsCore = require("../web/dynamics-core.js");
  const DynamicsWorld = require("../web/dynamics-world.js");
  const DynamicsController = require("../web/dynamics-controller.js");
  const DynamicsRenderer = require("../web/dynamics-renderer.js");
  const DynamicsReport = require("../web/dynamics-report.js");
  const AuthClient = require("../web/auth-client.js");

  const sandbox = {
    console,
    Math,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Set,
    Map,
    WeakSet,
    JSON,
    Date,
    RegExp,
    Error,
    TypeError,
    RangeError,
    Promise,
    Blob: class FakeBlob {},
    URL: { createObjectURL: () => "blob:mock", revokeObjectURL: () => {} },
    HTMLElement: FakeElement,
     performance: { now: () => 0 },
    requestAnimationFrame: () => 1,
    cancelAnimationFrame: () => {},
    setTimeout: () => 1,
    clearTimeout: () => {},
    getComputedStyle: () => ({ getPropertyValue: () => "#e87a74" }),
    localStorage: {
      getItem: (k) => storage.get(k) ?? null,
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k),
    },
    fetch: fetchImpl,
    document,
    Units,
    ProjectSchema,
    ProjectAdapter,
    GeometryDiscretize,
    DistributedLoad,
    DynamicsFieldGeometry,
    DynamicsFieldPlacement,
    DynamicsExpression,
    DynamicsFields,
    DynamicsRigidBody,
    DynamicsContact,
    DynamicsTracks,
    DynamicsCore,
    DynamicsWorld,
    DynamicsController,
    DynamicsRenderer,
    DynamicsReport,
    AuthClient,
  };
  sandbox.window = {
    devicePixelRatio: 1,
    addEventListener: () => {},
    scrollTo: () => {},
    fetch: fetchImpl,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(
    `${appSource}\n;globalThis.__test = { state, els, importProject, buildEditableProject, buildProject, undo, redo, undoDynamics, redoDynamics, applyTheme, applyCurrentLoad, setSelectedElementLength, syncSelectionInfo, systemJudgementText, importDynamicsProject, buildDynamicsProject, updateSelectedDynamicsObjectFromControls, solveDynamics, placeDynamicsObject, applyDynamicsForce, solveProject, drawDiagrams };`,
    sandbox
  );
  return { ...sandbox.__test, document, getEl, loadRadios };
}

let checks = 0;
function check(fn) {
  fn();
  checks += 1;
}

check(() => {
  const h = createHarness();
  const model = JSON.parse(fs.readFileSync(path.join(root, "examples", "cantilever_beam.json"), "utf8"));
  model.nodes[0].restraints = "ux，uy rz";
  model.nodes[1].restraints = { uy: " false " };
  model.elements[0].moment_release_j = "FALSE";
  h.importProject(model);
  const prior = JSON.stringify(h.buildEditableProject());
  const saved = JSON.parse(prior);
  assert.deepEqual(saved.nodes[0].restraints, ["ux", "uy", "rz"]);
  assert.deepEqual(saved.nodes[1].restraints, []);
  assert.equal(saved.elements[0].moment_release_j, false);
  for (const change of [m => m.solver = "frame3d", m => m.nodes[1].z = 1,
    m => m.loads.nodes[0].fz = -1000, m => m.nodes[1].restraints_3d = ["uz"]]) {
    const spatial = JSON.parse(JSON.stringify(model));
    change(spatial);
    assert.throws(() => h.importProject(spatial), /frame3d/);
    assert.equal(JSON.stringify(h.buildEditableProject()), prior);
  }
});

// 1. HTML contracts: distributed_moment enabled & staticLoadList present
check(() => {
  assert.doesNotMatch(html, /value="distributed_moment"[^>]*disabled/);
  assert.doesNotMatch(html, /均布力偶（开发中）/);
  assert.match(html, /id="staticLoadList"/);
});

// 2. Freeform path, uniform_moment_local mz, couplings round-trip & systemJudgementText coupled_dofs
check(() => {
  const h = createHarness();
  const raw = {
    schema: "cms-static-project@1",
    application: "computational-mechanics-solver",
    module: "statics",
    solver: "frame2d",
    materials: [
      { id: "steel", E: "200 GPa", nu: 0.3 },
      { id: "timber", E: "12 GPa", nu: 0.25 },
    ],
    sections: [{ id: "default", A: "10000 mm^2", I: "80000000 mm^4" }],
    nodes: [
      { id: "N1", x: "0 m", y: "0 m", restraints: ["ux", "uy", "rz"], support_angle: 15 },
      { id: "N2", x: "4 m", y: "2 m", restraints: [] },
      { id: "N3", x: "4 m", y: "2 m", restraints: [] },
    ],
    elements: [
      {
        id: "E1",
        node_i: "N1",
        node_j: "N2",
        material: "timber",
        section: "default",
        type: "frame",
        geometry: "freeform",
        path: [
          { x: 0, y: 0 },
          { x: 2, y: 2.5 },
          { x: 4, y: 2 },
        ],
      },
    ],
    couplings: [{ node_i: "N2", node_j: "N3", dofs: ["ux", "uy"] }],
    loads: {
      nodes: [],
      elements: [{ element: "E1", kind: "uniform_moment_local", mz: "3.5 kN*m/m" }],
    },
  };
  h.importProject(raw);
  assert.equal(h.state.elementLoads[0].mz, "3.5 kN*m/m");
  const saved = h.buildEditableProject();
  assert.equal(saved.elements[0].path.length, 3);
  assert.equal(saved.elements[0].path[1].y, 2.5);
  assert.deepEqual(saved.couplings, [{ node_i: "N2", node_j: "N3", dofs: ["ux", "uy"] }]);
  assert.equal(saved.loads.elements[0].mz, "3.5 kN*m/m");

  const judgement = h.systemJudgementText({
    summary: {
      system: {
        degrees_of_freedom: 0,
        joints: 5,
        members: 3,
        hinged_connections: 0,
        restraints: 4,
        coupled_dofs: 2,
        pin_joints: 0,
        classification: "determinate",
      },
    },
  });
  assert.match(judgement, /2（耦合自由度）/);
});

// 3. Static Undo/Redo preserves materials/sections/toolbar & import pushes undo history instead of clearing
check(() => {
  const h = createHarness();
  h.state.nodes.push({ id: "N1", x: 0, y: 0, restraints: { ux: true, uy: true, rz: true } });
  h.importProject({
    schema: "cms-static-project@1",
    application: "computational-mechanics-solver",
    module: "statics",
    materials: [{ id: "alu", E: "70 GPa", nu: 0.33 }],
    sections: [{ id: "thin", A: "2500 mm^2", I: "5000000 mm^4" }],
    nodes: [
      { id: "N1", x: "0 m", y: "0 m", restraints: ["ux", "uy", "rz"] },
      { id: "N2", x: "3 m", y: "0 m", restraints: [] },
    ],
    elements: [{ id: "E1", node_i: "N1", node_j: "N2", material: "alu", section: "thin", type: "frame", geometry: "straight" }],
    loads: { nodes: [{ node: "N2", fx: "0 N", fy: "-10 kN", mz: "0 N*m" }], elements: [] },
  });
  assert.equal(h.state.undoStack.length, 1);
  assert.equal(h.getEl("materialE").value, "70 GPa");

  // Individual static load deletion via #staticLoadList delete button
  const loadList = h.getEl("staticLoadList");
  assert.equal(loadList.children.length, 1);
  const delBtn = loadList.children[0].children.find((c) => c.tagName === "BUTTON");
  loadList.dispatchEvent("click", { target: delBtn });
  assert.equal(h.state.loads.length, 0);
  assert.equal(h.state.nodes.length, 2);

  // Undo restores deleted load; second undo restores pre-import state & toolbar E
  h.undo();
  assert.equal(h.state.loads.length, 1);
  h.undo();
  assert.equal(h.state.nodes.length, 1);
  assert.equal(h.getEl("materialE").value, "200 GPa");
});

// 4. Curved member length display, freeform scaling & graceful error handling
check(() => {
  const h = createHarness();
  h.importProject({
    schema: "cms-static-project@1",
    application: "computational-mechanics-solver",
    module: "statics",
    materials: [{ id: "steel", E: "200 GPa", nu: 0.3 }],
    sections: [{ id: "default", A: "10000 mm^2", I: "80000000 mm^4" }],
    nodes: [
      { id: "N1", x: "0 m", y: "0 m", restraints: ["ux", "uy", "rz"] },
      { id: "N2", x: "3 m", y: "2 m", restraints: [] },
    ],
    elements: [{ id: "E1", node_i: "N1", node_j: "N2", material: "steel", section: "default", type: "frame", geometry: "right_angle" }],
    loads: { nodes: [], elements: [] },
  });
  h.state.selected = { type: "element", id: "E1" };
  h.syncSelectionInfo();
  // Arc length of 3x2 right angle is 5 m, not chord 3.606 m
  assert.match(h.getEl("selectionInfo").textContent, /长度=5\.000 m/);

  // Invalid unit input in elementLength must NOT throw; it shows toast
  h.getEl("elementLength").value = "10 kg";
  assert.doesNotThrow(() => h.setSelectedElementLength());
  assert.match(h.getEl("toast").textContent, /量纲|无法|单位/);
});

// 5. Dynamics input error safety, model auto-reset, imported v2 preservation, theme SVG, Ctrl+Shift+Z, stressStrain toggle
check(() => {
  const h = createHarness();
  // Welcome theme SVG preserved after applyTheme
  h.applyTheme("light", false);
  const welcomeBtn = h.getEl("welcomeThemeButton");
  assert.ok(welcomeBtn.querySelector("svg"), "welcomeThemeButton SVG icon must not be wiped");
  assert.equal(welcomeBtn.querySelector("span").textContent, "墨黑");

  // Dynamics invalid duration inside solveDynamics caught without throwing
  h.placeDynamicsObject({ x: 0, y: 0 });
  h.getEl("dynamicsDuration").value = "bad-duration";
  assert.doesNotThrow(() => h.solveDynamics());
  assert.match(h.getEl("dynamicsToast").textContent, /无效物理量|不支持的单位/);
  h.getEl("dynamicsDuration").value = "1 s";

  // Invalid mass in updateSelectedDynamicsObjectFromControls must NOT push dirty undo snapshot or throw
  const undoBefore = h.state.dynamics.undoStack.length;
  h.getEl("dynamicsMass").value = "5 m";
  assert.doesNotThrow(() => h.updateSelectedDynamicsObjectFromControls());
  assert.equal(h.state.dynamics.undoStack.length, undoBefore);
  h.getEl("dynamicsMass").value = "2 kg";

  // Toggling ground on and off resets dynamics.model back to independent-particle2d when no rigid features remain
  const groundToggle = h.getEl("dynamicsGroundToggle");
  groundToggle.checked = true;
  groundToggle.dispatchEvent("change");
  assert.equal(h.state.dynamics.model, "coupled-rigid-body2d");
  groundToggle.checked = false;
  groundToggle.dispatchEvent("change");
  assert.equal(h.state.dynamics.model, "independent-particle2d");

  // Ctrl+Shift+Z triggers Redo instead of Undo
  h.undoDynamics();
  const afterUndoGrounds = h.state.dynamics.grounds.length;
  assert.equal(afterUndoGrounds, 1);
  h.state.activeModule = "dynamics";
  h.document.dispatchEvent("keydown", { key: "Z", ctrlKey: true, shiftKey: true });
  assert.equal(h.state.dynamics.grounds.length, 0);

  // stressStrainToggle unchecking hides stress-strain chart even when solveOptions had stress_strain
  h.state.solveOptions = ["moment", "stress_strain"];
  h.state.result = {
    element_diagrams: {
      E1: [
        { x: 0, m: 1000, v: 0, n: 0, stress: 1e6, strain: 1e-5 },
        { x: 2, m: 0, v: 0, n: 0, stress: 0, strain: 0 },
      ],
    },
  };
  h.state.nodes = [
    { id: "N1", x: 0, y: 0, restraints: {} },
    { id: "N2", x: 2, y: 0, restraints: {} },
  ];
  h.state.elements = [{ id: "E1", node_i: "N1", node_j: "N2", type: "frame", geometry: "straight" }];
  h.getEl("momentToggle").checked = true;
  h.getEl("stressStrainToggle").checked = false;
  const diagramCtx = h.getEl("diagramCanvas").getContext();
  diagramCtx.calls.length = 0;
  h.drawDiagrams();
  const texts = diagramCtx.calls.filter((c) => c[0] === "fillText").map((c) => c[1]);
  assert.equal(texts.some((t) => t.includes("σ") || t.includes("MPa")), false);
});

// 6. Non-JSON 502 gateway response handled cleanly in solveProject
(async () => {
  const h = createHarness(async () => ({
    ok: false,
    status: 502,
    headers: { get: () => "text/html" },
    text: async () => "<html><body>502 Bad Gateway</body></html>",
    json: async () => {
      throw new SyntaxError("Unexpected token '<'");
    },
  }));
  h.state.nodes = [
    { id: "N1", x: 0, y: 0, restraints: { ux: true, uy: true, rz: true } },
    { id: "N2", x: 2, y: 0, restraints: { ux: false, uy: false, rz: false } },
  ];
  h.state.elements = [{ id: "E1", node_i: "N1", node_j: "N2", material: "steel", section: "default", type: "frame", geometry: "straight" }];
  await h.solveProject("whole");
  assert.doesNotMatch(h.getEl("resultText").textContent, /Unexpected token/);
  assert.match(h.getEl("resultText").textContent, /502/);

  console.log(`frontend-ui-regressions: ${checks + 1} checks passed`);
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
