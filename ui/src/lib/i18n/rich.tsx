import { Fragment, type ReactNode } from "react";

/** A translated sentence with React nodes (code, links, bold) in its `{placeholder}`s; an unknown one stays as written. */
export function rich(text: string, nodes: Readonly<Record<string, ReactNode>>): ReactNode[] {
  return text.split(/\{(\w+)\}/).map((part, index) => (index % 2 ? <Fragment key={index}>{nodes[part] ?? `{${part}}`}</Fragment> : part));
}
