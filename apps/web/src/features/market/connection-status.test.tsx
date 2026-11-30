import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ConnectionStatus } from "@/features/market/connection-status";

describe("ConnectionStatus", () => {
  it("shows the live feed state", () => {
    render(<ConnectionStatus status={{ connection: "connected", detail: null }} />);
    expect(screen.getByText("Live")).toBeInTheDocument();
  });

  it("shows a reconnect detail", () => {
    render(
      <ConnectionStatus
        status={{ connection: "reconnecting", detail: "Connection to the market service closed" }}
      />,
    );
    expect(screen.getByText("Reconnecting")).toBeInTheDocument();
    expect(screen.getByText("Connection to the market service closed")).toBeInTheDocument();
  });
});
