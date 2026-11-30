import { CATEGORIES, MALLS } from "../useApi.js";

function Select({ label, value, options, onChange }) {
  return (
    <label style={{ marginRight: 16 }}>
      {label}{" "}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">All</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    </label>
  );
}

export default function Filters({ filters, onChange }) {
  return (
    <div style={{ margin: "16px 0" }}>
      <Select
        label="Mall"
        value={filters.mall}
        options={MALLS}
        onChange={(mall) => onChange({ ...filters, mall })}
      />
      <Select
        label="Category"
        value={filters.category}
        options={CATEGORIES}
        onChange={(category) => onChange({ ...filters, category })}
      />
    </div>
  );
}
