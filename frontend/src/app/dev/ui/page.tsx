"use client";

import { LABELS_KO, type DocumentRole, type Flag, type Verdict } from "@covlens/contracts";
import { useState } from "react";
import { Badge, Button, Dialog, Table, type Column } from "../../../components/ui";

// Dev-only overview of the shared components (G-01), not a product screen.
// Lives at /dev/ui (an underscore folder would be excluded from routing).
const VERDICTS = Object.keys(LABELS_KO.verdict) as Verdict[];
const FLAGS = Object.keys(LABELS_KO.flag) as Flag[];

type Row = { role: DocumentRole; verdict: Verdict; flags: Flag[] };
const ROWS: Row[] = [
  { role: "contract", verdict: "normal", flags: [] },
  { role: "model", verdict: "caution", flags: ["provisional"] },
  { role: "actuals", verdict: "suspected_breach", flags: ["mock", "human_check"] },
];
const COLUMNS: Column<Row>[] = [
  { key: "role", header: "role", render: (r) => LABELS_KO.document_role[r.role] },
  { key: "verdict", header: "verdict", render: (r) => <Badge verdict={r.verdict} /> },
  { key: "flags", header: "flags", render: (r) => r.flags.map((f) => <Badge key={f} flag={f} />) },
];

export default function UiOverview() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <h1>UI components</h1>
      <h2>Badge</h2>
      <p data-testid="verdicts">
        {VERDICTS.map((v) => (
          <Badge key={v} verdict={v} />
        ))}
      </p>
      <p data-testid="flags">
        {FLAGS.map((f) => (
          <Badge key={f} flag={f} />
        ))}
      </p>
      <h2>Button</h2>
      <p>
        <Button kind="primary">{LABELS_KO.decision_action.approve}</Button>{" "}
        <Button>{LABELS_KO.decision_action.revise}</Button>{" "}
        <Button disabled>{LABELS_KO.decision_action.reject}</Button>{" "}
        <Button kind="primary" size="sm">
          {LABELS_KO.decision_action.approve}
        </Button>
      </p>
      <h2>Table</h2>
      <Table columns={COLUMNS} rows={ROWS} rowKey={(r) => r.role} emptyText="-" />
      <h2>Dialog</h2>
      <Button onClick={() => setOpen(true)}>{LABELS_KO.decision_action.reject_run}</Button>
      <Dialog
        open={open}
        title={LABELS_KO.decision_action.reject_run}
        confirmLabel={LABELS_KO.decision_action.approve}
        cancelLabel={LABELS_KO.decision_action.reject}
        onConfirm={() => setOpen(false)}
        onCancel={() => setOpen(false)}
      >
        <Badge flag="mock" />
      </Dialog>
    </>
  );
}
