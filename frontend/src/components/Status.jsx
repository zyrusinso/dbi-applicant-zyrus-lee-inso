// Shared loading / error / empty rendering, so every panel behaves the same.
export default function Status({ loading, error, empty, children }) {
  if (error) return <p role="alert" style={{ color: "#b00020" }}>Error: {error}</p>;
  if (loading && !children) return <p>Loading…</p>;
  if (empty) return <p>No data for these filters.</p>;
  return children;
}
