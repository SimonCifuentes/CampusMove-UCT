import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { Empty, Status } from "./ui";

describe("shared UI", () => {
  it("renders backend decision states", () => {
    render(<><Status value="ALLOW"/><Status value="PENDING_GUARD"/><Status value="DENY"/></>);
    expect(screen.getByText("ALLOW")).toHaveClass("badge-success");
    expect(screen.getByText("PENDING GUARD")).toHaveClass("badge-warning");
    expect(screen.getByText("DENY")).toHaveClass("badge-danger");
  });
  it("provides an empty state", () => {
    render(<Empty title="Sin sesiones"/>);
    expect(screen.getByText("Sin sesiones")).toBeInTheDocument();
  });
});
