"use client";

import { useMemo } from "react";
import useSWR from "swr";
import { fetchJson, scopeQuery } from "@/lib/api/base";

export interface TriageItem {
  recommendation_id: string;
  rank: number;
  /** Probability that this delivery should go first. */
  share: number;
  /** Ranked high although the engine did not mark it critical. */
  above_priority: boolean;
}
export interface TriageResponse {
  available: boolean;
  model: string;
  compared: number;
  items: TriageItem[];
}
export type Triage = { compared: number; byId: Record<string, TriageItem> };

/** Advice only. Errors are silent because the board works without it. */
export function useTriage(scope: string): Triage {
  const { data } = useSWR<TriageResponse>(
    `/api/v1/recommendations/triage${scopeQuery(scope)}`,
    (path: string) => fetchJson<TriageResponse>(path, { timeoutMs: 15000 }),
    { refreshInterval: 60000, shouldRetryOnError: false, revalidateOnFocus: false },
  );
  return useMemo(
    () => ({
      compared: data?.compared ?? 0,
      byId: Object.fromEntries((data?.items ?? []).map((i) => [i.recommendation_id, i])),
    }),
    [data],
  );
}

export function triageText(item: TriageItem, compared: number): { label: string; title: string } {
  const place = item.rank === 1 ? "send first" : `no. ${item.rank} in line`;
  return {
    label: item.above_priority ? `Prism: ${place}, look again` : `Prism: ${place}`,
    title:
      `Sarvam Prism compared ${compared} pending deliveries and gives this one a ` +
      `${Math.round(item.share * 100)}% chance of being the one to send first.` +
      (item.above_priority ? " The engine did not mark it critical." : "") +
      " It does not change the recommendation.",
  };
}
