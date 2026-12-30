import { PROVIDER_UI_LIST, type ProviderId } from "@/lib/provider-ui";
import { createSignInApi, type RequestFn } from "@/lib/sign-ins/api";
import type { EligibilitySignIn } from "@/lib/sign-ins/types";

/** The launch forms' Sign-in reads: each Provider's Sign-ins with their eligibility, once the read answers. */
export interface SignInEligibilityView {
  loading: boolean;
  error: string;
  byProvider: Partial<Record<ProviderId, EligibilitySignIn[]>>;
}

export const emptySignInEligibility: SignInEligibilityView = { loading: true, error: "", byProvider: {} };

/** Whether the launch form may launch: eligibility must finish without error before any selection is submitted. */
export function signInEligibilityReady(view: SignInEligibilityView): boolean {
  return !view.loading && !view.error;
}

/** Owns cancellation and late responses for the form's eligibility reads. A read never launches anything. */
export function createSignInEligibilityObserver(
  request: RequestFn,
  publish: (view: SignInEligibilityView) => void,
) {
  const api = createSignInApi(request);
  let generation = 0;
  let controller: AbortController | null = null;

  function cancel() {
    generation++;
    controller?.abort();
    controller = null;
  }

  return {
    cancel,
    async load() {
      cancel();
      const current = generation;
      controller = new AbortController();
      const { signal } = controller;
      publish({ loading: true, error: "", byProvider: {} });
      try {
        const lists = await Promise.all(PROVIDER_UI_LIST.map((entry) => api.eligibility(entry.id, signal)));
        if (current !== generation) return;
        const byProvider: SignInEligibilityView["byProvider"] = {};
        PROVIDER_UI_LIST.forEach((entry, index) => {
          byProvider[entry.id] = lists[index];
        });
        publish({ loading: false, error: "", byProvider });
      } catch (error) {
        if (current !== generation) return;
        publish({
          loading: false,
          error: error instanceof Error ? error.message : "Could not load Sign-ins.",
          byProvider: {},
        });
      }
    },
  };
}
