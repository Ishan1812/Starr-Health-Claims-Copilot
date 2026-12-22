import { lazy, Suspense } from "react";
import { Routes, Route, Link } from "react-router";
import { LoaderCircle } from "lucide-react";
import { Toaster } from "sonner";
import { AppShell } from "@/components/AppShell";
import { OfficerProvider } from "@/lib/officer";
import Workbench from "@/pages/Workbench";

const Evaluations = lazy(() => import("@/pages/Evaluations"));
const Runbook = lazy(() => import("@/pages/Runbook"));

function NotFound() {
  return <main className="center-state not-found"><span>404</span><h1>Page not found</h1><p>This address does not match any page.</p><Link to="/">Return to workbench</Link></main>;
}

export default function App() {
  return <OfficerProvider><AppShell><Suspense fallback={<div className="center-state"><LoaderCircle className="animate-spin" /><p>Loading page…</p></div>}><Routes>
    <Route path="/" element={<Workbench />} />
    <Route path="/evals" element={<Evaluations />} />
    <Route path="/runbook" element={<Runbook />} />
    <Route path="*" element={<NotFound />} />
  </Routes></Suspense><Toaster position="bottom-right" richColors /></AppShell></OfficerProvider>;
}
