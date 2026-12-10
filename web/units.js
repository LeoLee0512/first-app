"use strict";

(function exposeUnits(root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.Units = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function createUnits() {
  const DEG_TO_RAD = Math.PI / 180;

  const UNIT_FACTORS = Object.freeze({
    "": 1,
    "1": 1,
    m: 1,
    cm: 1e-2,
    mm: 1e-3,
    "m^2": 1,
    "cm^2": 1e-4,
    "mm^2": 1e-6,
    "m^3": 1,
    "cm^3": 1e-6,
    "mm^3": 1e-9,
    "m^4": 1,
    "cm^4": 1e-8,
    "mm^4": 1e-12,
    N: 1,
    kN: 1e3,
    MN: 1e6,
    "N/m": 1,
    "kN/m": 1e3,
    "MN/m": 1e6,
    "N/mm": 1e3,
    "N/mm^2": 1e6,
    "N*m": 1,
    "kN*m": 1e3,
    "MN*m": 1e6,
    "N*m/m": 1,
    "kN*m/m": 1e3,
    "N*s": 1,
    "kN*s": 1e3,
    Pa: 1,
    kPa: 1e3,
    MPa: 1e6,
    GPa: 1e9,
    kg: 1,
    g: 1e-3,
    "kg/m^3": 1,
    "g/cm^3": 1e3,
    s: 1,
    ms: 1e-3,
    "m/s": 1,
    "km/h": 1 / 3.6,
    "m/s^2": 1,
    rad: 1,
    deg: DEG_TO_RAD,
    "rad/s": 1,
    "deg/s": DEG_TO_RAD,
    "rad/s^2": 1,
    "deg/s^2": DEG_TO_RAD,
    C: 1,
    mC: 1e-3,
    uC: 1e-6,
    nC: 1e-9,
    T: 1,
    mT: 1e-3,
    "N/C": 1,
    "V/m": 1,
    "kV/m": 1e3,
  });

  const UNIT_DIMENSIONS = Object.freeze({
    "": "dimensionless",
    "1": "dimensionless",
    m: "length",
    cm: "length",
    mm: "length",
    "m^2": "area",
    "cm^2": "area",
    "mm^2": "area",
    "m^3": "volume",
    "cm^3": "volume",
    "mm^3": "volume",
    "m^4": "inertia",
    "cm^4": "inertia",
    "mm^4": "inertia",
    N: "force",
    kN: "force",
    MN: "force",
    "N/m": "force_per_length",
    "kN/m": "force_per_length",
    "MN/m": "force_per_length",
    "N/mm": "force_per_length",
    "N/mm^2": "pressure",
    "N*m": "moment",
    "kN*m": "moment",
    "MN*m": "moment",
    "N*m/m": "moment_per_length",
    "kN*m/m": "moment_per_length",
    "N*s": "impulse",
    "kN*s": "impulse",
    Pa: "pressure",
    kPa: "pressure",
    MPa: "pressure",
    GPa: "pressure",
    kg: "mass",
    g: "mass",
    "kg/m^3": "density",
    "g/cm^3": "density",
    s: "time",
    ms: "time",
    "m/s": "velocity",
    "km/h": "velocity",
    "m/s^2": "acceleration",
    rad: "angle",
    deg: "angle",
    "rad/s": "angular_velocity",
    "deg/s": "angular_velocity",
    "rad/s^2": "angular_acceleration",
    "deg/s^2": "angular_acceleration",
    C: "charge",
    mC: "charge",
    uC: "charge",
    nC: "charge",
    T: "magnetic_field",
    mT: "magnetic_field",
    "N/C": "electric_field",
    "V/m": "electric_field",
    "kV/m": "electric_field",
  });

  const UNIT_ALIASES = Object.freeze({
    m2: "m^2",
    cm2: "cm^2",
    mm2: "mm^2",
    m3: "m^3",
    cm3: "cm^3",
    mm3: "mm^3",
    m4: "m^4",
    cm4: "cm^4",
    mm4: "mm^4",
    "m/s2": "m/s^2",
    "rad/s2": "rad/s^2",
    "deg/s2": "deg/s^2",
    "kg/m3": "kg/m^3",
    "g/cm3": "g/cm^3",
    "°": "deg",
    degree: "deg",
    degrees: "deg",
    "μC": "uC",
    "µC": "uC",
  });

  const QUANTITY_RE = /^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)\s*([^\r\n]*?)\s*$/i;

  function normalizeUnit(unit) {
    const normalized = String(unit || "")
      .trim()
      .replaceAll("²", "^2")
      .replaceAll("³", "^3")
      .replaceAll("⁴", "^4")
      .replaceAll("·", "*")
      .replaceAll("⋅", "*")
      .replace(/\s+/g, "");
    return UNIT_ALIASES[normalized] || normalized;
  }

  function unitFactor(unit) {
    const normalized = normalizeUnit(unit);
    if (!Object.prototype.hasOwnProperty.call(UNIT_FACTORS, normalized)) {
      throw new Error(`不支持的单位：${unit || "(空)"}`);
    }
    return UNIT_FACTORS[normalized];
  }

  function quantityFactor(unit, expectedUnit = "") {
    const conversion = unitFactor(unit);
    const normalized = normalizeUnit(unit);
    const expected = normalizeUnit(expectedUnit);
    if (expected && normalized !== expected) {
      const actualDimension = UNIT_DIMENSIONS[normalized];
      const expectedDimension = UNIT_DIMENSIONS[expected];
      if (actualDimension !== expectedDimension) {
        throw new Error(
          `单位量纲不匹配：“${unit}”（${actualDimension}）与期望单位“${expectedUnit}”（${expectedDimension}）不兼容。`
        );
      }
    }
    return conversion;
  }

  function parseQuantity(value, defaultUnit = "") {
    if (typeof value === "boolean") {
      throw new Error("无效物理量：布尔值不能作为物理量。");
    }
    if (typeof value === "number") {
      if (!Number.isFinite(value)) throw new Error(`无效物理量：${value}`);
      return value * unitFactor(defaultUnit);
    }
    if (value && typeof value === "object" && !Array.isArray(value) && "value" in value) {
      const rawValue = value.value;
      const rawUnit = value.unit;
      const outerUnit = rawUnit === undefined || rawUnit === null || rawUnit === "" ? defaultUnit : String(rawUnit);
      if (typeof rawValue === "boolean" || rawValue === null || rawValue === undefined || typeof rawValue === "object") {
        throw new Error(`无效物理量：${String(rawValue)}`);
      }
      if (typeof rawValue === "number") {
        if (!Number.isFinite(rawValue)) throw new Error(`无效物理量：${rawValue}`);
        return rawValue * quantityFactor(outerUnit, defaultUnit);
      }
      if (typeof rawValue === "string") {
        const innerText = rawValue.trim();
        const innerMatch = QUANTITY_RE.exec(innerText);
        if (!innerMatch) throw new Error(`无效物理量：${rawValue}`);
        const numeric = Number(innerMatch[1]);
        if (!Number.isFinite(numeric)) throw new Error(`无效物理量：${rawValue}`);
        const innerUnit = innerMatch[2];
        if (innerUnit) {
          if (rawUnit !== undefined && rawUnit !== null && rawUnit !== "" && normalizeUnit(innerUnit) !== normalizeUnit(outerUnit)) {
            throw new Error(`物理量对象单位冲突：${innerUnit} 与 ${outerUnit} 不一致。`);
          }
          return numeric * quantityFactor(innerUnit, defaultUnit);
        }
        return numeric * quantityFactor(outerUnit, defaultUnit);
      }
      throw new Error(`无效物理量：${String(rawValue)}`);
    }
    if (typeof value !== "string") {
      throw new Error(`无效物理量：${String(value)}`);
    }
    const text = value.trim();
    if (!text) throw new Error("无效物理量：输入不能为空。");
    const match = QUANTITY_RE.exec(text);
    if (!match) throw new Error(`无效物理量：${text}`);
    const numeric = Number(match[1]);
    if (!Number.isFinite(numeric)) throw new Error(`无效物理量：${text}`);
    return numeric * quantityFactor(match[2] || defaultUnit, defaultUnit);
  }

  function quantityToText(value, defaultUnit) {
    if (value == null) return `0 ${defaultUnit}`;
    if (typeof value === "number") return `${value} ${defaultUnit}`;
    if (typeof value === "object" && !Array.isArray(value) && "value" in value) {
      return `${value.value} ${value.unit || defaultUnit}`;
    }
    return String(value);
  }

  return { UNIT_FACTORS, UNIT_DIMENSIONS, normalizeUnit, unitFactor, parseQuantity, quantityToText };
});
