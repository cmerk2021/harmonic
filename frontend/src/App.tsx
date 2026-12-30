import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { api, setUnauthorizedHandler } from "./api";
import { AuthCtx, Me } from "./auth";
import { Wordmark } from "./components/Logo";
import { Loading } from "./components/ui";
import CreatePage from "./pages/Create";
import EditPage from "./pages/Edit";
import ExtendPage from "./pages/Extend";
import HistoryPage from "./pages/History";
import LibraryPage from "./pages/Library";
import LoginPage from "./pages/Login";
import PresetsPage from "./pages/Presets";
import SettingsPage from "./pages/Settings";

const NAV = [
  { to: "/library", label: "Library", icon: "M4 6h16M4 12h16M4 18h10" },
  { to: "/create", label: "Create", icon: "M12 5v14M5 12h14" },
  { to: "/presets", label: "Presets", icon: "M4 5h7v7H4zM13 5h7v7h-7zM4 14h7v6H4zM13 14h7v6h-7z" },
  { to: "/extend", label: "Extend", icon: "M5 12h10M12 7l5 5-5 5M19 5v14" },
  { to: "/edit", label: "Edit", icon: "M4 20h4L19 9l-4-4L4 16zM14 6l4 4" },
  { to: "/history", label: "History", icon: "M12 8v5l3 2M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5" },
  { to: "/settings", label: "Settings", icon: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z", admin: true },
];

function Icon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}

export default function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [cfg, setCfg] = useState<{ navidrome_configured: boolean } | null>(null);
  useEffect(() => {
    setUnauthorizedHandler(() => setMe(null));
    api("/api/config").then(setCfg).catch(() => setCfg({ navidrome_configured: false }));
    api<Me>("/api/auth/me")
      .then(setMe)
      .catch(() => setMe(null));
  }, []);
  const logout = async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    setMe(null);
  };
  if (cfg && !cfg.navidrome_configured)
    return (
      <div className="grid min-h-screen place-items-center p-6">
        <div className="card max-w-lg">
          <Wordmark />
          <h1 className="mt-4 text-2xl font-bold">Setup required</h1>
          <p className="mt-2 muted">
            The <code>NAVIDROME_URL</code> environment variable is not set. Point it at your Navidrome server (e.g. <code>http://navidrome:4533</code>) and restart the container.
          </p>
        </div>
      </div>
    );
  if (me === undefined) return <Loading />;
  if (!me) return <LoginPage onLogin={setMe} />;
  const nav = NAV.filter((n) => !n.admin || me.is_admin);
  return (
    <AuthCtx.Provider value={{ me, logout }}>
      <div className="min-h-screen bg-[radial-gradient(ellipse_at_top_left,rgba(139,92,246,.12),transparent_50%),radial-gradient(ellipse_at_bottom_right,rgba(236,72,153,.08),transparent_50%)] md:flex">
        <aside className="sticky top-0 z-30 flex items-center justify-between border-b border-zinc-200 bg-white/80 px-4 py-3 backdrop-blur dark:border-white/10 dark:bg-black/40 md:h-screen md:w-60 md:flex-col md:items-stretch md:justify-start md:border-b-0 md:border-r md:py-6">
          <div className="md:mb-8 md:px-2">
            <Wordmark />
          </div>
          <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-30 flex justify-around border-t border-zinc-200 bg-white/95 px-1 py-1 backdrop-blur dark:border-white/10 dark:bg-zinc-950/95 md:static md:flex-col md:justify-start md:gap-1 md:border-0 md:bg-transparent md:p-0">
            {nav.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                className={({ isActive }) =>
                  `flex flex-col items-center gap-0.5 rounded-xl px-2 py-1.5 text-[10px] font-semibold transition focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 md:flex-row md:gap-3 md:px-3 md:py-2.5 md:text-sm ${
                    isActive ? "bg-brand-600/15 text-brand-600 dark:text-brand-300" : "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-white/5"
                  }`
                }
              >
                <Icon d={n.icon} />
                {n.label}
              </NavLink>
            ))}
          </nav>
          <div className="flex items-center gap-2 md:mt-auto md:px-2">
            <span className="text-sm muted">{me.username}</span>
            {me.is_admin && <span className="chip">admin</span>}
            <button className="btn-ghost px-2 py-1 text-xs" onClick={logout}>
              Log out
            </button>
          </div>
        </aside>
        <main className="mx-auto w-full max-w-6xl px-4 pb-28 pt-6 md:px-8 md:pb-10 md:pt-10">
          <Routes>
            <Route path="/" element={<Navigate to="/library" replace />} />
            <Route path="/library" element={<LibraryPage />} />
            <Route path="/create" element={<CreatePage />} />
            <Route path="/presets" element={<PresetsPage />} />
            <Route path="/extend" element={<ExtendPage />} />
            <Route path="/edit" element={<EditPage />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="/settings" element={me.is_admin ? <SettingsPage /> : <Navigate to="/library" />} />
            <Route path="*" element={<Navigate to="/library" replace />} />
          </Routes>
        </main>
      </div>
    </AuthCtx.Provider>
  );
}
