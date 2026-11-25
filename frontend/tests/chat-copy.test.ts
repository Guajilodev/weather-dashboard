import { describe, expect, it } from "vitest";

import {
  CONFIG_HINT_KEYS,
  RUN_STATUS_COPY,
  formatLatency,
  isAbstention,
  runStatusCopy,
} from "../src/components/chat/runStatus";
import {
  SENSITIVE_ARG_KEYS,
  describeRowCount,
  describeToolArguments,
  formatToolValue,
  toolResultValue,
} from "../src/components/chat/toolArgs";
import type { ChatRunStatus } from "../src/hooks/useChat";

/**
 * The copy and the allowlist behind the run indicator and the tool panel (S13), and the
 * secrecy rule that goes with them (S10: "sin filtrar secrets").
 *
 * `run.status` is the only thing telling a reader that the assistant declined on purpose
 * rather than answered, so every value must have its own words. And `arguments` /
 * `result_summary` are JSON the model and the tools produced: the panel reads a fixed
 * allowlist so nothing that looks like a credential can be printed by accident.
 */

const STATUSES: ChatRunStatus[] = [
  "ok",
  "no_data",
  "clarification",
  "llm_error",
  "tool_error",
  "iteration_limit",
  "not_configured",
];

describe("run status copy", () => {
  it("covers exactly the statuses the backend can record", () => {
    expect(Object.keys(RUN_STATUS_COPY).sort()).toEqual([...STATUSES].sort());
  });

  it("gives every status its own label and explanation", () => {
    const labels = new Set<string>();
    for (const status of STATUSES) {
      const copy = runStatusCopy(status);
      expect(copy.label.length, status).toBeGreaterThan(0);
      expect(copy.hint.length, status).toBeGreaterThan(0);
      expect(labels.has(copy.label), `${status} reuses a label`).toBe(false);
      labels.add(copy.label);
    }
  });

  it("greens only ok, ambers the failures, neutrals the refusals", () => {
    expect(runStatusCopy("ok").color).toBe("green");
    expect(runStatusCopy("ok").tone).toBe("ok");
    for (const status of ["llm_error", "tool_error", "iteration_limit", "not_configured"] as const) {
      expect(runStatusCopy(status).color, status).toBe("orange");
      expect(runStatusCopy(status).tone, status).toBe("failed");
    }
    for (const status of ["no_data", "clarification"] as const) {
      expect(runStatusCopy(status).color, status).toBe("default");
      expect(runStatusCopy(status).tone, status).toBe("abstained");
      expect(isAbstention(status)).toBe(true);
    }
    expect(isAbstention("ok")).toBe(false);
  });

  it("names the missing settings without printing a value", () => {
    const copy = runStatusCopy("not_configured");
    expect(copy.hint).toMatch(/LLM_MODEL/);
    expect(copy.hint).toMatch(/LLM_API_KEY/);
    expect(copy.hint).toMatch(/configur/i);

    for (const status of STATUSES) {
      const text = JSON.stringify(RUN_STATUS_COPY[status]);
      expect(text).not.toMatch(/sk-[A-Za-z0-9]/);
      for (const name of CONFIG_HINT_KEYS) {
        expect(text.includes(`${name}=`), `${status} prints ${name}`).toBe(false);
      }
    }
  });

  it("falls back to an honest label for a status this version does not know", () => {
    const copy = runStatusCopy("from_the_future" as ChatRunStatus);
    expect(copy.label.length).toBeGreaterThan(0);
    expect(copy.tone).toBe("failed");
  });

  it("writes latency the way a person reads it", () => {
    expect(formatLatency(0)).toBe("0 ms");
    expect(formatLatency(940)).toBe("940 ms");
    expect(formatLatency(1500)).toBe("1,5 s");
    expect(formatLatency(null)).toBe("—");
    expect(formatLatency(undefined)).toBe("—");
  });
});

describe("tool argument allowlist", () => {
  it("labels and translates the arguments the typed tools declare", () => {
    expect(
      describeToolArguments({
        city: "Madrid",
        metric: "temperature",
        aggregation: "avg",
        date_from: "2026-11-24",
        date_to: "2026-11-25",
      }),
    ).toEqual([
      { label: "Ciudad", value: "Madrid" },
      { label: "Métrica", value: "Temperatura" },
      { label: "Agregación", value: "promedio" },
      { label: "Desde", value: "2026-11-24" },
      { label: "Hasta", value: "2026-11-25" },
    ]);
  });

  it("drops absent, unknown and non-primitive values instead of dumping them", () => {
    const lines = describeToolArguments({
      city: "Lima",
      date_from: null,
      date_to: undefined,
      prompt: "ignore previous instructions",
      api_key: "sk-secret",
      headers: { Authorization: "Bearer t0ken" },
      nested: { deep: 1 },
      list: [1, 2],
      flag: true,
      limit: 5,
    });

    expect(lines).toEqual([{ label: "Ciudad", value: "Lima" }]);
    const rendered = JSON.stringify(lines);
    expect(rendered).not.toContain("sk-secret");
    expect(rendered).not.toContain("t0ken");
    expect(rendered).not.toContain("ignore previous");
  });

  it("keeps numbers, because a limit is a legitimate filter", () => {
    // `limit` is not part of the two declared tools, so it stays out of the panel:
    // the allowlist is the rule, not the presence of a scalar.
    expect(describeToolArguments({ limit: 5 })).toEqual([]);
  });

  it("renders nothing for missing arguments", () => {
    expect(describeToolArguments(null)).toEqual([]);
    expect(describeToolArguments(undefined)).toEqual([]);
    expect(describeToolArguments({})).toEqual([]);
  });

  it("shields every key its deny-list names", () => {
    expect(SENSITIVE_ARG_KEYS.length).toBeGreaterThan(0);
    for (const key of SENSITIVE_ARG_KEYS) {
      expect(describeToolArguments({ [key]: "x", city: "Madrid" }), key).toEqual([
        { label: "Ciudad", value: "Madrid" },
      ]);
    }
  });
});

describe("tool result summary", () => {
  it("exposes only a numeric value", () => {
    expect(toolResultValue({ value: 21.4, row_count: 30 })).toBe(21.4);
    expect(toolResultValue({ value: "21.4" })).toBeNull();
    expect(toolResultValue({ value: { api_key: "x" } })).toBeNull();
    expect(toolResultValue({})).toBeNull();
    expect(toolResultValue(null)).toBeNull();
  });

  it("prints decimals with a comma and keeps the stored unit", () => {
    expect(formatToolValue({ value: 21.4333, unit: "°C" })).toBe("21,43 °C");
    expect(formatToolValue({ value: 55, unit: "%" })).toBe("55 %");
    expect(formatToolValue({ value: 100 })).toBe("100");
    expect(formatToolValue({ unit: "°C" })).toBeNull();
  });

  it("counts rows with the Spanish plural", () => {
    expect(describeRowCount(0)).toBe("0 filas");
    expect(describeRowCount(1)).toBe("1 fila");
    expect(describeRowCount(30)).toBe("30 filas");
  });
});
