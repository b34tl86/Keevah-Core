import { HttpResponse } from "msw";
import { setupServer } from "msw/node";

// Each test file registers the handlers it needs with server.use(...).
export const server = setupServer();

/** An error the API ties to one field (a wrong password, a wrong code): detail is a list, as for a 422. */
export function fieldError(field: string, msg: string, status = 400) {
  return HttpResponse.json({ detail: [{ loc: ["body", field], msg, type: "value_error" }] }, { status });
}
