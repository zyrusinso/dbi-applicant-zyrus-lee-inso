import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { buildUrl, useApi } from "../useApi.js";
import Status from "./Status.jsx";

const millions = (v) => `₱${(v / 1e6).toFixed(0)}M`;
const peso = new Intl.NumberFormat("en-PH", { style: "currency", currency: "PHP" });

/**
 * Monthly gross sales. With a tenant selected it charts that unit's history
 * (/api/tenants/{code}); otherwise the total for the current filters
 * (/api/sales/monthly). Both return a list of {month, gross_sales}.
 */
export default function SalesChart({ filters, tenantCode, onClear }) {
  const url = tenantCode
    ? `/api/tenants/${encodeURIComponent(tenantCode)}`
    : buildUrl("/api/sales/monthly", filters);
  const { data, loading, error } = useApi(url);

  const points = data ? (tenantCode ? data.history : data.points) : [];
  const title = tenantCode
    ? `Monthly sales — ${tenantCode}${data?.tenant_name ? ` ${data.tenant_name}` : ""}`
    : `Monthly sales — ${[filters.mall, filters.category].filter(Boolean).join(", ") || "all units"}`;

  return (
    <section>
      <h2>
        {title}{" "}
        {tenantCode && (
          <button onClick={onClear} style={{ fontSize: 12 }}>
            show filter total
          </button>
        )}
      </h2>
      <Status loading={loading} error={error} empty={data && points.length === 0}>
        {data && (
          <div style={{ width: "100%", height: 300, opacity: loading ? 0.5 : 1 }}>
            <ResponsiveContainer>
              <LineChart data={points} margin={{ left: 20, right: 20 }}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="month" />
                <YAxis tickFormatter={tenantCode ? (v) => `₱${(v / 1e6).toFixed(1)}M` : millions} />
                <Tooltip formatter={(v) => peso.format(v)} />
                <Line type="monotone" dataKey="gross_sales" name="Gross sales" stroke="#1a73e8" dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </Status>
    </section>
  );
}
