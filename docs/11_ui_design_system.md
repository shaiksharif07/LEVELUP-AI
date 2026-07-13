# UI Design System: LEVELUP AI

This document establishes the UI design system, custom CSS rules, components style, animations, and design tokens inspired by the original *Solo Leveling* interface.

---

## 1. Design Tokens

### A. Color Palette
To create the dark cyber-aesthetic of "The System", we use dark grays and deep blues paired with glowing electric accents.

| Variable Name | Hex Code | Purpose |
| :--- | :--- | :--- |
| `--system-bg` | `#070b10` | Main application background. |
| `--system-card-bg` | `rgba(13, 22, 34, 0.75)` | Translucent glassmorphic surfaces. |
| `--system-blue` | `#00d2ff` | Primary interactive elements, active borders, cyan glow. |
| `--system-purple` | `#7000ff` | Accents, high-tier gates, S-rank indicators. |
| `--system-text-primary` | `#f0f6fc` | Headers and high contrast labels. |
| `--system-text-muted` | `#8b949e` | Secondary descriptive text. |
| `--system-alert` | `#ff3860` | Penalty warnings, health bar, failed quests. |

### B. Typography
- **Primary Font**: `"Outfit"`, `"Inter"`, sans-serif (imported from Google Fonts).
- **Style Rules**:
  - Headers (`h1`, `h2`, `h3`) utilize uppercase letters, tracking (letter-spacing: `0.1em`), and a subtle text-shadow glow (`0 0 8px rgba(0, 210, 255, 0.4)`).
  - Body text uses high readability line-heights (`1.6`).

---

## 2. Components Design

### A. System Card
Glassmorphic cards with sharp corner borders reminiscent of retro-futuristic HUD screens:
- **Properties**:
  - `background: var(--system-card-bg)`
  - `backdrop-filter: blur(12px)`
  - `border: 1px solid rgba(0, 210, 255, 0.2)`
  - `box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.3)`
  - Hover state adds `--system-glow` to borders.

### B. Glow Button
Buttons that feel alive and responsive:
- **Properties**:
  - `background: transparent`
  - `color: var(--system-blue)`
  - `border: 1px solid var(--system-blue)`
  - Transition speed: `0.2s ease`
  - Hover triggers: `background: var(--system-blue); color: #000; box-shadow: var(--system-glow);`

---

## 3. Dynamic Micro-Animations

### A. Level Up Notification Alert
Triggers a modal dialog that scales down with an intense blue flare effect.
```css
@keyframes system-alert-entrance {
  0% {
    transform: scale(0.85);
    opacity: 0;
    box-shadow: 0 0 0px rgba(0, 210, 255, 0);
  }
  50% {
    box-shadow: 0 0 30px rgba(0, 210, 255, 0.8);
  }
  100% {
    transform: scale(1);
    opacity: 1;
    box-shadow: var(--system-glow);
  }
}
```

### B. XP Progress Bar filling
XP increment triggers a width transition with a neon trail styling:
```css
.progress-bar-fill {
  background: linear-gradient(90deg, var(--system-blue), var(--system-purple));
  transition: width 0.6s cubic-bezier(0.1, 0.8, 0.2, 1);
  box-shadow: 0 0 10px var(--system-blue);
}
```
