import { fireEvent, render, screen } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AuthContext, type AuthContextValue } from "../../auth/context";
import { TEST_INVESTIGATOR } from "../../test/http";
import { AmbientBackdrop } from "./AmbientBackdrop";
import { AppShell } from "./AppShell";

function authValue(overrides: Partial<AuthContextValue> = {}): AuthContextValue {
  return {
    status: "authenticated",
    investigator: TEST_INVESTIGATOR,
    expiresAt: Date.now() + 3_600_000,
    notice: null,
    login: vi.fn(),
    completeSignIn: vi.fn(),
    refreshInvestigator: vi.fn(),
    logout: vi.fn(),
    ...overrides,
  };
}

function renderShell(value = authValue()) {
  return render(
    <AuthContext.Provider value={value}>
      <MemoryRouter initialEntries={["/status"]}>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="/status" element={<Link to="/other">Go to other</Link>} />
            <Route path="/other" element={<p>Other page</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  );
}

describe("AppShell visuals", () => {
  it("wraps routed content in a page-transition container that remounts on navigation", () => {
    renderShell();
    const first = screen.getByTestId("page-transition");
    expect(first.className).toBe("page");
    fireEvent.click(screen.getByRole("link", { name: "Go to other" }));
    expect(screen.getByText("Other page")).toBeTruthy();
    const second = screen.getByTestId("page-transition");
    expect(second).not.toBe(first);
    expect(first.isConnected).toBe(false);
  });

  it("marks the active navigation item and keeps nav icons decorative", () => {
    renderShell();
    const link = screen.getByRole("link", { name: "System status" });
    expect(link.className).toContain("nav__link--active");
    expect(link.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("offers a skip link to the main content", () => {
    renderShell();
    const skip = screen.getByRole("link", { name: "Skip to content" });
    expect(skip.getAttribute("href")).toBe("#main-content");
    expect(document.getElementById("main-content")?.tagName).toBe("MAIN");
  });

  it("still signs out through the auth context", () => {
    const value = authValue();
    renderShell(value);
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(value.logout).toHaveBeenCalledWith("You have signed out.");
  });
});

describe("AmbientBackdrop", () => {
  it("is decorative only: hidden from assistive technology and without focusable content", () => {
    render(<AmbientBackdrop />);
    const backdrop = screen.getByTestId("ambient-backdrop");
    expect(backdrop.getAttribute("aria-hidden")).toBe("true");
    expect(backdrop.querySelectorAll("a, button, input, [tabindex]").length).toBe(0);
    expect(backdrop.textContent).toBe("");
  });

  it("scrolls the active section into view in the navigation (narrow screens scroll the nav)", () => {
    const calls: Array<{ el: Element; opts: unknown }> = [];
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (this: Element, opts?: unknown) {
      calls.push({ el: this, opts });
    } as typeof Element.prototype.scrollIntoView;
    try {
      renderShell();
      expect(calls.length).toBeGreaterThan(0);
      expect(calls.at(-1)!.el.textContent).toContain("System status");
      expect(calls.at(-1)!.opts).toEqual({ block: "nearest", inline: "nearest" });
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });
});
