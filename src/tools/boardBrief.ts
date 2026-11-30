/**
 * 시황판 요약 글 조회: get_board_brief (조회 전용).
 *
 * 매일 아침 예약 작업이 갱신하는 시황판(stocking-board.pages.dev)의 요약 데이터
 * (M의 글 항목, BRIEF, CNN, 원자재 저장값)를 읽어 JSON으로 돌려준다.
 * 주식투자 도우미 화면이 같은 요약을 보여 주기 위해 쓴다. 외부 주소는 고정값만 쓴다.
 */

const BOARD_URL = "https://stocking-board.pages.dev/";

const STR = String.raw`"(?:[^"\\]|\\.)*"`;

export interface BoardBrief {
  M: Record<string, unknown> | null;
  brief: { t: string; s: unknown; src: string } | null;
  cnn: { v: number; asof: string } | null;
  com: { t: string; rows: unknown } | null;
  source: string;
  fetchedAt: string;
  notes: string[];
}

function parseJson<T>(text: string | undefined): T | null {
  if (text == null) return null;
  try {
    return JSON.parse(text) as T;
  } catch {
    return null;
  }
}

export function parseBoard(html: string): Omit<BoardBrief, "source" | "fetchedAt"> {
  const notes: string[] = [];
  const mLine = html.match(/const M=(\{.*\});\s*\n/);
  const M = parseJson<Record<string, unknown>>(mLine?.[1]);
  if (!M) notes.push("M 블록을 읽지 못했습니다");

  const b = html.match(new RegExp(`const BRIEF=\\{open:(?:true|false),t:(${STR}),s:(\\[.*?\\]),src:(${STR})\\};`));
  const t = parseJson<string>(b?.[1]);
  const s = parseJson<unknown>(b?.[2]);
  const src = parseJson<string>(b?.[3]);
  const brief = t != null && s != null && src != null ? { t, s, src } : null;
  if (!brief) notes.push("BRIEF 블록을 읽지 못했습니다");

  const c = html.match(new RegExp(`const CNN=\\{v:(-?\\d+(?:\\.\\d+)?),asof:(${STR})\\};`));
  const cAsof = parseJson<string>(c?.[2]);
  const cnn = c && cAsof != null ? { v: Number(c[1]), asof: cAsof } : null;

  const m2 = html.match(new RegExp(`M\\.com=\\{t:(${STR}),rows:(\\[.*?\\])\\};`));
  const comT = parseJson<string>(m2?.[1]);
  const comRows = parseJson<unknown>(m2?.[2]);
  const com = comT != null && comRows != null ? { t: comT, rows: comRows } : null;

  return { M, brief, cnn, com, notes };
}

export async function getBoardBrief(): Promise<BoardBrief> {
  const res = await fetch(BOARD_URL, {
    headers: { accept: "text/html" },
    cf: { cacheTtl: 60 },
  } as RequestInit);
  if (!res.ok) throw new Error(`시황판을 읽지 못했습니다 (HTTP ${res.status})`);
  const html = await res.text();
  return { ...parseBoard(html), source: BOARD_URL, fetchedAt: new Date().toISOString() };
}
