"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { refreshNews } from "@/lib/api";

// Button that pulls the latest news from Finnhub into the search index.
export function RefreshNewsButton() {
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: refreshNews,
    // old search results are out of date once new articles are added
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["search"] }),
  });

  return (
    <div className="flex flex-col items-center gap-2">
      <button
        onClick={() => mutation.mutate()}
        disabled={mutation.isPending}
        className="rounded-full border border-white/10 bg-ink-850/50 px-4 py-1.5 text-xs text-muted transition-colors hover:border-rh-green/40 hover:text-white disabled:opacity-50"
      >
        {mutation.isPending ? "Fetching live news…" : "Refresh live news"}
      </button>

      {mutation.isSuccess && (
        <p className="text-xs text-rh-green">
          Added {mutation.data.added} new article
          {mutation.data.added === 1 ? "" : "s"}
        </p>
      )}
      {mutation.isError && (
        <p className="text-xs text-rh-red">{mutation.error.message}</p>
      )}
    </div>
  );
}
