"use client";

import { createContext, useContext, type ReactNode } from "react";
import type { FactoryExternalLink } from "@/lib/factory-links";

const NO_FACTORY_LINKS: FactoryExternalLink[] = [];

const FactoryLinksContext = createContext<FactoryExternalLink[]>(NO_FACTORY_LINKS);

/**
 * The Factory service links the shell was rendered with, as the server layout built them from APPS_BASE_DOMAIN.
 * Pages read these instead of building their own URLs from the base domain, which only server code reads.
 */
export function FactoryLinksProvider({
  links = NO_FACTORY_LINKS,
  children,
}: {
  links?: FactoryExternalLink[];
  children: ReactNode;
}) {
  return <FactoryLinksContext.Provider value={links}>{children}</FactoryLinksContext.Provider>;
}

/** The unfiltered Factory service links. A page applies the Preview Factory rule itself, as the shell does. */
export function useFactoryLinks(): FactoryExternalLink[] {
  return useContext(FactoryLinksContext);
}
