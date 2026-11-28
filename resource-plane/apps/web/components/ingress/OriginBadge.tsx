"use client";

import type { IngressOrigin } from "@/services/ingress/_types";

export function OriginBadge({
	origin,
	label,
}: {
	origin: IngressOrigin;
	label: string;
}) {
	const style =
		origin === "factory_core"
			? "border-amber-500/35 bg-amber-500/12 text-amber-700 dark:text-amber-300"
			: origin === "hosted_app"
				? "border-sky-500/35 bg-sky-500/12 text-sky-700 dark:text-sky-300"
				: "border-emerald-500/35 bg-emerald-500/12 text-emerald-700 dark:text-emerald-300";

	return (
		<span
			className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${style}`}
		>
			{label}
		</span>
	);
}
