import { buildUrl, useApi } from "../useApi.js";
import Status from "./Status.jsx";

const PAGE_SIZE = 15;
const peso = new Intl.NumberFormat("en-PH", { style: "currency", currency: "PHP" });

const cell = { padding: "4px 10px", borderBottom: "1px solid #ddd", textAlign: "left" };
const num = { ...cell, textAlign: "right" };

export default function TenantTable({ filters, page, onPageChange, selected, onSelect }) {
  const { data, loading, error } = useApi(
    buildUrl("/api/tenants", { ...filters, page, page_size: PAGE_SIZE })
  );

  return (
    <section>
      <h2>Lease units {data && <small>({data.total_items})</small>}</h2>
      <Status loading={loading} error={error} empty={data && data.items.length === 0}>
        {data && (
          <div style={{ opacity: loading ? 0.5 : 1 }}>
            <table style={{ borderCollapse: "collapse", width: "100%" }}>
              <thead>
                <tr>
                  <th style={cell}>Code</th>
                  <th style={cell}>Tenant</th>
                  <th style={cell}>Unit</th>
                  <th style={cell}>Mall</th>
                  <th style={cell}>Category</th>
                  <th style={num}>Area (sqm)</th>
                  <th style={num}>Months</th>
                  <th style={num}>Total sales</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((t) => (
                  <tr
                    key={t.tenant_code}
                    onClick={() => onSelect(t.tenant_code === selected ? null : t.tenant_code)}
                    style={{
                      cursor: "pointer",
                      background: t.tenant_code === selected ? "#e8f0fe" : undefined,
                    }}
                    title="Click to chart this unit"
                  >
                    <td style={cell}>{t.tenant_code}</td>
                    <td style={cell}>{t.tenant_name}</td>
                    <td style={cell}>{t.unit_no}</td>
                    <td style={cell}>{t.mall}</td>
                    <td style={cell}>{t.category}</td>
                    <td style={num}>{t.floor_area_sqm ?? "—"}</td>
                    <td style={num}>{t.months_reported}</td>
                    <td style={num}>{peso.format(t.total_sales)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div style={{ marginTop: 8 }}>
              <button disabled={page <= 1 || loading} onClick={() => onPageChange(page - 1)}>
                ‹ Prev
              </button>{" "}
              Page {data.page} of {data.total_pages}{" "}
              <button
                disabled={page >= data.total_pages || loading}
                onClick={() => onPageChange(page + 1)}
              >
                Next ›
              </button>
            </div>
          </div>
        )}
      </Status>
    </section>
  );
}
