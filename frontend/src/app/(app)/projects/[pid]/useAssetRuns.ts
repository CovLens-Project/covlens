import { useQuery } from "@tanstack/react-query";
import { api } from "../../../../lib/api";

export function useAssetRuns(pid: string) {
  return useQuery({ queryKey: ["runs", { project_id: pid }], queryFn: () => api.get("/v1/runs", { query: { project_id: pid } }) });
}
