"""인간지표 빠른 장중 알림. 조회 전용: 코스피 현재가만 읽는다(주문·계좌 기능 없음).

30분 계산(live_short.py)이 만든 out/short.json의 ia_ctx(전날 마감 기준 조건)를 읽고,
KIS 조회 전용 서버(get_index KOSPI)로 지금 값과 오늘 저가를 받아 조건이 맞으면 ntfy로 휴대폰에 보낸다.

  - 꼭지: 전날 종가가 1년 신고가이고 그날 하락 위험 신호(꼭지 경보)가 켜져 있었으면,
          오늘 저가가 그 종가 대비 −1% 이하 → 주의, −2% 이하 → 경고
  - 바닥: 하락장(고점 대비 −10% 이하)·단기 상승 신호 65 이상이면, 오늘 저가가 전날 종가 대비 −3% 이하 → 장중 투매
  - 15:30 이후 한 번: 꼭지 알림을 보낸 날은 종가로 확정/해제를 보낸다

같은 날 같은 알림은 한 번만 보낸다(out/fast_state.json). 검증 통계는 인간지표-장중-알림-시험 문서.
환경 변수: NTFY_TOPIC(필수, 없으면 아무것도 보내지 않음), KIS_MCP_URL(기본 워커 주소), KIS_MCP_TOKEN(선택)
"""
import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta

import requests

KST = timezone(timedelta(hours=9))
MCP = os.environ.get("KIS_MCP_URL", "https://kis-readonly-mcp.bummagic.workers.dev/mcp")
TOKEN = os.environ.get("KIS_MCP_TOKEN", "")
TOPIC = os.environ.get("NTFY_TOPIC", "")
STATE = "out/fast_state.json"
TOP1 = "과거 25번 중 16번(64%)이 10거래일 안에 신고가보다 5% 넘게 하락"
TOP2 = "과거 11번 모두 10거래일 안에 신고가보다 5% 넘게 하락(독립 사례 5번)"
TOP2S = "과거 15번 중 9번(60%)이 20거래일 안에 5% 더 하락, 8번(53%)이 고점 대비 −10% 도달"
BOT = "과거 32번 중 75%가 20거래일 뒤 상승, 중앙값 +7.6%"
DASH = "https://claude.ai/artifact/RMMQUuSkGqyeZbW5kPULiK"


def mcp_index() -> dict:
    h = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
    if TOKEN:
        h["authorization"] = f"Bearer {TOKEN}"

    def rd(r):
        t = r.text
        m = re.search(r"^data: (.*)$", t, re.M)
        return json.loads(m.group(1) if m else t)

    r = requests.post(MCP, headers=h, timeout=20, json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                      "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "hi-fast", "version": "1"}}})
    r.raise_for_status()
    sid = r.headers.get("mcp-session-id")
    rd(r)
    if sid:
        h["mcp-session-id"] = sid
    requests.post(MCP, headers=h, timeout=20, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    r = requests.post(MCP, headers=h, timeout=20, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                      "params": {"name": "get_index", "arguments": {"symbol": "KOSPI"}}})
    r.raise_for_status()
    j = rd(r)
    if j.get("error"):
        raise RuntimeError(str(j["error"])[:200])
    txt = j["result"]["content"][0]["text"]
    return json.loads(txt)


def push(title: str, msg: str, prio: str = "high", tags: str = "zap") -> None:
    if not TOPIC:
        print("NTFY_TOPIC 없음, 보내지 않음:", title)
        return
    requests.post(f"https://ntfy.sh/{TOPIC}", data=msg.encode("utf-8"), timeout=20,
                  headers={"Title": title.encode("utf-8"), "Priority": prio, "Tags": tags, "Click": DASH})
    print("sent:", title)


def main() -> None:
    now = datetime.now(KST)
    today = now.strftime("%Y-%m-%d")
    if now.weekday() >= 5:
        return
    hm = now.hour * 100 + now.minute
    if hm < 900 or hm > 1545:
        return
    try:
        ctx = (json.load(open("out/short.json", encoding="utf-8")).get("ia_ctx")) or {}
    except Exception as e:  # noqa: BLE001
        print("short.json 없음:", type(e).__name__)
        return
    top, bot, top2 = ctx.get("top") or {}, ctx.get("bottom") or {}, ctx.get("top2") or {}
    if not (top.get("on") or bot.get("on") or top2.get("on")):
        print("오늘 감시할 조건 없음", ctx.get("base"))
        return
    try:
        st = json.load(open(STATE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        st = {}
    if st.get("d") != today:
        st = {"d": today, "sent": []}
    try:
        x = mcp_index()
    except Exception as e:  # noqa: BLE001
        print("시세 조회 실패:", type(e).__name__, str(e)[:120])
        return
    val, low, chg = x.get("value"), x.get("low"), x.get("change")
    if not val or val <= 0:
        print("시세 없음")
        return
    prev = val - chg if isinstance(chg, (int, float)) else None
    low = low or val
    ref = ctx.get("ref")
    # 기준(전날 종가)이 오늘의 전일 종가와 맞는지 확인: 30분 계산이 아직 전날 것이면 건너뜀
    if prev and ref and abs(prev / ref - 1) > 0.005:
        print(f"기준 불일치(ctx {ctx.get('base')} {ref}, 전일 {prev:.2f}) → 건너뜀")
        return
    pc = lambda a, b: (a / b - 1) * 100
    sent = set(st["sent"])
    if top.get("on") and ref:
        lo = pc(low, ref)
        for lvl, th, stat in ((2, -2, TOP2), (1, -1, TOP1)):
            k = f"top{lvl}"
            if lo <= th and k not in sent and not (lvl == 1 and "top2" in sent):
                push(f"{'⚡⚡ 장중 꺾임 경고' if lvl == 2 else '⚡ 장중 꺾임 주의'} (코스피 {lo:+.1f}%)",
                     f"하락 위험 신호가 켜진 1년 신고가({ref:,.0f}) 다음 날 장중 {lo:+.1f}%, 지금 {pc(val, ref):+.1f}% ({val:,.2f}).\n{stat}.\n종가로 확정/해제를 다시 알립니다.",
                     "urgent" if lvl == 2 else "high")
                sent.add(k)
                if lvl == 2:
                    sent.add("top1")
                break
        if hm >= 1531 and ({"top1", "top2"} & sent) and "topclose" not in sent:
            cl = pc(val, ref)
            push("⚡ 꺾임 확정 (종가 −1% 아래)" if cl <= -1 else "장중 꺾임 해제 (회복하고 마감)",
                 f"종가 {val:,.2f}, 신고가 대비 {cl:+.1f}%. 확정은 과거 12번 중 10번이 10거래일 안에 5% 넘게 하락.", "default", "bell")
            sent.add("topclose")
    if top2.get("on") and top2.get("ref") and "top2s" not in sent:
        r2 = float(top2["ref"])
        lo2 = pc(low, r2)
        if lo2 <= -2:
            push(f"🔴⚡ 2차 꺾임 경고 (경보 신고가 대비 {lo2:+.1f}%)",
                 f"하락 위험 신호가 켜진 신고가({top2.get('hd')}, {r2:,.0f}) 뒤 {top2.get('n')}거래일째 장중 {lo2:+.1f}%, 지금 {pc(val, r2):+.1f}% ({val:,.2f}).\n{TOP2S}.\n비중을 줄이고 저가매수를 멈추는 신호로 쓰세요.",
                 "urgent", "red_circle,zap")
            sent.add("top2s")
    if bot.get("on") and prev:
        lo = pc(low, prev)
        if lo <= -3 and "bot" not in sent:
            push(f"⚡ 장중 투매 (코스피 {lo:+.1f}%)",
                 f"하락장·단기 상승 신호 {bot.get('q')}(65 이상)에서 장중 전날 대비 {lo:+.1f}%, 지금 {pc(val, prev):+.1f}% ({val:,.2f}).\n{BOT}.",
                 "high", "chart_with_downwards_trend")
            sent.add("bot")
    st["sent"] = sorted(sent)
    st["last"] = {"t": now.strftime("%H:%M"), "v": val, "low": low}
    os.makedirs("out", exist_ok=True)
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)
    print("check", now.strftime("%H:%M"), val, low, sorted(sent))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        push("🔔 인간지표 알림 시험", "이 알림이 보이면 휴대폰 알림 연결이 끝난 것입니다. 장중 알림은 조건이 맞을 때만 옵니다.", "default", "white_check_mark")
        sys.exit(0)
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print("fast_alert error:", type(e).__name__, str(e)[:200])
        sys.exit(0)
