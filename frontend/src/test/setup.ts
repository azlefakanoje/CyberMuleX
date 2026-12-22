import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";
import { clearAccessToken, setSessionEndHandler } from "../api/client";

afterEach(() => {
  cleanup();
  window.sessionStorage.clear();
  clearAccessToken();
  setSessionEndHandler(null);
});
