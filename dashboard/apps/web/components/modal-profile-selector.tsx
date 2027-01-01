"use client";

import { useEffect, useRef, useState } from "react";
import type { ProfileInfo } from "@dashboard/types";
import { Check, ChevronDown } from "lucide-react";
import { useModalProfile } from "@/hooks/use-dashboard";

/** The open Modal Profile menu, kept within the viewport at every toolbar width. */
export function ModalProfileMenu({
  selectedProfile,
  profiles,
  onSelect,
}: {
  selectedProfile: string;
  profiles: ProfileInfo[];
  onSelect: (profile: string) => void;
}) {
  return (
    <div
      role="menu"
      aria-label="Modal Profiles"
      className="absolute left-0 mt-2 w-[min(18rem,calc(100vw-1.5rem))] sm:w-64 rounded-xl bg-canvas border border-hairline shadow-xl py-1 z-40"
    >
      <div className="px-4 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
        Modal Profile
      </div>
      <button
        type="button"
        role="menuitemradio"
        aria-checked={selectedProfile === "all"}
        onClick={() => onSelect("all")}
        className={`w-full text-left px-4 py-2 text-sm hover:bg-surface-soft flex items-center justify-between ${
          selectedProfile === "all"
            ? "text-primary-active font-semibold"
            : "text-body"
        }`}
      >
        <span>All Profiles</span>
        {selectedProfile === "all" && <Check className="w-4 h-4 text-primary" />}
      </button>
      <div className="border-t border-hairline my-1" />
      {profiles.map((p) => (
        <button
          key={p.name}
          type="button"
          role="menuitemradio"
          aria-checked={selectedProfile === p.name}
          onClick={() => onSelect(p.name)}
          className={`w-full text-left px-4 py-2 text-sm hover:bg-surface-soft flex items-center justify-between gap-2 ${
            selectedProfile === p.name
              ? "text-primary-active font-semibold"
              : "text-body"
          }`}
        >
          <span className="font-mono flex items-center gap-1.5 min-w-0">
            <span className="truncate">{p.name}</span>
            {p.active && (
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-success/15 text-success font-mono flex-shrink-0">
                active
              </span>
            )}
          </span>
          {selectedProfile === p.name && (
            <Check className="w-4 h-4 text-primary flex-shrink-0" />
          )}
        </button>
      ))}
      {profiles.length === 0 && (
        <div className="px-4 py-2 text-xs text-muted italic">
          No Modal Profiles configured
        </div>
      )}
    </div>
  );
}

/** Selects the Modal Profile that scopes sandboxes and snapshots. */
export function ModalProfileSelector() {
  const { selected: selectedProfile, select: selectProfile, profiles } = useModalProfile();
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const profileMenuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    function handleOutsidePointer(evt: PointerEvent) {
      const target = evt.target as Node;
      if (profileMenuRef.current && !profileMenuRef.current.contains(target)) {
        setProfileMenuOpen(false);
      }
    }
    function handleKeyDown(evt: KeyboardEvent) {
      if (evt.key === "Escape") {
        setProfileMenuOpen(false);
      }
    }
    document.addEventListener("pointerdown", handleOutsidePointer);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handleOutsidePointer);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, []);

  return (
    <div ref={profileMenuRef} className="relative w-full sm:w-auto min-w-0">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={profileMenuOpen}
        aria-label={`Modal Profile: ${selectedProfile === "all" ? "All Profiles" : selectedProfile}`}
        onClick={() => setProfileMenuOpen((v) => !v)}
        className="flex items-center justify-between gap-2 w-full sm:w-auto bg-canvas hover:bg-surface-card border border-hairline px-2.5 sm:px-3 py-1.5 rounded-lg text-xs sm:text-sm font-medium text-ink transition-colors shadow-2xs min-w-0"
      >
        <span className="flex items-center gap-1.5 min-w-0">
          <span className="w-2 h-2 rounded-full bg-success flex-shrink-0" />
          <span className="text-muted flex-shrink-0">Modal Profile:</span>
          <span className="font-mono text-primary-active truncate">
            {selectedProfile === "all" ? "All Profiles" : selectedProfile}
          </span>
        </span>
        <ChevronDown
          className={`w-4 h-4 text-muted flex-shrink-0 transition-transform ${
            profileMenuOpen ? "rotate-180" : ""
          }`}
        />
      </button>

      {profileMenuOpen && (
        <ModalProfileMenu
          selectedProfile={selectedProfile}
          profiles={profiles}
          onSelect={(profile) => {
            selectProfile(profile);
            setProfileMenuOpen(false);
          }}
        />
      )}
    </div>
  );
}
