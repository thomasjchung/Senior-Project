from indicators.definitions import VALID_INDICATORS, VALID_OPERATORS
from backtest.setups import LEVEL_RULES, STOP_TYPES, TRIGGERS, validate_rules
from scanner.criteria import validate_criteria


def validate_strategy(config: dict) -> list[str]:
    """Returns a list of error strings; empty list means valid."""
    errors = []

    if not config.get("name"):
        errors.append("name is required")

    direction = config.get("direction", "long")
    if direction not in ("long", "short", "both"):
        errors.append("direction must be 'long', 'short', or 'both'")

    logic = config.get("logic", "AND")
    if logic not in ("AND", "OR"):
        errors.append("logic must be 'AND' or 'OR'")

    size = config.get("position_size_pct")
    if size is not None and (float(size) <= 0 or float(size) > 100):
        errors.append("position_size_pct must be between 0 and 100")

    for field_name in ("stop_loss_pct", "take_profit_pct", "max_risk_pct", "min_risk_pct"):
        val = config.get(field_name)
        if val is not None and float(val) <= 0:
            errors.append(f"{field_name} must be positive")

    sizing = config.get("sizing") or "percent"
    if sizing not in ("percent", "risk"):
        errors.append("sizing must be 'percent' or 'risk'")
    elif sizing == "risk" and not config.get("risk_per_trade_pct"):
        errors.append("risk sizing needs risk_per_trade_pct")
    rpt = config.get("risk_per_trade_pct")
    if rpt is not None and not 0 < float(rpt) <= 100:
        errors.append("risk_per_trade_pct must be between 0 and 100")
    for field_name in ("commission_per_share", "slippage_bps", "slippage_cents"):
        val = config.get(field_name)
        if val is not None and float(val) < 0:
            errors.append(f"{field_name} must not be negative")

    universe = config.get("universe") or {"type": "symbol"}
    if universe.get("type") not in ("symbol", "scanner"):
        errors.append("universe.type must be 'symbol' or 'scanner'")
    elif universe["type"] == "scanner":
        errors.extend(f"universe.{e}" for e in validate_criteria(universe.get("criteria")))

    rules = config.get("entry_rules") or []
    errors.extend(validate_rules(rules))
    trigger = config.get("entry_trigger") or "close"
    if trigger not in TRIGGERS:
        errors.append(f"entry_trigger must be one of {sorted(TRIGGERS)}")
    stop_type = config.get("stop_type") or "percent"
    if stop_type not in STOP_TYPES:
        errors.append(f"stop_type must be one of {sorted(STOP_TYPES)}")
    if stop_type == "pullback_low" and not any(isinstance(r, dict) and r.get("type") in LEVEL_RULES for r in rules):
        errors.append("a setup-low stop needs a pullback, opening range, fair value gap or liquidity sweep rule")
    rr = config.get("reward_risk")
    if rr is not None and float(rr) <= 0:
        errors.append("reward_risk must be positive")
    if rr and stop_type == "percent" and not config.get("stop_loss_pct"):
        errors.append("a reward:risk take profit needs a stop-loss to measure the risk")
    # Pattern rules, breakout triggers and setup-based stops describe long setups
    if direction != "long" and (rules or trigger != "close" or stop_type != "percent"):
        errors.append("pattern rules, breakout entries and setup stops are long-only; set direction to Long")

    entry = config.get("entry_conditions", [])
    if not entry and not rules:
        errors.append("at least one entry condition or pattern rule is required")

    for i, cond in enumerate(entry + config.get("exit_conditions", [])):
        prefix = f"condition[{i}]"
        if cond.get("indicator") not in VALID_INDICATORS:
            errors.append(f"{prefix} unknown indicator '{cond.get('indicator')}'")
        if cond.get("operator") not in VALID_OPERATORS:
            errors.append(f"{prefix} unknown operator '{cond.get('operator')}'")
        op = cond.get("operator", "")
        price_ops = {
            "price_above_indicator", "price_below_indicator",
            "price_crosses_above_indicator", "price_crosses_below_indicator",
        }
        if op in price_ops and cond.get("value") is not None:
            errors.append(f"{prefix} value must be null for operator '{op}'")
        if op not in price_ops and cond.get("value") is None:
            errors.append(f"{prefix} value is required for operator '{op}'")

    return errors
