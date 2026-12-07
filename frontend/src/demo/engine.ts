/**
 * In-browser execution engine for the static demo.
 *
 * This is a deliberately small mirror of the Python engine covering the same
 * operator names and a subset of the expression language. It exists so
 * gridloom-demo.pages.dev can run specs without a backend; the Python engine
 * remains the reference implementation.
 */

export type Cell = string | number | boolean | null;
export type Row = Record<string, Cell>;

export interface Table {
  columns: string[];
  rows: Row[];
}

export interface ColumnInfo {
  name: string;
  dtype: string;
}

export interface StepSummary {
  index: number;
  op: string;
  rows_out: number;
  ms: number;
}

export interface RunResult {
  table: Table;
  rows: Row[];
  columns: ColumnInfo[];
  rowCount: number;
  inputRows: number;
  elapsedMs: number;
  steps: StepSummary[];
  warnings: string[];
}

export class SpecError extends Error {
  step?: number;
  code = "spec_error";

  constructor(message: string, step?: number) {
    super(step === undefined ? message : `step ${step + 1}: ${message}`);
    this.step = step;
  }
}

const AGGREGATES = [
  "sum",
  "avg",
  "min",
  "max",
  "median",
  "std",
  "count",
  "count_distinct",
  "first",
  "last",
] as const;

type Aggregate = (typeof AGGREGATES)[number];

/* ------------------------------------------------------------------ */
/* values                                                              */
/* ------------------------------------------------------------------ */

const num = (value: Cell): number | null => {
  if (value === null) return null;
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "boolean") return value ? 1 : 0;
  const raw = value.trim();
  if (raw === "") return null;
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : null;
};

const text = (value: Cell): string | null => {
  if (value === null) return null;
  if (typeof value === "boolean") return value ? "true" : "false";
  return String(value);
};

const truthy = (value: Cell): boolean =>
  value !== null && value !== false && value !== 0 && value !== "";

const isNull = (value: Cell): boolean => value === null || value === "";

const round4 = (value: number): number => Math.round(value * 1e6) / 1e6;

const toDate = (value: Cell): Date | null => {
  if (value === null) return null;
  if (typeof value !== "string") return null;
  const raw = value.trim().slice(0, 10).replaceAll("/", "-");
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw);
  if (!match) return null;
  const parsed = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  return Number.isNaN(parsed.getTime()) ? null : parsed;
};

/* ------------------------------------------------------------------ */
/* expression language                                                 */
/* ------------------------------------------------------------------ */

interface Token {
  kind: "num" | "str" | "id" | "punc";
  value: string;
}

const PUNCT = ["<=", ">=", "==", "!=", "&&", "||", "+", "-", "*", "/", "%", "<", ">", "!", "(", ")", "[", "]", ",", "?", ":"];

function tokenize(source: string): Token[] {
  const tokens: Token[] = [];
  let i = 0;
  while (i < source.length) {
    const char = source[i];
    if (/\s/.test(char)) {
      i += 1;
      continue;
    }
    if (char === "'" || char === '"') {
      const quote = char;
      let value = "";
      i += 1;
      while (i < source.length && source[i] !== quote) {
        if (source[i] === "\\" && i + 1 < source.length) {
          value += source[i + 1];
          i += 2;
          continue;
        }
        value += source[i];
        i += 1;
      }
      if (i >= source.length) throw new Error("unterminated string literal");
      i += 1;
      tokens.push({ kind: "str", value });
      continue;
    }
    if (/[0-9]/.test(char)) {
      let value = "";
      while (i < source.length && /[0-9._]/.test(source[i])) {
        if (source[i] !== "_") value += source[i];
        i += 1;
      }
      tokens.push({ kind: "num", value });
      continue;
    }
    if (/[A-Za-z_]/.test(char)) {
      let value = "";
      while (i < source.length && /[A-Za-z0-9_]/.test(source[i])) {
        value += source[i];
        i += 1;
      }
      tokens.push({ kind: "id", value });
      continue;
    }
    const punct = PUNCT.find((candidate) => source.startsWith(candidate, i));
    if (!punct) throw new Error(`unexpected character ${JSON.stringify(char)}`);
    tokens.push({ kind: "punc", value: punct });
    i += punct.length;
    continue;
  }
  return tokens;
}

const FUNCTIONS: Record<string, (...args: Cell[]) => Cell> = {
  abs: (value) => {
    const n = num(value);
    return n === null ? null : Math.abs(n);
  },
  coalesce: (...args) => {
    for (const arg of args) if (!isNull(arg)) return arg;
    return null;
  },
  concat: (...args) => args.map(text).filter((part) => part !== null).join("") || null,
  contains: (value, needle) => {
    const haystack = text(value);
    const part = text(needle);
    return haystack === null || part === null ? null : haystack.includes(part);
  },
  date: (value) => {
    const day = toDate(value);
    return day === null ? null : day.toISOString().slice(0, 10);
  },
  date_diff: (left, right) => {
    const a = toDate(left);
    const b = toDate(right);
    if (!a || !b) return null;
    return Math.round((a.getTime() - b.getTime()) / 86_400_000);
  },
  day: (value) => {
    const day = toDate(value);
    return day === null ? null : day.getUTCDate();
  },
  endswith: (value, suffix) => {
    const haystack = text(value);
    const part = text(suffix);
    return haystack === null || part === null ? null : haystack.endsWith(part);
  },
  float: (value) => num(value),
  iff: (condition, whenTrue, whenFalse) => (truthy(condition) ? whenTrue : whenFalse),
  int: (value) => {
    const n = num(value);
    return n === null ? null : Math.trunc(n);
  },
  is_null: (value) => isNull(value),
  len: (value) => {
    const raw = text(value);
    return raw === null ? null : raw.length;
  },
  lower: (value) => text(value)?.toLowerCase() ?? null,
  max: (...args) => {
    const numbers = args.map(num).filter((n): n is number => n !== null);
    return numbers.length ? Math.max(...numbers) : null;
  },
  min: (...args) => {
    const numbers = args.map(num).filter((n): n is number => n !== null);
    return numbers.length ? Math.min(...numbers) : null;
  },
  month: (value) => {
    const day = toDate(value);
    return day === null ? null : day.getUTCMonth() + 1;
  },
  replace: (value, from, to) => {
    const raw = text(value);
    if (raw === null) return null;
    return raw.split(text(from) ?? "").join(text(to) ?? "");
  },
  round: (value, digits) => {
    const n = num(value);
    if (n === null) return null;
    const places = num(digits ?? 0) ?? 0;
    const factor = 10 ** Math.trunc(places);
    return Math.round(n * factor) / factor;
  },
  startswith: (value, prefix) => {
    const haystack = text(value);
    const part = text(prefix);
    return haystack === null || part === null ? null : haystack.startsWith(part);
  },
  str: (value) => text(value),
  strip: (value) => text(value)?.trim() ?? null,
  substr: (value, start, length) => {
    const raw = text(value);
    if (raw === null) return null;
    const from = num(start) ?? 0;
    const count = num(length);
    return count === null ? raw.slice(from) : raw.slice(from, from + count);
  },
  title: (value) =>
    text(value)?.replace(/\w\S*/g, (word) => word[0].toUpperCase() + word.slice(1).toLowerCase()) ?? null,
  upper: (value) => text(value)?.toUpperCase() ?? null,
  year: (value) => {
    const day = toDate(value);
    return day === null ? null : day.getUTCFullYear();
  },
};

class ExpressionParser {
  private pos = 0;

  constructor(private tokens: Token[], private row: Row) {}

  parse(): Cell {
    const value = this.ternary();
    if (this.pos < this.tokens.length) {
      throw new Error(`unexpected token ${JSON.stringify(this.tokens[this.pos].value)}`);
    }
    return value;
  }

  private peek(offset = 0): Token | undefined {
    return this.tokens[this.pos + offset];
  }

  private take(): Token {
    const token = this.tokens[this.pos];
    if (!token) throw new Error("unexpected end of expression");
    this.pos += 1;
    return token;
  }

  private matchPunc(...values: string[]): string | null {
    const token = this.peek();
    if (token && token.kind === "punc" && values.includes(token.value)) {
      this.pos += 1;
      return token.value;
    }
    return null;
  }

  private matchWord(...words: string[]): string | null {
    const token = this.peek();
    if (token && token.kind === "id" && words.includes(token.value)) {
      this.pos += 1;
      return token.value;
    }
    return null;
  }

  private expect(value: string): void {
    if (!this.matchPunc(value)) throw new Error(`expected ${value}`);
  }

  private ternary(): Cell {
    const condition = this.binary(0);
    if (this.matchPunc("?")) {
      const whenTrue = this.ternary();
      this.expect(":");
      const whenFalse = this.ternary();
      return truthy(condition) ? whenTrue : whenFalse;
    }
    return condition;
  }

  /** Precedence levels: 0 or, 1 and, 2 equality, 3 comparison, 4 additive, 5 multiplicative. */
  private binary(level: number): Cell {
    if (level > 5) return this.unary();
    let left = this.binary(level + 1);
    for (;;) {
      if (level === 0) {
        if (!this.matchPunc("||") && !this.matchWord("or")) break;
        const right = this.binary(1);
        left = truthy(left) ? left : right;
      } else if (level === 1) {
        if (!this.matchPunc("&&") && !this.matchWord("and")) break;
        const right = this.binary(2);
        left = truthy(left) ? right : left;
      } else if (level === 2) {
        const op = this.matchPunc("==", "!=");
        if (!op) break;
        const right = this.binary(3);
        left = op === "==" ? equals(left, right) : !equals(left, right);
      } else if (level === 3) {
        let negate = false;
        let op = this.matchPunc("<", "<=", ">", ">=");
        if (!op) {
          if (this.matchWord("in")) {
            op = "in";
          } else if (this.peek()?.kind === "id" && this.peek()?.value === "not" && this.peek(1)?.value === "in") {
            this.pos += 2;
            op = "in";
            negate = true;
          }
        }
        if (!op) break;
        const right = this.binary(4);
        const outcome = compare(op, left, right);
        left = negate && outcome !== null ? !outcome : outcome;
      } else if (level === 4) {
        const op = this.matchPunc("+", "-");
        if (!op) break;
        const right = this.binary(5);
        left = arithmetic(op, left, right);
      } else {
        const op = this.matchPunc("*", "/", "%");
        if (!op) break;
        const right = this.unary();
        left = arithmetic(op, left, right);
      }
    }
    return left;
  }

  private unary(): Cell {
    if (this.matchPunc("-")) {
      const value = num(this.unary());
      return value === null ? null : -value;
    }
    if (this.matchPunc("+")) return this.unary();
    if (this.matchPunc("!") || this.matchWord("not")) {
      const value = this.unary();
      return isNull(value) ? null : !truthy(value);
    }
    return this.primary();
  }

  private primary(): Cell {
    const token = this.take();
    if (token.kind === "num") return Number(token.value);
    if (token.kind === "str") return token.value;
    if (token.kind === "punc" && token.value === "(") {
      const value = this.ternary();
      this.expect(")");
      return value;
    }
    if (token.kind === "punc" && token.value === "[") {
      const items: Cell[] = [];
      if (!this.matchPunc("]")) {
        do {
          items.push(this.ternary());
        } while (this.matchPunc(","));
        this.expect("]");
      }
      return items as unknown as Cell;
    }
    if (token.kind === "id") {
      const name = token.value;
      if (name === "null" || name === "none") return null;
      if (name === "true") return true;
      if (name === "false") return false;
      if (this.matchPunc("(")) {
        const args: Cell[] = [];
        if (!this.matchPunc(")")) {
          do {
            args.push(this.ternary());
          } while (this.matchPunc(","));
          this.expect(")");
        }
        const fn = FUNCTIONS[name];
        if (!fn) throw new Error(`unknown function ${name}()`);
        return fn(...args);
      }
      if (name in this.row) return this.row[name];
      throw new Error(`unknown name ${name}`);
    }
    throw new Error(`unexpected token ${JSON.stringify(token.value)}`);
  }
}

function equals(left: Cell, right: Cell): boolean {
  if (left === null && right === null) return true;
  if (left === null || right === null) return false;
  if (typeof left === typeof right) return left === right;
  if (typeof left === "number" && typeof right === "string") return num(right) === left;
  if (typeof right === "number" && typeof left === "string") return num(left) === right;
  return false;
}

function compare(op: string, left: Cell, right: Cell): Cell {
  if (op === "in") {
    if (!Array.isArray(right)) throw new Error("'in' expects a list on the right");
    const list = right as unknown as Cell[];
    return list.some((item) => equals(item, left));
  }
  if (left === null || right === null) return null;
  if (typeof left === "number" && typeof right === "number") {
    if (op === "<") return left < right;
    if (op === "<=") return left <= right;
    if (op === ">") return left > right;
    return left >= right;
  }
  if (typeof left === "string" && typeof right === "string") {
    if (op === "<") return left < right;
    if (op === "<=") return left <= right;
    if (op === ">") return left > right;
    return left >= right;
  }
  if (typeof left === "boolean" && typeof right === "boolean") {
    const a = Number(left);
    const b = Number(right);
    if (op === "<") return a < b;
    if (op === "<=") return a <= b;
    if (op === ">") return a > b;
    return a >= b;
  }
  return null;
}

function arithmetic(op: string, left: Cell, right: Cell): Cell {
  const a = num(left);
  const b = num(right);
  if (a === null || b === null) return null;
  if (op === "+") return a + b;
  if (op === "-") return a - b;
  if (op === "*") return a * b;
  if (op === "/") return b === 0 ? null : a / b;
  return b === 0 ? null : a % b;
}

export function evaluateExpression(source: string, row: Row): Cell {
  return new ExpressionParser(tokenize(source), row).parse();
}

/* ------------------------------------------------------------------ */
/* table helpers                                                       */
/* ------------------------------------------------------------------ */

const dtypeOf = (values: Cell[]): string => {
  const seen = new Set<string>();
  for (const value of values) {
    if (isNull(value)) continue;
    if (typeof value === "boolean") seen.add("bool");
    else if (typeof value === "number") seen.add(Number.isInteger(value) ? "int" : "float");
    else if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)) seen.add("date");
    else seen.add("text");
    if (seen.has("text") && seen.size > 1) return "mixed";
  }
  if (seen.size === 0) return "empty";
  if (seen.size === 1) return [...seen][0];
  if (seen.has("int") && seen.has("float")) return "float";
  return "mixed";
};

export const describeColumns = (table: Table): ColumnInfo[] =>
  table.columns.map((name) => ({
    name,
    dtype: dtypeOf(table.rows.map((row) => row[name] ?? null)),
  }));

const rebuild = (columns: string[], rows: Row[]): Table => ({ columns, rows });

const requireColumns = (table: Table, names: string[], where: string): void => {
  const missing = names.filter((name) => !table.columns.includes(name));
  if (missing.length) {
    throw new Error(
      `${where} references unknown column(s) ${missing.join(", ")}; available: ${table.columns.join(", ")}`,
    );
  }
};

const numericValues = (values: Cell[]): number[] =>
  values.map(num).filter((value): value is number => value !== null);

const aggregate = (agg: Aggregate, values: Cell[], rowCount: number): Cell => {
  if (agg === "count") {
    if (values.length === 0) return rowCount;
    return values.filter((value) => !isNull(value)).length;
  }
  if (agg === "count_distinct") return new Set(values.filter((v) => !isNull(v)).map(String)).size;
  const present = values.filter((value) => !isNull(value));
  if (present.length === 0) return null;
  if (agg === "sum" || agg === "avg" || agg === "median" || agg === "std") {
    const numbers = numericValues(present);
    if (!numbers.length) return null;
    if (agg === "sum") return round4(numbers.reduce((total, value) => total + value, 0));
    if (agg === "avg") return numbers.reduce((total, value) => total + value, 0) / numbers.length;
    const ordered = [...numbers].sort((a, b) => a - b);
    const middle = Math.floor(ordered.length / 2);
    if (agg === "median") {
      return ordered.length % 2
        ? ordered[middle]
        : (ordered[middle - 1] + ordered[middle]) / 2;
    }
    if (numbers.length < 2) return 0;
    const mean = numbers.reduce((total, value) => total + value, 0) / numbers.length;
    const variance =
      numbers.reduce((total, value) => total + (value - mean) ** 2, 0) / (numbers.length - 1);
    return Math.sqrt(variance);
  }
  if (agg === "min" || agg === "max") {
    const numbers = numericValues(present);
    const candidates = numbers.length === present.length ? numbers : present.map(String);
    const sorted = [...candidates].sort();
    return (agg === "min" ? sorted[0] : sorted[sorted.length - 1]) as Cell;
  }
  return agg === "first" ? present[0] : present[present.length - 1];
};

/* ------------------------------------------------------------------ */
/* operators                                                           */
/* ------------------------------------------------------------------ */

interface Context {
  registry: Record<string, Table>;
  strict: boolean;
}

type Operator = (table: Table, step: Record<string, any>, ctx: Context) => Table;

const OPERATORS: Record<string, Operator> = {
  filter: (table, step) => {
    const rows = table.rows.filter((row) => truthy(evaluateExpression(String(step.where), row)));
    return rebuild([...table.columns], rows);
  },

  select: (table, step) => {
    const columns = [...step.columns];
    requireColumns(table, columns, "select");
    return rebuild(columns, table.rows.map((row) => Object.fromEntries(columns.map((name) => [name, row[name] ?? null]))));
  },

  drop: (table, step) => {
    const drop = new Set<string>(step.columns);
    requireColumns(table, [...drop], "drop");
    const columns = table.columns.filter((name) => !drop.has(name));
    if (!columns.length) throw new Error("drop would remove every column");
    return rebuild(columns, table.rows.map((row) => Object.fromEntries(columns.map((name) => [name, row[name] ?? null]))));
  },

  rename: (table, step) => {
    const mapping: Record<string, string> = step.columns;
    requireColumns(table, Object.keys(mapping), "rename");
    const columns = table.columns.map((name) => mapping[name] ?? name);
    if (new Set(columns).size !== columns.length) throw new Error("rename would duplicate columns");
    return rebuild(
      columns,
      table.rows.map((row) => {
        const record: Row = {};
        for (const name of table.columns) record[mapping[name] ?? name] = row[name] ?? null;
        return record;
      }),
    );
  },

  derive: (table, step) => {
    const name = String(step.name);
    const columns = table.columns.includes(name) ? [...table.columns] : [...table.columns, name];
    const rows = table.rows.map((row) => ({ ...row, [name]: evaluateExpression(String(step.expr), row) }));
    return rebuild(columns, rows);
  },

  aggregate: (table, step) => {
    const groupBy: string[] = step.group_by ?? [];
    requireColumns(table, groupBy, "aggregate.group_by");
    const metrics: { name: string; agg: Aggregate; column?: string }[] = step.metrics.map(
      (metric: any) => ({
        name: metric.name ?? (metric.agg === "count" && !metric.column ? "count" : `${metric.agg}_${metric.column}`),
        agg: metric.agg,
        column: metric.column,
      }),
    );
    for (const metric of metrics) {
      if (!AGGREGATES.includes(metric.agg)) throw new Error(`unsupported aggregate ${metric.agg}`);
      if (metric.column && !table.columns.includes(metric.column)) {
        throw new Error(`unknown column ${metric.column}`);
      }
    }
    const groups = new Map<string, { key: Cell[]; rows: Row[] }>();
    for (const row of table.rows) {
      const key = groupBy.map((name) => row[name] ?? null);
      const bucket = JSON.stringify(key.map((value) => (value === null ? null : String(value))));
      const entry = groups.get(bucket);
      if (entry) entry.rows.push(row);
      else groups.set(bucket, { key, rows: [row] });
    }
    const columns = [...groupBy, ...metrics.map((metric) => metric.name)];
    const rows = [...groups.values()].map((group) => {
      const record: Row = {};
      groupBy.forEach((name, index) => {
        record[name] = group.key[index];
      });
      for (const metric of metrics) {
        const values = metric.column ? group.rows.map((row) => row[metric.column!] ?? null) : [];
        record[metric.name] = aggregate(metric.agg, values, group.rows.length);
      }
      return record;
    });
    return rebuild(columns, rows);
  },

  sort: (table, step) => {
    const by: string[] = Array.isArray(step.by) ? step.by : [step.by];
    requireColumns(table, by, "sort");
    const desc: boolean[] = Array.isArray(step.desc) ? step.desc : by.map(() => Boolean(step.desc));
    const rows = [...table.rows].sort((left, right) => {
      for (let index = 0; index < by.length; index += 1) {
        const a = left[by[index]] ?? null;
        const b = right[by[index]] ?? null;
        if (isNull(a) && isNull(b)) continue;
        if (isNull(a)) return 1;
        if (isNull(b)) return -1;
        if (a === b) continue;
        let outcome: number;
        if (typeof a === "number" && typeof b === "number") outcome = a < b ? -1 : 1;
        else outcome = String(a) < String(b) ? -1 : 1;
        return desc[index] ? -outcome : outcome;
      }
      return 0;
    });
    return rebuild([...table.columns], rows);
  },

  limit: (table, step) => {
    const count = Number(step.n);
    if (!Number.isInteger(count) || count < 0) throw new Error("limit needs an integer n >= 0");
    return rebuild([...table.columns], table.rows.slice(0, count));
  },
  offset: (table, step) => {
    const count = Number(step.n);
    if (!Number.isInteger(count) || count < 0) throw new Error("offset needs an integer n >= 0");
    return rebuild([...table.columns], table.rows.slice(count));
  },

  distinct: (table, step) => {
    const columns: string[] = step.columns ?? table.columns;
    requireColumns(table, columns, "distinct");
    const seen = new Set<string>();
    const rows: Row[] = [];
    for (const row of table.rows) {
      const key = JSON.stringify(columns.map((name) => row[name] ?? null));
      if (seen.has(key)) continue;
      seen.add(key);
      rows.push({ ...row });
    }
    return rebuild([...table.columns], rows);
  },

  join: (table, step, ctx) => {
    const how = step.how ?? "left";
    const leftOn: string[] = Array.isArray(step.left_on) ? step.left_on : [step.left_on];
    const rightOn: string[] = Array.isArray(step.right_on) ? step.right_on : [step.right_on];
    const rightName = String(step.right).replace(/\.(csv|json)$/i, "");
    const right = ctx.registry[rightName];
    if (!right) throw new Error(`join source ${step.right} is not available in the demo dataset`);
    requireColumns(table, leftOn, "join");
    requireColumns(right, rightOn, "join");
    const suffix = step.suffix ?? "_right";
    const carried: [string, string][] = [];
    for (const name of right.columns) {
      if (rightOn.includes(name) && leftOn.includes(name)) continue;
      const target = table.columns.includes(name) ? `${name}${suffix}` : name;
      if (table.columns.includes(target)) throw new Error(`join column ${target} already exists`);
      carried.push([name, target]);
    }
    const index = new Map<string, Row[]>();
    for (const row of right.rows) {
      const key = JSON.stringify(rightOn.map((name) => row[name] ?? null));
      index.set(key, [...(index.get(key) ?? []), row]);
    }
    const columns = [...table.columns, ...carried.map(([, target]) => target)];
    const rows: Row[] = [];
    const matched = new Set<string>();
    for (const leftRow of table.rows) {
      const key = JSON.stringify(leftOn.map((name) => leftRow[name] ?? null));
      const matches = index.get(key);
      if (matches) {
        matched.add(key);
        for (const rightRow of matches) {
          const record: Row = { ...leftRow };
          for (const [source, target] of carried) record[target] = rightRow[source] ?? null;
          rows.push(record);
        }
      } else if (how === "left" || how === "full") {
        const record: Row = { ...leftRow };
        for (const [, target] of carried) record[target] = null;
        rows.push(record);
      }
    }
    if (how === "right" || how === "full") {
      for (const [key, rightRows] of index.entries()) {
        if (matched.has(key)) continue;
        for (const rightRow of rightRows) {
          const record: Row = {};
          for (const name of table.columns) record[name] = null;
          for (const [source, target] of carried) record[target] = rightRow[source] ?? null;
          leftOn.forEach((name, position) => {
            if (record[name] === null) record[name] = rightRow[rightOn[position]] ?? null;
          });
          rows.push(record);
        }
      }
    }
    return rebuild(columns, rows);
  },

  pivot: (table, step) => {
    const index: string[] = Array.isArray(step.index) ? step.index : [step.index];
    requireColumns(table, index, "pivot");
    const keyColumn = String(step.columns);
    const valueColumn = String(step.values);
    requireColumns(table, [keyColumn, valueColumn], "pivot");
    const agg = (step.agg ?? "sum") as Aggregate;
    const buckets = new Map<string, Map<string, Cell[]>>();
    const keyValues = new Map<string, Cell[]>();
    const labels = new Set<string>();
    for (const row of table.rows) {
      const key = JSON.stringify(index.map((name) => row[name] ?? null));
      if (!buckets.has(key)) {
        buckets.set(key, new Map());
        keyValues.set(key, index.map((name) => row[name] ?? null));
      }
      const label = text(row[keyColumn] ?? null) ?? "(blank)";
      labels.add(label);
      const bucket = buckets.get(key)!;
      bucket.set(label, [...(bucket.get(label) ?? []), row[valueColumn] ?? null]);
    }
    const ordered = [...labels].sort();
    const columns = [...index, ...ordered];
    const rows: Row[] = [];
    for (const [key, bucket] of buckets.entries()) {
      const record: Row = {};
      index.forEach((name, position) => {
        record[name] = keyValues.get(key)![position];
      });
      for (const label of ordered) {
        const values = bucket.get(label) ?? [];
        record[label] = values.length ? aggregate(agg, values, values.length) : (step.fill ?? null);
      }
      rows.push(record);
    }
    return rebuild(columns, rows);
  },
};

/* ------------------------------------------------------------------ */
/* entrypoint                                                          */
/* ------------------------------------------------------------------ */

export interface SpecLike {
  title?: string;
  description?: string;
  source?: string;
  steps: Record<string, any>[];
}

export function runSpec(
  table: Table,
  rawSpec: SpecLike | Record<string, any>[],
  registry: Record<string, Table> = {},
): RunResult {
  const document: SpecLike = Array.isArray(rawSpec) ? { steps: rawSpec } : rawSpec;
  if (!Array.isArray(document.steps)) throw new SpecError("spec must contain a 'steps' list");

  const ctx: Context = { registry, strict: Boolean((document as any).strict) };
  let current: Table = table;
  const steps: StepSummary[] = [];
  const started = performance.now();

  document.steps.forEach((step, index) => {
    if (!step || typeof step !== "object" || typeof step.op !== "string") {
      throw new SpecError("each step must be an object with an 'op'", index);
    }
    const operator = OPERATORS[step.op];
    if (!operator) throw new SpecError(`unknown op ${JSON.stringify(step.op)}`, index);
    const stepStarted = performance.now();
    try {
      current = operator(current, step, ctx);
    } catch (error) {
      if (error instanceof SpecError) throw error;
      throw new SpecError((error as Error).message, index);
    }
    steps.push({
      index,
      op: step.op,
      rows_out: current.rows.length,
      ms: performance.now() - stepStarted,
    });
  });

  const warnings: string[] = [];
  if (current.rows.length === 0) warnings.push("the pipeline returned no rows");

  return {
    table: current,
    rows: current.rows,
    columns: describeColumns(current),
    rowCount: current.rows.length,
    inputRows: table.rows.length,
    elapsedMs: performance.now() - started,
    steps,
    warnings,
  };
}
