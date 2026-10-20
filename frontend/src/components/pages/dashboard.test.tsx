import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Dashboard } from "./dashboard";

vi.mock("./guard", () => ({ GuardPage: () => <div>Panel operativo de guardia</div> }));
vi.mock("./manager", () => ({ ManagerPage: () => <div>Panel operativo de encargado</div> }));

const baseUser = { id: 1, email: "actor@uct.local", full_name: "Actor CampusMove", is_active: true };

describe("role-specific home dashboard", () => {
  it("opens the guard operations panel instead of the user mobility dashboard", () => {
    render(<Dashboard user={{ ...baseUser, roles: ["GUARD"] }}/>);
    expect(screen.getByText("Panel operativo de guardia")).toBeInTheDocument();
    expect(screen.queryByText("MI MOVILIDAD")).not.toBeInTheDocument();
  });

  it("opens the manager operations panel instead of the user mobility dashboard", () => {
    render(<Dashboard user={{ ...baseUser, roles: ["MANAGER"] }}/>);
    expect(screen.getByText("Panel operativo de encargado")).toBeInTheDocument();
    expect(screen.queryByText("MI MOVILIDAD")).not.toBeInTheDocument();
  });
});
