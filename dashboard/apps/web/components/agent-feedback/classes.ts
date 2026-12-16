const control =
  "inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold transition-colors disabled:opacity-50";

export const quietControl = `${control} border border-hairline bg-surface-card text-ink hover:bg-canvas`;
export const primaryControl = `${control} bg-primary text-on-primary hover:bg-primary-active`;
export const dangerControl = `${control} border border-error/40 text-error hover:bg-error/10`;
