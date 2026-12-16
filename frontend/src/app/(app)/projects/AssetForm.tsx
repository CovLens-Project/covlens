"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import type { components } from "@covlens/contracts";
import { Button, Dialog, Icon } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { ApiError, api } from "../../../lib/api";
import styles from "./AssetForm.module.css";

type ProjectDetail = components["schemas"]["ProjectDetail"];
type AssetType = components["schemas"]["AssetType"];
type Strategy = components["schemas"]["Strategy"];
type Country = components["schemas"]["Country"];
type CheckCycle = components["schemas"]["CheckCycle"];

const t = (key: string) => labelFor("asset_form", key);
const ASSET_TYPES: readonly AssetType[] = ["subsea_interconnector", "solar"];
const STRATEGIES: readonly Strategy[] = ["grid_infra", "renewables"];
const COUNTRIES: readonly Country[] = ["GB", "MX"];
const CYCLES: readonly CheckCycle[] = ["quarterly", "semiannual", "annual"];
const UNITS = ["MW", "GW"] as const;

type Form = {
  name: string;
  code: string;
  strategy: Strategy | "";
  country: Country | "";
  asset_type: AssetType | "";
  capacity: string;
  unit: string;
  timezone: string;
  language: string;
  description: string;
  owner: string;
  reviewer: string;
  check_cycle: CheckCycle;
  auto_publish: boolean;
};

function initial(p: ProjectDetail | undefined): Form {
  return {
    name: p?.name ?? "",
    code: p?.code ?? "",
    strategy: p?.profile?.strategy ?? "",
    country: p?.profile?.country ?? "",
    asset_type: p?.profile?.asset_type ?? "",
    capacity: p?.profile ? String(p.profile.capacity.value) : "",
    unit: p?.profile?.capacity.unit ?? "MW",
    timezone: p?.timezone ?? "",
    language: p?.language ?? "",
    description: p?.description ?? "",
    owner: p?.owner ?? "",
    reviewer: p?.reviewer ?? "",
    check_cycle: p?.check_cycle ?? "quarterly",
    auto_publish: p?.auto_publish ?? false,
  };
}

function Field({ label, required, full, children }: { label: string; required?: boolean; full?: boolean; children: ReactNode }) {
  return (
    <label className={`${styles.field} ${full ? styles.full : ""}`}>
      <span>
        {label}
        {required ? <em>{t("required")}</em> : null}
      </span>
      {children}
    </label>
  );
}

function Choice<T extends string>({ label, value, options, text, onPick }: { label: string; value: T; options: readonly T[]; text: (v: T) => string; onPick: (v: T) => void }) {
  return (
    <div className={`${styles.field} ${styles.full}`}>
      <span>{label}</span>
      <div className={styles.choice} role="group" aria-label={label}>
        {options.map((o) => (
          <button key={o} type="button" className={o === value ? styles.on : undefined} aria-pressed={o === value} onClick={() => onPick(o)}>
            {text(o)}
          </button>
        ))}
      </div>
    </div>
  );
}

// Wireframe v3 assetForm(): one dialog for "신규 투자 자산 등록" and "자산 설정".
export function AssetForm({ project, onClose }: { project?: ProjectDetail; onClose: () => void }) {
  const edit = project !== undefined;
  const router = useRouter();
  const qc = useQueryClient();
  const [f, setF] = useState<Form>(() => initial(project));
  const set = <K extends keyof Form>(k: K) => (v: Form[K]) => setF((x) => ({ ...x, [k]: v }));

  const complete =
    f.name.trim() !== "" && f.code.trim() !== "" && f.country !== "" && f.asset_type !== "" && f.strategy !== "" && Number(f.capacity) > 0 && f.timezone.trim() !== "" && f.language.trim() !== "" && f.owner.trim() !== "";

  const save = useMutation({
    mutationFn: async (extra: { archived?: boolean } = {}) => {
      const profile =
        f.country !== "" && f.asset_type !== "" && f.strategy !== "" ? { asset_type: f.asset_type, strategy: f.strategy, country: f.country, capacity: { value: Number(f.capacity), unit: f.unit } } : undefined;
      const common = {
        language: f.language.trim(),
        timezone: f.timezone.trim(),
        description: f.description.trim() === "" ? null : f.description.trim(),
        owner: f.owner.trim(),
        reviewer: f.reviewer.trim() === "" ? null : f.reviewer.trim(),
        check_cycle: f.check_cycle,
        auto_publish: f.auto_publish,
      };
      if (edit) return api.patch("/v1/projects/{pid}", { params: { pid: project.id }, body: { ...common, name: f.name.trim(), profile, ...extra } });
      if (!profile) throw new Error(t("required"));
      return api.post("/v1/projects", { body: { ...common, name: f.name.trim(), code: f.code.trim(), profile } });
    },
    onSuccess: async (p) => {
      await qc.invalidateQueries({ queryKey: ["projects"] });
      await qc.invalidateQueries({ queryKey: ["project", p.id] });
      onClose();
      if (!edit) router.push(`/projects/${p.id}/documents`);
    },
  });

  return (
    <Dialog
      open
      size="wide"
      title={edit ? t("title_edit") : t("title_new")}
      cancelLabel={t("close")}
      onCancel={onClose}
      confirmLabel={save.isPending ? t("saving") : edit ? t("save_edit") : t("save_new")}
      onConfirm={() => save.mutate({})}
      confirmDisabled={!complete || save.isPending}
    >
      <div className={styles.hero}>
        <Icon name="layers" size={22} />
        <div>
          <b>{edit ? t("hero_edit") : t("hero_new")}</b>
          <small>{edit ? t("hero_edit_sub") : t("hero_new_sub")}</small>
        </div>
      </div>
      <div className={styles.grid}>
        <Field label={t("name")} required full>
          <input value={f.name} placeholder={t("ph_name")} onChange={(e) => set("name")(e.target.value)} />
        </Field>
        <Field label={t("code")} required>
          <input value={f.code} placeholder={t("ph_code")} readOnly={edit} onChange={(e) => set("code")(e.target.value)} />
        </Field>
        <Field label={t("strategy")} required>
          <select value={f.strategy} onChange={(e) => set("strategy")(e.target.value as Strategy)}>
            <option value="">{t("pick")}</option>
            {STRATEGIES.map((s) => (
              <option key={s} value={s}>
                {labelFor("strategy", s)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("country")} required>
          <select value={f.country} onChange={(e) => set("country")(e.target.value as Country)}>
            <option value="">{t("pick")}</option>
            {COUNTRIES.map((c) => (
              <option key={c} value={c}>
                {labelFor("country", c)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("asset_type")} required>
          <select value={f.asset_type} onChange={(e) => set("asset_type")(e.target.value as AssetType)}>
            <option value="">{t("pick")}</option>
            {ASSET_TYPES.map((a) => (
              <option key={a} value={a}>
                {labelFor("asset_type", a)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("capacity")} required>
          <span className={styles.pair}>
            <input inputMode="decimal" value={f.capacity} placeholder={t("ph_capacity")} onChange={(e) => set("capacity")(e.target.value)} />
            <select aria-label={t("capacity_unit")} value={f.unit} onChange={(e) => set("unit")(e.target.value)}>
              {UNITS.map((u) => (
                <option key={u}>{u}</option>
              ))}
            </select>
          </span>
        </Field>
        <Field label={t("timezone")} required>
          <input value={f.timezone} placeholder={t("ph_timezone")} onChange={(e) => set("timezone")(e.target.value)} />
        </Field>
        <Field label={t("language")} required>
          <input value={f.language} placeholder={t("ph_language")} onChange={(e) => set("language")(e.target.value)} />
        </Field>
        <Field label={t("description")} full>
          <input value={f.description} placeholder={t("ph_description")} onChange={(e) => set("description")(e.target.value)} />
        </Field>
      </div>
      <h3 className={styles.sub}>{t("check_settings")}</h3>
      <div className={styles.grid}>
        <Field label={t("owner")} required>
          <input value={f.owner} placeholder={t("ph_owner")} onChange={(e) => set("owner")(e.target.value)} />
        </Field>
        <Field label={t("reviewer")}>
          <input value={f.reviewer} placeholder={t("ph_reviewer")} onChange={(e) => set("reviewer")(e.target.value)} />
        </Field>
        <Choice label={t("check_cycle")} value={f.check_cycle} options={CYCLES} text={(c) => labelFor("check_cycle", c)} onPick={set("check_cycle")} />
        <Choice
          label={t("auto_publish")}
          value={f.auto_publish ? "on" : "off"}
          options={["on", "off"] as const}
          text={(v) => (v === "on" ? t("auto_on") : t("auto_off"))}
          onPick={(v) => set("auto_publish")(v === "on")}
        />
      </div>
      {edit ? (
        <div className={styles.foot}>
          <small>{t("audit_note")}</small>
          <Button onClick={() => save.mutate({ archived: !project.archived })}>{project.archived ? t("unarchive") : t("archive")}</Button>
        </div>
      ) : null}
      {save.isError ? (
        <p role="alert" className={styles.error}>
          {save.error instanceof ApiError ? save.error.message : String(save.error.message)}
        </p>
      ) : null}
    </Dialog>
  );
}
