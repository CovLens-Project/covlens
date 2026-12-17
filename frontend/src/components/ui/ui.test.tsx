import { LABELS_KO, type Flag, type Verdict } from "@covlens/contracts";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Badge, Button, Dialog, FlagBadges, Stepper, Table, Tabs } from "./index";
import { isActive } from "./AppShell";
import { labelFor } from "./labels";

afterEach(cleanup);

describe("Badge", () => {
  it.each(Object.entries(LABELS_KO.verdict))("verdict %s shows its label", (code, text) => {
    render(<Badge verdict={code as Verdict} />);
    expect(screen.getByText(text)).toBeTruthy();
  });

  const SHOWN_FLAGS = Object.entries(LABELS_KO.flag);

  it.each(SHOWN_FLAGS)("flag %s shows its label", (code, text) => {
    render(<Badge flag={code as Flag} />);
    expect(screen.getByText(text)).toBeTruthy();
  });

  it("throws on an unknown code instead of rendering blank", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<Badge verdict={"bogus" as Verdict} />)).toThrow(/Unknown label code/);
    spy.mockRestore();
  });

  it("FlagBadges renders every flag it is given", () => {
    const all = Object.keys(LABELS_KO.flag) as Flag[];
    const { container } = render(<FlagBadges flags={all} />);
    for (const [, text] of SHOWN_FLAGS) {
      expect(screen.getByText(text)).toBeTruthy();
    }
    expect(container.querySelector('[data-flag="mock"]')).toBeNull();
  });
});

describe("Button", () => {
  it("does not fire onClick when disabled", () => {
    const onClick = vi.fn();
    render(
      <Button disabled onClick={onClick}>
        x
      </Button>,
    );
    fireEvent.click(screen.getByRole("button"));
    expect(onClick).not.toHaveBeenCalled();
  });

  it("defaults to type=button so it never submits a form by accident", () => {
    render(<Button>x</Button>);
    expect(screen.getByRole("button").getAttribute("type")).toBe("button");
  });
});

describe("Table", () => {
  const columns = [{ key: "a", header: "A", render: (r: { a: string }) => r.a }];

  it("renders headers and rows", () => {
    render(<Table columns={columns} rows={[{ a: "one" }]} rowKey={(r) => r.a} emptyText="none" />);
    expect(screen.getByText("A")).toBeTruthy();
    expect(screen.getByText("one")).toBeTruthy();
  });

  it("shows the empty state when there are no rows", () => {
    render(<Table columns={columns} rows={[]} rowKey={(r) => r.a} emptyText="none" />);
    expect(screen.getByText("none")).toBeTruthy();
  });
});

describe("Dialog", () => {
  function setup(open = true) {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <>
        <button>outside</button>
        <Dialog open={open} title="T" confirmLabel="ok" cancelLabel="no" onConfirm={onConfirm} onCancel={onCancel}>
          body
        </Dialog>
      </>,
    );
    return { onConfirm, onCancel };
  }

  it("renders nothing when closed", () => {
    setup(false);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("is labelled by its title and modal", () => {
    setup();
    const d = screen.getByRole("dialog");
    expect(d.getAttribute("aria-modal")).toBe("true");
    expect(screen.getByRole("dialog", { name: "T" })).toBeTruthy();
  });

  it("cancels on Escape", () => {
    const { onCancel } = setup();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it("moves focus inside on open", () => {
    setup();
    expect(screen.getByRole("dialog").contains(document.activeElement)).toBe(true);
  });

  it("traps Tab and Shift+Tab inside", () => {
    setup();
    const cancel = screen.getByText("no");
    const confirm = screen.getByText("ok");
    confirm.focus();
    fireEvent.keyDown(confirm, { key: "Tab" });
    expect(document.activeElement).toBe(cancel);
    fireEvent.keyDown(cancel, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(confirm);
  });

  it("calls onConfirm", () => {
    const { onConfirm } = setup();
    fireEvent.click(screen.getByText("ok"));
    expect(onConfirm).toHaveBeenCalledOnce();
  });
});

describe("isActive", () => {
  it("matches root only exactly and others by prefix", () => {
    expect(isActive("/", "/")).toBe(true);
    expect(isActive("/assets/1", "/")).toBe(false);
    expect(isActive("/assets/1", "/assets")).toBe(true);
    expect(isActive("/assetsx", "/assets")).toBe(false);
  });
});

describe("labelFor shell groups", () => {
  it("reads nav and shell text from labels.ko.json", () => {
    expect(labelFor("nav", "dashboard")).toBe(LABELS_KO.nav.dashboard);
    expect(labelFor("shell", "brand")).toBe(LABELS_KO.shell.brand);
  });

  it("throws on an unknown nav key", () => {
    expect(() => labelFor("nav", "nope")).toThrow(/nav\.nope/);
  });
});

describe("Badge in a table", () => {
  it("shows a dot plus the name for normal and undeterminable, and keeps the tinted pill for the rest", () => {
    render(
      <>
        <Badge verdict="undeterminable" inTable />
        <Badge verdict="normal" inTable />
        <Badge verdict="suspected_breach" inTable />
      </>,
    );
    expect(screen.getByText(LABELS_KO.verdict.undeterminable).className).toMatch(/dot/);
    expect(screen.getByText(LABELS_KO.verdict.normal).className).toMatch(/dot/);
    expect(screen.getByText(LABELS_KO.verdict.suspected_breach).className).not.toMatch(/dot/);
  });
});

describe("Stepper", () => {
  it("links open steps, marks the current one and leaves locked ones unlinked", () => {
    render(
      <Stepper
        label="steps"
        current="b"
        steps={[
          { key: "a", label: "A", icon: "grid", href: "/a", state: "done" },
          { key: "b", label: "B", icon: "file", href: "/b" },
          { key: "c", label: "C", icon: "list", href: "/c", state: "locked" },
        ]}
      />,
    );
    expect(screen.getByRole("link", { name: "A" }).getAttribute("href")).toBe("/a");
    expect(screen.getByRole("link", { name: "B" }).getAttribute("aria-current")).toBe("page");
    expect(screen.queryByRole("link", { name: "C" })).toBeNull();
    expect(screen.getByText("C").getAttribute("aria-disabled")).toBe("true");
  });
});

describe("Tabs", () => {
  it("draws an icon square per tab, marks the current one and keeps locked tabs unlinked", () => {
    render(
      <Tabs
        label="tabs"
        current="b"
        tabs={[
          { key: "a", label: "A", icon: "pulse", href: "/a" },
          { key: "b", label: "B", icon: "file", href: "/b", tail: "1/2" },
          { key: "c", label: "C", icon: "clock", href: "/c", locked: true },
        ]}
      />,
    );
    expect(screen.getByRole("link", { name: /^B/ }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: /^A/ }).querySelector("svg")).not.toBeNull();
    expect(screen.getByText("1/2")).toBeTruthy();
    expect(screen.queryByRole("link", { name: /^C/ })).toBeNull();
  });
});
