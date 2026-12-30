# Anodized Graphite & Warm Paper — Design System v2

This document is the locked source of truth for the **v2 "Anodized Graphite & Warm Paper"** design system across both the **React + Vite web application** and **Flutter mobile applications** (`owner_app`, `driver_app`).

---

## 1. Brand Configuration

- Keep the placeholder brand name (`SC1 Transport`) in a single shared config constant so it can be swapped in one place:
  - **Web**: `frontend/src/config/brand.js` → `BRAND_NAME` / `BRAND_CONFIG.name`
  - **Flutter**: `lib/core/config/brand_config.dart` → `BrandConfig.name`

---

## 2. Color Tokens

| Token | Hex / Value | Usage |
| :--- | :--- | :--- |
| **Graphite Primary Key** | `#1C1F22` | Sticky header, sidebar, primary dark surfaces, dark text ink |
| **Graphite Ambient Sheen** | `radial-gradient(ellipse 80% 50% at 50% 0%, rgba(255,255,255,0.06), transparent)` | Subtle overhead sheen on `#1C1F22` hero & closing bands |
| **Matte Raised Button Gradient** | `#2C3137` → `#1C1F22` + `1px` top rim `rgba(255,255,255,0.12)` | Primary dark buttons (`primary-dark`), no gloss |
| **Inverted Primary CTA** | `#F5F4F0` fill / `#1C1F22` text | Primary CTA on dark `#1C1F22` surfaces (`primary-inverted`) |
| **Warm Paper Canvas** | `#F5F4F0` | Main page & workspace canvas |
| **Raised Card Surface** | `#FFFFFF` + `1px` `#E5E2DA` border | Elevated content cards, bento tiles, dashboard cards |
| **Warm Stone Recessed Track** | `#ECEAE4` (border `#E2DFD7`, band hairline `#DFDCD4`) | Secondary buttons, segmented tracks, recessed bands |
| **Muted Ink Blue** | `#2B4C7E` | Links, active route indicators, Live GPS map route line |
| **Commercial Plate Strip** | `#D9A11B` | `3px` left strip inside framed tabular-mono plate badges |
| **Crimson (Critical / Leak)** | `#B91C1C` (tint `rgba(185,28,28,0.06)`, border `rgba(185,28,28,0.28)`) | Diesel leak flags, `3px` left card accent strip, negative variance |
| **Amber (Warning / Offline)** | `#B45309` (tint `rgba(180,83,9,0.07)`, border `rgba(180,83,9,0.28)`) | Delays, GPS offline, expiring documents, pending tags |
| **Pine (Moving / Verified)** | `#166534` (tint `rgba(22,101,52,0.07)`, border `rgba(22,101,52,0.26)`) | Moving vehicles, verified bills, settled states |
| **Ink Hierarchy (Light)** | Primary `#1C1F22` · Secondary `#525860` · Muted `#6E747C` | Body prose and metadata on `#F5F4F0` / `#FFFFFF` |
| **Ink Hierarchy (Dark)** | Primary `#F5F4F0` · Secondary `rgba(245,244,240,0.72)` · Muted `rgba(245,244,240,0.52)` | Copy on `#1C1F22` surfaces |

---

## 3. Typography & Case Rules

1. **UI Prose**: `'Plus Jakarta Sans'`, fallback `'DM Sans'`, `system-ui`, `sans-serif`.
2. **Tabular Monospace**: `'IBM Plex Mono'` with `font-variant-numeric: tabular-nums`.
   - **STRICT RULE**: Use tabular monospace **ONLY** for:
     - Truck registration plates (`UP 12 AZ 2390`)
     - Currency figures (`₹9,720`, `₹28,500`, `-₹11,200`)
     - Fuel/volume figures (`+108 L`, `210 L`, `102 L`)
     - Trip IDs (`TRP-4082`) and aligned telemetry metrics (`410 km`, `52 km/h`)
   - Never apply monospace to headings, buttons, or UI prose.
3. **Strict Sentence Case**:
   - Use **Sentence case** everywhere: headings, buttons, navigation links, eyebrows, tags, and form labels.
   - **NEVER** use ALL-CAPS buttons or headings.

---

## 4. Radii, Elevation & Matte Surfaces

- **Cards & Buttons**: `8px` (`rounded-[8px]` / `BorderRadius.circular(8)`).
- **Outlined Status Tags & Plate Badges**: `4px–6px` (`rounded-[5px]` / `BorderRadius.circular(5)`).
- **Two-Stage Ambient Card Shadow**:
  - `0 1px 2px rgba(28, 31, 34, 0.04), 0 8px 24px -4px rgba(28, 31, 34, 0.06)`
- **Matte Discipline**:
  - No glossy/shiny button highlights or specular sweeps.
  - No neon glows or saturated box-shadow halos.
  - No puffy `rounded-full` status pills—always use sharp `4px–6px` outlined tags with subtle tint.

---

## 5. React + Vite Web Implementation

### CSS Variables (`frontend/src/index.css`)
- `--v2-graphite: #1C1F22`
- `--v2-paper: #F5F4F0`
- `--v2-card: #FFFFFF`
- `--v2-card-border: #E5E2DA`
- `--v2-stone: #ECEAE4`
- `--v2-stone-border: #E2DFD7`
- `--v2-band-hairline: #DFDCD4`
- `--v2-ink-blue: #2B4C7E`
- `--v2-plate-amber: #D9A11B`
- `--v2-crimson: #B91C1C`
- `--v2-amber: #B45309`
- `--v2-pine: #166534`

### Tailwind Tokens (`frontend/tailwind.config.js`)
- Colors: `v2.graphite`, `v2.paper`, `v2.stone`, `v2.stone-border`, `v2.band-hairline`, `v2.card-border`, `v2.ink-blue`, `v2.plate-strip`, `v2.crimson`, `v2.amber`, `v2.pine`
- Fonts: `font-v2` (`Plus Jakarta Sans`), `font-mono` (`IBM Plex Mono`)
- Shadows: `shadow-v2-card`, `shadow-v2-frame`

### Reusable Base Components (`frontend/src/components/ui/`)
- `PlateBadge`: Framed tabular-mono truck plate with optional `3px` `#D9A11B` commercial left strip.
- `StatusTag`: Sharp `5px` outlined status tag (`leak`, `verified`, `pending`) with subtle tint and tiny icon.
- `MatteButton`: Matte `8px` button (`primary-dark`, `primary-inverted`, `secondary-stone`, `outline-dark`).

---

## 6. Flutter Implementation Mapping (`owner_app` / `driver_app`)

Map these exact constants inside `lib/core/theme/app_colors.dart` and `lib/core/theme/app_theme.dart`:

```dart
abstract final class V2Colors {
  static const Color graphite = Color(0xFF1C1F22);
  static const Color graphiteRaisedTop = Color(0xFF2C3137);
  static const Color paper = Color(0xFFF5F4F0);
  static const Color card = Color(0xFFFFFFFF);
  static const Color cardBorder = Color(0xFFE5E2DA);
  static const Color stone = Color(0xFFECEAE4);
  static const Color stoneBorder = Color(0xFFE2DFD7);
  static const Color bandHairline = Color(0xFFDFDCD4);
  static const Color inkBlue = Color(0xFF2B4C7E);
  static const Color plateAmber = Color(0xFFD9A11B);
  static const Color crimson = Color(0xFFB91C1C);
  static const Color amber = Color(0xFFB45309);
  static const Color pine = Color(0xFF166534);
}
```

- **Typography**: Configure `ThemeData.textTheme` with `Plus Jakarta Sans` (`GoogleFonts.plusJakartaSansTextTheme()`) and create a dedicated `V2Typography.tabularMono` style using `IBM Plex Mono` + `fontFeatures: [FontFeature.tabularFigures()]` for plates, `₹` amounts, litres, and trip IDs.
- **Shapes**: `RoundedRectangleBorder(borderRadius: BorderRadius.circular(8))` for cards and buttons; `BorderRadius.circular(5)` for `StatusTag` and `PlateBadge`.
- **Alert Strip Cards**: Wrap card content in a `Container` with `Border(left: BorderSide(color: V2Colors.crimson, width: 3))` (using `ClipRRect(borderRadius: BorderRadius.circular(8))`).
- **Two-Stage Shadow**:
  ```dart
  const v2CardShadows = [
    BoxShadow(color: Color(0x0A1C1F22), blurRadius: 2, offset: Offset(0, 1)),
    BoxShadow(color: Color(0x0F1C1F22), blurRadius: 24, spreadRadius: -4, offset: Offset(0, 8)),
  ];
  ```
