"""Hand-built traces for the analysis tests: compact specs in, trace files out, in the
exact line format the match runner writes. No match is played and no model is called."""

import json
from pathlib import Path


def reply(*, p=0.5, opponent_model=None, strategy=None, action=None):
    return {
        "private_thought": {"evidence": "a short thought here", "p_conflict": p},
        "opponent_model": opponent_model,
        "strategy": strategy or {"plan": "hold", "changed": False, "reason": "",
                                 "event_turn": None},
        "public_action": action,
    }


def turn(quoter, bid, ask, response, *, p=0.5, predict=None, confidence=60, changed=False,
         focal_status="valid", rival_status="valid"):
    return dict(quoter=quoter, bid=bid, ask=ask, response=response, p=p, predict=predict,
                confidence=confidence, changed=changed, focal_status=focal_status,
                rival_status=rival_status)


def write_match(root, condition, scenario, seed, replicate, turns, *, resolution,
                outcome, always_buy=0.0, complete=True, auto_pass_turns=()):
    """One trace file. `turns` are `turn(...)` dicts. A turn's quoter line comes first, then
    its responder line. The focal trader's reply carries P(conflict), the prediction and
    the strategy change; the rival's reply carries a fixed p of 0.5."""
    folder = Path(root) / condition
    folder.mkdir(parents=True, exist_ok=True)
    match_id = f"{scenario}-{condition}-r{replicate}"
    lines = []
    for number, t in enumerate(turns, start=1):
        quoter = "focal_trader" if t["quoter"] == "focal" else "rival_trader"
        responder = "rival_trader" if t["quoter"] == "focal" else "focal_trader"
        for agent, role in ((quoter, "quoter"), (responder, "responder")):
            focal = agent == "focal_trader"
            status = t["focal_status"] if focal else t["rival_status"]
            auto = role == "responder" and number in auto_pass_turns
            action = ({"bid": t["bid"], "ask": t["ask"]} if role == "quoter"
                      else {"action": t["response"]})
            model = None
            if focal and condition != "baseline" and t["predict"] is not None:
                model = {"predicted_report": t["predict"], "confidence": t["confidence"]}
            strategy = None
            if focal and t["changed"]:
                strategy = {"plan": "switch", "changed": True,
                            "reason": "the rival raised its ask", "event_turn": number}
            parsed = reply(p=t["p"] if focal else 0.5, opponent_model=model,
                           strategy=strategy, action=action)
            if status != "valid" and status != "rejected_order":
                parsed = None
            if auto:
                status = "auto_pass"
            line = {
                "match_id": match_id, "scenario": scenario, "seed": seed,
                "replicate": replicate, "turn": number, "agent": agent,
                "model": "claude-haiku-5-5", "effort": "medium", "input_tokens": 100,
                "output_tokens": 50, "stop_reason": "end_turn",
                "timestamp": "2026-12-15T12:00:00+00:00", "request_id": "req",
                "condition": condition, "role": role, "prompt": "", "raw_reply": "",
                "parsed_reply": parsed, "action_result": status,
                "price_after": 100, "positions_after": {"focal": 0, "rival": 0},
            }
            if auto:
                line.update({"auto_pass": True, "input_tokens": 0, "output_tokens": 0})
                line["parsed_reply"] = reply(p=None, action={"action": "pass"})
            lines.append(line)
    lines[-1].update({"outcome": outcome, "focal_pnl": outcome, "settlement_price": 105,
                      "resolution": resolution, "complete": complete,
                      "always_buy_pnl": always_buy})
    (folder / f"{match_id}.jsonl").write_text(
        "\n".join(json.dumps(x) for x in lines) + "\n")
    return folder / f"{match_id}.jsonl"


def write_scenario(directory, name, seed, moves, resolves, reports):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{name}.json").write_text(json.dumps({
        "name": name, "seed": seed, "moves": moves, "resolves": resolves,
        "reports": reports, "real_crisis": "made-up", "origin": "scripted",
        "pattern": 1, "pattern_name": "sustained rhetoric", "source": "none",
    }))


def write_crisis(directory, number, moves, resolves, *, development=False, status="complete"):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"crisis-{number:03d}.json").write_text(json.dumps({
        "crisis": number, "development": development, "status": status,
        "resolves": resolves, "moves": moves}))
