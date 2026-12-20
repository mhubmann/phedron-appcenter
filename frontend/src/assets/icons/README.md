# Packaged Icon Sources & Commercial Licensing Policy

To keep Phedron Order Hub visually homogeneous, offline-reliable as a PWA, and cleared for commercial use, all UI icons must come from one of the approved packaged sources below and be bundled locally (never hotlinked at runtime):

| Source | Collection / Package | License | Commercial Use | Usage |
| :--- | :--- | :--- | :--- | :--- |
| **Lucide** | `lucide-react` (npm dependency) | ISC License | Allowed | Primary UI controls, navigation, and actions |
| **SVG Repo** | Modern UI Icons by Templarian | Public Domain (PD) | Allowed | Status & infrastructure glyphs (`network-server-disconnect`, asset `#370383`) |

## Adding New Icons

1. Prefer existing `lucide-react` icons first to preserve consistent stroke weight and geometry.
2. When a domain-specific glyph is required from SVG Repo, select assets explicitly licensed **PD (Public Domain)**, **MIT**, **ISC**, or **Apache-2.0** (free for commercial use without restrictive copyleft or non-commercial clauses).
3. Save the SVG locally under `src/assets/icons/`, switch fixed `#000000` fills to `currentColor` for light/dark theme compatibility, expose it via a React wrapper in `src/components/icons/`, and register the asset ID and license in this table.
