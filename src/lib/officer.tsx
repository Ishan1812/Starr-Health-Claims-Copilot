import { createContext, useContext, useState, type ReactNode } from "react";

const OfficerContext = createContext<{ officer: string; setOfficer: (name: string) => void }>({ officer: "", setOfficer: () => {} });

/** Who is deciding. In production this comes from the insurer's single sign-on. */
export function OfficerProvider({ children }: { children: ReactNode }) {
  const [officer, setName] = useState(() => localStorage.getItem("starr-officer") ?? "Pilot officer 1");
  function setOfficer(name: string) {
    localStorage.setItem("starr-officer", name);
    setName(name);
  }
  return <OfficerContext.Provider value={{ officer, setOfficer }}>{children}</OfficerContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export const useOfficer = () => useContext(OfficerContext);
