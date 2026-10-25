import { useMemo, useState } from "react";
import { copy } from "../copy";
import type { ProfileVisit } from "../types";
import { localDayKey, type HistoryRange } from "../historyDates";

function monthCells(year: number, month: number): Array<number | null> {
  const lead = (new Date(year, month, 1).getDay() + 6) % 7;
  const total = new Date(year, month + 1, 0).getDate();
  const cells: Array<number | null> = [];
  for (let index = 0; index < lead; index += 1) cells.push(null);
  for (let day = 1; day <= total; day += 1) cells.push(day);
  return cells;
}

function yearOptions(visibleYear: number, visits: ProfileVisit[]): number[] {
  const current = new Date().getFullYear();
  const years = new Set<number>([visibleYear]);
  for (let year = current - 5; year <= current + 1; year += 1) years.add(year);
  for (const visit of visits) {
    if (!visit.openedAt) continue;
    const date = new Date(visit.openedAt);
    if (!Number.isNaN(date.getTime())) years.add(date.getFullYear());
  }
  return [...years].sort((left, right) => left - right);
}

function CalendarChevron({ direction }: { direction: "left" | "right" }) {
  return (
    <svg className="history-calendar-chevron" viewBox="0 0 16 16" aria-hidden="true">
      <path
        d={direction === "left" ? "M10 3L5 8l5 5" : "M6 3l5 5-5 5"}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function HistoryCalendar({
  visits,
  range,
  onRangeChange,
}: {
  visits: ProfileVisit[];
  range: HistoryRange | null;
  onRangeChange: (range: HistoryRange | null) => void;
}) {
  const [cursor, setCursor] = useState(() => {
    const today = new Date();
    return new Date(today.getFullYear(), today.getMonth(), 1);
  });
  const [choosingEnd, setChoosingEnd] = useState(false);
  const [slide, setSlide] = useState<"next" | "prev" | null>(null);
  const year = cursor.getFullYear();
  const month = cursor.getMonth();
  const todayKey = localDayKey(new Date());
  const visited = useMemo(() => {
    const days = new Set<string>();
    for (const visit of visits) {
      if (!visit.openedAt) continue;
      const date = new Date(visit.openedAt);
      if (!Number.isNaN(date.getTime())) days.add(localDayKey(date));
    }
    return days;
  }, [visits]);
  const years = useMemo(() => yearOptions(year, visits), [year, visits]);
  const cells = monthCells(year, month);

  function showMonth(nextYear: number, nextMonth: number, direction: "next" | "prev" | null) {
    setSlide(direction);
    setCursor(new Date(nextYear, nextMonth, 1));
  }

  function chooseDay(day: string) {
    if (!choosingEnd || !range?.from) {
      onRangeChange({ from: day, to: day });
      setChoosingEnd(true);
    } else {
      onRangeChange({
        from: day < range.from ? day : range.from,
        to: day > range.from ? day : range.from,
      });
      setChoosingEnd(false);
    }
  }

  return (
    <section className="history-calendar" aria-label={copy.historyCalendar}>
      <h2 className="history-calendar-heading">{copy.historyPeriod}</h2>
      <p className="history-range-hint" aria-live="polite">
        {choosingEnd ? copy.historyChooseEnd : copy.historyChooseRange}
      </p>
      <div className="history-calendar-toolbar">
        <button
          type="button"
          className="history-calendar-nav"
          aria-label={copy.historyPrevMonth}
          onClick={() => showMonth(year, month - 1, "prev")}
        >
          <CalendarChevron direction="left" />
        </button>
        <div className="history-calendar-title">
          <span className="history-calendar-month">{copy.historyMonths[month]}</span>
          <select
            className="history-calendar-year"
            aria-label={copy.historyYear}
            value={year}
            onChange={(event) => {
              const nextYear = Number(event.target.value);
              const direction = nextYear > year ? "next" : nextYear < year ? "prev" : null;
              showMonth(nextYear, month, direction);
            }}
          >
            {years.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </div>
        <button
          type="button"
          className="history-calendar-nav"
          aria-label={copy.historyNextMonth}
          onClick={() => showMonth(year, month + 1, "next")}
        >
          <CalendarChevron direction="right" />
        </button>
      </div>
      <div className="history-calendar-weekdays" aria-hidden="true">
        {copy.historyWeekdays.map((label) => (
          <span key={label}>{label}</span>
        ))}
      </div>
      <div className="history-calendar-viewport">
        <div
          key={`${year}-${month}`}
          className={slide ? `history-calendar-grid is-${slide}` : "history-calendar-grid"}
        >
          {cells.map((day, index) => {
            if (day === null) return <span className="history-calendar-pad" key={`pad-${index}`} />;
            const key = localDayKey(new Date(year, month, day));
            const selected = range?.from === key || range?.to === key;
            const within = Boolean(range?.from && range.to && key > range.from && key < range.to);
            return (
              <button
                type="button"
                key={key}
                className={`history-day${visited.has(key) ? " has-visits" : ""}${within ? " is-in-range" : ""}`}
                aria-pressed={selected}
                aria-current={key === todayKey ? "date" : undefined}
                aria-label={copy.historyDayLabel(day, copy.historyMonthsGenitive[month], year)}
                onClick={() => chooseDay(key)}
              >
                {day}
              </button>
            );
          })}
        </div>
      </div>
      {range ? (
        <button
          type="button"
          className="history-calendar-clear"
          onClick={() => {
            setChoosingEnd(false);
            onRangeChange(null);
          }}
        >
          {copy.historyClearDay}
        </button>
      ) : null}
    </section>
  );
}
