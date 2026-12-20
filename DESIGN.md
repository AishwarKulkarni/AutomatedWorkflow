# Notch Design System

Notch keeps the recognizable **matte obsidian + glowing OLED cyan** Dynamic Island identity while adopting Opensky's clarity, contrast, accessibility, and motion discipline.

All values live in `src/ui/tokens.py`. **Never write raw hex colors, font sizes, or corner radii inside widgets.**

---

## 1. Design Rules

1. **Collapsed purity:** The Collapsed View shows **only** the animated Eyes. No dots, badges, or waveforms inside the pill.
2. **Hover-only Stop Circle:** During an active Task, the external **Stop Circle** appears to the right of the pill *only* on hover (inside transparent right-side padding so the Eyes stay dead-center).
3. **Pointer Reply Box stays gentle:** 3 wrapped lines max, auto-scrolling smoothly, click-through, edge-flipping, 4 s fade-out after completion.
4. **One main button per screen:** Cyan `#36E4FF` with dark `#0A0E12` text (>10:1 contrast), saying what happens next (`"Turn on microphone"`, not `"OK"`).
5. **Never a dead end:** Every refusal, bad key, offline server, or timeout names what happened and offers the next action.
6. **Always say where data goes:** When voice, screenshots, or keys leave the PC, name the recipient on the same screen.
7. **Ask only when a mistake costs something:** Opening, scrolling, finding, and reading never prompt. Silence (24 s) means No.
8. **No raw values:** Colors, type sizes, spacing, and radii come strictly from `src/ui/tokens.py`.
9. **Minimum readability:** **13 px** minimum text size, **>= 4.5:1** contrast for all body/label text, and **never color alone** (pair semantic states with icon or words).
10. **Stop is always reachable:** Hover Stop Circle while collapsed, Stop button while expanded, and `Esc` everywhere.

---

## 2. Color Tokens (Obsidian + OLED Cyan Only)

Legacy mint (`#00FF7F`) is **removed**.

| Role | Token | Value | Notes |
|---|---|---|---|
| Primary surface | `BG` | `#151517` | Matte obsidian Dynamic Island, sheets, Pointer Reply Box |
| Elevated surface / field | `SURFACE_WELL` | `#1D1D21` | Inputs, rows, cards |
| Hairline border | `BORDER` | `#2E3036` | Subtle 1 px outer edge |
| Primary text | `TEXT` | `#F2F5F7` | >14:1 contrast on `#151517` |
| Supporting text | `TEXT_MUTED` | `#A4ACB5` | >=7:1 contrast on `#151517` |
| Brand accent & Eyes | `EYES_COLOR` / `ACCENT` | `#36E4FF` | Glowing OLED cyan (~11.5:1 on `#151517`) |
| Primary button text | `ON_ACCENT` | `#0A0E12` | >10:1 contrast on `#36E4FF` |
| Listening Eyes tint | `ICE` | `#D9F8FF` | Soft icy cyan pulse |
| Semantic: Done | `OK` | `#4ADE80` | Calm green tick/flash only — **not** a decorative brand accent |
| Semantic: Waiting / Warn | `WARN` | `#FBBF24` | Amber — always paired with dash/icon/label |
| Semantic: Stop / Error | `STOP` | `#FF5C57` | Destructive/Stop/Error — always paired with icon/words |

---

## 3. Typography & Spacing

- **Font stack:** `'Segoe UI', Inter, system-ui, sans-serif` (monospace `'Cascadia Mono', 'Consolas', monospace` for keys, URLs, and Approval Sheet text previews).
- **Scale (no text below `13 px`):**
  - `TITLE`: `22 px`, weight `650` (Setup headings, panel headers)
  - `HEADING`: `16 px`, weight `620` (Section & Approval Sheet headings)
  - `BODY`: `14 px`, weight `400` (Chat messages, settings rows, Pointer Reply Box)
  - `LABEL`: `13 px`, weight `600` (Buttons, tabs, view switcher)
  - `CAPTION`: `13 px`, weight `400` (Hints, supporting lines — **smallest allowed**)
- **Spacing:** 4 px grid (`4, 8, 12, 16, 20, 24`).
- **Corner Radii:** Windows 11 crisp geometry — pill (`(height - pad) // 2` collapsed), shell (`16 px` expanded), cards/Pointer Reply Box (`12 px`), controls/inputs (`8 px`), Stop Circle (`999 px`).

---

## 4. Key Surface Specs

| Surface | Dimensions / Anchor | Behavior |
|---|---|---|
| **Collapsed View** | Pill `170×64`, centered at `top: 4 px` | Eyes centered (`88×26` widget). Transparent right padding holds the `32×32` **Stop Circle** (`8 px` gap outside pill) revealed only on hover during an active Task. |
| **Pointer Reply Box** | Max width `300 px`, `12 px` padding, 3 lines max | Appears `18 px` right of cursor (flips left near screen edge). Smooth auto-scroll on stream. `1 px` `BORDER`, `BG` at ~94% alpha, click-through, fades out over `300 ms` after `4 s`. |
| **Expanded View** | `460×520`, centered at `top: 4 px` | `OutExpo` `300 ms` morph. Header: `Notch` · `ViewSwitcher` (`Chat` / `Workflows` / `Settings`) · `+` (Chat only). |
| **Approval Sheet** | `380 px` wide, grows to fit preview + scrollable details | Non-focusable (`WindowDoesNotAcceptFocus`), `WDA_EXCLUDEFROMCAPTURE`, plain monospace text with visible Unicode escapes, `Cancel` focused visually as safe choice, `Allow` disabled until scrolled + `400 ms` elapsed. |

---

## 5. Motion & Accessibility

- **Motion:** Ease-out (`OutExpo` / cubic ease-out). No bouncing, no decorative spinning.
  - Hover/button feedback: `160–200 ms`
  - Expand/collapse morph: `300 ms`
  - Pointer Reply Box fade-out: `300 ms`
  - Respect Windows "Show animations" / reduced-motion preference (instant swaps, static level).
- **Accessibility:**
  - Visible keyboard focus outline (`2 px solid #36E4FF`, `2 px` offset) on every focusable control.
  - Minimum hit target height: `32 px` (Stop Circle, compact controls), `38 px` (Setup & primary actions).
  - Full keyboard reachability (`Tab` order, `Enter` main action except Approval Sheet, `Esc` stop/collapse).
  - Clear accessible names (`setAccessibleName`) on icon-only buttons (`+`, mic, Stop Circle, back).

---

## 6. Copy & Tone Rules

- Plain, calm, helpful language: `"Google didn't accept your key"` (not `"Error 401"`), `"Not sent. Your message is still here."` (not `"Operation cancelled"`), `"Allow"` (not `"Confirm"` / `"Allow once"`).
- Sentence case everywhere. No exclamation marks, no emoji, no `"oops"`, no `"please"`.
- Refer to the app as **Notch**, never `"we"` or `"I"`. Only AI replies speak in first person.
- Name the exact Windows surface (`"tray"`, `"taskbar"`, `"Windows Settings"`).
