export function SkeletonStack({ label, heights }: { label: string; heights: readonly string[] }) {
  return (
    <div className="skeleton-stack" role="status" aria-busy="true">
      <p className="visually-hidden">{label}</p>
      {heights.map((minHeight, index) => (
        <div className="skeleton-card" key={`${minHeight}-${index}`} style={{ minHeight }} />
      ))}
    </div>
  );
}
