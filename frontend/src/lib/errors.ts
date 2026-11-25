import { ApiError } from "./api";

/**
 * Single error-to-copy path. Components never print a raw API payload: they ask
 * for this string. `ApiError` already carries a human, Spanish message when the
 * backend answered {error: {status, detail}}.
 */
export function errorMessage(error: unknown, fallback = "No se pudo completar la operación."): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}
