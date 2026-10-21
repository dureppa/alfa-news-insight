import { Link } from "react-router-dom";
import { copy } from "../copy";

const tiles = [copy.bankAccounts, copy.bankPayments, copy.bankDocuments];

export function BankHomePage() {
  return (
    <div className="bank-home">
      <header className="bank-bar">
        <p className="brand">
          <span>{copy.bankMark}</span>
        </p>
      </header>
      <main className="bank-shell">
        <header className="page-head rise">
          <p className="eyebrow">{copy.bankMark}</p>
          <h1>{copy.bankTitle}</h1>
          <p className="lede">{copy.bankLede}</p>
        </header>
        <ul className="bank-tiles">
          {tiles.map((label) => (
            <li className="bank-tile" key={label}>
              {label}
            </li>
          ))}
        </ul>
        <Link className="entry" to="/welcome">
          {copy.bankEntry}
        </Link>
      </main>
    </div>
  );
}
