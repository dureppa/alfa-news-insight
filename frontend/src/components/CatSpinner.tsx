import cat from "../assets/alfa-cat.png";

export function CatSpinner({ label }: { label: string }) {
  return (
    <div className="cat-spinner" role="status" aria-busy="true">
      <img className="cat-spinner-mark" src={cat} alt="" />
      <p className="visually-hidden">{label}</p>
    </div>
  );
}
