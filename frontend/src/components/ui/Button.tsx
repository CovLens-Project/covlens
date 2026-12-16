import type { ButtonHTMLAttributes } from "react";
import styles from "./Button.module.css";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  kind?: "primary" | "secondary";
  size?: "md" | "sm";
};

export function Button({ kind = "secondary", size = "md", type = "button", className, ...rest }: ButtonProps) {
  const cls = [styles.button, styles[kind], styles[size], className].filter(Boolean).join(" ");
  return <button type={type} className={cls} {...rest} />;
}
