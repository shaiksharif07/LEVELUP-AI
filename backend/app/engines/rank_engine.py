from app.models.user import HunterRank

# Rank bounds defining lower limit of each rank tier
RANK_THRESHOLDS = [
    (HunterRank.E, 0),
    (HunterRank.D, 1000),
    (HunterRank.C, 1500),
    (HunterRank.B, 2200),
    (HunterRank.A, 3000),
    (HunterRank.S, 4000),
    (HunterRank.NATIONAL, 6000),
    (HunterRank.MONARCH, 10000),
]


def resolve_rank(power_score: int) -> HunterRank:
    """
    Determines the HunterRank based on the power score value.
    """
    current_rank = HunterRank.E
    for rank, threshold in RANK_THRESHOLDS:
        if power_score >= threshold:
            current_rank = rank
        else:
            break
    return current_rank


def get_next_rank_progress(power_score: int) -> float:
    """
    Calculates progress percentage (0.0 to 100.0) towards the next rank.
    """
    if power_score >= 10000:
        return 100.0

    # Locate current and next thresholds
    lower_threshold = 0
    upper_threshold = 1000
    
    for i in range(len(RANK_THRESHOLDS) - 1):
        curr_thresh = RANK_THRESHOLDS[i][1]
        next_thresh = RANK_THRESHOLDS[i + 1][1]
        if curr_thresh <= power_score < next_thresh:
            lower_threshold = curr_thresh
            upper_threshold = next_thresh
            break
            
    range_total = upper_threshold - lower_threshold
    progress_earned = power_score - lower_threshold
    
    percentage = (progress_earned / range_total) * 100
    return round(percentage, 2)
