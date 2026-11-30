import { ApiError } from "./api";

export function errorMessage(error: unknown, fallback = "No se pudo completar la operación."): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}
