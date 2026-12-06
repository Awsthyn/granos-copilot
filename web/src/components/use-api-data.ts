"use client";

import { useCallback, useEffect, useState } from "react";

import { apiFetch, messageOf } from "@/lib/api";

import { useApiReady } from "./api-provider";

type State<T> = { data: T | null; error: string };

/** GET `path` once the API is awake; `reload()` fetches again, `setData` edits it locally. */
export function useApiData<T>(path: string) {
  const ready = useApiReady();
  const [state, setState] = useState<State<T>>({ data: null, error: "" });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    apiFetch<T>(path, { signal: controller.signal })
      .then((data) => setState({ data, error: "" }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState((s) => ({ ...s, error: messageOf(error) }));
      });
    return () => controller.abort();
  }, [ready, path, version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  const setData = useCallback(
    (change: (data: T | null) => T | null) => setState((s) => ({ ...s, data: change(s.data) })),
    [],
  );

  return { ready, data: state.data, error: state.error, reload, setData };
}
