import {
  FactoryDatabaseCellDetailSchema,
  FactoryDatabaseOverviewSchema,
  FactoryDatabaseTablePageSchema,
  type FactoryDatabaseCellDetail,
  type FactoryDatabaseOverview,
  type FactoryDatabaseTablePage,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";

const BASE = "/api/factory-database";

async function request<T>(path: string, schema: { parse(value: unknown): T }, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${BASE}${path}`, { cache: "no-store", signal });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return schema.parse(await response.json());
}

/**
 * The Database page's reads. Each call is one explicit request through the same-origin BFF; nothing here polls.
 * Every response is bounded by the Factory Backend (ADR 0229), so a page never asks for more than one window.
 */
export const factoryDatabaseApi = {
  overview: (signal?: AbortSignal): Promise<FactoryDatabaseOverview> =>
    request("", FactoryDatabaseOverviewSchema, signal),
  table: (
    table: string,
    options: { offset: number; limit: number },
    signal?: AbortSignal,
  ): Promise<FactoryDatabaseTablePage> =>
    request(
      `/tables/${encodeURIComponent(table)}?offset=${options.offset}&limit=${options.limit}`,
      FactoryDatabaseTablePageSchema,
      signal,
    ),
  cell: (
    table: string,
    rowid: number,
    column: string,
    offset: number,
    signal?: AbortSignal,
  ): Promise<FactoryDatabaseCellDetail> =>
    request(
      `/tables/${encodeURIComponent(table)}/rows/${rowid}/cells/${encodeURIComponent(column)}?offset=${offset}`,
      FactoryDatabaseCellDetailSchema,
      signal,
    ),
};

export type FactoryDatabaseApi = typeof factoryDatabaseApi;
