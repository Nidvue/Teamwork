import {
  closeSync,
  existsSync,
  mkdirSync,
  openSync,
  readFileSync,
  readdirSync,
  realpathSync,
  renameSync,
  statSync,
  unlinkSync,
  writeFileSync,
  writeSync,
} from "node:fs";
import { basename, dirname, isAbsolute, join, resolve, sep } from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const KEY = "teamwork-bus";
const BUS = [".tw", "Bus"];
const LEGACY_BUS = [".pi", "Teamwork", "Bus"];
const CLAIMS = "claims";
const WRITE_TOOLS = new Set(["write", "edit"]);
const PRIORITY: Record<string, number> = { urgent: 0, high: 1, normal: 2, low: 3 };
const DEAD = new Set(["released", "closed", "taken", "done", "cancelled"]);
const SHOW = 8;

export type Mail = {
  id?: string;
  from?: string;
  to?: string;
  subject?: string;
  body?: string;
  priority?: string;
  created?: string;
  state?: string;
  expires?: string;
  expires_ts?: number;
  scope?: string;
  sender_session?: string;
};

export type Claim = {
  id?: string;
  kind?: string;
  value?: string;
  path?: string;
  task?: string;
  area?: string;
  by?: string;
  session?: string;
  root?: string;
  created?: string;
  expires?: string;
  expires_ts?: number;
  state?: string;
};

function ancestors(start: string): string[] {
  const out: string[] = [];
  let dir = resolve(start);
  for (let depth = 0; depth < 8; depth += 1) {
    out.push(dir);
    const parent = dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return out;
}

function stripTeamSuffix(dir: string): string {
  const full = resolve(dir);
  const parent = dirname(full);
  const grand = dirname(parent);
  const great = dirname(grand);
  if (basename(parent) === "Teams" && basename(grand) === ".tw") {
    return dirname(grand);
  }
  if (
    basename(parent) === "Teams" &&
    basename(grand) === "Teamwork" &&
    basename(great) === ".pi"
  ) {
    return dirname(great);
  }
  return full;
}

function rootFromBus(bus: string): string {
  const full = resolve(bus);
  const parent = dirname(full);
  const grand = dirname(parent);
  if (basename(full) === "Bus" && basename(parent) === ".tw") {
    return dirname(parent);
  }
  if (
    basename(full) === "Bus" &&
    basename(parent) === "Teamwork" &&
    basename(grand) === ".pi"
  ) {
    return dirname(grand);
  }
  return "";
}

function canonicalPath(inputPath: string): string {
  const abs = resolve(inputPath);
  try {
    return realpathSync(abs);
  } catch {
    let current = abs;
    const tail: string[] = [];
    while (true) {
      const parent = dirname(current);
      if (parent === current) return abs;
      tail.unshift(basename(current));
      current = parent;
      try {
        return resolve(realpathSync(current), ...tail);
      } catch {
        continue;
      }
    }
  }
}

function pathOverlaps(left: string, right: string): boolean {
  if (left === right) return true;
  const leftPrefix = left.endsWith(sep) ? left : left + sep;
  const rightPrefix = right.endsWith(sep) ? right : right + sep;
  return right.startsWith(leftPrefix) || left.startsWith(rightPrefix);
}

function cwdOf(ctx: ExtensionContext | undefined): string {
  const value = (ctx as { cwd?: string } | undefined)?.cwd;
  return typeof value === "string" && value ? value : process.cwd();
}

export function projectRoot(cwd: string, env: NodeJS.ProcessEnv = process.env): string {
  const set = (env.TEAMWORK_ROOT || "").trim();
  if (set) return stripTeamSuffix(set);
  for (const dir of ancestors(cwd)) {
    if (
      existsSync(join(dir, ...BUS)) ||
      existsSync(join(dir, ".tw", "Teams")) ||
      existsSync(join(dir, ...LEGACY_BUS)) ||
      existsSync(join(dir, ".pi", "Teamwork", "Teams"))
    ) {
      return dir;
    }
  }
  return stripTeamSuffix(cwd);
}

export function busRoot(root: string, env: NodeJS.ProcessEnv = process.env): string {
  const set = (env.TEAMWORK_BUS || "").trim();
  if (set) return resolve(set);
  const proj = stripTeamSuffix(root);
  if (!existsSync(join(proj, ".tw")) && existsSync(join(proj, ".pi", "Teamwork"))) {
    return join(proj, ...LEGACY_BUS);
  }
  return join(proj, ...BUS);
}

export function sessionId(env: NodeJS.ProcessEnv = process.env): string {
  return (env.PI_SESSION_ID || "").trim();
}

function safeComponent(name: string): string {
  const text = String(name || "")
    .replace(/[^A-Za-z0-9._-]+/g, "-")
    .replace(/^[.-]+/, "")
    .replace(/[.-]+$/, "")
    .slice(0, 80);
  return text || "Team";
}

export function busKey(address: string): string {
  const clean = (address || "").trim();
  if (clean === "*") return safeComponent("all-*");
  const match = /^(role|team|session):\s*(.+)$/.exec(clean);
  return match ? safeComponent(`${match[1]}-${match[2].trim()}`) : safeComponent(clean);
}

export function parseAddress(value: string): string | null {
  const clean = (value || "").trim();
  if (clean === "*") return "*";
  const match = /^(role|team|session):(.+)$/.exec(clean);
  if (!match) return null;
  const body = match[2].trim();
  return body ? `${match[1]}:${body}` : null;
}

export function addresses(env: NodeJS.ProcessEnv = process.env): string[] {
  const out: string[] = [];
  const team = (env.TEAMWORK_TEAM || "").trim();
  const session = sessionId(env);
  if (team) out.push(`team:${team}`);
  if (session) out.push(`session:${session}`);
  return out;
}

function readJson(path: string): Record<string, unknown> | null {
  try {
    const parsed = JSON.parse(readFileSync(path, "utf-8"));
    return parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function sleepMs(ms: number): void {
  const buf = new Int32Array(new SharedArrayBuffer(4));
  Atomics.wait(buf, 0, 0, ms);
}

const LOCK_STALE_MS = 30_000;

function isPidDead(pid: number): boolean {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return false;
  } catch (error) {
    return (error as NodeJS.ErrnoException)?.code === "ESRCH";
  }
}

function shouldEvictLock(lockPath: string): boolean {
  try {
    const raw = readFileSync(lockPath, "utf-8").trim();
    const dot = raw.indexOf(".");
    const pidText = dot === -1 ? raw : raw.slice(0, dot);
    const tsText = dot === -1 ? "" : raw.slice(dot + 1);
    const pid = /^\d+$/.test(pidText) ? Number(pidText) : 0;
    const tsSec = tsText ? Number(tsText) : NaN;
    if (pid > 0 && isPidDead(pid)) return true;
    if (Number.isFinite(tsSec) && tsSec > 0 && Date.now() - tsSec * 1000 > LOCK_STALE_MS) {
      return true;
    }
    if (!Number.isFinite(tsSec) && Date.now() - statSync(lockPath).mtimeMs > LOCK_STALE_MS) {
      return true;
    }
  } catch {
    return false;
  }
  return false;
}

function withBusLock<T>(bus: string, fn: () => T): T {
  mkdirSync(bus, { recursive: true });
  const lockPath = join(bus, ".lock");
  let acquired = false;
  for (let attempt = 0; attempt < 100; attempt += 1) {
    try {
      const fd = openSync(lockPath, "wx", 0o600);
      try {
        writeSync(fd, `${process.pid}.${Date.now() / 1000}\n`, undefined, "utf-8");
      } finally {
        closeSync(fd);
      }
      acquired = true;
      break;
    } catch (error) {
      if ((error as NodeJS.ErrnoException)?.code !== "EEXIST") throw error;
      if (shouldEvictLock(lockPath)) {
        try {
          unlinkSync(lockPath);
        } catch {
        }
        continue;
      }
      sleepMs(20);
    }
  }
  if (!acquired) throw new Error(`timed out waiting for bus lock: ${lockPath}`);
  try {
    return fn();
  } finally {
    try {
      unlinkSync(lockPath);
    } catch {
    }
  }
}

function atomicWriteJson(path: string, data: unknown): void {
  const dir = dirname(path);
  const name = basename(path);
  const tmp = join(dir, `.${name}.${process.pid}.${Date.now()}.tmp`);
  writeFileSync(tmp, JSON.stringify(data, null, 2) + "\n", "utf-8");
  renameSync(tmp, path);
}

function records(dir: string): Record<string, unknown>[] {
  if (!existsSync(dir)) return [];
  const out: Record<string, unknown>[] = [];
  for (const file of readdirSync(dir)) {
    if (!file.endsWith(".json")) continue;
    const row = readJson(join(dir, file));
    if (row) out.push({ ...row, id: String(row.id || file.replace(/\.json$/, "")) });
  }
  return out;
}

export function live(
  record: { expires?: string; expires_ts?: number | string; state?: string },
  now = Date.now(),
  requireExpiry = false,
): boolean {
  const state = (record.state || "").trim().toLowerCase();
  if (DEAD.has(state)) return false;
  if (record.expires_ts !== undefined && record.expires_ts !== null) {
    if (typeof record.expires_ts !== "number" || !Number.isFinite(record.expires_ts)) return false;
    if (record.expires_ts === 0) return !requireExpiry;
    if (record.expires_ts < 0) return false;
    return record.expires_ts * 1000 > now;
  }
  const rawExpires = typeof record.expires === "string" ? record.expires.trim() : "";
  if (!rawExpires) return !requireExpiry;
  const stamp = Date.parse(rawExpires);
  if (!Number.isFinite(stamp)) return false;
  return stamp > now;
}

function rank(row: { priority?: string }): number {
  return PRIORITY[(row.priority || "normal").trim().toLowerCase()] ?? 2;
}

export function pendingMail(
  root: string,
  keys: string[] = addresses(),
  now = Date.now(),
): (Mail & { key?: string })[] {
  const bus = busRoot(root);
  const seen = new Map<string, Mail & { key?: string }>();
  for (const key of keys) {
    for (const row of records(join(bus, busKey(key)))) {
      const mail = row as Mail;
      if ((mail.state || "pending").trim().toLowerCase() !== "pending") continue;
      if (!live(mail, now, false)) continue;
      const id = String(mail.id || "");
      if (!id) continue;
      const ref = `${key}/${id}`;
      if (seen.has(ref)) continue;
      seen.set(ref, { ...mail, key });
    }
  }
  return [...seen.values()].sort(
    (a, b) => rank(a) - rank(b) || String(a.created || "").localeCompare(String(b.created || "")),
  );
}

export function mailText(rows: Mail[], totalCount = rows.length): string {
  const shown = rows.slice(0, SHOW);
  const lines = [`teamwork bus: ${totalCount} pending message(s)`];
  for (const row of shown) {
    const priority = (row.priority || "normal").trim().toLowerCase();
    lines.push(`- ${row.id} from ${row.from || "?"} [${priority}] ${row.subject || "(no subject)"}`);
    const body = (row.body || "").replace(/\s+/g, " ").trim();
    if (body) lines.push(`  ${body.slice(0, 200)}`);
  }
  if (totalCount > shown.length) lines.push(`  +${totalCount - shown.length} more`);
  return lines.join("\n");
}

export function claims(bus: string): Claim[] {
  return records(join(bus, CLAIMS)) as Claim[];
}

export function holder(
  bus: string,
  path: string,
  session = "",
  now = Date.now(),
  env: NodeJS.ProcessEnv = process.env,
  root = "",
): Claim | null {
  const fallbackBase = root || rootFromBus(bus) || projectRoot(process.cwd(), env);
  const targetInput = isAbsolute(path) ? path : resolve(fallbackBase, path);
  const target = canonicalPath(targetInput);
  const agent = (env.TEAMWORK_AGENT || "").trim().toLowerCase();
  for (const claim of claims(bus)) {
    const claimPath =
      typeof claim.path === "string" && claim.path.trim()
        ? claim.path.trim()
        : claim.kind === "path" && typeof claim.value === "string" && claim.value.trim()
          ? claim.value.trim()
          : "";
    if (!claimPath) continue;
    if (session && claim.session && claim.session === session) continue;
    if (agent && typeof claim.by === "string" && claim.by.trim().toLowerCase() === agent) continue;
    if (!live(claim, now, true)) continue;
    const base = (claim.root || "").trim() || fallbackBase;
    const absolute = canonicalPath(isAbsolute(claimPath) ? claimPath : resolve(base, claimPath));
    if (pathOverlaps(absolute, target)) return claim;
  }
  return null;
}

export function writeTarget(tool: string, input: Record<string, unknown> | undefined): string | null {
  if (!WRITE_TOOLS.has((tool || "").trim())) return null;
  const value = input?.path;
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

const DELIVERED = new Map<string, Set<string>>();
const WATERMARKS = "watermarks";

function watermarkFile(bus: string, session: string): string | null {
  if (!bus || !session) return null;
  const safe = session.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") || "session";
  return join(bus, WATERMARKS, `${safe}.json`);
}

function delivered(session: string, bus = ""): Set<string> {
  let seen = DELIVERED.get(session);
  if (!seen) {
    seen = new Set<string>();
    const path = watermarkFile(bus, session);
    if (path && existsSync(path)) {
      const saved = readJson(path);
      if (Array.isArray(saved?.seen)) {
        for (const item of saved.seen) {
          if (typeof item === "string" && item) seen.add(item);
        }
      }
    }
    DELIVERED.set(session, seen);
  }
  return seen;
}

function saveDelivered(bus: string, session: string, seen: Set<string>): void {
  const path = watermarkFile(bus, session);
  if (!path) return;
  try {
    withBusLock(bus, () => {
      mkdirSync(join(bus, WATERMARKS), { recursive: true });
      const merged = new Set<string>(seen);
      const saved = existsSync(path) ? readJson(path) : null;
      if (Array.isArray(saved?.seen)) {
        for (const item of saved.seen) {
          if (typeof item === "string" && item) merged.add(item);
        }
      }
      atomicWriteJson(path, { session, seen: [...merged].sort() });
    });
  } catch {
  }
}

function ref(row: Mail & { key?: string }): string {
  return `${row.key || ""}/${row.id || ""}`;
}

export function take(bus: string, rows: (Mail & { key?: string })[], session: string): void {
  const targets: string[] = [];
  for (const row of rows) {
    const key = row.key || "";
    if (!key.startsWith("session:")) continue;
    const rawId = String(row.id || "");
    const safeId = safeComponent(rawId);
    if (!rawId || safeId !== rawId) continue;
    const path = join(bus, busKey(key), `${safeId}.json`);
    if (existsSync(path)) targets.push(path);
  }
  if (!targets.length) return;
  withBusLock(bus, () => {
    for (const path of targets) {
      const row_ = readJson(path);
      if (!row_) continue;
      if (DEAD.has(String(row_.state || "").trim().toLowerCase())) continue;
      atomicWriteJson(path, { ...row_, state: "taken", taken_by: session });
    }
  });
}

function isPiHost(): boolean {
  const override = (process.env.TEAMWORK_AGENT_HOST || "").trim().toLowerCase();
  if (override) return override === "pi";
  return Boolean((process.env.PI_SESSION_ID || "").trim());
}

export default function teamworkBus(pi: ExtensionAPI): void {
  if (!isPiHost()) return;
  pi.on("session_start", async (_event, ctx) => {
    const session = sessionId();
    if (!session) return;
    const bus = busRoot(projectRoot(cwdOf(ctx)));
    mkdirSync(join(bus, busKey(`session:${session}`)), { recursive: true });
  });

  pi.on("before_agent_start", async (_event, ctx) => {
    const root = projectRoot(cwdOf(ctx));
    const bus = busRoot(root);
    const session = sessionId();
    const seen = delivered(session, bus);
    const rows = pendingMail(root, addresses()).filter((row) => !seen.has(ref(row)));
    if (!rows.length) return;
    const batch = rows.slice(0, SHOW);
    pi.sendMessage(
      { customType: KEY, content: mailText(batch, rows.length) },
      { deliverAs: "nextTurn" },
    );
    for (const row of batch) seen.add(ref(row));
    saveDelivered(bus, session, seen);
    try {
      take(bus, batch, session);
    } catch {
    }
  });

  pi.on("tool_call", async (event, ctx) => {
    const target = writeTarget(event.toolName, (event.input ?? {}) as Record<string, unknown>);
    if (!target) return;
    const cwd = cwdOf(ctx);
    const root = projectRoot(cwd);
    const absolute = isAbsolute(target) ? resolve(target) : resolve(cwd, target);
    const hit = holder(busRoot(root), absolute, sessionId(), Date.now(), process.env, root);
    if (!hit) return;
    const until = (hit.expires || "").trim();
    const reason = `refused: ${absolute} is claimed by ${hit.by || "another session"} (${
      hit.id || "claim"
    })${until ? ` until ${until}` : ""}`;
    return { block: true, reason };
  });
}
