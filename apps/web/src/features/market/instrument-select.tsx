import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { kindLabel } from "@/features/market/format";
import type { Instrument } from "@/types/market";

type InstrumentSelectProps = {
  instruments: Instrument[];
  exchange: string;
  selectedId: number | null;
  disabled?: boolean;
  onSelect: (instrument: Instrument) => void;
};

export function InstrumentSelect({
  instruments,
  exchange,
  selectedId,
  disabled = false,
  onSelect,
}: InstrumentSelectProps) {
  const [open, setOpen] = useState(false);
  const selected =
    instruments.find(
      (instrument) => instrument.exchange === exchange && instrument.market_id === selectedId,
    ) ?? null;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          className="w-full justify-between font-normal"
          disabled={disabled || instruments.length === 0}
          aria-label="Instrument"
        >
          <span className="truncate">
            {selected ? `${selected.symbol} · ${kindLabel(selected.kind)}` : "Select an instrument"}
          </span>
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-[min(24rem,calc(100vw-2rem))] p-0" align="start">
        <Command>
          <CommandInput placeholder="Search symbol or market id" />
          <CommandList>
            <CommandEmpty>No instrument matches.</CommandEmpty>
            <CommandGroup>
              {instruments.map((instrument) => (
                <CommandItem
                  key={`${instrument.exchange}:${instrument.market_id}`}
                  value={`${instrument.exchange} ${instrument.symbol} ${instrument.kind} ${instrument.market_id}`}
                  data-checked={instrument.market_id === selectedId ? true : undefined}
                  onSelect={() => {
                    onSelect(instrument);
                    setOpen(false);
                  }}
                >
                  <span className="truncate">{instrument.symbol}</span>
                  <span className="text-muted-foreground">{kindLabel(instrument.kind)}</span>
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
