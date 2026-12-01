import type { FeedStatus } from "@/types/market";

const LABEL: Record<FeedStatus["connection"], string> = {
  connecting: "conectando",
  connected: "conectado",
  reconnecting: "reconectando",
  disconnected: "desconectado",
};

const DOT: Record<FeedStatus["connection"], string> = {
  connecting: "bg-[#8a8880]",
  connected: "bg-[#d5d4ce]",
  reconnecting: "bg-[#d4a35b]",
  disconnected: "bg-[#8a8880]",
};

export function ConnectionStatus({ status }: { status: FeedStatus }) {
  return (
    <div className="flex items-center gap-2 text-sm" aria-live="polite">
      <span className={`size-2 rounded-full ${DOT[status.connection]}`} aria-hidden="true" />
      <span>{LABEL[status.connection]}</span>
      {status.detail ? <span className="text-muted-foreground">{status.detail}</span> : null}
    </div>
  );
}
