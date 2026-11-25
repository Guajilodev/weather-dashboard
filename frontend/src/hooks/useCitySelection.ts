import { useCallback, useEffect, useMemo, useState } from "react";

const CITIES_PARAM = "cities";
/** S7 asks for a two-city comparison; the backend cap can only shrink this. */
const SELECTOR_SLOTS = 2;

/** Reads ?cities=A,B, dropping blanks and duplicates, order preserved. */
function readFromSearch(search: string): string[] {
  const raw = new URLSearchParams(search).get(CITIES_PARAM);
  if (!raw) {
    return [];
  }
  const cities: string[] = [];
  for (const part of raw.split(",")) {
    const city = part.trim();
    if (city && !cities.includes(city)) {
      cities.push(city);
    }
  }
  return cities;
}

/**
 * Rewrites the query string in place. replaceState (not pushState) because the
 * URL mirrors UI state: a reload must restore the comparison, but every pick
 * must not become a history entry.
 */
function writeToSearch(cities: string[]): void {
  const search = new URLSearchParams(window.location.search);
  if (cities.length > 0) {
    search.set(CITIES_PARAM, cities.join(","));
  } else {
    search.delete(CITIES_PARAM);
  }
  const query = search.toString();
  const url = `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`;
  if (`${window.location.pathname}${window.location.search}` !== url) {
    window.history.replaceState(null, "", url);
  }
}

function sameList(left: readonly string[], right: readonly string[]): boolean {
  return left.length === right.length && left.every((value, index) => value === right[index]);
}

export interface CitySelection {
  /** Cities to fetch. Always within the backend cap, no duplicates. */
  selected: string[];
  /** How many selectors the backend lets us fill. */
  slots: number;
  /** Null clears the slot; normalization refills it with the next known city. */
  setSlot: (index: number, city: string | null) => void;
}

/**
 * The pair of compared cities, kept in the URL so a reload (or a shared link)
 * reproduces the same dashboard.
 *
 * Selection is derived, never trusted: entries the backend does not know are
 * dropped and missing slots are filled from the known list, which is what keeps
 * `max_per_request` honest even when the query string says otherwise.
 */
export function useCitySelection(knownCities: readonly string[], maxPerRequest: number): CitySelection {
  const slots = useMemo(
    () => Math.max(1, Math.min(SELECTOR_SLOTS, Math.max(1, Math.floor(maxPerRequest)))),
    [maxPerRequest],
  );

  const [selected, setSelected] = useState<string[]>(() => readFromSearch(window.location.search));

  useEffect(() => {
    if (knownCities.length === 0) {
      return;
    }
    setSelected((current) => {
      const valid = current.filter((city) => knownCities.includes(city)).slice(0, slots);
      if (valid.length < slots) {
        for (const city of knownCities) {
          if (valid.length >= slots) {
            break;
          }
          if (!valid.includes(city)) {
            valid.push(city);
          }
        }
      }
      return sameList(valid, current) ? current : valid;
    });
  }, [knownCities, selected, slots]);

  useEffect(() => {
    writeToSearch(selected);
  }, [selected]);

  // Back/forward changes the query string without React's knowledge.
  useEffect(() => {
    const onPopState = () => setSelected(readFromSearch(window.location.search));
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const setSlot = useCallback(
    (index: number, city: string | null) => {
      setSelected((current) => {
        const next = [...current];
        if (city === null) {
          next.splice(index, 1);
        } else {
          const held = next.indexOf(city);
          if (held === index) {
            return current;
          }
          if (held !== -1) {
            next.splice(held, 1);
          }
          next.splice(Math.min(index, next.length), 0, city);
        }
        return next.slice(0, slots);
      });
    },
    [slots],
  );

  return { selected, slots, setSlot };
}
