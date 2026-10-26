import { File as NodeFile } from "node:buffer";
import { HttpResponse } from "msw";
import { setupServer } from "msw/node";

// Each test file registers the handlers it needs with server.use(...).
export const server = setupServer();

/** An error the API ties to one field (a wrong password, a wrong code): detail is a list, as for a 422. */
export function fieldError(field: string, msg: string, status = 400) {
  return HttpResponse.json({ detail: [{ loc: ["body", field], msg, type: "value_error" }] }, { status });
}

/** A file that Node's fetch can send in a multipart upload (jsdom's own File can't make the trip). */
export function testFile(parts: string[], name: string, type = "application/octet-stream"): File {
  return new NodeFile(parts, name, { type }) as unknown as File;
}

/** The file name sent under `field` in a multipart request, read from the body as a server would see it. */
export async function uploadedFileName(request: Request, field = "file"): Promise<string | null> {
  const text = await request.text();
  return new RegExp(`name="${field}"; filename="([^"]*)"`).exec(text)?.[1] ?? null;
}
