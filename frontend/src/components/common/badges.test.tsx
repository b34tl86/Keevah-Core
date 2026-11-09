import { render, screen } from "@testing-library/react";
import { RoleBadge } from "./badges";

describe("RoleBadge", () => {
  it("labels member roles and operators", () => {
    render(
      <>
        {(["owner", "admin", "manager", "staff", "operator"] as const).map((r) => (
          <RoleBadge key={r} role={r} />
        ))}
      </>,
    );
    for (const label of ["Owner", "Admin", "Manager", "Staff", "Operator"]) expect(screen.getByText(label)).toBeInTheDocument();
  });

  it("shows a role it doesn't know by its own name", () => {
    render(<RoleBadge role="front_desk" />);
    expect(screen.getByText("Front desk")).toBeInTheDocument();
  });
});
