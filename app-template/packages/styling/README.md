# @repo/styling

The styling starter module: the Warm Canvas design tokens as a Tailwind CSS v4 theme and as TypeScript.

```css
/* app/globals.css */
@import "tailwindcss";
@import "@repo/styling/theme.css";
```

```ts
import { colors, warmCanvasPreset } from "@repo/styling"; // also /colors, /typography, /spacing, /radii, /preset
```

`theme.css` is a single `@theme` block with the colors and radii. It has no `@import "tailwindcss"`, so the project imports Tailwind itself. Typography and spacing exist only as TypeScript tokens, because a `--font-sans` in the theme would change the base font of every page.

The web base ships the same tokens inline in `app/globals.css`; `create-app` replaces that block with the import above. See [`app-template/README.md`](../../README.md).
