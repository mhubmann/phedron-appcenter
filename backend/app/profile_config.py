import random
import re
from .models import ArticleData, TemperatureContributionData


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


def _sample_pool(pool: list[ArticleData], count: int) -> list[ArticleData]:
    if count <= 0 or not pool:
        return []
    if count <= len(pool):
        return random.sample(pool, count)
    distinct_first = random.sample(pool, len(pool))
    overflow = random.choices(pool, k=count - len(pool))
    return distinct_first + overflow


def choose_basket_articles(
    articles: list[ArticleData],
    line_count: int,
    temperature_contributions: list[TemperatureContributionData] | None = None,
) -> list[ArticleData]:
    """
    Selects `line_count` catalog articles for a virtual shopper basket.
    When `temperature_contributions` is empty, articles are sampled arbitrarily
    (uniformly). Otherwise line quotas respect configured contribution weights,
    leaving any `100 - sum(weights)` remainder unconstrained across all zones.
    """
    target = max(1, int(line_count))
    if not articles:
        return []

    if not temperature_contributions:
        combined = _sample_pool(articles, target)
        random.shuffle(combined)
        return combined

    by_zone: dict[str, list[ArticleData]] = {}
    for art in articles:
        by_zone.setdefault(art.temperature_class, []).append(art)

    buckets: list[tuple[str | None, float]] = []
    configured_sum = 0
    for tc in temperature_contributions:
        factor = int(tc.contribution_factor)
        configured_sum += factor
        if factor > 0 and by_zone.get(tc.temperature_class):
            buckets.append((tc.temperature_class, float(factor)))

    remainder_weight = max(0, 100 - configured_sum)
    if remainder_weight > 0:
        buckets.append((None, float(remainder_weight)))

    total_weight = sum(weight for _, weight in buckets)
    if not buckets or total_weight <= 0:
        combined = _sample_pool(articles, target)
        random.shuffle(combined)
        return combined

    # Systematic fractional allocation guarantees sum(counts) == target and unbiased weights.
    exact_counts = [target * (weight / total_weight) for _, weight in buckets]
    allocations = [int(val) for val in exact_counts]
    fracs = [val - base for val, base in zip(exact_counts, allocations)]
    remaining = target - sum(allocations)

    if remaining > 0:
        cumulative: list[float] = []
        acc = 0.0
        for f in fracs:
            acc += f
            cumulative.append(acc)
        total_frac = cumulative[-1]
        if total_frac > 0:
            step = total_frac / remaining
            offset = random.random() * step
            for k in range(remaining):
                point = offset + k * step
                chosen_idx = len(buckets) - 1
                for idx, bound in enumerate(cumulative):
                    if point <= bound + 1e-12:
                        chosen_idx = idx
                        break
                allocations[chosen_idx] += 1

    chosen: list[ArticleData] = []
    used_ids: set[int] = set()

    for (zone, _), count in zip(buckets, allocations):
        if zone is None or count <= 0:
            continue
        zone_chosen = _sample_pool(by_zone[zone], count)
        chosen.extend(zone_chosen)
        used_ids.update(art.id for art in zone_chosen)

    for (zone, _), count in zip(buckets, allocations):
        if zone is not None or count <= 0:
            continue
        unused_pool = [art for art in articles if art.id not in used_ids]
        if len(unused_pool) >= count:
            rem_chosen = random.sample(unused_pool, count)
        elif unused_pool:
            rem_chosen = unused_pool + random.choices(articles, k=count - len(unused_pool))
        else:
            rem_chosen = _sample_pool(articles, count)
        chosen.extend(rem_chosen)

    random.shuffle(chosen)
    return chosen
