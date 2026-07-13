# Frontend Structure: LEVELUP AI

This document maps out the frontend directory structure, UI styles, state management, and routing patterns for the React + TypeScript + Vite application.

---

## 1. Directory Blueprint

```
frontend/
├── index.html
├── package.json
├── vite.config.ts
└── src/
    ├── App.tsx              # Component routing & context wrapping
    ├── index.css            # Solo Leveling styling & keyframe animations
    ├── main.tsx             # React DOM injection point
    ├── components/
    │   ├── GlowButton.tsx   # Action button with drop-shadow neon glow
    │   ├── Navbar.tsx       # Floating header resembling Jin-Woo's status bar
    │   ├── ProgressBar.tsx  # Dynamic bar with level-up animations
    │   ├── SystemCard.tsx   # Cyber-styled container with corner highlights
    │   └── SystemAlert.tsx  # System window popup for critical alerts (Level Up!)
    ├── context/
    │   ├── AuthContext.tsx  # Holds current token and player state
    │   └── AlertContext.tsx # Dispatches the blue "System" alerts globally
    ├── hooks/
    │   ├── useFetch.ts      # Custom hook to trigger API requests with loading indicators
    │   └── useInterval.ts   # Helper for timed dungeon instances
    ├── pages/
    │   ├── Dashboard.tsx    # Main status panel, XP gauges, and stats allocator
    │   ├── Dungeons.tsx     # Gate directory and workout challenge details
    │   ├── Login.tsx        # Cyberpunk style authentication screen
    │   ├── Quests.tsx       # Daily task progression list
    │   └── Register.tsx     # Player onboarding screen
    ├── services/
    │   └── api.ts           # Axios instance with auth interceptors
    └── types/
        └── index.ts         # Global TypeScript interfaces for User, Quest, Dungeon
```

---

## 2. Coding Patterns

### A. Modular Styling
- Styling is implemented using pure custom CSS with extensive CSS custom properties (variables) defined in `src/index.css`.
- Translucent layouts (using `backdrop-filter: blur(12px)`) recreate the translucent blue UI windows from the manhwa.
- Neon glow variables are configured globally:
  ```css
  :root {
    --system-blue: #00d2ff;
    --system-glow: 0 0 15px rgba(0, 210, 255, 0.6);
    --system-dark: #090e14;
    --system-card-bg: rgba(13, 20, 30, 0.75);
    --system-border: 1px solid rgba(0, 210, 255, 0.3);
  }
  ```

### B. Route Management
- Routing is managed via `react-router-dom` in `src/App.tsx`.
- Protected views (`Dashboard`, `Quests`, `Dungeons`) are wrapped inside an `AuthGuard` component that checks for an active access token, redirecting unauthenticated requests to the `/login` route.

### C. State Management
- Global player information (level, experience, credentials) is synchronized in `AuthContext`.
- Axios interceptors inject the `Authorization: Bearer <token>` header automatically before every network request.
- When an API request returns an updated user status with a level greater than current local context state, the `AlertContext` triggers the "SYSTEM: You have leveled up!" modal.
