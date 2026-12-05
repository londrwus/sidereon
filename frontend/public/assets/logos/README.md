# Partner logos ("Works with" marquee)

All files are single-colour SVG wordmarks (mark + name). Every fill is `currentColor`, so:

- inline SVG / mask-image: they take the surrounding text colour;
- `<img src>`: they render black; recolour with a CSS filter (e.g. `filter: invert(1)` plus `opacity` on dark backgrounds).

The viewBox of each file is cropped tight to the artwork, so give them a common `height` and let the width follow.

## Processing

Downloaded files were treated as untrusted. Each one was parsed and rebuilt from an allow-list of shape elements
(`svg g path rect circle ellipse polygon polyline line defs clipPath mask`). Scripts, `<style>`, metadata, editor
namespaces (Inkscape/Sodipodi), `on*` attributes and any non-local `href` were dropped; brand colours and gradients
were replaced with `currentColor`; hidden/degenerate groups were removed and the viewBox cropped to the artwork's
bounding box. The marks and letterforms themselves are unchanged.

## Sources

| File | Source |
| --- | --- |
| `polymarket.svg` | Wikimedia Commons, [File:Polymarket.svg](https://commons.wikimedia.org/wiki/File:Polymarket.svg) |
| `kalshi.svg` | Wikimedia Commons, [File:Kalshi-logo-2026.svg](https://commons.wikimedia.org/wiki/File:Kalshi-logo-2026.svg) (current wordmark) |
| `solana.svg` | Wikimedia Commons, [File:Solana-sol-logo-horizontal-2025.svg](https://commons.wikimedia.org/wiki/File:Solana-sol-logo-horizontal-2025.svg) |
| `jupiter.svg` | Jupiter's official brand kit, `JupiterLogo/logowithtext-grayscale.svg` in [jupiter-brand-kit.zip](https://github.com/jup-ag/docs/tree/main/static/files/brand-kit) (linked from [dev.jup.ag brand kit](https://dev.jup.ag/docs/resources/brand-kit)) |
| `phantom.svg` | Header logo SVG inlined on [phantom.com](https://phantom.com/) (already `currentColor`) |
| `solflare.svg` | Solflare site asset, [solflare-text-logo.svg](https://www.solflare.com/wp-content/themes/solflare-web-2024/static/images/footer/solflare-text-logo.svg) |
| `trading212.svg` | Header logo of the official [Trading 212 Help Centre](https://helpcentre.trading212.com/) (`/hc/theming_assets/01KFNC7GP8W43DX6A2V1CNNGJ1`; trading212.com itself blocks scripted requests) |
| `interactive-brokers.svg` | Wikimedia Commons, [File:Interactive Brokers Logo (2014).svg](https://commons.wikimedia.org/wiki/File:Interactive_Brokers_Logo_(2014).svg) |
| `coinbase.svg` | Wikimedia Commons, [File:Coinbase.svg](https://commons.wikimedia.org/wiki/File:Coinbase.svg) |
| `coinmarketcap.svg` | Wikimedia Commons, [File:Coinmarketcap svg logo.svg](https://commons.wikimedia.org/wiki/File:Coinmarketcap_svg_logo.svg) |

All names and logos are trademarks of their respective owners and are used only to indicate compatibility.
Check each brand's guidelines before shipping (most allow monochrome use but forbid altering the mark).
