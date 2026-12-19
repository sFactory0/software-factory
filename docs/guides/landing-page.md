# Landing Page

The public landing page for Software Factory is the static site in `landing/`: `index.html`, `styles.css`, and `favicon.svg`. It has no build step and loads no external fonts, scripts, analytics, or CDN assets. It describes the Linux x64 **Local Factory** install and collects no credentials.

## Preview locally

From the repository root:

```bash
python3 -m http.server 8080 --directory landing
```

Open `http://localhost:8080/`. The page also opens directly from `landing/index.html`, but the local server matches the deployed paths more closely.

## Edit links and copy

- **Docs URL**: the public docs domain is not decided. `landing/index.html` defaults the docs URL constant to the [repository docs directory](https://github.com/YoungMahesh/software-factory/tree/main/docs). Links marked `data-docs-link` (header, hero, and footer) must keep the same value; update all of them when a domain is chosen.
- **Install command**: the install section shows the one-line command that fetches `installer/install.sh` from `main` and pipes it to `bash`, plus the `FACTORY_VERSION` pin. Keep both in sync with the installer and [its source](https://github.com/YoungMahesh/software-factory/blob/main/installer/install.sh).
- **Footer links** use the public repository `https://github.com/YoungMahesh/software-factory`, the [Local Factory ADR](../adr/0131-local-factory.md), the [ADR index](../adr/index.md), and the repository vision.

## Test

```bash
node --test scripts/landing/landing.test.mjs
```

The test checks the single `h1`, the install command, required section anchors, local asset paths, the shared docs URL, and the absence of scripts and plain-HTTP assets.

## Deploy

```bash
./scripts/deploy-landing.sh
```

The script loads the root `.env` when present and uploads `landing/` with Wrangler (`wrangler` on `PATH`, or `npx wrangler`). It needs `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` with Pages edit permission; it uses no Factory Host credentials.

Defaults and overrides:

| Setting | Default | Environment variable |
| :--- | :--- | :--- |
| Pages project | `software-factory-landing` | `CLOUDFLARE_LANDING_PAGES_PROJECT` |
| Pages branch | `main` | `CLOUDFLARE_LANDING_PAGES_BRANCH` |

`CLOUDFLARE_PAGES_PROJECT` and `CLOUDFLARE_PAGES_BRANCH` are retained for the temporary Factory Docs Cloudflare Pages rollback script and are ignored by this landing script. If a custom landing project was previously selected with the docs key, set `CLOUDFLARE_LANDING_PAGES_PROJECT` before the next deploy.

`./scripts/deploy-landing.sh --dry-run` prints the exact upload command and exits without checking credentials or uploading.

## Expected hosting

The expected Cloudflare Pages project is `software-factory-landing`, so a deploy prints its `https://<deployment>.software-factory-landing.pages.dev` URL and the project URL `https://software-factory-landing.pages.dev`. The public domain is not yet decided and no custom domain is attached by this script; treat the `pages.dev` project URL as the only deployment address until that decision is made. The separate Factory Docs Vercel project and custom-domain setup are covered in [Deploying Documentation](deploying-documentation.md) and [ADR 0100](../adr/0100-cloudflare-documentation-deployer-and-modal-docs-retirement.md).
