import type { ReactNode } from "react";
import { Link, type To } from "react-router-dom";

export function BackLink({
  to,
  children,
  className = "",
}: {
  to: To;
  children: ReactNode;
  className?: string;
}) {
  return (
    <Link className={className ? `back ${className}` : "back"} to={to}>
      <svg className="back-arrow" viewBox="0 0 16 16" aria-hidden="true">
        <path
          d="M10 3L5 8l5 5"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      {children}
    </Link>
  );
}
