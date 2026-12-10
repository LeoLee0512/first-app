"use strict";

const assert = require("node:assert/strict");
const Units = require("../web/units.js");

function close(actual, expected, tolerance = Math.max(1, Math.abs(expected)) * 1e-12) {
  assert.ok(Math.abs(actual - expected) <= tolerance, `${actual} != ${expected}`);
}

close(Units.parseQuantity("10000 mm^2", "m^2"), 0.01);
close(Units.parseQuantity("10000 mm²", "m^2"), 0.01);
close(Units.parseQuantity("80000000 mm^4", "m^4"), 8e-5);
close(Units.parseQuantity("80000000 mm⁴", "m^4"), 8e-5);
assert.equal(Units.parseQuantity("200 GPa", "Pa"), 2e11);
assert.equal(Units.parseQuantity("5 kN/m", "N/m"), 5000);
assert.equal(Units.parseQuantity("2 kN*m", "N*m"), 2000);
assert.equal(Units.parseQuantity("2 kN·m", "N*m"), 2000);

const area = Units.parseQuantity("10000 mm^2", "m^2");
const inertia = Units.parseQuantity("80000000 mm^4", "m^4");
const moment = Units.parseQuantity("45 kN*m", "N*m");
const extremeFiber = Math.sqrt(area) / 2;
const stress = (moment * extremeFiber) / inertia;
close(stress, 28.125e6);

assert.throws(() => Units.parseQuantity("10 mystery", "N"), /不支持的单位/);
assert.throws(() => Units.parseQuantity("10 m", "N"), /量纲不匹配|不兼容/);
assert.throws(() => Units.parseQuantity("5 s", "kg"), /量纲不匹配|不兼容/);
assert.throws(() => Units.parseQuantity("100 kN", "m^2"), /量纲不匹配|不兼容/);
assert.throws(() => Units.parseQuantity("3 kN*m", "N*m/m"), /量纲不匹配|不兼容/);
assert.throws(() => Units.parseQuantity({ value: "10 m", unit: "m" }, "kg"), /量纲不匹配|不兼容/);
assert.throws(() => Units.parseQuantity(true, "N"), /无效物理量|布尔/);
assert.throws(() => Units.parseQuantity({ value: true }, "N"), /无效物理量|布尔/);
assert.throws(() => Units.parseQuantity([], "N"), /无效物理量/);
assert.throws(() => Units.parseQuantity("   ", "N"), /无效物理量/);

close(Units.parseQuantity("180 deg", "rad"), Math.PI);
close(Units.parseQuantity("90 °", "rad"), Math.PI / 2);
assert.equal(Units.parseQuantity("1", "1"), 1);

console.log("frontend-units: 22 checks passed");
