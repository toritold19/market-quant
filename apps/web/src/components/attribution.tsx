const NOTICE_MARK = "TradingView Lightweight Charts\u2122";
const NOTICE_COPYRIGHT = "Copyright (\u0441) 2025 TradingView, Inc.";

export function Attribution() {
  return (
    <footer className="border-t px-4 py-3 text-xs text-muted-foreground sm:px-6">
      <p>{NOTICE_MARK}</p>
      <p>
        {NOTICE_COPYRIGHT}{" "}
        <a
          className="underline decoration-border underline-offset-2 hover:text-foreground"
          href="https://www.tradingview.com/"
          target="_blank"
          rel="noreferrer"
        >
          https://www.tradingview.com/
        </a>
      </p>
    </footer>
  );
}
