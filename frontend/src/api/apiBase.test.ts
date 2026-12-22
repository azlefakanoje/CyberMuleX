import { describe, expect, it } from "vitest";
import { deployedApiBaseError } from "./apiBase";

describe("deployed API base URL", () => {
  it("accepts an https origin, with or without a trailing slash", () => {
    expect(deployedApiBaseError("https://cybermulex-api.onrender.com")).toBeNull();
    expect(deployedApiBaseError(" https://cybermulex-api.onrender.com/ ")).toBeNull();
  });

  it.each([
    [undefined, "not set"],
    ["", "not set"],
    ["cybermulex-api.onrender.com", "not a valid URL"],
    ["http://cybermulex-api.onrender.com", "must use https"],
    ["https://localhost:8000", "localhost"],
    ["https://127.0.0.1", "localhost"],
    ["https://api.example.com/api", "origin only"],
    ["https://user:pw@api.example.com", "origin only"],
  ])("rejects %s", (value, message) => {
    expect(deployedApiBaseError(value)).toContain(message);
  });
});
