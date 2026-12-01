import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ConnectionStatus } from "@/features/market/connection-status";

describe("ConnectionStatus", () => {
  it("shows the socket as connected without calling a feed live", () => {
    render(<ConnectionStatus status={{ connection: "connected", detail: null }} />);
    expect(screen.getByText("conectado")).toBeInTheDocument();
    expect(screen.queryByText("Live")).not.toBeInTheDocument();
    expect(screen.queryByText("en vivo")).not.toBeInTheDocument();
  });

  it("shows a reconnect detail", () => {
    render(
      <ConnectionStatus
        status={{ connection: "reconnecting", detail: "Connection to the market service closed" }}
      />,
    );
    expect(screen.getByText("reconectando")).toBeInTheDocument();
    expect(screen.getByText("Connection to the market service closed")).toBeInTheDocument();
  });
});
