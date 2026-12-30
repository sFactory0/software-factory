"use client";

import { useEffect, useMemo, useSyncExternalStore } from "react";
import { skillsApi, type SkillsApi } from "@/lib/skills-api";
import { createSkillsStore, visibleSkills } from "@/lib/skills-store";

/** The Skills page state: load once on mount, then edit and commit through the store. */
export function useSkills(api: SkillsApi = skillsApi) {
  const store = useMemo(() => createSkillsStore(api), [api]);
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);

  useEffect(() => {
    void store.load();
  }, [store]);

  return {
    ...snapshot,
    skills: visibleSkills(snapshot),
    onReload: () => void store.load(),
    onSelectSkill: store.selectSkill,
    onSelectPath: store.selectPath,
    onEditFile: store.editFile,
    onAddFile: store.addFile,
    onRemoveFile: store.removeFile,
    onResetFile: store.resetFile,
    onCreateSkill: store.createSkill,
    onDeleteSkill: store.deleteSkill,
    onDiscardSkillChanges: store.discardSkillChanges,
    onUpdateCommitMessage: store.updateCommitMessage,
    onCommit: () => void store.commit(),
  };
}

export type SkillsController = ReturnType<typeof useSkills>;
