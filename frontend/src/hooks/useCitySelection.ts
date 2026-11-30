import { useCallback, useEffect, useMemo, useRef, useState } from "react";

const CITIES_PARAM = "cities";
const INITIAL_CITY_COUNT = 2;

function normalizeSelection(raw: readonly string[], limit: number): string[] {
  const cities: string[] = [];
  const seen = new Set<string>();
  for (const part of raw) {
    const city = part.trim().replace(/\s+/g, " ");
    const key = city.toLowerCase();
    if (city && !seen.has(key)) {
      seen.add(key);
      cities.push(city);
      if (cities.length >= limit) {
        break;
      }
    }
  }
  return cities;
}

function readFromSearch(search: string, limit: number): string[] {
  const raw = new URLSearchParams(search).get(CITIES_PARAM);
  if (!raw) {
    return [];
  }
  return normalizeSelection(raw.split(","), limit);
}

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
  selected: string[];
  slots: number;
  setCities: (cities: string[]) => void;
  toggleCity: (city: string) => void;
}

export function useCitySelection(
  knownCities: readonly string[],
  maxPerRequest: number,
): CitySelection {
  const maxCities = useMemo(() => Math.max(1, Math.floor(maxPerRequest)), [maxPerRequest]);
  const slots = Math.min(INITIAL_CITY_COUNT, maxCities);

  const [selected, setSelected] = useState<string[]>(() =>
    readFromSearch(window.location.search, maxCities),
  );
  const seeded = useRef(selected.length > 0);

  useEffect(() => {
    // El updater debe quedar puro: React StrictMode lo invoca dos veces y una
    // mutación de `seeded` aqui descartaba el seed en el segundo paso.
    if (selected.length > maxCities) {
      setSelected(selected.slice(0, maxCities));
      return;
    }
    if (!seeded.current && selected.length === 0 && knownCities.length > 0) {
      seeded.current = true;
      const defaults = knownCities.slice(0, slots);
      if (!sameList(defaults, selected)) {
        setSelected(defaults);
      }
    }
  }, [selected, knownCities, maxCities, slots]);

  useEffect(() => {
    writeToSearch(selected);
  }, [selected]);

  useEffect(() => {
    const onPopState = () => {
      const fromUrl = readFromSearch(window.location.search, maxCities);
      seeded.current = fromUrl.length > 0;
      setSelected(fromUrl);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [maxCities]);

  const setCities = useCallback(
    (cities: string[]) => {
      seeded.current = true;
      setSelected((current) => {
        const next = normalizeSelection(cities, maxCities);
        return sameList(next, current) ? current : next;
      });
    },
    [maxCities],
  );

  const toggleCity = useCallback(
    (city: string) => {
      seeded.current = true;
      setSelected((current) => {
        const lower = city.toLowerCase();
        const existing = current.findIndex((item) => item.toLowerCase() === lower);
        if (existing !== -1) {
          if (current.length <= 1) {
            return current;
          }
          return current.filter((_, index) => index !== existing);
        }
        if (current.length >= maxCities) {
          return [...current.slice(0, maxCities - 1), city];
        }
        return [...current, city];
      });
    },
    [maxCities],
  );

  return { selected, slots, setCities, toggleCity };
}
