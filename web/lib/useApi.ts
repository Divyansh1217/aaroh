"use client";
import { useCallback, useEffect, useState } from "react";

export function useFetch<T>(loader: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    setErr(null);
    loader()
      .then((d) => setData(d))
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  }, [loader]);

  useEffect(() => {
    load();
  }, [load]);

  return { data, err, loading, reload: load };
}
