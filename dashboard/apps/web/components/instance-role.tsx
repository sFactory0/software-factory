"use client";

import { createContext, useContext, type ReactNode } from "react";

export type InstanceRole = "live" | "staging";

const InstanceRoleContext = createContext<InstanceRole>("live");

/** The role of the Factory Host stack rendering this dashboard (ADR 0184). */
export function InstanceRoleProvider({
  role,
  children,
}: {
  role: InstanceRole;
  children: ReactNode;
}) {
  return (
    <InstanceRoleContext.Provider value={role}>
      {children}
    </InstanceRoleContext.Provider>
  );
}

export function useInstanceRole(): InstanceRole {
  return useContext(InstanceRoleContext);
}
