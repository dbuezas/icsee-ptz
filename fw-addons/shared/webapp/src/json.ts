// Reading the JSON the camera sends. Its shape varies by model and firmware, so nothing is assumed: each value is
// read through these helpers, which give an empty value of the wanted kind when it is missing or of another type.
import type { Json } from "./ui";

export type JsonObj = { [k: string]: Json };
export const isObj = (v: Json | undefined): v is JsonObj => !!v && typeof v == "object" && !Array.isArray(v);
export const obj = (v: Json | undefined): JsonObj => (isObj(v) ? v : {});
export const arr = (v: Json | undefined): Json[] => (Array.isArray(v) ? v : []);
export const str = (v: Json | undefined): string => (typeof v == "string" ? v : typeof v == "number" ? String(v) : "");
export const num = (v: Json | undefined): number => (typeof v == "number" ? v : typeof v == "string" && v.trim() ? Number(v) : NaN);
// a value inside: get(v, "a", 0, "b") = v.a[0].b, or undefined
export const get = (v: Json | undefined, ...path: (string | number)[]): Json | undefined =>
  path.reduce<Json | undefined>((x, k) => (Array.isArray(x) ? x[+k] : isObj(x) ? x[k] : undefined), v);
// Sofia's hex numbers ("0x00000001") and plain numbers alike
export const hx = (v: Json | undefined): number => (typeof v == "string" ? parseInt(v, 16) || 0 : typeof v == "number" ? v : 0);
