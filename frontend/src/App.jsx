/* PART 3 - Front end.
 *
 * One page: mall/category filters, a paginated table of lease units, and a
 * monthly sales chart. The filters drive both the table and the chart;
 * clicking a row charts that one unit instead.
 *
 * State lives here and flows down; each panel fetches its own data through
 * useApi, which handles loading, errors and cancelling stale requests.
 */
import { useState } from "react";
import Filters from "./components/Filters.jsx";
import SalesChart from "./components/SalesChart.jsx";
import TenantTable from "./components/TenantTable.jsx";

export default function App() {
  const [filters, setFilters] = useState({ mall: "", category: "" });
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState(null);

  function changeFilters(next) {
    setFilters(next);
    setPage(1); // page 3 of "all malls" may not exist for one mall
    setSelected(null);
  }

  return (
    <main style={{ fontFamily: "system-ui", padding: 24, maxWidth: 1100, margin: "0 auto" }}>
      <h1>Tenant sales</h1>
      <Filters filters={filters} onChange={changeFilters} />
      <SalesChart filters={filters} tenantCode={selected} onClear={() => setSelected(null)} />
      <TenantTable
        filters={filters}
        page={page}
        onPageChange={setPage}
        selected={selected}
        onSelect={setSelected}
      />
    </main>
  );
}
