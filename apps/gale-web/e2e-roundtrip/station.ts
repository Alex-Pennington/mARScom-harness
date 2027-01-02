// A station of the round trip: its screen (ui) and its core's line API (api). The same scenario
// (roundtrip.ts) runs on any pair of stations, whatever drives their screens:
//  - PlaywrightUI: a browser Playwright starts (T1 on a real core --loopback-pair; T2 on a bench);
//  - RelayUI (relay.ts): the kiosk's own chromium through gale-kiosk-walk-relay (T3), with only the
//    calls that relay allows.
// A key is found by its fixed name in the page's key list (mARScom-contracts v1/key-list.md); the y to a question is
// that list's own y and is pressed as it stands. The tags, the values the page shows and the core's socket address are
// the ones mARScom-contracts v1/screen.md promises. The question words still come from gale-web's sheet (sheet.ts).
// Every API reply is checked against core-api.json as it arrives, by the harness's own reader below, so a field read
// from the wrong place fails here, by name.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import net from 'node:net';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, type Browser, type Locator, type Page } from '@playwright/test';
// ws, not the global: Node 20 (saga) has no global WebSocket; Node 22 does.
import { WebSocket } from 'ws';
import { lead } from './sheet';

export type Reply = Record<string, unknown>;

// ---- what the page promises (mARScom-contracts v1/screen.md) ---------------------------------

/** The page's socket to its core, for every page whatever the address it was loaded from (v1/screen.md, the operator API). */
export const CORE_WS_URL = 'ws://127.0.0.1:4101/ws';

/** The data-testid names the page promises (v1/screen.md, Tags; v1/key-list.md for key-list). */
const TESTIDS: ReadonlySet<string> = new Set([
  'bbs-standing', 'book-ale-link', 'book-ale-pick', 'compose-error', 'compose-send-voice-clip', 'confirm',
  'confirm-line', 'confirm-question', 'confirm-typed', 'f-payload-mode', 'f-template', 'f-text', 'f-to_station', 'f-tx-to',
  'f-voice-clip', 'f-voice-profile', 'f-rule-ale', 'f-rule-match', 'f-rule-route', 'ff-to', 'form-gate', 'forms-list',
  'frame', 'guide-topic-screen', 'help-line', 'inbox', 'layer', 'rail', 'routes-routing', 'routes-standing',
  'rxlog-list', 'rxlog-mark', 'screen-id', 'shown', 'shown-caption', 'st-core', 'st-counts', 'st-emcon', 'st-idle-cpu',
  'station', 'status-strip', 'steps', 'view-from', 'view-mark-receipt', 'view-pane', 'view-title', 'view-voice',
  'key-list',
]);
/** The promised names that carry a variable part: `action-<key>`, `bbs-row-<field>`, `bbs-val-<field>`, `routes-row-<n>`,
 * `radio-audio-<radio>-card|capture|playback`, `screen-<screen>`, `rail-<screen>`, and the prefixes of the rows and status items. */
const TESTID_PATTERNS: readonly RegExp[] = [
  /^action-.+$/, /^bbs-row-.+$/, /^bbs-val-.+$/, /^routes-row-\d+$/, /^radio-audio-.+-(card|capture|playback)$/,
  /^screen-.+$/, /^rail-.+$/, /^outbox-row-.+$/, /^resends-row-.+$/, /^book-row-.+$/, /^st-.+$/,
];

/** A testid the harness may name: one the page promises. Any other fails at once, and not as a wait on a station. */
function tid(id: string): string {
  if (!TESTIDS.has(id) && !TESTID_PATTERNS.some((re) => re.test(id))) throw new Error(`no such testid in the screen contract (v1/screen.md): ${id}`);
  return id;
}

/** A list row's data-state: its core_state in lower case; when that is absent or null its state in lower case; else empty. */
export function rowState(r: object): string {
  const x = r as { core_state?: unknown; state?: unknown };
  return String(x.core_state ?? x.state ?? '').toLowerCase();
}

/** A service's shown name: its display_name as given when it is not empty and its lower case differs from the id trimmed
 * and put in lower case; else the id as given. The display_name is not trimmed. */
export function shownName(id: string, displayName: string | undefined): string {
  return displayName && displayName.toLowerCase() !== id.trim().toLowerCase() ? displayName : id;
}

/** The suffix of a voice clip's file name by profile (v1/screen.md, Values the page shows). An unknown profile is an error. */
export function clipSuffix(profile: string): string {
  const suffix: Record<string, string> = { 'codec2-700c': '.c2', 'melpe-600': '.melpe', 'melpe-1200': '.melpe', 'melpe-2400': '.melpe' };
  if (!Object.prototype.hasOwnProperty.call(suffix, profile)) throw new Error(`the screen contract names no clip suffix for the voice profile ${profile}`);
  return suffix[profile];
}

/** A station's screen: read by evaluating in the page, driven by trusted keys. */
export interface StationUI {
  readonly kind: 'playwright' | 'relay';
  /** The value of a JavaScript expression in the page (by value; a promise is awaited). */
  evaluate<T>(expr: string): Promise<T>;
  /** One key as agent_walk writes it: 'y', 'K', 'Enter', 'Ctrl+Enter', 'F5'. */
  key(k: string): Promise<void>;
  /** Text, one key per character. */
  type(text: string): Promise<void>;
  /** What the screen shows now, as files dir/name.*; the paths written. */
  capture(dir: string, name: string): Promise<string[]>;
}

/** A station's core: one request on its line API, the reply checked against the contract. */
export interface StationAPI {
  call(cmd: string, args?: Record<string, string>): Promise<Reply>;
}

export interface Station {
  /** The station's call: what the frame shows (status.station) and what its message ids start with. */
  name: string;
  /**
   * Its address in the run's service: what the other station types in To, books it under, and sees
   * as the sender and the receipting station. A station has an address per service it works, and it
   * is its call only where the service's table names no identity file (the core's service_address).
   */
  addr: string;
  ui: StationUI;
  api: StationAPI;
}

/** One API call, for the summary: which station, which command, how it went. */
export interface CallLog {
  station: string;
  cmd: string;
  ok: boolean;
  ms: number;
}

/** A reply that breaks core-api.json: the run stops on it (T3 run 5's reception was one). */
export class ContractBreak extends Error {}

// ---- the core's contract (mARScom-contracts v1/core-api.json) --------------------------------

/**
 * The contract's own copy of core-api.json in the assembled station tree (mARScom-contracts v1/screen.md, "Where a
 * reader finds core-api.json"): tests/contract/core-api.json, three folders above this file. Never web's copy.
 */
export const CORE_API_JSON = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'tests', 'contract', 'core-api.json');

interface TypeSpec { fields?: Record<string, string>; optional?: string[]; open?: unknown }
interface CommandSpec { reply?: TypeSpec }
/** core-api.json as the reader uses it: its named types and its commands. */
export interface CoreContract { types: Record<string, TypeSpec>; commands: Record<string, CommandSpec> }

const own = (o: object, k: string): boolean => Object.hasOwn(o, k);
const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);

/** Read core-api.json; a missing or unreadable file stops the run with its path. */
export function loadContract(path = CORE_API_JSON): CoreContract {
  let c: unknown;
  try {
    c = JSON.parse(readFileSync(path, 'utf8'));
  } catch (e) {
    throw new Error(`core-api.json: not read at ${path}, where v1/screen.md says the assembled tree holds it: ${(e as Error).message}`);
  }
  if (!isObject(c) || !isObject(c.types) || !isObject(c.commands)) throw new Error(`core-api.json at ${path}: no types and commands`);
  return c as unknown as CoreContract;
}

/** The type string without parentheses around all of it; null when its parentheses do not pair. */
function trimParens(type: string): string | null {
  let t = type.trim();
  let d = 0;
  for (const ch of t) {
    d += ch === '(' ? 1 : ch === ')' ? -1 : 0;
    if (d < 0) return null;
  }
  if (d !== 0) return null;
  while (t.startsWith('(') && t.endsWith(')')) {
    let depth = 0;
    let whole = true;
    for (let i = 0; i < t.length; i++) {
      depth += t[i] === '(' ? 1 : t[i] === ')' ? -1 : 0;
      if (depth === 0 && i < t.length - 1) whole = false;
    }
    if (!whole) break;
    t = t.slice(1, -1);
  }
  return t;
}

/** The alternatives of T|U at the top level (not inside parentheses). */
function alternatives(t: string): string[] {
  const out: string[] = [];
  let d = 0;
  let start = 0;
  for (let i = 0; i < t.length; i++) {
    if (t[i] === '(') d++;
    else if (t[i] === ')') d--;
    else if (t[i] === '|' && d === 0) {
      out.push(t.slice(start, i));
      start = i + 1;
    }
  }
  out.push(t.slice(start));
  return out;
}

function checkObject(c: CoreContract, v: Record<string, unknown>, spec: TypeSpec, path: string, errs: string[]): void {
  const fields = isObject(spec.fields) ? (spec.fields as Record<string, string>) : {};
  const optional = new Set(Array.isArray(spec.optional) ? spec.optional : []);
  for (const [k, x] of Object.entries(v)) {
    if (!own(fields, k)) {
      if (spec.open !== true) errs.push(`${path}.${k}: a field the contract does not declare`);
      continue;
    }
    checkValue(c, x, fields[k], `${path}.${k}`, errs);
  }
  for (const k of Object.keys(fields)) if (!optional.has(k) && !own(v, k)) errs.push(`${path}.${k}: required by the contract, missing`);
}

function checkValue(c: CoreContract, v: unknown, type: string, path: string, errs: string[]): void {
  if (typeof type !== 'string') return void errs.push(`${path}: the contract gives no type string`);
  const t = trimParens(type);
  if (t === null) return void errs.push(`${path}: the contract's type ${type} has parentheses that do not pair`);
  const alts = alternatives(t);
  if (alts.length > 1) {
    let best: string[] | null = null;
    for (const a of alts) {
      const e: string[] = [];
      checkValue(c, v, a, path, e);
      if (!e.length) return;
      if (!best || e.length < best.length) best = e;
    }
    for (const e of best!) errs.push(`${e} (as one of ${t})`);
    return;
  }
  if (t.endsWith('[]')) {
    if (!Array.isArray(v)) return void errs.push(`${path}: not a list (${t})`);
    v.forEach((x, i) => checkValue(c, x, t.slice(0, -2), `${path}[${i}]`, errs));
    return;
  }
  if (t === 'any') return;
  if (t === 'null') return void (v !== null && errs.push(`${path}: not null`));
  if (t === 'string') return void (typeof v !== 'string' && errs.push(`${path}: not a string`));
  if (t === 'number') return void (typeof v !== 'number' && errs.push(`${path}: not a number`));
  if (t === 'bool') return void (typeof v !== 'boolean' && errs.push(`${path}: not a bool`));
  if (!own(c.types, t) || !isObject(c.types[t])) return void errs.push(`${path}: the contract names no type ${t}`);
  if (!isObject(v)) return void errs.push(`${path}: not an object (${t})`);
  checkObject(c, v, c.types[t], path, errs);
}

/**
 * The reply's breaks of core-api.json by the rules of its doc, [] when it conforms or the command declares no reply.
 * A command the contract does not name is an error, never [].
 */
export function conform(c: CoreContract, cmd: string, reply: Record<string, unknown>): string[] {
  if (!own(c.commands, cmd)) return [`${cmd}: a command core-api.json does not name`];
  const spec = c.commands[cmd]?.reply;
  if (spec === undefined) return [];
  if (!isObject(spec)) return [`${cmd}: core-api.json gives its reply as no object`];
  if (!isObject(reply)) return [`${cmd}: the reply is not an object`];
  const errs: string[] = [];
  checkObject(c, reply, spec, cmd, errs);
  return errs;
}

/** The line API at host:port (one JSON object per line, one request per connection). */
export function lineApi(station: string, port: number, log: CallLog[] = [], host = '127.0.0.1', timeoutMs = 15_000): StationAPI {
  // Read when the walk makes its client, so a missing contract stops it before its first request.
  const contract = loadContract();
  const one = (req: Reply) => new Promise<Reply>((resolve, reject) => {
    const s = net.connect(port, host, () => s.write(JSON.stringify(req) + '\n'));
    let buf = '';
    const timer = setTimeout(() => { s.destroy(); reject(new Error(`${station} ${String(req.cmd)}: no answer from the core in ${timeoutMs} ms`)); }, timeoutMs);
    s.on('data', (d) => {
      buf += d.toString();
      const n = buf.indexOf('\n');
      if (n < 0) return;
      clearTimeout(timer);
      s.end();
      try { resolve(JSON.parse(buf.slice(0, n)) as Reply); } catch (e) { reject(e); }
    });
    s.on('error', (e) => { clearTimeout(timer); reject(e); });
  });
  return {
    async call(cmd, args = {}) {
      // A name the contract does not know fails here, before anything is sent (it was a compile error with web's type).
      if (!own(contract.commands, cmd)) throw new ContractBreak(`${station} ${cmd}: a command core-api.json does not name; nothing sent`);
      const t0 = Date.now();
      const r = await one({ cmd, ...args });
      log.push({ station, cmd, ok: r.ok === true, ms: Date.now() - t0 });
      if (r.ok === true) {
        const errs = conform(contract, cmd, r);
        if (errs.length) throw new ContractBreak(`${station} ${cmd}: the reply breaks core-api.json: ${errs.slice(0, 5).join('; ')}`);
      }
      return r;
    },
  };
}

// ---- reading the screen ----------------------------------------------------------------------

/** A testid's CSS selector; the id must be one gale-web draws (tid throws otherwise). */
export const sel = (id: string) => `[data-testid="${tid(id)}"]`;
const js = (v: unknown) => JSON.stringify(v);

/** A testid's text, or null when the screen does not show it. */
export function text(ui: StationUI, id: string): Promise<string | null> {
  return ui.evaluate<string | null>(`document.querySelector(${js(sel(id))})?.textContent ?? null`);
}

/** A list row's attributes (MsgList: data-state, data-selected, data-receipted), by message id. */
export interface RowSeen { state: string; selected: string; receipted: string; text: string }
export function row(ui: StationUI, screen: string, id: string): Promise<RowSeen | null> {
  return ui.evaluate<RowSeen | null>(`(() => {
    const r = document.querySelector(${js(`${sel(`screen-${screen}`)} [data-id="${id}"]`)});
    return r ? { state: r.dataset.state ?? '', selected: r.dataset.selected ?? '', receipted: r.dataset.receipted ?? '', text: r.textContent ?? '' } : null;
  })()`);
}

/** Wait until check() gives a value that is not false, null or undefined; fail with what it last saw. */
export async function until<T>(what: string, check: () => Promise<T | false | null | undefined>, timeoutMs = 20_000, seen?: () => Promise<unknown>): Promise<T> {
  const end = Date.now() + timeoutMs;
  for (;;) {
    const v = await check();
    if (v !== false && v !== null && v !== undefined) return v;
    if (Date.now() > end) {
      const last = seen ? await seen().catch((e) => `(could not read: ${String(e)})`) : undefined;
      throw new Error(`${what}: not within ${timeoutMs} ms${last === undefined ? '' : `; last seen ${js(last)}`}`);
    }
    await new Promise((r) => setTimeout(r, 100));
  }
}

/** The screen id the frame shows. */
export const screenId = (ui: StationUI) => text(ui, 'screen-id');

// ---- the page's key list ---------------------------------------------------------------------

const keyAttr = (id: string, attr: string) =>
  `document.querySelector(${js(`${sel('key-list')} [data-key-id="${id}"]`)})?.getAttribute(${js(attr)}) ?? null`;
/** The key the page's list gives for an action's fixed name, and whether a press of it does that action now. */
export const keyExpr = (id: string) => keyAttr(id, 'data-key');
export const readyExpr = (id: string) => keyAttr(id, 'data-key-ready');

/** Press the key of the action named id, read from the list before each press; it fails when the list never has it. */
export async function press(ui: StationUI, id: string, timeoutMs = 10_000): Promise<void> {
  await ui.key(await until(`the key list has ${id}`, () => ui.evaluate<string | null>(keyExpr(id)), timeoutMs, () => screenId(ui)));
}

/** The screens the walks go to by F-key, and the fixed name of the key that opens each. */
const OPENS: Record<string, string> = {
  'MSG-COMPOSE': 'fkeys.compose', 'MSG-INBOX': 'fkeys.inbox', 'MSG-OUTBOX': 'fkeys.outbox', 'BBS-ROUTES': 'fkeys.routes',
};

/**
 * A screen's rail entry, in the layer that holds it. The new profile draws the rail on MAIN only (PLAN.md, Phase 7,
 * Frame A), so from another screen go to MAIN first (F10); F8 changes the layer when the entry is not shown.
 */
export async function railEntry(page: Page, id: string): Promise<Locator> {
  if ((await page.getByTestId('rail').count()) === 0) {
    await page.keyboard.press('F10');
    await expect(page.getByTestId('rail')).toBeVisible();
  }
  const entry = page.getByTestId(`rail-${id}`);
  if (!(await entry.isVisible())) await page.keyboard.press('F8');
  return entry;
}

/** Go to a screen by its F-key (any screen, either layer), and wait for it. */
export async function goTo(ui: StationUI, id: string): Promise<void> {
  const opens = OPENS[id];
  if (!opens) throw new Error(`no F-key is named here for ${id}`);
  if ((await screenId(ui)) === id) return;
  await press(ui, opens);
  await until(`screen ${id} after ${opens}`, async () => (await screenId(ui)) === id, 10_000, () => screenId(ui));
}

/** The sheet entry the open question asks (its data-text-id), or null. */
export const ASKED_EXPR = `document.querySelector(${js(sel('confirm-question'))})?.getAttribute('data-text-id') ?? null`;

/**
 * A keyboard y to the open question, then the question is gone. A y sooner than the panel arms is typed ahead and
 * dropped, so it waits for the key list to say y is ready, and 150 ms more. The key is v1/key-list.md's y for
 * confirm.yes, not one read from the list, so a page that uses another key fails. open() says whether the question that
 * was checked is still the open one: another that replaced it meanwhile is not answered.
 */
async function answerYes(ui: StationUI, what: string, open: () => Promise<boolean>): Promise<void> {
  const q = () => text(ui, 'confirm');
  await until('the key list says y answers the question', async () => (await ui.evaluate<string | null>(readyExpr('confirm.yes'))) === 'true', 10_000, q);
  await new Promise((r) => setTimeout(r, 150));
  if (!(await open())) throw new Error(`the question ${what} is no longer the open one, y not pressed; open now ${js(await q())}`);
  await ui.key('y');
  await until('the question to close after y', async () => (await q()) === null, 10_000, q);
}

/** Answer the open question yes, as an operator does: the question holds `words`, then y. */
export async function yes(ui: StationUI, words: string): Promise<void> {
  const q = () => text(ui, 'confirm');
  const open = async () => (await q())?.includes(words) === true;
  await until(`the question "${words}"`, open, 10_000, q);
  await answerYes(ui, `"${words}"`, open);
}

/** As yes(), the question named by its sheet entry and not by its words. */
export async function yesTag(ui: StationUI, tag: string): Promise<void> {
  const open = async () => (await ui.evaluate<string | null>(ASKED_EXPR)) === tag;
  await until(`the question ${tag}`, open, 10_000, () => text(ui, 'confirm'));
  await answerYes(ui, tag, open);
}

/**
 * Release EMCON as the operator does: F11, the question with its count and its modes (logged), then y. The core must
 * read on until the y. Never the API's two calls where there is a screen.
 */
export async function releaseEmcon(ui: StationUI, api: StationAPI): Promise<void> {
  const emcon = async () => (await api.call('status')).emcon;
  const ask = lead('act.emcon.off.ask');
  if (await emcon() !== true) throw new Error('EMCON is not on before F11');
  await ui.key('F11');
  const shown = await until(`the question "${ask}"`, async () => {
    const q = await text(ui, 'confirm');
    return q?.includes(ask) ? q : null;
  }, 10_000);
  if (await emcon() !== true) throw new Error('F11 released EMCON without the y');
  console.log(`EMCON release accepted: ${shown.replace(/\s+/g, ' ')}`);
  await yes(ui, ask);
  await until('EMCON off after the y', async () => (await emcon()) === false, 10_000);
}

/** What the screen shows, as text: the frame's lines and the page text, for a capture. */
export const SEEN_EXPR = `(() => {
  const t = (id) => document.querySelector('[data-testid="' + id + '"]')?.textContent ?? null;
  return { url: location.href, screen: t('screen-id'), station: t('station'), core: t('st-core'), layer: t('layer'),
    help: t('help-line'), question: t('confirm'), focus: document.activeElement?.getAttribute('data-testid') ?? document.activeElement?.tagName ?? null,
    text: (document.body?.innerText ?? '').slice(0, 20000) };
})()`;

/** The page's text and DOM to dir/name.txt and .html; the paths written. */
export async function writeSeen(ui: StationUI, dir: string, name: string, note = ''): Promise<string[]> {
  mkdirSync(dir, { recursive: true });
  const seen = await ui.evaluate<Record<string, unknown>>(SEEN_EXPR);
  const html = await ui.evaluate<string>(`document.documentElement.outerHTML.slice(0, 400000)`);
  const txt = join(dir, `${name}.txt`);
  const dom = join(dir, `${name}.html`);
  const { text: body, ...frame } = seen;
  writeFileSync(txt, `${note ? `${note}\n` : ''}${JSON.stringify(frame, null, 2)}\n\n${String(body)}\n`);
  writeFileSync(dom, html);
  return [txt, dom];
}

// ---- Playwright ------------------------------------------------------------------------------

const PW_MODS: Record<string, string> = { Ctrl: 'Control', Alt: 'Alt', Shift: 'Shift', Meta: 'Meta' };

/** A station screen in a browser Playwright drives (T1, T2). Keys are trusted keyboard events. */
export class PlaywrightUI implements StationUI {
  readonly kind = 'playwright' as const;
  constructor(readonly page: Page) {}

  /**
   * A station's gale-web, served by its own core at url. The built app dials CORE_WS_URL (its own
   * station's core, the kiosk's case); the second station of a loopback pair serves on another
   * port, so its page's socket is carried to that core's own /ws, the page and its CSP unchanged.
   */
  static async open(browser: Browser, url: string): Promise<PlaywrightUI> {
    const page = await (await browser.newContext({ viewport: { width: 1280, height: 720 } })).newPage();
    const own = new URL(url);
    if (own.port !== new URL(CORE_WS_URL).port) {
      const target = `ws://${own.host}/ws`;
      await page.routeWebSocket(CORE_WS_URL, (ws) => {
        const core = new WebSocket(target);
        const early: string[] = [];
        core.onopen = () => { for (const m of early.splice(0)) core.send(m); };
        core.onmessage = (m) => ws.send(String(m.data));
        core.onclose = () => ws.close();
        core.onerror = () => ws.close();
        ws.onMessage((m) => { const t = typeof m === 'string' ? m : m.toString(); if (core.readyState === WebSocket.OPEN) core.send(t); else early.push(t); });
        ws.onClose(() => core.close());
      });
    }
    await page.goto(url);
    return new PlaywrightUI(page);
  }
  evaluate<T>(expr: string): Promise<T> {
    return this.page.evaluate(expr) as Promise<T>;
  }
  async key(k: string): Promise<void> {
    const parts = k.length > 1 && k.includes('+') ? k.split('+') : [k];
    await this.page.keyboard.press(parts.map((p, i) => (i < parts.length - 1 ? PW_MODS[p] ?? p : p)).join('+'));
  }
  async type(t: string): Promise<void> {
    await this.page.keyboard.type(t);
  }
  async capture(dir: string, name: string): Promise<string[]> {
    return writeSeen(this, dir, name);
  }
}
