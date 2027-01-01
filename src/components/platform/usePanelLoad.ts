import { useEffect, useState } from 'react';

// Replacing the session or explicitly refreshing invalidates outstanding reads.
export function usePanelLoad(load: (signal: AbortSignal) => Promise<void>) {
  const [revision, setRevision] = useState(0);
  const [finished, setFinished] = useState<{ load: typeof load; revision: number; failed: boolean }>();

  useEffect(() => {
    const controller = new AbortController();
    const complete = (failed: boolean) => {
      if (!controller.signal.aborted) setFinished({ load, revision, failed });
    };
    void load(controller.signal).then(() => complete(false), () => complete(true));
    return () => controller.abort();
  }, [load, revision]);

  const loading = finished?.load !== load || finished.revision !== revision;
  return {
    loading,
    failed: !loading && finished.failed,
    refresh: () => setRevision(value => value + 1),
  };
}
