export function MetricCard({
  label,
  value,
  hint
}: {
  label: string;
  value: string;
  hint: string;
}) {
  return (
    <article className="metric-card">
      <p>{label}</p>
      <h3>{value}</h3>
      <small>{hint}</small>
    </article>
  );
}
