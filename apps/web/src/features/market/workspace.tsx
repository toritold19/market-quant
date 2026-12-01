import { formatPercent, formatPrice } from "@/features/market/format";
import { formatInZone, OVERLAY_TOGGLES } from "@/features/market/session-levels";
import type { OverlayId } from "@/features/market/session-levels";
import type { SessionOccurrence, SessionQuality, SessionSnapshot, SessionState } from "@/types/market";

const STATE_LABEL: Record<SessionState, string> = {
  active: "activa",
  completed: "completada",
  upcoming: "próxima",
};

const QUALITY_LABEL: Record<SessionQuality, string> = {
  complete: "completa",
  provisional: "provisional",
  partial: "parcial",
  unavailable: "no disponible",
};

export function OverviewStrip({
  snapshot,
  priceDecimals,
  dailyChange,
  displayZone,
  zones,
  onZone,
}: {
  snapshot: SessionSnapshot | null;
  priceDecimals: number;
  dailyChange: string | null;
  displayZone: string;
  zones: string[];
  onZone: (zone: string) => void;
}) {
  const active = snapshot?.occurrences.find((item) => item.state === "active") ?? null;
  const transition = snapshot?.next_transition ?? null;
  const daily = snapshot?.daily?.levels;
  return (
    <section
      aria-label="Resumen"
      className="grid gap-2 border-b border-white/10 px-3 py-2 text-xs sm:grid-cols-2 xl:grid-cols-7"
    >
      <Metric label="24h" value={dailyChange ? formatPercent(dailyChange) : "—"} />
      <Metric label="Apertura UTC" value={levelText(daily?.open, daily?.quality, priceDecimals)} />
      <Metric label="Máximo UTC" value={levelText(daily?.high, daily?.quality, priceDecimals)} />
      <Metric label="Mínimo UTC" value={levelText(daily?.low, daily?.quality, priceDecimals)} />
      <Metric
        label="Sesión"
        value={active ? `${active.name} · ${STATE_LABEL[active.state]}` : "ninguna activa"}
      />
      <Metric
        label="Próximo cambio"
        value={
          transition
            ? `${transition.name} ${transition.kind === "open" ? "abre" : "cierra"} · ${formatInZone(transition.at_ms, displayZone)}`
            : "—"
        }
      />
      <div className="min-w-0">
        <p className="text-[10px] tracking-wide text-[#8a8880] uppercase">Zona horaria</p>
        <select
          aria-label="Zona horaria"
          className="mt-1 h-6 max-w-full border border-white/10 bg-[#070808] text-[11px]"
          value={displayZone}
          onChange={(event) => onZone(event.target.value)}
        >
          {zones.map((zone) => (
            <option key={zone} value={zone}>
              {zone}
            </option>
          ))}
        </select>
        <p className="mt-1 text-[10px] text-[#8a8880]">Referencia no verificada</p>
      </div>
    </section>
  );
}

export function SessionBoard({
  snapshot,
  priceDecimals,
  sizeDecimals,
  displayZone,
  expanded,
}: {
  snapshot: SessionSnapshot | null;
  priceDecimals: number;
  sizeDecimals: number;
  displayZone: string;
  expanded: boolean;
}) {
  if (!snapshot) {
    return (
      <section aria-label="Sesiones" className="border-b border-white/10 px-3 py-2 text-xs text-[#8a8880]">
        Sesiones no disponibles.
      </section>
    );
  }
  const windows = snapshot.session_profile?.windows ?? [];
  const ids = windows.length > 0 ? windows.map((window) => window.window_id) : uniqueIds(snapshot.occurrences);
  return (
    <section aria-label="Sesiones" className="border-b border-white/10 px-3 py-2">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xs font-medium tracking-wide uppercase">Sesiones analíticas</h2>
        <p className="text-[11px] text-[#8a8880]">
          Fuente: {snapshot.source_resolution ? `velas ${snapshot.source_resolution}` : "sin velas"}.{" "}
          {snapshot.source_note} Lighter: {snapshot.exchange_availability.status}.
        </p>
      </div>
      {ids.length === 0 ? (
        <p className="text-xs text-[#8a8880]">{snapshot.source_note}</p>
      ) : (
        <div className="grid gap-2 lg:grid-cols-3">
          {ids.map((id) => (
            <SessionCard
              key={id}
              occurrences={snapshot.occurrences.filter((item) => item.window_id === id)}
              priceDecimals={priceDecimals}
              sizeDecimals={sizeDecimals}
              displayZone={displayZone}
              expanded={expanded}
            />
          ))}
        </div>
      )}
      {expanded ? <UtcDayLevels snapshot={snapshot} priceDecimals={priceDecimals} /> : null}
    </section>
  );
}

export function OverlayBar({
  enabled,
  onToggle,
}: {
  enabled: readonly OverlayId[];
  onToggle: (id: OverlayId) => void;
}) {
  return (
    <div className="flex flex-wrap gap-1" role="group" aria-label="Capas del gráfico">
      {OVERLAY_TOGGLES.map((toggle) => {
        const on = enabled.includes(toggle.id);
        return (
          <button
            key={toggle.id}
            type="button"
            aria-pressed={on}
            className={`border px-1.5 py-0.5 text-[10px] tracking-wide uppercase ${
              on ? "border-[#c4a574] text-[#d9d6c8]" : "border-white/10 text-[#8a8880]"
            }`}
            onClick={() => onToggle(toggle.id)}
          >
            {toggle.label}
          </button>
        );
      })}
    </div>
  );
}

function SessionCard({
  occurrences,
  priceDecimals,
  sizeDecimals,
  displayZone,
  expanded,
}: {
  occurrences: SessionOccurrence[];
  priceDecimals: number;
  sizeDecimals: number;
  displayZone: string;
  expanded: boolean;
}) {
  const primary =
    occurrences.find((item) => item.state === "active") ??
    occurrences.find((item) => item.state === "completed" && item.levels.quality !== "unavailable") ??
    occurrences.find((item) => item.state === "upcoming") ??
    occurrences[0];
  if (!primary) return null;
  const active = primary.state === "active";
  const others = occurrences.filter((item) => item !== primary);
  return (
    <article
      aria-label={primary.name}
      className={`min-w-0 border px-2 py-1.5 ${active ? "border-[#c4a574]" : "border-white/10"}`}
    >
      <header className="flex items-baseline justify-between gap-2">
        <h3 className="text-sm">{primary.name}</h3>
        <span className="text-[10px] tracking-wide text-[#8a8880] uppercase">
          {STATE_LABEL[primary.state]} · {QUALITY_LABEL[primary.levels.quality]}
        </span>
      </header>
      <dl className="mt-1 grid grid-cols-2 gap-x-2 text-[11px]">
        <Level term="Apertura" value={money(primary.levels.open, priceDecimals)} />
        <Level term="Máximo" value={money(primary.levels.high, priceDecimals)} />
        <Level term="Mínimo" value={money(primary.levels.low, priceDecimals)} />
        <Level term="Rango" value={rangeText(primary, priceDecimals)} />
        <Level term="Volumen" value={primary.levels.volume ? formatPrice(primary.levels.volume, sizeDecimals) : "—"} />
        <Level term="VWAP" value={vwapText(primary, priceDecimals)} />
      </dl>
      {gapText(primary.levels) ? (
        <p className="mt-1 text-[10px] text-[#8a8880]">{gapText(primary.levels)}</p>
      ) : null}
      {expanded ? (
        <p className="mt-1 text-[10px] text-[#8a8880]">
          {formatInZone(primary.start_ms, primary.timezone)} – {formatInZone(primary.end_ms, primary.timezone)}{" "}
          ({primary.timezone}) · {formatInZone(primary.start_ms, displayZone)} ({displayZone})
        </p>
      ) : null}
      {shownNote(primary.levels.note, primary.levels.quality) ? (
        <p className="mt-1 text-[10px] text-[#8a8880]">{shownNote(primary.levels.note, primary.levels.quality)}</p>
      ) : null}
      {others.length > 0 ? (
        <ul className="mt-1 text-[10px] text-[#8a8880]">
          {others.map((item) => (
            <li key={`${item.state}-${item.start_ms}`}>
              {STATE_LABEL[item.state]} · {formatInZone(item.start_ms, item.timezone)} ·{" "}
              {QUALITY_LABEL[item.levels.quality]}
            </li>
          ))}
        </ul>
      ) : null}
    </article>
  );
}

function Level({ term, value }: { term: string; value: string }) {
  return (
    <div className="flex justify-between gap-2 border-t border-white/5 py-0.5">
      <dt className="text-[#8a8880]">{term}</dt>
      <dd className="font-mono">{value}</dd>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <p className="text-[10px] tracking-wide text-[#8a8880] uppercase">{label}</p>
      <p className="truncate font-mono text-sm">{value}</p>
    </div>
  );
}

function levelText(value: string | null | undefined, quality: SessionQuality | undefined, decimals: number): string {
  if (!value || !quality || quality === "unavailable") return "no disponible";
  const shown = formatPrice(value, decimals);
  if (quality === "partial") return `${shown} · parcial`;
  if (quality === "provisional") return `${shown} · provisional`;
  return shown;
}

function money(value: string | null, decimals: number): string {
  return value ? formatPrice(value, decimals) : "—";
}

function rangeText(occurrence: SessionOccurrence, decimals: number): string {
  if (!occurrence.levels.range) return "—";
  const percent = occurrence.levels.range_percent ? ` · ${plainPercent(occurrence.levels.range_percent)}` : "";
  return `${formatPrice(occurrence.levels.range, decimals)}${percent}`;
}

function shownNote(note: string | null, quality: SessionQuality): string | null {
  if (!note) return null;
  if (quality === "complete" && !note.includes("aproximación") && !note.includes("Faltan")) return null;
  return note;
}

function plainPercent(value: string): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  return `${amount.toFixed(2)}%`;
}

function vwapText(occurrence: SessionOccurrence, decimals: number): string {
  if (!occurrence.levels.vwap) return "—";
  const price = formatPrice(occurrence.levels.vwap, decimals);
  if (occurrence.levels.vwap_basis === "candle_approximation") return `${price} aprox.`;
  if (occurrence.levels.vwap_basis === "trade") return `${price} operaciones`;
  return price;
}

function UtcDayLevels({ snapshot, priceDecimals }: { snapshot: SessionSnapshot; priceDecimals: number }) {
  const daily = snapshot.daily?.levels;
  const previous = snapshot.previous_day?.levels;
  return (
    <div className="mt-2 grid gap-2 lg:grid-cols-2">
      <article className="border border-white/10 px-2 py-1.5" aria-label="Día UTC">
        <h3 className="text-sm">Día UTC</h3>
        <p className="text-[10px] text-[#8a8880]">Límites del calendario UTC. No es el día de un futuro de oro.</p>
        <dl className="mt-1 grid grid-cols-3 gap-2 text-[11px]">
          <Level term="Apertura UTC" value={levelText(daily?.open, daily?.quality, priceDecimals)} />
          <Level term="Máximo UTC" value={levelText(daily?.high, daily?.quality, priceDecimals)} />
          <Level term="Mínimo UTC" value={levelText(daily?.low, daily?.quality, priceDecimals)} />
        </dl>
        {gapText(daily) ? <p className="mt-1 text-[10px] text-[#8a8880]">{gapText(daily)}</p> : null}
      </article>
      <article className="border border-white/10 px-2 py-1.5" aria-label="Día UTC anterior">
        <h3 className="text-sm">Día UTC anterior</h3>
        <p className="text-[10px] text-[#8a8880]">
          {previous ? QUALITY_LABEL[previous.quality] : "no disponible"}
          {previous?.vwap_basis === "candle_approximation" ? " · VWAP aproximado por velas" : ""}
        </p>
        <dl className="mt-1 grid grid-cols-2 gap-2 text-[11px]">
          <Level term="Máximo UTC" value={levelText(previous?.high, previous?.quality, priceDecimals)} />
          <Level term="Mínimo UTC" value={levelText(previous?.low, previous?.quality, priceDecimals)} />
        </dl>
        {gapText(previous) ? <p className="mt-1 text-[10px] text-[#8a8880]">{gapText(previous)}</p> : null}
      </article>
    </div>
  );
}

function gapText(levels: SessionOccurrence["levels"] | null | undefined): string | null {
  if (!levels || levels.buckets_expected <= 0) return null;
  const missing = levels.buckets_expected - levels.buckets_present;
  if (missing <= 0) return null;
  return `Faltan ${missing} velas de ${levels.buckets_expected}.`;
}

function uniqueIds(occurrences: SessionOccurrence[]): string[] {
  const ids: string[] = [];
  for (const occurrence of occurrences) {
    if (!ids.includes(occurrence.window_id)) ids.push(occurrence.window_id);
  }
  return ids;
}
