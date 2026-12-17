import { LABELS_KO, type Flag, type Verdict, type components } from "@covlens/contracts";
import { Badge, FlagBadges } from "../../../components/ui";
import { fill, joinMeta, periodText } from "../../../lib/format";
import { rowTitle } from "../../../lib/rowTitle";
import { watchlistReason } from "../../../lib/watchlist";
import { MarketItems } from "../runs/MarketItems";
import styles from "./reports.module.css";

type ReportSection = components["schemas"]["ReportSection"];
type Publication = components["schemas"]["Publication"];

const t = (key: string) => (LABELS_KO.report_list as Record<string, string>)[key] ?? key;
const p = (key: keyof typeof LABELS_KO.publication) => LABELS_KO.publication[key];
const isVerdict = (v: unknown): v is Verdict => typeof v === "string" && v in LABELS_KO.verdict;
const isFlag = (v: unknown): v is Flag => typeof v === "string" && v in LABELS_KO.flag;
const REASONS = LABELS_KO.reason_code as Record<string, string>;

export function ReportSections({ sections }: { sections: readonly ReportSection[] }) {
  return (
    <>
      {sections.map((s) => (
        <li key={s.key} data-section={s.key}>
          <h4>{rowTitle(s.key, s.title)}</h4>
          <ul>
            {s.sentences.map((x, i) => (
              <li key={i}>{x.text}</li>
            ))}
          </ul>
        </li>
      ))}
    </>
  );
}

export function ReportDoc({ name, period, date, sections, children }: { name: string; period: string; date: string | null | undefined; sections: readonly ReportSection[]; children?: React.ReactNode }) {
  return (
    <div className={styles.doc}>
      <h3>{name}</h3>
      <p className={styles.rmeta}>{joinMeta([period, date ? fill(t("reference_date"), { date }) : null])}</p>
      <ol>
        {children}
        <ReportSections sections={sections} />
      </ol>
    </div>
  );
}

type VerdictRow = { item_key: string; title: string; verdict: Verdict; reasons: string[]; flags: Flag[] };

// `verdict_table` rows are FindingRow-shaped JSON (the contract leaves them open); keep only well-formed ones.
function verdictRows(raw: readonly Record<string, unknown>[]): VerdictRow[] {
  return raw.flatMap((r) => {
    if (typeof r.item_key !== "string" || typeof r.title !== "string" || !isVerdict(r.verdict)) return [];
    const reasons = Array.isArray(r.reason_codes) ? r.reason_codes.filter((c): c is string => typeof c === "string") : [];
    const flags = Array.isArray(r.flags) ? [...new Set(r.flags.filter(isFlag))] : [];
    return [{ item_key: r.item_key, title: r.title, verdict: r.verdict, reasons, flags }];
  });
}

// Screen 47: the whole issued package. Used by the list's expanded view and the stand-alone page.
export function PublicationDoc({ pub }: { pub: Publication }) {
  const name = pub.project?.name ?? "";
  const rows = verdictRows(pub.verdict_table);
  return (
    <ReportDoc name={name} period={periodText(pub) ?? ""} date={pub.reference_date} sections={pub.cause_report}>
      <li data-part="verdict_table">
        <h4>{p("verdict_table")}</h4>
        {rows.length === 0 ? (
          <p className={styles.muted}>{p("none")}</p>
        ) : (
          <table className={styles.vtable}>
            <thead>
              <tr>
                <th>{p("col_item")}</th>
                <th>{p("col_verdict")}</th>
                <th>{p("col_reason")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.item_key}>
                  <td>{rowTitle(r.item_key, r.title)}</td>
                  <td>
                    <Badge verdict={r.verdict} inTable />
                    <FlagBadges flags={r.flags} />
                  </td>
                  <td>{r.reasons.map((c) => REASONS[c] ?? c).join(" · ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </li>
    </ReportDoc>
  );
}

// Parts that follow the cause report (watchlist, questionnaire, reviewer comment) sit in their own doc blocks.
export function PublicationExtras({ pub }: { pub: Publication }) {
  return (
    <div className={styles.doc} data-part="extras">
      <ol>
        <li data-part="watchlist">
          <h4>{p("watchlist")}</h4>
          {pub.watchlist.length === 0 ? (
            <p className={styles.muted}>{p("none")}</p>
          ) : (
            <ul>
              {pub.watchlist.map((w) => (
                <li key={w.finding_id}>
                  {w.title ? <strong>{w.item_key ? rowTitle(w.item_key, w.title) : w.title} </strong> : null}
                  {w.verdict ? <Badge verdict={w.verdict} /> : null} {watchlistReason(w.reason)}
                  {w.recheck_date ? <span className={styles.muted}> · {fill(p("watch_recheck"), { date: w.recheck_date })}</span> : null}
                </li>
              ))}
            </ul>
          )}
        </li>
        {pub.market && pub.market.length > 0 ? (
          <li data-part="market">
            <h4>{p("market_title")}</h4>
            <p className={styles.muted}>{p("market_note")}</p>
            <MarketItems items={pub.market} keyOf={(i) => `${i.provider}:${i.indicator}:${i.period_start}`} mutedClass={styles.muted} />
          </li>
        ) : null}
        <li data-part="questionnaire">
          <h4>{p("questionnaire")}</h4>
          {pub.questionnaire.length === 0 ? (
            <p className={styles.muted}>{p("none")}</p>
          ) : (
            <ul>
              {pub.questionnaire.map((q, i) => (
                <li key={i}>{q}</li>
              ))}
            </ul>
          )}
        </li>
        <li data-part="review_comment">
          <h4>{p("review_comment")}</h4>
          {pub.review_comment ? <p className={styles.comment}>{pub.review_comment}</p> : <p className={styles.muted}>{p("none")}</p>}
        </li>
      </ol>
    </div>
  );
}
