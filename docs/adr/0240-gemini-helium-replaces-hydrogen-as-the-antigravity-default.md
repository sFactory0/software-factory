# Gemini Helium Replaces Hydrogen as the Antigravity Default

**Status**: Accepted (operator decision, 2026-12-22); implementation pending live verification of a fresh sandbox launch. Amends [ADR 0035](0035-multi-account-antigravity-provider-instances-in-t3-code.md), [ADR 0089](0089-prompt-homepage-and-t3-launch-coordinator.md), [ADR 0097](0097-shared-repo-worktrees-and-dashboard-defaults.md) and [ADR 0115](0115-unified-writing-model-and-default-repository.md). [ADR 0104](0104-quota-refresher-and-vps-cron.md) is unchanged for quota pings. **Amended 2026-12-30** (operator answer Q1 = yes on [#1121](https://github.com/sFactory0/software-factory/issues/1121)): decision 5 is retired; launches no longer send warm-up queries or create warm-up artifacts (see [Warm-up at launch retired](#amendment-warm-up-at-launch-retired-2026-12-30)).

## Context

Google released Gemini Helium on 2026-12-18 as the faster successor to Gemini Hydrogen. The factory's Antigravity default was `gemini-4-hydrogen` in the built-in Orchestration Spec (`sandboxes/shared/agent-config.yaml`: the Projects launcher catalog, `models.builder`, the Writing Model entry and its selection, and the T3 favorites), in three pre-query T3 seeds (`sandboxes/shared/provider_setup.py`, `sandboxes/scripts/setup.sh`, `sandboxes/shared/startup.d/services/20-t3-server.sh`), in the launch pick (`sandboxes/sandbox/apps/_sandbox_t3.py`), and in the Projects launcher's built-in model (`dashboard/apps/web/lib/dashboard/launches.ts`).

Verified on 2026-12-22 on the factory workstation: the M47 account listed `gemini-helium` as its default, while the ANV and MGH accounts listed only `gemini-4-hydrogen`. One dummy query on each of those accounts refreshed its list, which then showed `gemini-helium` as default. Both accounts also accepted `gemini-helium` at thread start. T3 refreshes an account's model list only after a query on that account, so the seeds are pre-query placeholders and not a live list.

## Decision

1. **Slug and label.** The default is `gemini-helium`, labelled "Antigravity · Gemini Helium". Its thought levels are low, medium, high and xhigh, the same as Hydrogen's. The Projects launcher and `models.builder` keep Extra (`xhigh`) as their default thought level.
2. **One global default.** Helium is the default on every Antigravity account. No per-account gate applies.
3. **Writing Model id.** The catalog entry `antigravity-hydrogen` becomes `antigravity-helium`. A saved `antigravity-hydrogen` or `antigravity-hydrogen-low` normalizes to `antigravity-helium`, keeping a saved effort (or `low`). No other model is substituted, as ADR 0115 decision 2 requires.
4. **Launch pick.** A launch uses `gemini-helium` when the account's cached list shows it. Otherwise it uses the account's own default.
5. **Warm-up at launch.** After T3 is ready and before the Writing Model step, each enabled Antigravity account receives one short query: "Reply hi only. Do not use tools.", at thought level low, in a T3 project named "Factory warm-up" at `/root/factory-warmup`. The query names a model the account already lists, so the list refreshes. The step is best effort: a failure is logged and never fails the launch. Its threads stay visible in T3.
6. **Quota pings** keep `gemini-4-hydrogen-low` under ADR 0104.
7. **Seeds.** The three seeds use `gemini-helium`, the name "Gemini Helium", and the single alias `<instance>-default` that the live Helium list shows. The change is recorded as a post-split delta in `sandboxes/tests/test_sandbox/test_startup_split_proof.py`; the frozen monolithic baseline fixture is not edited.

## Considered Options

- **Gate each account on its listed models.** Rejected. Once refreshed, all three accounts list Helium, so a gate would keep Hydrogen on accounts whose lists are only stale.
- **Keep Hydrogen until a fleet-wide rollout is confirmed.** Rejected by the operator.
- **Refresh lists with a probe command.** No probe command was found in the T3 CLI. The verified refresh came from a query, so the warm-up sends one.

## Consequences

- Each launch with enabled Antigravity accounts sends one small query per account, which spends a little of each account's allowance.
- Threads named "Factory warm-up" and "Antigravity model warm-up" appear in each sandbox's T3.
- Live verification is pending. A fresh sandbox must show `gemini-helium` as the default on every enabled Antigravity account after launch, and a thread must complete on it.
- ADR 0239 retires the Builder. The Projects launcher default and `models.builder` remain in scope and follow this decision.

## Amendment: Warm-up at launch retired (2026-12-30)

**Status**: Accepted (operator answer Q1 = yes on [#1121](https://github.com/sFactory0/software-factory/issues/1121)); implemented in the repository, with live verification pending. Retires decision 5; decisions 1–4, 6 and 7 stand.

Launches no longer send Antigravity warm-up queries. `writing_model.apply_on_launch` only applies the Writing Model: it no longer calls `antigravity._warmup.warm_up_on_launch`, and the warm-up modules `sandboxes/sandbox/antigravity/_warmup.py` and `sandboxes/shared/antigravity_warmup.py` are deleted. A launch creates no `/root/factory-warmup` directory, no "Factory warm-up" T3 project, and no "Antigravity model warm-up" threads. The warm-up's allowance spend, startup delay and artifacts are removed for every Modal launch. The three seeds (decision 7) and quota pings on `gemini-4-hydrogen-low` (decision 6) are unchanged, and no replacement refresh mechanism is added.
