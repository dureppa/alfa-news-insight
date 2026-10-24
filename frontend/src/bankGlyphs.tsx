import type { FC, SVGProps } from "react";

type Glyph = FC<SVGProps<SVGSVGElement>>;

function LineIcon({ children, ...props }: SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="18"
      height="18"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      {children}
    </svg>
  );
}

export const RequestsIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <path d="M7 3.5h7.2L18 7.2V15" />
    <path d="M14 3.5V7.2H18" />
    <path d="M6.5 16.5h7.2" />
    <path d="M12.2 14.2l3.3 2.3-3.3 2.3" />
  </LineIcon>
);

export const PlusIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <path d="M12 5v14M5 12h14" />
  </LineIcon>
);

export const OperationsIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <rect x="4.5" y="9" width="15" height="10.5" rx="3" />
    <path d="M8 9.2V7.4A4 4 0 0 1 12 4.2 4 4 0 0 1 16 7.4v1.8" />
    <path d="M9.2 13.2h5.6" />
  </LineIcon>
);

export const PaymentsWorkIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <path d="M12 8.2V12l2.2 1.4" />
    <path d="M19.2 12a7.2 7.2 0 1 1-2.1-5.1" />
    <path d="M16.2 4.2v3.2H19.4" />
  </LineIcon>
);

export const RegistriesIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <path d="M7 3.5h7.2L18 7.2V16" />
    <path d="M14 3.5V7.2H18" />
    <path d="M12 11.5v7" />
    <path d="M9.2 16.2 12 18.8l2.8-2.6" />
  </LineIcon>
);

export const StatementIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <path d="M7 3.5h7.2L18 7.2V15" />
    <path d="M14 3.5V7.2H18" />
    <circle cx="15.2" cy="17.2" r="2.3" />
  </LineIcon>
);

export const AccountsIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <rect x="5" y="5" width="14" height="14" rx="2.2" />
    <path d="M8 10h8" />
  </LineIcon>
);

export const CounterpartiesIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <circle cx="9" cy="9" r="2.6" />
    <path d="M4.6 18.2c.5-2.5 2.3-3.8 4.4-3.8s3.9 1.3 4.4 3.8" />
    <circle cx="16.2" cy="10" r="2" />
    <path d="M15.2 14.6c1.4-.2 2.6.2 3.6 1.4" />
  </LineIcon>
);

export const CertificatesIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <path d="M6.5 3.5h11v17h-11z" />
    <text
      x="12"
      y="16"
      textAnchor="middle"
      fill="currentColor"
      stroke="none"
      fontSize="10"
      fontWeight="700"
    >
      A
    </text>
  </LineIcon>
);

export const InvoicesIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <path d="M7 3.5h10V16l-2.2-1.6L12.5 16 10.2 14.4 8 16V3.5" />
    <path d="M9.5 8h5" />
  </LineIcon>
);

export const CardsIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <rect x="3.5" y="7" width="17" height="11" rx="2" />
    <path d="M3.5 11h17" />
  </LineIcon>
);

export const ProcurementIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <circle cx="12" cy="12" r="9" strokeDasharray="1.6 2.2" />
    <path d="M12 15.2c.2-2.2 1.6-3.2 1.6-5a1.6 1.6 0 0 0-3.2 0c0 1.8 1.4 2.8 1.6 5z" />
    <path d="M9.2 14.2c-1.4 1.2-1.2 2.6-.2 3.2" />
    <path d="M14.8 14.2c1.4 1.2 1.2 2.6.2 3.2" />
    <path d="M12 15.2v3" />
  </LineIcon>
);

export const DownloadDocIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <path d="M7 4h6.5L17 7.6V16H7z" />
    <path d="M13.2 4v3.6H17" />
    <path d="M12 9.2v5.2" />
    <path d="M9.6 12.4 12 14.6l2.4-2.2" />
  </LineIcon>
);

export const ImportDocIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <path d="M7 4h6.5L17 7.6V16H7z" />
    <path d="M13.2 4v3.6H17" />
    <path d="M12 14.6V9.4" />
    <path d="M9.6 11.6 12 9.4l2.4 2.2" />
  </LineIcon>
);

export const CreatePaymentIcon: Glyph = (props) => (
  <LineIcon {...props}>
    <path d="M7 4h6.5L17 7.6V16H7z" />
    <path d="M13.2 4v3.6H17" />
    <path d="M10.2 12h3.6M12 10.2V13.8" />
  </LineIcon>
);

export function ServicesMark() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
      <circle cx="4.3" cy="4.3" r="2.15" fill="#1a1a1a" />
      <circle cx="4.3" cy="13.5" r="2.15" fill="#1a1a1a" />
      <circle cx="13.5" cy="4.3" r="2.15" fill="#ef3124" />
      <path
        d="M13.5 10.4v6.2M10.4 13.5h6.2"
        stroke="#ef3124"
        strokeWidth="1.7"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function FlatCardArt() {
  return (
    <svg className="ab-card-art" viewBox="0 0 240 190" aria-hidden="true">
      <rect x="36" y="128" width="190" height="34" rx="8" fill="#ef3124" />
      <rect x="18" y="58" width="200" height="112" rx="14" fill="#c8ccd4" />
      <rect x="18" y="58" width="200" height="22" rx="8" fill="#b7bcc6" />
      <polygon
        points="78,16 118,40 118,86 78,110 38,86 38,40"
        fill="#d7dae2"
        stroke="#f4f5f7"
        strokeWidth="4"
      />
      <circle cx="78" cy="52" r="12" fill="#f7f8fa" />
      <path d="M56 84c3-16 12-22 22-22s19 6 22 22" fill="#f7f8fa" />
      <text
        x="118"
        y="148"
        textAnchor="middle"
        fill="#3dce7a"
        fontSize="16"
        fontFamily="ui-monospace, monospace"
      >
        1010 0 1010 0
      </text>
    </svg>
  );
}

export function JoystickArt() {
  return (
    <svg className="ab-story-art" viewBox="0 0 180 120" aria-hidden="true">
      <rect x="16" y="58" width="148" height="52" rx="18" fill="#5c616b" />
      <rect x="28" y="68" width="124" height="32" rx="10" fill="#3e434c" />
      <circle cx="52" cy="84" r="7" fill="#2c3036" />
      <circle cx="124" cy="80" r="8" fill="#ef3124" />
      <circle cx="142" cy="88" r="6" fill="#ef3124" />
      <path d="M86 70 104 28" stroke="#d5d8e0" strokeWidth="10" strokeLinecap="round" />
      <circle cx="108" cy="22" r="18" fill="#e6e8ee" />
      <circle cx="108" cy="22" r="10" fill="#ef3124" />
      <circle cx="108" cy="22" r="4" fill="#f7f8fa" />
    </svg>
  );
}

export function SummitArt() {
  return (
    <svg className="ab-story-art ab-summit-art" viewBox="0 0 160 90" aria-hidden="true">
      <rect x="8" y="28" width="46" height="28" rx="3" fill="#2f6fed" transform="skewY(-8)" />
      <rect x="40" y="40" width="52" height="30" rx="3" fill="#1f9d55" transform="skewY(-6)" />
      <rect x="78" y="22" width="48" height="26" rx="3" fill="#ef3124" transform="skewY(-8)" />
      <rect x="96" y="48" width="50" height="24" rx="3" fill="#7a5cff" transform="skewY(-6)" />
      <path d="M20 78h120" stroke="#3a3e46" strokeWidth="4" />
    </svg>
  );
}
