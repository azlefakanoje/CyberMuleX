import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Pagination, pageCount } from "./Pagination";

describe("Pagination", () => {
  it("shows range and position and moves between pages", () => {
    const onPageChange = vi.fn();
    render(<Pagination page={2} pageSize={10} total={25} onPageChange={onPageChange} itemLabel="cases" />);
    expect(screen.getByText("Showing 11–20 of 25 cases")).toBeTruthy();
    expect(screen.getByText("Page 2 of 3")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    expect(onPageChange.mock.calls).toEqual([[3], [1]]);
  });

  it("disables controls at the edges and while disabled", () => {
    const { rerender } = render(<Pagination page={1} pageSize={10} total={5} onPageChange={() => {}} />);
    expect(screen.getByRole("button", { name: "Previous" })).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "Next" })).toHaveProperty("disabled", true);
    rerender(<Pagination page={2} pageSize={10} total={50} onPageChange={() => {}} disabled />);
    expect(screen.getByRole("button", { name: "Next" })).toHaveProperty("disabled", true);
  });

  it("reports a page beyond the results without an impossible range", () => {
    render(<Pagination page={5} pageSize={10} total={12} onPageChange={() => {}} itemLabel="cases" />);
    expect(screen.getByText("0 of 12 cases")).toBeTruthy();
  });

  it("offers the page sizes", () => {
    const onPageSizeChange = vi.fn();
    render(<Pagination page={1} pageSize={25} total={30} pageSizes={[10, 25]} onPageChange={() => {}} onPageSizeChange={onPageSizeChange} />);
    fireEvent.change(screen.getByLabelText("Rows per page"), { target: { value: "10" } });
    expect(onPageSizeChange).toHaveBeenCalledWith(10);
  });

  it("never reports zero pages", () => {
    expect(pageCount(0, 25)).toBe(1);
    expect(pageCount(26, 25)).toBe(2);
  });
});
