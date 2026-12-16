"use client";

import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Button } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { ApiError, api } from "../../../lib/api";
import { setSession } from "../../../lib/auth";
import styles from "./login.module.css";

const t = (key: string) => labelFor("auth", key);

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  const login = useMutation({
    mutationFn: () => api.post("/v1/auth/login", { body: { email, password } }),
    onSuccess: (data) => {
      setSession({ token: data.token, user: data.user });
      router.push("/");
    },
  });

  const canSubmit = email.trim() !== "" && password !== "" && !login.isPending;
  const error = login.error;
  const errorText = error === null ? null : error instanceof ApiError && error.status === 401 ? t("error_invalid") : t("error_generic");

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (canSubmit) login.mutate();
  }

  return (
    <div className={styles.page}>
      <section className={styles.intro}>
        <div>
          <p className={styles.brand}>{labelFor("shell", "brand")}</p>
          <p className={styles.brandSub}>{t("brand_sub")}</p>
        </div>
        <div className={styles.hero}>
          <h2>
            {t("hero_title_1")}
            <br />
            {t("hero_title_2")}
          </h2>
          <p>{t("hero_sub")}</p>
        </div>
        <p className={styles.footer}>{t("hero_footer")}</p>
      </section>
      <main id="main" className={styles.formSide}>
        <form className={styles.card} onSubmit={onSubmit} noValidate>
          <h1>{t("login_title")}</h1>
          <p className={styles.hint}>{t("login_hint")}</p>
          <label className={styles.field}>
            {t("email")}
            <input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>
          <label className={styles.field}>
            {t("password")}
            <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          </label>
          {errorText !== null ? (
            <p role="alert" className={styles.error}>
              {errorText}
            </p>
          ) : null}
          <Button kind="primary" type="submit" className={styles.submit} disabled={!canSubmit}>
            {login.isPending ? t("submitting") : t("submit")}
          </Button>
        </form>
      </main>
    </div>
  );
}
