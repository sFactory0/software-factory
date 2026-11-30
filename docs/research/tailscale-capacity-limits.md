# Tailscale sandbox capacity limits

Checked 2026-11-30 against first-party sources. No tailnet account or home-node capacity test was performed. This supplements [the Home Routing design](tailscale-dashboard-design.md).

## Published allowances

- **Tagged resources:** all plans include 50. These are service identities, so automated OAuth-client sandbox enrollment belongs here rather than under unlimited personal computers. Count the tagged Factory Host and any other tagged infrastructure too. [Tags](https://tailscale.com/docs/features/tags), [OAuth clients](https://tailscale.com/docs/features/oauth-clients).
- **Ephemeral minutes:** Personal and Standard include 1,000 per month; Premium includes 10,000. The current Personal plan includes six users and unlimited user devices. Extra tagged resources are listed at $1/resource/month; additional ephemeral capacity requires contacting Sales. These are separate resource budgets, not one flat maximum sandbox count. [Pricing](https://tailscale.com/pricing).
- **Four-hour rule:** an ephemeral node present for four or more hours counts as a standard tagged device instead of consuming the ephemeral-minute pool. Short-lived identities are therefore not exempt from resource accounting. Normal automatic removal takes about 30–60 minutes after inactivity; explicit logout removes a node immediately. Capacity planning must account for registered nodes awaiting cleanup, not just sandboxes currently doing inference. [Ephemeral nodes](https://tailscale.com/docs/features/ephemeral-nodes).
- **Enforcement and account terms:** the pricing FAQ currently says tagged/ephemeral hard limits and overages are not being enforced, with enforcement planned. Personal is for non-commercial use. Legacy accounts can have different terms; an expired trial without a selected plan can prevent new node activation and key creation. Inspect the actual account before promising capacity. [Pricing FAQ](https://tailscale.com/pricing).

## What this means for Factory

Thirty sandbox nodes that fall into standard tagged accounting plus one tagged Factory Host use 31 resources, before other tagged devices. A user-owned, untagged home desktop is a user device; a tagged home exit device also consumes tagged capacity. This is arithmetic from the published allowances, not an account-specific capacity guarantee.

The short-lived budget can be the tighter constraint. For example, twenty nodes present for one hour represent 1,200 node-minutes before any cleanup delay. The minute allowance is aggregate monthly node-time, not minutes per sandbox or minutes spent making model requests. Keep unique sandbox identities and prompt cleanup; the four-hour accounting rule does not require extending a sandbox lifetime.

A resource switch set to Off does not remove its Tailscale node: routing and membership have different lifetimes. An idle enrolled node can still affect capacity. Retain fresh per-sandbox identities and clean them up when their lifetime ends.

## API and exit-node constraints

The API is available on every plan. OAuth API tokens last one hour; the host can renew them using its client credentials. Enrollment auth keys expire independently of already enrolled nodes. Use a fresh, single-use key for each launch and keep reusable credentials on the host. [API](https://tailscale.com/docs/reference/tailscale-api), [OAuth clients](https://tailscale.com/docs/features/oauth-clients), [Auth keys](https://tailscale.com/docs/features/access-control/auth-keys).

No numeric general key-creation rate, maximum outstanding auth-key count, or concurrent-client ceiling for a self-hosted exit node was established from these sources. This does not imply unlimited enrollment throughput or a performance guarantee. Bound enrollment concurrency and backoff; handle throttling and plan errors distinctly. Home throughput depends on the device and internet link and must be measured. [API reference](https://tailscale.com/api), [Exit nodes](https://tailscale.com/docs/features/exit-nodes).

## Design implication

Keep the agreed per-sandbox identity design. Show managed-node counts and cleanup failures, plus an admin-console link for authoritative plan usage. Local Factory observations omit unrelated devices and are not a billing meter. If enrollment is rejected or throttled beyond a bounded retry period, recommend continuing the sandbox directly with a visible Home Routing setup failure; do not silently buy extra capacity. This last behavior awaits Q14 in the design interview.
