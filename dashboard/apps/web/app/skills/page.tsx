"use client";

import { SkillsWorkspace } from "@/components/skills/skills-workspace";
import { useSkills } from "@/hooks/use-skills";

/** Operator authoring for Shared Agent Skills stored under `skills/` in the GitHub config repository. */
export default function SkillsPage() {
  const skills = useSkills();
  return <SkillsWorkspace {...skills} />;
}
