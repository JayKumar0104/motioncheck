import { describe, expect, it } from "vitest";
import { decAdd, decSub, describeTolerance, deviations, parseQty, showRational, signed, symmetric, toStored } from "./decimal";

describe("exact tolerance entry", () => {
  it("adds and subtracts decimals exactly (no binary floating point)", () => {
    expect(decAdd("0.1", "0.2")).toBe("0.3");
    expect(decSub("1.80", "0.15")).toBe("1.65");
    expect(decSub("0", "0.005")).toBe("-0.005");
    expect(decAdd("0.49800000000000000001", "0")).toBe("0.49800000000000000001");
  });
  it("keeps the written precision of nominal ± tolerance", () => {
    expect(symmetric("1.80", "0.1")).toEqual({ lower: "1.70", upper: "1.90" });
    expect(symmetric("5", "0.30")).toEqual({ lower: "4.70", upper: "5.30" });
    expect(deviations("1.35", "0.25", "0")).toEqual({ lower: "1.35", upper: "1.60" });
    expect(symmetric("1", "-0.1")).toBeNull();
  });
  it("recognises symmetric and asymmetric ranges", () => {
    expect(describeTolerance("1.6", "1.44", "1.76")).toEqual({ kind: "symmetric", tol: "0.16" });
    expect(describeTolerance("1.35", "1.35", "1.60")).toEqual({ kind: "deviations", plus: "0.25", minus: "0" });
  });
  it("stores an explicit unit for every typed value", () => {
    expect(toStored("1.8", "mm")).toBe("1.8 mm");
    expect(toStored("0.07in", "mm")).toBe("0.07 in");
    expect(toStored("20 thou", "mm")).toBe("20 thou");
    expect(toStored("12", "um")).toBe("12 um");
    expect(toStored("1e-3", "mm")).toBe("1e-3");          // invalid text is kept verbatim for the server to name
    expect(parseQty("2 furlongs", "mm")).toBeNull();
    expect(toStored("1.50 MM", "mm")).toBe("1.50 MM");       // kept verbatim: the server names bad_unit (lane Q D7)
    expect(toStored("3 µm", "mm")).toBe("3 µm");
  });
});

describe("display of exact rationals", () => {
  it("shows terminating values exactly and marks conversions that are not", () => {
    expect(showRational("-1/20", "mm")).toEqual({ text: "-0.05", exact: true });
    expect(showRational("1/3", "mm", 4)).toEqual({ text: "0.3333", exact: false });
    expect(showRational("127/5", "in")).toEqual({ text: "1", exact: true });
    expect(showRational("9/5", "in", 6).exact).toBe(false);          // 1.8 mm in inches does not terminate
    expect(showRational("1/20", "um")).toEqual({ text: "50", exact: true });
  });
  it("signs margins explicitly", () => {
    expect(signed("0.05")).toBe("+0.05");
    expect(signed("-0.05")).toBe("−0.05");
    expect(signed("0")).toBe("0");
  });
});
