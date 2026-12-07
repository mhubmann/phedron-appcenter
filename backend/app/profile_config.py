import random
import re


def generate_postal_code_from_patterns(patterns: list[str], fallback: str) -> str:
    if not patterns:
        return fallback
    pattern = random.choice(patterns)
    chars: list[str] = []
    for ch in pattern:
        if ch == "#":
            chars.append(random.choice("0123456789"))
        elif ch == "?":
            chars.append(random.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        else:
            chars.append(ch)
    return "".join(chars)


def postal_code_matches_patterns(postal_code: str, patterns: list[str]) -> bool:
    if not patterns:
        return True
    normalized = postal_code.strip().upper()
    for pattern in patterns:
        escaped = re.escape(pattern.strip().upper())
        regex_str = "^" + escaped.replace(r"\#", r"\d").replace(r"\?", r"[A-Z]") + "$"
        if re.match(regex_str, normalized):
            return True
    return False


def compute_max_outlier_lines(average_order_lines: int, outlier_exceed_percentage: float) -> int:
    avg = max(1, int(average_order_lines))
    pct = max(0.0, float(outlier_exceed_percentage))
    return max(avg, int(round(avg * (1.0 + pct / 100.0))))


def sample_order_line_count(average_order_lines: int, outlier_exceed_percentage: float) -> int:
    """
    Computes a natural number (>= 1) of order lines for a virtual shopper basket.
    Most baskets cluster around `average_order_lines`, while upper-tail outliers can
    exceed the average by up to `outlier_exceed_percentage` (default 10%).
    """
    avg = max(1, int(average_order_lines))
    pct = max(0.0, float(outlier_exceed_percentage))
    max_lines = compute_max_outlier_lines(avg, pct)
    min_lines = max(1, int(round(avg * max(0.25, 1.0 - pct / 100.0))))

    if max_lines == avg and min_lines == avg:
        return avg

    if max_lines > avg and random.random() < 0.15:
        chosen = random.randint(avg + 1, max_lines)
    else:
        normal_high = min(
            float(max_lines),
            max(float(avg), float(avg + max(1, round((max_lines - avg) * 0.2)))),
        )
        chosen = round(random.triangular(float(min_lines), normal_high, float(avg)))

    return max(1, int(chosen))
