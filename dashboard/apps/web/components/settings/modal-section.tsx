import { ModalAppsCard } from "@/components/settings/modal-apps-card";
import { ModalProfilesCard } from "@/components/settings/modal-profiles-card";
import { MODAL_SECTION_ID, SettingsSection } from "@/components/settings/section-nav";

/** Modal: Modal Profiles sandboxes run in and the live Modal Apps across them (ADR 0145, Modal section amendment). */
export function ModalSection() {
  return (
    <SettingsSection
      id={MODAL_SECTION_ID}
      title="Modal"
      groupLabel="Integrations"
      description="Modal Profiles sandboxes run in, and the live Modal Apps across them with explicit Refresh and Stop cleanup."
    >
      <ModalProfilesCard />
      <ModalAppsCard />
    </SettingsSection>
  );
}
