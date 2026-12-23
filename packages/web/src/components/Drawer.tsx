// The drawer's shell: a panel from the right with its title and a close button, closed by Escape or
// a click outside. The Data and Assumptions drawers and "What's next" use it (the same styling as
// the drawer).

import { useEffect, type ReactNode } from "react";

export function Drawer({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="drawer" role="dialog" aria-label={title} onClick={onClose}>
      <div className="d" onClick={(e) => e.stopPropagation()}>
        <div className="row">
          <h2 className="grow">{title}</h2>
          <button onClick={onClose}>Close</button>
        </div>
        {children}
      </div>
    </div>
  );
}
