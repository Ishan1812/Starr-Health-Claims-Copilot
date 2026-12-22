import type { ReactNode } from "react";
import { NavLink } from "react-router";
import { Activity, BookOpen, ClipboardCheck, UserRound } from "lucide-react";
import { useCapabilities } from "@/api/client";
import { useOfficer } from "@/lib/officer";

export function AppShell({ children }: { children: ReactNode }) {
  const { officer, setOfficer } = useOfficer();
  const capabilities = useCapabilities();
  return (
    <div className="min-h-[100dvh] bg-[var(--semantic-page)] text-[var(--semantic-text)]">
      <header className="app-header">
        <NavLink to="/" className="brand" aria-label="Starr Claims Copilot home">
          <span className="brand-mark" aria-hidden="true"><Activity size={19} strokeWidth={2.4} /></span>
          <span><strong>starr</strong><span className="brand-divider">/</span>claims copilot</span>
        </NavLink>
        <nav className="top-nav" aria-label="Primary navigation">
          <NavLink to="/" end><ClipboardCheck size={16} />Workbench</NavLink>
          <NavLink to="/evals"><Activity size={16} />Evaluations</NavLink>
          <NavLink to="/runbook"><BookOpen size={16} />Rollout runbook</NavLink>
        </nav>
        <div className="residency"><label className="officer-picker"><UserRound size={15} aria-hidden="true" />Officer<input value={officer} onChange={(event) => setOfficer(event.target.value)} aria-label="Officer name" /></label></div>
      </header>
      {children}
      <footer className="app-footer">Rules {capabilities.data?.rulesVersion ?? "…"} <span>·</span> {capabilities.data?.coreConfigured ? "Core system connected" : "Core system not connected"} <span>·</span> An officer decides every claim</footer>
    </div>
  );
}
