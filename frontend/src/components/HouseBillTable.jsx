import { formatPln } from "../utils/schedule";
import { formatKwh } from "../utils/format";
import { CARD_FLUSH, TABLE_BODY, TABLE_HEAD, TD, TD_NUMBER, TH, TH_NUMBER, WIDE_TABLE } from "./uiStyles";

function BillRow({ label, detail = null, before, after, strong = false }) {
  const cell = strong ? `${TD_NUMBER} font-semibold text-gray-900` : TD_NUMBER;
  const change = after - before;
  return (
    <tr className={strong ? "bg-gray-50" : undefined}>
      <td className={TD}>
        <span className={strong ? "font-semibold text-gray-900" : undefined}>{label}</span>
        {detail && <span className="block text-xs text-gray-500">{detail}</span>}
      </td>
      <td className={cell}>{formatPln(before)}</td>
      <td className={cell}>{formatPln(after)}</td>
      <td className={`${cell} ${change < -0.005 ? "text-emerald-700" : ""}`}>
        {Math.abs(change) < 0.005 ? "–" : `${change > 0 ? "+" : ""}${formatPln(change)}`}
      </td>
    </tr>
  );
}

// Rachunek całego domu w planie (ZP-154) albo w sumie planów idealnych okresu (ZP-155).
export default function HouseBillTable({ house, exportKwh = null, restNote = null, footnote = null, monthlyFees = null }) {
  const withPv = Boolean(house.export_before || house.export_after || exportKwh?.before || exportKwh?.after);
  return (
    <section className={`${CARD_FLUSH} overflow-x-auto`} aria-label="Rachunek całego domu">
      <table className={WIDE_TABLE}>
        <thead className={TABLE_HEAD}>
          <tr>
            <th scope="col" className={TH}>Rachunek całego domu</th>
            <th scope="col" className={TH_NUMBER}>Bez planu</th>
            <th scope="col" className={TH_NUMBER}>Według planu</th>
            <th scope="col" className={TH_NUMBER}>Różnica</th>
          </tr>
        </thead>
        <tbody className={TABLE_BODY}>
          <BillRow
            label="Urządzenia z planu (przesuwalne)"
            detail={`${formatKwh(house.plan_kwh)}, zapłata za prąd z sieci`}
            before={house.plan_grid_before}
            after={house.plan_grid_after}
          />
          <BillRow
            label="Pozostałe urządzenia (stałe)"
            detail={`${formatKwh(house.rest_kwh)}, zapłata za prąd z sieci${withPv ? "; panele pokrywają je najpierw" : ""}${restNote ? `; ${restNote}` : ""}`}
            before={house.rest_grid}
            after={house.rest_grid}
          />
          <BillRow
            label={withPv ? "Prąd z sieci razem" : "Do zapłaty razem"}
            before={house.grid_before}
            after={house.grid_after}
            strong
          />
          {withPv && (
            <>
              <BillRow
                label="Oddanie nadwyżki z paneli do depozytu"
                detail={exportKwh ? `${formatKwh(exportKwh.before)} bez planu, ${formatKwh(exportKwh.after)} według planu` : null}
                before={-house.export_before}
                after={-house.export_after}
              />
              <BillRow label="Do zapłaty po odjęciu depozytu" before={house.cost_before} after={house.cost_after} strong />
            </>
          )}
          {monthlyFees != null && (
            <>
              <BillRow label="Opłaty miesięczne" detail="z porównania taryf, takie same bez planu i z planem" before={monthlyFees} after={monthlyFees} />
              <BillRow
                label="Do zapłaty z opłatami miesięcznymi"
                before={house.cost_before + monthlyFees}
                after={house.cost_after + monthlyFees}
                strong
              />
            </>
          )}
        </tbody>
      </table>
      {footnote && <p className="px-4 py-3 text-xs text-gray-500">{footnote}</p>}
    </section>
  );
}
