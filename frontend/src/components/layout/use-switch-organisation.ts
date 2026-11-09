import { useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { useNavigate } from "react-router";
import { ME_KEY } from "@/auth/auth";
import { setActiveOrgId } from "@/auth/active-org";

/** Use another organisation in this tab: forget every page loaded for the last one, ask me again, open the overview. */
export function useSwitchOrganisation(): (tenantId: number) => Promise<void> {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  return useCallback(
    async (tenantId: number) => {
      setActiveOrgId(tenantId);
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] });
      await queryClient.refetchQueries({ queryKey: ME_KEY });
      void navigate("/");
    },
    [queryClient, navigate],
  );
}
