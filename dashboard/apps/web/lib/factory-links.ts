import { normalizeBaseDomain } from "./control-plane";

export interface FactoryExternalLink {
  id: "resources" | "deployer" | "docs";
  label: string;
  title: string;
  href: string;
}

export function buildFactoryExternalLinks(
  rawBaseDomain: string | null | undefined,
): FactoryExternalLink[] {
  const baseDomain = normalizeBaseDomain(rawBaseDomain ?? undefined);
  if (!baseDomain || !baseDomain.includes(".")) {
    return [];
  }
  return [
    {
      id: "resources",
      label: "Resources",
      title: `Resources Dashboard (resources.${baseDomain})`,
      href: `https://resources.${baseDomain}`,
    },
    {
      id: "deployer",
      label: "Deployer",
      title: `Deployment Dashboard (deploy.${baseDomain})`,
      href: `https://deploy.${baseDomain}`,
    },
    {
      id: "docs",
      label: "Docs",
      title: `Factory Docs (docs.${baseDomain})`,
      href: `https://docs.${baseDomain}`,
    },
  ];
}
