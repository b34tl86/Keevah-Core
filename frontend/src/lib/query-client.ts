import { MutationCache, QueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ApiError, errorMessage } from "./errors";

declare module "@tanstack/react-query" {
  interface Register {
    // A mutation whose form shows its own errors sets meta: { handlesErrors: true }.
    mutationMeta: { handlesErrors?: boolean };
  }
}

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        gcTime: 5 * 60_000,
        refetchOnWindowFocus: true,
        // Retry network blips and 5xx; a 4xx won't change by asking again.
        retry: (failureCount, error) => !(error instanceof ApiError && error.status < 500) && failureCount < 2,
      },
      mutations: { retry: false },
    },
    // No mutation fails silently: anything a form doesn't handle becomes a persistent toast.
    mutationCache: new MutationCache({
      onError: (error, _vars, _ctx, mutation) => {
        if (mutation.meta?.handlesErrors) return;
        if (error instanceof ApiError && error.status === 401) return; // the guard redirects to sign-in
        toast.error(errorMessage(error), { duration: Infinity });
      },
    }),
  });
}
