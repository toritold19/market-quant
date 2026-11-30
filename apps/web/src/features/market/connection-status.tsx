import type { FeedStatus } from "@/types/market";

const LABEL: Record<FeedStatus["connection"], string> = {
  connecting: "Connecting",
  connected: "Live",
  reconnecting: "Reconnecting",
  disconnected: "Disconnected",
};

const DOT: Record<FeedStatus["connection"], string> = {
  connecting: "bg-amber-300",
  connected: "bg-[#2fad90]",
  reconnecting: "bg-amber-300",
  disconnected: "bg-[#d4655b]",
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
